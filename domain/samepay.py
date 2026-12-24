"""Is this the same payment? One answer for every way money is recorded or read: Record a payment
(match_payment), Record retainage paid, Record it again (takeoff.py), Import and Read payments from
QuickBooks (qbo_csv.py) and the QuickBooks sync (qbo_sync.py).

recorded_money() lists all the money recorded for a client, wherever it is kept, and what is known of each.
same_payment() says in what way two are alike (LIKE has each way, the surest first).
what_to_do() says what each path does then. It is the only list of that: a path that asks nothing about
a likeness is quiet because LIKE says so, and why. docs/client-flows.md has the same table."""

from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from typing import Any, Iterator

__all__ = ["pay_facts", "same_payment", "recorded_like", "all_like", "recorded_money", "money_words", "what_to_do", "ways", "as_now", "days_apart", "NEAR_DAYS", "LATE_DAYS", "EARLIER_DAYS", "LIKE", "PATHS", "WEEKS"]

LATE_DAYS = 20   # typed this long after, a payment can still be the books' one; well under a month, so equal monthly draws are not asked about
EARLIER_DAYS = 45   # an earlier pay app entered with no date paid was paid about this long after its period ended, at most
NEAR_DAYS = 7   # two dates this close can be one payment's: the check's own, and the day it was put in

_PAY_APP = re.compile(r"\bPA-[A-Z0-9]{1,12}-\d{1,4}\b", re.I)
_DATE = re.compile(r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-(\d{4}|\d{2})|\d{1,2}[/.]\d{1,2}([/.]\d{2,4})?)\b")
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
_TH, _YEAR = r"(?:st|nd|rd|th)?\b", r"(?:,?\s*20\d\d\b)?"
# What is no check number: a date in words, "Draw 1", "2nd draw", "Pay app 1", "PA-01", "pmt 3", "50%".
# A small number alone, or after check, chk, ck or no, can be the check's own ("CHK 12"), so it stays.
_NOT_A_NUMBER = [_DATE, *(re.compile(x, re.I) for x in (
    rf"\b{_MONTH}\s*(?:\d{{1,2}}{_TH}{_YEAR}|20\d\d\b)", rf"\b\d{{1,2}}{_TH}\s+(?:of\s+)?{_MONTH}{_YEAR}",
    r"\b(?:draw|pay\s*app(?:lication)?|app(?:lication)?|pa|invoice|inv|pmt|pymt|payment|progress|deposit|phase|req(?:uisition)?|bill(?:ing)?)s?[\s#.:-]*\d{1,2}(?!\d)",
    r"\b\d{1,2}(?:st|nd|rd|th)\b", r"\b\d{1,3}(?:\.\d+)?\s*%"))]
_REST = re.compile(r"\s*\((?:rest|\d{1,2})\)")   # what the import and match_payment put after a reference used twice


