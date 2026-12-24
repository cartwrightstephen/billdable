"""QuickBooks Online, both ways: a sent pay app goes to QuickBooks as an invoice, and payments
recorded in QuickBooks against those invoices come back as payments here (Nov 27). qbo.py keeps
the connection (OAuth, tokens) and the read-only payment matcher; this module adds the calls that
write, and the automatic match by QuickBooks invoice id.

Sending a pay app (push):

- The client becomes a QuickBooks Customer: the one already linked to it (its id is kept on the
  client), else one with the same display name, else one with the same email, else a new one.
- The pay app becomes one Invoice. Each line of the pay app (schedule-of-values progress this
  period, overhead and profit, unsigned change orders billed with it) is one invoice line, all on
  the one billing Item chosen in settings, so the income account is the Item's. The lines are the
  ones the pay app was sent with, which already add up to what it asks for; a credit change order
  has already lowered them. Retainage withheld is one negative line on the Retainage Item chosen
  in settings, which in QuickBooks should point at an Other Current Asset account (Retainage
  Receivable): the invoice total is what is due now, income is the whole of the work billed, and
  what is held back waits as an asset until it is billed on release (docs/setup-integrations.md).
- The invoice's QuickBooks id and SyncToken are kept on the pay app, so sending it again updates
  that invoice rather than making a second one. An invoice changed in QuickBooks since (its
  total is no longer what Duracash sent) is not overwritten until the person says so.

Reading back (sync): every QuickBooks Payment whose lines are linked (LinkedTxn, TxnType
Invoice) to an invoice sent from here is recorded on that pay app through domain.match_payment,
the same path and audit trail as Record payment, once per payment and pay app. Sync now on the
QuickBooks card, and once a day from the hourly loop (monthly.py).

Every call carries minorversion (qbo.MINOR_VERSION), retries 429 and 5xx with backoff (Retry-After
when Intuit sends one), refreshes the access token once on a 401, and sends a requestid on writes
so a retried create can't make two. Intuit's validation errors are passed on in plain words.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib import error, parse, request

import billing
import domain
import qbo
import qbo_csv
import storage

TRIES = 4             # one call and three retries
BACKOFF = 2.0         # seconds before the first retry, doubled each time (tests set 0)
MAX_WAIT = 60         # Intuit's advice after a 429 is to wait a minute
PAGE = 1000
MAX_PAGES = 20
NAME_MAX = 100        # a QuickBooks display name
DOC_NUMBER_MAX = 21   # QuickBooks' invoice number
SYNC_PATH_NAME = "qbo_sync_days.json"

_PUSH_LOCKS: dict[str, threading.Lock] = {}
_PUSH_LOCKS_LOCK = threading.Lock()

# Intuit's error codes worth saying in our own words (Intuit: handling common errors).
STALE, NOT_FOUND, DUPLICATE_NAME, INVALID_REF = "5010", "610", "6240", "2500"


class QboApiError(qbo.QboError):
    """QuickBooks answered with an error; `code` is Intuit's (5010, 6240, ...) when it gave one."""

    def __init__(self, message: str, code: str = "", status: int = 0):
        super().__init__(message)
        self.code, self.status = code, status


# ----- talking to QuickBooks -----

def _wait(attempt: int, retry_after: str | None) -> float:
    try:
        seconds = float(retry_after) if retry_after else BACKOFF * (2 ** attempt)
    except ValueError:
        seconds = BACKOFF * (2 ** attempt)
    return max(0.0, min(MAX_WAIT, seconds))


def _plain(reply: Any, status: int, what: str) -> QboApiError:
    """Intuit's Fault ({"Fault": {"Error": [{"Message", "Detail", "code"}], "type"}}) in plain words."""
    fault = reply.get("Fault") if isinstance(reply, dict) else None
    errors = (fault or {}).get("Error") or []
    first = errors[0] if errors and isinstance(errors[0], dict) else {}
    code = str(first.get("code") or "")
    detail = " ".join(str(first.get("Detail") or first.get("Message") or "").split())[:300]
    words = {
        DUPLICATE_NAME: "QuickBooks already uses that name for a client, vendor or employee (it may be inactive). "
                        "Link this client to its record in QuickBooks on the QuickBooks card, or rename one of them.",
        STALE: "Someone changed this in QuickBooks while Duracash was sending it. Press it again.",
        NOT_FOUND: "QuickBooks can't find it; it may have been deleted there.",
        INVALID_REF: "QuickBooks doesn't know an item or client Duracash named; it may be inactive or deleted. "
                     "Choose the items again on the QuickBooks card.",
    }
    text = words.get(code) or f"QuickBooks refused {what}."
    if detail and code not in words:
        text += f" QuickBooks says: {detail}"
    return QboApiError(text, code, status)


def _refreshed(company_id: str, used: str) -> str:
    """A new access token after QuickBooks answered 401 to `used`, unless another request
    refreshed it meanwhile (Intuit retires a refresh token once used, so one refresh at a time)."""
    with qbo._REFRESH_LOCK:
        conn = qbo.connection(company_id)
        if not conn:
            raise qbo.QboError("QuickBooks isn't connected for this company.")
        if conn.get("access_token") != used:
            return conn["access_token"]
        conn = qbo._tokens(qbo._token_request({"grant_type": "refresh_token", "refresh_token": conn["refresh_token"]}), conn)
        qbo._store(company_id, conn)
        return conn["access_token"]


def call(company_id: str, method: str, path: str, body: dict | None = None, params: dict | None = None,
         what: str = "the request", request_id: str = "") -> dict[str, Any]:
    """One QuickBooks API call: /v3/company/<realm>/<path>, JSON both ways."""
    token, realm = qbo._access_token(company_id)
    query = {**(params or {}), "minorversion": qbo.MINOR_VERSION, **({"requestid": request_id[:50]} if request_id else {})}
    url = f"{qbo.settings()['api_base']}/v3/company/{parse.quote(realm)}/{path}?{parse.urlencode(query)}"
    data = json.dumps(body).encode() if body is not None else None
    # A write is retried only with a requestid: Intuit answers a repeated one with the first answer.
    may_retry = method == "GET" or bool(request_id)
    refreshed = False
    attempt = 0
    while True:
        req = request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/json", **({"Content-Type": "application/json"} if data else {})})
        try:
            with request.urlopen(req, timeout=qbo.TIMEOUT) as res:
                reply = json.loads(res.read() or b"{}")
            if isinstance(reply, dict) and reply.get("Fault"):
                raise _plain(reply, 200, what)
            return reply
        except error.HTTPError as exc:
            try:
                reply = json.loads(exc.read() or b"{}")
            except (ValueError, OSError):
                reply = {}
            if exc.code == 401 and not refreshed:
                token, refreshed = _refreshed(company_id, token), True
                continue
            if exc.code == 401:
                raise QboApiError("QuickBooks no longer accepts this connection. An owner needs to connect it again.", status=401) from None
            if exc.code == 403:
                raise QboApiError("QuickBooks refused access (403). Check that QBO_ENVIRONMENT matches the keys and the company connected.",
                                  status=403) from None
            if (exc.code == 429 or exc.code >= 500) and may_retry and attempt + 1 < TRIES:
                time.sleep(_wait(attempt, exc.headers.get("Retry-After") if exc.headers else None))
                attempt += 1
                continue
            if exc.code == 429:
                raise QboApiError("QuickBooks is busy (too many requests). Try again in a minute.", status=429) from None
            if exc.code >= 500:
                raise QboApiError(f"QuickBooks had a problem ({exc.code}). Try again in a few minutes.", status=exc.code) from None
            raise _plain(reply, exc.code, what) from None
        except (error.URLError, TimeoutError) as exc:
            if may_retry and attempt + 1 < TRIES:
                time.sleep(_wait(attempt, None))
                attempt += 1
                continue
            raise QboApiError(f"Couldn't reach QuickBooks: {exc}") from None
        except ValueError:
            raise QboApiError("QuickBooks sent back something Duracash couldn't read.") from None


