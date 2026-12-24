"""Revise: a sent pay app goes back to a draft to be corrected (Siteline comparison, item 5).

Pull back (domain.void_sent_pay_app) withdraws a pay app and bills again under a new number.
Revise keeps the pay app and its number: it goes back to a draft, is corrected, approved again
and sent again. Before it changes, what went out is kept on it as a revision, in
invoice["revisions"]: the PDF as the client got it (saved as a file, through save_pdf) and its
figures, lines, dates and approvals, so the earlier version stays viewable in its history.

Only one sent and not paid: no payment recorded on it, no retainage paid that it holds, nothing
sent or drafted after it on the job. The approvals given for the version that went are cleared,
since a changed pay app is signed again, and the client's link to it stops working until it goes
again (a new link is made then). The client is not emailed: the corrected pay app is.

Imported at the bottom of domain/__init__.py (from .revise import *). Helpers from domain are
imported inside each function, so the two modules never import each other at load time.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

__all__ = ["revise_sent_pay_app", "REVISABLE"]

REVISABLE = {"sent", "approved"}
# What the client and the send set on a pay app; kept on the revision, then cleared.
SENT_FIELDS = ("sent_at", "sent_on", "approved_by", "due_on", "received_at", "received_by", "approved_at", "approved_by_payer",
               "expected_payment_on", "approvals", "approvals_frozen_at", "contract_at_send", "payer_token",
               "last_follow_up_at", "conditional_waiver_kind", "unconditional_override",
               "submitted",
               "prompt_pay", "prompt_pay_notice")   # its prompt pay dates and notice are the version's that went


def revise_sent_pay_app(state: dict[str, Any], job_id: str, invoice_id: str, reason: str, actor: str = "owner",
                        save_pdf: Callable[[dict[str, Any], dict[str, Any]], str] | None = None, report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Put a sent, unpaid pay app back to a draft for revision, keeping a snapshot of what went.
    save_pdf(job, invoice) stores the PDF as it is now and returns the file id ("" if it can't).
    report["draft_change"] says what a field total corrected since it went did to it (_field_since)."""
    import domain
    job = domain._open_job(state, job_id)
    invoice = next((inv for inv in job["invoices"] if inv["id"] == invoice_id), None)
    if not invoice or invoice.get("status") not in REVISABLE or not invoice.get("sent_at"):
        if invoice and invoice.get("status") in domain.DRAFT_STATUSES:
            raise domain.GateError(f"{invoice['number']} is a draft already. Change it, then send it.")
        raise domain.GateError("Pick a pay app that has gone out and isn't paid. A paid one is corrected on the next pay app.")
    domain.not_imported(invoice, "revised")
    number = invoice["number"]
    if any(p.get("invoice_id") == invoice["id"] for p in job.get("payments", [])):
        raise domain.GateError(f"A payment is recorded on {number}, so it can't go back to a draft. Correct the next pay app instead.")
    if domain._holds_paid_retainage(job, invoice):
        raise domain.GateError(f"Retainage recorded as paid is held on {number}, so it can't go back to a draft. Correct the next pay app instead.")
    later = [inv for inv in job["invoices"][job["invoices"].index(invoice) + 1:] if inv["status"] != "void"]
    if later:
        nxt = later[0]
        if nxt["status"] in domain.DRAFT_STATUSES:
            raise domain.GateError(f"Delete the draft {nxt['number']} first, then revise {number}.")
        raise domain.GateError(f"{nxt['number']} went out after it. Only the latest pay app can be revised.")
    reason = domain._reason(reason)
    if not reason:
        domain._refuse("", {"reason": "Enter what needs correcting, like the quantity on line 3."})
    now = domain.utcnow()
    file_id = ""
    if save_pdf:
        try:
            file_id = save_pdf(job, invoice) or ""
        except domain.GateError:
            file_id = ""
    revisions = invoice.setdefault("revisions", [])
    from .gawaivers import _waiver_files
    waivers = sorted(_waiver_files(job, invoice.get("packet") or [], invoice.get("extra_record_ids"), invoice.get("excluded_file_ids")))
    revisions.append({
        "n": len(revisions) + 1,
        "at": now,
        "by": actor,
        "reason": reason,
        "status_was": invoice["status"],
        "amount_cents": invoice["amount_cents"],
        "gross_cents": invoice.get("gross_cents", invoice["amount_cents"]),
        "retainage_cents": invoice.get("retainage_cents", 0),
        "period_to": invoice.get("period_to", ""),
        "lines": deepcopy(invoice.get("lines") or []),
        "figures": domain.payapp_figures(job, invoice),
        "file_id": file_id,
        **({"waiver_file_ids": waivers} if waivers else {}),   # the client still holds them (gawaivers.py)
        # Who signed the version that went, as its page shows them (network address and browser stay off).
        "signatures": domain.signed_approvals(state, job, invoice) if invoice.get("approvals_frozen_at") else [],
        **{k: deepcopy(invoice[k]) for k in SENT_FIELDS if invoice.get(k) and k not in {"payer_token", "contract_at_send", "approvals", "approvals_frozen_at"}},
    })
    for k in SENT_FIELDS:
        invoice.pop(k, None)
    invoice["sent_at"] = None
    invoice["approved_by"] = None
    invoice["revised_at"] = now
    invoice["status"] = "draft"
    # It reads the contract as it is now, so a change order signed since it went gets its line on the
    # sheet, with nothing this period (one billed on it unsigned has its own row, sov.co_rows).
    own = {line.get("co_id") for line in invoice.get("lines") or []}
    for line in domain.sov.lines(job):
        if line.get("co_id") and line["co_id"] not in own:
            domain.sheet_takes_line(job, invoice, line["id"])
    domain._refresh_draft_gate(job, state)
    job["external_status"] = f"{number} back to a draft for revision"
    domain.audit(state, job_id, "payapp_revised",
                 f"{actor} put {number} ({domain.money(revisions[-1]['amount_cents'])}) back to a draft to revise it: {reason}. "
                 f"The version {domain.went_words(revisions[-1])} {domain.sent_day(revisions[-1])} is kept as revision {revisions[-1]['n']}"
                 + ("." if file_id else ", without its PDF (it couldn't be made).")
                 + (f" QuickBooks invoice {invoice['qbo'].get('doc_number') or invoice['qbo'].get('invoice_id')} still shows "
                    f"{domain.money(invoice['qbo'].get('total_cents') or 0)} until it is sent again and sent to QuickBooks."
                    if (invoice.get("qbo") or {}).get("invoice_id") else ""), actor)
    since = _field_since(state, job, invoice)
    if since and report is not None:
        report["draft_change"] = since
    job["external_status"] = f"{number} back to a draft for revision"
    return job