# What each path does with a payment that is like one recorded: (on the same pay app, anywhere else).
#   link   it is that one: nothing more is recorded
#   ask    the person is asked before it is recorded
#   name   nothing is ticked, and the row names it
#   note   the row stays ticked, for it names this pay app, and says where the other one is
#   say    the sync records nothing and says it
#   left   as say, when no QuickBooks payment in this read is the one recorded there
#   quiet  recorded with no word, for the reason given last
PATHS = ("typed", "rest", "apply", "unnamed", "named", "sync")
# typed: Record a payment, Record retainage paid and Record it again. rest: the rest of a payment split in Import.
# apply: Import's Record, after its rows were looked at. unnamed, named: a row of Import that names no
# open pay app, or one. sync: a QuickBooks payment on a pay app sent from here.
_L, _A, _N, _T, _S, _F, _Q = "link", "ask", "name", "note", "say", "left", "quiet"
_LOOKED = "apply: the row named it or said where it is when it was proposed, with the whole file, also when it was too much or named two pay apps"
_TWO = "two whole check numbers are two checks: a client sends several in a week"
LIKE: dict[str, tuple[str, dict[str, tuple[str, str]], str]] = {
    "id": ("one QuickBooks payment", dict(zip(PATHS, ((_Q, _Q), (_Q, _Q), (_Q, _Q), (_L, _L), (_L, _L), (_L, _L)))), "its parts are added up by its id, up to its whole amount"),
    "number": ("one check: its number and amount, days apart at most", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_A, _A), (_L, _L), (_L, _N), (_L, _S)))), "rest: a part of a split check has its number"),
    "maybe": ("the numbers agree only in part", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_A, _A), (_N, _N), (_N, _N), (_S, _F)))), "rest: as above"),
    "amount": ("one check number, another amount: typed wrong, or a part of a split check", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_A, _A), (_N, _N), (_N, _N), (_S, _S)))), "rest: as above"),
    "day": ("the same amount days apart at most, and nothing to tell them apart: the same words, or none on the one recorded", dict(zip(PATHS, ((_A, _A), (_A, _A), (_A, _A), (_N, _N), (_N, _N), (_L, _F)))), ""),
    "half": ("the same, with other words: a word against a number, or against another word", dict(zip(PATHS, ((_A, _A), (_A, _Q), (_A, _Q), (_N, _N), (_N, _T), (_L, _F)))), _LOOKED),
    "typo": ("the same, with two numbers one slip apart: two digits swapped, one wrong, or one missed", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_N, _T), (_S, _F)))), _LOOKED),
    "other": ("the same, under two numbers", dict(zip(PATHS, ((_A, _Q), (_Q, _Q), (_Q, _Q), (_N, _N), (_N, _Q), (_S, _Q)))), _TWO),
    "far": ("one number and amount, more than days apart: an ACH can carry one number every month", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_N, _N), (_S, _F)))), _LOOKED),
    "late": ("the same amount, dated here 8 to 20 days after this one, as one typed weeks late is, not under two numbers", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_N, _T), (_S, _F)))), _LOOKED),
    "early": ("the same, dated here 8 to 20 days before this one: entered late in the books, or typed late now", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_T, _T), (_S, _F)))), _LOOKED),
    "late other": ("the same amount 8 to 20 days apart, under two numbers", dict(zip(PATHS, ((_A, _Q), (_Q, _Q), (_Q, _Q), (_N, _N), (_T, _Q), (_S, _Q)))), _TWO),
    "undated": ("an earlier pay app of that amount entered with no date paid, whose period ended 45 days before or after at most", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_T, _T), (_F, _F)))), _LOOKED),
    "totals": ("no more than the totals to date entered as paid, and no more than 7 days after them", dict(zip(PATHS, ((_A, _A), (_Q, _Q), (_Q, _Q), (_N, _N), (_T, _T), (_F, _F)))), _LOOKED),
}


WEEKS = ("late", "early", "late other")   # alike, and weeks apart


def what_to_do(path: str, how: str, here: bool = False) -> str:
    """What this path does with one that is alike in this way (LIKE), on the same pay app or elsewhere."""
    return LIKE[how][1][path][0 if here else 1] if how else "quiet"


def ways(path: str, here: bool, *does: str) -> tuple[str, ...]:
    """The ways of being alike in which this path does one of these."""
    return tuple(how for how in LIKE if what_to_do(path, how, here) in does)


def days_apart(a: Any, b: Any) -> int | None:
    try:
        return abs((date.fromisoformat(str(a or "")[:10]) - date.fromisoformat(str(b or "")[:10])).days)
    except ValueError:
        return None


@lru_cache(maxsize=20_000)
def _read(text: str, qid: str, pay_app: str) -> tuple[str, frozenset[str], bool]:
    """(the words, the check numbers, whether it is a rest) of a reference. Kept, since every
    payment is read again for each one it is compared with."""
    bare = _PAY_APP.sub(" ", _REST.sub("", text))
    if pay_app:
        bare = re.sub(rf"(?<!\w){re.escape(pay_app)}(?!\w)", " ", bare)
    bare = bare.strip()
    if bare.startswith("manual-") or qid and bare == f"QBO {qid}":
        bare = ""
    left = bare
    for no in _NOT_A_NUMBER:
        left = no.sub(" ", left)
    return " ".join(bare.lower().split()), frozenset(n.lstrip("0") or "0" for n in re.findall(r"(?<!\d)\d+(?!\d)", left)), "(rest)" in text


