"""Where a job stands and the facts around it (Stephen's Oct 29 review, jobs-clients stream):
the client's type (J2), the job's start date (J8), its stage and key monthly dates (J7), and
each client's jobs for the Client playbook (S10, S11).

Imported at the bottom of domain/__init__.py (from .jobinfo import *). Helpers from domain are
imported inside each function, so the two modules never import each other at load time.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

__all__ = [
    "CLIENT_TYPES", "client_type_role", "client_type_of", "START_BACK_DAYS", "START_AHEAD_DAYS", "parse_start_date", "parse_end_date",
    "local_today", "own_day", "earliest_day", "sent_day", "job_started_on", "JOB_STAGES", "job_stage", "job_key_dates", "payer_jobs", "payer_extras",
    "RETAINAGE_BY_TYPE", "default_retainage_pct", "public_retainage_notice", "us_federal_holidays", "is_business_day", "business_day_on_or_before",
    "business_day_on_or_after", "next_payapp_due", "pay_period", "period_end_day", "PERIOD_END_MAX",
]

# Client type (J2): six kinds of client ("Other" added 10 Nov 2026, Stephen), each mapped onto the two sets of defaults the app
# already has (the paperwork a new client starts with, follow-up and approval days). The payer
# keeps role "GC" or "Owner" as before; client_type is the finer word shown on the page.
CLIENT_TYPES: dict[str, tuple[str, str]] = {
    "gc": ("General contractor", "GC"),
    "owner": ("Owner or developer", "Owner"),
    "homeowner": ("Homeowner", "Owner"),
    "sub": ("Another subcontractor (you are a lower tier)", "GC"),
    "public": ("Public agency", "Owner"),
    "other": ("Other", "Owner"),
}


def client_type_role(client_type: Any) -> str | None:
    """"GC" or "Owner" for a client type, or None when it isn't one."""
    entry = CLIENT_TYPES.get(str(client_type or ""))
    return entry[1] if entry else None


# The retainage a client usually holds (round 1, item 1): 10% for a general contractor and a
# higher-tier sub, none for an owner or homeowner, unless the client playbook says. A public agency has
# no usual figure (Dec 24): Georgia caps most state and local contracts at 5%, and many hold none, so
# New job asks.
RETAINAGE_BY_TYPE = {"gc": 10, "public": None, "sub": 10}
PUBLIC_RETAINAGE_MAX = 5   # percent, O.C.G.A. 13-10-80 (docs/georgia-prompt-pay.md)


def default_retainage_pct(payer: dict[str, Any] | None) -> int | None:
    """The retainage percent a new job for this client starts at: the client playbook's "Usual
    retainage %" when it has one, else its type's; None when it has to be asked."""
    payer = payer or {}
    saved = payer.get("retainage_pct")
    if isinstance(saved, int) and not isinstance(saved, bool):
        return saved
    return RETAINAGE_BY_TYPE.get(client_type_of(payer), 0)


def public_retainage_notice(state: dict[str, Any], job: dict[str, Any]) -> str:
    """What to say where a Georgia state or local job holds more than 5% (the job's percent, a schedule
    line's or the open draft's own), or "". It names the rule and its exceptions; the rate stays theirs."""
    import jobowner
    from domain import DRAFT_STATUSES, job_state
    typed = (((state.get("compliance") or {}).get("liens") or {}).get(job["id"]) or {}).get("state")
    who = jobowner.owner(state, job)
    if (typed or job_state(job)) != "GA" or not (who["owner"] in jobowner.STATE_OR_LOCAL or who["public"] and not who["owner"]):
        return ""
    rates = [job.get("retainage_pct"), *(l.get("retainage_pct") for l in (job.get("sov") or {}).get("lines") or []),
             *(i.get("retainage_pct_override") for i in job.get("invoices", []) if i.get("status") in DRAFT_STATUSES)]
    most = max((int(r) for r in rates if isinstance(r, (int, float)) and not isinstance(r, bool)), default=0)
    if most <= PUBLIC_RETAINAGE_MAX:
        return ""
    where = "On" if who["owner"] else "If the owner is the state or a local government: on"
    return (f"Retainage here is {most}%. {where} many Georgia state and local contracts, no more than {PUBLIC_RETAINAGE_MAX}% of each progress payment can be held back "
            "(O.C.G.A. 13-10-80). It doesn't cover state DOT road contracts, contracts made before July 1, 2022, or contracts of $250,000 or less, or 45 days or less, when awarded "
            "(since July 1, 2025; $150,000 before). Check your contract, and ask a Georgia attorney which contract's size counts. Duracash hasn't changed your rate.")


