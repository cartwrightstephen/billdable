"""The Dec 23 hunt, documents and dates: a send or work marked done on a US evening keeps the
sender's own day (the Georgia waiver's 90 days, the lien deadline, the date on both pay app
PDFs); a client's own form with a "Payment due date" field can be sent; merged clients keep the
removed one's document requirements and forms; a credit or $0 change order isn't asked for work;
a closed job's expired document stops reminding; a lien reminder never names a day gone by; and
a waiver signed in DocuSign is filed as the type of the form that was signed."""

import re
import sys
import types
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import compliance
import docusign
import docusign_http
import domain
import gcforms
import outbox
import payapp_pdf
import reminders
from test_compliance import company
from test_money import clear_packet, new_job, new_state
from test_r2_ga_last_money import GA, pay_app_with_waiver, retainage_job
from waiver_help import signed_waiver

UTC_TODAY = datetime.now(timezone.utc).date()
EVENING = (UTC_TODAY - timedelta(days=1)).isoformat()   # the sender's own day at 8:30 pm in Atlanta: UTC's is a day on
LATE = "2026-12-23T01:30:00+00:00"                       # 8:30 pm in Atlanta on Dec 22


def waiver_sent(today):
    """PA-01 with its conditional progress waiver on a Georgia job, sent from a page that says it is `today`."""
    state = new_state()
    job = new_job(state, contract=1_000_000)
    job["address"] = GA
    domain.record_progress(state, job["id"], 400_000)
    inv = clear_packet(state, job)
    rec = signed_waiver(state, job["id"], "conditional_progress", "Conditional waiver")
    domain.change_payapp_attachments(state, job["id"], inv["id"], "add_record", rec["id"])
    domain.answer_waiver_question(state, job["id"], rec["id"], "conditional", "Owner")
    approve_help.approve_and_send(state, job["id"], "Owner", today=today)
    return state, job, inv


class GeorgiaWaiverClock(unittest.TestCase):
    def test_the_90_days_start_on_the_senders_own_day(self):
        state, job, inv = waiver_sent(EVENING)
        self.assertEqual(state["email_log"][-1]["day"], EVENING)
        clock = domain.ga_waiver_clocks(state, job)[0]
        self.assertEqual(clock["sent_on"].isoformat(), EVENING)
        self.assertEqual(clock["takes_effect"], date.fromisoformat(EVENING) + timedelta(days=90))

    def test_an_email_from_before_the_day_was_kept_counts_from_the_earliest_day_it_could_be(self):
        state, job, inv = pay_app_with_waiver()
        mail = state["email_log"][-1]
        mail.pop("day", None)
        for at, day in ((LATE, "2026-12-22"), ("2026-12-22T18:00:00+00:00", "2026-12-22"), ("2026-12-22T11:00:00+00:00", "2026-12-21")):
            mail["at"] = inv["sent_at"] = at
            clock = domain.ga_waiver_clocks(state, job)[0]
            self.assertEqual(clock["sent_on"].isoformat(), day, at)
        mail["at"] = LATE
        texts = [r["text"] for r in domain.affidavit_rows(state, job, date(2027, 3, 22))]
        self.assertEqual(len(texts), 1)
        self.assertIn("is now in effect (Mar 22, 2027)", texts[0], "never a day later than the truth")

    def test_a_retainage_request_keeps_its_day_and_a_resend_doesnt_copy_it(self):
        state, job = retainage_job()
        domain.chase_retainage(state, job["id"], "Owner", today=EVENING)
        mail = state["email_log"][-1]
        self.assertEqual(mail["day"], EVENING)
        clock = next(c for c in domain.ga_waiver_clocks(state, job) if c["item_id"] == "retainage")
        self.assertEqual(clock["sent_on"].isoformat(), EVENING)
        self.assertIn("day", outbox.SEND_FIELDS, "sent again is another day's send")


