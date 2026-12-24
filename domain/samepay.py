"""Is this the same payment? One answer for the QuickBooks sync (qbo_sync.py), the import
(qbo_csv.py), Record it again (takeoff.py) and a payment typed in by hand (match_payment).

facts() reads a payment, or one shown by QuickBooks or a file, and same() compares two, in this
order: the QuickBooks id, then the check number, then the amount and the day:
  "id"      one QuickBooks payment
  "number"  one check: its number and amount, days apart at most (or written the very same way)
  "amount"  one check number, another amount: a wrong amount, or a part of a split check
  "maybe"   the numbers agree only in part, or the days are far apart
  "day"     no number on one side at least; the same amount, days apart at most
  ""        two payments
"id" and "number" are sure, so the callers act on them. The rest a person decides: the caller names
the other payment and asks (two ACH payments of one amount can both be real)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

__all__ = ["pay_facts", "same_payment", "recorded_like", "as_now", "days_apart", "NEAR_DAYS"]

NEAR_DAYS = 7   # two dates this close can be one payment's: the check's own, and the day it was put in

_PAY_APP = re.compile(r"\bPA-[A-Z0-9]{1,12}-\d{1,4}\b", re.I)
_DATE = re.compile(r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.]\d{1,2}([/.]\d{2,4})?)\b")
_REST = re.compile(r"\s*\((?:rest|\d{1,2})\)")   # what the import and match_payment put after a reference used twice


def days_apart(a: Any, b: Any) -> int | None:
    try:
        return abs((date.fromisoformat(str(a or "")[:10]) - date.fromisoformat(str(b or "")[:10])).days)
    except ValueError:
        return None


def pay_facts(payment: dict[str, Any] | None = None, *, ref: Any = "", cents: int = 0, day: Any = "", qbo_id: Any = "", pay_app: str = "") -> dict[str, Any]:
    """What tells a payment from another. Its check number is the whole numbers in its reference,
    without leading zeros, a prefix ("CHK 002207" is 2207), a date, the pay app number the sync adds
    for a split payment, or the "(rest)" the import does. A made-up reference (manual-1, QBO 77) has none."""
    if payment is not None:
        ref, cents, qbo_id = payment.get("reference"), payment["amount_cents"], payment.get("qbo_payment_id") if not payment.get("qbo_by_day") else ""   # that one is only a guess (qbo_sync.py)
        day = "" if payment.get("undated") else str(payment.get("matched_at") or "")[:10]
    text = str(ref or "").strip()
    qid = str(qbo_id or "")
    bare = _PAY_APP.sub(" ", _REST.sub("", text))
    if pay_app:
        bare = re.sub(rf"(?<!\w){re.escape(pay_app)}(?!\w)", " ", bare)
    bare = bare.strip()
    if bare.startswith("manual-") or qid and bare == f"QBO {qid}":
        bare = ""
    numbers = frozenset(n.lstrip("0") or "0" for n in re.findall(r"(?<!\d)\d+(?!\d)", _DATE.sub(" ", bare)))
    if not numbers and (payment or {}).get("qbo_number"):   # typed with none, and QuickBooks had it
        numbers = pay_facts(ref=payment["qbo_number"])["numbers"]
    return {"id": qid, "ref": " ".join(bare.lower().split()), "numbers": numbers, "cents": cents, "day": str(day or "")[:10], "rest": "(rest)" in text}


def as_now(payment: dict[str, Any]) -> list[dict[str, Any]]:
    """The payment, and as QuickBooks shows it now when that is another amount (qbo_sync._changed)."""
    cents = (payment.get("qbo_seen") or {}).get("cents")
    return [payment] if cents in (None, payment["amount_cents"]) else [payment, {**payment, "amount_cents": cents}]


def same_payment(a: dict[str, Any], b: dict[str, Any]) -> str:
    """How two payments (pay_facts) are one, as the module says; "" when they are two."""
    if a["id"] and b["id"]:
        return "id" if a["id"] == b["id"] else ""   # QuickBooks says so itself
    gap = days_apart(a["day"], b["day"])
    near = gap is not None and gap <= NEAR_DAYS
    if a["numbers"] and b["numbers"]:
        if a["numbers"] == b["numbers"]:
            if a["cents"] == b["cents"]:
                return "number" if near or a["ref"] == b["ref"] else "maybe"
            return "amount" if near else ""
        # Whole numbers only: 417 is not a part of 2417.
        return "maybe" if near and a["cents"] == b["cents"] and any(len(n) > 2 for n in a["numbers"] & b["numbers"]) else ""
    return "day" if near and a["cents"] == b["cents"] else ""


_ORDER = ("id", "number", "maybe", "amount", "day")


def recorded_like(state: dict[str, Any], job: dict[str, Any], invoice_id: str, facts: dict[str, Any], skip: Any = ()) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """The recorded payment most like this one on any pay app of the client's jobs, this pay app's
    first: (how, job, pay app, payment). One check paying two pay apps in two amounts is only
    that, so another amount counts on the same pay app alone. skip: kinds not asked about."""
    found = []
    for j in state.get("jobs", []):
        if j.get("payer_id") != job.get("payer_id"):
            continue
        apps = {i["id"]: i for i in j.get("invoices", [])}
        for p in j.get("payments") or []:
            here = j is job and p.get("invoice_id") == invoice_id
            inv = apps.get(p.get("invoice_id")) or {}
            theirs = pay_facts(p, pay_app=inv.get("number") or "")
            how = next(filter(None, (same_payment(facts, pay_facts(x, pay_app=inv.get("number") or "")) for x in as_now(p))), "")
            # A number on one side only says little about another pay app's payment.
            if not how or how in skip or not here and (how == "amount" or how == "day" and bool(facts["numbers"]) != bool(theirs["numbers"])):
                continue
            found.append((not here, _ORDER.index(how), days_apart(facts["day"], theirs["day"]) or 0, len(found), how, j, inv, p))
    if not found:
        return None
    return min(found)[4:]
