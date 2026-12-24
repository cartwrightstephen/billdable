"""Georgia Prompt Pay Act dates and late interest for each pay app sent (O.C.G.A. 13-11-1 to 13-11-11).

NOT LEGAL ADVICE. Duracash works these out from the statute's words, the dates the contractor
enters and what the contract says. The rules, their sources, what nobody could verify and the
questions for an attorney are in docs/georgia-prompt-pay.md; nothing here goes beyond them.

The rules in short:

- Hired by the general contractor or another sub, § 13-11-4(b): 10 days from the day the payer's
  own bank got the money (§ 13-11-2, "receipt" is funds in the account). Sending a pay app does
  not start it, so until the person enters that day the clock has not started. Never the sent day.
- Hired by the owner, § 13-11-4(a): 15 days from the day the owner or its representative received
  the request. The person enters that day; the page offers the day it was sent as a suggestion.
- Calendar days, the first not counted. A last day on a weekend or a holiday runs to the next
  business day under Georgia's general rule, § 1-3-1(d)(3) (liens.count). The Act has no such rule
  of its own, so the day before moving is always shown too.
- Interest, § 13-11-7(a): 1 percent per month from the day after the due date, and only when the
  payer was given the notice with the pay request. Accepting a payment releases it on that payment.
- What isn't owed isn't late. A sub is owed what the payer got for its work, so past that, and past
  what is held back or disputed, nothing is called late or asked for (_left_words).
- Money that reached the payer before the pay app went counts once a person confirms it was for this
  work, and no day before the pay app went is ever late or earns interest.
- The contract may set its own days and rate, § 13-11-7(b): its date leads and the statutory one is
  a reference.
- Left out: 12 or fewer residential units (§ 13-11-10), a county under 10,000 people or a city under
  2,500 (§ 13-11-2), a contract made before 1995 (§ 13-11-11), federal owners (the Act doesn't
  mention them) and any state but Georgia.

What is kept: job["prompt_pay"], the answers about the job and its contract; invoice["prompt_pay"],
the dates entered for one pay app; invoice["prompt_pay_notice"], the notice as it was printed on the
pay app when it went. A pay app already sent is never given a notice it didn't carry.

Who hired you, the owner and the property are read from what the job already says (the client's
type, the answers shared with the lien dates, jobowner.py) and asked only when it doesn't. domain is imported inside
each function: domain.job_view reads this module.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any

import jobowner
import liens

# The research's note, word for word but for "client" (docs/georgia-prompt-pay.md).
NOT_LEGAL_ADVICE = ("This is an estimate based on Georgia's Prompt Pay Act and the dates you entered. It is not legal advice. "
                    "Your contract, a dispute over the work, or whether your client has been paid can change the due date and the interest. "
                    "Accepting a payment may end your right to interest on it. Talk to a Georgia attorney before you make a claim or rely on these numbers.")
# The line printed on a pay app when the company's setting is on (COMPANY_SWITCHES "ga_interest_notice",
# off unless turned on). attorney: this wording is a suggestion; no attorney has approved it yet.
NOTICE_SETTING = "ga_interest_notice"
NOTICE_LINE = ("Notice under O.C.G.A. 13-11-7: payments not made when due bear interest at 1 percent per month, or a pro rata fraction, "
               "on the unpaid balance, beginning the day after the due date, unless the contract provides otherwise.")

HIRED = jobowner.HIRED
PROPERTY = {"commercial": "Not residential", "homes_13": "Residential, 13 or more units", "homes_12": "Residential, 12 or fewer units"}
OWNERS = jobowner.OWNERS
PAY_TERMS = {"days": "Sets its own payment days", "none": "Sets no payment days"}
CONTRACT_FROM = {"payapp": "The pay app", "paid": "The day they are paid"}
PAY_CLAUSES = {"when_paid": "Pay when paid", "if_paid": "Pay if paid"}
RATE_PER = {"month": "a month", "year": "a year"}
STATUTE_DAYS = {"owner": 15, "contractor": 10, "lower": 10}
STATUTE_RATE_BP = 100   # 1 percent, in hundredths of a percent
MAX_CONTRACT_DAYS = 365
TEXT_MAX = 200
KIND = "prompt_pay"     # its Dashboard row, and the fields it is kept in
ROW_PERM = "record_payments"

CITE_DUE = {"owner": "O.C.G.A. § 13-11-4(a)", "contractor": "O.C.G.A. § 13-11-4(b)", "lower": "O.C.G.A. § 13-11-4(b)"}
NOT_STARTED = {"owner": "Clock not started: enter when they received it", "sub": "Clock not started: enter when they were paid"}


# ---------- the math: whole cents, whole days ----------

def add_months(d: date, n: int) -> date:
    """n calendar months later, on the month's last day when it is shorter (Aug 31 + 1 is Sep 30)."""
    y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def interest_cents(base_cents: int, due: date, as_of: date, rate_bp: int = STATUTE_RATE_BP, per: str = "month") -> int:
    """Simple interest from the day after `due` through `as_of`: the whole months since due, plus the
    days left over the days in that part month. An estimate: the Act doesn't say how to count a part
    month. rate_bp is hundredths of a percent, a month or a year. Rounded to the nearest cent."""
    if base_cents <= 0 or rate_bp <= 0 or as_of <= due:
        return 0
    months = 0
    while add_months(due, months + 1) <= as_of:
        months += 1
    start = add_months(due, months)
    span = (add_months(due, months + 1) - start).days   # the part month's own days
    top = base_cents * rate_bp * (months * span + (as_of - start).days)
    under = 10_000 * span * (12 if per == "year" else 1)
    return (2 * top + under) // (2 * under)


