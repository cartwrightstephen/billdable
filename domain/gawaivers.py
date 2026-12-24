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

from copy import deepcopy
from datetime import date, timedelta
from typing import Any

__all__ = ["AFFIDAVIT_DAYS", "AFFIDAVIT_WARN_DAY", "AFFIDAVIT_URGENT_DAY", "IN_EFFECT_NOTE_DAYS", "AFFIDAVIT_PERM",
           "ga_waiver_clocks", "affidavit_rows", "set_affidavit", "mark_affidavit", "date_words", "sent_so_far", "waivers_going", "stop_waivers", "job_law", "set_waiver_signed", "check_waiver_signed", "waiver_signed_view", "RETAINAGE_WAIVER"]

AFFIDAVIT_DAYS = 90         # § 44-14-366(g)(2)(C), from 1 January 2021 (60 before)
AFFIDAVIT_WARN_DAY = 60     # the row shows from here
AFFIDAVIT_URGENT_DAY = 80   # and is urgent from here
IN_EFFECT_NOTE_DAYS = 7     # the note that it took effect stays on the To Do this long; the email says it once
# Lien rights are the business of whoever sends lien waivers: the row is theirs (rows_with_perms).
AFFIDAVIT_PERM = "send_waivers"
RETAINAGE_WAIVER = "retainage"   # the final waiver for the money held back, in place of a pay app's id
WAIVER_SAID = {"interim": "Interim waiver (progress payment)", "final": "Final waiver"}
SETTLED = {"returned", "replaced", "settled"}   # settled: nothing more is owed on it (a credit took the retainage it was for)
SAID_FIELDS = ("waiver_answer", "waiver_kind", "waiver_dated_on", "waiver_signed_on", "waiver_settled", "waiver_id", "waiver_replaced_by")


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


def waivers_going(job: dict[str, Any], files: list[str], packet: Any, extra_ids: Any = (), excluded: Any = ()) -> dict[str, Any]:
    """The lien waivers among the files going out now, kept on the email or the submission that carries them,
    so nothing done to the documents, the records or the retainage later can lose one that went: {file_ids,
    signed_on: the earliest day one was signed in DocuSign, came, credited: the retainage in and credited so far}."""
    going = sorted(_waiver_files(job, packet, extra_ids, excluded) & set(files))
    came, credited = _retainage_in(job)
    signed = sorted(d.isoformat() for d, _ in _signed_here(job, set(going)) if d)
    return {"file_ids": going, "signed_on": signed[0] if signed else "", "came": came, "credited": credited}


def _kept(went: dict[str, Any] | None) -> set[str]:
    return set(((went or {}).get("waivers") or {}).get("file_ids") or [])


def _kept_signed(went: dict[str, Any] | None) -> list[tuple[date | None, str]]:
    day = _day(((went or {}).get("waivers") or {}).get("signed_on"))
    return [(day, "signed")] if day else []


def _releases(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for i in job.get("invoices", []) if i.get("retainage_release") and i.get("status") != "void"]


def _retainage_in(job: dict[str, Any], since: str = "") -> tuple[int, int]:
    """(the retainage that has come in, recorded on its own or on a release pay app; what of it was credited,
    or let go by a short pay accepted on a release), all of it or from `since` on."""
    ids = {i["id"] for i in _releases(job)}
    came = sum(int(p.get("amount_cents") or 0) for p in job.get("retainage_payments", []) if str(p.get("at") or "") >= since)
    came += sum(int(p.get("amount_cents") or 0) for p in job.get("payments", []) if p.get("invoice_id") in ids and str(p.get("matched_at") or p.get("at") or "") >= since)
    credited = sum(int(c.get("cents") or 0) for c in job.get("retainage_credits") or [] if str(c.get("at") or "") >= since)
    return came, credited + sum(int(i.get("short_pay_cents") or 0) for i in _releases(job) if str(i.get("short_pay_at") or "") >= since)


def _to_come(job: dict[str, Any]) -> int:
    """The retainage still to come in: held, or billed on a release pay app that isn't paid."""
    from domain import OPEN_FOR_PAYMENT, job_money
    billed = [i for i in _releases(job) if i.get("status") in OPEN_FOR_PAYMENT]
    paid = {i["id"]: sum(int(p.get("amount_cents") or 0) for p in job.get("payments", []) if p.get("invoice_id") == i["id"]) for i in billed}
    return job_money(job)["retainage_open_cents"] + sum(max(0, int(i["amount_cents"]) - paid[i["id"]]) for i in billed)


def _paid_for(asked: int, came: int, credited: int) -> bool:
    """Payment in full of what a retainage waiver was given for: money came in, and with what was credited
    it covers the sum. A credit alone is not payment: someone says what became of the waiver."""
    return came > 0 and came + credited >= asked


def _signed_here(job: dict[str, Any], files: set[str]) -> list[tuple[date | None, str]]:
    """The days waivers among these files were signed through DocuSign (docusign.py keeps signed_on)."""
    return [(_day(r["signed_on"]), "signed") for r in job.get("records", []) if r.get("signed_on") and files & set(r.get("file_ids") or [])]


def _went(e: dict[str, Any], files: set[str]) -> bool:
    """The email carried one of the waiver's files and didn't fail (queued counts: it is going)."""
    from domain import _email_failed
    return bool(files & set(e.get("attachments") or [])) and not _email_failed(e) and not e.get("sample")


def job_law(state: dict[str, Any], job: dict[str, Any]) -> str:
    """The state whose rules its waivers follow: the one set on its lien dates, or its address's."""
    from domain import job_state
    typed = (((state.get("compliance") or {}).get("liens") or {}).get(job["id"]) or {}).get("state")
    return typed or job_state(job)


