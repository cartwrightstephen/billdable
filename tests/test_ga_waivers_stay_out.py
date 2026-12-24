"""A Georgia waiver that went out stays out (Dec 24, the check of the waiver records): it is kept from the
moment it goes, and only a person's answer, payment in full or a filed affidavit ends it. Each other thing
done to the job leaves it, or says so first and waits for a yes. The random histories hold every action
against a small list kept by hand, on a finished job with its retainage held."""

import contextlib
import copy
import json
import random
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import compliance
import domain
import jobowner
import waiver_form
from test_accounts import ServerCase
from test_georgia_rules import D, GA, clock, on_paper, ready, said
from test_ga_waiver_records import older, submit_again, table, ticking
from test_r2_ga_last_money import new_job, new_state, retainage_job
from test_round1_payapp import signed_co
from waiver_help import signed_waiver

NY = {"address": "12 Main St, Rochester, NY 14604"}


def starts(state, job, app=None):
    """The days the waivers out count from; app: "retainage", "typed" or a pay app's id."""
    return sorted(c["sent_on"].isoformat() for c in domain.ga_waiver_clocks(state, job) if app is None or c["ref"].split(":")[0] == app)


def waiver_item(job):
    return next(i for i in job["closeout_packet"] if domain.is_waiver_item(i))


def ask(state, job, on, legacy=False):
    """The retainage request, emailed with what is on the closeout documents, on that day."""
    job["last_retainage_chase_at"] = None
    domain.chase_retainage(state, job["id"], "Owner")
    mail = state["email_log"][-1]
    mail["day"] = on
    if legacy:
        mail.pop("waivers", None)   # one sent before what went was kept on it
    return mail


@contextlib.contextmanager
def clock_going():
    """The server's clock, an hour on for each at(n) and a second on each time it is read: what came first is known."""
    from datetime import datetime, timezone
    base, n = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=2), [0, 0]

    def at(hours):
        n[0], n[1] = hours, 0

    def now():
        n[1] += 1
        return (base + timedelta(hours=n[0], seconds=n[1])).isoformat()
    with mock.patch.object(domain, "utcnow", side_effect=now):
        yield at


def attach(state, job, label="Corrected"):
    rec = signed_waiver(state, job["id"], "conditional_final", label)
    domain.attach_record_to_packet(state, job["id"], waiver_item(job)["id"], rec["id"], "Sam")
    domain.confirm_packet_item(state, job["id"], waiver_item(job)["id"], "Sam", answer="conditional")
    return rec


def release(state, job, amount=None, send=True):
    domain.draft_retainage_release(state, job["id"], amount, stage="final", actor="Owner")
    inv = job["invoices"][-1]
    if send:
        submit(state, job, inv)
    return inv


def submit(state, job, inv, on=""):
    for item in inv["packet"]:
        if not item["present"]:
            domain.resolve_packet_item(state, job["id"], item["id"], reason="x")
    approve_help.sign_all(state, job["id"])
    domain.submit_another_way(state, job["id"], {"how": "paper", "on": on or domain.local_today()}, "Pat")