def statutory_due(hired: str, trigger: date) -> dict[str, Any]:
    """{raw, due, moved}: the last day the Act counts to, and the same moved off a weekend or holiday."""
    c = liens.count(trigger, {"days": STATUTE_DAYS[hired]})
    return {"raw": c["counted"], "due": c["last_day"], "moved": c["moved"]}


# ---------- words ----------

def _short(d: date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _long(d: date) -> str:
    return f"{d:%a}, {_short(d)}"


def _pct(bp: int) -> str:
    return f"{bp / 100:g}%"


def _moved_words(days: int, c: dict[str, Any]) -> str:
    return (f"The {days}th day is {_long(c['raw'])}. It is shown as {_long(c['due'])} because Georgia's general rule moves a last day on a weekend "
            f"or holiday to the next business day (O.C.G.A. § 1-3-1(d)(3)). The Act has no such rule of its own, so the due date may be {_short(c['raw'])}.")


# ---------- the job: what is known, what is asked, what is left out ----------

def _payer(state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    return next((p for p in state.get("payers", []) if p.get("id") == job.get("payer_id")), {})


def _terms_days(payer: dict[str, Any]) -> int:
    from domain import _int_or
    return _int_or(payer.get("payment_terms_days"), 0) or 0


def facts(state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """The job as the Act sees it: {state, hired, property, owner, each with where it came from
    (*_from: "saved", "client", "lien" or ""), owner_public, saved, excluded (why no dates are shown,
    or ""), missing ([{key, label}] still to answer)}. What the job already says is used; what it
    doesn't is asked, never guessed."""
    from domain import client_type_of, job_state
    saved = job.get("prompt_pay") or {}
    lien = ((state.get("compliance") or {}).get("liens") or {}).get(job["id"]) or {}
    payer = _payer(state, job)
    kind = client_type_of(payer)
    # The state typed on the lien dates is on purpose and comes first, as it does there. When the address
    # names another (a job that moved), and one of them is Georgia, which is right is asked: no figures.
    typed, address = str(lien.get("state") or "").upper(), str(job_state(job) or "").upper()
    code = typed or address
    unsure = f"which state the job is in: its lien dates say {typed} and its address says {address}" if typed and address and typed != address and "GA" in (typed, address) else ""
    if unsure:
        code = ""
    # Who hired you: the answer here, the lien dates' answer, then the client's type. "Other" says nothing.
    by_type = {"gc": "contractor", "sub": "lower", "owner": "owner", "homeowner": "owner", "public": "owner"}.get(kind, "")
    hired, hired_from = jobowner.saved_hired(state, job)
    if not hired:
        hired, hired_from = by_type, "client" if by_type else ""
    prop, prop_from = ((saved["property"], "saved") if saved.get("property") in PROPERTY
                       else ("homes_12", "client") if kind == "homeowner" else ("", ""))
    who = jobowner.owner(state, job)   # one answer, shared with the lien dates
    owner, owner_from = who["owner"], who["from"]
    owner_public = not owner and who["public"]
    if code and code != "GA":
        excluded = f"No prompt pay dates: this job is in {code}, and Duracash works them out for Georgia only." + (" The state was typed on its lien dates, in Jobs, Compliance." if typed else "")
    elif prop == "homes_12":
        excluded = "No prompt pay dates: Georgia's Prompt Pay Act leaves out residential property of 12 or fewer units (O.C.G.A. § 13-11-10)."
    elif owner == "small_local":
        excluded = "No prompt pay dates: Georgia's Prompt Pay Act leaves out counties under 10,000 people and cities under 2,500 (O.C.G.A. § 13-11-2)."
    elif owner == "federal":
        excluded = "No prompt pay dates: Georgia's Prompt Pay Act doesn't mention federal owners, so Duracash works out none for a federal job."
    elif saved.get("before_1995"):
        excluded = "No prompt pay dates: Georgia's Prompt Pay Act leaves out contracts made before January 1, 1995 (O.C.G.A. § 13-11-11)."
    else:
        excluded = ""
    missing = []
    if not excluded:
        if not code:
            missing.append({"key": "state", "label": unsure or "the state the job is in"})
        if not hired:
            missing.append({"key": "hired", "label": "who hired you"})
        if not prop:
            missing.append({"key": "property", "label": "the kind of property"})
        if not owner:
            missing.append({"key": "owner", "label": "which kind of public owner it is" if owner_public else "who owns the property"})
        if saved.get("replaces_act") and saved.get("pay_terms") != "days" and not _terms_days(payer):
            missing.append({"key": "contract_days", "label": "how many days your contract gives them to pay"})
    return {"state": code, "state_unsure": bool(unsure), "hired": hired, "hired_from": hired_from, "property": prop, "property_from": prop_from, "owner": owner,
            "owner_from": owner_from, "owner_public": owner_public, "saved": saved, "excluded": excluded, "missing": missing}


# ---------- the notice on the pay app ----------

def notice_text(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any]) -> str:
    """The notice line this pay app's PDF carries, or "". One that went carries what was printed when
    it went and nothing else, whatever the setting is now. A draft carries it when the setting is on,
    the job is in Georgia and isn't left out of the Act, and Duracash's PDF is what the client gets."""
    from domain import DRAFT_STATUSES
    if invoice.get("status") not in DRAFT_STATUSES:
        return str((invoice.get("prompt_pay_notice") or {}).get("text") or "")
    if (state.get("company") or {}).get(NOTICE_SETTING) is not True or invoice.get("imported"):
        return ""
    f = facts(state, job)
    if f["state"] != "GA" or f["excluded"]:
        return ""
    import gcforms   # the client's own form in place of Duracash's PDF: the line wouldn't go with it
    if gcforms.send_mode(state, job.get("payer_id", "")) == "theirs" and any(gcforms.active(state, job.get("payer_id", ""), t) for t in gcforms.PAYAPP_TYPES):
        return ""
    return NOTICE_LINE


def keep_notice(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], at: str) -> None:
    """As a pay app goes out (domain.approve_and_send, while it is still a draft): the notice it carries."""
    text = notice_text(state, job, invoice)
    invoice.pop("prompt_pay_notice", None)
    if text:
        invoice["prompt_pay_notice"] = {"text": text, "at": at}


# ---------- one pay app ----------

def _contract_due(f: dict[str, Any], invoice: dict[str, Any], trigger: date | None) -> dict[str, Any] | None:
    """The contract's own payment date: {due, words}, or None when it sets none (or it isn't known yet).
    A date typed here isn't moved off a weekend: that is Georgia's rule for a statute, not the contract's."""
    from domain import sent_day
    terms, sub = f["saved"], f["hired"] != "owner"
    if terms.get("pay_terms") == "none":
        return None
    if terms.get("pay_terms") == "days":
        days = int(terms["contract_days"])
        if sub and terms.get("contract_from") == "paid":
            start, since = trigger, "the day they were paid"
        elif sub:
            start, since = liens._day(sent_day(invoice)), "the day the pay app went"
        else:
            start, since = trigger, "the day they received the pay app"
        return {"from": "job", "due": start + timedelta(days=days), "words": f"Your contract: {days} day{'' if days == 1 else 's'} from {since}, {_short(start)}."} if start else None
    due = liens._day(invoice.get("due_on"))
    return {"from": "client", "due": due, "words": "The payment due date printed on the pay app, from the client's payment terms. "
                                 "One that falls on a weekend or holiday is the next business day. "
                                 "If this job's contract sets its own payment days, they come first. Add them on the job page."} if due else None


def _paid_on(job: dict[str, Any], invoice: dict[str, Any]) -> date | None:
    from domain import paydate
    return paydate._paid_on(job, invoice)


def _covered_on(job: dict[str, Any], invoice: dict[str, Any], target: int) -> date | None:
    """The day a paid pay app's payments first came to `target`, what was owed by the due date; the last
    payment's day when they never did (a short pay accepted)."""
    from domain import paydate
    total = 0
    for day, cents in sorted((paydate._day(p.get("matched_at")), p["amount_cents"]) for p in job.get("payments", []) if p.get("invoice_id") == invoice.get("id") and p.get("matched_at")):
        total += cents
        if total >= target:
            return day
    return _paid_on(job, invoice)


def _left_words(sub: bool, before_held: int, paid_cents: int | None) -> str:
    """Why nothing is left to pay by the due date, from what the person entered. Never "nothing is owed":
    whether the rest is outside the Act is a question for an attorney."""
    if before_held > 0:
        return "Nothing is past due by what you entered: all of what is unpaid is held back or disputed."
    if sub and paid_cents == 0:
        return "Nothing is past due by what you entered: they have not been paid for this work."
    return "Nothing is past due by what you entered: they have passed on all they were paid for this work."


def picture(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], today: date, f: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """One pay app's prompt pay picture, or None for one that hasn't gone (or was billed before
    Duracash). status: excluded, ask (something isn't answered), not_started, running (not due yet),
    late, nothing_left (unpaid, but by what was entered nothing is payable by the due date),
    paid_on_time or paid_late. left_cents is what is payable by the due date and unpaid: the reminder
    asks for that and no more. today is the person's own day. Dates are ISO strings."""
    from domain import WENT_OUT, _owed_on, money, received_for, sent_day
    if invoice.get("status") not in WENT_OUT or invoice.get("imported"):
        return None
    f = f or facts(state, job)
    entered = invoice.get("prompt_pay") or {}
    out: dict[str, Any] = {"status": "", "why": "", "entered": entered, "sent_on": sent_day(invoice), "notice": "", "reasons": [], "cites": [],
                           "days_late": 0, "interest_cents": 0, "interest_why": "", "interest_only_if": "", "base_cents": 0, "left_cents": 0, "reminder": ""}
    # Submitted another way (domain/another_way.py), the client may have seen only a portal's own form:
    # the line on Duracash's PDF doesn't say the notice reached them, so a person ticks that it did.
    printed = (invoice.get("prompt_pay_notice") or {}).get("text") and not invoice.get("submitted")
    out["notice"] = "printed" if printed else "said" if entered.get("notice") else ""
    settled = invoice["status"] == "paid"
    if f["excluded"]:
        return {**out, "status": "excluded", "why": f["excluded"]}
    if f["missing"]:
        return None if settled else {**out, "status": "ask", "missing": f["missing"]}
    hired, terms = f["hired"], f["saved"]
    sub, replaces, typed_days = hired != "owner", bool(terms.get("replaces_act")), terms.get("pay_terms") == "days"
    release = bool(invoice.get("retainage_release"))
    if release and not sub:
        return {**out, "status": "excluded", "why": "No prompt pay dates: this pay app bills retainage the owner held, which has its own rules. Duracash doesn't work those out."}
    out["hired"] = hired
    trigger = liens._day(entered.get("paid_on" if sub else "received_on"))
    contract = _contract_due(f, invoice, trigger)
    clause = PAY_CLAUSES.get(terms.get("pay_clause") or "") if sub else None
    if replaces and not contract and not typed_days:
        return None if settled else {**out, "status": "ask", "missing": [{"key": "contract_days", "label": "how many days your contract gives them to pay"}]}
    # A contract that replaces the Act, with a date that waits on nobody's answer: that date is the clock.
    alone = bool(replaces and contract and not clause)
    if settled and not ((trigger or alone) and _paid_on(job, invoice)):
        return None   # paid, and nobody said when the clock started (or the payment has no date): nothing to work out or ask
    owed, received, held, paid_cents = _owed_on(job, invoice), received_for(job, invoice), int(entered.get("withheld_cents") or 0), entered.get("paid_cents")
    if contract:
        out["contract"] = {"due": contract["due"].isoformat(), "words": contract["words"], "from": contract["from"]}
    if not trigger and not alone:
        out["status"], out["why"] = "not_started", NOT_STARTED["sub" if sub else "owner"]
        if not replaces:
            out["reasons"].append("The 10 days run from the day your client's bank got the money for this work, not from the day you sent the pay app "
                                  "(O.C.G.A. §§ 13-11-2, 13-11-4(b))." if sub else
                                  "The 15 days run from the day the owner, or their architect or engineer, received the pay app (O.C.G.A. § 13-11-4(a)).")
        elif not contract:
            out["reasons"].append(f"Your contract counts its days from the day they {'were paid' if sub else 'received the pay app'}, so nothing is called late until you enter it.")
        if clause:
            out["reasons"].append(f"Your contract says {clause.lower()}, so nothing is called late until you enter the day they were paid.")
        if sub and paid_cents == 0:
            out["reasons"].append("You entered that they have not been paid for this work.")
        out["left_cents"] = max(0, owed - held)
        out["reminder"] = reminder(state, job, invoice, out, owed)
        return out

    statute = None if replaces else statutory_due(hired, trigger)
    if statute:
        days = STATUTE_DAYS[hired]
        out["statute"] = {"due": statute["due"].isoformat(), "raw": statute["raw"].isoformat(), "moved": statute["moved"], "days": days,
                          "note": _moved_words(days, statute) if statute["moved"] else ""}
        out["cites"].append("O.C.G.A. § 13-11-6" if release else CITE_DUE[hired])
        if statute["moved"]:
            out["cites"].append("O.C.G.A. § 1-3-1(d)(3)")
    due = contract["due"] if contract else statute["due"]
    out["due_from"] = ("client_terms" if contract["from"] == "client" else "contract") if contract else "statute"
    if contract and clause:
        # A pay-when-paid contract isn't broken before they are paid: never late before the Act's own date.
        floor = statute["due"] if statute else trigger
        if due < floor:
            due, out["due_from"] = floor, "clause"
            out["reasons"].append(f"Your contract says {clause.lower()}, and its date came first, so days late count from the later date.")
    went = liens._day(out["sent_on"])
    if sub and trigger and went and trigger < went and paid_cents != 0:
        out["early"] = (f"This pay app went {_short(went)}, after they were paid. Days late and interest never count a day before it went. "
                        "It isn't clear how the days run when the money comes first: ask a Georgia attorney.")
    if went and due < went:
        due, out["due_from"] = went, "went"
    out["due"] = due.isoformat()

    # What is payable by that date. Under the Act, and a contract tied to their being paid, a sub is owed
    # what they were paid for its work and no more; a contract's own date stands without that. What is
    # held back or disputed isn't called late either way.
    capped = sub and paid_cents is not None and bool(not contract or clause or (typed_days and terms.get("contract_from") == "paid"))
    payable = min(invoice["amount_cents"], paid_cents) if capped else invoice["amount_cents"]
    target = max(0, payable - held)
    out["left_cents"] = 0 if settled else min(owed, max(0, target - received))
    as_of = (_covered_on(job, invoice, target) if target else _paid_on(job, invoice)) if settled else today
    out["as_of"], out["days_late"] = as_of.isoformat(), max(0, (as_of - due).days) if (target if settled else out["left_cents"]) else 0
    out["status"] = (("paid_late" if out["days_late"] else "paid_on_time") if settled else "late" if out["days_late"]
                     else "running" if out["left_cents"] else "nothing_left")
    if out["status"] == "nothing_left":
        out["why"] = _left_words(sub, payable - received, paid_cents)
    out["reasons"] += _reasons(f, out, statute, contract, trigger, release, entered, capped and paid_cents < invoice["amount_cents"], settled)
    if out["days_late"]:
        _interest(out, terms, statute, contract, due, trigger, as_of, owed, received, entered, sub, settled)
    if out["status"] == "late":
        out["reminder"] = reminder(state, job, invoice, out, owed)
    if received and not settled:
        out["reasons"].append(f"{money(received)} was accepted already. Interest on that part has likely ended.")
    return out


def _reasons(f, out, statute, contract, trigger, release, entered, part, settled) -> list[str]:
    """What the due date rests on, in short sentences."""
    from domain import money
    terms, hired, said = f["saved"], f["hired"], []
    if contract:
        said.append(contract["words"] + (" The Act's date is only a reference." if statute else ""))
    if statute:
        said.append(f"{'The Act' if contract else 'Due'}: {STATUTE_DAYS[hired]} days from {_short(trigger)}, the day "
                    + ("they received the pay app." if hired == "owner" else "their bank got the retainage for this work." if release else "their bank got the money for this work."))
        if not contract:
            said.append("This rests on your contract setting no payment days of its own." if terms.get("pay_terms") == "none"
                        else "If your contract sets its own payment days, they come first. Add them on the job page.")
    else:
        said.append("You said the contract replaces the Prompt Pay Act, so the Act's date isn't shown.")
    if hired == "owner":
        said.append("This assumes the work was done as the contract asks.")
    else:
        said.append("This assumes your work and the contract's conditions for payment were met, like waivers, insurance or a bond."
                    + (" Retainage also needs half of your contract's work in place (O.C.G.A. § 13-11-6)." if release else ""))
        if terms.get("pay_clause") == "if_paid":
            said.append("Your contract says pay if paid. Georgia courts have enforced a clear clause like that when the owner never paid.")
    if part:
        said.append(f"You entered that they were paid {money(entered['paid_cents'])} for this work. Nothing past that is called late.")
    if entered.get("withheld_cents"):
        said.append(f"{money(entered['withheld_cents'])} {'was' if settled else 'is'} held back or disputed{': ' + entered['withheld_why'] if entered.get('withheld_why') else ''}. "
                    "It isn't called late, and it is left out of the interest.")
    return said


def _interest(out, terms, statute, contract, due, trigger, as_of, owed, received, entered, sub, settled) -> None:
    """The interest estimate on a late pay app, or why there is none."""
    from domain import money
    if settled:
        out["interest_why"] = "Paid. Interest on a payment you accepted has likely ended (O.C.G.A. § 13-11-7(a))."
        return
    if terms.get("replaces_act"):
        out["interest_why"] = "No interest is worked out: you said the contract replaces the Prompt Pay Act."
        return
    if not out["notice"]:
        out["interest_why"] = ("$0 under the Act: it needs a notice about interest given with the pay app (O.C.G.A. § 13-11-7(a)), "
                               "and none is recorded for this one.")
        return
    base, paid_cents = owed, entered.get("paid_cents") if sub else None
    if paid_cents is not None:
        # What they were paid for this work and haven't passed on, when that is less than what is owed.
        base = min(owed, max(0, paid_cents - received))
    had = base
    base = out["base_cents"] = max(0, base - int(entered.get("withheld_cents") or 0))
    since = due
    if contract and statute and sub and due < trigger:
        since = statute["due"]   # no interest for days before they had the money
        out["reasons"].append(f"They weren't paid until {_short(trigger)}, so interest counts from the Act's date, {_short(since)}.")
    since = max(since, liens._day(out["sent_on"]) or since)   # never a day before the pay app went
    own = terms.get("rate_bp")
    rate, per = (int(own), terms.get("rate_per") or "month") if own is not None else (STATUTE_RATE_BP, "month")
    out["interest_cents"] = interest_cents(base, since, as_of, rate, per)
    out["interest_from"] = (since + timedelta(days=1)).isoformat()
    out["rate_words"] = f"{_pct(rate)} {RATE_PER[per]}" + (", from your contract" if own is not None else "")
    out["cites"].append("O.C.G.A. § 13-11-7(b)" if contract or own is not None else "O.C.G.A. § 13-11-7(a)")
    if not rate:
        out["interest_why"] = "Your contract sets the late interest at 0%, so none is estimated."
    elif not base:
        out["interest_why"] = ("All of what is unpaid is held back or disputed, so no interest is estimated." if had else
                               "By what you entered, they have not been paid for this work, so no interest is estimated." if paid_cents == 0 else
                               "Nothing they were paid for this work is left to pay, so no interest is estimated.")
    elif not out["interest_cents"]:
        out["interest_why"] = "No interest yet."
    else:
        out["interest_why"] = (f"Estimate: {out['rate_words']} on {money(base)}, whole months plus the days left over, not compounded.")
        if contract and own is None:
            whose = "the client's payment terms" if contract["from"] == "client" else "your contract's payment days"
            out["interest_only_if"] = f"only if they broke {whose} willfully"
            out["interest_why"] += f" {whose[0].upper() + whose[1:]} come with no rate, so the Act's 1% is {out['interest_only_if']}."
        if sub and paid_cents is None:
            out["interest_why"] += " It assumes they were paid in full for this work."


# ---------- the reminder to copy ----------

def reminder(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], pic: dict[str, Any], owed: int) -> str:
    """Words to copy into a message to the client. Duracash never sends them. Polite: no interest, no
    law, no threat, just the pay app, the amount and a question. The amount leaves out what is held back
    or disputed and, once late, anything they weren't paid for this work; "" when that is nothing."""
    from domain import _day_words, money
    payer = _payer(state, job)
    hello = f"Hi {payer.get('approver') or payer.get('name') or 'there'},"
    left = pic["left_cents"]
    if left <= 0:
        return ""
    about = f"I'm checking on {f'{money(left)} of ' if left < owed else ''}{invoice['number']} for {job.get('name', '')}{'' if left < owed else f', {money(owed)}'}"
    if pic["status"] == "late":
        body = f"{about}. We have {'that' if left < owed else 'it'} as due {_day_words(pic['due'])}. When can we expect the payment? If you need anything from us, just let me know."
    elif pic.get("hired") == "owner":
        body = f"{about}, sent {_day_words(pic['sent_on'])}. Could you tell me what day you received it, and if you need anything from us?"
    else:
        body = f"{about}, sent {_day_words(pic['sent_on'])}. Have you been paid for this work yet, and if so, on what day? If you need anything from us, just let me know."
    return f"{hello}\n\n{body}\n\nThank you,\n{(state.get('company') or {}).get('name', '')}".rstrip()


