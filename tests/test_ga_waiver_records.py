"""One record for each Georgia waiver (Dec 25, the review of the Georgia fixes): waivers come one after
another, so each has its own 90 days, its own affidavit row with Done, Undo and Not doing, and its own end.
The random histories are held against a small list kept by hand, with the business days worked out here."""

import io
import json
import random
import sys
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import auth
import compliance
import contract_import
import domain
import liens
import prompt_pay
import server
import waiver_form
from test_accounts import ServerCase
from test_georgia_rules import D, GA, clock, company, kinds, on_paper, reminded, said
from test_packet import draft
from test_r2_ga_last_money import pay_app_with_waiver, retainage_job
from waiver_help import signed_waiver

KEY = "affidavit_nonpayment"


def raw_inv(state, job, inv):
    """The pay app as it is saved."""
    return next(i for j in state["jobs"] if j["id"] == job for i in j["invoices"] if i["id"] == inv)


def table(state, job, today):
    return [r for r in compliance.job_liens(state, job, D(today))["deadlines"] if r["key"] == KEY and r["status"] != "not_needed"]


def mark(state, job, ref, today="2026-12-01", **change):
    """What the row's buttons send: every box as saved, and this waiver's affidavit."""
    saved = compliance.job_liens(state, job, D(today))["saved"]
    compliance.set_job_liens(state, job["id"], {**{k: saved.get(k, "") for k in ("waiver_signed_on", "tier", "owner")}, "affidavit": {"waiver": ref, **change}}, "Pat", D(today))


def view(state, job):
    return domain.job_view(state, job)["invoices"][-1]


def submit_again(state, job, inv, on):
    """Revised, then submitted through the portal again on `on`."""
    domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
    approve_help.sign_all(state, job["id"])
    domain.submit_another_way(state, job["id"], {"how": "portal", "name": "Textura", "on": domain.local_today()}, "Pat")
    inv.update(sent_on=on, sent_at=f"{on}T15:00:00+00:00")
    inv["submitted"]["on"] = on


class OneAfterAnother(unittest.TestCase):
    def test_replaced_asks_for_the_new_one_and_counts_from_its_own_dates(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        with self.assertRaises(domain.GateError) as e:
            said(state, job, inv["id"], settled="replaced")
        self.assertIn("waiver_kind", e.exception.fields)
        self.assertEqual(len(clock(state, job)), 1, "nothing changed")
        with mock.patch.object(domain, "utcnow", return_value="2026-11-20T10:00:00+00:00"):   # all in one second
            said(state, job, inv["id"], settled="replaced", kind="interim", dated_on="2026-11-19")
        self.assertEqual(clock(state, job), [("2026-11-19", "2027-02-17")], "not from the day the pay app first went")
        first, new = view(state, job)["waiver_list"]
        self.assertEqual((first["live"], first["ended"]["what"], new["live"]), (False, "replaced", True))
        self.assertIn("Nov 19, 2026", first["ended"]["replaced_by"])
        # The new one can be replaced and corrected too.
        said(state, job, inv["id"], id=new["id"], answer="yes", kind="interim", dated_on="2026-11-18")
        self.assertEqual(clock(state, job)[0][0], "2026-11-18")
        said(state, job, inv["id"], id=new["id"], settled="replaced", kind="final", dated_on="2026-11-25")
        self.assertEqual(clock(state, job), [("2026-11-25", "2027-02-23")])

    def test_a_replacement_with_no_date_counts_from_the_first_one_and_says_so(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        said(state, job, inv["id"], settled="replaced", kind="interim")
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])
        text = domain.affidavit_rows(state, job, D("2026-12-01"))[0]["text"]
        self.assertIn("The new waiver's date isn't known, so its days are counted from the first one's", text)
        self.assertIn("isn't known", table(state, job, "2026-12-01")[0]["note"])

    def test_the_replacement_that_went_with_the_next_version_keeps_its_days(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        submit_again(state, job, inv, "2026-10-05")
        self.assertTrue(view(state, job)["waiver_ask"], "the new version is asked about")
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")], "the first is still out")
        said(state, job, inv["id"], answer="yes", kind="interim", dated_on="2026-10-04")
        self.assertEqual([c[0] for c in clock(state, job)], ["2026-09-10", "2026-10-04"])
        said(state, job, inv["id"], id="v1", settled="replaced", replaced_by="v2")
        self.assertEqual(clock(state, job), [("2026-10-04", "2027-01-02")])
        # And as a file: revised, a new file sent, then "replaced".
        state, job, inv = pay_app_with_waiver()
        first = clock(state, job)[0]
        said(state, job, inv["id"], domain.local_today(), answer="yes", kind="interim", dated_on=(D(first[0]) - timedelta(days=5)).isoformat())
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        rec = signed_waiver(state, job["id"], "conditional_progress", "Second waiver")
        domain.change_payapp_attachments(state, job["id"], inv["id"], "add_record", rec["id"])
        domain.answer_waiver_question(state, job["id"], rec["id"], "conditional", "Owner")
        approve_help.approve_and_send(state, job["id"], "Owner", today=domain.local_today())
        self.assertEqual(len(clock(state, job)), 2)
        said(state, job, inv["id"], domain.local_today(), id="v1", settled="replaced", replaced_by="v2")
        self.assertEqual(clock(state, job), [first])

    def test_more_than_one_out_has_to_be_named(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        submit_again(state, job, inv, "2026-10-05")
        said(state, job, inv["id"], answer="yes", kind="interim", dated_on="2026-10-04")
        with self.assertRaises(domain.GateError):
            said(state, job, inv["id"], settled="returned")
        said(state, job, inv["id"], id="v1", settled="returned")
        self.assertEqual([c[0] for c in clock(state, job)], ["2026-10-04"])

    def test_after_returned_or_no_the_next_version_is_asked_about_from_its_own_day(self):
        for first in ({"settled": "returned"}, {"answer": "no"}):
            state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
            said(state, job, inv["id"], **first)
            self.assertFalse(view(state, job)["waiver_ask"])
            submit_again(state, job, inv, "2026-10-05")
            self.assertEqual((view(state, job)["waiver_ask"], clock(state, job)), (True, []))
            said(state, job, inv["id"], answer="yes", kind="interim")
            self.assertEqual(clock(state, job), [("2026-10-05", "2027-01-03")], "the day this version went, not the first")

    def test_an_emailed_second_version_with_no_waiver_is_asked_about_too(self):
        state, job, inv = on_paper(answer="no")
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        approve_help.approve_and_send(state, job["id"], "Pat", today=domain.local_today())
        self.assertTrue(view(state, job)["waiver_ask"])

    def test_the_same_file_sent_again_is_the_same_waiver(self):
        state, job, inv = pay_app_with_waiver()
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        approve_help.approve_and_send(state, job["id"], "Owner", today=domain.local_today())
        self.assertEqual(len(clock(state, job)), 1)
        said(state, job, inv["id"], domain.local_today(), settled="returned")
        self.assertEqual(clock(state, job), [], "both sends were of the one that came back")
        # Sent once more after it came back, it is out again.
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong date", "Pat")
        approve_help.approve_and_send(state, job["id"], "Owner", today=domain.local_today())
        self.assertEqual(len(clock(state, job)), 1)

    def test_pulled_back_before_the_answer_still_asks_and_a_no_can_be_corrected(self):
        state, job, inv = on_paper()
        domain.void_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        self.assertTrue(view(state, job)["waiver_ask"])
        said(state, job, inv["id"], answer="no")
        self.assertEqual((view(state, job)["waiver_ask"], len(view(state, job)["waiver_list"])), (False, 1))
        said(state, job, inv["id"], id="v1", answer="yes", kind="interim", dated_on="2026-09-10")
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])

    def test_a_replacement_that_never_was_brings_the_first_one_back(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        said(state, job, inv["id"], settled="replaced", kind="interim", dated_on="2026-11-19")
        new = view(state, job)["waiver_list"][-1]["id"]
        said(state, job, inv["id"], id=new, answer="no")
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])

    def test_the_retainages_waiver_replaced_and_asked_for_again(self):
        state, job = retainage_job()
        domain.chase_retainage(state, job["id"], "Owner")
        self.assertEqual(len(clock(state, job)), 1)
        said(state, job, "retainage", domain.local_today(), settled="replaced", kind="final", dated_on="2026-09-10")
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])
        new = domain.job_view(state, job)["retainage_waiver_list"][-1]["id"]
        self.assertEqual(domain.job_view(state, job)["retainage_waivers"], job.get("retainage_waivers") or [], "the releases closeout lists, untouched")
        said(state, job, "retainage", domain.local_today(), id=new, settled="returned")
        self.assertEqual(clock(state, job), [])
        domain.record_retainage_payment(state, job["id"], 100_000, "all")
        self.assertEqual(clock(state, job), [])


