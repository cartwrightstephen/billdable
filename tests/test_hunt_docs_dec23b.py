"""The Dec 23 hunt, documents and dates: a send or work marked done on a US evening keeps the
sender's own day (the Georgia waiver's 90 days, the lien deadline, the date on both pay app
PDFs); a client's own form with a "Payment due date" field can be sent; merged clients keep the
removed one's document requirements and forms; a credit or $0 change order isn't asked for work;
a closed job's expired document stops reminding; a lien reminder never names a day gone by; and
a waiver signed in DocuSign is filed as the type of the form that was signed. Then the review of
those fixes: every other place that saved, printed or counted UTC's day for the person's own."""

import os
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
import exports
import financials
import gcforms
import helper
import importer
import job_archive
import metrics
import monthly
import outbox
import payapp_pdf
import payer_page
import qbo
import qbo_sync
import reminders
import server
import waiver_form
from domain import jobinfo
from test_accounts import ServerCase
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
        texts = [r["text"] for r in domain.affidavit_rows(state, job, date(2027, 3, 23))]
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
        self.assertEqual([compliance._furnishing(state, job)[k] for k in ("last", "last_from")], [EVENING, "work_done"])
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
        with mock.patch.object(docusign, "waiver_pdf", lambda st, job_id, for_id, w, today="": (b"%PDF", f"{w}.pdf")):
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


# ----- the review of the dates above (Dec 23, evening): the other places UTC's day was used -----

class _Late(datetime):
    @classmethod
    def now(cls, tz=None):
        at = datetime.fromisoformat(LATE)
        return at if tz else at.replace(tzinfo=None)


def evening(test):
    """The server's clock at LATE: Dec 23 in UTC, still Dec 22 in Atlanta."""
    for patch in (mock.patch.object(jobinfo, "datetime", _Late), mock.patch.object(domain, "datetime", _Late),
                  mock.patch.object(domain, "utcnow", lambda: LATE)):
        patch.start()
        test.addCleanup(patch.stop)


def pdf_dates(state, job, inv):
    pdf, _ = payapp_pdf.for_invoice(state, job["id"], inv["id"])
    text = pdf + b"".join(zlib.decompress(m) for m in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S) if m[:1] == b"x")
    return [d.decode() for d in re.findall(rb"Date (\d{4}-\d\d-\d\d)", text)]


def sent_that_evening(terms=30):
    """A pay app sent at LATE from a page that says it is Dec 22, on a clock already at Dec 23."""
    state = new_state()
    job = new_job(state, client_type="gc")
    domain.update_payer(state, state["payers"][0]["id"], {"payment_terms_days": terms})
    domain.record_progress(state, job["id"], 1_000_000)
    inv = clear_packet(state, job)
    approve_help.approve_and_send(state, job["id"], "Owner", today="2026-12-22")
    return state, job, inv


def lien_claim(state, job):
    picture = compliance.job_liens(state, job, date(2026, 12, 23))
    return picture["inputs"]["last_furnished_on"], next(r for r in picture["deadlines"] if r["key"] == "lien_claim")["last_day"]


class DoneFromTheInbox(unittest.TestCase):   # review, item 1
    def test_the_lien_deadline_counts_from_the_persons_day(self):
        evening(self)
        state = new_state()
        job = new_job(state)
        job["address"] = GA
        domain.record_progress(state, job["id"], 100_000)
        item = importer.add_item(state, "upload", text="Job's done", job_id=job["id"])
        item["says_done_job_id"] = job["id"]
        importer.file_and_mark_done(state, item["id"], "Owner", today="2026-12-22")
        self.assertEqual(job["completed_on"], "2026-12-22")
        self.assertEqual(lien_claim(state, job), ("2026-12-22", "2027-03-22"))