def client_type_of(payer: dict[str, Any]) -> str:
    """The payer's client type; one saved before there were types reads from its role."""
    saved = payer.get("client_type")
    if saved in CLIENT_TYPES:
        return saved
    return "gc" if payer.get("role") == "GC" else "owner"


# The job's start date (J8): a real day, no more than about 10 years back or 2 years ahead.
START_BACK_DAYS = 3653
START_AHEAD_DAYS = 731
START_MESSAGE = "Enter a start date in the last 10 years or the next 2, like 2026-10-30."


def parse_start_date(value: Any, today: date | None = None) -> str:
    """The start date as YYYY-MM-DD, or a GateError on the started_on box."""
    from domain import GateError
    text = str(value or "").strip()
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise GateError("Job not saved.", fields={"started_on": START_MESSAGE})
    today = today or datetime.now(timezone.utc).date()
    if not today - timedelta(days=START_BACK_DAYS) <= day <= today + timedelta(days=START_AHEAD_DAYS):
        raise GateError("Job not saved.", fields={"started_on": START_MESSAGE})
    return day.isoformat()


# The anticipated end date: a real day, on or after the start and no more than about 10 years ahead.
END_AHEAD_DAYS = 3653
END_MESSAGE = "Enter the anticipated end date as a day in the next 10 years, like 2027-03-31."


