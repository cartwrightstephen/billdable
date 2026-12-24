"""Take off a payment recorded by mistake: a typo, the wrong pay app, a check that bounced.

A payment is never erased. It moves out of job["payments"] into job["payments_taken_off"] (retainage:
job["retainage_payments"] into job["retainage_taken_off"]) with who took it off, when and why. Every
total, export, page and prediction reads the first list, so all of them leave it out by the same
rule and can't disagree; the audit trail gets one more row and none is changed.

What followed from the payment goes back to where the payments left say it belongs: the pay app's
status, a short pay accepted on top of it, the waiver that came due, a final waiver due only because
nothing else was owed. To Do rows, reminders, follow-ups and predicted pay dates are worked out from
those, so they follow by themselves.

It is refused, with the way out, where that can't be put back exactly: the unconditional waiver for
the money went out or was handed over, a pay app that went out later told the client the money was
in, the job is finished, a refund counts on it. Payments from before Duracash are corrected under
Earlier pay apps, with the rest of what was entered there.

QuickBooks is never changed. The payment's QuickBooks id is kept on what was taken off, so a sync
leaves it off (qbo_sync.apply_payments) until a person records it again (record_payment_again).

Imported at the bottom of domain/__init__.py (from .takeoff import *). Helpers from domain are
imported inside each function, so the two modules never import each other at load time.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

__all__ = ["take_off_payment", "take_off_retainage", "take_off_preview", "record_payment_again", "retainage_payment_id",
           "new_payment_id", "taken_off", "payment_recorded_again", "qbo_recorded", "ask_same_payment", "PAYMENT_WORDS_FROM"]

# What match_payment and settle_short_pay leave as the job's external status: words
# about money that came in, which stop being true when it is taken off.
PAYMENT_WORDS_FROM = {"Payment received", "Payment received, waiver not sent", "Partial payment received", "Partial payment received, waiver not sent",
                      "Short pay accepted", "Short pay accepted, waiver not sent"}


def new_payment_id(job: dict[str, Any], prefix: str = "pay", *lists: str) -> str:
    """An id no payment on the job has or had: one taken off keeps its own."""
    used = {p.get("id") for key in (lists or ("payments", "payments_taken_off")) for p in job.get(key) or []}
    n = 1 + sum(len(job.get(key) or []) for key in (lists or ("payments", "payments_taken_off")))
    while f"{prefix}-{n}" in used:
        n += 1
    return f"{prefix}-{n}"


def retainage_payment_id(payment: dict[str, Any], index: int) -> str:
    """A retainage payment's id. One recorded before they had ids goes by its place and time, so a
    page drawn before another was taken off never points at the wrong one."""
    return payment.get("id") or f"ret-old-{index}-" + "".join(c for c in str(payment.get("at") or "") if c.isdigit())


def taken_off(state: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(job, payment) for every pay app payment taken off and not recorded again since."""
    return [(j, p) for j in state.get("jobs", []) for p in j.get("payments_taken_off") or [] if not p.get("again_at")]


def payment_recorded_again(state: dict[str, Any], job: dict[str, Any], payment: dict[str, Any], of: dict[str, Any] | None = None) -> None:
    """A payment was just recorded: the one taken off that it is says so, and nothing asks about it
    any more. of: the one a person tapped Record it again on. Else it is the part of the same
    QuickBooks payment on the same pay app, or the same amount, pay app and reference where
    QuickBooks has no part in it: one typed in by hand is never taken for one QuickBooks shows, since
    it may be the check that replaced it (the sync tells them apart). One QuickBooks payment can be
    split over pay apps, so a part on another pay app is recorded again only once all of the
    payment is recorded."""
    def again(gone: dict[str, Any]) -> None:
        gone["again_at"], gone["again_id"] = payment.get("recorded_at") or payment.get("matched_at"), payment["id"]

    pid = payment.get("qbo_payment_id")
    here = [p for j, p in taken_off(state) if j is job and p.get("invoice_id") == payment.get("invoice_id")]
    if of is None:
        of = next((p for p in reversed(here) if pid and p.get("qbo_payment_id") == pid), None) or next(
            (p for p in reversed(here) if not p.get("qbo_payment_id") and all(p.get(k) == payment.get(k) for k in ("amount_cents", "reference"))), None)
    if of:
        again(of)
    if not pid:
        return
    parts = [p for _j, p in taken_off(state) if p.get("qbo_payment_id") == pid]
    whole = payment.get("qbo_total_cents") or next((p["qbo_total_cents"] for p in parts if p.get("qbo_total_cents")), None)
    if whole and qbo_recorded(state, pid) >= whole:
        for gone in parts:
            again(gone)