def pay_facts(payment: dict[str, Any] | None = None, *, ref: Any = "", cents: int = 0, day: Any = "", qbo_id: Any = "", pay_app: str = "", sent: str = "") -> dict[str, Any]:
    """What tells a payment from another. Its check number is the whole numbers in its reference,
    without leading zeros, a prefix ("CHK 002207" is 2207), a date, a draw or pay app number, or the
    "(rest)" the import puts after it. A made-up reference (manual-1, QBO 77) has none. sent: the
    day the pay app it is meant for went out."""
    if payment is not None:
        ref, cents, qbo_id = payment.get("reference"), payment["amount_cents"], payment.get("qbo_payment_id") if not payment.get("qbo_by_day") else ""   # that one is only a guess (qbo_sync.py)
        day = "" if payment.get("undated") else str(payment.get("matched_at") or "")[:10]
    qid = str(qbo_id or "")
    words, numbers, rest = _read(str(ref or "").strip(), qid, pay_app)
    if not numbers and (payment or {}).get("qbo_number"):   # typed with none, and QuickBooks had it
        numbers = _read(str(payment["qbo_number"]).strip(), "", "")[1]
    return {"id": qid, "ref": words, "numbers": numbers, "cents": cents, "day": str(day or "")[:10], "rest": rest, "sent": sent, "ended": "", "totals": False}


def recorded_money(state: dict[str, Any], *, client: str | None = None, invoice_id: str | None = None, only: Any = None) -> Iterator[dict[str, Any]]:
    """All the money recorded, of one client or of all, wherever it is kept: payments, retainage paid,
    and what was entered with Earlier pay apps, one by one or as totals to date. Each is
      job, app (its pay app; {} for retainage), payment (the record itself), off (a person took it
      off since), again (and it was recorded again, so that one is listed too), kind: "payment", "retainage", "earlier" or "totals", and
      facts (pay_facts): what is known of it. Not known: the number of one typed with none; the day
      of an earlier pay app entered with none (ended is then its period's last day); of retainage,
      only the day it was entered; of totals, the checks they came in. A QuickBooks id taken by
      amount and day (qbo_by_day) is a guess, so it is not in the facts.
    invoice_id: only what is on that pay app. only: a job to stay on."""
    for job in [only] if only is not None else state.get("jobs", []):
        if client is not None and job.get("payer_id") != client:
            continue
        apps = {i["id"]: i for i in job.get("invoices", [])}
        for off, key in ((False, "payments"), (True, "payments_taken_off")):
            for p in job.get(key) or []:
                if invoice_id is not None and p.get("invoice_id") != invoice_id:
                    continue
                app = apps.get(p.get("invoice_id")) or {}
                kind = "payment" if not p.get("imported") else "totals" if app.get("imported_as") == "summary" else "earlier"
                facts = pay_facts(p, pay_app=app.get("number") or "")
                if kind != "payment":
                    facts.update(ref="", numbers=frozenset(), totals=kind == "totals", ended=str(app.get("period_to") or "")[:10])   # its reference is made up (before-PA-...)
                yield {"job": job, "app": app, "payment": p, "off": off, "again": off and bool(p.get("again_at")), "kind": kind, "facts": facts}
        if invoice_id is not None:
            continue
        for off, key in ((False, "retainage_payments"), (True, "retainage_taken_off")):
            for n, p in enumerate(job.get(key) or []):
                ref = "" if p.get("reference") == "manual" else p.get("reference")
                # As a payment is kept, for the paths that read one; its id is its job's own.
                as_payment = {"id": p.get("id") or f"old-{n}", "invoice_id": f"retainage {job['id']}", "amount_cents": p["amount_cents"], "reference": ref or "", "matched_at": p.get("at") or "", "retainage": True,
                              **{k: p[k] for k in ("taken_off_at", "taken_off_by", "taken_off_reason") if p.get(k)}, **({"number": "the retainage"} if off else {})}
                yield {"job": job, "app": {}, "payment": as_payment, "off": off, "again": False, "kind": "retainage", "facts": pay_facts(as_payment)}


def as_now(payment: dict[str, Any]) -> list[dict[str, Any]]:
    """The payment, and as QuickBooks shows it now when that is another amount (qbo_sync._changed)."""
    cents = (payment.get("qbo_seen") or {}).get("cents") or payment.get("qbo_moved")
    return [payment] if cents in (None, payment["amount_cents"]) else [payment, {**payment, "amount_cents": cents}]


def _slip(a: frozenset[str], b: frozenset[str]) -> bool:
    """Two numbers that are one with a slip of the hand: two digits next to each other swapped, one
    digit wrong, or one missed. Only the last digit apart is the next check in the book, not a slip."""
    if len(a) != 1 or len(b) != 1:
        return False
    x, y = sorted((next(iter(a)), next(iter(b))), key=len)
    if len(x) < 3:
        return False
    if len(x) == len(y):
        apart = [n for n in range(len(x)) if x[n] != y[n]]
        return len(apart) == 1 and apart[0] < len(x) - 1 or len(apart) == 2 and apart[1] == apart[0] + 1 and x[apart[0]] == y[apart[1]] and x[apart[1]] == y[apart[0]]
    return len(y) == len(x) + 1 and any(y[:n] + y[n + 1:] == x for n in range(len(y)))