def parse_end_date(value: Any, start: str = "", refusal: str = "Job not saved.", today: date | None = None) -> str:
    """The anticipated end date as YYYY-MM-DD, or a GateError on its box. start is the job's start."""
    from domain import GateError
    try:
        day = datetime.strptime(str(value or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        raise GateError(refusal, fields={"anticipated_end_on": END_MESSAGE})
    if day > (today or datetime.now(timezone.utc).date()) + timedelta(days=END_AHEAD_DAYS):
        raise GateError(refusal, fields={"anticipated_end_on": END_MESSAGE})
    if start and day.isoformat() < start:
        raise GateError(refusal, fields={"anticipated_end_on": f"Enter an anticipated end date on or after the start date, {start}."})
    return day.isoformat()


def local_today(value: Any = "", now: datetime | None = None) -> str:
    """Today where the person is: the YYYY-MM-DD the page sends (its own date), when it is
    within a day of the server's UTC date (every time zone is); otherwise the UTC date. For the
    defaults dated "today" (a new job's start, a Diary entry's day), so a US evening, already
    tomorrow in UTC, isn't dated tomorrow (review C3)."""
    utc = (now or datetime.now(timezone.utc)).date()
    try:
        day = datetime.strptime(str(value or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return utc.isoformat()
    return day.isoformat() if abs((day - utc).days) <= 1 else utc.isoformat()


def own_day(value: Any) -> str:
    """The person's own day to keep with something dated now (a send, work marked done, a
    signature): the page's date when local_today would take it, else "" (no page said, or a day
    that can't be). What reads it then counts from the earliest day it could have been
    (earliest_day), so UTC's day is never kept as if it were theirs."""
    said = str(value or "").strip()
    return said if said and local_today(said) == said else ""


def sent_day(invoice: dict[str, Any]) -> str:
    """The day a pay app went, YYYY-MM-DD, wherever it is shown (format.js sentDay): the sender's
    own day (sent_on); for one from before that was kept, the day of its UTC time; "" if it hasn't
    gone. sent_at stays what sorts pay apps and works out what is late."""
    return str(invoice.get("sent_on") or invoice.get("sent_at") or "")[:10]


def earliest_day(at: Any) -> str:
    """The earliest day it could have been where the person was at a UTC time, YYYY-MM-DD ("" if
    it doesn't read): the day twelve hours before it. For a deadline counted from a time saved
    before the person's own day was kept: 01:30 UTC is still the evening before in every US time
    zone, and a deadline shown a day early is safe where a day late is not. A day with no time is
    that day."""
    text = str(at or "").strip().replace("Z", "+00:00")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return ""
    if len(text) == 10:
        return text
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when.astimezone(timezone.utc) - timedelta(hours=12)).date().isoformat()


def job_started_on(state: dict[str, Any], job: dict[str, Any]) -> str:
    """The saved start date, or for a job made before there was one, the day it was created
    (its create_job row in the activity log). Shown, not saved, until someone edits it."""
    if job.get("started_on"):
        return str(job["started_on"])
    row = next((a for a in state.get("audit", []) if a.get("job_id") == job.get("id") and a.get("action") == "create_job"), None)
    return str(row.get("at", ""))[:10] if row else ""


# J7: the stages a job moves through, in order, as the job page's line shows them.
JOB_STAGES = (
    ("started", "Started"),
    ("in_progress", "Work in progress"),
    ("payapp_out", "Pay app out"),
    ("approved", "Approved"),
    ("paid", "Paid"),
    ("work_done", "Work done"),
    ("retainage_released", "Retainage released"),
    ("finished", "Finished"),
)


def job_stage(job: dict[str, Any], money: dict[str, int] | None = None) -> dict[str, Any]:
    """{key, label, pct_billed, steps: [{key, label, state: done|current|next}]}: where the job is,
    from its work status, its pay apps' statuses and the retainage still open."""
    from domain import job_money, retainage_ever_held_cents
    m = money or job_money(job)
    live = [i for i in job.get("invoices", []) if i.get("status") != "void"]
    statuses = {i.get("status") for i in live}
    if job.get("closed"):
        key = "finished"
    elif job.get("work_status") == "complete":
        settled = m["outstanding_cents"] == 0 and m["unbilled_completed_cents"] == 0 and not statuses & {"draft", "awaiting_approval"}
        key = "retainage_released" if settled and retainage_ever_held_cents(job) > 0 and m["retainage_open_cents"] == 0 else "work_done"
    elif statuses & {"sent", "partial"}:
        key = "payapp_out"
    elif "approved" in statuses:
        key = "approved"
    elif "paid" in statuses:
        key = "paid"
    elif live or job.get("completed_value_cents"):
        key = "in_progress"
    else:
        key = "started"
    total = m["contract_total_cents"]
    billed = m["billed_cents"] + m["retainage_held_cents"]
    pct = round(billed * 100 / total) if total > 0 else 0
    at = [k for k, _ in JOB_STAGES].index(key)
    steps = [{"key": k, "label": label, "state": "done" if n < at else "current" if n == at else "next"}
             for n, (k, label) in enumerate(JOB_STAGES)]
    return {"key": key, "label": dict(JOB_STAGES)[key], "pct_billed": max(0, min(100, pct)), "steps": steps}


def _cutoff(day: int, year: int, month: int) -> date:
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day, last))


# ---------- business days (Stephen, Nov 26) ----------
# A computed date that lands on a weekend or a US federal holiday moves to a business day: a pay
# app's due date to the business day before (it has to be in by then), a payment's to the one after.

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The nth weekday (0 Monday) of a month; n = -1 is the last."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = _cutoff(31, year, month)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    """A fixed-date holiday on a Saturday is kept the Friday before; on a Sunday, the Monday after."""
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


_HOLIDAYS: dict[int, frozenset] = {}


def us_federal_holidays(year: int) -> frozenset:
    """The days US federal offices are closed in a year, as observed (5 U.S.C. 6103)."""
    if year not in _HOLIDAYS:
        days = {_observed(date(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3), _nth_weekday(year, 5, 0, -1),
                _observed(date(year, 6, 19)), _observed(date(year, 7, 4)), _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 10, 0, 2),
                _observed(date(year, 11, 11)), _nth_weekday(year, 11, 3, 4), _observed(date(year, 12, 25))}
        if date(year + 1, 1, 1).weekday() == 5:
            days.add(date(year, 12, 31))   # next New Year's Day, kept on this year's last Friday
        _HOLIDAYS[year] = frozenset(days)
    return _HOLIDAYS[year]


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in us_federal_holidays(d.year)


def business_day_on_or_before(d: date) -> date:
    while not is_business_day(d):
        d -= timedelta(days=1)
    return d


def business_day_on_or_after(d: date) -> date:
    while not is_business_day(d):
        d += timedelta(days=1)
    return d


def _as_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def next_payapp_due(state: dict[str, Any], job: dict[str, Any], payer: dict[str, Any] | None = None, today: date | None = None) -> date | None:
    """The day the job's next pay app is due to the client (their "pay apps due by day N"), or None.
    Never before the job starts: the first one falls in the billing cycle after the start date
    (Nov 26: a job started today with day 15 showed a due date before it began). On a weekend or
    a federal holiday it is the business day before."""
    from domain import _int_or
    today = today or datetime.now(timezone.utc).date()
    payer = payer if payer is not None else next((p for p in state.get("payers", []) if p["id"] == job.get("payer_id")), {})
    day = _int_or(payer.get("payapp_due_day"), 0)
    if not 1 <= day <= 31:
        return None
    started = _as_date(job_started_on(state, job))
    start = started or today
    y, m = min(start, today).year, min(start, today).month
    for _ in range(40):
        cut = _cutoff(day, y, m)
        due = business_day_on_or_before(cut)
        # The business day before can fall on or before the start (started Sat the 14th, day 15 a
        # Sunday: Fri the 13th), so that cycle is skipped too (Nov 27 audit).
        if cut > start and due >= today and (not started or due > started):
            return due
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return None


PERIOD_END_MAX = 31


def period_end_day(state: dict[str, Any], job: dict[str, Any], payer: dict[str, Any] | None = None) -> int:
    """The day of the month the job's pay period ends (its contract: "16th to the 15th" is 15).
    The job's own setting, else the client's pay app day, else the month's last day (31)."""
    from domain import _int_or
    own = _int_or(job.get("period_end_day"), 0)
    if 1 <= own <= PERIOD_END_MAX:
        return own
    payer = payer if payer is not None else next((p for p in state.get("payers", []) if p["id"] == job.get("payer_id")), {})
    day = _int_or(payer.get("payapp_due_day"), 0)
    return day if 1 <= day <= 31 else 31


def pay_period(state: dict[str, Any], job: dict[str, Any], payer: dict[str, Any] | None = None, today: date | None = None) -> dict[str, Any]:
    """The pay period the next pay app bills (Nov 26: the dates come from the contract): from the
    day after the last sent pay app's period, or the job's start, to the first period end on or
    after that; when that end has already gone by (a cycle was missed), to the most recent period
    end on or before today. {from, to, end_day}, dates as YYYY-MM-DD; to may be ahead of today."""
    from domain import DRAFT_STATUSES
    today = today or datetime.now(timezone.utc).date()
    end_day = period_end_day(state, job, payer)
    sent = [_as_date(i.get("period_to")) for i in job.get("invoices", []) if i.get("status") not in DRAFT_STATUSES and i.get("status") != "void"]
    sent = [d for d in sent if d]
    floor = (max(sent) + timedelta(days=1)) if sent else (_as_date(job_started_on(state, job)) or today)
    to = _cutoff(end_day, floor.year, floor.month)
    if to < floor:
        y, m = (floor.year + 1, 1) if floor.month == 12 else (floor.year, floor.month + 1)
        to = _cutoff(end_day, y, m)
    if to < today:
        # A cycle was missed (Nov 27): the pay app bills everything recorded up to the most recent
        # period end on or before today, not only the first period, which would leave the work
        # since then for later.
        latest = _cutoff(end_day, today.year, today.month)
        if latest > today:
            y, m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
            latest = _cutoff(end_day, y, m)
        to = max(to, latest)
    return {"from": floor.isoformat(), "to": to.isoformat(), "end_day": end_day}


def _day(value: Any) -> str:
    return str(value or "")[:10]


def _short(iso: str) -> str:
    d = _as_date(iso)
    return f"{d.strftime('%b')} {d.day}" if d else ""


def job_key_dates(state: dict[str, Any], job: dict[str, Any], payer: dict[str, Any] | None = None,
                  today: date | None = None) -> list[dict[str, str]]:
    """The job's dates that matter, oldest rule first ([{key, label, date}], dates as YYYY-MM-DD):
    its start, the client's pay app cutoffs this month and next (payapp_due_day), the last pay app
    sent, when payment is due and the next follow-up, the day it was marked done, the retainage
    asks, and the day it was finished. Only the ones that have a date are listed."""
    from domain import _int_or, follow_up_due, OPEN_FOR_PAYMENT, job_money
    today = today or datetime.now(timezone.utc).date()
    payer = payer if payer is not None else next((p for p in state.get("payers", []) if p["id"] == job.get("payer_id")), {})
    out: list[dict[str, str]] = []

    def add(key: str, label: str, value: Any) -> None:
        if value:
            out.append({"key": key, "label": label, "date": _day(value)})

    add("started", "Started", job_started_on(state, job))
    add("anticipated_end", "Anticipated end", job.get("anticipated_end_on"))
    day = _int_or(payer.get("payapp_due_day"), 0)
    live = [i for i in job.get("invoices", []) if i.get("status") != "void"]
    if 1 <= day <= 31 and not job.get("closed") and job.get("work_status") != "complete":
        # Never before the job starts (Nov 26), on a business day; the first is named as the first.
        start = _as_date(job_started_on(state, job))
        first = not any(i.get("sent_at") for i in live)
        nxt = today.month % 12 + 1
        for key, label, cut in (("cutoff_this", "Pay app due this month", _cutoff(day, today.year, today.month)),
                                ("cutoff_next", "Pay app due next month", _cutoff(day, today.year + (today.month == 12), nxt))):
            if start and business_day_on_or_before(cut) <= start:
                continue
            if business_day_on_or_before(cut) < today:
                continue   # gone by: next month's is the one to meet (Nov 27 audit)
            if first and not any(d["key"].startswith("cutoff") or d["key"] == "first_payapp" for d in out):
                key, label = key, "First pay app due"
            add(key, label, business_day_on_or_before(cut).isoformat())
        due = next_payapp_due(state, job, payer, today)
        if due and first and not any(d["label"] == "First pay app due" for d in out):
            add("first_payapp", "First pay app due", due.isoformat())
        period = pay_period(state, job, payer, today)
        add("period", f"Pay period ends (from {_short(period['from'])})", period["to"])
    sent = sorted(sent_day(i) for i in live if i.get("sent_at"))
    add("last_sent", "Last pay app sent", sent[-1] if sent else "")
    unpaid = [i for i in live if i.get("status") in OPEN_FOR_PAYMENT]
    due = sorted(_day(i.get("due_on")) for i in unpaid if i.get("due_on"))
    add("payment_due", "Payment due", due[0] if due else "")
    follow = follow_up_due(job, payer) if unpaid and not job.get("closed") else None
    add("follow_up", "Next follow-up", follow.date().isoformat() if follow else "")
    add("done", "Work finished", job.get("completed_on") or job.get("completed_at"))
    asked = job.get("last_retainage_chase_at")
    add("retainage_asked", "Retainage asked", asked)
    if asked and not job.get("closed") and job_money(job)["retainage_open_cents"] > 0:
        try:
            again = datetime.fromisoformat(str(asked)).date() + timedelta(days=_int_or(payer.get("follow_up_days"), 7))
            add("retainage_next", "Ask for retainage again from", again.isoformat())
        except ValueError:
            pass
    add("finished", "Finished", job.get("closed_at"))
    return out


def payer_jobs(state: dict[str, Any], payer_id: str) -> list[dict[str, Any]]:
    """Every job of a client, finished ones too (S10), for the Client playbook: the newest
    contract record's file, if any, so the card can link to it."""
    from domain import job_money
    out = []
    for job in state.get("jobs", []):
        if job.get("payer_id") != payer_id:
            continue
        contract = next((r for r in reversed(job.get("records", [])) if r.get("kind") == "contract" and r.get("file_ids")), None)
        out.append({
            "id": job["id"], "name": job.get("name", ""), "code": job.get("code", ""), "closed": bool(job.get("closed")),
            "contract_number": job.get("contract_number", ""), "contract_total_cents": job_money(job)["contract_total_cents"],
            "contract_record_id": contract["id"] if contract else "",
            "contract_file_id": contract["file_ids"][-1] if contract else "",
        })
    return out


def payer_extras(state: dict[str, Any], payer: dict[str, Any]) -> None:
    """What the Client playbook reads on each client besides its saved fields: its client type,
    and its paperwork list read the way the server reads it (S11). Its jobs, finished ones too,
    come from GET /api/payers/<id>/jobs when its card is opened, so the page load stays the
    size of the open work however many jobs a client had."""
    from domain import parse_packet_text, playbook_missing
    payer["playbook_missing"] = playbook_missing(payer)  # read before the type below fills in
    payer["client_type"] = client_type_of(payer)
    payer["retainage_default"] = default_retainage_pct(payer)   # what New job starts at (round 1, item 1)
    payer["partial_waivers"] = payer.get("partial_waivers") is not False   # decision 5: on unless turned off
    payer["packet_items"] = [] if payer.get("no_paperwork") else parse_packet_text(payer.get("packet") or "")