class ItsOwnAffidavit(unittest.TestCase):
    def two(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-10-01"}, "Pat")
        return state, job, inv

    def test_a_typed_waiver_and_a_pay_apps_each_have_a_row_a_todo_and_the_typed_one_its_reminder(self):
        state, job, inv = self.two()
        self.assertEqual([(r["counted"], r["file_by"]) for r in table(state, job, "2026-12-01")], [("2026-12-09", "2026-12-08"), ("2026-12-30", "2026-12-29")])
        for day in ("2026-12-10", "2026-12-20", "2026-12-29", "2026-12-30"):
            self.assertIn("affidavit", kinds(state, job, day), day)
            self.assertEqual(len([t for t in reminded(state, day) if "Oct 1" in t]), 1, day)
        rows = domain.today_rows(state, domain.datetime(2026, 12, 1, 15, tzinfo=domain.timezone.utc))
        mine = [r for r in rows if r["kind"] == "affidavit"]
        self.assertEqual(len({r["key"] for r in mine}), 2)
        self.assertIn("/jobs/compliance", [r["path"] for r in mine])

    def test_done_is_that_waivers_alone_with_undo(self):
        state, job, inv = self.two()
        ref = f"{inv['id']}:v1"
        mark(state, job, ref, filed_on="2026-11-20")
        rows = table(state, job, "2026-12-01")
        self.assertEqual([(r["waiver"], r["status"], r["done_on"]) for r in rows], [(ref, "done", "2026-11-20"), ("typed:t1", "due_soon", "")])
        self.assertEqual([r["item_id"] for r in domain.affidavit_rows(state, job, D("2026-12-01"))], ["typed:t1"])
        self.assertEqual(kinds(state, job, "2026-12-10"), ["affidavit"], "the filed one isn't said to be in effect")
        mark(state, job, "typed:t1", filed_on="2026-11-30")
        self.assertEqual((kinds(state, job, "2026-12-01"), kinds(state, job, "2026-12-31"), reminded(state, "2026-12-01")), ([], [], []))
        mark(state, job, ref, undo=True)
        self.assertEqual([r["status"] for r in table(state, job, "2026-12-01")], ["due_soon", "done"])
        mark(state, job, ref, skip=True)
        self.assertEqual(([r["status"] for r in table(state, job, "2026-12-01")], kinds(state, job, "2026-12-01"), kinds(state, job, "2026-12-10")),
                         (["skipped", "done"], [], ["waiver_in_effect"]))

    def test_filed_after_day_90_says_so_and_a_day_to_come_is_refused(self):
        state, job, inv = self.two()
        ref = f"{inv['id']}:v1"
        with self.assertRaises(domain.GateError) as e:
            mark(state, job, ref, filed_on="2026-12-02")
        self.assertIn("filed_on", e.exception.fields)
        mark(state, job, ref, today="2026-12-11", filed_on="2026-12-11")
        self.assertIn("may already be in effect", table(state, job, "2026-12-11")[0]["note"])
        self.assertIn("after that day", domain.affidavit_rows(state, job, D("2026-12-11"))[0]["text"])

    def test_a_second_typed_waiver_and_one_paid_or_given_back(self):
        state, job, _ = on_paper(answer="no")
        put = lambda on, **more: compliance.set_job_liens(state, job["id"], {"waiver_signed_on": on, "waiver_was": compliance.job_liens(state, job, D("2026-12-01"))["saved"].get("waiver_signed_on", ""), **more}, "Pat", D("2026-12-01"))
        dates = lambda: [r["from_on"] for r in table(state, job, "2026-12-01")]
        put("2026-10-01")
        put("2026-10-02")
        self.assertEqual(dates(), ["2026-10-02"], "a date corrected")
        put("2026-10-09", waiver_another=True)
        self.assertEqual(dates(), ["2026-10-02", "2026-10-09"])
        put("2026-10-09")
        self.assertEqual(dates(), ["2026-10-02", "2026-10-09"], "another save changes nothing")
        mark(state, job, "typed:t2", filed_on="2026-11-30")
        put("2026-10-20")
        self.assertEqual(dates(), ["2026-10-02", "2026-10-09", "2026-10-20"], "a filed one is kept beside the next")
        mark(state, job, "typed:t1", ended=True)
        p = compliance.job_liens(state, job, D("2026-12-01"))
        self.assertEqual((dates(), [t["waiver"] for t in p["typed_ended"]]), (["2026-10-09", "2026-10-20"], ["typed:t1"]))
        mark(state, job, "typed:t1", ended=False)
        self.assertEqual(len(dates()), 3)
        put("")
        self.assertEqual(dates(), ["2026-10-02", "2026-10-09"])

    def test_the_instructions_are_one_text_with_the_contractors_copy(self):
        for words in ("a witness and a notary", "county where the property is", "within 7 days of filing", "registered or certified mail or statutory overnight delivery",
                      "to the contractor too if you weren't hired by the owner and a Notice of Commencement was filed"):
            self.assertIn(words, liens.AFFIDAVIT_HOW)
        state, job, _ = self.two()
        self.assertEqual({r["help"] for r in table(state, job, "2026-12-01")} | {domain.affidavit_rows(state, job, D("2026-12-01"))[0]["note"]}, {liens.AFFIDAVIT_HOW})
        notes = " ".join(waiver_form.forms_for_page()["states"]["GA"]["notes"])
        self.assertIn(liens.AFFIDAVIT_HOW, notes)
        self.assertIn("in any of the ways above, paid or not", notes)
        self.assertNotIn("once its sum is paid", notes)
        from datetime import datetime, timezone
        self.assertIn(liens.AFFIDAVIT_HOW, domain.daily_digest(state, "", datetime(2026, 12, 1, 15, tzinfo=timezone.utc))[1])

    def test_most_of_it_paid_says_how_much(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        domain.match_payment(state, job["id"], inv["amount_cents"] - 100, "most", invoice_id=inv["id"])
        for day in ("2026-12-01", "2026-12-10"):
            text = domain.affidavit_rows(state, job, D(day))[0]["text"]
            self.assertIn(f"{domain.money(inv['amount_cents'] - 100)} of {domain.money(inv['amount_cents'])} has come in; $1.00 hasn't.", text)
            self.assertNotIn("Payment hasn't come in", text)


class FromBefore(unittest.TestCase):
    """What was saved with one answer, one settlement and one "done" for the job."""

    def old(self, said=(), settled=None):
        state, job, inv = on_paper()
        inv["waiver_signed"] = {"said": [dict(s) for s in said], **({"settled": settled} if settled else {})}
        return state, job, inv

    YES = {"answer": "yes", "kind": "interim", "dated_on": "2026-09-10", "signed_on": "", "by": "Pat", "at": "2026-09-21T10:00:00+00:00"}

    def test_an_answer_keeps_its_date_and_who_said_it(self):
        state, job, inv = self.old([self.YES])
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])
        w = view(state, job)["waiver_list"][0]
        self.assertEqual((w["id"], w["by"], w["kind"], w["old"]), ("v1", "Pat", "interim", False))
        before = json.loads(json.dumps(inv["waiver_signed"]))
        said(state, job, inv["id"], id="v1", answer="yes", kind="interim", dated_on="2026-09-09")
        self.assertEqual((inv["waiver_signed"]["before"], clock(state, job)[0][0]), (before, "2026-09-09"))

    def test_returned_stays_ended_and_replaced_gets_its_new_one_back(self):
        end = {"by": "Pat", "at": "2026-10-01T10:00:00+00:00"}
        state, job, _ = self.old([self.YES], {"what": "returned", **end})
        self.assertEqual((clock(state, job), view(state, job)["waiver_ask"]), ([], False))
        state, job, _ = self.old([self.YES], {"what": "replaced", **end})
        self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")], "the new one's date was never asked: from the first one's")
        new = view(state, job)["waiver_list"][-1]
        self.assertEqual((new["assumed"], new["old"], new["live"]), (True, True, True))
        self.assertIn("used to keep one answer", table(state, job, "2026-12-01")[0]["note"])
        # In the same second as the answer.
        state, job, _ = self.old([self.YES], {"what": "returned", "by": "Pat", "at": self.YES["at"]})
        self.assertEqual(clock(state, job), [])

    def test_two_versions_settled_at_once_keep_the_later_one_and_say_it_was_worked_out(self):
        state, job, inv = self.old([self.YES])
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        inv["revisions"][0]["at"] = "2026-09-25T10:00:00+00:00"
        approve_help.sign_all(state, job["id"])
        domain.submit_another_way(state, job["id"], {"how": "portal", "name": "Textura", "on": domain.local_today()}, "Pat")
        inv.update(sent_on="2026-10-05", sent_at="2026-10-05T15:00:00+00:00")
        inv["submitted"]["at"] = inv["sent_at"]
        inv["waiver_signed"]["said"].append({**self.YES, "dated_on": "2026-10-04", "at": "2026-10-06T10:00:00+00:00"})
        self.assertEqual([c[0] for c in clock(state, job)], ["2026-09-10", "2026-10-04"])
        inv["waiver_signed"]["settled"] = {"what": "replaced", "by": "Pat", "at": "2026-10-07T10:00:00+00:00"}
        self.assertEqual([c[0] for c in clock(state, job)], ["2026-10-04"])
        self.assertTrue(all(w["old"] for w in view(state, job)["waiver_list"]))

    def lien(self, **saved):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        state["compliance"] = {"liens": {job["id"]: {"state": "", "tier": "", "done": {}, "skipped": [], **saved}}}
        return state, job, inv

    def test_the_jobs_one_done_goes_to_the_typed_date_and_says_so(self):
        state, job, _ = self.lien(waiver_signed_on="2026-09-20", done={KEY: "2026-11-20"})
        rows = table(state, job, "2026-12-01")
        self.assertEqual([(r["waiver"].split(":")[-1], r["status"]) for r in rows], [("v1", "due_soon"), ("t1", "done")])
        self.assertIn("If it was for another one", rows[1]["note"])
        # Another save keeps it, in its new shape.
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-09-20", "done": {KEY: "2026-11-20"}, "skipped": []}, "Pat", D("2026-12-01"))
        self.assertEqual([r["status"] for r in table(state, job, "2026-12-01")], ["due_soon", "done"])
        mark(state, job, "typed:t1", undo=True)
        self.assertEqual([r["status"] for r in table(state, job, "2026-12-01")], ["due_soon", "due_soon"])

    def test_a_done_nobody_can_place_hides_no_waiver(self):
        for saved in ({"done": {KEY: "2026-11-20"}}, {"waiver_signed_on": "2026-11-25", "done": {KEY: "2026-11-20"}}, {"skipped": [KEY]}):
            state, job, inv = self.lien(**saved)
            rows = table(state, job, "2026-12-01")
            self.assertEqual((rows[0]["status"], rows[-1]["waiver"]), ("due_soon", "before"), saved)
            self.assertEqual(kinds(state, job, "2026-12-01"), ["affidavit"])
            compliance.set_job_liens(state, job["id"], {"waiver_signed_on": saved.get("waiver_signed_on", "")}, "Pat", D("2026-12-01"))
            self.assertEqual(table(state, job, "2026-12-01")[-1]["waiver"], "before", "kept by another save")
            mark(state, job, f"{inv['id']}:v1", filed_on="2026-11-20")
            mark(state, job, "before", undo=True)
            self.assertNotIn("before", [r["waiver"] for r in table(state, job, "2026-12-01")])
            self.assertEqual(table(state, job, "2026-12-01")[0]["status"], "done")

    def test_a_page_open_since_before(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        compliance.set_job_liens(state, job["id"], {"done": {KEY: "2026-11-20"}}, "Pat", D("2026-12-01"))
        self.assertEqual(table(state, job, "2026-12-01")[0]["status"], "done", "one waiver: it can only be that one")
        mark(state, job, f"{inv['id']}:v1", undo=True)
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-10-01"}, "Pat", D("2026-12-01"))
        with self.assertRaises(domain.GateError):
            compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-10-01", "done": {KEY: "2026-11-20"}}, "Pat", D("2026-12-01"))


# ---------- random histories ----------

HOLIDAYS = {"2026-05-25", "2026-06-19", "2026-07-03", "2026-07-04", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15",
            "2027-05-31", "2027-06-18", "2027-06-19", "2027-07-04", "2027-07-05"}


def safe_day(start):
    d = start + timedelta(days=89)
    while d.weekday() > 4 or d.isoformat() in HOLIDAYS:
        d -= timedelta(days=1)
    return d


def ticking(now):
    """domain.utcnow a thousandth of a second on each time it is read: data from before is told apart by time."""
    n = [0]

    def read():
        n[0] += 1
        return (datetime.fromisoformat(now) + timedelta(milliseconds=n[0])).isoformat(timespec="milliseconds")
    return read


def older(state):
    """The same company as the version before saved it (dev 5d2c3d4): nothing kept of the waivers that went."""
    for e in state["email_log"]:
        e.pop("waivers", None)
    for inv in [i for j in state["jobs"] for i in j["invoices"]]:
        for v in [inv, *(inv.get("revisions") or [])]:
            (v.get("submitted") or {}).pop("waivers", None)
            if v is not inv:
                v.pop("waiver_file_ids", None)
                v.pop("emails", None)
    return state


class History:
    """One job's waivers, done to the app and to a list kept by hand: {start, app: pay app or "typed", live, filed}."""

    def __init__(self, seed, old=0):
        """old: after that many steps the job is as the version before saved it, and goes on from there."""
        self.r = random.Random(seed)
        self.old, self.box = old, None   # box: the typed waiver whose date is in the box
        self.state, self.job, self.inv = self.start()
        self.out, self.log = [], []
        self.went = D("2026-01-01")
        self.n = 0          # versions of this pay app that went
        self.carried = {}   # waiver file on the draft: the waiver it is

    def start(self):
        from test_submitted_another_way import ready
        state, job, inv = ready(retainage=0)
        job["address"] = GA
        return state, job, inv

    def day(self):
        return D("2026-06-01") + timedelta(days=self.r.randrange(200))

    def live(self, app=None):
        return [w for w in self.out if w["live"] and (app is None or w["app"] == app)]

    def say(self, **waiver):
        said(self.state, self.job, self.inv["id"], domain.local_today(), **waiver)

    def add(self, start, app, wid):
        w = {"start": start, "app": app, "live": True, "filed": False, "skipped": False, "id": wid}
        self.out.append(w)
        return w

    def send(self):
        self.n += 1
        today, wid, files = D(domain.local_today()), f"v{self.n}", self.r.random() < .4
        if files:
            rec = signed_waiver(self.state, self.job["id"], "conditional_progress", f"Waiver {self.n}")
            domain.change_payapp_attachments(self.state, self.job["id"], self.inv["id"], "add_record", rec["id"])
            domain.answer_waiver_question(self.state, self.job["id"], rec["id"], "conditional", "Owner")
        went = max(self.went, today - timedelta(days=self.r.randrange(0, 80)))   # never before the version before it
        by_hand = self.r.random() < .6
        for item in self.inv["packet"]:
            if not item["present"]:
                domain.resolve_packet_item(self.state, self.job["id"], item["id"], reason="x")
        if by_hand:
            approve_help.sign_all(self.state, self.job["id"])
            domain.submit_another_way(self.state, self.job["id"], {"how": self.r.choice(["portal", "paper"]), "name": "T", "on": went.isoformat()}, "Pat")
        else:
            went = today
            approve_help.approve_and_send(self.state, self.job["id"], "Owner", today=today.isoformat())
        self.went = went
        # The newest file on it goes with it: out again if its waiver had come back, else the one already out.
        again = bool(self.carried) and not list(self.carried.values())[-1]["live"]
        if files or again:
            w = self.add(went, self.inv["id"], wid)
            self.carried = {**self.carried, wid: w}
        if not files and self.carried:
            return "sent with the same file"
        if self.r.random() < .5:
            dated = self.day()
            self.say(answer="yes", kind="interim", dated_on=dated.isoformat())
            if files:
                w["start"] = min(went, dated)
            else:
                self.add(min(went, dated), self.inv["id"], wid)
        elif not files:
            self.say(answer="no")
        return f"sent {'by hand' if by_hand else 'by email'} {went}, file {files}"

    def step(self):
        app, status = self.inv["id"], self.inv["status"]
        does = ["typed", "affidavit", "undo", "end_typed", "elsewhere", "retype", "clear_typed"]
        if status in domain.DRAFT_STATUSES:
            does += ["send"] * 5 + ["remake"] * 2 + ["leave_out"] * 5 * bool(self.carried)
        elif status in {"sent", "approved"}:
            does += ["revise"] * 3 + ["pull_back", "pay", "part"]
        elif status == "partial":
            does += ["pay"]
        if self.live(app):
            does += ["returned", "replaced", "replaced", "correct"]
        if status in {"void", "paid"}:
            does += ["next"] * 4
        what = self.r.choice(does)
        self.log.append((what, getattr(self, what)()))
        if self.old and len(self.log) == self.old:
            older(self.state)
            self.log.append(("older", ""))

    def leave_out(self):
        """Its waivers come off the draft: left out, or taken off. The client still has the ones that went."""
        gone, inv = [], self.inv
        for rec in [x for x in self.job["records"] if x["id"] in (inv.get("extra_record_ids") or [])]:
            how = self.r.choice(["exclude_file", "remove_record"])
            if how == "exclude_file" and rec["file_ids"][0] in (inv.get("excluded_file_ids") or []):
                continue
            domain.change_payapp_attachments(self.state, self.job["id"], inv["id"], how, rec["id"] if how == "remove_record" else rec["file_ids"][0])
            gone.append(how)
        self.carried = {}
        return gone

    def remake(self):
        """The draft is made again (the retainage percent changes): another pay app under the same number."""
        before = self.inv["id"]
        domain.edit_job(self.state, self.job["id"], {"retainage_pct": 1 - int(self.job.get("retainage_pct") or 0)}, "Pat")
        self.inv = draft(self.job)
        for w in self.live(before):
            w["app"] = self.inv["id"]

    def elsewhere(self):
        """Done to the job, not to a waiver: nothing about the waivers may move."""
        what = self.r.choice(["records", "owner", "client", "stale", "leave", "delete"])
        if what == "records":
            for rec in [x for x in self.job.get("records", []) if x["kind"] == "waiver"][-1:]:
                domain.edit_record(self.state, self.job["id"], rec["id"], "Not that", "photo", "Owner")
        elif what == "owner":
            compliance.set_job_liens(self.state, self.job["id"], {"owner": self.r.choice(["public", "private", "federal"]), "tier": "contractor"}, "Pat")
        elif what == "client":
            domain.update_payer(self.state, self.job["payer_id"], {"name": f"Client {len(self.log)}"}, "Pat")
        elif what == "stale":   # a page opened before any was typed
            compliance.set_job_liens(self.state, self.job["id"], {"waiver_signed_on": "", "last_furnished_on": "2026-06-01"}, "Pat")
        elif self.live():
            still = json.dumps(self.state)
            try:
                domain.edit_job(self.state, self.job["id"], {"address": "12 Main St, Rochester, NY 14604"}, "Pat") if what == "leave" else domain.delete_job(self.state, self.job["id"], "Pat")
                assert not [w for w in self.live() if not w["filed"]], "gone without a word"
            except domain.GateError:
                pass
            self.state = json.loads(still)
            self.job = self.state["jobs"][0]
            self.inv = next(i for i in self.job["invoices"] if i["id"] == self.inv["id"])
        return what

    def revise(self):
        domain.revise_sent_pay_app(self.state, self.job["id"], self.inv["id"], "Wrong quantity", "Pat")

    def pull_back(self):
        domain.void_sent_pay_app(self.state, self.job["id"], self.inv["id"], "Wrong quantity", "Pat")

    def next(self):
        if self.job["completed_value_cents"] >= 900_000:
            return "no work left"
        domain.record_progress(self.state, self.job["id"], self.job["completed_value_cents"] + 50_000)
        self.inv, self.n, self.carried = draft(self.job), 0, {}

    def part(self):
        domain.match_payment(self.state, self.job["id"], 100, f"part {len(self.log)}", invoice_id=self.inv["id"])

    def pay(self):
        paid = sum(p["amount_cents"] for p in self.job["payments"] if p["invoice_id"] == self.inv["id"])
        domain.match_payment(self.state, self.job["id"], self.inv["amount_cents"] - paid, f"rest {len(self.log)}", invoice_id=self.inv["id"])
        for w in self.live(self.inv["id"]):
            w["live"] = False

    def returned(self):
        w = self.r.choice(self.live(self.inv["id"]))
        self.say(id=w["id"], settled="returned")
        w["live"] = False
        return w["id"]

    def replaced(self):
        w = self.r.choice(self.live(self.inv["id"]))
        others = [o for o in self.live(self.inv["id"]) if o is not w]
        if others and self.r.random() < .5:
            self.say(id=w["id"], settled="replaced", replaced_by=others[-1]["id"])
        else:
            known = {o["id"] for o in self.out if o["app"] == self.inv["id"]}
            dated = self.day() if self.r.random() < .8 else None
            self.say(id=w["id"], settled="replaced", kind="interim", **({"dated_on": dated.isoformat()} if dated else {}))
            new = [x["id"] for x in self.view() if x["live"] and x["id"] not in known]
            assert len(new) == 1, (new, known)
            self.add(min(dated, D(domain.local_today())) if dated else w["start"], self.inv["id"], new[0])
        w["live"] = False
        return w["id"]

    def view(self):
        return next(i for i in domain.job_view(self.state, self.job)["invoices"] if i["id"] == self.inv["id"])["waiver_list"]

    def correct(self):
        w = self.r.choice(self.live(self.inv["id"]))
        x = next(x for x in self.view() if x["id"] == w["id"])
        if w["id"][0] == "v" and (x["file"] or w["id"] != f"v{self.n}"):
            return "left"
        dated = self.day()
        self.say(id=w["id"], answer="yes", kind="interim", dated_on=dated.isoformat())
        w["start"] = min(dated, D(domain.local_today()) if w["id"][0] == "x" or self.replaced_id(w) else self.went)

    def replaced_id(self, w):
        return next((r.get("replaces") for r in (self.inv.get("waiver_signed") or {}).get("waivers", []) if r["id"] == w["id"]), "")

    def typed(self):
        on = self.day().isoformat()
        compliance.set_job_liens(self.state, self.job["id"], {"waiver_signed_on": on, "waiver_another": True, "waiver_same_ok": True}, "Pat")
        self.new_typed(on)

    def new_typed(self, on):
        self.box = self.add(D(on), "typed", f"t{1 + max([int(w['id'][1:]) for w in self.out if w['app'] == 'typed'] or [0])}")

    def put_box(self, on):
        compliance.set_job_liens(self.state, self.job["id"], {"waiver_signed_on": on, "waiver_was": self.box["start"].isoformat() if self.box else "", "waiver_same_ok": True}, "Pat")
        return self.box if self.box and self.box["live"] and not self.box["filed"] and not self.box["skipped"] else None

    def retype(self):
        """Another date in the box, with nothing said: it corrects the waiver the box was showing, and no other."""
        on = self.day().isoformat()
        if self.box and on == self.box["start"].isoformat():
            return "the same"
        mine = self.put_box(on)
        if not mine:
            self.new_typed(on)
            return f"new {on}"
        mine["start"] = D(on)
        return f"corrected {mine['id']} {on}"

    def clear_typed(self):
        mine = self.put_box("")
        if mine:
            self.out = [w for w in self.out if w is not mine]
        self.box = None
        return mine and mine["id"]

    def end_typed(self):
        for w in self.live("typed")[:1]:
            mark(self.state, self.job, f"typed:{w['id']}", domain.local_today(), ended=True)
            w["live"] = False

    def ref(self, w):
        return f"{w['app']}:{w['id']}"

    def affidavit(self):
        if self.live():
            w = self.r.choice(self.live())
            how = self.r.choice(["filed", "skipped"])
            on = min(w["start"] + timedelta(days=30), D(domain.local_today()))
            mark(self.state, self.job, self.ref(w), domain.local_today(), **({"filed_on": on.isoformat()} if how == "filed" else {"skip": True}))
            w["filed"], w["skipped"] = how == "filed", how == "skipped"
            return how, self.ref(w)

    def undo(self):
        for w in [w for w in self.live() if w["filed"] or w["skipped"]][:1]:
            mark(self.state, self.job, self.ref(w), domain.local_today(), undo=True)
            w["filed"] = w["skipped"] = False

    def check(self, case, seed):
        self.state = json.loads(json.dumps(self.state))
        self.job = self.state["jobs"][0]
        self.inv = next(i for i in self.job["invoices"] if i["id"] == self.inv["id"])
        says = f"seed {seed}: {self.log}"
        want = sorted((self.ref(w), w["start"].isoformat(), w["filed"]) for w in self.live())
        got = sorted((c["ref"], c["sent_on"].isoformat(), bool(c["filed_on"])) for c in domain.ga_waiver_clocks(self.state, self.job))
        case.assertEqual(got, want, says)
        for w in self.out:
            safe, end = safe_day(w["start"]), w["start"] + timedelta(days=90)
            item = {"typed": f"typed:{w['id']}"}.get(w["app"], "" if w["id"] == "v1" else w["id"])
            for day in (safe, end):
                rows = [r for r in domain.affidavit_rows(self.state, self.job, day) if r["kind"] == "affidavit" and (r["invoice_id"] or "typed") == w["app"] and r["item_id"] == item]
                case.assertEqual(len(rows), int(w["live"] and not w["filed"] and not w["skipped"]), says)
                on_page = [r for r in table(self.state, self.job, day.isoformat()) if r["waiver"] == self.ref(w)]
                case.assertEqual(len(on_page), int(w["live"]), says)
                if on_page:
                    case.assertEqual((on_page[0]["file_by"], on_page[0]["counted"], on_page[0]["status"]),
                                     (safe.isoformat(), end.isoformat(), "done" if w["filed"] else "skipped" if w["skipped"] else "due_soon"), says)
                    if w["app"] == "typed" and on_page[0]["status"] == "due_soon":
                        case.assertTrue([t for t in reminded(self.state, day.isoformat()) if f"waiver dated {w['start']:%b} {w['start'].day}:" in t], says)


class RandomHistories(unittest.TestCase):
    def test_every_waiver_still_out_has_a_row_and_a_reminder_and_no_ended_one_does(self):
        # One second for the whole history: the order never comes from the clock.
        self.run_them(60, lambda now: {"return_value": now})

    def test_the_same_from_data_the_version_before_saved(self):
        self.run_them(60, lambda now: {"side_effect": ticking(now)}, old=True)

    def run_them(self, seeds, clock, old=False):
        for seed in range(seeds):
            now = domain.utcnow()
            with mock.patch.object(domain, "utcnow", **clock(now)):
                h = History(seed, 2 + seed % 9 if old else 0)
                for _ in range(14):
                    h.step()
                    h.check(self, seed)


class SmallerOnes(unittest.TestCase):
    def test_contract_days_after_the_client_pays_never_fill_the_terms(self):
        read = lambda text: contract_import.suggest("Subcontract for tile work at the library. " + text)
        known = {"Payment shall be made within ten (10) days after Owner pays Contractor.": 10, "Subcontractor shall be paid within seven (7) days of receipt of Owner's payment.": 7,
                 "Payment is due within 7 days after payment is received from the Owner.": 7, "Payment is due within 7 days after payment has been received by Contractor.": 7,
                 "Payment shall be made within 10 days after receipt of funds from the Owner.": 10, "Payment shall be made within 10 days after the Owner has paid the Contractor.": 10,
                 "Payment is due within 15 days after receipt from Owner of payment.": 15, "Subcontractor shall be paid within 7 days after Contractor receives payment from Owner.": 7}
        for text, days in known.items():
            r = read(text)
            self.assertNotIn("payment_terms_days", r["fields"], text)
            self.assertEqual(r.get("after_paid"), {"days": days}, text)
        for text in ("Payment shall be made within 10 days after the date on which the client's lender funds the draw.",
                     "Payment shall be made within 12 days following clearance of the Owner's wire.", "Payment is due within 9 days of the customer remitting its monthly check."):
            r = read(text)
            self.assertNotIn("payment_terms_days", r["fields"], text)
            self.assertNotIn("after_paid", r, text)
            self.assertTrue([n for n in r["notes"] if "Payment terms" in n], text)
        for text, days in {"Payment is due within 30 days after receipt of a proper invoice.": 30, "Payment is due within 30 days after receipt of the payment application by the Owner.": 30,
                           "Invoices shall be paid within 45 days of the invoice date.": 45, "Terms: net 30 days.": 30, "Payment is due within 20 days after approval of the pay application by the Client.": 20,
                           "Owner shall pay Contractor within 30 days after receipt of the application for payment.": 30, "Client shall pay within 15 days of receiving an invoice.": 15}.items():
            self.assertEqual(read(text)["fields"].get("payment_terms_days"), days, text)

    def test_the_owner_answered_on_the_lien_dates_puts_a_late_pay_app_in_the_email(self):
        ways = {}
        for way in ("terms", "liens"):
            state = company(prompt_pay={"hired": "contractor", "property": "commercial"})
            state["jobs"][0]["invoices"][0].update(sent_on="2026-09-01", sent_at="2026-09-01T15:00:00+00:00", prompt_pay={"paid_on": "2026-09-10", "paid_how": "Phone"})
            today = D("2026-11-27")
            if way == "terms":
                prompt_pay.set_terms(state, "j1", {"hired": "contractor", "property": "commercial", "owner": "private"}, "Pat", today)
            else:
                compliance.set_job_liens(state, "j1", {"tier": "contractor", "owner": "private"}, "Pat", today)
            ways[way] = [r["digest_on"] for r in prompt_pay.dashboard_rows(state, state["jobs"][0], today)]
        self.assertEqual(ways["liens"], ways["terms"])
        self.assertEqual(ways["terms"], ["2026-11-28"])

    def test_the_law_a_jobs_waivers_follow(self):
        state, job, _ = on_paper()
        job["address"] = "12 Peach St"
        job.pop("address_parts", None)
        self.assertEqual(domain.job_view(state, job)["waiver_law"], "")
        compliance.set_job_liens(state, job["id"], {"state": "GA"}, "Pat")
        self.assertEqual(domain.job_view(state, job)["waiver_law"], "GA")
        compliance.set_job_liens(state, job["id"], {"state": "NY"}, "Pat")
        out = domain.job_view(state, job)
        self.assertEqual((out["waiver_law"], "waiver_georgia" in out, "waiver_list" in out["invoices"][-1]), ("NY", False, False))

    def test_the_retainage_note_says_which_contracts(self):
        state = company("public", retainage_pct=10)
        self.assertIn("contracts made before July 1, 2022", domain.public_retainage_notice(state, state["jobs"][0]))


class OverTheServer(ServerCase):
    """The same records saved and loaded as the server keeps them, in whichever storage this runs with."""

    def place(self, email, build):
        """A company of its own holding build()'s jobs: its cookie, its id and what build gave."""
        cookie, out = self.signup(email)
        cid = out["user"]["company_id"]
        state, job, inv = build()
        kept = server.load_company(cid)
        for key in ("jobs", "payers", "files", "email_log"):
            kept[key] = state.get(key, [])
        server.save_company(cid, kept)
        return cookie, cid, job["id"], inv["id"]

    def lien_job(self, cookie, job):
        res, data = self.request("GET", "/api/compliance", cookie=cookie)
        self.assertEqual(res.status, 200, data)
        return next(j for j in data["jobs"] if j["job_id"] == job)

    def test_old_answers_and_the_old_done_mark_load_change_and_save_with_nothing_lost(self):
        def build():
            state, job, inv = on_paper()
            inv["waiver_signed"] = {"said": [dict(FromBefore.YES)], "settled": {"what": "replaced", "by": "Pat", "at": "2026-10-01T10:00:00+00:00"}}
            return state, job, inv
        cookie, cid, job, inv = self.place("old-waivers@pine.example", build)
        state = server.load_company(cid)
        state.setdefault("compliance", {}).setdefault("liens", {})[job] = {"waiver_signed_on": "2026-09-01", "done": {KEY: "2026-11-02"}, "skipped": []}
        server.save_company(cid, state)
        old = json.loads(json.dumps(raw_inv(server.load_company(cid), job, inv)["waiver_signed"]))
        rows = [r for r in self.lien_job(cookie, job)["deadlines"] if r["key"] == KEY]
        self.assertEqual(sorted(r["status"] == "done" for r in rows), [False, True], rows)
        self.assertEqual(next(r["done_on"] for r in rows if r["status"] == "done"), "2026-11-02")
        res, out = self.request("POST", f"/api/jobs/{job}/waiver-signed/{inv}", {"waiver_id": "x1", "waiver_answer": "yes", "waiver_kind": "interim", "waiver_dated_on": "2026-09-30"}, cookie=cookie)
        self.assertEqual(res.status, 200, out)
        raw = raw_inv(server.load_company(cid), job, inv)["waiver_signed"]
        self.assertEqual(raw["before"], old)
        self.assertEqual([w["id"] for w in raw["waivers"]], ["v1", "x1"])
        # Undo of the old done mark, then loaded once more.
        ref = next(r["waiver"] for r in rows if r["status"] == "done")
        res, out = self.request("POST", f"/api/compliance/liens/{job}", {"waiver_signed_on": "2026-09-01", "affidavit": {"waiver": ref, "undo": True}}, cookie=cookie)
        self.assertEqual(res.status, 200, out)
        rows = [r for r in self.lien_job(cookie, job)["deadlines"] if r["key"] == KEY]
        self.assertEqual([r["status"] == "done" for r in rows], [False, False])

    def test_someone_with_fewer_rights_changes_nothing(self):
        cookie, _, job, inv = self.place("fewer@pine.example", lambda: on_paper(answer="yes", kind="interim", dated_on="2026-09-10"))
        _, out = self.request("POST", "/api/team/profiles", {"name": "Field hand", "perms": []}, cookie=cookie)
        profile = next(p["id"] for p in out["profiles"] if p["name"] == "Field hand")
        _, made = self.request("POST", "/api/team/invite", {"email": "field@pine.example", "profile_id": profile}, cookie=cookie)
        token = made["invite_path"].split("#invite=")[1]
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Fay Field", "password": "member password 1"})
        self.assertEqual(res.status, 200, joined)
        field = res.getheader("Set-Cookie").split(";")[0]
        for path, body in ((f"/api/jobs/{job}/waiver-signed/{inv}", {"waiver_id": "v1", "waiver_settled": "returned"}),
                           (f"/api/jobs/{job}/void-sent/{inv}", {"reason": "x", "waiver_answer": "no"}),
                           (f"/api/compliance/liens/{job}", {"affidavit": {"waiver": f"{inv}:v1", "skip": True}})):
            res, out = self.request("POST", path, body, cookie=field)
            self.assertEqual(res.status, 403, (path, out))
        self.assertEqual([r["status"] == "done" for r in self.lien_job(cookie, job)["deadlines"] if r["key"] == KEY], [False])

    def test_the_read_only_demo_shows_it_and_refuses_changes(self):
        res, _ = self.request("POST", "/api/auth/demo", {})
        demo = res.getheader("Set-Cookie").split(";")[0]
        state = server.load_company(auth.DEMO_COMPANY_ID)
        theirs, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        state["jobs"].append(job)
        state["payers"] += theirs["payers"]
        server.save_company(auth.DEMO_COMPANY_ID, state)
        with mock.patch.object(server, "demo_mode", lambda: "readonly"):
            res, out = self.request("GET", f"/api/jobs/{job['id']}", cookie=demo)
            self.assertEqual(len(out["job"]["invoices"][0]["waiver_list"]), 1)
            self.assertEqual(len([r for r in self.lien_job(demo, job["id"])["deadlines"] if r["key"] == KEY]), 1)
            for path, body in ((f"/api/jobs/{job['id']}/waiver-signed/{inv['id']}", {"waiver_id": "v1", "waiver_settled": "returned"}),
                               (f"/api/compliance/liens/{job['id']}", {"affidavit": {"waiver": f"{inv['id']}:v1", "skip": True}})):
                res, out = self.request("POST", path, body, cookie=demo)
                self.assertEqual(res.status, 403, out)

    def test_another_states_job_has_none_of_it(self):
        def build():
            state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
            job["address"] = "12 Main St, Rochester, NY 14604"
            return state, job, inv
        cookie, cid, job, inv = self.place("ny@pine.example", build)
        out = self.request("GET", f"/api/jobs/{job}", cookie=cookie)[1]["job"]
        self.assertFalse({"waiver_list", "waiver_ask", "waiver_out", "waiver_asks"} & set(out["invoices"][0]))
        self.assertEqual((out["waiver_law"], "waiver_georgia" in out), ("NY", False))
        rows = self.lien_job(cookie, job)
        self.assertEqual([r for r in rows["deadlines"] if r["key"] == KEY and r["status"] != "not_needed"], [])
        self.assertFalse(rows.get("waiver_clocks"))
        # What was said is kept, for an address corrected later.
        self.assertEqual(raw_inv(server.load_company(cid), job, inv)["waiver_signed"]["waivers"][0]["dated_on"], "2026-09-10")

    def test_the_exports_hold_the_records_and_the_clients_page_does_not(self):
        cookie, cid, job, inv = self.place("exports@pine.example", lambda: on_paper(answer="yes", kind="interim", dated_on="2026-09-10"))
        res, out = self.request("GET", "/api/export", cookie=cookie)
        self.assertEqual(raw_inv(out, job, inv)["waiver_signed"]["waivers"][0]["dated_on"], "2026-09-10")
        res, raw = self.request("GET", "/api/export/with-files.zip", cookie=cookie)
        self.assertEqual(res.status, 200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIn("dated_on", z.read(next(n for n in z.namelist() if n.endswith("company.json"))).decode())
        for kind in ("jobs", "payapps", "payments", "change-orders"):
            res, raw = self.request("GET", f"/api/export/{kind}.csv", cookie=cookie)
            self.assertEqual(res.status, 200, kind)
            self.assertNotIn(b"waiver_signed", raw)
        res, raw = self.request("GET", f"/api/jobs/{job}/archive/job-file.zip", cookie=cookie)
        self.assertEqual(res.status, 200)


if __name__ == "__main__":
    unittest.main()