class DaysOverHttp(ServerCase):
    def setUp(self):
        super().setUp()
        self.cookie, _ = self.signup(f"days{id(self)}@example.com", "Sweetgum")
        self.cid = self.request("GET", "/api/auth/me", cookie=self.cookie)[1]["user"]["company_id"]
        self.page = {"X-Duracash-Today": EVENING}

    def seeded(self, change):
        with server.company_lock(self.cid):
            state = server.load_company(self.cid)
            out = change(state)
            server.save_company(self.cid, state)
        return out

    def stored(self):
        with server.company_lock(self.cid):
            return server.load_company(self.cid)

    def test_mark_done_from_the_inbox_keeps_the_page_day(self):   # review, item 1
        def seed(state):
            job = new_job(state)
            domain.record_progress(state, job["id"], 100_000)
            item = importer.add_item(state, "upload", text="Job's done", job_id=job["id"])
            item["says_done_job_id"] = job["id"]
            return item["id"]
        item_id = self.seeded(seed)
        res, out = self.request("POST", f"/api/inbox/{item_id}/mark-done", {}, cookie=self.cookie, headers=self.page)
        self.assertEqual(res.status, 200, out)
        self.assertEqual(self.stored()["jobs"][0]["completed_on"], EVENING)

    def test_compliance_and_financials_go_by_the_viewers_day(self):   # review, items 9 and 10
        def seed(state):
            job = new_job(state)
            job.update(address=GA, work_status="complete", completed_value_cents=100_000)
            # The claim of lien's last day is the viewer's today, and already yesterday in UTC.
            for n in range(80, 100):
                day = (date.fromisoformat(EVENING) - timedelta(days=n)).isoformat()
                job.update(completed_on=day, completed_at=day + "T15:00:00+00:00", started_on=day)
                claim = next(r for r in compliance.job_liens(state, job, UTC_TODAY)["deadlines"] if r["key"] == "lien_claim")
                if claim["last_day"] == EVENING:
                    return True
            return False
        exact = self.seeded(seed)

        def view(**kw):
            res, out = self.request("GET", "/api/compliance", cookie=self.cookie, **kw)
            self.assertEqual(res.status, 200, out)
            return out
        self.assertEqual(view()["today"], UTC_TODAY.isoformat())
        self.assertEqual(view(headers=self.page)["today"], EVENING)
        if exact:   # EVENING is a day a deadline can fall on (not a weekend or holiday)
            status = lambda out: next(r for r in out["jobs"][0]["deadlines"] if r["key"] == "lien_claim")["status"]
            self.assertEqual((status(view(headers=self.page)), status(view())), ("due_soon", "passed"))
        res, out = self.request("POST", "/api/compliance/docs", {"type": "coi"}, cookie=self.cookie, headers=self.page)
        self.assertEqual(out["compliance"]["today"], EVENING)
        res, out = self.request("POST", f"/api/compliance/docs/{out['doc_id']}/delete", {}, cookie=self.cookie, headers=self.page)
        self.assertEqual(out["compliance"]["today"], EVENING)
        res, out = self.request("GET", "/api/financials", cookie=self.cookie, headers=self.page)
        self.assertEqual(out["as_of"], EVENING)
        res, _ = self.request("GET", f"/api/financials.csv?today={EVENING}", cookie=self.cookie)
        self.assertIn(EVENING, res.getheader("Content-Disposition"))


class OldJobRecords(unittest.TestCase):   # review, item 2
    def test_a_record_with_no_day_counts_from_the_earliest_day_it_could_be(self):
        state = company()
        job = state["jobs"][0]
        for rec, want in (({"at": "2026-10-01T00:30:00+00:00"}, ("2026-09-30", "2026-12-29")),
                          ({"at": "2026-10-01T00:30:00+00:00", "day": "2026-10-01"}, ("2026-10-01", "2026-12-30")),
                          ({"at": "2026-10-01T12:00:00+00:00"}, ("2026-10-01", "2026-12-30")),   # a past day, saved at noon
                          ({"at": "2026-10-01"}, ("2026-10-01", "2026-12-30"))):
            state["daily_records"] = [{"id": "d1", "job_id": job["id"], "notes": "x", **rec}]
            self.assertEqual(lien_claim(state, job), want, rec)