def quote(text: str) -> str:
    """A value inside a QuickBooks query's quotes: backslash before an apostrophe (Intuit: data queries)."""
    return str(text).replace("\\", "\\\\").replace("'", "\\'")


def select(company_id: str, entity: str, where: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for page in range(MAX_PAGES):
        sql = f"SELECT * FROM {entity}{' WHERE ' + where if where else ''} STARTPOSITION {page * PAGE + 1} MAXRESULTS {PAGE}"
        reply = call(company_id, "GET", "query", params={"query": sql}, what=f"the {entity.lower()} list")
        batch = (reply.get("QueryResponse") or {}).get(entity) or []
        rows.extend(batch)
        if len(batch) < PAGE:
            break
    return rows


def _cents(amount: Any) -> int:
    try:
        return int(round(float(amount) * 100))
    except (TypeError, ValueError):
        return 0


def _dollars(cents: int) -> float:
    return round(cents / 100, 2)


def _norm(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9@.]+", " ", str(text or "").lower()).split())


# ----- what QuickBooks has: items and customers, for settings and linking -----

ITEM_TYPES = {"Service", "NonInventory"}


def items(company_id: str) -> list[dict[str, Any]]:
    out = []
    for it in select(company_id, "Item", "Active = true"):
        if it.get("Type") not in ITEM_TYPES:
            continue
        out.append({"id": str(it.get("Id") or ""), "name": str(it.get("FullyQualifiedName") or it.get("Name") or "")[:200],
                    "type": it.get("Type"), "account": str((it.get("IncomeAccountRef") or {}).get("name") or "")[:200]})
    return sorted(out, key=lambda i: i["name"].lower())


def _customer_row(c: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(c.get("Id") or ""), "name": str(c.get("DisplayName") or "")[:200],
            "email": str((c.get("PrimaryEmailAddr") or {}).get("Address") or "")[:200]}


def customers(company_id: str) -> list[dict[str, Any]]:
    return sorted((_customer_row(c) for c in select(company_id, "Customer", "Active = true")), key=lambda c: c["name"].lower())


def suggest_links(state: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, str]:
    """Client id -> QuickBooks customer id for clients not linked yet: same name, else same email, when only one fits."""
    out = {}
    for payer in state.get("payers", []):
        if payer.get("qbo_customer_id"):
            continue
        same = [c for c in rows if _norm(c["name"]) and _norm(c["name"]) == _norm(payer.get("name"))]
        if not same and payer.get("ap_email"):
            same = [c for c in rows if c["email"] and c["email"].strip().lower() == str(payer["ap_email"]).strip().lower()]
        if len(same) == 1:
            out[payer["id"]] = same[0]["id"]
    return out


# ----- settings: the Items pay apps go in on -----

def mapping(state: dict[str, Any]) -> dict[str, Any]:
    return dict((state.get("company") or {}).get("qbo") or {})


def save_mapping(state: dict[str, Any], billing: dict[str, str] | None, retainage: dict[str, str] | None, actor: str) -> dict[str, Any]:
    if not billing or not billing.get("id"):
        raise domain.GateError("Choose the QuickBooks item pay apps are billed on.")
    if retainage and retainage.get("id") == billing["id"]:
        raise domain.GateError("Choose a different item for retainage: it should point at a Retainage Receivable account, not income.")
    company = state.setdefault("company", {})
    old = company.get("qbo") or {}
    company["qbo"] = {**old, "billing_item": {"id": billing["id"], "name": billing.get("name", "")[:200]},
                      "retainage_item": {"id": retainage["id"], "name": retainage.get("name", "")[:200]} if retainage and retainage.get("id") else None,
                      "updated_by": actor, "updated_at": domain.utcnow()}
    ret = f" and retainage on {retainage.get('name')}" if retainage and retainage.get("id") else ""
    domain.audit(state, "", "qbo_settings", f"{actor} set QuickBooks billing to the item {billing.get('name')}{ret}.", actor)
    return company["qbo"]


def link_client(state: dict[str, Any], payer_id: str, customer: dict[str, str] | None, actor: str) -> None:
    payer = next((p for p in state.get("payers", []) if p["id"] == payer_id), None)
    if not payer:
        raise domain.GateError("That client isn't here any more.")
    if customer:
        payer["qbo_customer_id"], payer["qbo_customer_name"] = customer["id"], customer.get("name", "")[:200]
        domain.audit(state, "", "qbo_linked", f"{actor} linked {payer['name']} to {customer.get('name')} in QuickBooks.", actor)
    else:
        payer.pop("qbo_customer_id", None)
        payer.pop("qbo_customer_name", None)
        domain.audit(state, "", "qbo_linked", f"{actor} unlinked {payer['name']} from QuickBooks.", actor)


# ----- sending a pay app -----

PUSHABLE = qbo.EXPORTABLE   # sent, approved, partial, paid


def _find(state: dict[str, Any], job_id: str, invoice_id: str) -> tuple[dict, dict, dict]:
    job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
    invoice = next((i for i in (job or {}).get("invoices", []) if i["id"] == invoice_id), None)
    if not job or not invoice:
        raise domain.GateError("That pay app isn't here any more.")
    payer = next((p for p in state.get("payers", []) if p["id"] == job.get("payer_id")), None) or {}
    return job, invoice, payer


def invoice_lines(invoice: dict[str, Any], job: dict[str, Any], billing_id: str, retainage_id: str | None) -> list[dict[str, Any]]:
    """The pay app's lines as QuickBooks SalesItemLineDetail lines. They add up to the pay app's
    amount (refused otherwise, so QuickBooks never shows another figure)."""
    lines = list(invoice.get("lines") or [])
    if not lines:   # a pay app from before lines were kept: the work, then retainage
        lines = [{"label": f"Pay app {invoice['number']}", "amount_cents": invoice.get("gross_cents") or invoice["amount_cents"]}]
        if invoice.get("retainage_cents"):
            lines.append({"label": "Less retainage", "amount_cents": -int(invoice["retainage_cents"])})
    out = []
    for line in lines:
        cents = int(line["amount_cents"])
        if not cents:
            continue
        # Retainage held is one negative line on the Retainage item, whatever percents the lines
        # hold (payapp_core's "Less retainage (10% and 5% by line)"); a retainage release bills it
        # back as a positive line on the same item, as qbo._item does for the CSV.
        released = bool(line.get("retainage_release"))
        held = released or (cents < 0 and str(line.get("label", "")).startswith("Less retainage"))
        if held and not retainage_id:
            raise domain.GateError(f"{invoice['number']} {'bills retainage held' if released else 'holds back retainage'}. "
                                   "Choose the QuickBooks retainage item on the QuickBooks card first.")
        item = retainage_id if held else billing_id
        out.append({"DetailType": "SalesItemLineDetail", "Amount": _dollars(cents),
                    "Description": " ".join(f"{job['name']}: {line.get('label', '')}".split())[:4000],
                    "SalesItemLineDetail": {"ItemRef": {"value": item}, "Qty": 1, "UnitPrice": _dollars(cents)}})
    if sum(_cents(l["Amount"]) for l in out) != invoice["amount_cents"]:
        raise domain.GateError(f"{invoice['number']}'s lines don't add up to its amount, so it wasn't sent to QuickBooks. Contact Duracash support.")
    return out


def invoice_body(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], customer_id: str) -> dict[str, Any]:
    m = mapping(state)
    billing = (m.get("billing_item") or {}).get("id")
    if not billing:
        raise domain.GateError("Choose the QuickBooks item pay apps are billed on, on the QuickBooks card, first.")
    retainage = (m.get("retainage_item") or {}).get("id")
    issued = str(domain.sent_day(invoice) or invoice.get("created_at") or "")[:10]   # the PDF's date
    body = {
        "CustomerRef": {"value": customer_id},
        "DocNumber": invoice["number"][:DOC_NUMBER_MAX],
        "Line": invoice_lines(invoice, job, billing, retainage),
        "PrivateNote": f"From Duracash: pay app {invoice['number']}, {job['name']}. Change it in Duracash and send it again."[:4000],
        "CustomerMemo": {"value": f"{job['name']}, pay app {invoice['number']}"
                                  + (f", period to {invoice['period_to']}" if invoice.get("period_to") else "")},
    }
    if issued:
        body["TxnDate"] = issued
    if invoice.get("due_on"):
        body["DueDate"] = invoice["due_on"]
    return body