def ask_same_payment(like: tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]) -> None:
    """Stop and ask whether the payment recorded (samepay.recorded_like) is this one; the page sends
    it again with separate once a person says they are two."""
    import domain
    _how, _job, inv, p = like
    said = f"{domain.money(p['amount_cents'])} ({p['reference']}) of {domain._day_words(str(p.get('matched_at') or '')[:10])} is already recorded on {inv.get('number')}."
    raise domain.GateError(f"{said} Record this one too only if it is another payment.", extra={"same_payment": True})


def qbo_recorded(state: dict[str, Any], pid: str) -> int:
    """How much of a QuickBooks payment is recorded, on every job."""
    return sum(p["amount_cents"] for j in state.get("jobs", []) for p in j.get("payments") or [] if p.get("qbo_payment_id") == pid)


# ---------- what stands in the way ----------

def _recorded(payment: dict[str, Any]) -> str:
    """When it was recorded here. A payment from before that was kept has only the day it came in:
    the start of that day, so anything that went out since counts as after it."""
    if payment.get("recorded_at"):
        return payment["recorded_at"]
    day = str(payment.get("matched_at") or payment.get("at") or "")
    return f"{day[:10]}T00:00:00+00:00" if day[11:19] == "12:00:00" else day


def _open_for_this(state: dict[str, Any], job_id: str) -> dict[str, Any]:
    import domain
    job = domain._job(state, job_id)
    if job.get("closed"):
        raise domain.GateError(f"{job['name']} is finished, so its payments stay as they are. Open it again with Add more work, then take the payment off.")
    return job


def _final_waiver_gone(state: dict[str, Any], job: dict[str, Any], since: str, client: str) -> None:
    """The job's final waiver, sent after this money was recorded, says every payment is in. The
    retainage request can carry one too, or an unconditional one an owner sent with it."""
    import domain
    went = [str(inv.get("waiver_sent_at") or "~") for inv in job["invoices"]
            if inv["status"] != "void" and inv.get("waiver_sent") and str(inv.get("waiver_kind") or "").endswith("_final")]
    went += [str(w.get("at") or "~") for inv in job["invoices"] if inv["status"] != "void" for w in inv.get("partial_waivers") or [] if str(w.get("kind") or "").endswith("_final")]
    went += [str(r.get("waiver_sent_at") or "~") for r in job.get("retainage_waivers") or [] if r.get("waiver_sent") and str(r.get("kind") or "").endswith("_final")]
    if not went and domain._final_waiver_went(job):
        went = [str(job.get("waiver_sent_at") or "~")]   # sent before each waiver kept its own day
    if any(at >= since for at in went):
        raise domain.GateError(f"The final lien waiver on {job['name']} went out, and it says every payment is in. {_get_it_back(client)}")
    final = {fid for rec in job.get("records") or [] if rec.get("kind") == "waiver" and domain.record_waiver_kind(rec).endswith("_final") for fid in rec.get("file_ids") or []}
    if any(o.get("at", "") >= since for o in job.get("retainage_overrides") or []) or any(
            e.get("job_id") == job["id"] and e.get("kind") == "retainage" and str(e.get("at") or "") >= since and final & set(e.get("attachments") or [])
            for e in state.get("email_log") or []):
        raise domain.GateError(f"A lien waiver went out with the retainage request after this payment was recorded, and it counts the money as in. {_get_it_back(client)}")


def _get_it_back(client: str) -> str:
    return (f"Ask {client} to send the waiver back, or to agree in writing that it doesn't count, "
            "and keep their answer in the job records. Duracash can't take a waiver back, so the payment stays recorded.")