class DocusignWaiverDate(unittest.TestCase):   # review, item 3
    def test_the_form_is_dated_the_signers_own_day(self):
        class NewYear(_Late):
            @classmethod
            def now(cls, tz=None):
                return datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc)
        state, job, inv = pay_app_with_waiver()
        ctx = types.SimpleNamespace(user={"id": "u1", "role": "owner"}, company_id="co-x")
        seen = {}
        with mock.patch.dict(os.environ, {"DURACASH_WAIVER_FORMS": "GA"}), mock.patch.object(jobinfo, "datetime", NewYear), \
                mock.patch.object(waiver_form, "render", lambda p, t, values, anchors=False: seen.update(values) or b"%PDF"):
            docusign_http._envelope_for(state, ctx, {"kind": "waiver", "job_id": job["id"], "for_id": inv["id"], "which": "interim"}, "2026-12-31")
        self.assertEqual((seen["day"], seen["month"], seen["year"]), ("31", "December", "2026"))

    def test_the_sign_route_passes_the_page_day_and_keeps_it_on_the_envelope(self):
        state = new_state()
        job = new_job(state)
        got, saved, replies = [], [], []
        page = types.SimpleNamespace(_page_day=lambda: EVENING, _json=lambda status, out: replies.append((status, out)),
                                     _mutate=lambda company_id, fn: (200, {}), _base_url=lambda: "")
        ctx = types.SimpleNamespace(user={"id": "u1", "role": "owner", "name": "Pat", "email": "pat@example.com"}, company_id="co-x", actor="Pat",
                                    body={"kind": "waiver", "job_id": job["id"], "which": "interim"})
        with mock.patch.multiple(docusign, configured=lambda: True, connected=lambda c: True, save_envelope=saved.append,
                                 create_envelope=lambda c, d: "env-1", recipient_view=lambda *a: "https://ds.example/x",
                                 waiver_pdf=lambda st, j, f, w, today="": got.append(today) or (b"%PDF", "w.pdf")), \
                mock.patch.object(docusign_http, "_load", lambda c: state):
            docusign_http._p_docusign_sign(page, None, ctx)
        self.assertEqual((replies[0][0], got, saved[0]["day"]), (200, [EVENING], EVENING))


