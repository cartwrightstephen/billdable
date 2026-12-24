"""A pay app submitted outside Duracash: through the client's portal, on paper, by the person's own
email (Dec 24). Many general contractors take pay apps only that way.

submit_another_way() is Approve & send without the email: the same checks, signatures, locked figures
and dates (domain.approve_and_send does both), with invoice["submitted"] saying how it went:
{how, name (the portal, or how in words), confirmation, on, at, by, file_ids}. `on` is the day it was
submitted, `at` when that was recorded; sent_at and sent_on are that day, so follow-ups, due dates,
days to paid and the Georgia waiver clock count from it. Duracash emails nobody about it, and says
nowhere that it did, or that the client has it.

Also here: how each client takes pay apps (the Client playbook), and the figures to type into a portal,
from the PDF's own rows (payapp_pdf.sheet_rows).

Imported at the bottom of domain/__init__.py (from .another_way import *). Helpers from domain are
imported inside each function, so the two modules never import each other at load time.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

__all__ = ["SUBMITTED_HOWS", "TAKES_PAYAPPS", "submit_another_way", "submission_details", "submitted_text", "went_words", "locked_at",
           "submitted_file_ids", "told_the_client", "went_status", "emailed_version", "still_to_withdraw", "attach_submission_proof", "clean_portal_url", "client_takes", "payapp_sheet"]

SUBMITTED_HOWS = ("portal", "paper", "own_email", "other")
TAKES_PAYAPPS = ("email", "portal", "paper")   # the Client playbook's How they take pay apps; email when nothing is kept
MAX_WORDS = 80
MAX_URL = 500
# A day further back than this before its draft was made is a slip (last year's date, most often): the
# payment would read as months late the moment it is saved.
MAX_DAYS_BEFORE_DRAFT = 90


def _line(value: Any, limit: int = MAX_WORDS) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit].strip()


# ---------- how it went, in words ----------

def _how_words(went: dict[str, Any]) -> str:
    """"through Textura", for "Submitted through Textura on Dec 24, 2026"."""
    how, name = went.get("how"), str(went.get("name") or "")
    if how == "portal":
        return f"through {name or 'their portal'}"
    if how == "paper":
        return "on paper"
    if how == "own_email":
        return "by email outside Duracash"
    return "another way" + (f" ({name})" if name else "")


def submitted_text(invoice: dict[str, Any]) -> str:
    """"Submitted through Textura on Dec 24, 2026, confirmation 123", or "" for one Duracash emailed or
    not gone yet. The page's copy is static/js/submitted.js submittedText."""
    from domain import _day_words
    went = invoice.get("submitted") or {}
    if not went:
        return ""
    return (f"Submitted {_how_words(went)} on {_day_words(went.get('on'))}"
            + (f", confirmation {went['confirmation']}" if went.get("confirmation") else ""))


def went_words(invoice: dict[str, Any]) -> str:
    """"sent", or "submitted through Textura": what goes before the day it went."""
    went = invoice.get("submitted") or {}
    return f"submitted {_how_words(went)}" if went else "sent"


def locked_at(invoice: dict[str, Any]) -> str:
    """The moment its figures were locked: when it was sent, or when a submission was recorded, which
    can be days after the day it was submitted (sent_at). "" when it hasn't gone."""
    return str((invoice.get("submitted") or {}).get("at") or invoice.get("sent_at") or "")


def told_the_client(invoice: dict[str, Any], since: str) -> bool:
    """Whether this pay app, as the client has it, counts a payment recorded at `since` as in. An
    emailed one: it went after. One submitted another way can be recorded days after it went, so it
    counts when it went that day or later, when its draft was made (or corrected) after the payment
    whatever day was typed, or when an unconditional waiver went with it: that says the money is in."""
    from domain import earliest_day
    if locked_at(invoice) < since:
        return False
    went = invoice.get("submitted")
    if not went or invoice.get("unconditional_override"):
        return True
    drafted = max(str(invoice.get("created_at") or ""), str(invoice.get("revised_at") or ""))
    return drafted >= since or went["on"] >= earliest_day(since)


def went_status(invoice: dict[str, Any], payer: dict[str, Any]) -> str:
    """The job's status line once the pay app has gone and nothing has come back on it."""
    return f"{submitted_text(invoice) or 'Submitted to ' + payer['name']}, awaiting {payer['approver']}"


# ---------- taking it back ----------
# A pay app revised and sent again can have gone more than once, each time its own way: the client can
# hold an emailed version, and their portal another. Withdrawing it looks at every one that went.