def _nothing_later(job: dict[str, Any], since: str, after: dict[str, Any] | None = None) -> None:
    """A pay app shows the payments and retainage received before it: one that went out after this
    money was recorded told the client it was in."""
    import domain
    order = job["invoices"]
    start = order.index(after) + 1 if after is not None else 0
    later = [inv for inv in order[start:] if inv["status"] in domain.BILLED_STATUSES and not inv.get("imported")
             # Retainage paid back is in the figures locked with it, whatever day it went.
             and (domain.told_the_client(inv, since) if after is not None else domain.locked_at(inv) >= since)]
    if not later:
        return
    last = later[-1]
    paid = any(p.get("invoice_id") == last["id"] for p in job["payments"])
    way = f"Take off the payment on {last['number']}, then revise or pull it back" if paid else f"Revise or pull back {last['number']}"
    more = "" if len(later) == 1 else ", and the ones before it the same way, newest first"
    raise domain.GateError(f"{domain._numbers(later)} went out after this payment was recorded and told the client it was in. {way}{more}. Then take this payment off.")


def _refund_counts_on_it(job: dict[str, Any], off: Any) -> None:
    """A refund or credit recorded as settled is for money that came in past the contract. off(job)
    takes the payment off a copy, to see whether that much would still have come in."""
    import domain
    recorded = sum(int(s["cents"]) for s in job.get("overbilling_settled") or [])
    if not recorded:
        return
    trial = deepcopy(job)
    off(trial)
    before, m = domain.job_money(job), domain.job_money(trial)
    past = lambda x: max(0, x["payments_cents"] + x["retainage_released_cents"] + x["short_paid_cents"] - x["billing_allowed_cents"])
    if m["overbilling_settled_cents"] < before["overbilling_settled_cents"] or past(m) < min(recorded, past(before)):
        raise domain.GateError(f"{domain.money(recorded)} is recorded as refunded or credited on this job, and it counts on this payment, so the payment stays. "
                               "If the refund never happened either, write what did in the job records.")


# ---------- the pay app's waiver ----------

def _settled_ranges(job: dict[str, Any], invoice: dict[str, Any]) -> list[tuple[int, int, dict[str, Any]]]:
    """Which of the pay app's money each settled waiver covers, as (from, to, waiver) counted in the
    order the payments were recorded: a waiver covers what came in since the one before it."""
    import domain
    entries = [dict(e) for e in invoice.get("partial_waivers") or []]
    at = domain._settled_at(invoice)
    if (invoice.get("waiver_sent") or invoice.get("waiver_not_needed")) and not (entries and entries[-1].get("at") == at):
        # One settled before part payments had waivers of their own covers everything that was in.
        cents = invoice["waiver_cents"] if "waiver_cents" in invoice else domain.received_for(job, invoice)
        entries.append({"cents": int(cents), "at": at, **(invoice.get("waiver_not_needed") or {})})
    base = max(0, int(invoice.get("waiver_covered_cents") or 0) - sum(int(e["cents"]) for e in entries))
    received = domain.received_for(job, invoice)
    out, start = [], base
    for e in entries:
        end = start + int(e["cents"])
        # The job's final waiver names all the pay app received, covered before or not.
        out.append((0 if end > received else start, end, e))
        start = end
    return out


def _waiver_for_it_gone(job: dict[str, Any], invoice: dict[str, Any], start: int, end: int, client: str) -> None:
    import domain
    sent_with = invoice.get("unconditional_override")
    if sent_with:
        raise domain.GateError(f"An unconditional lien waiver went out with {invoice['number']}, and it says the money is in. {_get_it_back(client)}")
    for a, b, waiver in _settled_ranges(job, invoice):
        if waiver.get("client") or not (a < end and start < b):
            continue   # settled by the client's setting: nothing went out, so it goes back with the payment
        day = str(waiver.get("at") or "")[:10]
        if waiver.get("reason"):
            raise domain.GateError(f"The lien waiver for this money was marked as not going out through Duracash on {domain._day_words(day)} ({waiver['reason']}), so {client} may hold a signed one. {_get_it_back(client)}")
        raise domain.GateError(f"The unconditional lien waiver for this money went to {client} on {domain._day_words(day)}. {_get_it_back(client)}")