# ---------- what the pages show ----------

def words() -> dict[str, Any]:
    """The lists the job page's questions offer and the note, once per page load (light_snapshot)."""
    return {"not_legal_advice": NOT_LEGAL_ADVICE, "notice_line": NOTICE_LINE, "hired": list(HIRED.items()), "property": list(PROPERTY.items()),
            "owner": list(OWNERS.items()), "contract_from": list(CONTRACT_FROM.items()),
            "pay_clause": list(PAY_CLAUSES.items()), "rate_per": list(RATE_PER.items())}


def add_view(state: dict[str, Any], job: dict[str, Any], view: dict[str, Any], today: date | None = None) -> None:
    """Put "prompt_pay_view" on a job as the app is sent it, and on each of its pay apps that went."""
    from datetime import datetime, timezone
    today = today or datetime.now(timezone.utc).date()
    f = facts(state, job)
    view["prompt_pay_view"] = {**f, "terms_days": _terms_days(_payer(state, job))}
    stored = {i.get("id"): i for i in job.get("invoices", [])}
    for inv in view.get("invoices", []):
        pic = picture(state, job, stored.get(inv.get("id"), inv), today, f)
        if pic:
            inv["prompt_pay_view"] = pic


def dashboard_rows(state: dict[str, Any], job: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """One To Do row for a job with a pay app really late: its due date gone by, with the day its
    clock started entered. It says no date and no interest (the pay app's page does, with the note).
    In the daily email once: the first morning it is late, or the morning after someone entered what
    made it late (that day's email had gone). Dismissing it covers every pay app it named (covers);
    it comes back when one that wasn't named goes late, or a named one went again or has a new due date."""
    f = facts(state, job)
    if f["excluded"] or f["missing"]:
        return []
    late = [(inv, pic) for inv in job.get("invoices", []) for pic in [picture(state, job, inv, today, f)] if pic and pic["status"] == "late"]
    if not late:
        return []
    seen = {}
    for key, kept in (state.get("dismissed_rows") or {}).items():
        if key.startswith(f"{KIND}:{job['id']}:"):
            seen.update((kept or {}).get("covers") or {})
    fresh = [(i, p) for i, p in late if seen.get(i["id"]) != _mark(p)]
    if not fresh:
        return []
    inv, pic = max(fresh, key=lambda x: x[1]["due"])
    from domain import _pay_app_list
    first, known = liens._day(pic["due"]) + timedelta(days=1), liens._day((inv.get("prompt_pay") or {}).get("entered_on"))
    part = pic["left_cents"] < inv["amount_cents"]
    names = _pay_app_list([i for i, _ in late])
    return [{"rank": 3.5, "kind": KIND, "label": "Past due", "tone": "amber",
             "text": f"{'Part of ' if part and len(late) == 1 else ''}{names} {'is' if len(late) == 1 else 'are'} past due by the dates you entered, and not paid.",
             "note": "Estimated date, not legal advice", "due": "", "invoice_id": inv["id"],
             "digest_on": max(first, known + timedelta(days=1) if known else first).isoformat()}]


def _mark(pic: dict[str, Any]) -> str:
    """What a dismissal was for: the pay app as it went that day, due that day."""
    return f"{pic['sent_on']}|{pic['due']}"


def _late(state: dict[str, Any], job: dict[str, Any], today: date) -> dict[str, str]:
    """{pay app id: its mark} for each pay app on the job that is late now."""
    f = facts(state, job)
    pics = {i["id"]: picture(state, job, i, today, f) for i in job.get("invoices", [])}
    return {k: _mark(p) for k, p in pics.items() if p and p["status"] == "late"}


def late_now(state: dict[str, Any], job: dict[str, Any], today: date) -> dict[str, str]:
    """What is late before a change to the answers, for mark_newly_late after it."""
    return _late(state, job, today)


def mark_newly_late(state: dict[str, Any], job: dict[str, Any], before: dict[str, str], today: date) -> None:
    """Late from the answers just saved: known today, so tomorrow's email says so."""
    after = _late(state, job, today)
    for inv in job.get("invoices", []):
        if after.get(inv["id"]) and after[inv["id"]] != before.get(inv["id"]):
            inv.setdefault("prompt_pay", {})["entered_on"] = today.isoformat()


def late(state: dict[str, Any], job: dict[str, Any], today: Any = None) -> dict[str, str]:
    """The pay apps late now, by the person's own day: what payment_off is told from before."""
    import domain
    return _late(state, job, date.fromisoformat(domain.local_today(today)))


def payment_off(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], before: dict[str, str], today: Any = None) -> None:
    """A payment came off (domain/takeoff.py). When that is what made the pay app late, the To Do row
    comes back though it was dismissed, and the daily email says so once more, as set_dates does; one
    already late, and maybe dismissed, stays as it was."""
    import domain
    now = late(state, job, today).get(invoice["id"])
    if not now or now == before.get(invoice["id"]):
        return
    invoice.setdefault("prompt_pay", {})["entered_on"] = domain.local_today(today)
    for key, kept in (state.get("dismissed_rows") or {}).items():
        if key.startswith(f"{KIND}:{job['id']}:"):
            ((kept or {}).get("covers") or {}).pop(invoice["id"], None)


