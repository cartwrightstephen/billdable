// The words the app uses (R6-01, the glossary in docs/improvement-plan.md section 4): what a
// company that bills homeowners in draws sees in place of "pay app", and the History pills as
// sentences instead of action codes. Nothing here reads the page; app.js sets the billing style
// when the company's data arrives, so node can test it (tests/js/terms.test.mjs).

import { words } from "./format.js";

// Company setting billing_style: "pay_apps" (the default) or "draws" (homeowners, R6-01).
let style = "pay_apps";

export function setBillingStyle(value) { style = value === "draws" ? "draws" : "pay_apps"; }

export function billingStyle() { return style; }

// One word per style. The PA- numbers on the documents stay as they are.
export const TERM = {
  pay_apps: { one: "pay app", many: "pay apps", One: "Pay app", Many: "Pay apps" },
  draws: { one: "draw", many: "draws", One: "Draw", Many: "Draws" },
};

export function term(key) { return TERM[style][key]; }

// Fixed copy with "pay app" in it, in the company's word: "Draft pay app" reads "Draft draw" in
// draws mode. Only for the app's own words, never for what someone typed (a job name, a note).
export function termText(text, s = style) {
  if (s !== "draws" || !text) return text;
  return String(text)
    .replace(/\bPay [Aa]pps\b/g, "Draws").replace(/\bpay apps\b/g, "draws")
    .replace(/\bPay [Aa]pp\b/g, "Draw").replace(/\bpay app\b/g, "draw")
    .replace(/\bPAY APPS\b/g, "DRAWS").replace(/\bPAY APP\b/g, "DRAW");
}

// The History pill for each action in the activity log: a short sentence, not the code
// ("Approve send" read like an order). Codes not listed fall back to their words.
export const ACTION_WORDS = {
  job_paperwork: "Supporting documents changed",
  approve_send: "Pay app sent", submitted_another_way: "Pay app submitted another way", submission_proof: "Proof it was submitted", draft_invoice: "Pay app drafted", record_progress: "Progress recorded",
  draft_replaced: "Draft replaced", draft_kept: "Draft kept as it was", draft_skipped: "Draft replaced", void_draft: "Draft deleted", void_sent: "Pay app pulled back",
  prompt_pay_terms: "Prompt pay answers changed", prompt_pay_dates: "Prompt pay dates changed",
  match_payment: "Payment recorded", short_pay: "Short pay accepted", retainage_paid: "Held-back money received",
  payment_taken_off: "Payment taken off", retainage_taken_off: "Held-back money taken off",
  chase_retainage: "Asked for held-back money", follow_up: "Follow-up sent", contact_noted: "Conversation logged",
  send_waiver: "Waiver sent", job_done: "Work finished", final_override: "Override: final pay app with one unpaid", undo_done: "Back to in progress", close_job: "Job finished",
  reopen_job: "Job reopened", create_job: "Job added", edit_job: "Job changed", delete_job: "Job deleted",
  contract_changed: "Contract changed", add_co: "Change order added", approve_co: "Change order signed",
  withdraw_co: "Change order withdrawn", include_co: "Change order put on the bill", change_order_off_draft: "Change order taken off the draft",
  request_co_signature: "Signature requested", co_signed_copy: "Signed copy filed", co_work_started: "Change order work started",
  co_signed_after_start: "Change order signed after work started", co_client_logged: "Client logged the change order",
  price_co: "Change order priced", closeout_override: "Override: finished without closeout documents",
  payapp_approved: "Pay app approved", payapp_approval_cleared: "Pay app approval cleared", approvers_set: "Pay app approvers changed",
  add_record: "Added to the job records", edit_record: "Job record changed",
  add_evidence: "Added to the job records", attach_record: "Supporting documents added", packet_attachment: "Supporting documents added",
  packet_resolved: "Override: I have this", packet_soft_check: "Supporting document checked before sending", job_paperwork_gates: "Hard stops and checks changed", daily_record_edit: "Job record changed", row_dismissed: "Reminder dismissed", packet_confirmed: "Document checked", document_flagged: "Document check warning", paperwork_detached: "Supporting documents taken off", paperwork_not_needed: "Supporting documents not needed", paperwork_needed: "Supporting document needed again",
  field_total_corrected: "Field total corrected", quantities_import_undone: "Quantity import undone", overbilling_settled: "Overbilling refunded or credited", overbilling_settled_dropped: "Refund or credit no longer counts", retainage_credited: "Signed credit taken off retainage", waiver_looked_at: "Waiver file looked at",
  daily_record: "Job record saved", pencil_sent: "Draft sent for their review", pencil_response: "Client answered the draft", pencil_fixed: "Asked for signatures",
  payer_received: "Client opened it", payer_approved: "Client approved", payer_question: "Client asked a question",
  reply_captured: "Client replied", learn_rejection: "Client's reason saved", playbook_learned: "Client playbook learned",
  playbook_update: "Client playbook changed", payer_add: "Client added", payer_merge: "Clients merged", payer_delete: "Client deleted", payer_kept: "Client kept",
  import_filed: "Added to the job", import_undone: "Taken off the job", sov_saved: "Schedule of values saved", payapp_amount_changed: "Pay app amount changed", payapp_period: "Pay app date changed", sov_removed: "Schedule of values removed",
  billing: "Billing changed", company_update: "Company changed", team: "Team changed", team_join: "Joined the team",
  qbo_connected: "QuickBooks connected", qbo_disconnected: "QuickBooks disconnected",
  qbo_pushed: "Sent to QuickBooks", qbo_synced: "QuickBooks sync", qbo_settings: "QuickBooks items chosen", qbo_linked: "Client linked to QuickBooks", read_only: "Read-only changed",
  docusign_connected: "DocuSign connected", docusign_disconnected: "DocuSign disconnected", docusign_settings: "DocuSign settings changed",
  docusign_sent: "Opened for signing in DocuSign", docusign_completed: "Signed in DocuSign", docusign_ended: "Declined or voided in DocuSign",
  unconditional_override: "Sent with an unconditional waiver", unconditional_mention_confirmed: "Confirmed a file that mentions an unconditional waiver", waiver_answer: "Said which waiver it is", waiver_answer_changed: "Changed which waiver it is", waiver_type: "Waiver type set", waiver_not_needed: "No waiver through Duracash",
  daily_quantities_not_applied: "Quantities not added", quantities_imported: "Quantities imported",
  payapp_attachments: "Email attachments changed", record_work: "Ticket tied to work", record_filed: "Job record filed",
};

// The pill's words for an action code (escaped, as words() is), in the company's word.
export function actionWords(code) {
  const known = ACTION_WORDS[code];
  return known ? termText(known) : words(code);
}