def _put_waiver_back(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any], was: str, start: int, end: int, settled: int) -> None:
    """The pay app's waiver as the payments left owe it. Called with the payment off and the new
    status set; nothing a person settled covers the payment (_waiver_for_it_gone). settled: the
    cents its settled waivers cover, the ones entered with an imported pay app left out."""
    import domain
    if start == end:
        return   # a refund paid back: past what the pay app billed, so no waiver was for it
    due = bool(invoice.get("waiver_due") and not invoice.get("waiver_sent"))
    base = max(0, int(invoice.get("waiver_covered_cents") or 0) - settled)
    domain._shelve_waiver(invoice)
    parts_owe = domain.partial_waivers_on(domain._payer(state, job["payer_id"]))
    kept, at = [], base
    for e in invoice.get("partial_waivers") or []:
        cents = int(e["cents"])
        lost = max(0, min(end, at + cents) - max(start, at)) if e.get("client") else 0
        at += cents
        if lost and invoice["status"] != "paid" and not parts_owe:
            continue   # settled for the pay app paid in full, and a part payment owes none here
        if cents - lost or not e.get("client"):
            kept.append({**e, "cents": cents - lost})
    covered = base + sum(e["cents"] for e in kept)
    for key in ("partial_waivers", "waiver_covered_cents", "waiver_cents", "waiver_due", "waiver_sent"):
        invoice.pop(key, None)
    if kept:
        invoice["partial_waivers"], invoice["waiver_cents"] = kept, kept[-1]["cents"]
    if covered:
        invoice["waiver_covered_cents"] = covered
    if invoice["status"] not in {"partial", "paid"}:
        return
    left = domain.received_for(job, invoice) - covered
    # Paid short, then its waiver settled: that one stands for the pay app itself, not for a part of it.
    own = bool(kept) and str(kept[-1].get("at") or "") >= str(invoice.get("short_pay_at") or "~")
    if invoice["status"] == "paid" and left <= 0 and not own:
        domain._paid_waiver_comes_due(state, job, invoice)   # nothing left to waive, or the job's final one
    elif left > 0 and due and (invoice["status"] == "paid" or was == "partial" or parts_owe):
        invoice["waiver_due"], invoice["waiver_sent"] = True, False
    elif kept:
        # The last one settled is the pay app's own again. While it is part paid it is in both places (_part_waiver_kept).
        last = kept[-1]
        if last.get("not_needed"):
            invoice.update(waiver_due=False, waiver_sent=False, waiver_not_needed={k: v for k, v in last.items() if k not in {"cents", "not_needed"}})
        else:
            invoice.update(waiver_due=True, waiver_sent=True, waiver_sent_at=last["at"], waiver_kind=last["kind"], waiver_record_id=last.get("record_id") or "")
        if invoice["status"] == "paid":
            kept.pop()
            if not kept:
                invoice.pop("partial_waivers")


def _money_is_open_again(job: dict[str, Any]) -> None:
    """A waiver that was due as the job's final one, because nothing else was owed: something is now."""
    import domain
    if not domain.still_open(job):
        return
    for inv in job["invoices"]:
        if inv.get("final_waiver_owed") and inv.get("waiver_due") and not inv.get("waiver_sent"):
            inv.pop("final_waiver_owed")
            inv["waiver_due"] = False
    keep = []
    for release in job.get("retainage_waivers") or []:
        if not release.get("waiver_sent") and str(release.get("kind") or "").endswith("_final"):
            if release.get("credit") and release.get("waiver_due"):
                continue   # it came due only as the job's final waiver (apply_credit_to_retainage)
            release["kind"] = "unconditional_progress"
        keep.append(release)
    if "retainage_waivers" in job:
        job["retainage_waivers"] = keep


def _job_waiver_follows(job: dict[str, Any]) -> None:
    import domain
    if any("waiver_due" in inv for inv in job["invoices"]) or job.get("retainage_waivers"):
        domain._sync_waiver(job)
    elif job.get("legacy_waiver_pending"):   # the older job-level waiver is all that is left
        job["waiver_due"], job["waiver_sent"] = True, False
    else:
        job["waiver_due"] = job["waiver_sent"] = bool(job.get("waiver_sent_at"))


