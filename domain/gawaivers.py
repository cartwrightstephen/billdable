"""Georgia's 90-day fuse on a lien waiver that went before its money (Georgia waivers, Nov 18).

Since 1 January 2021 a Georgia waiver is "conclusively deemed effective" on the earliest of the
money it names arriving, a signed acknowledgment of payment, or 90 days after it was signed unless
the claimant files an affidavit of nonpayment before then (O.C.G.A. § 44-14-366(g)(2)), recorded
in the county where the property is, with a copy to the owner within 7 days. Paid or not, on day
90 it works as if the money came. Filing a lien no longer stops it. So a waiver sent with a pay app
or a retainage request that is still unpaid after 60 days is a To Do row and in the daily email,
urgent from day 80; once the day passes, a note says the waiver is now in effect (Stephen, 18 Nov:
"Build as needed by your read of the law. Make notes of your questions").

What went is known two ways (Dec 24): a waiver record's file in an email or a recorded submission of
the pay app or retainage request, and what the person said on the pay app (set_waiver_signed): a
waiver signed on paper or in the client's portal leaves no file here. The clock starts on the earliest
date known: the one on the form, the day it was signed, the day it went. A waiver sent after payment
(send_waiver) names money already in, so it has no fuse. A pay app pulled back or put back to a draft
keeps its waiver's clock until the person says the client gave the waiver back or took another for it.
Georgia only, by the job's own state (domain.job_state) or the one set on its lien dates.

The statute has the affidavit filed "prior to the expiration" of the 90 days, so the row stays through
day 90 and the note that the waiver is in effect starts the day after. Where day 90 isn't a business
day the row says the business day before it: nothing found says a weekend adds a day here.
attorney: docs/georgia-prompt-pay.md lists what isn't settled (what starts the clock, the last day, a
pay app pulled back or settled short).

Imported at the bottom of domain/__init__.py (from .gawaivers import *). Helpers from domain are
imported inside each function, so the two modules never import each other at load time.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

__all__ = ["AFFIDAVIT_DAYS", "AFFIDAVIT_WARN_DAY", "AFFIDAVIT_URGENT_DAY", "IN_EFFECT_NOTE_DAYS", "AFFIDAVIT_PERM",
           "ga_waiver_clocks", "affidavit_rows", "set_waiver_signed", "check_waiver_signed", "waiver_signed_view", "RETAINAGE_WAIVER"]

AFFIDAVIT_DAYS = 90         # § 44-14-366(g)(2)(C), from 1 January 2021 (60 before)
AFFIDAVIT_WARN_DAY = 60     # the row shows from here
AFFIDAVIT_URGENT_DAY = 80   # and is urgent from here
IN_EFFECT_NOTE_DAYS = 7     # the note that it took effect stays on the To Do this long; the email says it once
# Lien rights are the business of whoever sends lien waivers: the row is theirs (rows_with_perms).
AFFIDAVIT_PERM = "send_waivers"
RETAINAGE_WAIVER = "retainage"   # the final waiver for the money held back, in place of a pay app's id
WAIVER_SAID = {"interim": "Interim waiver (progress payment)", "final": "Final waiver"}
SETTLED = {"returned", "replaced"}
SAID_FIELDS = ("waiver_answer", "waiver_kind", "waiver_dated_on", "waiver_signed_on", "waiver_settled")


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _sent_day(e: dict[str, Any]) -> date | None:
    """The day an email went where its sender was: the day kept on it (the page's own date), or
    for one from before that was kept, the earliest day it could have been (earliest_day): the 90
    days must never read a day longer than they are."""
    from domain import earliest_day
    return _day(e.get("day")) or _day(earliest_day(e.get("at")))


def _waiver_files(job: dict[str, Any], packet: list[dict[str, Any]], extra_ids: Any = (), excluded: Any = ()) -> set[str]:
    """The files of the lien waivers going with a pay app or the retainage request: those on its
    waiver items, and records added to the send that are, or were said to be, waivers."""
    from domain import _going, _was_waiver, is_waiver_item, waiver_answer
    records = {r["id"]: r for r in job.get("records", [])}
    recs = [records.get(a.get("record_id")) for item in packet or [] if is_waiver_item(item) for a in _going(item)]
    for rid in extra_ids or []:
        rec = records.get(rid)
        if rec and (_was_waiver(rec) or waiver_answer(rec) in {"conditional", "unconditional"}):
            recs.append(rec)
    return {f for rec in recs if rec for f in rec.get("file_ids", [])} - set(excluded or [])


def _signed_here(job: dict[str, Any], files: set[str]) -> list[tuple[date | None, str]]:
    """The days waivers among these files were signed through DocuSign (docusign.py keeps signed_on)."""
    return [(_day(r["signed_on"]), "signed") for r in job.get("records", []) if r.get("signed_on") and files & set(r.get("file_ids") or [])]


def _went(e: dict[str, Any], files: set[str]) -> bool:
    """The email carried one of the waiver's files and didn't fail (queued counts: it is going)."""
    from domain import _email_failed
    return bool(files & set(e.get("attachments") or [])) and not _email_failed(e) and not e.get("sample")


def _georgia(state: dict[str, Any], job: dict[str, Any]) -> bool:
    from domain import job_state
    typed = (((state.get("compliance") or {}).get("liens") or {}).get(job["id"]) or {}).get("state")
    return (typed or job_state(job)) == "GA"


# ---------- what the person said about a waiver ----------
# On the pay app (or the job, for the retainage): waiver_signed = {said: [{answer, kind, dated_on,
# signed_on, by, at}], settled: {what, by, at}}. The last one said is the one the page changes; one
# before it stands where the pay app was revised and submitted again with another waiver.

def check_waiver_signed(body: dict[str, Any], today: date) -> dict[str, str]:
    """The answers in a form (waiver_answer, _kind, _dated_on, _signed_on, _settled), checked; {} when none is there."""
    from domain import _refuse
    got = {k: " ".join(str(body.get(k) or "").split()) for k in SAID_FIELDS if k in body}
    if got.get("waiver_settled") and got["waiver_settled"] not in SETTLED:
        _refuse("", {"waiver_settled": "Say the client returned it, or took another waiver for it."})
    answer = got.get("waiver_answer", "")
    if answer not in {"", "yes", "no"}:
        _refuse("", {"waiver_answer": "Say whether a lien waiver was signed."})
    if answer != "yes":
        return got if answer or "waiver_settled" in got else {}
    if got.get("waiver_kind") not in WAIVER_SAID:
        _refuse("", {"waiver_kind": "Pick which waiver was signed."})
    for key, latest, why in (("waiver_dated_on", today + timedelta(days=366), "Enter the date on the waiver."),
                             ("waiver_signed_on", today, "Enter the day it was signed, not a day to come.")):
        text = got.get(key, "")
        day = _day(text) if len(text) == 10 else None
        if text and (not day or day > latest or day.year < 2000):
            _refuse("", {key: why})
    return got


def set_waiver_signed(state: dict[str, Any], job_id: str, which: str, body: dict[str, Any], actor: str, today: date) -> dict[str, Any]:
    """Whether a lien waiver was signed for a pay app (its id) or the retainage (RETAINAGE_WAIVER), which
    kind and the dates on it, however it went; or that the client gave it back or took another for it."""
    from domain import GateError, _day_words, _open_job, audit, utcnow
    job = _open_job(state, job_id)
    inv = next((i for i in job.get("invoices", []) if i["id"] == which), None)
    if not inv and which != RETAINAGE_WAIVER:
        raise GateError("Pay app not found.")
    got, target = check_waiver_signed(body, today), inv if inv else job
    if not got:
        return job
    kept = target.setdefault("waiver_signed", {"said": []})
    what = inv["number"] if inv else "the retainage"
    if "waiver_settled" in got:
        if got["waiver_settled"]:
            kept["settled"] = {"what": got["waiver_settled"], "by": actor, "at": utcnow()}
            words = "the client gave back the lien waiver" if got["waiver_settled"] == "returned" else "the client took another lien waiver in place of the one"
            audit(state, job_id, "waiver_signed", f"{actor} recorded that {words} for {what}.", actor)
        elif kept.pop("settled", None):
            audit(state, job_id, "waiver_signed", f"{actor} recorded that the lien waiver for {what} is still with the client.", actor)
    if got.get("waiver_answer"):
        yes = got["waiver_answer"] == "yes"
        entry = {"answer": got["waiver_answer"], **({k: got.get(f"waiver_{k}", "") for k in ("kind", "dated_on", "signed_on")} if yes else {}), "by": actor, "at": utcnow()}
        said, last = kept["said"], (kept["said"] or [{}])[-1]
        # Said again after the pay app went back to a draft: another waiver, and the first is still out.
        since = max([str(r.get("at") or "") for r in (inv or {}).get("revisions") or []] or [""])
        if said and not (last.get("answer") == "yes" and str(last.get("at") or "") < since):
            said.pop()
        said.append(entry)
        dated = f", dated {_day_words(entry['dated_on'])}" if entry.get("dated_on") else ", its date not known" if yes else ""
        audit(state, job_id, "waiver_signed", f"{actor} recorded for {what}: " + (f"{WAIVER_SAID[entry['kind']].split(' (')[0].lower()} signed{dated}." if yes else "no lien waiver was signed."), actor)
    return job


def _said(target: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """(the waivers said to be signed, still with the client; the moment the ones before it were settled)."""
    kept = target.get("waiver_signed") or {}
    settled = str((kept.get("settled") or {}).get("at") or "")
    return [e for e in kept.get("said") or [] if e.get("answer") == "yes" and str(e.get("at") or "") > settled], settled


def _earliest(starts: list[tuple[date | None, str]], said: list[dict[str, Any]], sent_on: date | None, went: str) -> dict[str, Any] | None:
    """The clock's start from each date known: when a file of it went (starts), and the dates said."""
    starts = [s for s in starts if s[0]]
    for e in said:
        dates = [(d, words) for d, words in ((_day(e.get("dated_on")), "dated"), (_day(e.get("signed_on")), "signed"), (sent_on, went)) if d]
        # Known only as signed: it was by the day that was recorded.
        starts += dates or [(_day(e.get("at")), "signed by")]
    if not starts:
        return None
    on, words = min(starts, key=lambda s: s[0])
    return {"sent_on": on, "went": words, "date_known": any(e.get("dated_on") for e in said)}


def _gone(inv: dict[str, Any]) -> list[dict[str, Any]]:
    """The versions of a pay app that went to the client, first to last."""
    return [*(inv.get("revisions") or []), *([inv] if inv.get("sent_at") else [])]


def _counts(inv: dict[str, Any]) -> bool:
    """A pay app whose waiver can be out with its money not in: open for payment, or one that went and
    was pulled back or is a draft again. Paid (in full, or a short pay accepted) is the money it named."""
    from domain import DRAFT_STATUSES, OPEN_FOR_PAYMENT
    return inv.get("status") in OPEN_FOR_PAYMENT or (inv.get("status") == "void" or inv.get("status") in DRAFT_STATUSES) and bool(_gone(inv))


def _payapp_clock(job: dict[str, Any], inv: dict[str, Any], emails: list[dict[str, Any]]) -> dict[str, Any] | None:
    from domain import went_words
    if not _counts(inv):
        return None
    said, settled = _said(inv)
    files = _waiver_files(job, inv.get("packet") or [], inv.get("extra_record_ids"), inv.get("excluded_file_ids"))
    files |= {f for v in inv.get("revisions") or [] for f in v.get("waiver_file_ids") or []}   # taken off the draft since it went
    first = next((e for e in emails if e.get("kind") == "pay_app" and e.get("payapp_invoice_id") == inv["id"] and str(e.get("at") or "") > settled and _went(e, files)), None)
    # Submitted another way with the waiver, this version or one before it: from that day.
    # The first to go starts it, and says how that one went.
    days = [(_day(v["submitted"]["on"]), went_words(v)) for v in _gone(inv)
            if v.get("submitted") and str(v["submitted"].get("at") or "") >= settled and files & set(v["submitted"].get("file_ids") or [])]
    days += [(_sent_day(first), "sent")] if first else []
    days += _signed_here(job, files) if any(d for d, _ in days) else []
    # A waiver only spoken of went with the first version that did, as far as anyone knows.
    gone = _gone(inv)[0] if _gone(inv) else inv
    start = _earliest(days, said, _day(gone.get("sent_on")) or _day(gone.get("sent_at")), went_words(gone))
    return start and {"what": inv["number"], "invoice_id": inv["id"], "item_id": "", "pulled_back": inv.get("status") == "void", **start}


def waiver_signed_view(state: dict[str, Any], job: dict[str, Any], out: dict[str, Any]) -> None:
    """On the job as the pages read it, in Georgia: which pay apps should ask whether a waiver was
    signed (waiver_ask: nothing here says), and which have one out (waiver_out). The dates are on the
    To Do and Jobs, Compliance."""
    if not _georgia(state, job):
        return
    clocks = {c["invoice_id"] or RETAINAGE_WAIVER for c in ga_waiver_clocks(state, job)}
    for stored, inv in zip(job.get("invoices", []), out.get("invoices", [])):
        if _counts(stored):
            inv["waiver_out"] = stored["id"] in clocks
            inv["waiver_ask"] = not inv["waiver_out"] and not stored.get("waiver_signed") and stored.get("status") != "void"
    out["waiver_georgia"], out["retainage_waiver_out"] = True, RETAINAGE_WAIVER in clocks


def ga_waiver_clocks(state: dict[str, Any], job: dict[str, Any]) -> list[dict[str, Any]]:
    """Each Georgia waiver out with the client whose money hasn't all come in: {what, invoice_id, item_id,
    sent_on (the day its 90 days start), takes_effect (dates), file_by (the business day to file by),
    went (what that day is: "sent", "submitted on paper", "dated"), date_known, pulled_back}.
    what is the pay app's number, "Retainage request", or "Retainage"."""
    import liens
    from domain import _retainage_packet, job_money
    if not _georgia(state, job):
        return []
    emails = [e for e in state.get("email_log", []) if e.get("job_id") == job["id"]]
    out = [c for inv in job.get("invoices", []) for c in [_payapp_clock(job, inv, emails)] if c]
    held = job_money(job)["retainage_open_cents"]
    said, settled = _said(job) if held > 0 else ([], "")
    files = _waiver_files(job, _retainage_packet(job)) if held > 0 else set()
    released = [(p.get("at") or "", int(p.get("amount_cents") or 0)) for p in job.get("retainage_payments", [])]
    starts = []
    for e in emails:
        if e.get("kind") != "retainage" or str(e.get("at") or "") <= settled or not _went(e, files):
            continue
        # The first request with the waiver whose sum hasn't come in since: the clock runs from it.
        asked = int(e.get("retainage_asked_cents") or job.get("retainage_asked_cents") or held)
        if sum(cents for at, cents in released if at >= e["at"]) < asked:
            starts += [(_sent_day(e), "sent"), *_signed_here(job, files)]
            break
    start = _earliest(starts, said, None, "")
    if start:
        out.append({"what": "Retainage request" if starts else "Retainage", "invoice_id": "", "item_id": "retainage", "pulled_back": False, **start})
    for c in out:
        c["takes_effect"] = c["sent_on"] + timedelta(days=AFFIDAVIT_DAYS)
        c["file_by"] = liens.count(c["sent_on"], {"days": AFFIDAVIT_DAYS})["file_by"]
    return out


def affidavit_rows(state: dict[str, Any], job: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """The To Do rows for the job's Georgia waivers: from day 60 through day 90, a row to file an
    affidavit of nonpayment (urgent from day 80); then, for a week, a note that the waiver is in
    effect, in the daily email once, on the first day of it (digest_on).
    Each: {rank, kind, label, tone, text, note, due, invoice_id, item_id, digest_on}."""
    from domain import _day_words
    out = []
    for c in ga_waiver_clocks(state, job):
        days = (today - c["sent_on"]).days
        sent, effect = _day_words(c["sent_on"].isoformat()), _day_words(c["takes_effect"].isoformat())
        ids = {"invoice_id": c["invoice_id"], "item_id": c["item_id"]}
        unpaid = "It was pulled back, and the client still holds the waiver as far as Duracash knows." if c["pulled_back"] else "Payment hasn't come in."
        if AFFIDAVIT_WARN_DAY <= days <= AFFIDAVIT_DAYS:
            urgent = days >= AFFIDAVIT_URGENT_DAY
            note = "File it in the property's county; copy to the owner within 7 days"
            if c["file_by"] != c["takes_effect"]:
                note += f". Day 90 isn't a business day: file by {c['file_by'].strftime('%A, %b')} {c['file_by'].day}"
            if not c["date_known"]:
                note += ". Sooner if the date on the waiver is earlier: enter it on the pay app" if c["invoice_id"] else ". Sooner if the date on the waiver is earlier"
            out.append({"rank": 0.8 if urgent else 3.4, "kind": "affidavit", "label": "Affidavit of nonpayment",
                        "tone": "red" if urgent else "amber",
                        "text": f"{c['what']}: the lien waiver {c['went']} {sent} takes effect {effect} unless you file an affidavit of nonpayment. {unpaid}",
                        "note": note,
                        # No due date (today, to the To Do), so This week shows it from day 60: the date is in its words.
                        "due": "", "digest_on": "", **ids})
        elif AFFIDAVIT_DAYS < days <= AFFIDAVIT_DAYS + IN_EFFECT_NOTE_DAYS:
            out.append({"rank": 6.8, "kind": "waiver_in_effect", "label": "Waiver in effect", "tone": "",
                        "text": f"{c['what']}: the lien waiver {c['went']} {sent} is now in effect ({effect}). {unpaid}",
                        "note": "", "due": "", "digest_on": (c["takes_effect"] + timedelta(days=1)).isoformat(), **ids})
    return out