def _versions(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    """Every version that went, oldest first: its revisions, then the one out now."""
    return [*(invoice.get("revisions") or []), *([invoice] if invoice.get("sent_at") else [])]


def emailed_version(invoice: dict[str, Any]) -> dict[str, Any] | None:
    """The last version Duracash emailed, or None: the client is told that one is withdrawn, by its
    own amount and day."""
    return next((v for v in reversed(_versions(invoice)) if not v.get("submitted")), None)


def still_to_withdraw(invoice: dict[str, Any]) -> str:
    """What the history says of the versions submitted another way, which the person withdraws where
    they submitted them (the last one through each); "" when every version was emailed."""
    last = {_how_words(v["submitted"]): v for v in _versions(invoice) if v.get("submitted")}
    if not last:
        return ""
    it = "each" if len(last) > 1 else "that version" if emailed_version(invoice) else "it"
    return (f" {'. '.join(submitted_text(v) for v in last.values())}; "
            + ("" if emailed_version(invoice) else "Duracash emailed nobody, so ") + f"{it} still has to be withdrawn there.")


def submitted_file_ids(job: dict[str, Any]) -> set[str]:
    """The files that went with this job's pay apps submitted another way, as an email's attachments
    are kept on it: a waiver among them belongs to that pay app."""
    return {fid for inv in job.get("invoices", []) for went in [inv.get("submitted"), *(r.get("submitted") for r in inv.get("revisions") or [])]
            for fid in (went or {}).get("file_ids") or []}


# ---------- recording it ----------

def _earliest(job: dict[str, Any], invoice: dict[str, Any]) -> tuple[date, str]:
    """(the first day it can have been submitted, why). Not before the pay app ahead of it or the
    version it corrects, whose dates it follows, nor long before its draft was made."""
    from domain import DRAFT_STATUSES, sent_day
    made = date.fromisoformat(str(invoice.get("created_at") or "")[:10])
    first = made - timedelta(days=MAX_DAYS_BEFORE_DRAFT)
    why = f"That is more than {MAX_DAYS_BEFORE_DRAFT} days before {invoice['number']} was drafted. Check the date."
    before = [(sent_day(i), f"{i['number']} went on") for i in job["invoices"][:job["invoices"].index(invoice)]
              if i.get("status") != "void" and i.get("status") not in DRAFT_STATUSES and i.get("sent_at")]
    before += [(sent_day(r), f"The version of {invoice['number']} before this one went on") for r in invoice.get("revisions") or []]
    for day, words in before:
        if day and date.fromisoformat(day) >= first:
            from domain import _day_words
            first, why = date.fromisoformat(day), f"{words} {_day_words(day)}, so this one can't have gone before that."
    return first, why


def submission_details(job: dict[str, Any], invoice: dict[str, Any], body: dict[str, Any], today: Any = "") -> dict[str, Any]:
    """The form as it will be kept ({how, name, confirmation, on}), with sent_at. The day is the
    person's own today when blank (domain.local_today)."""
    from domain import _aware, _refuse, local_today, utcnow
    errors: dict[str, str] = {}
    how = str(body.get("how") or "")
    if how not in SUBMITTED_HOWS:
        errors["how"] = "Pick how you submitted it."
    own = date.fromisoformat(local_today(today))
    day = own
    typed = str(body.get("on") or "").strip()
    if typed:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", typed):
                raise ValueError
            day = date.fromisoformat(typed)
        except ValueError:
            errors["on"] = f"Enter the day you submitted it, like {own.isoformat()}."
    if "on" not in errors:
        first, why = _earliest(job, invoice)
        if day > own:
            errors["on"] = "Enter a day that has already happened."
        elif day < min(first, own):   # today always goes: a colleague's day can be ahead of this person's
            errors["on"] = why
    _refuse("", errors)
    now = utcnow()
    at = now if day == own else f"{day.isoformat()}T12:00:00+00:00"
    # sent_at sorts pay apps: one recorded for the same day as the one ahead of it still comes after it.
    ahead = max((str(i["sent_at"]) for i in job["invoices"][:job["invoices"].index(invoice)] if i.get("sent_at") and i.get("status") != "void"), default="")
    if ahead and _aware(at) <= _aware(ahead):
        at = min(_aware(ahead) + timedelta(seconds=1), max(_aware(now), _aware(ahead))).isoformat(timespec="seconds")
    return {"how": how, "name": _line(body.get("name")) if how in ("portal", "other") else "",
            "confirmation": _line(body.get("confirmation")), "on": day.isoformat(), "sent_at": at}


def submit_another_way(state: dict[str, Any], job_id: str, body: dict[str, Any], actor: str = "owner", **checks: Any) -> dict[str, Any]:
    """Record that the open draft was submitted outside Duracash. checks: approve_and_send's own
    (reviewed, soft_checks, unconditional_override, client_form_check, read_file, today, check_only)."""
    from domain import approve_and_send
    return approve_and_send(state, job_id, actor, outside=body, **checks)


def attach_submission_proof(state: dict[str, Any], job_id: str, invoice_id: str, record_id: str, actor: str = "owner") -> dict[str, Any]:
    """The proof it was submitted (the portal's confirmation page, a signed receipt): a job record tied
    to its pay app. It is the company's own: it never goes with an email."""
    from domain import GateError, _job, audit
    job = _job(state, job_id)
    invoice = next((i for i in job["invoices"] if i["id"] == invoice_id), None)
    rec = next((r for r in job.get("records", []) if r["id"] == record_id), None)
    if not rec or not invoice or not invoice.get("submitted"):
        raise GateError("Pick a pay app on this job that was submitted another way.")
    rec["proof_invoice_id"] = invoice["id"]
    rec["proof_submitted_at"] = invoice["submitted"]["at"]   # which submission: a corrected one needs its own
    audit(state, job_id, "submission_proof", f"{actor} kept {rec['label']} as proof {invoice['number']} was submitted.", actor)
    return job


# ---------- how each client takes pay apps ----------

def client_takes(payer: dict[str, Any]) -> str:
    takes = payer.get("takes_payapps")
    return takes if takes in TAKES_PAYAPPS else "email"


_HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}))+")