def _words_follow(state: dict[str, Any], job: dict[str, Any], payment: dict[str, Any], invoice: dict[str, Any], since: str, unshorted: bool) -> None:
    """The job's external status, where it is about this money: what it said before the payment, or
    the plain words for the pay app when more has happened since."""
    import domain
    if job.get("external_status") not in PAYMENT_WORDS_FROM | {None}:   # None: its waiver was marked not needed
        return   # a follow-up, a waiver or a pay app went out since, and says so
    says = job.get("external_status") or ""
    if not unshorted and (says.startswith("Short pay") or (not says and payment.get("words_before") in PAYMENT_WORDS_FROM)):
        return   # about another pay app's short pay, or its waiver marked not needed
    later = [p for p in job["payments"] if _recorded(p) >= since]
    if later and not unshorted and later[-1].get("invoice_id") != invoice["id"]:
        return   # about the newer payment, on another pay app
    if not later and not unshorted and "words_before" in payment and (payment["words_before"] not in PAYMENT_WORDS_FROM or job["payments"]):
        words = payment["words_before"]
        job["external_status"] = words if not str(words or "").endswith("waiver not sent") or domain._pending_waivers(job) else None
        return
    payer = domain._payer(state, job["payer_id"])
    owes = bool(invoice.get("waiver_due") and not invoice.get("waiver_sent"))
    status = invoice["status"]
    if status == "approved":
        words = f"Approved by {invoice['approved_by_payer']}"
        if invoice.get("expected_payment_on"):
            words += f", expect payment {domain._day_words(invoice['expected_payment_on'])}"
    elif status == "sent":
        words = domain.went_status(invoice, payer)
    elif status == "partial":
        words = domain.PARTIAL_WAIVER_STATUS if owes else "Partial payment received"
    else:
        words = "Payment received, waiver not sent" if owes else "Payment received"
    job["external_status"] = words


def _signed_forms_wait(state: dict[str, Any], job: dict[str, Any], tie: str, since: str) -> None:
    """A signed waiver added for this money and not sent names an amount that is off again: someone
    says which payment it is for before it goes with another."""
    import domain
    gone = domain._sent_file_ids(state, job)
    for rec in job.get("records") or []:
        if rec.get("kind") == "waiver" and domain._waiver_tie(rec) == tie and domain.record_waiver_kind(rec).startswith("unconditional") \
                and str(rec.get("added_at") or "") >= since and not set(rec.get("file_ids") or []) & gone:
            for key in ("invoice_id", "release_id"):
                rec.pop(key, None)
            rec["waiver_needs_tie"] = True


# ---------- taking it off ----------

def _reason_for(reason: Any) -> str:
    import domain
    reason = domain._reason(reason)
    if not reason:
        domain._refuse("", {"reason": "Enter why it comes off, like the check bounced."})
    return reason


def _off(job: dict[str, Any], payment: dict[str, Any], since: str) -> bool:
    """The payment off the job and its pay app's status from the ones left. True when a short pay
    accepted with it in was undone: that was about what came in with it, and is accepted again if it
    still stands. One accepted before it (this was the rest coming in late) stays, and grows back."""
    invoice = next(inv for inv in job["invoices"] if inv["id"] == payment["invoice_id"])
    job["payments"] = [p for p in job["payments"] if p is not payment]
    collected = sum(p["amount_cents"] for p in job["payments"] if p.get("invoice_id") == invoice["id"])
    short, ids = str(invoice.get("short_pay_at") or ""), invoice.get("short_pay_payments")
    undone = bool(short) and (payment["id"] in ids if isinstance(ids, list) else since <= short)
    if undone:
        for key in ("short_pay_cents", "short_pay_reason", "short_pay_at", "short_pay_by", "short_pay_payments"):
            invoice.pop(key, None)
    elif short:
        invoice["short_pay_cents"] = max(0, invoice["amount_cents"] - collected)
    if collected >= invoice["amount_cents"] or (short and not undone):
        invoice["status"] = "paid"
    elif collected > 0:
        invoice["status"] = "partial"
    else:
        invoice["status"] = "approved" if invoice.get("approved_at") and invoice.get("approved_by_payer") else "sent"
    return undone