class Retainage(unittest.TestCase):
    def test_taking_the_final_waiver_off_the_closeout_documents_leaves_the_one_that_went(self):
        for legacy in (False, True):
            state, job = retainage_job()
            ask(state, job, "2026-09-10", legacy)
            domain.detach_packet_item(state, job["id"], waiver_item(job)["id"], "Owner")
            self.assertEqual(starts(state, job), ["2026-09-10"], f"legacy {legacy}")
            self.assertTrue(domain.job_view(state, job)["retainage_waiver_out"])
            attach(state, job)
            self.assertEqual(starts(state, job), ["2026-09-10"])
            ask(state, job, "2026-10-20")
            self.assertEqual(starts(state, job), ["2026-09-10", "2026-10-20"])
            # The person says what became of the first one.
            first, new = domain.job_view(state, job)["retainage_waiver_list"]
            said(state, job, "retainage", id=first["id"], settled="replaced", replaced_by=new["id"])
            self.assertEqual(starts(state, job), ["2026-10-20"])

    def test_a_waiver_record_on_another_closeout_item_starts_no_days(self):
        for legacy in (False, True):
            state, job = retainage_job()
            mail = ask(state, job, "2026-09-10", legacy)
            other = next(i for i in job["closeout_packet"] if not domain.is_waiver_item(i))
            rec = signed_waiver(state, job["id"], "unconditional_progress", "A supplier's release")
            other.setdefault("attachments", []).append({"record_id": rec["id"], "name": rec["label"], "file_ids": rec["file_ids"]})
            mail["attachments"] += rec["file_ids"]
            domain.detach_packet_item(state, job["id"], waiver_item(job)["id"], "Owner")
            self.assertEqual(starts(state, job), ["2026-09-10"], f"legacy {legacy}: only the final waiver")
            self.assertEqual(len(domain.job_view(state, job)["retainage_waiver_list"]), 1)

    def test_billing_the_retainage_on_a_pay_app_keeps_the_request_s_waiver_until_it_is_paid(self):
        for legacy in (False, True):
            state, job = retainage_job()
            ask(state, job, "2026-10-13", legacy)
            inv = release(state, job)
            self.assertEqual(domain.job_money(job)["retainage_open_cents"], 0)
            self.assertEqual(starts(state, job, "retainage"), ["2026-10-13"])
            self.assertTrue(domain.job_view(state, job)["retainage_waiver_out"])
            self.assertEqual(starts(state, job, inv["id"]), ["2026-10-13"], "the same paper: never a later day than its first")
            self.assertEqual({r["file_by"] for r in table(state, job, "2026-12-24")}, {"2027-01-08"})
            domain.match_payment(state, job["id"], inv["amount_cents"] - 100, "most", invoice_id=inv["id"])
            self.assertEqual(starts(state, job, "retainage"), ["2026-10-13"])
            domain.match_payment(state, job["id"], 100, "rest", invoice_id=inv["id"])
            self.assertEqual(starts(state, job), [])

    def test_one_said_to_be_signed_outlasts_the_release_being_billed(self):
        state, job = retainage_job()
        said(state, job, "retainage", answer="yes", kind="final", dated_on="2026-09-09")
        inv = release(state, job)
        self.assertEqual(starts(state, job, "retainage"), ["2026-09-09"])
        domain.void_sent_pay_app(state, job["id"], inv["id"], "Wrong", "Pat")
        self.assertEqual(starts(state, job, "retainage"), ["2026-09-09"])
        domain.record_retainage_payment(state, job["id"], 100_000, "all")
        self.assertEqual(starts(state, job, "retainage"), [])

    def test_a_credit_is_not_payment_so_the_waiver_stays_until_someone_says(self):
        state, job = retainage_job()
        ask(state, job, "2026-10-13")
        signed_co(state, job, -100_000)
        domain.apply_credit_to_retainage(state, job["id"], "Agreed", "Owner")
        v = domain.job_view(state, job)
        self.assertEqual((starts(state, job), v["retainage_waiver_out"], v["retainage_waiver_owed"]), (["2026-10-13"], True, False))
        said(state, job, "retainage", settled="settled")
        self.assertEqual(starts(state, job), [])
        said(state, job, "retainage", settled="")
        self.assertEqual(starts(state, job), ["2026-10-13"])
        # Part credited and the rest paid is payment in full.
        state, job = retainage_job()
        ask(state, job, "2026-10-13")
        signed_co(state, job, -40_000)
        domain.apply_credit_to_retainage(state, job["id"], "Agreed", "Owner")
        domain.record_retainage_payment(state, job["id"], 60_000, "rest")
        self.assertEqual(starts(state, job), [])

    def test_a_short_pay_accepted_on_the_release_ends_it(self):
        state, job = retainage_job()
        ask(state, job, "2026-10-13")
        inv = release(state, job)
        domain.match_payment(state, job["id"], 90_000, "most", invoice_id=inv["id"])
        self.assertTrue(domain.job_view(state, job)["invoices"][-1]["waiver_out"], "so the short pay card warns")
        domain.settle_short_pay(state, job["id"], inv["id"], "Backcharge")
        self.assertEqual(starts(state, job), [])


    def more_work(self, state, job):
        """A $3,000 change order after the retainage was paid: billed and paid, $300 of retainage held for it."""
        signed_co(state, job, 300_000)
        domain.draft_invoice(state, job["id"], "Owner")
        inv = next(i for i in reversed(job["invoices"]) if i["status"] in domain.DRAFT_STATUSES)
        submit(state, job, inv)
        domain.match_payment(state, job["id"], inv["amount_cents"], "co", invoice_id=inv["id"])

    def test_the_same_final_waiver_sent_again_after_it_was_paid_has_days_of_its_own(self):
        for legacy in (False, True):
            with clock_going() as at:
                state, job = retainage_job()
                first = ask(state, job, "2026-09-08", legacy)
                at(2)
                domain.record_retainage_payment(state, job["id"], 100_000, "all")
                at(3)
                self.assertEqual(starts(state, job), [])
                # Sent again to someone else once it is paid: the same request, no days.
                state["email_log"].append({**copy.deepcopy(first), "id": "eml-again", "at": domain.utcnow(), "day": "2026-10-01", "resend_of": first["id"]})
                self.assertEqual(starts(state, job), [], f"legacy {legacy}: a resend")
                self.more_work(state, job)
                self.assertTrue(domain.job_view(state, job)["retainage_waiver_again"], "said before it goes")
                at(4)
                ask(state, job, "2026-10-13", legacy)
                self.assertEqual(starts(state, job), ["2026-10-13"], f"legacy {legacy}")
                self.assertTrue(domain.job_view(state, job)["retainage_waiver_out"])
                domain.record_retainage_payment(state, job["id"], 30_000, "rest")
                self.assertEqual(starts(state, job), [])

    def test_one_said_to_be_signed_and_paid_lends_its_day_to_no_later_request(self):
        with clock_going() as at:
            state, job = retainage_job()
            said(state, job, "retainage", answer="yes", kind="final", dated_on="2026-09-08")
            at(2)
            domain.record_retainage_payment(state, job["id"], 100_000, "all")
            at(3)
            self.assertEqual(starts(state, job), [])
            self.more_work(state, job)
            ask(state, job, "2026-10-13")
            self.assertEqual(starts(state, job), ["2026-10-13"])

    def test_the_same_waiver_asked_with_for_more_before_it_was_paid_is_out_until_both_are(self):
        for legacy in (False, True):
            with clock_going() as at:
                state, job = retainage_job()
                ask(state, job, "2026-09-08", legacy)
                self.assertFalse(domain.job_view(state, job)["retainage_waiver_again"])
                at(2)
                self.more_work(state, job)
                ask(state, job, "2026-10-13", legacy)
                self.assertEqual(starts(state, job), ["2026-09-08"])
                at(3)
                domain.record_retainage_payment(state, job["id"], 100_000, "first")
                self.assertEqual(starts(state, job), ["2026-09-08"], f"legacy {legacy}: it went for $1,300 too")
                domain.record_retainage_payment(state, job["id"], 30_000, "rest")
                self.assertEqual(starts(state, job), [])