def _georgia(state: dict[str, Any], job: dict[str, Any]) -> bool:
    return job_law(state, job) == "GA"


# ---------- the waivers of a pay app, or of the retainage ----------
# One record for each waiver, on the pay app (or the job, for the retainage's final waiver):
# waiver_signed = {waivers: [{id, answer: "yes", "no" or "", kind, dated_on, signed_on, by, at,
#   replaces: the id it took the place of, ended: {what: "returned", "replaced" or "settled", by, at, through,
#   replaced_by}, filed: {on, by, at} its affidavit of nonpayment, skipped: {by, at}, old}], before}.
# A pay app's are "v1", "v2"... for the version it went with, then "x1"... for one that took another's
# place with no version of its own; the retainage's are "q1"... as said, and "e:" and the email's id for a
# request that carried one. A waiver known only from the file that went has no record until someone says
# something about it: _book works them out together, from the files kept on the email or submission as it went
# (`waivers`, waivers_going), so nothing done later to files, items or what is held can lose it. `through` is how many versions (or requests) had gone when
# a waiver ended, so what went after is told from it by count, never by time. `old`: worked out from the
# single answer kept before Dec 25 (kept whole in `before`), which the page says.

def check_waiver_signed(body: dict[str, Any], today: date) -> dict[str, str]:
    """The answers in a form (SAID_FIELDS), checked; {} when none is there."""
    from domain import _refuse
    got = {k: " ".join(str(body.get(k) or "").split()) for k in SAID_FIELDS if k in body}
    settled, answer = got.get("waiver_settled", ""), got.get("waiver_answer", "")
    if settled and settled not in SETTLED:
        _refuse("", {"waiver_settled": "Say the client returned it, or took another waiver for it."})
    if answer not in {"", "yes", "no"}:
        _refuse("", {"waiver_answer": "Say whether a lien waiver was signed."})
    new = settled == "replaced" and not got.get("waiver_replaced_by")   # the new waiver's own kind and dates, in the same step
    if answer != "yes" and not new:
        return got if answer or "waiver_settled" in got else {}
    if got.get("waiver_kind") not in WAIVER_SAID:
        _refuse("", {"waiver_kind": "Pick which waiver took its place." if new else "Pick which waiver was signed."})
    for key, latest, why in (("waiver_dated_on", today + timedelta(days=366), "Enter the date on the waiver."),
                             ("waiver_signed_on", today, "Enter the day it was signed, not a day to come.")):
        text = got.get(key, "")
        day = _day(text) if len(text) == 10 else None
        if text and (not day or day > latest or day.year < 2000):
            _refuse("", {key: why})
    return got


def _gone(inv: dict[str, Any]) -> list[dict[str, Any]]:
    """The versions of a pay app that went to the client, first to last."""
    return [*(inv.get("revisions") or []), *([inv] if inv.get("sent_at") else [])]


def _counts(inv: dict[str, Any]) -> bool:
    """A pay app whose waiver can be out with its money not in: open for payment, or one that went and
    was pulled back or is a draft again. Paid (in full, or a short pay accepted) is the money it named."""
    from domain import DRAFT_STATUSES, OPEN_FOR_PAYMENT
    return inv.get("status") in OPEN_FOR_PAYMENT or (inv.get("status") == "void" or inv.get("status") in DRAFT_STATUSES) and bool(_gone(inv))