def take_off_payment(state: dict[str, Any], job_id: str, payment_id: str, reason: Any, actor: str = "owner", today: Any = None) -> dict[str, Any]:
    """Take a payment off its pay app, which opens again as the payments left say."""
    import domain
    job = _open_for_this(state, job_id)
    payment = next((p for p in job["payments"] if p.get("id") == payment_id), None)
    if not payment:
        raise domain.GateError("That payment is not on this job any more.")
    if payment.get("imported"):
        raise domain.GateError("This payment was entered with the pay apps billed before Duracash. Correct it under Earlier pay apps on the job.")
    invoice = next((inv for inv in job["invoices"] if inv["id"] == payment.get("invoice_id")), None)
    if not invoice or invoice["status"] not in {"partial", "paid"}:
        raise domain.GateError("This payment isn't on a pay app that is paid or part paid, so there is nothing to open again.")
    client = domain._payer(state, job["payer_id"])["name"]
    since = _recorded(payment)
    mine = [p for p in job["payments"] if p.get("invoice_id") == invoice["id"]]
    start = sum(p["amount_cents"] for p in mine[:next(n for n, p in enumerate(mine) if p is payment)])
    # What a refund paid back put past the pay app's amount is in no waiver of it.
    received = domain.received_for(job, invoice)
    start, end = min(start, received), min(start + payment["amount_cents"], received)
    _waiver_for_it_gone(job, invoice, start, end, client)
    _final_waiver_gone(state, job, since, client)
    _nothing_later(job, since, invoice)
    reason = _reason_for(reason)

    at = next(n for n, p in enumerate(job["payments"]) if p is payment)
    _refund_counts_on_it(job, lambda trial: _off(trial, trial["payments"][at], since))
    was = invoice["status"]
    settled = sum(int(e["cents"]) for _a, _b, e in _settled_ranges(job, invoice))
    late = domain.prompt_pay.late(state, job, today)
    unshorted = _off(job, payment, since)
    domain.prompt_pay.payment_off(state, job, invoice, late, today)   # unpaid again past its Georgia date
    _put_waiver_back(state, job, invoice, was, start, end, settled)
    _signed_forms_wait(state, job, invoice["id"], since)
    _money_is_open_again(job)
    _job_waiver_follows(job)
    _words_follow(state, job, payment, invoice, since, unshorted)
    now = domain.utcnow()
    job.setdefault("payments_taken_off", []).append(
        {**payment, "number": invoice["number"], "taken_off_at": now, "taken_off_by": actor, "taken_off_reason": reason})
    domain._refresh_draft_gate(job, state)   # what is left to collect decides the waiver on a final draft
    domain.audit(state, job_id, "payment_taken_off",
                 f"{actor} took {domain.money(payment['amount_cents'])} ({payment['reference']}) off {invoice['number']}: {reason}."
                 + (" The short pay accepted on it is undone." if unshorted else ""), actor)
    return job