class LienDeadlineFromTheCrewsDay(unittest.TestCase):
    def claim(self, state, job):
        picture = compliance.job_liens(state, job, date(2026, 12, 1))
        return picture["inputs"]["last_furnished_on"], next(r for r in picture["deadlines"] if r["key"] == "lien_claim")["last_day"]

    def test_work_marked_done_on_a_us_evening(self):
        state = company()
        job = state["jobs"][0]
        job.update(work_status="complete", completed_at="2026-10-01T00:30:00+00:00", started_on="2026-08-01")
        self.assertEqual(self.claim(state, job), ("2026-09-30", "2026-12-29"), "no day kept: the earliest it could have been")
        job["completed_on"] = "2026-09-30"
        self.assertEqual(self.claim(state, job), ("2026-09-30", "2026-12-29"))
        job.update(completed_at="2026-10-01T15:00:00+00:00", completed_on="2026-10-01")
        self.assertEqual(self.claim(state, job), ("2026-10-01", "2026-12-30"), "the day kept is the day used")

    def test_mark_done_keeps_the_page_day_and_undo_takes_it_off(self):
        state = new_state()
        job = new_job(state)
        domain.record_progress(state, job["id"], 100_000)
        domain.mark_done(state, job["id"], "Owner", today=EVENING)
        self.assertEqual(job["completed_on"], EVENING)
        self.assertEqual(compliance._furnishing(state, job)[1:], (EVENING, "work_done"))
        domain.undo_mark_done(state, job["id"], "Owner")
        self.assertNotIn("completed_on", job)


class PayAppDate(unittest.TestCase):
    def sent(self):
        state = new_state()
        job = new_job(state, client_type="gc")
        domain.update_payer(state, state["payers"][0]["id"], {"payment_terms_days": 30})
        domain.record_progress(state, job["id"], 1_000_000, period_end=EVENING)
        inv = clear_packet(state, job)
        approve_help.approve_and_send(state, job["id"], "Owner", today=EVENING)
        return state, job, inv

    def printed(self, state, job, inv):
        pdf, _ = payapp_pdf.for_invoice(state, job["id"], inv["id"])
        text = pdf + b"".join(zlib.decompress(m) for m in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S) if m[:1] == b"x")
        return re.findall(rb"Date (\d{4}-\d\d-\d\d)", text)[0].decode()

    def test_both_pdfs_print_the_senders_own_day(self):
        state, job, inv = self.sent()
        self.assertEqual(inv["sent_on"], EVENING)
        self.assertEqual(self.printed(state, job, inv), EVENING)
        self.assertEqual(gcforms.payapp_values(state, job, inv)[0]["application_date"].isoformat(), EVENING)

    def test_one_sent_before_the_day_was_kept_prints_as_it_did(self):
        state, job, inv = self.sent()
        del inv["sent_on"]
        inv["sent_at"] = LATE
        self.assertEqual(self.printed(state, job, inv), "2026-12-23")
        self.assertEqual(gcforms.payapp_values(state, job, inv)[0]["application_date"].isoformat(), "2026-12-23")

    def test_a_revised_pay_app_sent_again_takes_the_new_day(self):
        state, job, inv = self.sent()
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Line 1 was short", "Owner")
        self.assertNotIn("sent_on", inv)
        self.assertEqual(inv["revisions"][-1]["sent_on"], EVENING)
        clear_packet(state, job)
        approve_help.approve_and_send(state, job["id"], "Owner", today=UTC_TODAY.isoformat())
        self.assertEqual(inv["sent_on"], UTC_TODAY.isoformat())


class DueDateOnTheClientsForm(unittest.TestCase):
    def test_a_form_with_the_payment_due_date_can_be_sent(self):
        state = new_state()
        job = new_job(state, client_type="gc")
        payer = state["payers"][0]
        domain.update_payer(state, payer["id"], {"payment_terms_days": 30})
        domain.record_progress(state, job["id"], 1_000_000)
        inv = clear_packet(state, job)
        state["gc_forms"] = {"settings": {}, "templates": [{
            "id": "gcf-1", "payer_id": payer["id"], "form_type": "payapp", "version": 1, "file_id": "f1",
            "fields": [{"name": "DueDate", "kind": "text", "page": 1, "rect": [0, 0, 10, 10], "max_len": 0, "on": ""}],
            "mapping": [{"field": "DueDate", "source": "payment_due"}], "placed": [], "pages": [{"width": 612, "height": 792}]}]}
        self.assertNotIn("due_on", inv)
        self.assertEqual(gcforms.send_problems(state, job["id"]), [])
        self.assertEqual(gcforms.payapp_values(state, job, inv, UTC_TODAY)[0]["payment_due"].isoformat(), domain.payment_due_on(payer, UTC_TODAY.isoformat()))
        self.assertNotIn("due_on", inv, "worked out, not saved: the send sets it")

        def their_form(st, job_id):
            problems = gcforms.send_problems(st, job_id)
            if problems:
                raise domain.GateError(problems[0])
        approve_help.sign_all(state, job["id"])
        domain.approve_and_send(state, job["id"], reviewed=domain.review_stamp(state, job, inv), client_form_check=their_form)
        self.assertEqual(inv["status"], "sent")
        # No terms, no date: the field is still asked for.
        domain.update_payer(state, payer["id"], {"payment_terms_days": ""})
        domain.record_progress(state, job["id"], 2_000_000)
        self.assertTrue(any("Payment due date" in p for p in gcforms.send_problems(state, job["id"])))