def _emails(state: dict[str, Any], job: dict[str, Any], kind: str, inv: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ids = {i["id"] for i in _was(job, inv)} if inv else set()
    return [e for e in state.get("email_log", []) if e.get("job_id") == job["id"] and e.get("kind") == kind and (not inv or e.get("payapp_invoice_id") in ids)]


def _was(job: dict[str, Any], inv: dict[str, Any]) -> list[dict[str, Any]]:
    """The pay app, and each draft it was made again from (domain.draft_invoice, `replaces`): back to a draft
    after it went and then drafted again, it is the same pay app under another id, and the waivers it sent are its."""
    out, by_id = [inv], {i["id"]: i for i in job.get("invoices", [])}
    while out[-1].get("replaces") in by_id and by_id[out[-1]["replaces"]] not in out:
        out.append(by_id[out[-1]["replaces"]])
    return out


def _made_again(job: dict[str, Any], inv: dict[str, Any]) -> bool:
    return any(i.get("replaces") == inv["id"] for i in job.get("invoices", []))


def sent_so_far(state: dict[str, Any], job: dict[str, Any], inv: dict[str, Any]) -> dict[str, Any]:
    """What a revision keeps about the waivers of the version that went (revise.py): its waiver files, and
    how many emails of the pay app there were."""
    files = _waiver_files(job, inv.get("packet") or [], inv.get("extra_record_ids"), inv.get("excluded_file_ids"))
    return {"waiver_file_ids": sorted(files), "emails": len(_emails(state, job, "pay_app", inv))}


def _versions(state: dict[str, Any], job: dict[str, Any], inv: dict[str, Any]) -> list[dict[str, Any]]:
    """Each version that went: {n, day, went, starts: [(day, words)] for the waiver files it carried, files, at}."""
    from domain import went_words
    now = _waiver_files(job, inv.get("packet") or [], inv.get("extra_record_ids"), inv.get("excluded_file_ids"))
    # One that went before what went was kept: any waiver of the job its email carried, wherever that is now.
    # Not the draft as it is: a waiver taken off it, left out or replaced since is still with the client.
    unkept = _waiver_files(job, inv.get("packet") or [], inv.get("extra_record_ids")) | _once_a_waiver(job, inv.get("packet") or [])
    revs, emails = inv.get("revisions") or [], _emails(state, job, "pay_app", inv)
    nth = {e.get("id"): i for i, e in enumerate(emails)}

    def version_of(i: int, e: dict[str, Any]) -> int:
        i = nth.get(e.get("resend_of"), i)
        for n, r in enumerate(revs, 1):
            # A revision from before the count was kept: by the time it was made.
            if i < r["emails"] if "emails" in r else str(e.get("at") or "") <= str(r.get("at") or ""):
                return n
        return len(revs) + 1

    def files_of(v: dict[str, Any], went: dict[str, Any]) -> set[str]:
        files = set(v["waiver_file_ids"]) if "waiver_file_ids" in v else now if v is inv else unkept
        return files | (_kept(went) if "waivers" in went else unkept)

    out = []
    for n, v in enumerate(_gone(inv), 1):
        mine = [e for i, e in enumerate(emails) if version_of(i, e) == n and _went(e, files_of(v, e))]
        carried = {f for e in mine for f in files_of(v, e) & set(e.get("attachments") or [])}
        starts, at = [(_sent_day(e), "sent") for e in mine], [str(e.get("at") or "") for e in mine]
        by_hand = v.get("submitted") or {}
        if files_of(v, by_hand) & set(by_hand.get("file_ids") or []):
            carried |= files_of(v, by_hand) & set(by_hand["file_ids"])
            starts.append((_day(by_hand["on"]), went_words(v)))
            at.append(str(by_hand.get("at") or ""))
        starts += _signed_here(job, carried) + [s for w in (*mine, by_hand) for s in _kept_signed(w)]
        out.append({"n": n, "day": _day(v.get("sent_on")) or _day(v.get("sent_at")), "went": went_words(v), "files": carried, "starts": starts, "at": min(at, default=""),
                    "gone_at": max(str(by_hand.get("at") or ""), str(v.get("sent_at") or "") if not by_hand else "")})
    return out


def _once_a_waiver(job: dict[str, Any], packet: list[dict[str, Any]]) -> set[str]:
    """For what went before its waivers were kept on it: the files of records that are, or were said to be,
    waivers and are on no other item of the packet: one there now is that item's (a sub's waiver as backup), not a waiver
    that went. One on a waiver item counts also while it waits for another look (_going leaves it out of what goes next).
    The old data doesn't say which item a file went on, so a sub's waiver taken off its item since counts too: a day too
    many, which a person can end, rather than one lost."""
    from domain import _was_waiver, is_waiver_item, waiver_answer
    on = {a.get("record_id") for item in packet if not is_waiver_item(item) for a in item.get("attachments") or []}
    return {f for r in job.get("records", []) if r["id"] not in on and (_was_waiver(r) or waiver_answer(r) in {"conditional", "unconditional"}) for f in r.get("file_ids") or []}


def _requests(state: dict[str, Any], job: dict[str, Any]) -> list[dict[str, Any]]:
    """Each retainage request that carried the final waiver, first to last, as _versions; asked: the sum it was
    for, and base: the retainage in and credited when it went (_covered); again: the request it was sent again from."""
    from domain import _retainage_packet
    now = _waiver_files(job, _retainage_packet(job))
    before = now | _once_a_waiver(job, _retainage_packet(job))
    out, total = [], _retainage_in(job)
    emails = _emails(state, job, "retainage")
    by_id = {e.get("id"): e for e in emails}
    for e in emails:
        kept = e.get("waivers")
        files = _kept(e) | now if kept else before
        if not _went(e, files):
            continue
        carried = files & set(e.get("attachments") or [])
        asked = int(e.get("retainage_asked_cents") or job.get("retainage_asked_cents") or 0)
        first = e
        while first.get("resend_of") in by_id and by_id[first["resend_of"]] is not first:
            first = by_id[first["resend_of"]]
        since = _retainage_in(job, str(first.get("at") or ""))
        base = (int(kept.get("came") or 0), int(kept.get("credited") or 0)) if kept else (total[0] - since[0], total[1] - since[1])
        out.append({"n": len(out) + 1, "id": f"e:{e.get('id')}", "day": _sent_day(e), "went": "sent", "files": carried, "at": str(e.get("at") or ""),
                    "starts": [(_sent_day(e), "sent"), *_signed_here(job, carried), *_kept_signed(e)],
                    "asked": asked, "base": base, "again": f"e:{first.get('id')}" if first is not e else ""})
    return out


def _covered(job: dict[str, Any], w: dict[str, Any], at: tuple[int, int]) -> bool:
    """Whether what a retainage waiver (_book) was given for had come in, with the retainage in and credited standing
    at `at`: for each request the paper went with, the sum it asked for since; for one a person said was signed, what was still to come then."""
    if w["asks"]:
        came = at[0] - w["asks"][0][1][0]
        # A request from before its sum was kept: any money in between means the later one is for other money.
        return came > 0 and all(_paid_for(asked, came, at[0] - base[0] + at[1] - base[1] - came) for asked, base in w["asks"])
    rec = w["rec"]
    if rec.get("answer") != "yes" or not rec.get("held_cents"):
        return False
    base = (rec["came"], rec.get("credited", 0)) if "came" in rec else tuple(now - later for now, later in zip(_retainage_in(job), _retainage_in(job, str(rec.get("at") or ""))))
    return _paid_for(rec["held_cents"], at[0] - base[0], at[1] - base[1])


def _from_before(old: dict[str, Any], inv: dict[str, Any] | None, went: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The records for the single answer a pay app (or the retainage) kept before each waiver had its own:
    {said: [...], settled}. Where which waiver it was about has to be worked out, `old` says so on the page."""
    recs: list[dict[str, Any]] = []
    revs = (inv or {}).get("revisions") or []
    settled = old.get("settled") or {}
    until = str(settled.get("at") or "")
    for e in old.get("said") or []:
        at = str(e.get("at") or "")
        n = next((i for i, r in enumerate(revs, 1) if at <= str(r.get("at") or "")), len(revs) + 1) if inv else 1
        if 1 < n <= len(went) and at <= until < went[n - 1]["gone_at"]:
            n -= 1   # said on the draft and settled before the next version went: about the last one that had gone
        if inv and n > len(went) >= 1 and all(r["id"] != f"v{len(went)}" for r in recs):
            n = len(went)   # said of the version that went, on its draft
        key = f"v{n}" if inv else "q1"
        taken = any(r["id"] == key for r in recs) or bool(inv) and n > len(went) >= 1
        recs.append({**e, "id": _next_id(recs, "x" if inv else "q") if taken else key, **({"old": True} if taken else {})})
    if not settled.get("what"):
        return recs
    # Settled covered every waiver up to that moment. The last of several is still out as far as anyone
    # knows; a single one "replaced" had a new one in its place, whose date nobody was asked for.
    ids = [r["id"] for r in recs if r.get("answer") == "yes" and str(r.get("at") or "") <= until]
    for w in went:
        key = w.get("id") or f"v{w['n']}"
        if w["files"] and w["at"] and w["at"] <= until and key not in ids:
            if not inv and any(r["id"] == "q1" and r.get("answer") == "yes" for r in recs) and w["n"] == 1:
                continue   # the request carried the one said to be signed
            if not any(r["id"] == key for r in recs):
                recs.append({"id": key, "answer": "", "at": w["at"]})
            ids.append(key)
    by_id = {r["id"]: r for r in recs}
    through = sum(1 for w in went if w["at"] and w["at"] <= until) if not inv else max([w["n"] for w in went if w["files"] and w["at"] <= until] + [int(i[1:]) for i in ids if i[0] == "v"] + [1])
    end = {"what": settled["what"], "by": settled.get("by", ""), "at": until, "through": through}
    if len(ids) > 1:
        for i in ids[:-1]:
            by_id[i].update(ended={**end, "replaced_by": ids[-1] if settled["what"] == "replaced" else ""}, old=True)
        by_id[ids[-1]]["old"] = True
    elif ids:
        by_id[ids[0]]["ended"] = dict(end)
        if settled["what"] == "replaced":
            new = {"id": _next_id(recs, "x" if inv else "q"), "answer": "yes", "kind": by_id[ids[0]].get("kind", ""), "dated_on": "", "signed_on": "",
                   "by": settled.get("by", ""), "at": until, "replaces": ids[0], "old": True}
            by_id[ids[0]]["ended"]["replaced_by"] = new["id"]
            recs.append(new)
    return recs


def _next_id(recs: list[dict[str, Any]], letter: str) -> str:
    return f"{letter}{1 + max([int(r['id'][1:]) for r in recs if r['id'][:1] == letter and r['id'][1:].isdigit()] or [0])}"


def _said_of(job: dict[str, Any], inv: dict[str, Any] | None) -> dict[str, Any]:
    """What is saved about its waivers, on it or on the draft it was made again from."""
    return next((t["waiver_signed"] for t in (_was(job, inv) if inv else [job]) if t.get("waiver_signed")), {})


def _records(job: dict[str, Any], inv: dict[str, Any] | None, went: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = _said_of(job, inv)
    return kept["waivers"] if "waivers" in kept else _from_before(kept, inv, went) if kept else []


def _book(state: dict[str, Any], job: dict[str, Any], inv: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(every waiver of the pay app, or of the retainage; the versions or requests that went). Each waiver:
    {id, rec, files, live: with the client and its money not in, sent_on: the day its 90 days start or
    None, went: what that day is, date_known}. Shown to the person as waiver_list, counted by ga_waiver_clocks."""
    if inv and _made_again(job, inv):
        return [], []   # its waivers are on the draft made in its place (_was)
    went = _versions(state, job, inv) if inv else _requests(state, job)
    recs = _records(job, inv, went)
    book = [{"id": r["id"], "rec": r, "files": set(), "starts": [], "day": None, "went_words": "", "n": 0, "asks": []} for r in recs]
    by_id = {w["id"]: w for w in book}

    def is_same(w: dict[str, Any], v: dict[str, Any], mine: dict[str, Any] | None) -> bool:
        """The waiver this version carried had gone already: the same files, on one still out when it went,
        and nothing said of another. A request after the money it was given for had come in is for other money (its base:
        what had come in when it went, not what is in now)."""
        if not w["files"] or not v["files"] <= w["files"] or w is mine or (w["rec"].get("ended") and v["n"] > int(w["rec"]["ended"].get("through") or 0)) or not inv and _covered(job, w, v["base"]):
            return False
        said = (mine or {}).get("rec") or {}
        return said.get("answer") != "yes" or said.get("dated_on", "") in {"", w["rec"].get("dated_on") or ""} and not said.get("ended") and not said.get("filed")

    for v in went:
        key = v.get("id") or f"v{v['n']}"
        mine = by_id.get(key)
        if not inv and v["files"] and not mine:   # a request that carried the waiver already said to be signed
            mine = next((w for w in book if w["rec"].get("answer") == "yes" and not w["files"] and not w["rec"].get("replaces")
                         and (not w["rec"].get("ended") or v["n"] <= int(w["rec"]["ended"].get("through") or 0)) and not _covered(job, w, v["base"])), None)
        if v["files"]:
            same = next((w for w in book if is_same(w, v, mine)), None)
            if same:
                if not inv and not v["again"]:
                    same["asks"].append((v["asked"], v["base"]))   # out until what it was asked with again has come in too
                if mine and mine["rec"].get("answer") == "yes":
                    mine["same_as"] = same["id"]
                    same["starts"] += [(d, words) for d, words in ((_day(mine["rec"].get("signed_on")), "signed"),) if d]
                continue
        if not mine:
            if not v["files"]:
                continue
            mine = {"id": key, "rec": {"id": key, "answer": ""}, "starts": [], "asks": []}
            book.append(mine)
            by_id[key] = mine
        mine.update(files=v["files"], day=v["day"], went_words=v["went"], n=v["n"])
        if not inv:
            mine["asks"].append((v["asked"], v["base"]))
        mine["starts"] += v["starts"]
    first = went[0] if went else {}
    earlier = _book(state, job, None)[0] if inv and inv.get("retainage_release") else []   # the same paper may have gone with the request
    for w in book:
        for r in earlier:
            if w["files"] & r["files"] and str((r["rec"].get("ended") or {}).get("at") or "~") >= next(v["gone_at"] for v in went if v["n"] == w["n"]):
                w["starts"].append(r["start"])
        rec = w["rec"]
        ends, starts = rec.get("ended"), [s for s in w["starts"] if s[0]]
        out = rec.get("answer") == "yes" or bool(w["files"])
        if inv:
            out = out and _counts(inv) and (w["id"][:1] == "x" or w["n"] > 0)
        else:
            known = all(asked for asked, _ in w["asks"]) if w["asks"] else rec.get("held_cents")   # the sum it was given for
            w["paid"] = _covered(job, w, _retainage_in(job)) if known else not _to_come(job)
            out = out and not w["paid"]
        if rec.get("answer") == "yes":
            dates = [(d, words) for d, words in ((_day(rec.get("dated_on")), "dated"), (_day(rec.get("signed_on")), "signed")) if d]
            if rec.get("replaces"):
                w["first"] = rec["replaces"] if not dates and not starts else ""
                dates += [(_day(rec.get("at")), "signed by")] if dates else []   # signed by the day it was said
            else:
                day, words = (w["day"], w["went_words"]) if w["day"] else (first.get("day"), first.get("went", ""))
                dates += [(day, words)] if day else []
            starts += dates or ([(_day(rec.get("at")), "signed by")] if not w.get("first") else [])
        w.update(live=out and not ends and not w.get("same_as"), date_known=bool(_day(rec.get("dated_on"))), start=min(starts, key=lambda s: s[0]) if starts else None)
    for w in book:   # a replacement with no date known counts from the one it replaced: no later than the truth
        seen: set[str] = set()
        at = w
        while at and not at["start"] and at.get("first") and at["id"] not in seen:
            seen.add(at["id"])
            at = by_id.get(at["first"])
        if not w["start"] and at and at["start"]:
            w["start"], w["assumed"] = (at["start"][0], "that replaced the one " + at["start"][1].replace("that replaced the one ", "")), True
        if not w["start"]:
            w["start"] = (_day(w["rec"].get("at")) or first.get("day"), "signed by")
        w["sent_on"], w["went"] = w["start"]
    return book, went


def _unanswered(inv: dict[str, Any], book: list[dict[str, Any]], went: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The versions that went with no waiver file and no answer: each is asked about, the first first."""
    said = {w["id"] for w in book if w["rec"].get("answer")}
    return [v for v in went if not v["files"] and f"v{v['n']}" not in said] if _counts(inv) else []


def _asks(inv: dict[str, Any], book: list[dict[str, Any]], went: list[dict[str, Any]]) -> bool:
    """Whether the latest version that went still needs an answer: nothing said of it, and no waiver file."""
    return bool(went) and went[-1] in _unanswered(inv, book, went)


def set_waiver_signed(state: dict[str, Any], job_id: str, which: str, body: dict[str, Any], actor: str, today: date, upcoming: bool = False) -> dict[str, Any]:
    """Whether a lien waiver was signed for a pay app (its id) or the retainage (RETAINAGE_WAIVER), which
    kind and the dates on it, however it went; or that the client gave one back or took another for it.
    body["waiver_id"] is the waiver it is about; left out, it is the latest version that went, or with
    upcoming the version about to go."""
    from domain import DRAFT_STATUSES, GateError, _day_words, _job, _refuse, audit, utcnow
    job = _job(state, job_id)   # a finished job too: its waivers can still be out
    inv = next((i for i in job.get("invoices", []) if i["id"] == which), None)
    if not inv and which != RETAINAGE_WAIVER:
        raise GateError("Pay app not found.")
    got = check_waiver_signed(body, today)
    if not got:
        return job
    book, went = _book(state, job, inv)
    at = utcnow()
    recs = _own_records(job, inv, book)
    what, wid = inv["number"] if inv else "the retainage", got.get("waiver_id", "")
    by_id = {w["id"]: w for w in book}
    if wid and wid not in by_id and not (inv and wid[:1] == "v" and wid[1:].isdigit() and 1 <= int(wid[1:]) <= max(1, len(went))):
        raise GateError("That waiver isn't here any more. Look at the page again.")

    def record(key: str) -> dict[str, Any]:
        rec = next((r for r in recs if r["id"] == key), None)
        if rec is None:
            rec = {"id": key, "answer": ""}
            recs.append(rec)
        rec["turn"] = int(rec.get("turn") or 0) + 1   # each change made to it: the page sends the one it was showing (waiversigned.js seen)
        return rec

    def say(rec: dict[str, Any], answer: str) -> None:
        rec.pop("old", None)
        rec.update(answer=answer, by=actor, at=at, **{k: got.get(f"waiver_{k}", "") if answer == "yes" else "" for k in ("kind", "dated_on", "signed_on")})
        if not inv and answer == "yes":
            if "held_cents" not in rec:
                came, credited = _retainage_in(job)
                rec.update(held_cents=_to_come(job), came=came, credited=credited)

    def words(rec: dict[str, Any]) -> str:
        return f"{WAIVER_SAID[rec['kind']].split(' (')[0].lower()} signed" + (f", dated {_day_words(rec['dated_on'])}" if rec.get("dated_on") else ", its date not known")

    if "waiver_settled" in got:
        what_now = got["waiver_settled"]
        if not wid:
            could = [w for w in book if w["live"]] if what_now else [w for w in book if w["rec"].get("ended")][-1:]
            if len(could) > 1:
                raise GateError("There is more than one waiver out for this. Say which one, on its page.")
            if not could:
                raise GateError("No lien waiver is out for this." if what_now else "Nothing to undo.")
            wid = could[0]["id"]
        rec = record(wid)
        if what_now and wid in by_id and rec.get("ended"):
            raise GateError("That waiver was recorded as given back, replaced or settled already.")
        rec.pop("old", None)
        if not what_now:
            if rec.pop("ended", None):
                audit(state, job_id, "waiver_signed", f"{actor} recorded that the lien waiver for {what} is still with the client.", actor)
            return job
        rec["ended"] = {"what": what_now, "by": actor, "at": at, "through": len(went)}
        if what_now in {"returned", "settled"}:
            audit(state, job_id, "waiver_signed", f"{actor} recorded that " + (f"the client gave back the lien waiver for {what}." if what_now == "returned" else f"nothing more is owed on the lien waiver for {what}."), actor)
            return job
        other = got.get("waiver_replaced_by", "")
        if other:
            if other == wid or other not in by_id or not by_id[other]["live"]:
                rec.pop("ended")
                _refuse("", {"waiver_replaced_by": "Pick the waiver the client has now, or enter a new one."})
            rec["ended"]["replaced_by"] = other
            audit(state, job_id, "waiver_signed", f"{actor} recorded that another lien waiver, here already, took the place of the one for {what}.", actor)
            return job
        # The new one belongs to the latest version when that is a later one nobody has answered for.
        latest = f"v{len(went)}" if inv else ""
        new = record(latest if inv and _asks(inv, book, went) and wid != latest else _next_id([*recs, *(w["rec"] for w in book if not w["id"].startswith("e:"))], "x" if inv else "q"))
        new["replaces"] = wid
        rec["ended"]["replaced_by"] = new["id"]
        say(new, "yes")
        audit(state, job_id, "waiver_signed", f"{actor} recorded that the client took another lien waiver in place of the one for {what}: {words(new)}.", actor)
        return job
    if not wid:
        n = len(went)
        if inv:
            draft = inv.get("status") in DRAFT_STATUSES
            wid = f"v{n + 1 if not n or draft and (upcoming or not _asks(inv, book, went)) else n}"
        else:
            live = [w["id"] for w in book if w["live"]] or [w["id"] for w in book if not w["rec"].get("ended") and w["rec"].get("answer") == "no"]
            wid = live[-1] if live else _next_id([w["rec"] for w in book if not w["id"].startswith("e:")], "q")
    rec = record(wid)
    say(rec, got["waiver_answer"])
    if rec["answer"] == "no" and rec.get("replaces"):   # nothing took the first one's place after all
        first = next((r for r in recs if r["id"] == rec["replaces"]), {})
        if (first.get("ended") or {}).get("replaced_by") == rec["id"]:
            first.pop("ended")
    audit(state, job_id, "waiver_signed", f"{actor} recorded for {what}: " + (f"{words(rec)}." if rec["answer"] == "yes" else "no lien waiver was signed."), actor)
    return job


def _own_records(job: dict[str, Any], inv: dict[str, Any] | None, book: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stored list of records, to change: made from the single answer of before, which is kept, or from
    those of the draft this pay app was made again from."""
    target = inv if inv else job
    kept = target.get("waiver_signed") or deepcopy(_said_of(job, inv))
    if "waivers" in kept:
        target["waiver_signed"] = kept
    if "waivers" not in kept:
        saved = [w["rec"] for w in book if kept and ("at" in w["rec"] or w["rec"].get("ended"))]
        target["waiver_signed"] = kept = {"waivers": saved, **({"before": kept} if kept else {})}
    return kept["waivers"]


def set_affidavit(state: dict[str, Any], job: dict[str, Any], ref: str, change: dict[str, Any], actor: str) -> None:
    """The affidavit of nonpayment for one pay app's or the retainage's waiver (compliance.set_job_liens):
    change is {filed_on}, {skip: True} or {undo: True}. ref: the waiver's, from ga_waiver_clocks."""
    from domain import GateError, _day_words, audit, utcnow
    which, _, wid = ref.partition(":")
    inv = next((i for i in job.get("invoices", []) if i["id"] == which), None)
    book, _ = _book(state, job, inv) if inv or which == RETAINAGE_WAIVER else ([], [])
    if not any(w["id"] == wid for w in book):
        raise GateError("That waiver isn't here any more. Look at the page again.")
    recs = _own_records(job, inv, book)
    rec = next((r for r in recs if r["id"] == wid), None)
    if rec is None:
        rec = {"id": wid, "answer": ""}
        recs.append(rec)
    mark_affidavit(rec, change, actor, utcnow())
    said = f"filed {_day_words(change['filed_on'])}" if change.get("filed_on") else "marked not doing" if change.get("skip") else "put back to do"
    audit(state, job["id"], "affidavit", f"{actor} recorded the affidavit of nonpayment for the waiver on {inv['number'] if inv else 'the retainage'}: {said}.", actor)


def mark_affidavit(rec: dict[str, Any], change: dict[str, Any], actor: str, at: str) -> None:
    rec.pop("filed", None)
    rec.pop("skipped", None)
    if change.get("filed_on"):
        rec["filed"] = {"on": change["filed_on"], "by": actor, "at": at}
    elif change.get("skip"):
        rec["skipped"] = {"by": actor, "at": at}


def _label(w: dict[str, Any]) -> str:
    """"Interim waiver dated Sep 10, 2026": a waiver by what is known of it."""
    from domain import _day_words
    kind = {"interim": "Interim waiver", "final": "Final waiver"}.get(w["rec"].get("kind") or "", "Lien waiver")
    return f"{kind} {w['went']} {_day_words(w['sent_on'])}" if w["sent_on"] else kind


def waiver_signed_view(state: dict[str, Any], job: dict[str, Any], out: dict[str, Any]) -> None:
    """On the job as the pages read it. waiver_law: the state whose rules its waivers follow. In Georgia:
    which pay apps should ask whether a waiver was signed (waiver_ask: nothing here says), which have one
    out (waiver_out), and each waiver known (waiver_list). The dates its 90 days run out are on the To Do and
    Jobs, Compliance only."""
    from domain import _day_words
    out["waiver_law"] = job_law(state, job)
    for t in [out, *out.get("invoices", [])]:
        t.pop("waiver_signed", None)
    if out["waiver_law"] != "GA":
        return

    def listed(book: list[dict[str, Any]]) -> list[dict[str, Any]]:
        names = {w["id"]: _label(w) for w in book}
        return [{"id": w["id"], "label": names[w["id"]], "live": w["live"], "turn": int(w["rec"].get("turn") or 0), "answer": w["rec"].get("answer", ""), "assumed": bool(w.get("assumed")), "old": bool(w["rec"].get("old")),
                 "went": w["n"] > 0 or bool(w["files"]) or w["id"][:1] == "x", "file": bool(w["files"]), "date_known": w["date_known"],
                 **{k: w["rec"].get(k, "") for k in ("kind", "dated_on", "signed_on", "by", "at")},
                 "ended": {**{k: w["rec"]["ended"].get(k, "") for k in ("what", "by", "at")}, "replaced_by": names.get(w["rec"]["ended"].get("replaced_by", ""), "")} if w["rec"].get("ended") else None,
                 "filed_on": (w["rec"].get("filed") or {}).get("on", "")} for w in book if not w.get("same_as")]

    for stored, inv in zip(job.get("invoices", []), out.get("invoices", [])):
        book, went = _book(state, job, stored)
        if _counts(stored) and not _made_again(job, stored):
            inv.update(waiver_list=listed(book), waiver_out=any(w["live"] for w in book), waiver_ask=bool(_unanswered(stored, book, went)),
                       waiver_asks=[{"id": f"v{v['n']}", "words": f"{v['went']} {_day_words(v['day'])}"} for v in _unanswered(stored, book, went)], waiver_versions=len(went))
        elif book:   # a draft with an answer already, before it goes
            inv["waiver_list"] = listed(book)
    book, _ = _book(state, job, None)
    # Said before the next request goes: the final waiver on file went with one that was paid.
    from domain import _retainage_packet
    files = _waiver_files(job, _retainage_packet(job)) if _to_come(job) > 0 else set()
    again = next((w for w in reversed(book) if files and files <= w["files"]), None)
    out["retainage_waiver_again"] = _day_words(again["day"]) if again and again["paid"] and not again["rec"].get("ended") else ""
    out.update(waiver_georgia=True, retainage_waiver_list=listed(book), retainage_waiver_out=any(w["live"] for w in book), retainage_waiver_owed=_to_come(job) > 0)


def ga_waiver_clocks(state: dict[str, Any], job: dict[str, Any]) -> list[dict[str, Any]]:
    """Each Georgia waiver out with the client whose money hasn't all come in: {ref, what, invoice_id,
    item_id, sent_on (the day its 90 days start), takes_effect (dates), file_by (the last business day on or
    before day 89), went (what sent_on is: "sent", "submitted on paper", "dated"), date_known, assumed,
    pulled_back, filed_on, skipped, old}. what is the pay app's number, "Retainage request", "Retainage", or
    "Waiver" for one typed on Jobs, Compliance. One whose affidavit is filed is still listed, with filed_on."""
    import compliance
    import liens
    if not _georgia(state, job):
        return []
    out = []

    def add(ref: str, w: dict[str, Any], what: str, invoice_id: str, item_id: str, pulled_back: bool = False) -> None:
        rec = w["rec"]
        out.append({"ref": ref, "what": what, "invoice_id": invoice_id, "item_id": item_id, "pulled_back": pulled_back, "sent_on": w["sent_on"], "went": w["went"],
                    "date_known": w["date_known"], "assumed": bool(w.get("assumed")), "old": bool(rec.get("old") or (rec.get("filed") or {}).get("old")),
                    "filed_on": (rec.get("filed") or {}).get("on", ""), "skipped": bool(rec.get("skipped"))})

    for inv in job.get("invoices", []):
        for w in _book(state, job, inv)[0]:
            if w["live"]:
                add(f"{inv['id']}:{w['id']}", w, inv["number"], inv["id"], "" if w["id"] == "v1" else w["id"], inv.get("status") == "void")
    for n, w in enumerate(w for w in _book(state, job, None)[0] if w["live"]):
        add(f"{RETAINAGE_WAIVER}:{w['id']}", w, "Retainage request" if w["files"] else "Retainage", "", "retainage" if not n else f"retainage:{w['id']}")
    for t in compliance.typed_waivers(state, job["id"]):
        if t.get("dated_on") and not t.get("ended"):
            add(f"typed:{t['id']}", {"rec": t, "sent_on": _day(t["dated_on"]), "went": "dated", "date_known": True}, "Waiver", "", f"typed:{t['id']}")
    for c in out:
        c["takes_effect"] = c["sent_on"] + timedelta(days=AFFIDAVIT_DAYS)
        c["file_by"] = liens.count(c["sent_on"], next(d for d in liens.GA_DEADLINES if d["key"] == "affidavit_nonpayment"))["file_by"]
    return out


def stop_waivers(state: dict[str, Any], job: dict[str, Any], agreed: bool, what: str) -> str:
    """Before something that would stop Duracash showing the 90 days of waivers still out (the job leaves
    Georgia, or is deleted): refused, naming them, until the person says yes (waivers_stop_ok from the page).
    Returns what the activity log adds. what: "the job is no longer in Georgia"."""
    from domain import GateError, _day_words
    out = [c for c in ga_waiver_clocks(state, job) if not c["filed_on"]]
    if not out:
        return ""
    named = "; ".join(f"{c['what']}, waiver {c['went']} {_day_words(c['sent_on'].isoformat())}" for c in out)
    if not agreed:
        raise GateError(f"As far as Duracash knows, the client still holds {'a lien waiver' if len(out) == 1 else f'{len(out)} lien waivers'} ({named}). "
                        f"If {what}, Duracash stops showing the 90 days and the day to file an affidavit of nonpayment by.", extra={"waivers_stop": True})
    return f" The 90 days of {named} are no longer shown."


def _unpaid_words(job: dict[str, Any], c: dict[str, Any]) -> str:
    from domain import money
    if c["pulled_back"]:
        return "It was pulled back, and the client still holds the waiver as far as Duracash knows."
    inv = next((i for i in job.get("invoices", []) if i["id"] == c["invoice_id"]), None)
    paid = sum(int(p.get("amount_cents") or 0) for p in job.get("payments", []) if inv and p.get("invoice_id") == inv["id"])
    if inv and paid > 0:
        total = int(inv.get("amount_cents") or 0)
        return f"{money(paid)} of {money(total)} has come in; {money(max(0, total - paid))} hasn't."
    return "Payment hasn't come in." if not c["ref"].startswith("typed:") else "If it was paid or given back, say so on Jobs, Compliance."


def affidavit_rows(state: dict[str, Any], job: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """The To Do rows for the job's Georgia waivers, one each: from day 60 through day 90, a row to file an
    affidavit of nonpayment (urgent from day 80); then, for a week, a note that the waiver is in
    effect, in the daily email once, on the first day of it (digest_on). One whose affidavit is filed in
    time has neither; one marked not doing has only the note.
    Each: {rank, kind, label, tone, text, note, due, invoice_id, item_id, digest_on}."""
    import liens
    from domain import _day_words
    out = []
    for c in ga_waiver_clocks(state, job):
        days = (today - c["sent_on"]).days
        sent, effect = _day_words(c["sent_on"].isoformat()), _day_words(c["takes_effect"].isoformat())
        ids = {"invoice_id": c["invoice_id"], "item_id": c["item_id"], **({"path": "/jobs/compliance"} if c["ref"].startswith("typed:") else {})}
        unpaid = _unpaid_words(job, c)
        if c["filed_on"] and c["filed_on"] <= c["takes_effect"].isoformat():
            continue
        if AFFIDAVIT_WARN_DAY <= days <= AFFIDAVIT_DAYS and not c["filed_on"] and not c["skipped"]:
            urgent = days >= AFFIDAVIT_URGENT_DAY
            out.append({"rank": 0.8 if urgent else 3.4, "kind": "affidavit", "label": "Affidavit of nonpayment",
                        "tone": "red" if urgent else "amber",
                        "text": f"{c['what']}: the lien waiver {c['went']} {sent} takes effect {effect} unless you file an affidavit of nonpayment. "
                                f"{liens.affidavit_day_words(c['sent_on'], today)} {unpaid}{date_words(c)}",
                        "note": liens.AFFIDAVIT_HOW,
                        # No due date (today, to the To Do), so This week shows it from day 60: the date is in its words.
                        "due": "", "digest_on": "", **ids})
        elif AFFIDAVIT_DAYS < days <= AFFIDAVIT_DAYS + IN_EFFECT_NOTE_DAYS:
            late = f" The affidavit was filed {_day_words(c['filed_on'])}, after that day: ask a Georgia attorney what it does." if c["filed_on"] else ""
            out.append({"rank": 6.8, "kind": "waiver_in_effect", "label": "Waiver in effect", "tone": "",
                        "text": f"{c['what']}: the lien waiver {c['went']} {sent} is now in effect ({effect}). {unpaid}{late}{date_words(c) if c['assumed'] else ''}",
                        "note": "", "due": "", "digest_on": (c["takes_effect"] + timedelta(days=1)).isoformat(), **ids})
    return out


def date_words(c: dict[str, Any]) -> str:
    """What isn't known of the date its 90 days are counted from, or ""."""
    if c["assumed"]:
        return " The new waiver's date isn't known, so its days are counted from the first one's: enter it on the pay app." if c["invoice_id"] else " The new waiver's date isn't known, so its days are counted from the first one's."
    if not c["date_known"]:
        return " Sooner if the date on the waiver is earlier" + (": enter it on the pay app." if c["invoice_id"] else ".")
    return ""