def covers(state: dict[str, Any], job: dict[str, Any], today: date) -> dict[str, str]:
    """What dismissing the job's row now covers (domain.dismiss_row): every late pay app it names."""
    return _late(state, job, today)


# ---------- saving ----------

def _text(body: dict[str, Any], key: str) -> str:
    value = body.get(key)
    return " ".join(value.split()) if isinstance(value, str) else ""


def _pick(body: dict[str, Any], key: str, options: dict[str, str], errors: dict[str, str]) -> str:
    value = _text(body, key)
    if value and value not in options:
        errors[key] = "Pick one of these."
    return value


def _past_day(body: dict[str, Any], key: str, today: date, sent: str, errors: dict[str, str], early_ok: bool | None = None) -> str:
    """A day gone by, "" when blank. Before the pay app went: refused, unless early_ok, the person's
    word that the money was for this work (None: a day that can't be early)."""
    raw = _text(body, key)
    if not raw:
        return ""
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        errors[key] = "Enter it as a date."
        return ""
    if day > today:
        errors[key] = "Enter today or an earlier day."
    elif sent and day.isoformat() < sent:
        if early_ok is None:
            errors[key] = f"That is before this pay app went, {_short(date.fromisoformat(sent))}. Enter the day for this pay app."
        elif not early_ok:
            errors[key] = f"That is before this pay app went, {_short(date.fromisoformat(sent))}. If the money was for this work, tick the box that says so and save again."
    return day.isoformat()