def _field_since(state: dict[str, Any], job: dict[str, Any], invoice: dict[str, Any]) -> str:
    """A pay app back to a draft bills what it billed when it went, and the field totals may have been
    corrected since (Dec 23 hunt: corrected below what it billed, it came back still billing the old
    quantity, with nothing said). As Correct field total does to an open draft: a line whose figure
    wasn't typed on it follows the field total, and the draft is drafted again. Each line's quantity
    to date is the draft's own again first, where it only followed the field total since: more work
    recorded since waits for Progress Pay App, as with any draft. Left as it went when lowering it would
    leave nothing to bill. Returns what became of it, in words; "" when no total was corrected lower."""
    import domain
    import sov
    if job.get("work_status") == "complete" or invoice.get("retainage_release") or not invoice.get("sov_sheet"):
        return ""
    on = {e["line_id"]: e for e in invoice["sov_sheet"]}
    with_it = sov.billed(job)["qty_by_line"]
    without = sov.billed(job, skip=invoice)["qty_by_line"]
    lower = []
    for line in sov.lines(job):
        e = on.get(line["id"])
        if e is None or "field_milli" not in line or "qty_milli_to_date" not in e:
            continue
        if line["done_milli"] == sov.suggested_done(line, with_it.get(line["id"], 0)):
            line["done_milli"] = e["qty_milli_to_date"]
        want = sov.suggested_done(line, without.get(line["id"], 0))
        if want < line["done_milli"] == e.get("field_milli_at_draft", line["done_milli"]):
            lower.append((line, want))
    job["completed_value_cents"] = sov.totals({"sov": {"op_bp": sov.op_bp(job), "lines": [sov.anticipated(job, l) for l in sov.lines(job)]}})["to_date_cents"]
    if not lower:
        return ""

    def follow(st: dict[str, Any]) -> bool:
        j = domain._job(st, job["id"])
        goes = {line["id"]: want for line, want in lower}
        for line in sov.lines(j):
            line["done_milli"] = goes.get(line["id"], line["done_milli"])
        domain._redraft(st, j, next(inv for inv in j["invoices"] if inv["id"] == invoice["id"]), "at the field totals corrected since it went")
        return any(inv["status"] in domain.DRAFT_STATUSES for inv in j["invoices"])

    if follow(deepcopy(state)):
        follow(state)
        new = next(inv for inv in job["invoices"] if inv["status"] in domain.DRAFT_STATUSES)
        return (f"{new['number']} went from {domain.money(invoice['amount_cents'])} to {domain.money(new['amount_cents'])}: "
                "it bills the field totals corrected since it was sent.")
    words = " and ".join(f"{domain._qty_words(line, line['done_milli'])} of {domain.sov_line_name(line)}, where the field total is now {domain._qty_words(line, want)}" for line, want in lower)
    said = (f"{invoice['number']} still bills {words}. Lowering it would leave nothing to bill, so it is as it went. "
            "Enter the right quantities on it, or use Delete draft to withdraw it.")
    domain.audit(state, job["id"], "payapp_revised", said, "duracash")
    return said