def same_payment(a: dict[str, Any], b: dict[str, Any]) -> str:
    """How a payment is like one recorded, b (pay_facts), one of LIKE; "" when they are two."""
    if a["id"] and b["id"]:
        return "id" if a["id"] == b["id"] else ""   # QuickBooks says so itself
    gap = days_apart(a["day"], b["day"])
    near = gap is not None and gap <= NEAR_DAYS
    same = a["cents"] == b["cents"]
    late = "" if gap is None or not NEAR_DAYS < gap <= LATE_DAYS else "late" if b["day"] > a["day"] else "early"
    if b["totals"] and not (same and near):
        # Several checks up to a day: any of them, if it is no more than they came to.
        if not a["day"] or a["cents"] > b["cents"]:
            return ""
        if b["day"]:
            return "totals" if near or a["day"] <= b["day"] else ""
        # With no date paid: until the pay app this one is for went out, and not long after their period.
        return "totals" if a["day"] <= b["ended"] or (days_apart(a["day"], b["ended"]) or 0) <= EARLIER_DAYS and a["day"] < (a["sent"] or "9999") else ""
    if b["ended"] and not b["day"]:
        return "undated" if same and a["day"] and (days_apart(a["day"], b["ended"]) or 0) <= EARLIER_DAYS else ""
    if a["numbers"] and b["numbers"]:
        if a["numbers"] == b["numbers"]:
            if same:
                return "number" if near else "far"
            return "amount" if near else ""
        if not same or not (near or late):
            return ""
        # Whole numbers only: 417 is not a part of 2417.
        maybe, slip = any(len(n) > 2 for n in a["numbers"] & b["numbers"]), _slip(a["numbers"], b["numbers"])
        return ("maybe" if maybe else "typo" if slip else "other") if near else late if maybe or slip else "late other"
    if not same:
        return ""
    return ("day" if not b["ref"] and not b["numbers"] or a["ref"] == b["ref"] and a["numbers"] == b["numbers"] else "half") if near else late


def recorded_like(state: dict[str, Any], job: dict[str, Any], invoice_id: str, facts: dict[str, Any], path: str, does: tuple[str, ...] = ("ask",), but: Any = None) -> tuple[str, dict[str, Any]] | None:
    """The first of all_like, or None."""
    return next(iter(all_like(state, job, invoice_id, facts, path, does, but)), None)


def all_like(state: dict[str, Any], job: dict[str, Any], invoice_id: str, facts: dict[str, Any], path: str, does: tuple[str, ...] = ("ask",), but: Any = None) -> list[tuple[str, dict[str, Any]]]:
    """The money recorded for the job's client that is most like this payment, among what this path does
    one of `does` about: (how, one of recorded_money). This pay app's first, then the surest. but:
    called with (how, money), true for one that is not to be looked at."""
    found = []
    for money in recorded_money(state, client=job.get("payer_id")):
        if money["off"]:
            continue   # what a person took off can be recorded again
        here, theirs = money["payment"].get("invoice_id") == invoice_id, money["facts"]
        how = next(filter(None, (same_payment(facts, {**theirs, "cents": x["amount_cents"]}) for x in as_now(money["payment"]))), "")
        if what_to_do(path, how, here) in does and not (but and but(how, money)):
            found.append((not here, tuple(LIKE).index(how), days_apart(facts["day"], theirs["day"]) or 0, len(found), how, money))
    return [x[4:] for x in sorted(found)]


def money_words(money: dict[str, Any]) -> str:
    """What is recorded and where, in words, for every question and message: "$500.00 (2230) of Nov 2, 2026
    is already recorded as retainage on Pine kitchen"."""
    import domain
    p, app, day = money["payment"], money["app"].get("number"), str(money["payment"].get("matched_at") or "")[:10]
    said = domain.money(p["amount_cents"])
    if money["kind"] == "retainage":
        number = f" ({p['reference']})" if p["reference"] else ""
        return f"{said}{number}, entered {domain._day_words(day)}, is already recorded as retainage on {money['job']['name']}"
    if money["kind"] == "totals":
        return f"{said} was entered as paid to date through {app}, and this can be a part of it"
    if p.get("undated"):
        return f"{said} is already recorded on {app}, entered with no date paid"
    return f"{said} ({p['reference']}) of {domain._day_words(day)} is already recorded on {app}"