def clean_portal_url(value: Any) -> tuple[str, str]:
    """(the portal's address as kept, or "", why not). Only a plain web address: http or https, a host
    name, and no name or password in it, since it is shown as a link."""
    text = str(value or "").strip()
    message = "Enter the portal's web address, like https://www.example.com."
    if not text:
        return "", ""
    if len(text) > MAX_URL or re.search(r"[\s\x00-\x1f\x7f\\<>\"'`]", text):
        return "", message
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", text) or re.match(r"[A-Za-z0-9.-]+:\d+(/|$)", text):
        text = "https://" + text   # typed without it, as people do
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return "", message
    if parts.scheme.lower() not in ("http", "https") or "@" in parts.netloc or not _HOST.fullmatch(parts.hostname or "") or port == 0:
        return "", message
    return text, ""


# ---------- the figures to type into a portal ----------

SHEET_COLUMNS = ("scheduled", "previous", "this_period", "stored", "to_date", "balance", "retainage")


STORED_MOVES = ("stored_change", "stored_received", "stored_installed")


def _stored_moves(job: dict[str, Any], invoice: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """On each row, what became of its stored materials since the pay app before (Dec 24): `stored` is
    the balance on hand, as the PDF's column has it, and some portals ask for what came in or was
    installed instead. The change is always known. Received and installed are only where nothing was
    stored before (all of it came in), or where all of it is gone and the work billed this period
    covers it (it went into the work); None where they can't be told apart."""
    from .payapp_core import _earlier_stored
    before = _earlier_stored(job, invoice)
    entries = invoice.get("sov_sheet") or []
    for n, r in enumerate(rows):
        now, was = r["stored"], before.get(entries[n]["line_id"], 0) if n < len(entries) else 0
        received, installed = (now, 0) if now is not None and not was else (0, was) if now == 0 and r["this_period"] >= was else (None, None)
        r.update(stored_change=None if now is None else now - was, stored_received=received, stored_installed=installed)


def payapp_sheet(job: dict[str, Any], invoice: dict[str, Any]) -> dict[str, Any]:
    """The figures a portal asks for: each line as the PDF's continuation sheet prints it, its totals,
    and lines 1 to 9 of the application. Whole cents; None where a pay app with no schedule has none."""
    import payapp_pdf
    rows = [{k: r[k] for k in ("item", "description", "pct", *SHEET_COLUMNS)} for r in payapp_pdf.sheet_rows(job, invoice)]
    _stored_moves(job, invoice, rows)
    totals = {k: None if any(r[k] is None for r in rows) else sum(r[k] for r in rows) for k in (*SHEET_COLUMNS, *STORED_MOVES)}
    # As the PDF works out each line's percent: whole, rounded down.
    totals["pct"] = None if totals["scheduled"] is None else (100 * totals["to_date"]) // totals["scheduled"] if totals["scheduled"] else 0
    return {"invoice_id": invoice["id"], "number": invoice["number"], "rows": rows, "totals": totals, "summary": payapp_pdf.summary(job, invoice)}