class SameSentDayEverywhere(unittest.TestCase):   # review, items 4 and 7
    def setUp(self):
        evening(self)
        self.state, self.job, self.inv = sent_that_evening()
        self.assertEqual((self.inv["sent_on"], self.inv["sent_at"]), ("2026-12-22", LATE))

    def test_quickbooks_and_the_export_say_the_pdfs_date(self):
        self.assertEqual(pdf_dates(self.state, self.job, self.inv)[0], "2026-12-22")
        self.assertEqual(qbo.invoice_rows(self.state, self.job, self.inv)[0]["InvoiceDate"], "12/22/2026")
        with mock.patch.object(qbo_sync, "mapping", lambda s: {"billing_item": {"id": "1"}, "retainage_item": {"id": "2"}}):
            self.assertEqual(qbo_sync.invoice_body(self.state, self.job, self.inv, "9")["TxnDate"], "2026-12-22")
        self.assertEqual(exports.payapps_rows(self.state)[1][8], "2026-12-22")
        self.inv.update(sent_on="", sent_at=None)
        self.assertEqual(exports.payapps_rows(self.state)[1][8], "", "a draft never went: no created date in its place")

    def test_the_emails_the_clients_page_and_the_app_name_the_same_day(self):
        page = payer_page.render(self.state, self.job, self.inv, "/x")
        page = page.decode() if isinstance(page, bytes) else page
        self.assertIn("Dec 22, 2026", page)
        self.assertNotIn("Dec 23, 2026", page)
        self.assertIn("sent 2026-12-22", job_archive.summary_text(self.state, self.job))
        self.assertEqual(domain.sent_payapps_page(self.state, 0, 50)["entries"][0]["sent_on"], "2026-12-22")
        self.assertIn({"key": "last_sent", "label": "Last pay app sent", "date": "2026-12-22"}, domain.job_key_dates(self.state, self.job))
        text, _ = helper.handle("draft_followup", domain.snapshot(self.state), domain.snapshot(self.state)["jobs"][0])
        self.assertIn("sent 2026-12-22", text)
        rows = [r["text"] for r in domain.today_rows(self.state, datetime(2027, 3, 1, tzinfo=timezone.utc)) if r["kind"] == "follow_up"]
        self.assertIn("was sent Dec 22, 2026", rows[0])
        domain.record_follow_up(self.state, self.job["id"], "Owner", early=True)
        self.assertIn("sent 2026-12-22", self.state["email_log"][-1]["body"])
        domain.void_sent_pay_app(self.state, self.job["id"], self.inv["id"], "Wrong quantity", "Owner")
        self.assertIn("sent 2026-12-22", self.state["email_log"][-1]["body"])

    def test_a_revised_draft_deleted_says_the_day_it_went(self):
        domain.revise_sent_pay_app(self.state, self.job["id"], self.inv["id"], "Line 1 was short", "Owner")
        self.assertIn("The version sent 2026-12-22 is kept", self.state["audit"][-1]["detail"])
        domain.void_draft(self.state, self.job["id"], "Owner")
        self.assertIn("sent 2026-12-22", self.state["email_log"][-1]["body"])

    def test_one_from_before_the_day_was_kept_says_what_it_did(self):
        del self.inv["sent_on"]
        self.assertEqual(domain.sent_day(self.inv), "2026-12-23")
        self.assertEqual(qbo.invoice_rows(self.state, self.job, self.inv)[0]["InvoiceDate"], "12/23/2026")
        self.assertEqual((domain.sent_day({"sent_at": None}), domain.sent_day({})), ("", ""))


class SignatureDate(unittest.TestCase):   # review, item 5
    def draft(self):
        state = new_state()
        job = new_job(state)
        domain.set_team_owners(state, [approve_help.TEST_OWNER])
        domain.record_progress(state, job["id"], 400_000)
        return state, job, clear_packet(state, job)

    def test_typed_that_evening_the_pdf_has_one_date(self):
        evening(self)
        state, job, inv = self.draft()
        ctx = server.Ctx(user={"id": "owner", "role": "owner", "email_verified": True}, body={"signature": "Test Owner"}, company_id="co-x", actor="owner")
        page = types.SimpleNamespace(_client_ip=lambda: "", headers={}, _page_day=lambda: "2026-12-22")
        ctx.body.update(invoice_id=inv["id"], stamp=domain.approval_stamp(state, job, inv))
        server.JOB_ACTIONS["payapp-approve"][1](page, state, job["id"], None, ctx)
        domain.approve_and_send(state, job["id"], "Owner", today="2026-12-22")
        self.assertEqual(pdf_dates(state, job, inv), ["2026-12-22", "2026-12-22"])
        self.assertTrue(domain.check_audit(state)["ok"], "the day is in the signature the trail sealed")
        del inv["approvals"][0]["on"]
        self.assertEqual(pdf_dates(state, job, inv), ["2026-12-22", "2026-12-23"], "one from before its day was kept is as it was")

    def test_signed_in_docusign(self):
        # Opened from a page that said Dec 22; DocuSign's time is UTC, with more decimals than Python 3.9 reads.
        env = {"day": "2026-12-22"}
        for at, day in (("2026-12-23T01:30:00.0000000Z", "2026-12-22"), ("2026-12-22T18:00:00Z", "2026-12-22"),
                        ("2026-12-24T18:00:00Z", "2026-12-24"), ("", "")):
            self.assertEqual(docusign._signer_day(env, at), day, at)
        self.assertEqual(docusign._signer_day({}, "2026-12-23T01:30:00Z"), "2026-12-23", "an envelope from before")
        state, job, inv = self.draft()
        env.update(id="env-1", kind="payapp", job_id=job["id"], invoice_id=inv["id"], user_id="owner", user_name="owner",
                   stamp=domain.approval_stamp(state, job, inv), label=inv["number"])
        with mock.patch.object(importer, "register_file"), mock.patch.object(importer, "add_item", return_value={"id": "x"}), \
                mock.patch.object(importer, "file_item", return_value={"record_ids": ["rec-x"]}):
            docusign.file_signed(state, env, {"signers": [{"recipient_id": "1", "name": "Pat", "status": "completed", "signed_at": "2026-12-23T01:30:00Z"}]},
                                 [{"id": "f1"}, {"id": "f2"}])
        self.assertEqual(domain.signed_approvals(state, job, inv)[0]["approved_on"], "2026-12-22")