def _cents(body: dict[str, Any], key: str, errors: dict[str, str]) -> int | None:
    """Whole cents; None for a blank box, which isn't $0."""
    value = body.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10**12:
        errors[key] = "Enter the amount in dollars, like 9,500."
        return None
    return value


def set_terms(state: dict[str, Any], job_id: str, body: dict[str, Any], actor: str = "owner", today: date | None = None) -> dict[str, Any]:
    """Save the answers about a job and its contract. A blank answer goes back to what the job says."""
    import domain
    from datetime import datetime, timezone
    job = domain._open_job(state, job_id)
    today = today or datetime.now(timezone.utc).date()
    if not body:   # the form always sends its boxes: nothing at all isn't "clear every answer"
        raise domain.GateError("Answer at least one question.")
    errors: dict[str, str] = {}
    out: dict[str, Any] = {"hired": _pick(body, "hired", HIRED, errors), "property": _pick(body, "property", PROPERTY, errors),
                           "owner": _pick(body, "owner", OWNERS, errors), "pay_terms": _pick(body, "pay_terms", PAY_TERMS, errors),
                           "pay_clause": _pick(body, "pay_clause", PAY_CLAUSES, errors)}
    if out["pay_terms"] == "days":
        raw = str(body.get("contract_days") if body.get("contract_days") is not None else "").strip()
        if not re.fullmatch(r"\d{1,3}", raw) or not 1 <= int(raw) <= MAX_CONTRACT_DAYS:
            errors["contract_days"] = f"Enter the days, 1 to {MAX_CONTRACT_DAYS}, like 30."
        else:
            out["contract_days"] = int(raw)
        out["contract_from"] = _pick(body, "contract_from", CONTRACT_FROM, errors) or "payapp"
    elif str(body.get("contract_days") or "").strip():
        errors["contract_days"] = "Clear the days, or untick that it sets none."
    raw = str(body.get("rate") if body.get("rate") is not None else "").strip().rstrip("%").strip()
    if raw:
        found = re.fullmatch(r"(\d{0,3})(?:\.(\d{1,2}))?", raw)
        bp = int(found.group(1) or 0) * 100 + int((found.group(2) or "").ljust(2, "0") or 0) if found and raw != "." else -1
        if not 0 <= bp <= 10_000:
            errors["rate"] = "Enter a percent, like 1.5."
        else:
            out["rate_bp"], out["rate_per"] = bp, _pick(body, "rate_per", RATE_PER, errors) or "month"
    for key in ("replaces_act", "before_1995"):
        if body.get(key) in (True, "1"):
            out[key] = True
    if errors:
        raise domain.GateError("Not saved.", fields=errors)
    before = _late(state, job, today)
    job["prompt_pay"] = {**{k: v for k, v in out.items() if v != ""}, "updated_at": domain.utcnow(), "updated_by": actor}
    # The lien dates' copy of who hired you, from before the two pages shared it, follows.
    lien = ((state.get("compliance") or {}).get("liens") or {}).get(job_id)
    if lien and lien.get("tier") in HIRED:
        lien["tier"] = out["hired"]
    if lien and out["owner"]:
        lien.pop("public", None)
        lien["tier"] = "" if lien.get("tier") == "public" else lien.get("tier", "")
    mark_newly_late(state, job, before, today)
    domain.audit(state, job_id, "prompt_pay_terms", f"{actor} updated the prompt pay answers on {job['name']}.", actor)
    return job