def take_off_retainage(state: dict[str, Any], job_id: str, payment_id: str, reason: Any, actor: str = "owner") -> dict[str, Any]:
    """Take off retainage recorded as received: it is held again, and its own waiver is not due."""
    import domain
    job = _open_for_this(state, job_id)
    payments = job.get("retainage_payments") or []
    payment = next((p for n, p in enumerate(payments) if retainage_payment_id(p, n) == payment_id), None)
    if not payment:
        raise domain.GateError("That retainage payment is not on this job any more.")
    client = domain._payer(state, job["payer_id"])["name"]
    since = _recorded(payment)
    waivers = job.get("retainage_waivers") or []
    release = next((r for r in waivers if r["id"] == payment.get("release_id")), None) if payment.get("release_id") else \
        next((r for r in waivers if not r.get("credit") and all(r.get(k) == payment.get(k) for k in ("amount_cents", "reference", "at"))), None)
    if release and release.get("waiver_sent"):
        raise domain.GateError(f"The unconditional lien waiver for this retainage went to {client} on {domain._day_words(str(release.get('waiver_sent_at') or '')[:10])}. {_get_it_back(client)}")
    off = (release or {}).get("waiver_not_needed")
    if off and not off.get("client"):
        raise domain.GateError(f"The lien waiver for this retainage was marked as not going out through Duracash on {domain._day_words(str(off.get('at') or '')[:10])} ({off.get('reason')}), so {client} may hold a signed one. {_get_it_back(client)}")
    _final_waiver_gone(state, job, since, client)
    draft = next((inv for inv in job["invoices"] if inv.get("retainage_release") and inv["status"] in domain.DRAFT_STATUSES), None)
    if draft:
        raise domain.GateError(f"{draft['number']} bills the rest of the retainage and is still a draft. Delete it first, then take this payment off.")
    _nothing_later(job, since)
    reason = _reason_for(reason)

    released = max(0, int(job.get("retainage_released_cents") or 0) - payment["amount_cents"])
    _refund_counts_on_it(job, lambda trial: trial.update(retainage_released_cents=released))
    job["retainage_payments"], job["retainage_released_cents"] = [p for p in payments if p is not payment], released
    if release:
        job["retainage_waivers"] = [r for r in waivers if r is not release]
        _signed_forms_wait(state, job, release["id"], since)
    _money_is_open_again(job)
    _job_waiver_follows(job)
    now = domain.utcnow()
    job.setdefault("retainage_taken_off", []).append(
        {**payment, "id": payment_id, "release_id": (release or {}).get("id") or "", "taken_off_at": now, "taken_off_by": actor, "taken_off_reason": reason})
    domain._refresh_draft_gate(job, state)
    domain.audit(state, job_id, "retainage_taken_off",
                 f"{actor} took off {domain.money(payment['amount_cents'])} of retainage recorded as received ({payment['reference']}): {reason}. It is held again.", actor)
    return job


def record_payment_again(state: dict[str, Any], job_id: str, payment_id: str, actor: str = "owner", separate: bool = False) -> dict[str, Any]:
    """Put a payment taken off back on its pay app, because a person said to: the one QuickBooks
    still shows, say, as QuickBooks shows it now. It is recorded like any other (match_payment).
    When it is recorded already (samepay.py) that is said instead; when it only may be, the person is
    asked, and separate is their answer that they are two."""
    import domain
    job = domain._open_job(state, job_id)
    gone = next((p for p in job.get("payments_taken_off") or [] if p.get("id") == payment_id), None)
    if not gone:
        raise domain.GateError("That payment is not in the list of payments taken off.")
    if gone.get("again_at"):
        raise domain.GateError("That payment is already recorded again.")
    # Looked for as it is about to be recorded: as QuickBooks shows it now, when that is known.
    seen = gone.get("qbo_seen") or {}
    ref = str(seen.get("number") or "") if gone.get("qbo_by_day") or str(gone["reference"]).startswith("manual-") else gone["reference"]
    cents, day = seen.get("cents") or gone["amount_cents"], seen.get("day") or ("" if gone.get("undated") else str(gone.get("matched_at") or "")[:10])
    facts = domain.pay_facts(ref=ref, cents=cents, day=day, qbo_id=gone.get("qbo_payment_id"), pay_app=gone.get("number") or "")
    like = domain.recorded_like(state, job, gone["invoice_id"], facts, skip=("id",))
    if like:
        how, _job, inv, p = like
        whole = bool(p.get("qbo_payment_id")) and p.get("qbo_total_cents") == p["amount_cents"]
        # The same check: on this pay app, or all of it on another as QuickBooks has it. A check typed
        # on two pay apps can be one split in two equal parts, so that is asked.
        if how == "number" and (p.get("invoice_id") == gone["invoice_id"] or whole):
            raise domain.GateError(f"This check is already recorded on {inv.get('number')} as {p['reference']}. Take that one off first if this is the one to keep.")
        if not separate:
            ask_same_payment(like)
    whole = seen.get("total_cents") or gone.get("qbo_total_cents")
    if whole and gone.get("qbo_payment_id"):
        # Another part of it can be recorded since: never more than QuickBooks shows in all.
        cents = min(cents, whole - qbo_recorded(state, gone["qbo_payment_id"]))
        if cents <= 0:
            raise domain.GateError("This QuickBooks payment is already recorded.")
    done = domain.match_payment(state, job_id, cents,
                                ref, actor, invoice_id=gone["invoice_id"],
                                received_on=(seen.get("day") or str(gone.get("matched_at") or "")[:10]) or None,
                                qbo_payment_id=gone.get("qbo_payment_id"), qbo_total_cents=whole, again_of=gone, separate=True)
    for key in ("qbo_line", "qbo_number"):   # what QuickBooks showed, for telling a change there since (qbo_sync._changed), and its check number
        if gone.get(key):
            job["payments"][-1][key] = gone[key]
    return done