class SignedTheEveningWorkStarted(unittest.TestCase):   # review, item 6
    def change_order(self, started="2026-12-22"):
        state = new_state()
        job = new_job(state)
        domain.add_change_order(state, job["id"], "Added outlet", 40_000)
        co = job["change_orders"][0]
        domain._set_work_started(state, job, co, started, "Owner")
        domain.add_job_record(state, job["id"], "Signed CO", "change_order", "", "Owner")
        return state, job, co, job["records"][-1]["id"]

    def after_start(self, state):
        return [a["detail"] for a in state["audit"] if a["action"] == "co_signed_after_start"]

    def docusigned(self, at, **kw):
        state, job, co, _ = self.change_order(**kw)
        env = {"id": "env-1", "kind": "co", "job_id": job["id"], "co_id": co["id"], "user_name": "Pat", "client_signer": {"name": "Kim Park"}, "label": "CO 1"}
        signers = [{"recipient_id": "1", "name": "Pat", "status": "completed", "signed_at": at}, {"recipient_id": "2", "name": "Kim Park", "status": "completed", "signed_at": at}]
        real = job["records"][-1]["id"]
        with mock.patch.object(importer, "register_file"), mock.patch.object(importer, "add_item", return_value={"id": "x"}), \
                mock.patch.object(importer, "file_item", return_value={"record_ids": [real]}), mock.patch.object(domain, "datetime", _Late):
            out = docusign.file_signed(state, env, {"signers": signers}, [{"id": "f1"}, {"id": "f2"}])
        self.assertEqual((co["status"], out["note"]), ("approved", ""))
        return state, co

    def test_in_docusign(self):
        state, co = self.docusigned("2026-12-23T01:30:00.0000000Z")
        self.assertFalse(domain.co_started_unsigned(co))
        self.assertEqual(self.after_start(state), [])
        self.assertEqual(co["signed_evidence"]["signed_at"], LATE, "DocuSign's own time is kept")
        state, co = self.docusigned("2026-12-23T01:30:00Z", started="2026-12-21")
        self.assertTrue(domain.co_started_unsigned(co))
        self.assertEqual(self.after_start(state), ["CO 1 was signed 2026-12-23 at 01:30 UTC, after work started 2026-12-21."])

    def test_online(self):
        evening(self)
        for started, late in (("2026-12-22", False), ("2026-12-21", True)):
            state, job, co, _ = self.change_order(started)
            domain.sign_change_order(state, job, co, "Kim Park", True, "", "")
            self.assertEqual((domain.co_started_unsigned(co), bool(self.after_start(state))), (late, late), started)

    def test_a_typed_day_is_taken_as_it_is(self):
        state, job, co, rec = self.change_order("2026-10-01")
        domain.mark_co_signed(state, job["id"], co["id"], rec, "Owner", signer_name="Kim Park", signed_on="2026-10-02")
        self.assertTrue(domain.co_started_unsigned(co))
        self.assertEqual(self.after_start(state), ["CO 1 was signed 2026-10-02, after work started 2026-10-01."])