def _customer(company_id: str, payer: dict[str, Any], request_id: str) -> tuple[str, str, str]:
    """(QuickBooks customer id, its name, how: linked | matched | created)."""
    linked = str(payer.get("qbo_customer_id") or "")
    if linked:
        try:
            found = call(company_id, "GET", f"customer/{parse.quote(linked)}", what="the client").get("Customer") or {}
            if found.get("Active", True):
                return linked, str(found.get("DisplayName") or payer.get("qbo_customer_name") or ""), "linked"
        except QboApiError as exc:
            if exc.code != NOT_FOUND and exc.status not in (400, 404):
                raise
    name = " ".join(str(payer.get("name") or "").split())[:NAME_MAX]
    if not name:
        raise domain.GateError("This client has no name, so it can't be added to QuickBooks.")
    rows = customers(company_id)
    hit = [c for c in rows if _norm(c["name"]) == _norm(name)]
    email = str(payer.get("ap_email") or "").strip().lower()
    if not hit and email:
        hit = [c for c in rows if c["email"].strip().lower() == email]
    if len(hit) == 1:
        return hit[0]["id"], hit[0]["name"], "matched"
    if len(hit) > 1:
        raise domain.GateError(f"QuickBooks has more than one client that could be {name}. Link the client to one on the QuickBooks card.")
    body: dict[str, Any] = {"DisplayName": name, "CompanyName": name}
    if email:
        body["PrimaryEmailAddr"] = {"Address": email}
    made = call(company_id, "POST", "customer", body, what=f"the new client {name}", request_id=request_id + "c").get("Customer") or {}
    if not made.get("Id"):
        raise QboApiError("QuickBooks didn't say which client record it made. Try again.")
    return str(made["Id"]), str(made.get("DisplayName") or name), "created"


def _push_lock(company_id: str) -> threading.Lock:
    with _PUSH_LOCKS_LOCK:
        return _PUSH_LOCKS.setdefault(company_id, threading.Lock())


def push(company_id: str, state: dict[str, Any], job_id: str, invoice_id: str, overwrite: bool = False) -> dict[str, Any]:
    """Send one pay app to QuickBooks. `state` is a copy read before; nothing here changes it.
    Returns what apply_push keeps. The caller holds push_lock(company_id) through apply_push."""
    job, invoice, payer = _find(state, job_id, invoice_id)
    if invoice.get("status") == "void":
        raise domain.GateError(f"{invoice['number']} was deleted or pulled back, so there is nothing to put in QuickBooks.")
    if invoice.get("status") not in PUSHABLE:
        raise domain.GateError(f"{invoice['number']} hasn't gone to the client, so it isn't ready for QuickBooks. Send it first.")
    if not domain.qbo_pushable(invoice):   # an earlier pay app entered from before Duracash (domain/payapp_core.py)
        raise domain.GateError(f"{invoice['number']} was billed before Duracash, so it is in your books already. Only pay apps made here go to QuickBooks.")
    invoice_body(state, job, invoice, "check")   # settings and lines, before anything is sent
    request_id = uuid.uuid4().hex[:40]
    customer_id, customer_name, how = _customer(company_id, payer, request_id)
    body = invoice_body(state, job, invoice, customer_id)
    kept = invoice.get("qbo") or {}
    current = None
    if kept.get("invoice_id"):
        try:
            current = call(company_id, "GET", f"invoice/{parse.quote(kept['invoice_id'])}", what="the invoice").get("Invoice")
        except QboApiError as exc:
            if exc.code != NOT_FOUND and exc.status not in (400, 404):
                raise
            current = None   # deleted in QuickBooks: a new one is made
    if not current:
        # Sent before from here, or imported from the CSV: the same number for the same customer is that invoice.
        same = select(company_id, "Invoice", f"DocNumber = '{quote(body['DocNumber'])}'")
        current = next((i for i in same if str((i.get("CustomerRef") or {}).get("value")) == customer_id), None)
        if current and not kept.get("invoice_id"):
            kept = {**kept, "total_cents": _cents(current.get("TotalAmt"))}
    if current and not overwrite:
        total = _cents(current.get("TotalAmt"))
        if kept.get("total_cents") is not None and total != kept["total_cents"] and total != invoice["amount_cents"]:
            raise QboApiError(f"QuickBooks invoice {current.get('DocNumber') or current.get('Id')} was changed in QuickBooks: it is now "
                              f"{domain.money(total)}. Send again to replace it with {invoice['number']} ({domain.money(invoice['amount_cents'])}).",
                              code="changed")
    if current:
        body.update(Id=str(current["Id"]), SyncToken=str(current.get("SyncToken") or "0"), sparse=True)
        saved = call(company_id, "POST", "invoice", body, what=f"invoice {invoice['number']}", request_id=request_id + "u").get("Invoice") or {}
        action = "updated"
    else:
        saved = call(company_id, "POST", "invoice", body, what=f"invoice {invoice['number']}", request_id=request_id + "i").get("Invoice") or {}
        action = "created"
    if not saved.get("Id"):
        raise QboApiError("QuickBooks didn't say which invoice it saved. Check QuickBooks before sending again.")
    return {"job_id": job_id, "invoice_id": invoice_id, "payer_id": payer.get("id"), "customer": {"id": customer_id, "name": customer_name, "how": how},
            "qbo": {"invoice_id": str(saved["Id"]), "sync_token": str(saved.get("SyncToken") or ""), "doc_number": str(saved.get("DocNumber") or body["DocNumber"]),
                    "total_cents": _cents(saved.get("TotalAmt")) if saved.get("TotalAmt") is not None else invoice["amount_cents"],
                    "customer_id": customer_id},
            "action": action}