class PayApps(unittest.TestCase):
    def revised_before(self):
        """Revised in the version before this one: nothing kept of the waiver that went with version 1."""
        from test_r2_ga_last_money import pay_app_with_waiver
        with clock_going() as at:
            state, job, inv = pay_app_with_waiver()
            at(1)
            domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        older(state)
        self.assertEqual(len(starts(state, job)), 1)
        return state, job, inv, next(r for r in job["records"] if r["kind"] == "waiver")

    def test_one_revised_before_this_version_keeps_the_waiver_that_went(self):
        state, job, inv, rec = self.revised_before()
        day = starts(state, job)
        domain.change_payapp_attachments(state, job["id"], inv["id"], "exclude_file", rec["file_ids"][0])
        self.assertEqual(starts(state, job), day, "Leave out")
        domain.change_payapp_attachments(state, job["id"], inv["id"], "include_file", rec["file_ids"][0])
        domain.change_payapp_attachments(state, job["id"], inv["id"], "remove_record", rec["id"])
        self.assertEqual(starts(state, job), day, "Remove")
        new = signed_waiver(state, job["id"], "conditional_progress", "Waiver B")
        domain.change_payapp_attachments(state, job["id"], inv["id"], "add_record", new["id"])
        domain.answer_waiver_question(state, job["id"], new["id"], "conditional", "Owner")
        self.assertEqual(starts(state, job), day, "replaced, not sent")
        approve_help.approve_and_send(state, job["id"], "Owner")
        self.assertEqual([c["ref"] for c in domain.ga_waiver_clocks(state, job)], [f"{inv['id']}:v1", f"{inv['id']}:v2"])
        older(state)
        self.assertEqual([c["ref"] for c in domain.ga_waiver_clocks(state, job)], [f"{inv['id']}:v1", f"{inv['id']}:v2"], "all of it by the version before")

    def test_one_on_its_waiver_item_revised_before_keeps_it_too(self):
        state, job, inv, rec = self.revised_before()
        day = starts(state, job)
        domain.change_payapp_attachments(state, job["id"], inv["id"], "remove_record", rec["id"])
        inv["packet"].append({"id": "pk-w", "key": "conditional_waiver", "label": "Conditional waiver", "present": True, "required": False, "attachments": [{"record_id": rec["id"], "name": rec["label"]}]})
        self.assertTrue(domain.is_waiver_item(inv["packet"][-1]))
        self.assertEqual(starts(state, job), day)
        domain.change_payapp_attachments(state, job["id"], inv["id"], "exclude_file", rec["file_ids"][0])
        self.assertEqual(starts(state, job), day, "Leave out")
        domain.detach_packet_item(state, job["id"], "pk-w", "Owner")
        self.assertEqual(starts(state, job), day, "Remove")

    def test_one_waiting_for_another_look_on_its_waiver_item_is_still_with_the_client(self):
        """Its amount corrected after Revise, or a second waiver put beside it with no answer yet: not confirmed for
        what goes next, and what went before is out all the same, also once the draft is deleted."""
        state, job, inv, rec = self.revised_before()
        day = starts(state, job)
        domain.change_payapp_attachments(state, job["id"], inv["id"], "remove_record", rec["id"])
        on = {"record_id": rec["id"], "name": rec["label"]}
        inv["packet"].append({"id": "pk-w", "key": "conditional_waiver", "label": "Conditional waiver", "present": True, "required": False, "attachments": [on]})
        for mark in ({"unconfirmed": True}, {"unconfirmed": True, "unconfirmed_reason": "The amount changed."}):
            on.update(mark)
            self.assertEqual(domain._going(inv["packet"][-1]), [])
            self.assertEqual(starts(state, job), day)
        domain.void_draft(state, job["id"], "Owner")
        self.assertEqual(starts(state, job), day, "Delete draft")

    def test_a_retainage_request_sent_before_keeps_a_waiver_waiting_for_another_look(self):
        state, job = retainage_job()
        ask(state, job, "2026-09-08", True)
        self.assertEqual(starts(state, job), ["2026-09-08"])
        for a in waiver_item(job)["attachments"]:
            a["unconfirmed"] = True
        self.assertEqual(starts(state, job), ["2026-09-08"])

    def test_a_revised_draft_made_again_keeps_the_waiver_and_what_was_said_once(self):
        from test_r2_ga_last_money import pay_app_with_waiver
        state, job, inv = pay_app_with_waiver()
        day = starts(state, job)
        said(state, job, inv["id"], domain.local_today(), id="v1", answer="yes", kind="interim", dated_on="2026-09-10")
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        domain.edit_job(state, job["id"], {"retainage_pct": 5}, "Pat")   # the draft is made again, as another pay app
        self.assertNotEqual(job["invoices"][-1]["id"], inv["id"])
        self.assertEqual((len(day), starts(state, job)), (1, ["2026-09-10"]))
        new = domain.job_view(state, job)["invoices"][-1]
        self.assertEqual([(w["id"], w["dated_on"]) for w in new["waiver_list"]], [("v1", "2026-09-10")])
        said(state, job, new["id"], id="v1", settled="returned")
        self.assertEqual(starts(state, job), [])

    def test_what_went_is_kept_whatever_becomes_of_the_record(self):
        from test_r2_ga_last_money import pay_app_with_waiver
        state, job, inv = pay_app_with_waiver()
        day = starts(state, job)
        job["records"] = [r for r in job["records"] if r["kind"] != "waiver"]
        self.assertEqual(starts(state, job), day)

    def test_a_save_by_the_version_before_this_one(self):
        """Answered on the draft and given back, then a new waiver sent: the ending is the first one's."""
        state, job, inv = ready()
        job["address"] = GA
        at = ["2026-11-01T10:00:00+00:00"]
        with mock.patch.object(domain, "utcnow", side_effect=lambda: at[0]):
            domain.submit_another_way(state, job["id"], {"how": "portal", "name": "T", "on": "2026-11-01"}, "P")
            at[0] = "2026-12-02T10:00:00+00:00"
            domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong", "P")
            inv["waiver_signed"] = {"said": [{"answer": "yes", "kind": "interim", "dated_on": "2026-12-01", "signed_on": "", "by": "P", "at": "2026-12-03T10:00:00+00:00"}],
                                    "settled": {"what": "returned", "by": "P", "at": "2026-12-04T10:00:00+00:00"}}
            at[0] = "2026-12-10T10:00:00+00:00"
            rec = signed_waiver(state, job["id"], "conditional_progress", "Second")
            domain.change_payapp_attachments(state, job["id"], inv["id"], "add_record", rec["id"])
            domain.answer_waiver_question(state, job["id"], rec["id"], "conditional", "O")
            approve_help.approve_and_send(state, job["id"], "O")
        self.assertEqual(starts(state, job), ["2026-12-09"])
        v1, v2 = domain.job_view(state, job)["invoices"][-1]["waiver_list"]
        self.assertEqual([(w["id"], w["live"], (w["ended"] or {}).get("what")) for w in (v1, v2)], [("v1", False, "returned"), ("v2", True, None)])
        # Not settled before the next version went: the answer goes with that version, as it did.
        inv["waiver_signed"].pop("settled")
        self.assertEqual(domain.job_view(state, job)["invoices"][-1]["waiver_list"][-1]["dated_on"], "2026-12-01")