class NoPageDay(unittest.TestCase):   # review, item 8
    def test_utcs_day_is_never_kept_as_the_persons_own(self):
        evening(self)
        self.assertEqual([domain.own_day(v) for v in ("", None, "soon", "2026-12-01", "2026-12-22", "2026-12-23")],
                         ["", "", "", "", "2026-12-22", "2026-12-23"])
        for said in ("", "2026-01-01"):
            state, job, inv = waiver_sent(said)
            self.assertNotIn("day", state["email_log"][-1])
            self.assertEqual(inv["sent_on"], "2026-12-23", "printed, and the due date counts from it")
            clock = domain.ga_waiver_clocks(state, job)[0]
            self.assertEqual((clock["sent_on"], clock["takes_effect"]), (date(2026, 12, 22), date(2027, 3, 22)))
            state = new_state()
            job = new_job(state)
            job["address"] = GA
            domain.record_progress(state, job["id"], 100_000)
            domain.mark_done(state, job["id"], "Owner", today=said)
            self.assertNotIn("completed_on", job)
            self.assertEqual(lien_claim(state, job), ("2026-12-22", "2027-03-22"))
        state, job = retainage_job()
        domain.chase_retainage(state, job["id"], "Owner")
        self.assertNotIn("day", state["email_log"][-1])


class MonthTotals(unittest.TestCase):   # review, item 10
    def setUp(self):
        self.state, self.job, self.inv = sent_that_evening()
        self.inv.update(sent_on="2026-11-30", sent_at="2026-12-01T01:30:00+00:00")

    def test_the_last_evening_of_a_month_counts_in_that_month(self):
        months = {m["month"]: m["billed_cents"] for m in financials.compute(self.state, date(2026, 12, 10))["monthly"]}
        self.assertEqual((months["2026-11"], months["2026-12"]), (1_000_000, 0))
        self.assertIn("Pay apps sent: 1,", metrics.month_summary(self.state, 2026, 11)[1])
        self.assertIn("Pay apps sent: 0,", metrics.month_summary(self.state, 2026, 12)[1])
        row = financials.compute(self.state, date(2026, 12, 10))["aging_rows"][0]
        self.assertEqual(row["days"], 10)
        del self.inv["sent_on"]
        months = {m["month"]: m["billed_cents"] for m in financials.compute(self.state, date(2026, 12, 10))["monthly"]}
        self.assertEqual(months["2026-12"], 1_000_000, "one from before its day was kept is as it was")

    def test_the_helpers_month_is_the_page_month(self):
        class FirstOfDecember(_Late):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 1, 1, 45, tzinfo=timezone.utc)
        snap = domain.snapshot(self.state)
        with mock.patch.object(jobinfo, "datetime", FirstOfDecember):
            self.assertIn("Billed this month: $10,000.00", helper.handle("money", snap, None, self.state, today="2026-11-30")[0])
            self.assertIn("Billed this month: $0.00", helper.handle("money", snap, None, self.state)[0])

    def test_the_summary_email_waits_for_the_months_last_evening_to_end(self):
        site = types.SimpleNamespace(company_ids=lambda: [], log=lambda *a, **k: None)
        with mock.patch.dict(os.environ, {"MONTHLY_SUMMARY_EMAILS": "1"}), mock.patch.object(monthly.mailer, "configured", lambda: True), \
                mock.patch.object(monthly.backup, "backups", lambda: []), mock.patch.object(monthly, "_read_done", lambda *a: {}), \
                mock.patch.object(monthly.storage, "write_json"):
            self.assertEqual(monthly.run_monthly_jobs(site, datetime(2026, 12, 1, 1, tzinfo=timezone.utc)), [])
            self.assertTrue(monthly.run_monthly_jobs(site, datetime(2026, 12, 1, 12, tzinfo=timezone.utc)))
            self.assertTrue(monthly.run_monthly_jobs(site, datetime(2026, 12, 2, 0, tzinfo=timezone.utc)))


if __name__ == "__main__":
    unittest.main()