def apply_push(state: dict[str, Any], result: dict[str, Any], actor: str) -> dict[str, Any]:
    """Keep what QuickBooks said: the invoice's id and SyncToken on the pay app, the customer on the client."""
    job, invoice, payer = _find(state, result["job_id"], result["invoice_id"])
    if payer:
        payer["qbo_customer_id"], payer["qbo_customer_name"] = result["customer"]["id"], result["customer"]["name"][:200]
    invoice["qbo"] = {**result["qbo"], "pushed_at": domain.utcnow(), "pushed_by": actor}
    customer = {"created": f", for {result['customer']['name']}, new in QuickBooks",
                "matched": f", for {result['customer']['name']} in QuickBooks"}.get(result["customer"]["how"], "")
    domain.audit(state, job["id"], "qbo_pushed",
                 f"{actor} sent {invoice['number']} ({domain.money(invoice['amount_cents'])}) to QuickBooks: invoice "
                 f"{invoice['qbo']['doc_number']} {result['action']}{customer}.", actor)
    return invoice["qbo"]


# ----- reading payments back -----

def pushed(state: dict[str, Any]) -> dict[str, tuple[dict, dict]]:
    """QuickBooks invoice id -> (job, pay app) for every pay app sent to QuickBooks."""
    return {inv["qbo"]["invoice_id"]: (job, inv) for job in state.get("jobs", []) for inv in job.get("invoices", [])
            if (inv.get("qbo") or {}).get("invoice_id") and not inv.get("imported")}


def _revising(inv: dict) -> bool:
    return inv.get("status") in domain.DRAFT_STATUSES and bool(inv.get("revisions"))


def open_pushed(state: dict[str, Any]) -> list[dict]:
    """Pay apps in QuickBooks a payment could be for: the open ones, and one back to a draft for
    revision, whose QuickBooks invoice the client can still pay."""
    return [inv for job, inv in pushed(state).values()
            if (inv.get("status") in domain.OPEN_FOR_PAYMENT or _revising(inv)) and not job.get("closed")]