class MergedClients(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.job = new_job(self.state, customer="Ironleaf", client_type="gc")
        new_job(self.state, name="Other", customer="Ironleaf GC", client_type="gc")
        self.a, self.b = self.state["payers"][0], self.state["payers"][1]
        self.today = date(2026, 12, 23)

    def template(self, payer, form_type, version=1, tid="gcf-a"):
        return {"id": tid, "payer_id": payer["id"], "form_type": form_type, "version": version, "file_id": "f-" + tid,
                "fields": [], "mapping": [], "placed": [], "pages": []}

    def test_the_coi_requirement_still_warns_and_reminds(self):
        compliance.add_requirement(self.state, {"type": "coi", "payer_id": self.a["id"], "additional_insured": True}, "Owner")
        compliance.add_requirement(self.state, {"type": "coi", "payer_id": self.b["id"], "additional_insured": True}, "Owner")
        compliance.add_requirement(self.state, {"type": "license", "payer_id": self.a["id"]}, "Owner")
        compliance.add_doc(self.state, {"type": "coi", "payer_id": self.a["id"], "additional_insured": True, "expires_on": "2026-12-01"}, "Owner")
        domain.merge_payer(self.state, self.a["id"], self.b["id"], "Owner")
        c = self.state["compliance"]
        self.assertEqual({r["payer_id"] for r in c["requirements"]}, {self.b["id"]})
        self.assertEqual(sorted(r["type"] for r in c["requirements"]), ["coi", "license"], "the same need isn't kept twice")
        self.assertEqual(c["docs"][0]["payer_id"], self.b["id"])
        self.assertTrue(any("Ironleaf GC needs a certificate of insurance" in w for w in compliance.payapp_warnings(self.state, self.job, self.today)))
        jobs = {j["id"]: j for j in self.state["jobs"]}
        self.assertTrue(any(i["text"].startswith("Ironleaf GC needs a Certificate of insurance") for i in compliance.reminder_items(self.state, self.today, jobs)))
        self.assertEqual([r["payer"] for r in compliance.view(self.state, self.today)["requirements"]], ["Ironleaf GC", "Ironleaf GC"])
        line = self.state["audit"][-1]["detail"]
        self.assertIn("Moved to Ironleaf GC: 1 document requirement; 1 compliance document.", line)
        self.assertNotIn("customer", line.lower())

    def test_its_own_forms_move_where_the_kept_client_has_none(self):
        self.state["gc_forms"] = {"settings": {self.a["id"]: {"send": "theirs"}}, "templates": [
            self.template(self.a, "payapp", 2, "gcf-a1"), self.template(self.a, "continuation", 1, "gcf-a2"),
            self.template(self.b, "continuation", 3, "gcf-b1")]}
        domain.merge_payer(self.state, self.a["id"], self.b["id"], "Owner")
        self.assertEqual(gcforms.active(self.state, self.b["id"], "payapp")["id"], "gcf-a1")
        self.assertEqual(gcforms.active(self.state, self.b["id"], "continuation")["id"], "gcf-b1", "the kept client's own form stays")
        self.assertEqual(self.state["gc_forms"]["settings"], {self.b["id"]: {"send": "theirs"}})
        line = self.state["audit"][-1]["detail"]
        self.assertIn("Ironleaf's own form (Pay app (cover page))", line)
        self.assertIn("Ironleaf GC has its own form for Continuation sheet, so Ironleaf's was left out.", line)

    def test_nothing_to_move_says_what_it_always_said(self):
        domain.merge_payer(self.state, self.a["id"], self.b["id"], "Owner")
        self.assertTrue(self.state["audit"][-1]["detail"].endswith("kept Ironleaf GC's settings."))


class CreditChangeOrders(unittest.TestCase):
    def test_a_credit_or_a_zero_change_order_isnt_asked_for_work(self):
        state = new_state()
        job = new_job(state)
        domain.add_change_order(state, job["id"], "Credit for owner-supplied tile", -50_000)
        domain.add_change_order(state, job["id"], "Time extension only", 0, schedule_days=5)
        domain.add_change_order(state, job["id"], "Added outlet", 40_000)
        for co in list(job["change_orders"]):
            domain.approve_change_order(state, job["id"], co["id"])
        self.assertEqual([co["title"] for co in domain.cos_without_work(state, job)], ["Added outlet"])
        texts = [r["text"] for r in domain.today_rows(state, datetime.now(timezone.utc)) if r["kind"] == "co_no_work"]
        self.assertEqual(len(texts), 1)
        self.assertIn("Added outlet", texts[0])


class ClosedJobsDocument(unittest.TestCase):
    def test_an_expired_document_of_a_closed_or_deleted_job_stops_reminding(self):
        state = new_state()
        job = new_job(state)
        compliance.add_doc(state, {"type": "bond", "job_id": job["id"], "expires_on": "2026-12-01"}, "Owner")
        compliance.add_doc(state, {"type": "license", "expires_on": "2026-12-01"}, "Owner")
        today = date(2026, 12, 23)

        def docs(jobs):
            return [i["text"] for i in compliance.reminder_items(state, today, jobs) if ":doc:" in i["key"]]
        self.assertEqual(len(docs({job["id"]: job})), 2)
        self.assertEqual(len(docs({})), 1, "closed or deleted: only the company's own document")
        self.assertNotIn("Bond", docs({})[0])
        job["closed"] = True
        built = [i["text"] for i in reminders.build(state, datetime(2026, 12, 23, 15, tzinfo=timezone.utc))]
        self.assertFalse(any("Bond" in t for t in built), built)


class LienReminderNeverNamesADayGoneBy(unittest.TestCase):
    def test_the_safe_day_gone_says_the_statutes_last_day(self):
        # Last work Oct 5, 2026: day 90 is Sunday Jan 3, 2027. File by Thursday Dec 31 (Jan 1 is a
        # holiday); the statute's last day is Monday Jan 4.
        state = company()
        job = state["jobs"][0]
        job.update(work_status="complete", completed_at="2026-10-05T15:00:00+00:00", completed_on="2026-10-05", started_on="2026-08-01",
                   completed_value_cents=100_000)

        def said(day):
            return [(i["key"], i["text"]) for i in compliance.reminder_items(state, day, {job["id"]: job}) if ":lien_claim:" in i["key"]]
        key, text = said(date(2026, 12, 31))[0]
        self.assertIn("file by Dec 31", text)
        for day in (date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 4)):
            (late_key, late), = said(day)
            self.assertNotIn("Dec 31", late, day)
            self.assertIn("the last day to file is Jan 4", late)
            self.assertNotEqual(late_key, key, "said once more, under its own key")
        self.assertEqual(said(date(2027, 1, 5)), [])


class DocusignWaiverType(unittest.TestCase):
    def envelope(self, which, kind):
        state = new_state()
        job = new_job(state)
        ctx = types.SimpleNamespace(user={"id": "u1", "role": "owner"}, company_id="co-x")
        with mock.patch.object(docusign, "waiver_pdf", lambda st, job_id, for_id, w: (b"%PDF", f"{w}.pdf")):
            return docusign_http._envelope_for(state, ctx, {"kind": "waiver", "job_id": job["id"], "for_id": "", "which": which, "waiver_kind": kind})

    def test_the_form_and_the_type_it_is_filed_as_go_together(self):
        for which, kind in (("final", "conditional_progress"), ("final", "unconditional_progress"), ("interim", "conditional_final"),
                            ("", "unconditional_final")):
            with self.assertRaises(domain.GateError, msg=(which, kind)) as caught:
                self.envelope(which, kind)
            self.assertIn("doesn't match the form", str(caught.exception))
        for which, kind in (("interim", "conditional_progress"), ("final", "conditional_final"), ("final", "unconditional_final"), ("interim", "")):
            out = self.envelope(which, kind)
            self.assertEqual((out["which"], out["waiver_kind"]), (which, kind))


if __name__ == "__main__":
    unittest.main()