def confirm_after_paid(state: dict[str, Any], job_id: str, days: Any, actor: str = "owner", today: date | None = None) -> dict[str, Any]:
    """New job's confirmed line from an imported contract: paid within `days` days after the client is
    paid. The other answers stay blank; that wording alone doesn't say what happens if the client never is."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_CONTRACT_DAYS:
        import domain
        raise domain.GateError("Not saved.", fields={"after_paid_ok": f"Enter the days, 1 to {MAX_CONTRACT_DAYS}, on the job page."})
    return set_terms(state, job_id, {"pay_terms": "days", "contract_days": days, "contract_from": "paid"}, actor, today)


def set_dates(state: dict[str, Any], job_id: str, invoice_id: str, body: dict[str, Any], actor: str = "owner", today: date | None = None) -> dict[str, Any]:
    """Save what the person knows about one pay app that went: the day the client was paid for it and
    how they know, how much of it was for this work, or the day the owner received it; what is held
    back or disputed; and whether the notice about interest went with it another way."""
    import domain
    from datetime import datetime, timezone
    job = domain._open_job(state, job_id)
    invoice = next((i for i in job["invoices"] if i["id"] == invoice_id), None)
    if not invoice or invoice.get("status") not in domain.WENT_OUT or invoice.get("imported"):
        raise domain.GateError("Pick a pay app that has gone out.")
    today = today or datetime.now(timezone.utc).date()
    errors: dict[str, str] = {}
    sent, sub = domain.sent_day(invoice), facts(state, job)["hired"] != "owner"
    out: dict[str, Any] = {}
    if sub:
        early_ok = body.get("paid_early") in (True, "1")
        out["paid_on"] = _past_day(body, "paid_on", today, sent, errors, early_ok)
        out["paid_how"], out["paid_cents"] = _text(body, "paid_how")[:TEXT_MAX], _cents(body, "paid_cents", errors)
        if out["paid_on"] and not out["paid_how"]:
            errors["paid_how"] = "Enter how you know, like: their office told us by phone."
        if out["paid_cents"] and not out["paid_on"] and "paid_on" not in errors:
            errors["paid_on"] = "Enter the day their bank got it."
        if out["paid_on"] and sent and out["paid_on"] < sent:
            out["paid_early"] = early_ok
    else:
        out["received_on"] = _past_day(body, "received_on", today, sent, errors)
    out["withheld_cents"] = _cents(body, "withheld_cents", errors)
    if out["withheld_cents"]:
        out["withheld_why"] = _text(body, "withheld_why")[:TEXT_MAX]
    if body.get("notice") in (True, "1"):
        out["notice"] = True
    if errors:
        raise domain.GateError("Not saved.", fields=errors)
    was, key = invoice.get("prompt_pay") or {}, "paid_on" if sub else "received_on"
    before = _late(state, job, today).get(invoice_id)
    # A 0 is an answer, kept; a blank isn't.
    invoice["prompt_pay"] = {**{k: v for k, v in out.items() if v or (v == 0 and v is not False)}, "updated_at": domain.utcnow(), "updated_by": actor}
    after = _late(state, job, today).get(invoice_id)
    # The day it was known: kept, unless the clock's day changed or this is what made it late.
    if (out.get(key) or "") != (was.get(key) or "") or (after and after != before):
        invoice["prompt_pay"]["entered_on"] = today.isoformat()
    elif was.get("entered_on"):
        invoice["prompt_pay"]["entered_on"] = was["entered_on"]
    said = ""
    if out.get(key):
        said = (f": {domain._payer(state, job['payer_id'])['name']} was paid {_short(date.fromisoformat(out[key]))} ({out['paid_how']})" if sub
                else f": they received it {_short(date.fromisoformat(out[key]))}")
    domain.audit(state, job_id, "prompt_pay_dates", f"{actor} updated the prompt pay dates on {invoice['number']}{said}.", actor)
    return job