def fetch_payments(company_id: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    """QuickBooks payments that could be for an open pay app sent from here (none to ask about: no call)."""
    waiting = open_pushed(state)
    if not waiting:
        return []
    first = min(str(domain.sent_day(inv) or inv.get("created_at") or date.today().isoformat())[:10] for inv in waiting)
    try:
        since = (date.fromisoformat(first) - timedelta(days=31)).isoformat()
    except ValueError:
        since = (date.today() - timedelta(days=730)).isoformat()
    return select(company_id, "Payment", f"TxnDate >= '{since}'")


def _money(p: dict) -> tuple[dict[str, int], int, int]:
    """What a QuickBooks payment paid on each invoice, the money that came in, and how much of it was
    a credit. As I read QuickBooks' replies (not checked on a real one), TotalAmt is the money and
    the invoices' lines have the credit in them too. A credit is never money: on one invoice it is
    taken out here, on several a person says which had it."""
    lines: dict[str, int] = {}
    for line in p.get("Line") or []:
        for t in line.get("LinkedTxn") or []:
            if t.get("TxnType") == "Invoice":   # two lines on one invoice are one amount paid on it
                lines[str(t.get("TxnId"))] = lines.get(str(t.get("TxnId")), 0) + _cents(line.get("Amount"))
    billed = sum(lines.values())
    total = billed if p.get("TotalAmt") is None else _cents(p["TotalAmt"])
    credit = max(0, billed - total)
    if len(lines) == 1 and (credit or not billed):   # a line with no amount is all of it
        lines = {txn: total for txn in lines}
    return lines, total, credit


# What the sync does with a payment on this pay app that is like QuickBooks' (domain/samepay.py, LIKE):
# taken for it by its day, or said.
BY_DAY = tuple(how for how in domain.ways("sync", True, "link") if how not in ("id", "number"))
SAID = domain.ways("sync", True, "say")
SAID_BY_DAY = tuple(how for how in SAID if how not in ("maybe", "amount"))   # those two go by the check number, the rest by amount and day


def _all_by_hand(inv: dict, seen: dict, among: list, *how: str, alike: bool = False, within: int | None = None, credit: int = 0) -> list[tuple[str, dict]]:
    """The payments typed in on this pay app, of those given and with no QuickBooks id yet, that a
    QuickBooks payment is, in one of these ways (domain/samepay.py): (which, the payment). The
    surest first, then the nearest day. alike: only one of the same day and the same word, if any;
    within: at most so many days apart. credit: how much less may have been typed, where part of
    what QuickBooks shows was a credit."""
    found = []
    for x in among:
        if x.get("qbo_payment_id") and not (x.get("qbo_by_day") and "number" in how):
            continue
        theirs = domain.pay_facts(x, pay_app=inv["number"])
        same = {**seen, "cents": min(seen["cents"], max(theirs["cents"], seen["cents"] - credit))} if credit else seen
        kind, gap = domain.same_payment(same, theirs), domain.days_apart(theirs["day"], seen["day"]) or 0
        if kind in how and (within is None or gap <= within) and not (alike and (theirs["ref"], theirs["day"]) != (seen["ref"], seen["day"])):
            found.append((how.index(kind), gap, bool(theirs["numbers"]) != bool(seen["numbers"]), len(found), kind, x))   # with no number on either side before one on one side
    return [x[4:] for x in sorted(found)]


def _by_hand(*args: Any, **kw: Any) -> tuple[str, dict] | None:
    """The first of _all_by_hand, or None."""
    return next(iter(_all_by_hand(*args, **kw)), None)


def _place(m: dict) -> str:
    return m["app"].get("number") or f"the retainage of {m['job']['name']}"


def _these(payments: list[tuple[dict, str]]) -> str:
    """Payments recorded, each with its pay app or "" for this one, in words: "$1,000.00 (ACH) of Oct 8, 2026 on PA-PINE-01 and ..."."""
    said = [f"{domain.money(x['amount_cents'])}{' (' + x['reference'] + ')' if x['reference'] else ''} of {domain._day_words(qbo_csv._day(x))}{f' on {on}' if on else ''}" for x, on in payments]
    return f"{', '.join(said[:-1])} and {said[-1]}"


def _forget(guess: dict) -> None:
    """A payment taken off stands no more for the QuickBooks payment it was guessed to be."""
    for key in ("qbo_payment_id", "qbo_by_day", "qbo_seen", "qbo_moved", "qbo_line", "qbo_told"):
        guess.pop(key, None)


def _own_part(state: dict, inv: dict, gone: list, pid: str, need: int, total: int) -> tuple[int, dict | None] | None:
    """A QuickBooks payment known here by its id: (0, None) when the money is recorded, on this pay
    app or, all of it, wherever it went; (cents, the payment) when a person took it off, with how
    much of it isn't here. None: the id isn't on this pay app."""
    if need <= 0:
        return 0, None
    room = total - domain.qbo_recorded(state, pid)
    if room <= 0:
        return 0, None
    mine = [x for x in gone if x.get("qbo_payment_id") == pid]
    if not mine:
        return None
    found = next((x for x in reversed(mine) if not x.get("again_at")), None)
    if not found:
        # Recorded again, and that one was taken off too, from another pay app: it can be recorded here again.
        found = mine[-1]
        found.pop("again_at", None), found.pop("again_id", None)
    return min(need, room), found


def _seen(p: dict, cents: int, total: int) -> dict:
    """What QuickBooks shows of a payment now, kept on it here for Record it again and the import."""
    return {"on": domain.utcnow()[:10], "cents": cents, "day": str(p.get("TxnDate") or "")[:10], "total_cents": total, "number": str(p.get("PaymentRefNum") or "")}


def _changed(state: dict, p: dict, pid: str, ours: dict, problem) -> None:
    """A payment recorded here whose amount, pay app or whole was changed in QuickBooks since
    (edited, moved, voided) is said, for a person to put right. What QuickBooks showed is kept with
    each part (qbo_line). A part a person put on another pay app through the import (qbo_chosen) is
    not taken for a change. Once the two agree again, nothing of the change is kept."""
    parts = [(j, x) for j in state.get("jobs", []) if not j.get("closed") for x in j.get("payments") or [] if x.get("qbo_payment_id") == pid]
    lines, total, credit = _money(p)
    split_credit = bool(credit) and len(lines) > 1   # which pay app the credit went on isn't known
    if not total:
        for _j, x in domain.taken_off(state):
            if x.get("qbo_payment_id") == pid:   # voided there too: nothing is left to say about it
                x["qbo_voided"] = True
                x.pop("qbo_seen", None)
    known = sum(x["amount_cents"] for _j, x in parts) + sum(x["amount_cents"] for _j, x in domain.taken_off(state) if x.get("qbo_payment_id") == pid)
    for j, x in parts:
        inv = next((i for i in j["invoices"] if i["id"] == x.get("invoice_id")), None)
        if not inv:
            continue
        txn = str((inv.get("qbo") or {}).get("invoice_id") or "")
        now, was = lines.get(txn, 0), x.get("qbo_line")
        mine = sum(y["amount_cents"] for _j, y in parts if y.get("invoice_id") == inv["id"])
        about = {"job_id": j["id"], "number": inv["number"], "amount_cents": x["amount_cents"]}
        what = f"{domain.money(x['amount_cents'])} ({x['reference']})"
        then = f"Take it off {inv['number']}, then sync again"
        # On this pay app QuickBooks has another amount: since it was kept, or than what a person
        # recorded of it without saying so (the import ticking all of a check that paid two pay apps).
        # A part of it a person took off again was recorded too, so it is no change there.
        differs = now not in (mine, mine + sum(y["amount_cents"] for _j, y in domain.taken_off(state) if y.get("qbo_payment_id") == pid and y.get("invoice_id") == inv["id"] and not y.get("again_at")))
        other_now = differs and bool(was) and was["invoice_id"] == txn and now != was["cents"]
        never_so = differs and not was and not x.get("qbo_chosen")
        if not total:
            problem(x, pid, about, f"{what} was voided in QuickBooks and is still recorded here. Take it off {inv['number']} here too." if not credit else
                    f"{what} has no money in it in QuickBooks now, only a credit. Take it off {inv['number']} here too.")
        elif split_credit and sum(y["amount_cents"] for _j, y in parts) > total:
            x["qbo_seen"] = _seen(p, now or total, total)
            problem(x, pid, about, f"{domain.money(credit)} of {x['reference']} was a credit in QuickBooks, not money in, and more than the {domain.money(total)} that came in is recorded here. {then} and use Record it again.")
        elif not now and (was["invoice_id"] == txn if was else not x.get("qbo_chosen") and any(t in ours for t in lines)):
            x["qbo_moved"] = total   # what it is there now, for the import (samepay.as_now)
            other = " and ".join(ours[t][1]["number"] for t in lines if t in ours) or "no pay app sent from here"
            problem(x, pid, about, f"{what} is on {other} in QuickBooks now, and on {inv['number']} here. {then}.")
        elif (now and differs and (other_now or not split_credit and (known != total or never_so))
              or not now and known != total and x.get("qbo_total_cents") not in (None, total)):
            x["qbo_seen"] = _seen(p, now or total, total)
            problem(x, pid, about, f"QuickBooks shows {domain.money(now or total)} for {x['reference']} now, and {domain.money(mine)} is recorded here. "
                    f"{f'{domain.money(credit)} more was a credit in QuickBooks, not money in. ' if credit else ''}{then} and use Record it again.")
        else:
            if now and (not was or now != was["cents"]):
                x["qbo_line"], x["qbo_total_cents"] = {"invoice_id": txn, "cents": now}, total   # recorded before this was kept, or put right
            x.pop("qbo_moved", None), x.pop("qbo_seen", None)   # changed there and changed back: the same change later is said again
            if (x.get("qbo_told") or {}).pop(pid, None) and not x["qbo_told"]:
                x.pop("qbo_told")


def apply_payments(state: dict[str, Any], payments: list[dict[str, Any]], actor: str = "QuickBooks") -> dict[str, Any]:
    """Record each payment line linked to a pay app sent from here, once per payment and pay app,
    through domain.match_payment (its checks and audit). Returns what was recorded and what wasn't.
    A payment a person took off (domain/takeoff.py) stays off until a person records it again, and
    is reported. Which payment is which is domain/samepay.py's answer: first by QuickBooks id and
    by check number, for every payment read, then by amount and day, the nearest days first
    whatever order QuickBooks sent them in, and only then by what is a guess, so a check that
    bounced is never taken for the one that replaced it. A credit applied with a payment is said
    and never recorded as money. What it can't be sure of, and a payment
    changed in QuickBooks since it was recorded, is a problem for a person, in the activity log once."""
    ours = pushed(state)
    recorded, problems, already, off, fresh_off = [], [], [], [], []
    fresh: list[dict] = []

    def problem(holder: dict, pid: str, about: dict, error: str, key: str = "") -> bool:
        """Said at every sync, and in the activity log the first time (holder remembers)."""
        problems.append({**about, "error": error})
        told = holder.setdefault("qbo_told", {})
        if told.get(key or pid) != error:
            told[key or pid] = error
            fresh.append(problems[-1])
        return True

    def elsewhere(likes: list[tuple[str, dict]], pid: str, about: dict, inv: dict, named: str) -> bool:
        """Said: what may be this payment is recorded elsewhere, and what to do when it is, and when it isn't."""
        how, m = likes[0]
        typed = [m for how, m in likes if m["kind"] in ("payment", "retainage") and how != "amount"]
        if typed and how != "amount":
            how, m = next((h, x) for h, x in likes if x is typed[0])   # one that can be taken off, before one entered with Earlier pay apps
        if len(typed) > 1:
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}, and {_these([(m['payment'], _place(m)) for m in typed])} are recorded here. "
                           "If one of them is this payment, take that one off, then sync again. If none is, record this one with Record a payment.")
        x, other = m["payment"], m["app"].get("number")
        two = "If they are two, record this one with Record a payment."
        if m["kind"] == "retainage":
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}. {domain.money_words(m)}. If it is one payment, take it off the retainage there, then sync again. {two}")
        if m["kind"] != "payment":   # entered with Earlier pay apps: nothing to take off
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}. {domain.money_words(m)}. If it is one payment, leave it as it is. {two}")
        what = f"{x['reference']} for the same amount" if how == "number" else f"{domain.money(x['amount_cents'])} ({x['reference']})" + (f" of {domain._day_words(qbo_csv._day(x))}" if how != "amount" else "")
        return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}, and {what} is recorded on {other} here. If it is one payment, take it off {other}, then sync again. {two}")

    def not_this(how: str, m: dict, inv: dict, several: bool) -> bool:
        """Whether money recorded elsewhere isn't to be said for a QuickBooks payment on this pay app."""
        x = m["payment"]
        if x.get("invoice_id") == inv["id"] or x.get("qbo_payment_id"):   # looked at above, or another QuickBooks payment's
            return True
        if how == "amount":
            return several   # a part of a split check
        return domain.what_to_do("sync", how) == "left" and m["kind"] != "totals" and not left_over(how, m)

    def left_over(how: str, m: dict) -> bool:
        """More is recorded like this one, on its own pay app, than this read of QuickBooks has there. Counted
        from what was read: on a pay app paid in full, a payment is never given its QuickBooks id."""
        facts, x = m["facts"], m["payment"]
        txn = (m["app"].get("qbo") or {}).get("invoice_id") if m["kind"] == "payment" else None
        if txn in ours:
            shows = [(p, cents) for p, _pid, _total, cents, theirs, *_ in read if theirs == txn]
        else:   # not sent from here: what QuickBooks has for the client on nothing sent from here
            name = _norm(next((c["name"] for c in state.get("payers", []) if c["id"] == m["job"].get("payer_id")), ""))
            shows = [(p, total) for p, total, customer in on_none if qbo_csv._same(customer, name)]
        # Near its day, or its very number. One weeks away counts only when the payment asked about is weeks away too.
        there = sum(1 for p, cents in shows if cents == facts["cents"] and not domain.qbo_recorded(state, str(p["Id"]))
                    and domain.same_payment(domain.pay_facts(ref=p.get("PaymentRefNum"), cents=cents, day=p.get("TxnDate"), qbo_id=p["Id"]), facts) not in ("", *(() if how in domain.WEEKS else domain.WEEKS)))
        if not there:
            return True
        here = sum(1 for y in m["job"].get("payments", []) if y.get("invoice_id") == x.get("invoice_id") and y["amount_cents"] == x["amount_cents"] and not y.get("qbo_payment_id")
                   and (domain.days_apart(qbo_csv._day(y), qbo_csv._day(x)) or 0) <= domain.NEAR_DAYS)
        return max(here, 1) > there

    def one(turn: str | int, p: dict, pid: str, total: int, cents: int, txn: str, several: bool, credit: int) -> bool:
        """One payment on one pay app. True when it is dealt with. credit: how much of cents may
        have been one. turn: "sure", "alike", how many days apart it may be, or "rest"."""
        job, inv = ours[txn]
        sure, alike, days = turn == "sure", turn == "alike", turn if isinstance(turn, int) else None
        if inv.get("imported") or cents <= 0 or job.get("closed"):
            return True   # billed and paid before Duracash: what was paid on it is entered with it (imported payments)
        on_it = list(domain.recorded_money(state, only=job, invoice_id=inv["id"]))
        live, gone = [m["payment"] for m in on_it if not m["off"]], [m["payment"] for m in on_it if m["off"]]
        open_now, revising = inv.get("status") in domain.OPEN_FOR_PAYMENT, _revising(inv)
        day, number = str(p.get("TxnDate") or "")[:10], str(p.get("PaymentRefNum") or "")
        about = {"job_id": job["id"], "number": inv["number"], "amount_cents": cents}
        seen = domain.pay_facts(ref=number, cents=cents, day=day, qbo_id=pid)
        named = f"{domain.money(cents)} ({number or 'no number'}, {domain._day_words(day) if day else 'no date'})"
        here = sum(x["amount_cents"] for x in live if x.get("qbo_payment_id") == pid)
        guess = next((x for x in gone if x.get("qbo_payment_id") == pid and x.get("qbo_by_day")), None)
        if guess and not here and (_by_hand(inv, seen, live + [x for x in gone if x is not guess and not x.get("again_at")], "number")
                                      or _by_hand(inv, seen, live, *BY_DAY, alike=True)):
            # Taken for one taken off by its amount and day alone, and recorded since.
            _forget(guess)
        waiting = [x for x in gone if x.get("qbo_payment_id") == pid and not x.get("again_at")]
        if here and not waiting:
            return True   # already here; a change to it is said (_changed)
        # Paid here: said only when QuickBooks shows more paid on it than is recorded (one amount
        # typed in here can be two payments there). One voided, changed or moved there since counts as it is there.
        more = shown.get(txn, 0) > sum((x.get("qbo_seen") or {}).get("cents", 0) if x.get("qbo_told") else 0 if txn not in on.get(x.get("qbo_payment_id"), (txn,)) else x["amount_cents"] for x in live)
        if not (open_now or revising):
            # Nothing owed here, yet more may be typed of this check than came in: a wrong amount, or what a credit paid of it.
            of_it = [x for x in live if _by_hand(inv, seen, [x], "number", "amount", credit=credit)]
            wrong = [x for x in of_it if _by_hand(inv, seen, [x], "amount", credit=credit)]
            if wrong and sum(x["amount_cents"] for x in of_it) > cents and sum(x["amount_cents"] for x in live) > shown.get(txn, 0):
                was, typed = _money(p)[2] if not credit else 0, " and ".join(f"{domain.money(x['amount_cents'])} ({x['reference']})" for x in wrong)
                return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}, and {typed} "
                               f"{'is' if len(wrong) == 1 else 'are'} recorded here. {f'{domain.money(was)} more was a credit in QuickBooks, not money in. ' if was else ''}"
                               f"If they are one payment, take {'that one' if len(wrong) == 1 else 'them'} off, then sync again.")
        if not (open_now or revising or gone or more or credit and sure):   # with a credit in it, what is recorded of it here says how much is left
            return True

        def left_off(found: dict, need: int, sure_of_it: bool = True) -> bool:
            # Taken off here by a person: the sync never puts it back by itself. What QuickBooks
            # shows is kept on it, for the payments page.
            first = not found.get("qbo_seen")
            found["qbo_payment_id"], found["qbo_line"] = pid, {"invoice_id": txn, "cents": cents}
            found["qbo_seen"] = _seen(p, need, total)
            if not sure_of_it:
                found["qbo_by_day"] = True
                # It keeps the id, so it stands for one QuickBooks payment only.
                return problem(found, pid, {**about, "amount_cents": need}, f"{named} may be the payment taken off on {domain._day_words(str(found['taken_off_at'])[:10])} "
                               f"({found['reference']}), so it isn't recorded. If this payment did come in, the same one or another, use Record it again under Payments.")
            off.append({**about, "amount_cents": need, "reference": found["reference"], "day": str(found["taken_off_at"])[:10]})
            if first:
                fresh_off.append(off[-1])
            return True

        if sure:
            known = _own_part(state, inv, gone, pid, cents - here, total)
            if known:   # with a credit in it, only what was recorded is known to be money
                return not known[1] or left_off(known[1], min(known[0], known[1]["amount_cents"]) if credit else known[0], not known[1].get("qbo_by_day"))   # a guess is said as one every time
        if days is not None and _by_hand(inv, seen, live + gone, "maybe", "amount", credit=credit):
            return False   # its number says more than the day of another one: the last turn names it
        by_hand = (_by_hand(inv, seen, live, "number", credit=credit) if sure else _by_hand(inv, seen, live, *BY_DAY, alike=True, credit=credit) if alike
                   else _by_hand(inv, seen, live, *BY_DAY, within=days, credit=credit) if days is not None else _by_hand(inv, seen, live, "maybe", "amount", *BY_DAY, *SAID_BY_DAY, credit=credit))
        if by_hand and credit and by_hand[1]["amount_cents"] > total - domain.qbo_recorded(state, pid):
            x = by_hand[1]
            return problem(inv["qbo"], pid, about, f"{domain.money(credit)} of {named} was a credit in QuickBooks, not money in, and {domain.money(x['amount_cents'])} ({x['reference']}) is recorded here, "
                           "more than came in. Take that one off and record what came in.")

        def recorded_elsewhere() -> list[tuple[str, dict]]:
            return domain.all_like(state, job, inv["id"], {**seen, "sent": domain.sent_day(inv)}, "sync", ("say", "left"), but=lambda how, m: not_this(how, m, inv, several))

        if by_hand and by_hand[0] in SAID:
            x, more_like = by_hand[1], [x for _how, x in _all_by_hand(inv, seen, live, *BY_DAY, *SAID, credit=credit) if x is not by_hand[1]] if by_hand[0] != "amount" else []
            of = f" of {domain._day_words(qbo_csv._day(x))}" if by_hand[0] in ("far", *domain.WEEKS) else ""
            # Taken off, a payment this one may be is left off by the sync too, so that is no way out: it is recorded
            # with the number and day QuickBooks has, which the next sync knows it by. With another amount, the sync records it.
            then = "sync again" if by_hand[0] == "amount" else f"record it {f'as {number}' if number else 'with no number'}{f' on {domain._day_words(day)}' if day else ''} with Record a payment"
            others = [m for how, m in recorded_elsewhere() if m["kind"] in ("payment", "retainage") and how != "amount"] if by_hand[0] != "amount" else []
            if more_like or others:
                all_of = [(y, inv["number"] if others else "") for y in (x, *more_like)] + [(m["payment"], _place(m)) for m in others]
                return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}, and {_these(all_of)} are recorded here. "
                               f"If one of them is this payment, take that one off, then {then}. If none is, record this one with Record a payment.")
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named}, and {domain.money(x['amount_cents'])} ({x['reference']}){of} is recorded here. "
                           f"If they are one payment, take that one off, then {then}. If they are two, record this one with Record a payment.")
        if by_hand:
            by_hand = by_hand[1]
            # Keyed in here and entered in QuickBooks too: one payment. It takes the QuickBooks
            # id, so the next read knows it, and nothing is recorded a second time.
            by_hand["qbo_payment_id"] = pid
            if total:
                by_hand["qbo_total_cents"] = total
            if number:
                by_hand["qbo_number"] = number   # its check number, where none was typed (samepay.py)
            by_hand["qbo_line"] = {"invoice_id": txn, "cents": cents}
            kept = qbo_csv._day(by_hand)
            already.append({**about, "amount_cents": by_hand["amount_cents"], "reference": by_hand["reference"], "day": kept})
            # Two payments of one amount days apart can really be two, so it is said on the job too, the daily sync included.
            domain.audit(state, job["id"], "qbo_synced", f"QuickBooks shows {domain.money(by_hand['amount_cents'])} paid on {inv['number']} on {day}. It was taken as the "
                         f"payment already recorded here on {kept} ({by_hand['reference']}), so it wasn't recorded again. If they are two payments, record the other one.", actor)
            return True
        # Typed in here and taken off. By its number even when it was recorded again: that one has
        # its own QuickBooks payment by now, so this is another with the same check number.
        standing = [x for x in gone if not x.get("again_at")]
        typed = _by_hand(inv, seen, standing, "number") or _by_hand(inv, seen, gone, "number") if sure else _by_hand(
            inv, seen, standing, *(("maybe", *BY_DAY, *SAID_BY_DAY) if turn == "rest" else BY_DAY), alike=alike, within=days)
        # Recorded elsewhere for the client: on a wrong pay app, as retainage, or a part of a split check.
        # Its check number says more than a guess at one taken off.
        likes = [] if sure or not typed and turn != "rest" else recorded_elsewhere()
        by_number = bool(likes) and likes[0][0] == "number"
        if by_number and turn != "rest":
            return False
        if typed and turn == "rest" and typed[0] in ("typo", "other", *domain.WEEKS) and likes and likes[0][0] in ("maybe", "day", "half", "typo"):
            return elsewhere(likes, pid, about, inv, named)   # nearer to it than the one taken off
        if typed and not by_number:
            typed[1].pop("again_at", None), typed[1].pop("again_id", None)
            return left_off(typed[1], cents, sure)
        if turn != "rest":
            return False
        if by_number:
            return elsewhere(likes[:1], pid, about, inv, named)
        if revising:
            # Back to a draft after it went to QuickBooks (Revise): the money is real, so it is said, not dropped.
            return problem(inv["qbo"], pid, about, f"{domain.money(cents)} was paid on it in QuickBooks, but it is back to a draft for revision. Send it again, then sync again.")
        if not open_now:
            # Paid already, by another payment or the one that replaced it: one more is said, not dropped.
            return problem(inv["qbo"], pid, about, f"QuickBooks shows another {named} paid on it, and nothing is owed on it here. If something recorded on it here is wrong, take it off, then sync again.")
        if credit:
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named} paid on it, and {domain.money(credit)} of that payment was a credit, not money in. "
                           f"Record what came in on it with Record a payment. {domain.money(total - domain.qbo_recorded(state, pid))} of the payment is not recorded yet.")
        owed = inv["amount_cents"] - sum(x["amount_cents"] for x in live)
        if live and cents > owed and not domain.job_money(job)["refund_owed_cents"]:
            return problem(inv["qbo"], pid, about, f"QuickBooks shows {named} paid on it, and only {domain.money(owed)} is still owed on it here. If something recorded on it here is wrong, take it off, then sync again.")
        if likes:
            return elsewhere(likes, pid, about, inv, named)
        ref = number or f"QBO {pid}"
        if several:
            ref = f"{ref} {inv['number']}"
        try:
            domain.match_payment(state, job["id"], cents, ref[:60], actor, invoice_id=inv["id"],
                                 received_on=day or None, qbo_payment_id=pid, qbo_total_cents=total or None)
            job["payments"][-1]["qbo_line"] = {"invoice_id": txn, "cents": cents}
            recorded.append({**about, "reference": ref[:60]})
        except domain.GateError as exc:
            return problem(inv["qbo"], pid, about, str(exc))
        return True

    def nearest(w: tuple) -> int:
        """How many days from it the nearest payment typed in here for its amount is: a guess goes to that one first."""
        p, _pid, _total, cents, txn = w[:5]
        job, inv = ours[txn]
        return min((domain.days_apart(qbo_csv._day(x), p.get("TxnDate")) or 0 for x in job.get("payments", []) + (job.get("payments_taken_off") or [])
                    if x["amount_cents"] == cents and x.get("invoice_id") == inv["id"] and not x.get("qbo_payment_id")), default=10_000)

    waiting, credits, shown = [], [], {}
    on: dict[str, Any] = {}   # the QuickBooks invoices each payment in this read is on
    on_none = []   # (payment, its money, the client) of those on no pay app sent from here
    for p in payments:
        pid = str(p.get("Id") or "")
        if not pid:
            continue
        _changed(state, p, pid, ours, problem)
        lines, total, credit = _money(p)
        paid, on[pid] = {txn: cents for txn, cents in lines.items() if txn in ours}, lines or (None,)
        unsure = credit if len(lines) > 1 else 0   # how much of each may have been the credit
        for txn, cents in paid.items():
            shown[txn] = shown.get(txn, 0) + max(0, cents - unsure)
        if credit:
            credits += [(p, pid, total, cents, txn, credit) for txn, cents in paid.items()]
        waiting += [(p, pid, total, cents, txn, len(paid) > 1, unsure) for txn, cents in paid.items()]
        if not paid:
            on_none.append((p, total, _norm((p.get("CustomerRef") or {}).get("name"))))
    read = list(waiting)   # every payment on a pay app sent from here, dealt with or not
    for p, pid, _total, cents, txn, _several, _credit in [w for w in waiting if not domain.qbo_recorded(state, w[1])]:   # one guessed by amount and day is this check by its number after all
        job, inv = ours[txn]
        seen = domain.pay_facts(ref=p.get("PaymentRefNum"), cents=cents, day=p.get("TxnDate"), qbo_id=pid)
        for x in job.get("payments_taken_off") or []:
            if x.get("qbo_by_day") and x.get("qbo_payment_id") != pid and x.get("invoice_id") == inv["id"] and not x.get("again_at") \
                    and _by_hand(inv, seen, [x], "number"):
                _forget(x)
    for turn in ("sure", "alike", *range(domain.NEAR_DAYS + 1), "rest"):
        if turn == "rest":
            waiting.sort(key=nearest)
        waiting = [w for w in waiting if not one(turn, *w)]
    for p, pid, total, cents, txn, credit in credits:   # what it left owed here, once the money is recorded
        job, inv = ours[txn]
        here = sum(x["amount_cents"] for x in job.get("payments", []) if x.get("invoice_id") == inv["id"] and x.get("qbo_payment_id") == pid)
        left = credit if cents == total else min(credit, cents - here)
        if left <= 0 or inv.get("imported") or job.get("closed") or inv.get("status") not in domain.OPEN_FOR_PAYMENT or cents != total and domain.qbo_recorded(state, pid) < total:
            continue
        problem(inv["qbo"], pid, {"job_id": job["id"], "number": inv["number"], "amount_cents": left}, f"{domain.money(left)} of what QuickBooks shows paid on it "
                f"({p.get('PaymentRefNum') or 'no number'}, {domain._day_words(str(p.get('TxnDate') or '')[:10])}) was a credit, not money in, so it isn't recorded. If the credit is right, use Accept short pay.", f"{pid} credit")
    if recorded or fresh or already or fresh_off:
        said = "; ".join(f"{r['number']} {domain.money(r['amount_cents'])}" for r in recorded) or "nothing"
        left = (" Not recorded: " + "; ".join(f"{x['number']} ({x['error']})" for x in fresh)) if fresh else ""
        here = (" Already recorded here: " + "; ".join(f"{x['number']} {domain.money(x['amount_cents'])} ({x['reference']})" for x in already) + ".") if already else ""
        kept_off = (" Left off, as a person took it off: " + "; ".join(f"{x['number']} {domain.money(x['amount_cents'])} ({x['reference']})" for x in fresh_off) + ".") if fresh_off else ""
        domain.audit(state, "", "qbo_synced", f"QuickBooks sync by {actor} recorded {said}.{here}{kept_off}{left}"[:1000], actor)
    return {"recorded": recorded, "problems": problems, "already": already, "taken_off": off, "checked": len(payments), "new_off": len(fresh_off)}