class TheJob(unittest.TestCase):
    def test_leaving_georgia_waits_for_a_yes(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        with self.assertRaises(domain.GateError) as e:
            domain.edit_job(copy.deepcopy(state), job["id"], NY, "Pat")
        self.assertTrue(e.exception.extra["waivers_stop"])
        self.assertIn("Sep 10, 2026", str(e.exception))
        domain.edit_job(state, job["id"], {"address": "14 Elm St, Decatur, GA 30030"}, "Pat")
        with self.assertRaises(domain.GateError) as e:
            compliance.set_job_liens(copy.deepcopy(state), job["id"], {"state": "NY"}, "Pat", D("2026-12-01"))
        self.assertTrue(e.exception.extra["waivers_stop"])
        self.assertEqual(starts(state, job), ["2026-09-10"])
        domain.edit_job(state, job["id"], NY, "Pat", waivers_stop_ok=True)
        self.assertEqual(starts(state, job), [])
        self.assertIn("90 days", state["audit"][-1]["detail"])

    def test_deleting_a_job_with_a_typed_waiver_waits_for_a_yes(self):
        state = new_state()
        job = new_job(state)
        job["address"] = GA
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-10-01"}, "Pat", D("2026-12-01"))
        with self.assertRaises(domain.GateError) as e:
            domain.delete_job(state, job["id"], "Pat")
        self.assertTrue(e.exception.extra["waivers_stop"])
        domain.delete_job(state, job["id"], "Pat", waivers_stop_ok=True)
        self.assertEqual(state["jobs"], [])

    def test_a_finished_job_still_shows_a_waiver_that_is_out_and_takes_the_answer(self):
        from datetime import datetime, timezone
        state, job = retainage_job()
        ask(state, job, "2026-10-13")
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-10-10"}, "Pat", D("2026-12-01"))
        signed_co(state, job, -100_000)
        domain.apply_credit_to_retainage(state, job["id"], "Agreed", "Owner")
        job.update(waiver_due=False)
        for w in job.get("retainage_waivers") or []:
            w["waiver_due"] = False
        domain.close_job(state, job["id"], "Owner", "x")
        rows = [r for r in domain.today_rows(state, datetime(2026, 12, 24, 15, tzinfo=timezone.utc)) if r["kind"] == "affidavit"]
        self.assertEqual(len(rows), 2)
        page = compliance.view(state, D("2026-12-24"))["jobs"]
        self.assertEqual([len(j["waiver_clocks"]) for j in page], [2])
        self.assertTrue([t for t in compliance.reminder_items(state, D("2026-12-29"), {}) if "waiver dated Oct 10" in t["text"]])
        self.assertFalse([t for t in compliance.reminder_items(state, D("2026-12-29"), {}) if "waiver dated Oct 10" not in t["text"]])
        said(state, job, "retainage", settled="settled")
        compliance.set_job_liens(state, job["id"], {"affidavit": {"waiver": "typed:t1", "ended": True}}, "Pat", D("2026-12-24"))
        self.assertEqual(compliance.view(state, D("2026-12-24"))["jobs"], [])


class TypedWaivers(unittest.TestCase):
    def put(self, **body):
        compliance.set_job_liens(self.state, self.job["id"], body, "Pat", D("2026-12-24"))

    def test_a_page_opened_earlier_deletes_and_changes_nothing(self):
        self.state, self.job, _ = on_paper(answer="no")
        dates = lambda: starts(self.state, self.job, "typed")
        self.put(waiver_signed_on="2026-10-10", waiver_was="")
        self.put(waiver_signed_on="", last_furnished_on="2026-12-01")   # a page from before the box said what it showed
        self.assertEqual(dates(), ["2026-10-10"])
        self.put(last_furnished_on="2026-12-02")
        self.assertEqual(dates(), ["2026-10-10"])
        for stale in ({"waiver_signed_on": "2026-10-01", "waiver_was": ""}, {"waiver_signed_on": "", "waiver_was": "2026-10-01"}, {"waiver_signed_on": "2026-10-01"}):
            with self.assertRaises(domain.GateError) as e:
                self.put(**stale)
            self.assertIn("waiver_signed_on", e.exception.fields)
        self.put(waiver_signed_on="2026-10-09", waiver_was="2026-10-10", waiver_another=True)
        self.put(waiver_signed_on="2026-10-10", waiver_was="2026-10-10", last_furnished_on="2026-12-01")   # the box not touched: left as it is saved
        self.assertEqual(dates(), ["2026-10-09", "2026-10-10"])
        self.put(waiver_signed_on="2026-10-08", waiver_was="2026-10-09")
        self.assertEqual(dates(), ["2026-10-08", "2026-10-10"], "a date corrected from a page that is up to date")
        self.put(waiver_signed_on="", waiver_was="2026-10-08")
        self.assertEqual(dates(), ["2026-10-10"])


    def test_one_cleared_then_typed_again_leaves_the_others(self):
        self.state, self.job, _ = on_paper(answer="no")
        dates = lambda: starts(self.state, self.job, "typed")
        self.put(waiver_signed_on="2026-10-01", waiver_was="")
        self.put(waiver_signed_on="2026-10-02", waiver_was="2026-10-01")
        self.assertEqual(dates(), ["2026-10-02"], "an ordinary correction")
        self.put(waiver_signed_on="2026-12-05", waiver_was="2026-10-02", waiver_another=True)
        self.put(waiver_signed_on="", waiver_was="2026-12-05")
        self.assertEqual(dates(), ["2026-10-02"])
        self.put(waiver_signed_on="2026-12-07", waiver_was="")
        self.assertEqual(dates(), ["2026-10-02", "2026-12-07"])

    def test_one_whose_affidavit_was_undone_after_the_box_was_cleared_is_left(self):
        self.state, self.job, _ = on_paper(answer="no")
        self.put(waiver_signed_on="2026-10-01", waiver_was="")
        self.put(row=True, affidavit={"waiver": "typed:t1", "filed_on": "2026-12-02"})
        self.put(waiver_signed_on="", waiver_was="2026-10-01")
        self.put(row=True, affidavit={"waiver": "typed:t1", "undo": True})
        self.put(waiver_signed_on="2026-12-07", waiver_was="")
        self.assertEqual(starts(self.state, self.job, "typed"), ["2026-10-01", "2026-12-07"])

    def test_another_with_the_same_date_is_asked_about(self):
        self.state, self.job, _ = on_paper(answer="no")
        self.put(waiver_signed_on="2026-10-01", waiver_was="")
        for body in ({"waiver_signed_on": "2026-10-01", "waiver_was": "2026-10-01", "waiver_another": True},):
            with self.assertRaises(domain.GateError) as e:
                self.put(**body)
            self.assertTrue(e.exception.extra["waiver_same"])
            self.assertIn("Oct 1, 2026", str(e.exception))
            self.put(**body, waiver_same_ok=True)
        self.assertEqual(starts(self.state, self.job, "typed"), ["2026-10-01", "2026-10-01"])
        self.put(row=True, affidavit={"waiver": "typed:t1", "ended": True})
        self.put(row=True, affidavit={"waiver": "typed:t2", "ended": True})
        self.put(waiver_signed_on="2026-10-01", waiver_was="2026-10-01", waiver_another=True)   # none like it is out


class SaveDates(unittest.TestCase):
    """Save dates: only the boxes sent change, and one changed on both sides is refused."""
    ALL = {"state": "GA", "tier": "contractor", "owner": "public", "first_furnished_on": "2026-03-01", "last_furnished_on": "2026-11-01",
           "noc_filed_on": "2026-03-05", "contest_received_on": "2026-12-01"}

    def setUp(self):
        self.state, self.job, _ = on_paper(answer="no")
        self.put(**self.ALL)

    def put(self, **body):
        compliance.set_job_liens(self.state, self.job["id"], body, "Pat", D("2026-12-24"))

    def now(self):
        saved = compliance.job_liens(self.state, self.job, D("2026-12-24"))["saved"]
        return {k: saved.get(k, "") for k in self.ALL}

    def test_a_box_not_sent_stays_as_it_is_saved(self):
        for key, value in {**self.ALL, "first_furnished_on": "2026-02-01", "owner": "federal", "tier": "lower"}.items():
            before = self.now()
            self.put(**{key: value})
            self.assertEqual(self.now(), {**before, key: value})
        self.put(noc_filed_on="")
        self.assertEqual(self.now()["noc_filed_on"], "")
        self.put(owner="", tier="")
        self.assertEqual((self.now()["owner"], self.now()["tier"], self.now()["last_furnished_on"]), ("", "", "2026-11-01"))

    def test_the_first_and_last_day_are_checked_against_what_is_saved(self):
        for body, field in (({"first_furnished_on": "2026-11-02"}, "first_furnished_on"), ({"last_furnished_on": "2026-02-01"}, "last_furnished_on")):
            with self.assertRaises(domain.GateError) as e:
                self.put(**body)
            self.assertEqual(list(e.exception.fields), [field], "beside a box that was changed")

    def test_only_a_box_changed_on_both_sides_is_refused(self):
        self.put(contest_received_on="2026-12-02", was={"contest_received_on": "2026-12-01"})
        # From a page opened before that.
        self.put(noc_filed_on="2026-03-06", was={"noc_filed_on": "2026-03-05"}, seen=1)
        self.assertEqual((self.now()["contest_received_on"], self.now()["noc_filed_on"]), ("2026-12-02", "2026-03-06"))
        for key, value, was in (("contest_received_on", "2026-12-03", "2026-12-01"), ("contest_received_on", "", "2026-12-01"), ("owner", "private", ""), ("tier", "owner", "lower")):
            with self.assertRaises(domain.GateError) as e:
                self.put(**{key: value, "was": {key: was}})
            self.assertEqual(list(e.exception.fields), [key])
        self.put(contest_received_on="2026-12-02", was={"contest_received_on": "2026-12-01"})   # both typed the same
        self.put(contest_received_on="2026-12-01", was={"contest_received_on": "2026-12-01"})   # not changed there: left
        self.assertEqual(self.now()["contest_received_on"], "2026-12-02")

    def test_who_hired_you_answered_on_the_job_page_outlasts_another_save(self):
        self.state["compliance"]["liens"][self.job["id"]]["updated_at"] = "2026-06-01T10:00:00+00:00"
        jobowner.keep(self.job, hired="lower")   # as the job page's Georgia prompt pay saves it
        self.job["prompt_pay"]["updated_at"] = "2026-06-02T10:00:00+00:00"
        for body in ({"row": True, "mark": {"key": "lien_claim", "filed_on": "2026-12-01"}}, {"noc_filed_on": "2026-03-07"}):
            self.put(**body)
            self.assertEqual(jobowner.saved_hired(self.state, self.job)[0], "lower")


class DbeCheck(unittest.TestCase):
    def test_a_check_is_changed_and_undone(self):
        state = new_state()
        doc = compliance.add_doc(state, {"type": "dbe", "holder": "Us"}, "Pat")
        put = lambda **body: compliance.confirm_doc(state, doc["id"], body, "Pat", D("2026-12-24"))
        put(checked_on="2026-12-01")
        put(checked_on="2026-12-02")
        self.assertEqual((doc["checked_on"], compliance.needs_check(doc)), ("2026-12-02", False))
        with self.assertRaises(domain.GateError):
            put(checked_on="")
        self.assertEqual(doc["checked_on"], "2026-12-02")
        put(undo=True)
        self.assertEqual(([k for k in doc if k.startswith("checked")], compliance.needs_check(doc)), ([], True))
        self.assertIn("took back", state["audit"][-1]["detail"])
        with self.assertRaises(domain.GateError):
            put(undo=True)
        put(checked_on="2026-12-02")
        self.assertFalse(compliance.needs_check(doc))


class OneRow(unittest.TestCase):
    def test_a_row_changes_only_itself_whatever_the_page_was_showing(self):
        state, job, _ = on_paper(answer="no")
        put = lambda **body: compliance.set_job_liens(state, job["id"], body, "Pat", D("2026-12-24"))
        saved = lambda: state["compliance"]["liens"][job["id"]]
        put(state="GA", tier="contractor", owner="private", first_furnished_on="2026-03-01", last_furnished_on="2026-11-01", waiver_signed_on="2026-10-10", waiver_was="")
        before = copy.deepcopy(saved())
        put(row=True, mark={"key": "lien_claim", "filed_on": "2026-12-01"})
        put(row=True, mark={"key": "preliminary_notice", "skip": True})
        put(row=True, bond_step={"key": "copy", "on": True})
        self.assertEqual((saved()["done"], saved()["skipped"], saved()["bond"]), ({"lien_claim": "2026-12-01"}, ["preliminary_notice"], ["copy"]))
        put(row=True, affidavit={"waiver": "typed:t1", "filed_on": "2026-12-02"})
        self.assertEqual(saved()["waivers"][0]["filed"]["on"], "2026-12-02")
        for m in ("lien_claim", "preliminary_notice"):
            put(row=True, mark={"key": m, "undo": True})
        put(row=True, bond_step={"key": "copy", "on": False})
        put(row=True, affidavit={"waiver": "typed:t1", "undo": True})
        same = lambda s: {k: v for k, v in s.items() if k not in {"updated_at", "updated_by", "turn"}}
        self.assertEqual(same(saved()), same(before))
        import jobowner
        self.assertEqual((jobowner.saved_hired(state, job)[0], jobowner.saved_owner(state, job)[0] if hasattr(jobowner, "saved_owner") else "private"), ("contractor", "private"))


class Words(unittest.TestCase):
    def test_a_final_waiver_gives_up_lien_and_bond_rights_not_everything(self):
        note = waiver_form.forms_for_page()["states"]["GA"]["notes"][-1]
        self.assertIn("all your lien and payment bond rights on the job, retainage included", note)
        self.assertIn("under the contract is a question for a Georgia attorney", note)
        self.assertNotIn("everything", note)


class History:
    """A finished job, its $1,000 of retainage asked for, billed, paid, credited, and all else done to it. The list
    kept by hand: {app, start, file, live, asks: each sum asked for with it, and what had come in and been credited then}."""
    REFUSED = "refused"

    def __init__(self, seed, old=0):
        """old: after that many steps the job is as the version before saved it, and goes on from there."""
        self.r = random.Random(seed)
        self.old, self.box, self.n, self.mails = old, None, 0, {}   # box: the typed waiver in the box; mails: a request's email -> its waiver
        self.state, self.job = retainage_job()
        self.file = {waiver_item(self.job)["attachments"][0]["record_id"]}   # the waivers on the closeout documents
        self.out, self.log, self.day = [], [], D(domain.local_today()) - timedelta(days=70)
        self.rel = None          # the release pay app out or in draft: {id, amount, paid, n, carries, went}
        self.came = self.credit = 0
        next(i for i in self.job["invoices"] if i["sent_at"]).update(sent_at=f"{self.day - timedelta(days=9)}T15:00:00+00:00", sent_on=(self.day - timedelta(days=9)).isoformat())

    def live(self, app=None):
        return [w for w in self.out if w["live"] and (app is None or w["app"] == app)]

    def later(self):
        self.day = min(self.day + timedelta(days=self.r.randrange(0, 9)), D(domain.local_today()))
        return self.day

    def settle(self):
        """Payment in full of what the retainage's waivers were given for ends them; nothing else here does."""
        for w in self.live("retainage"):
            if self.covered(w, self.came, self.credit):
                w["live"] = False
                w["paid"] = True

    def covered(self, w, came, credit):
        return came > w["asks"][0][1] and all(came - a + credit - b >= asked for asked, a, b in w["asks"])

    def step(self):
        does = (["send_release"] * 8 if self.rel and not self.rel["went"] else ["part_release", "part_release", "short_pay", "short_pay", "pay_release", "revise", "void_release"] * 4 if self.rel else []) + ["ask", "ask", "pay_all", "pay_all", "resend", "resend", "more_work", "more_work", "more_work", "retype", "retype", "clear_typed"] + ["ask"] * 3 + ["draft_release", "send_release"] * 4 + ["revise", "short_pay", "take_off", "detach", "attach", "attach", "rename", "revise", "void_release", "delete_draft", "remake_draft",
                "pay_release", "part_release", "pay_all", "pay_part", "take_off", "give_credit", "short_pay", "answer", "answer", "finish", "reopen", "leave", "delete", "owner", "client", "hired",
                "typed", "other_dates", "affidavit"]
        if self.job.get("closed"):
            does += ["reopen"] * 8
        elif not domain.job_money(self.job)["retainage_open_cents"]:
            does += ["finish"] * 8
        what = self.r.choice(does)
        keep = lambda: (self.out, self.day, self.rel, self.came, self.credit, self.file, self.box, self.mails)
        before, mine = json.dumps(self.state), copy.deepcopy(keep())
        try:
            got = getattr(self, what)()
        except domain.GateError as exc:   # as the server does: a refusal saves nothing
            self.state = json.loads(before)
            self.job = self.state["jobs"][0]
            self.out, self.day, self.rel, self.came, self.credit, self.file, self.box, self.mails = mine
            got = f"{self.REFUSED}: {exc}"
        self.log.append((what, got))
        self.settle()
        self.n += 1
        if self.n == self.old:
            older(self.state)
            self.log.append(("older", ""))

    def ask(self):
        self.job["retainage_asked_cents"] = 0
        asked = domain.job_money(self.job)["retainage_open_cents"]
        ask(self.state, self.job, self.later().isoformat())
        mail = self.state["email_log"][-1]["id"]
        for w in self.live("retainage"):
            if self.file <= w["file"]:
                w["asks"].append((asked, self.came, self.credit))
                self.mails[mail] = w
                self.note(mail, w, w["asks"][-1], self.file)
                return "the same paper again"
        again = [w for w in self.out if w["app"] == "retainage" and self.file <= w["file"]]
        self.mails[mail] = self.request(mail, set(self.file), [(asked, self.came, self.credit)])
        self.note(mail, self.mails[mail], self.mails[mail]["asks"][0], self.file)
        return "the same paper after it was paid or ended" if again else "new"

    def request(self, mail, file, asks):
        self.out.append({"app": "retainage", "id": f"e:{mail}", "start": self.day, "file": file, "live": True, "asks": asks})
        return self.out[-1]

    def resend(self):
        """One request sent again, to someone else: nothing new, unless its waiver had been given back."""
        mail = self.r.choice([e for e in self.state["email_log"] if e["id"] in self.mails] or [None])
        if not mail:
            raise domain.GateError("none")
        self.state["email_log"].append({**copy.deepcopy(mail), "id": f"eml-again{self.n}", "at": domain.utcnow(), "day": self.later().isoformat(), "resend_of": mail["id"]})
        first, again = self.mails[mail["id"]], f"eml-again{self.n}"
        self.mails[again] = first
        asked = next(a for i, a in first["by"] if i == mail["id"])
        if not first.get("answered"):
            self.note(again, first, asked, first["went"][mail["id"]])
            return "nothing new"
        # The one it carried had come back: the client has it again, on a request still out or as a new one.
        held = next((w for w in self.out if w["app"] == "retainage" and not w.get("answered") and first["went"][mail["id"]] <= w["file"] and not self.covered(w, *asked[1:])), None)
        self.mails[again] = held or self.request(again, set(first["went"][mail["id"]]), [asked])
        self.note(again, self.mails[again], asked, first["went"][mail["id"]])
        return "with the client again"

    def note(self, mail, w, asked, file):
        w.setdefault("by", []).append((mail, asked))
        w.setdefault("went", {})[mail] = set(file)

    def more_work(self):
        """A change order after the work was done, billed and paid: retainage is held for it, to be asked for."""
        if self.rel or domain.job_money(self.job)["retainage_open_cents"] > 100_000:
            raise domain.GateError("not now")
        signed_co(self.state, self.job, 300_000)
        domain.draft_invoice(self.state, self.job["id"], "Owner")
        inv = next(i for i in reversed(self.job["invoices"]) if i["status"] in domain.DRAFT_STATUSES)
        submit(self.state, self.job, inv)
        domain.match_payment(self.state, self.job["id"], inv["amount_cents"], f"co{self.n}", invoice_id=inv["id"])

    def detach(self):
        domain.detach_packet_item(self.state, self.job["id"], waiver_item(self.job)["id"], "Owner")
        self.file = set()

    def attach(self):
        self.file |= {attach(self.state, self.job, f"Waiver {len(self.log)}")["id"]}

    def rename(self):
        rec = self.r.choice([r for r in self.job["records"] if r["kind"] == "waiver"] or [{}])
        if rec:
            domain.edit_record(self.state, self.job["id"], rec["id"], "Not that", "photo", "Owner")

    def draft_release(self):
        inv = release(self.state, self.job, self.r.choice([None, 30_000]), send=False)
        self.rel = {"id": inv["id"], "amount": inv["amount_cents"], "paid": 0, "went": False, "file": set(self.file)}

    def release_inv(self):
        if not self.rel:
            raise domain.GateError("none")
        return next(i for i in self.job["invoices"] if i["id"] == self.rel["id"])

    def send_release(self):
        inv = self.release_inv()
        submit(self.state, self.job, inv, self.later().isoformat())
        self.rel["went"] = True
        carries = self.rel["file"]
        if carries and not [w for w in self.live(inv["id"]) if carries <= w["file"]]:
            # The same paper may have gone with a request: then never a later day than that. Even one given back
            # in this same second (without `old` every step is in one): which came first isn't known.
            first = [w["start"] for w in self.out if w["app"] == "retainage" and w["file"] & carries and not (self.old and w.get("answered"))]
            self.out.append({"app": inv["id"], "start": min([self.day, *first]), "file": set(carries), "live": True})

    def revise(self):
        domain.revise_sent_pay_app(self.state, self.job["id"], self.release_inv()["id"], "Wrong", "Pat")

    def void_release(self):
        domain.void_sent_pay_app(self.state, self.job["id"], self.release_inv()["id"], "Wrong", "Pat")
        self.rel = None

    def delete_draft(self):
        domain.void_draft(self.state, self.job["id"], "Pat")
        self.rel = None

    def remake_draft(self):
        domain.edit_job(self.state, self.job["id"], {"retainage_pct": self.r.choice([5, 10])}, "Pat")

    def in_(self, cents):
        self.rel["paid"] += cents
        self.came += cents
        if self.rel["paid"] >= self.rel["amount"]:
            for w in self.live(self.rel["id"]):
                w["live"] = False
            self.rel = None

    def pay_release(self):
        cents = self.rel["amount"] - self.rel["paid"] if self.rel else 1
        domain.match_payment(self.state, self.job["id"], cents, f"r{len(self.log)}", invoice_id=self.release_inv()["id"])
        self.in_(cents)

    def part_release(self):
        domain.match_payment(self.state, self.job["id"], 100, f"p{len(self.log)}", invoice_id=self.release_inv()["id"])
        self.in_(100)

    def pay_all(self):
        cents = domain.job_money(self.job)["retainage_open_cents"]
        domain.record_retainage_payment(self.state, self.job["id"], cents, f"a{len(self.log)}")
        self.came += cents

    def pay_part(self):
        domain.record_retainage_payment(self.state, self.job["id"], 1_000, f"b{len(self.log)}")
        self.came += 1_000

    def take_off(self):
        """A payment taken off: what it had paid is out again."""
        rows = self.job.get("retainage_payments") or []
        if not rows:
            raise domain.GateError("none")
        cents = rows[-1]["amount_cents"]
        domain.take_off_retainage(self.state, self.job["id"], rows[-1]["id"], "Bounced", "Pat")
        self.came -= cents
        for w in self.out:
            if w.pop("paid", None):
                w["live"] = True

    def give_credit(self):
        signed_co(self.state, self.job, -10_000)
        before = sum(c["cents"] for c in self.job.get("retainage_credits") or [])
        domain.apply_credit_to_retainage(self.state, self.job["id"], "Agreed", "Pat")
        self.credit += sum(c["cents"] for c in self.job["retainage_credits"]) - before

    def short_pay(self):
        inv = self.release_inv()
        domain.settle_short_pay(self.state, self.job["id"], inv["id"], "Backcharge")
        self.credit += self.rel["amount"] - self.rel["paid"]
        for w in self.live(inv["id"]):
            w["live"] = False
        self.rel = None

    def answer(self):
        v = domain.job_view(self.state, self.job)
        listed = [w["id"] for w in v["retainage_waiver_list"] if w["live"]]
        assert sorted(listed) == sorted(w["id"] for w in self.live("retainage")), "the page lists each one out"
        if not listed:
            return "none"
        w = self.r.choice(self.live("retainage"))
        said(self.state, self.job, "retainage", domain.local_today(), id=w["id"], settled=self.r.choice(["returned", "settled"]))
        w["live"], w["answered"] = False, True
        return sorted(w["file"])

    def finish(self):
        for w in [self.job, *(self.job.get("retainage_waivers") or []), *self.job["invoices"]]:
            if w.get("waiver_due"):
                w["waiver_due"] = False
        domain.close_job(self.state, self.job["id"], "Owner", "x")

    def reopen(self):
        domain.reopen_job(self.state, self.job["id"], "More work", "Owner")

    def leave(self):
        if not self.live():
            raise domain.GateError("nothing out")
        try:
            domain.edit_job(self.state, self.job["id"], NY, "Pat")
        except domain.GateError as exc:
            assert self.job.get("closed") or exc.extra.get("waivers_stop"), exc
            raise
        raise AssertionError("left Georgia without a word")

    def delete(self):
        domain.delete_job(self.state, self.job["id"], "Pat")
        raise AssertionError("deleted")

    def owner(self):
        jobowner.keep(self.job, owner=self.r.choice(["private", "public", "federal"]))

    def client(self):
        domain.update_payer(self.state, self.job["payer_id"], {"name": f"Client {len(self.log)}"}, "Pat")
        domain._payer(self.state, self.job["payer_id"])["client_type"] = self.r.choice(["gc", "public", "owner"])

    def hired(self):
        self.liens(tier=self.r.choice(["owner", "contractor", "lower", ""]), owner=self.r.choice(["public", "private", ""]))

    def liens(self, **body):
        compliance.set_job_liens(self.state, self.job["id"], body, "Pat", D(domain.local_today()))

    def typed(self):
        on = self.later()
        self.liens(waiver_signed_on=on.isoformat(), waiver_was="", waiver_another=True, waiver_same_ok=True)
        self.new_typed(on)

    def new_typed(self, on):
        self.box = {"app": "typed", "start": on, "file": None, "live": True, "id": f"t{1 + max([int(w['id'][1:]) for w in self.out if w['app'] == 'typed'] or [0])}"}
        self.out.append(self.box)

    def put_box(self, on):
        self.liens(waiver_signed_on=on, waiver_was=self.box["start"].isoformat() if self.box else "", waiver_same_ok=True)
        return self.box if self.box and not self.box.get("done") else None

    def retype(self):
        """Another date in the box, with nothing said: it corrects the waiver the box was showing, and no other."""
        on = self.later()
        if self.box and self.box["start"] == on:
            return "the same"
        mine = self.put_box(on.isoformat())
        if not mine:
            self.new_typed(on)
            return "new"
        mine["start"] = on
        return "corrected"

    def clear_typed(self):
        mine = self.put_box("")
        if mine:
            self.out.remove(mine)
        self.box = None

    def other_dates(self):
        self.liens(last_furnished_on="2026-12-01", waiver_signed_on="")   # a page opened before any was typed

    def affidavit(self):
        clocks = [c for c in domain.ga_waiver_clocks(self.state, self.job) if not c["filed_on"]]
        if clocks:
            ref = self.r.choice(clocks)["ref"]
            self.liens(affidavit={"waiver": ref, "skip": True})
            for w in self.live("typed"):
                if ref == f"typed:{w['id']}":
                    w["done"] = True

    def check(self, case, seed):
        self.state = json.loads(json.dumps(self.state))
        self.job = self.state["jobs"][0]
        says = f"seed {seed}: {self.log}"
        got = sorted((c["ref"].split(":")[0], c["sent_on"].isoformat()) for c in domain.ga_waiver_clocks(self.state, self.job))
        case.assertEqual(got, sorted((w["app"], w["start"].isoformat()) for w in self.live()), says)
        case.assertEqual(domain.job_view(self.state, self.job)["retainage_waiver_out"], bool(self.live("retainage")), says)
        if self.live():
            case.assertEqual(sum(len(j["waiver_clocks"]) for j in compliance.view(self.state, D(domain.local_today()))["jobs"]), len(self.live()), says)


class RandomHistories(unittest.TestCase):
    def test_a_waiver_out_before_an_action_is_out_after_it_unless_it_ended(self):
        self.run_them(80, lambda now: {"return_value": now})

    def test_the_same_from_data_the_version_before_saved(self):
        self.run_them(80, lambda now: {"side_effect": ticking(now)}, old=True)

    def run_them(self, seeds, clock, old=False):
        did = set()
        for seed in range(seeds):
            now = domain.utcnow()
            with mock.patch.object(domain, "utcnow", **clock(now)):
                h = History(seed, 2 + seed % 14 if old else 0)
                for _ in range(25):
                    h.step()
                    h.check(self, seed)
            did |= {what for what, got in h.log if not str(got).startswith(h.REFUSED)}
        self.assertFalse({"ask", "detach", "attach", "send_release", "revise", "void_release", "remake_draft", "pay_release", "pay_all", "take_off", "give_credit", "short_pay",
                          "answer", "finish", "reopen", "owner", "client", "typed", "other_dates", "resend", "more_work", "retype", "clear_typed"} - did, "each was done at least once")


class OverTheServer(ServerCase):
    def test_leaving_georgia_and_deleting_ask_first_and_what_went_is_saved(self):
        import server
        cookie, out = self.signup("stay@pine.example")
        cid = out["user"]["company_id"]
        state, job = retainage_job()
        ask(state, job, "2026-10-13")
        kept = server.load_company(cid)
        kept.update({k: state.get(k, []) for k in ("jobs", "payers", "files", "email_log")})
        server.save_company(cid, kept)
        path = f"/api/jobs/{job['id']}"
        body = {"street": "12 Main St", "city": "Rochester", "state": "NY", "zip": "14604"}
        res, out = self.request("POST", f"{path}/edit", body, cookie=cookie)
        self.assertEqual((res.status, out.get("waivers_stop")), (409, True), out)
        res, out = self.request("POST", f"/api/compliance/liens/{job['id']}", {"state": "NY"}, cookie=cookie)
        self.assertEqual((res.status, out.get("waivers_stop")), (409, True), out)
        res, out = self.request("POST", f"{path}/detach/{waiver_item(job)['id']}", {}, cookie=cookie)
        self.assertEqual(res.status, 200, out)
        now = server.load_company(cid)
        self.assertEqual(starts(now, now["jobs"][0]), ["2026-10-13"])
        res, out = self.request("POST", f"{path}/edit", {**body, "waivers_stop_ok": True}, cookie=cookie)
        self.assertEqual(res.status, 200, out)
        now = server.load_company(cid)
        self.assertEqual(starts(now, now["jobs"][0]), [])


if __name__ == "__main__":
    unittest.main()