# ---------- what the confirm says ----------

STATUS_SAYS = {"sent": "Sent", "approved": "Approved", "partial": "Partly paid", "paid": "Paid"}


def take_off_preview(state: dict[str, Any], job_id: str, payment_id: str, retainage: bool = False) -> dict[str, Any]:
    """What taking it off would change, in words, worked out on a copy so nothing changes: refuses
    as the real one does, so a page never offers a confirm that can't go through."""
    import domain
    job = domain._job(state, job_id)
    trial = {**state, "jobs": [deepcopy(j) if j is job else j for j in state["jobs"]], "audit": list(state.get("audit") or [])}
    run = take_off_retainage if retainage else take_off_payment
    after = run(trial, job_id, payment_id, "preview", "preview")
    m, m0 = domain.job_money(after), domain.job_money(job)
    owed = lambda j: {o["id"]: o for o in domain._waiver_owed(j)}
    was, now = owed(job), owed(after)
    lines = []
    if retainage:
        gone = after["retainage_taken_off"][-1]
        lines.append(f"{domain.money(gone['amount_cents'])} goes back to retainage held: {domain.money(m['retainage_open_cents'])} in all.")
        if gone.get("release_id") in was:
            lines.append("The lien waiver for it is no longer due.")
    else:
        gone = after["payments_taken_off"][-1]
        inv0 = next(i for i in job["invoices"] if i["id"] == gone["invoice_id"])
        inv = next(i for i in after["invoices"] if i["id"] == gone["invoice_id"])
        left = max(0, domain._owed_on(after, inv)) if inv["status"] in domain.OPEN_FOR_PAYMENT else 0
        if inv["status"] in domain.OPEN_FOR_PAYMENT:
            lines.append(f"{inv['number']} goes {'back to ' if inv['status'] != inv0['status'] else 'on as '}{STATUS_SAYS[inv['status']]}, with {domain.money(left)} still owed. Follow-ups on it go by that again.")
        elif inv.get("short_pay_cents"):
            lines.append(f"{inv['number']} stays Paid, {domain.money(inv['short_pay_cents'])} short.")
        else:
            lines.append(f"{inv['number']} stays Paid.")
        if inv0.get("short_pay_at") and not inv.get("short_pay_at"):
            lines.append(f"The {domain.money(inv0.get('short_pay_cents') or 0)} short pay accepted on it is undone. Accept it again if it still stands.")
        if inv["id"] in was:
            lines.append(f"Its lien waiver stays due, for {domain.money(domain.waiver_cents(after, inv))}." if inv["id"] in now else "Its lien waiver is no longer due.")
        if gone.get("qbo_payment_id"):
            lines.append("Nothing changes in QuickBooks, and the daily sync won't put it back.")
    others = [o["number"] for key, o in was.items() if key not in now and key not in {gone.get("invoice_id"), gone.get("release_id")}]
    if others:
        lines.append(f"The final lien waiver ({', '.join(others)}) is no longer due, since money is owed again.")
    if m0["outstanding_cents"] != m["outstanding_cents"]:
        lines.append(f"The job shows {domain.money(m['outstanding_cents'])} owed, not {domain.money(m0['outstanding_cents'])}.")
    lines.append("The payment stays on the list as taken off, with your name and the reason.")
    return {"payment_id": payment_id, "retainage": retainage, "amount_cents": gone["amount_cents"], "changes": lines}