# ----- once a day, from the hourly loop -----

def run_daily(site, now: datetime | None = None) -> list[str]:
    """Each connected company with an open pay app sent to QuickBooks: read payments and record
    those linked to it, once a day (<data dir>/qbo_sync_days.json). A failure is retried next hour;
    a read-only company (billing.read_only_why) is skipped."""
    if not qbo.configured() or not hasattr(site, "mutate"):
        return []
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    path = storage.DATA_DIR / SYNC_PATH_NAME
    try:
        done = json.loads(path.read_text())
        done = done if isinstance(done, dict) else {}
    except (OSError, ValueError):
        done = {}
    lines = []
    deleted = site.deleted()
    for company_id in site.company_ids():
        # status, not connection: it decrypts nothing, so tokens this server can't open don't stop the loop
        if done.get(company_id) == day or company_id in deleted or not qbo.status(company_id)["connected"]:
            continue
        try:
            state = site.read(company_id)
            if state is None or billing.read_only_why(state):   # a read-only company changes nothing
                continue
            payments = fetch_payments(company_id, state)
            if payments:
                report = site.mutate(company_id, lambda st: apply_payments(st, payments, "QuickBooks"))
                if report and (report["recorded"] or report["problems"] or report["new_off"]):
                    lines.append(f"{company_id}  QuickBooks sync: {len(report['recorded'])} recorded, {len(report['problems'])} not" + (f", {report['new_off']} left off" if report["new_off"] else ""))
        except qbo.QboError as exc:
            site.log("warn", msg=f"{company_id}: QuickBooks sync: {exc}")
            continue
        except Exception as exc:  # one company's failure never stops the others
            site.log("error", msg=f"{company_id}: QuickBooks sync failed: {exc.__class__.__name__}: {exc}")
            continue
        done[company_id] = day
        storage.write_json(path, done)
    return lines
