"""Take off a payment recorded by mistake (domain/takeoff.py; Yusuf, Dec 24): what goes back, what
is refused and the way out, QuickBooks left alone and not put straight back, and the property that
matters: a history with a payment taken off reads exactly as the same history without it.
Fixed seeds; TAKE_OFF_RUNS=5000 runs far more."""

import copy
import json
import os
import random
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import approve_help  # noqa: F401  every pay app is signed before it goes
import calendar_feed
import exports
import financials
import job_archive
import metrics
import payapp_pdf
import payer_page
import qbo
import qbo_csv
import qbo_sync
import server
from domain import paydate, profiles
from test_money import new_job, new_state, send_open
from waiver_help import signed_waiver

RUNS = int(os.environ.get("TAKE_OFF_RUNS", "1000"))


def off(state, job, payment=None, reason="The check bounced", actor="Sam"):
    payment = payment or job["payments"][-1]
    return domain.take_off_payment(state, job["id"], payment["id"], reason, actor)


class Clock:
    """Every stamp a second after the last, or at the moment a step says, so two runs of one history agree."""
    def __init__(self):
        self.at = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.at += timedelta(seconds=1)
        return self.at.isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patch = mock.patch.object(domain, "utcnow", self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.state = new_state()
        self.job = new_job(self.state, contract=1_000_000, retainage=10)
        self.id = self.job["id"]
        self.inv = self.bill(400_000)   # $3,600.00 and $400.00 held

    def bill(self, done):
        domain.record_progress(self.state, self.id, done)
        send_open(self.state, self.job)
        return self.job["invoices"][-1]

    def pay(self, cents, ref="CHK 1", inv=None, **kw):
        domain.match_payment(self.state, self.id, cents, ref, "Ana", invoice_id=(inv or self.inv)["id"], **kw)
        return self.job["payments"][-1]

    def refused(self, *words, payment=None, run=None):
        before = copy.deepcopy(self.state)
        with self.assertRaises(domain.GateError) as said:
            (run or (lambda: off(self.state, self.job, payment)))()
        self.assertEqual(self.state, before, "a refusal changes nothing")
        for w in words:
            self.assertIn(w, str(said.exception))
        return str(said.exception)


class PutsBackTests(Base):
    def test_a_paid_pay_app_opens_again_and_nothing_counts_the_money(self):
        sent = copy.deepcopy(self.inv)
        before = domain.job_money(self.job)
        status = self.job["external_status"]
        self.pay(360_000)
        self.assertEqual((self.inv["status"], self.inv["waiver_due"]), ("paid", True))
        off(self.state, self.job)
        self.assertEqual(self.inv, sent)
        self.assertEqual(domain.job_money(self.job), before)
        self.assertEqual((self.job["external_status"], self.job["waiver_due"], self.job["waiver_sent"]), (status, False, False))
        self.assertNotIn("waiver", [r["kind"] for r in domain.today_rows(self.state)])

    def test_it_stays_marked_with_who_when_and_why_and_the_trail_only_grows(self):
        self.pay(360_000)
        trail = copy.deepcopy(self.state["audit"])
        off(self.state, self.job)
        gone = self.job["payments_taken_off"][0]
        self.assertEqual((gone["amount_cents"], gone["reference"], gone["number"], gone["taken_off_by"], gone["taken_off_reason"]),
                         (360_000, "CHK 1", self.inv["number"], "Sam", "The check bounced"))
        self.assertTrue(gone["taken_off_at"])
        self.assertEqual(self.state["audit"][:len(trail)], trail)
        self.assertEqual(self.state["audit"][-1]["action"], "payment_taken_off")
        self.assertTrue(domain.check_audit(self.state)["ok"])

    def test_one_of_two_part_payments(self):
        first = self.pay(100_000, "A")
        self.pay(260_000, "B")
        off(self.state, self.job, first)
        self.assertEqual((self.inv["status"], domain.waiver_cents(self.job, self.inv), self.inv["waiver_due"]), ("partial", 260_000, True))
        self.assertEqual(self.job["external_status"], domain.PARTIAL_WAIVER_STATUS)

    def test_after_the_part_payments_waiver_went_the_rest_still_comes_off(self):
        self.pay(100_000, "A")
        signed_waiver(self.state, self.id, "unconditional_progress")
        domain.send_waiver(self.state, self.id, "Sam", invoice_id=self.inv["id"])
        kept = copy.deepcopy({k: v for k, v in self.inv.items() if "waiver" in k})
        self.pay(260_000, "B")
        off(self.state, self.job)
        self.assertEqual({k: v for k, v in self.inv.items() if "waiver" in k}, kept)
        self.assertEqual((self.inv["status"], self.job["waiver_sent"]), ("partial", True))
        self.refused("unconditional lien waiver for this money went to", "job records")

    def test_a_short_pay_accepted_on_top_of_it_is_undone(self):
        self.pay(300_000)
        domain.settle_short_pay(self.state, self.id, self.inv["id"], "Backcharge", "Sam")
        said = domain.take_off_preview(self.state, self.id, self.job["payments"][0]["id"])["changes"]
        self.assertTrue(any("$600.00 short pay accepted on it is undone" in s for s in said), said)
        off(self.state, self.job)
        self.assertEqual(self.inv["status"], "sent")
        self.assertFalse([k for k in self.inv if k.startswith("short_pay")])

    def test_late_money_after_a_short_pay_leaves_the_short_pay(self):
        self.pay(300_000, "A")
        domain.settle_short_pay(self.state, self.id, self.inv["id"], "Backcharge", "Sam")
        self.pay(60_000, "late")
        off(self.state, self.job)
        self.assertEqual((self.inv["status"], self.inv["short_pay_cents"]), ("paid", 60_000))

    def test_an_approved_pay_app_is_approved_again(self):
        payer_page.approve(self.state, self.job, self.inv, "Dana", (datetime.now(timezone.utc) + timedelta(days=20)).date().isoformat(), domain.utcnow())
        self.pay(360_000)
        off(self.state, self.job)
        self.assertEqual(self.inv["status"], "approved")
        self.assertIn("Approved by Dana", self.job["external_status"])

    def test_the_reference_is_free_and_ids_are_never_used_twice(self):
        self.pay(100_000, "A")
        off(self.state, self.job)
        again = self.pay(200_000, "A")
        self.assertNotEqual(again["id"], self.job["payments_taken_off"][0]["id"])
        self.assertNotIn("again_at", self.job["payments_taken_off"][0], "another amount is another payment")

    def test_a_reason_is_required(self):
        self.pay(100_000)
        with self.assertRaises(domain.GateError) as said:
            off(self.state, self.job, reason="  ")
        self.assertIn("reason", said.exception.fields)

    def test_a_signed_waiver_waiting_for_this_money_is_asked_about(self):
        self.pay(100_000)
        rec = signed_waiver(self.state, self.id, "unconditional_progress")
        rec.update(invoice_id=self.inv["id"], added_at=domain.utcnow())
        off(self.state, self.job)
        self.assertTrue(rec["waiver_needs_tie"] and "invoice_id" not in rec)

    def test_the_preview_says_it_and_changes_nothing(self):
        self.pay(360_000)
        before = copy.deepcopy(self.state)
        said = domain.take_off_preview(self.state, self.id, self.job["payments"][0]["id"])["changes"]
        self.assertEqual(self.state, before)
        self.assertIn(f"{self.inv['number']} goes back to Sent, with $3,600.00 still owed. Follow-ups on it go by that again.", said)
        self.assertIn("Its lien waiver is no longer due.", said)

    def test_every_sum_leaves_it_out(self):
        clean = snapshot(self.state)
        self.pay(360_000)
        self.assertNotEqual(snapshot(self.state), clean)
        off(self.state, self.job)
        self.assertEqual(snapshot(self.state), clean)
        self.assertNotIn("CHK 1", json.dumps(exports.payments_rows(self.state)))


class RetainageTests(Base):
    def hold(self, cents=40_000):
        domain.record_retainage_payment(self.state, self.id, cents, "RET 1", "Ana")
        return self.job["retainage_payments"][-1]

    def off(self, p):
        return domain.take_off_retainage(self.state, self.id, p["id"], "Typed on the wrong job", "Sam")

    def test_it_is_held_again_and_its_waiver_is_not_due(self):
        clean = snapshot(self.state)
        p = self.hold()
        self.assertEqual(domain.job_money(self.job)["retainage_open_cents"], 0)
        self.off(p)
        self.assertEqual(snapshot(self.state), clean)
        self.assertEqual((self.job["retainage_payments"], self.job["retainage_waivers"]), ([], []))
        self.assertEqual(self.job["retainage_taken_off"][0]["taken_off_reason"], "Typed on the wrong job")
        self.assertEqual(self.state["audit"][-1]["action"], "retainage_taken_off")

    def test_the_monthly_email_and_the_jobs_file_leave_it_out(self):
        said = lambda: metrics.month_summary(self.state, 2026, 11)[1] + job_archive.summary_text(self.state, self.job)
        p = self.hold()
        self.assertIn("Retainage received: $400.00.", said())
        self.assertIn("RET 1", said())
        self.off(p)
        self.assertNotIn("Retainage received", said())
        self.assertNotIn("RET 1", said())

    def test_two_the_same_take_off_the_one_meant(self):
        a, b = self.hold(10_000), self.hold(10_000)
        self.off(a)
        self.assertEqual([p["id"] for p in self.job["retainage_payments"]], [b["id"]])
        self.assertEqual([r["id"] for r in self.job["retainage_waivers"]], [b["release_id"]])
        self.assertNotIn(self.hold(5_000)["release_id"], {a["release_id"], b["release_id"]})

    def test_one_recorded_before_they_had_ids(self):
        p = self.hold()
        p.pop("id"), p.pop("release_id")
        shown = domain.job_view(self.state, self.job)["retainage_payments"][0]["id"]
        domain.take_off_retainage(self.state, self.id, shown, "Typo", "Sam")
        self.assertEqual(self.job["retainage_waivers"], [])

    def test_refused_once_its_waiver_went_or_a_later_pay_app(self):
        p = self.hold(10_000)
        signed_waiver(self.state, self.id, "unconditional_progress")
        domain.send_waiver(self.state, self.id, "Sam", release_id=p["release_id"])
        self.refused("lien waiver for this retainage went to", run=lambda: self.off(p))
        q = self.hold(10_000)
        self.bill(600_000)
        self.refused("went out after this payment", "Revise or pull back", run=lambda: self.off(q))


class RefusedTests(Base):
    def test_a_later_pay_app_told_the_client_and_pulling_it_back_is_the_way_out(self):
        self.pay(360_000)
        later = self.bill(700_000)
        self.refused(later["number"], "Revise or pull back")
        domain.revise_sent_pay_app(self.state, self.id, later["id"], "Payment was wrong", "Sam")
        off(self.state, self.job)
        self.assertEqual(self.inv["status"], "sent")

    def test_a_payment_recorded_after_the_later_pay_app_went_comes_off(self):
        self.bill(700_000)
        self.pay(360_000)
        off(self.state, self.job)
        self.assertEqual(self.inv["status"], "sent")

    def test_a_waiver_handed_over_outside_duracash(self):
        self.pay(360_000)
        domain.waiver_not_needed(self.state, self.id, "Handed to the owner on site", invoice_id=self.inv["id"], actor="Sam")
        self.refused("Handed to the owner on site", "may hold a signed one")

    def test_a_client_that_takes_no_waivers_blocks_nothing(self):
        self.state["payers"][0]["waiver_not_needed"] = {"reason": "They use their own", "by": "Sam", "at": "2026-01-01"}
        sent = copy.deepcopy(self.inv)
        self.pay(360_000)
        off(self.state, self.job)
        self.assertEqual(self.inv, sent)

    def test_a_finished_job_and_a_payment_from_before_duracash(self):
        p = self.pay(360_000)
        self.job["closed"] = True
        self.refused("is finished", "Add more work")
        self.job["closed"] = False
        p["imported"] = True
        self.refused("Earlier pay apps")

    def test_the_jobs_final_waiver_went_out(self):
        self.pay(360_000)
        self.job["records"].append({"id": "rec-f", "kind": "waiver", "label": "Final", "sent_as_final": True})
        self.job["waiver_sent_at"] = domain.utcnow()
        self.refused("final lien waiver", "every payment is in")

    def test_a_refund_that_counts_on_it(self):
        domain.mark_done(self.state, self.id, unpaid_reason="Ready")
        send_open(self.state, self.job)
        last = self.job["invoices"][-1]
        self.pay(360_000)
        self.pay(last["amount_cents"], "B", last)
        co = domain.add_change_order(self.state, self.id, "Credit", -200_000, "Less tile")["change_orders"][-1]
        co["status"], co["approved_at"] = "approved", domain.utcnow()
        domain.settle_overbilling(self.state, self.id, "Refund check 1044", "Sam")
        self.refused("recorded as refunded or credited")


class PermissionTests(Base):
    def test_the_same_permission_as_recording(self):
        for action in ("payment-take-off", "payment-record-again"):
            self.assertEqual(profiles.JOB_ACTION_PERMS[action], profiles.JOB_ACTION_PERMS["match-payment"])

    def test_the_route_checks_then_takes_it_off(self):
        self.pay(360_000)
        body = {"payment_id": self.job["payments"][0]["id"], "check_only": True}
        ctx = server.Ctx(user={}, body=body, company_id="co-test", actor="Sam")
        page = mock.Mock(**{"_viewer_today.return_value": datetime(2026, 12, 24).date()})   # the person's own day
        run = lambda: server.JOB_ACTIONS["payment-take-off"][1](page, self.state, self.id, None, ctx)
        run()
        self.assertTrue(ctx.reply["take_off"]["changes"])
        self.assertEqual(len(self.job["payments"]), 1)
        body.pop("check_only")
        self.assertRaises(domain.GateError, run)
        body["reason"] = "Typo"
        run()
        self.assertEqual(self.job["payments"], [])


class QuickBooksTests(Base):
    def setUp(self):
        Base.setUp(self)
        self.inv["qbo"] = {"invoice_id": "901", "doc_number": self.inv["number"]}

    def paid(self, cents=360_000, pid="77", ref="2207", day="2026-11-02"):
        return {"Id": pid, "TxnDate": day, "TotalAmt": cents / 100, "PaymentRefNum": ref, "CustomerRef": {"name": self.state["payers"][0]["name"]},
                "Line": [{"Amount": cents / 100, "LinkedTxn": [{"TxnId": "901", "TxnType": "Invoice"}]}]}

    def sync(self, *payments):
        return qbo_sync.apply_payments(self.state, list(payments), "QuickBooks")

    def test_the_sync_leaves_it_off_every_day_until_a_person_records_it_again(self):
        self.assertEqual(len(self.sync(self.paid())["recorded"]), 1)
        off(self.state, self.job)
        for _day in range(3):
            report = self.sync(self.paid())
            self.assertEqual((report["recorded"], report["problems"], len(report["taken_off"])), ([], [], 1))
        gone = self.job["payments_taken_off"][0]
        self.assertEqual((gone["qbo_seen"]["cents"], self.job["payments"]), (360_000, []))
        domain.record_payment_again(self.state, self.id, gone["id"], "Sam")
        self.assertEqual((self.inv["status"], self.job["payments"][0]["qbo_payment_id"]), ("paid", "77"))
        self.assertTrue(gone["again_at"])
        self.assertEqual(self.sync(self.paid())["taken_off"], [])
        with self.assertRaises(domain.GateError):
            domain.record_payment_again(self.state, self.id, gone["id"], "Sam")
        self.assertEqual(len(self.job["payments"]), 1)

    def test_recorded_again_as_quickbooks_shows_it_now(self):
        self.sync(self.paid())
        off(self.state, self.job)
        self.sync(self.paid(100_000))
        domain.record_payment_again(self.state, self.id, self.job["payments_taken_off"][0]["id"], "Sam")
        self.assertEqual(self.job["payments"][0]["amount_cents"], 100_000)

    def test_one_keyed_in_here_is_known_when_quickbooks_shows_it(self):
        self.pay(360_000, "CHK 2207", received_on="2026-11-02")
        off(self.state, self.job)
        self.assertEqual((self.sync(self.paid())["recorded"], self.job["payments"]), ([], []))
        self.assertEqual(self.job["payments_taken_off"][0]["qbo_payment_id"], "77")

    def test_another_quickbooks_payment_is_recorded(self):
        self.sync(self.paid())
        off(self.state, self.job)
        self.assertEqual(len(self.sync(self.paid(), self.paid(pid="78", ref="2208"))["recorded"]), 1)

    def test_the_import_never_ticks_it(self):
        self.sync(self.paid())
        off(self.state, self.job)
        for rows in (qbo.payment_rows([self.paid()], []), [{"line": 2, "date": "2026-11-02", "ref": "2207", "customer": self.state["payers"][0]["name"], "amount_cents": 360_000, "memo": ""}]):
            row = qbo.propose(self.state, rows)[0]
            self.assertEqual((row["status"], row["invoice_id"]), ("no match", None))
            self.assertIn("Sam took this payment off", row["reason"])
            self.assertTrue(row["candidates"])

    def test_one_record_pays_two_pay_apps_and_one_part_comes_off(self):
        second = self.bill(700_000)
        second["qbo"] = {"invoice_id": "902"}
        p = self.paid(100_000)
        p["TotalAmt"] = 1500.0
        p["Line"].append({"Amount": 500.0, "LinkedTxn": [{"TxnId": "902", "TxnType": "Invoice"}]})
        self.assertEqual(len(self.sync(p)["recorded"]), 2)
        off(self.state, self.job, self.job["payments"][0])
        self.assertEqual(self.sync(p)["recorded"], [])
        domain.record_payment_again(self.state, self.id, self.job["payments_taken_off"][0]["id"], "Sam")
        self.assertEqual(sorted(x["amount_cents"] for x in self.job["payments"]), [50_000, 100_000])

    # ----- the review of Dec 24 -----

    def split(self, first=100_000, second=50_000, pid="77", ref="2207"):
        """One QuickBooks payment over two pay apps."""
        if len(self.job["invoices"]) < 2:
            self.bill(700_000)["qbo"] = {"invoice_id": "902"}
        p = self.paid(first, pid, ref)
        p["TotalAmt"] = (first + second) / 100
        p["Line"].append({"Amount": second / 100, "LinkedTxn": [{"TxnId": "902", "TxnType": "Invoice"}]})
        return p

    def again(self, gone):
        return domain.record_payment_again(self.state, self.id, gone["id"], "Sam")

    def test_both_parts_off_and_one_recorded_again_leaves_the_other_standing(self):
        for second in (50_000, 100_000):   # and two parts of one amount
            with self.subTest(second=second):
                self.setUp()
                p = self.split(second=second)
                self.sync(p)
                off(self.state, self.job), off(self.state, self.job)
                one, two = self.job["payments_taken_off"]
                self.again(one)
                self.assertEqual((bool(one.get("again_at")), bool(two.get("again_at"))), (True, False))
                self.assertEqual([x["number"] for x in self.sync(p)["taken_off"]], [two["number"]])
                self.again(two)
                self.assertEqual(sorted(x["amount_cents"] for x in self.job["payments"]), sorted([100_000, second]))
                self.assertEqual([self.sync(p)[k] for k in ("recorded", "taken_off", "problems")], [[], [], []])

    def test_one_part_off_and_the_other_synced_later_is_still_off(self):
        p = self.split()
        first = {**p, "Line": p["Line"][:1]}
        self.sync(first)
        off(self.state, self.job)
        report = self.sync(p)
        self.assertEqual(([x["amount_cents"] for x in report["recorded"]], [x["amount_cents"] for x in report["taken_off"]]), ([50_000], [100_000]))
        self.assertFalse(self.job["payments_taken_off"][0].get("again_at"))

    def test_a_bounced_check_is_not_taken_for_the_one_that_replaced_it(self):
        bounced, new = self.paid(100_000), self.paid(100_000, pid="78", ref="2300", day="2026-11-04")
        for typed in ("", "cash", "CHK 2300", None):
            for syncs in ([[bounced], [bounced, new]], [[bounced, new]], [[new, bounced]]):
                with self.subTest(typed=typed, syncs=[[p["Id"] for p in s] for s in syncs]):
                    self.setUp()
                    self.sync(bounced)
                    off(self.state, self.job)
                    if typed is not None:
                        self.pay(100_000, typed, received_on="2026-11-04")
                    for payments in syncs:
                        report = self.sync(*payments)
                        self.assertEqual([x["reference"] for x in report["taken_off"]], ["2207"])
                    self.assertEqual([(p["amount_cents"], p["qbo_payment_id"]) for p in self.job["payments"]], [(100_000, "78")])

    def test_a_bounced_check_typed_in_by_hand_and_replaced_by_hand(self):
        for order in ((0, 1), (1, 0)):
            with self.subTest(order=order):
                self.setUp()
                self.pay(100_000, "CHK 2207", received_on="2026-11-02")
                off(self.state, self.job)
                self.pay(100_000, "", received_on="2026-11-04")
                both = [self.paid(100_000), self.paid(100_000, pid="78", ref="2300", day="2026-11-04")]
                report = self.sync(*[both[n] for n in order])
                self.assertEqual([x["reference"] for x in report["taken_off"]], ["CHK 2207"])
                self.assertEqual([p["qbo_payment_id"] for p in self.job["payments"]], ["78"])

    def test_one_typed_in_again_is_not_recorded_a_second_time(self):
        self.sync(self.paid(100_000))
        off(self.state, self.job)
        self.pay(100_000, "CHK 2207", received_on="2026-11-02")
        with self.assertRaises(domain.GateError) as refused:
            self.again(self.job["payments_taken_off"][0])
        self.assertIn("already recorded on PA-PINE-01 as CHK 2207", str(refused.exception))

    def test_the_import_sets_the_bounced_one_aside_first(self):
        self.sync(self.paid(100_000))
        off(self.state, self.job)
        self.pay(100_000, "", received_on="2026-11-04")
        rows = qbo.propose(self.state, qbo.payment_rows([self.paid(100_000), self.paid(100_000, pid="78", ref="2300", day="2026-11-04")], []))
        why = {r["qbo_id"]: r["reason"] for r in rows}
        self.assertIn("Sam took this payment off", why["77"])
        self.assertIn("already recorded", why["78"])
        (alone,) = qbo.propose(self.state, qbo.payment_rows([self.paid(100_000)], []))   # the new one not in QuickBooks yet
        self.assertIn("Sam took this payment off", alone["reason"])

    def test_one_taken_off_a_pay_app_being_revised_is_said_as_left_off(self):
        for typed in (False, True):
            with self.subTest(typed=typed):
                self.setUp()
                self.pay(100_000, "CHK 2207", received_on="2026-11-02") if typed else self.sync(self.paid(100_000))
                off(self.state, self.job)
                domain.revise_sent_pay_app(self.state, self.id, self.inv["id"], "Fix", "Sam")
                report = self.sync(self.paid(100_000))
                self.assertEqual((report["problems"], len(report["taken_off"])), ([], 1))

    def test_one_more_on_a_pay_app_paid_by_its_replacement_is_said(self):
        self.sync(self.paid())
        off(self.state, self.job)
        self.pay(360_000, "CHK 2300", received_on="2026-11-04")
        report = self.sync(self.paid(), self.paid(pid="78", ref="2300", day="2026-11-04"), self.paid(50_000, pid="79", ref="2400"))
        self.assertEqual((len(report["taken_off"]), len(report["already"]), len(report["problems"])), (1, 1, 1))
        self.assertIn("another $500.00", report["problems"][0]["error"])

    def test_more_than_is_recorded_on_a_paid_pay_app_is_said_with_nothing_taken_off(self):
        self.pay(360_000, "CHK 1", received_on="2026-11-02")
        halves = [self.paid(180_000, pid="77", ref="5"), self.paid(180_000, pid="78", ref="6")]
        self.assertEqual(self.sync(*halves)["problems"], [], "two there typed in as one here")
        said = [self.sync(*halves, self.paid(50_000, pid="79", ref="7"))["problems"] for _day in range(2)]
        self.assertTrue(all(any(x["amount_cents"] == 50_000 for x in s) for s in said))

    def test_the_sample_payment_after_one_came_off(self):
        domain.import_sample_qbo_payment(self.state, self.id)
        off(self.state, self.job)
        domain.import_sample_qbo_payment(self.state, self.id)
        self.assertEqual([p["reference"] for p in self.job["payments"]], ["QBO-sample-2"])


class SameCheckTests(Base):
    """The second review of Dec 24: one answer to "is this the same check?" (domain/samepay.py)."""
    paid, sync, split, again = QuickBooksTests.paid, QuickBooksTests.sync, QuickBooksTests.split, QuickBooksTests.again

    def setUp(self):
        QuickBooksTests.setUp(self)
        self.second = self.bill(700_000)
        self.second["qbo"] = {"invoice_id": "902"}
        self.client = self.state["payers"][0]["name"]

    def on(self, inv=None):
        return [(p["reference"], p["amount_cents"]) for p in self.job["payments"] if p["invoice_id"] == (inv or self.inv)["id"]]

    def row(self, ref, cents, memo="", day="2026-11-02", **more):
        return qbo.propose(self.state, [{"line": 2, "date": day, "ref": ref, "customer": self.client, "amount_cents": cents, "memo": memo, **more}])[0]

    def asks(self, run, *words):
        with self.assertRaises(domain.GateError) as said:
            run(False)
        self.assertTrue(said.exception.extra.get("same_payment"), said.exception)
        for w in words:
            self.assertIn(w, str(said.exception))
        run(True)

    def test_how_two_payments_are_one(self):
        def how(a, b, cents=100, day="2026-11-04", **k):
            return domain.same_payment(domain.pay_facts(ref=a, cents=100, day="2026-11-02", **k), domain.pay_facts(ref=b, cents=cents, day=day, pay_app="PA-PINE-01"))
        for b in ("CHK 2207", "002207", "chk#2207", "2207 PA-PINE-01", "CHK 2207 11/02", "2207 (rest)"):
            self.assertEqual(how("2207", b), "number", b)
        self.assertEqual([how("417", "2417"), how("2207", "2208"), how("2207", "2207 / 2208"), how("2207", ""), how("ACH", "wire"), how("ACH", "ACH", day="2026-11-20"), how("ACH", "ACH", day="2026-11-23")],
                         ["other", "other", "maybe", "day", "day", "late", ""])
        self.assertEqual([how("2207", "CHK 2207", cents=90), how("2207", "CHK 2207", day="2026-12-02"), how("2207", "2207", day="2026-12-02")], ["amount", "far", "far"])

    def test_one_taken_off_stays_off_when_the_revised_pay_app_has_a_new_amount(self):
        for typed in (False, True):
            with self.subTest(typed=typed):
                Base.setUp(self)
                self.inv["qbo"] = {"invoice_id": "901"}
                self.pay(100_000, "CHK 2207", received_on="2026-11-02") if typed else self.sync(self.paid(100_000))
                off(self.state, self.job)
                domain.revise_sent_pay_app(self.state, self.id, self.inv["id"], "Fix", "Sam")
                domain.record_progress(self.state, self.id, 450_000)
                self.assertEqual([(r["problems"], len(r["taken_off"])) for r in [self.sync(self.paid(100_000))]], [([], 1)])
                send_open(self.state, self.job)
                self.assertNotEqual(self.job["invoices"][-1]["id"], self.inv["id"])
                self.assertEqual((self.sync(self.paid(100_000))["recorded"], self.job["payments"]), ([], []))
                self.again(self.job["payments_taken_off"][0])
                self.assertEqual(self.job["payments"][0]["invoice_id"], self.job["invoices"][-1]["id"])

    def test_a_part_of_a_split_check_typed_in_again_is_that_check(self):
        for ref in ("CHK 2207", "02207"):
            with self.subTest(ref=ref):
                self.setUp()
                self.sync(self.split())
                off(self.state, self.job, self.job["payments"][0])
                self.pay(100_000, ref, received_on="2026-11-02")
                self.refused("already recorded on PA-PINE-01", ref, run=lambda: self.again(self.job["payments_taken_off"][0]))

    def test_one_with_no_number_typed_in_again_is_asked_about(self):
        self.sync(self.paid(100_000, ref=""))
        off(self.state, self.job)
        self.pay(100_000, "", received_on="2026-11-02")
        gone = self.job["payments_taken_off"][0]
        self.asks(lambda sep: domain.record_payment_again(self.state, self.id, gone["id"], "Sam", separate=sep), "$1,000.00 (manual-1) of Nov 2, 2026", "only if it is another payment")
        self.assertEqual(len(self.job["payments"]), 2, "two equal payments can both be real")

    def test_leading_zeros_and_a_date_do_not_make_another_check(self):
        for typed, shown in (("002207", "2207"), ("2207", "0002207"), ("CHK 2207 11/02", "2207")):
            with self.subTest(typed=typed):
                self.setUp()
                self.pay(100_000, typed, received_on="2026-11-02")
                self.assertEqual(len(self.sync(self.paid(100_000, ref=shown))["already"]), 1)
                self.assertEqual(len(self.job["payments"]), 1)
                self.setUp()
                self.pay(100_000, typed, received_on="2026-11-02")
                off(self.state, self.job)
                self.assertIn("Sam took this payment off", self.row(shown, 100_000, "PA-PINE-01")["reason"])
                self.assertEqual((len(self.sync(self.paid(100_000, ref=shown))["taken_off"]), self.job["payments"]), (1, []))

    def test_the_import_knows_a_check_typed_another_way(self):
        self.pay(180_000, "CHK 2207", received_on="2026-11-02")
        for row in (self.row("2207", 180_000), self.row("2207", 180_000, "PA-PINE-01"), self.row("2207", 180_000, qbo_id="77")):
            self.assertEqual(row["status"], "already recorded", row["reason"])
        # Far from its day, or for another amount, it is named and not ticked.
        for row in (self.row("2207", 180_000, "PA-PINE-01", day="2026-12-20"), self.row("2207", 90_000, "PA-PINE-01")):
            self.assertEqual((row["status"], row["told"]), ("no match", True))
            self.assertIn("$1,800.00 dated 2026-11-02 is already recorded", row["reason"])
        self.pay(50_000, "5501", inv=self.second, received_on="2026-11-02")
        # Written the same way too: an ACH can carry one number every month.
        row = self.row("5501", 50_000, day="2026-12-20")
        self.assertEqual((row["status"], row["told"]), ("no match", True))
        self.assertIn("dated 2026-11-02 is already recorded", row["reason"])

    def test_another_payment_like_the_one_taken_off_is_said(self):
        self.pay(100_000, "", received_on="2026-11-02"), self.pay(100_000, "", received_on="2026-11-02", separate=True)
        off(self.state, self.job, reason="Typed twice")
        first, second = self.paid(100_000), self.paid(100_000, pid="78", ref="2300", day="2026-11-05")
        self.sync(first)
        before = len(self.state["audit"])
        (said,) = self.sync(first, second)["problems"]
        self.assertIn("$1,000.00 (2300, Nov 5, 2026) may be the payment taken off on Nov 2, 2026", said["error"])
        self.sync(first, second)
        self.assertEqual(len(self.state["audit"]), before + 1, "in the activity log once")
        self.assertEqual(len(self.sync(first, second, self.paid(100_000, pid="79", ref="2400", day="2026-11-06"))["recorded"]), 1, "it stands for one payment only")
        domain.record_payment_again(self.state, self.id, self.job["payments_taken_off"][0]["id"], "Sam")   # the others are other payments by their QuickBooks ids: no question
        self.assertIn(("2300", 100_000), self.on())

    def test_one_moved_in_quickbooks_is_said_once_and_can_be_put_right(self):
        self.sync(self.paid(100_000))
        moved = self.paid(100_000)
        moved["Line"][0]["LinkedTxn"][0]["TxnId"] = "902"
        before = len(self.state["audit"])
        (said,) = self.sync(moved)["problems"]
        self.assertIn("is on PA-PINE-02 in QuickBooks now, and on PA-PINE-01 here", said["error"])
        self.sync(moved)
        self.assertEqual(len(self.state["audit"]), before + 1)
        off(self.state, self.job)
        self.sync(moved)
        self.assertEqual((self.on(), self.on(self.second)), ([], [("2207", 100_000)]))

    def test_one_edited_or_voided_in_quickbooks_is_said_once_and_can_be_put_right(self):
        for cents in (150_000, 60_000):
            with self.subTest(cents=cents):
                self.setUp()
                self.sync(self.paid(100_000))
                before = len(self.state["audit"])
                (said,), _again = self.sync(self.paid(cents))["problems"], self.sync(self.paid(cents))
                self.assertIn(f"QuickBooks shows {domain.money(cents)} for 2207 now, and $1,000.00 is recorded here", said["error"])
                self.assertEqual(len(self.state["audit"]), before + 1)
                off(self.state, self.job)
                self.again(self.job["payments_taken_off"][0])
                self.assertEqual((self.on(), self.sync(self.paid(cents))["problems"]), ([("2207", cents)], []))
        (said,) = self.sync({**self.paid(0), "Line": []})["problems"]
        self.assertIn("was voided in QuickBooks and is still recorded here", said["error"])
        off(self.state, self.job)
        self.assertEqual([self.sync({**self.paid(0), "Line": []})[k] for k in ("problems", "taken_off")], [[], []])

    def test_a_pay_app_a_person_picked_in_the_import_is_not_a_move(self):
        domain.match_payment(self.state, self.id, 100_000, "2207", "Ana", invoice_id=self.second["id"], qbo_payment_id="77", qbo_total_cents=100_000)
        self.assertEqual(len(self.sync(self.paid(100_000))["problems"]), 1)
        self.job["payments"][0]["qbo_chosen"] = True
        self.assertEqual(self.sync(self.paid(100_000))["problems"], [])

    def test_the_import_knows_a_part_taken_off_a_split_check(self):
        for both in (False, True):
            with self.subTest(both=both):
                self.setUp()
                self.pay(100_000, "2207", received_on="2026-11-02")
                self.pay(50_000, "2207 (rest)", inv=self.second, received_on="2026-11-02")
                self.assertEqual(self.row("2207", 150_000, "PA-PINE-01")["status"], "already recorded")
                off(self.state, self.job, self.job["payments"][0])
                if both:
                    off(self.state, self.job)
                row = self.row("2207", 150_000, "PA-PINE-01")
                self.assertEqual((row["status"], row["invoice_id"]), ("no match", None))
                self.assertIn("Sam took this payment off", row["reason"])

    def test_one_typed_on_the_wrong_pay_app_is_not_put_back_there(self):
        self.pay(100_000, "CHK 2207", inv=self.second, received_on="2026-11-02")
        (said,) = self.sync(self.paid(100_000))["problems"]   # before it comes off, the sync names it
        self.assertIn("CHK 2207 for the same amount is recorded on PA-PINE-02 here", said["error"])
        off(self.state, self.job)
        self.sync(self.paid(100_000))
        self.assertEqual(self.on(), [("2207", 100_000)])
        self.refused("already recorded on PA-PINE-01 as 2207", run=lambda: self.again(self.job["payments_taken_off"][0]))

    def test_a_check_split_in_two_equal_parts_can_be_typed_in(self):
        for first, then in (("2207", "2207"), ("CHK 2207", "2207")):
            with self.subTest(first=first):
                self.setUp()
                self.pay(100_000, first, received_on="2026-11-02")
                self.asks(lambda sep: self.pay(100_000, then, inv=self.second, received_on="2026-11-02", separate=sep), f"({first})", "PA-PINE-01")
                self.assertEqual(self.sync(self.split(100_000, 100_000))["recorded"], [])
                self.assertEqual({p["qbo_payment_id"] for p in self.job["payments"]}, {"77"})

    def test_a_check_typed_for_another_amount_is_asked_about(self):
        self.pay(90_000, "CHK 2207", received_on="2026-11-02")
        (said,) = self.sync(self.paid(100_000))["problems"]
        self.assertIn("$900.00 (CHK 2207) is recorded here", said["error"])
        self.asks(lambda sep: self.pay(100_000, "2207", received_on="2026-11-02", separate=sep), "$900.00 (CHK 2207)")
        self.assertEqual((len(self.sync(self.paid(100_000))["already"]), len(self.on())), (1, 2))


class ThirdReviewTests(Base):
    """The third review of Dec 24, a test for each finding."""
    paid, sync, again = QuickBooksTests.paid, QuickBooksTests.sync, QuickBooksTests.again
    setUp, on, row, asks = SameCheckTests.setUp, SameCheckTests.on, SameCheckTests.row, SameCheckTests.asks
    REFS = ("Draw 1", "2nd draw", "progress pmt 3", "Pay app 1", "PA 1", "PA-01", "Invoice 1", "ACH Nov 2", "Nov 2 check", "wire 11-02-2026",
            "deposit 11-2-26", "50% deposit", "ACH 8834412", "2270", "22O7")

    def elm(self, customer="Jones Family"):
        """A pay app on another job, of this client or another, in QuickBooks as invoice 903."""
        job = new_job(self.state, contract=1_000_000, retainage=10, customer=customer, name="Elm porch")
        domain.record_progress(self.state, job["id"], 400_000)
        send_open(self.state, job)
        inv = job["invoices"][-1]
        inv.update(number="PA-ELM-01", qbo={"invoice_id": "903"})
        return job, inv

    def lines(self, *parts, credit=0, ref="2207", pid="77", day="2026-11-02"):
        """A QuickBooks payment on several invoices, some of it a credit."""
        p = self.paid(sum(c for _t, c in parts) - credit, pid, ref, day)
        p["Line"] = [{"Amount": c / 100, "LinkedTxn": [{"TxnId": t, "TxnType": "Invoice"}]} for t, c in parts]
        if credit:
            p["Line"].append({"Amount": credit / 100, "LinkedTxn": [{"TxnId": "555", "TxnType": "CreditMemo"}]})
        return p

    def read(self, *payments):
        books = [{"Id": (i.get("qbo") or {}).get("invoice_id"), "DocNumber": i["number"]} for j in self.state["jobs"] for i in j["invoices"]]
        return qbo.propose(self.state, qbo.payment_rows(list(payments), books))

    def record(self, rows):
        """The ticked rows, as the import sends them (server.py, payments-apply)."""
        for r in rows:
            if r["status"] == "match":
                domain.match_payment(self.state, r["job_id"], r["amount_cents"], r["ref"], "Ana", invoice_id=r["invoice_id"], received_on=r["date"],
                                     qbo_payment_id=r.get("qbo_id"), qbo_total_cents=r.get("qbo_total_cents"), separate=False, not_asked=("other", "far"))

    # 1. Another number is no proof of another payment.
    def test_a_small_number_a_date_or_a_typo_is_not_another_check(self):
        for ref in self.REFS:
            with self.subTest(ref=ref):
                self.setUp()
                self.pay(100_000, ref, received_on="2026-11-02")
                self.assertEqual(self.row("2207", 100_000, "PA-PINE-01")["status"], "no match")
                self.assertIn("already recorded on", self.row("2207", 100_000, "PA-PINE-01")["reason"])
                self.refused("already recorded on PA-PINE-01", run=lambda: self.pay(100_000, "CHK 2207", received_on="2026-11-02", separate=False))
                report = self.sync(self.paid(100_000))
                self.assertEqual((report["recorded"], len(self.on())), ([], 1))
                self.assertTrue(report["already"] or report["problems"], "said, one way or the other")

    def test_small_check_numbers_stay_check_numbers(self):
        self.assertEqual([sorted(domain.pay_facts(ref=r)["numbers"]) for r in ("CHK 12", "ck no 7", "Draw 1 CHK 12", "CHK 12 Nov 2", "2207 dated Nov 2nd, 2026", "17")],
                         [["12"], ["7"], ["12"], ["12"], ["2207"], ["17"]])

    def test_two_real_checks_are_quiet_once_both_are_shown_or_a_person_says_so(self):
        one, two = self.paid(100_000), self.paid(100_000, pid="78", ref="2208")
        report = self.sync(one, two)
        self.assertEqual((len(report["recorded"]), report["problems"]), (2, []))
        self.setUp()
        rows = qbo.propose(self.state, [{"line": n, "date": "2026-11-02", "ref": ref, "customer": self.client, "amount_cents": 100_000, "memo": "PA-PINE-01"} for n, ref in ((2, "2207"), (3, "2208"))])
        self.assertEqual([r["status"] for r in rows], ["match", "match"])
        self.record(rows)
        self.assertEqual(len(self.on()), 2, "the file shows both, so neither is asked about")
        self.setUp()
        self.pay(100_000, "2208", received_on="2026-11-02")
        self.assertEqual(len(self.sync(one)["problems"]), 1, "only one of them is in QuickBooks yet")
        self.asks(lambda sep: self.pay(100_000, "2207", received_on="2026-11-02", separate=sep), "(2208)")
        for books in ([one], [one, two]):
            self.assertEqual((self.sync(*books)["problems"], len(self.on())), ([], 2))

    # 2. The exact day beats the same words far away.
    def test_one_reference_every_month_goes_by_the_day(self):
        aug, sep = self.paid(60_000, "70", "ACH 4471", "2026-08-05"), self.paid(60_000, "71", "ACH 4471", "2026-09-04")
        for typed in (("", "ACH 4471"), ("ACH 4471", ""), ("4471", "")):
            for syncs in ([[aug, sep]], [[sep, aug]], [[aug], [aug, sep]], [[sep], [sep, aug]]):
                with self.subTest(typed=typed, syncs=[[p["Id"] for p in s] for s in syncs]):
                    self.setUp()
                    for ref, day in zip(typed, ("2026-08-05", "2026-09-04")):
                        self.pay(60_000, ref, received_on=day)
                    for shown in syncs:
                        report = self.sync(*shown)
                        self.assertEqual((report["recorded"], report["problems"]), ([], []))
                    self.assertEqual([p["qbo_payment_id"] for p in self.job["payments"]], ["70", "71"])

    def test_one_reference_a_month_away_is_said_with_its_date(self):
        self.pay(60_000, "ACH 4471", received_on="2026-09-04")
        (said,) = self.sync(self.paid(60_000, "70", "ACH 4471", "2026-08-05"))["problems"]
        self.assertIn("$600.00 (ACH 4471) of Sep 4, 2026 is recorded here", said["error"])
        off(self.state, self.job)
        (said,) = self.sync(self.paid(60_000, "70", "ACH 4471", "2026-08-05"))["problems"]
        self.assertIn("may be the payment taken off", said["error"])

    def test_the_nearest_days_first_whatever_order_quickbooks_sends(self):
        books = [self.paid(60_000, str(70 + n), "", f"2026-11-{d:02d}") for n, d in enumerate((2, 5, 8))]
        for order in (books, books[::-1], [books[1], books[0], books[2]]):
            self.setUp()
            for d in (2, 8):
                self.pay(60_000, "", received_on=f"2026-11-{d:02d}", separate=True)
            self.sync(*order)
            self.assertEqual({p["qbo_payment_id"]: p["matched_at"][:10] for p in self.job["payments"]}, {"70": "2026-11-02", "71": "2026-11-05", "72": "2026-11-08"})

    # 3. A payment on two pay apps is its parts.
    def test_the_import_offers_a_payment_on_two_pay_apps_as_its_parts(self):
        for other in (False, True):
            with self.subTest(another_job=other):
                self.setUp()
                job, inv = self.elm() if other else (self.job, self.second)
                p = self.lines(("901", 120_000), (inv["qbo"]["invoice_id"], 80_000))
                rows = self.read(p)
                self.assertEqual([(r["status"], r["number"], r["amount_cents"]) for r in rows], [("match", "PA-PINE-01", 120_000), ("match", inv["number"], 80_000)])
                self.record(rows)
                self.assertEqual((self.on(), [x["amount_cents"] for x in job["payments"] if x["invoice_id"] == inv["id"]]), ([("2207 PA-PINE-01", 120_000)], [80_000]))
                self.assertEqual([self.sync(p)[k] for k in ("recorded", "problems")], [[], []])
                self.assertEqual({r["status"] for r in self.read(p)}, {"already recorded"})

    def test_a_part_already_here_leaves_the_other_to_record(self):
        p = self.lines(("901", 120_000), ("902", 80_000))
        self.pay(120_000, "CHK 2207", received_on="2026-11-02")
        self.assertEqual([r["status"] for r in self.read(p)], ["already recorded", "match"])
        self.sync(self.lines(("901", 120_000), ("902", 80_000)))
        off(self.state, self.job, self.job["payments"][-1])
        rows = self.read(p)
        self.assertEqual([r["status"] for r in rows], ["already recorded", "no match"])
        self.assertIn("Sam took this payment off PA-PINE-02", rows[1]["reason"])

    def test_the_rest_of_a_payment_on_an_invoice_not_from_here_is_not_ticked(self):
        rows = self.read(self.lines(("901", 120_000), ("333", 80_000)))
        self.assertEqual([(r["status"], r["amount_cents"]) for r in rows], [("match", 120_000), ("no match", 80_000)])
        self.assertIn("on no pay app in QuickBooks", rows[1]["reason"])

    def test_a_file_row_naming_two_open_pay_apps_ticks_nothing(self):
        row = self.row("2207", 200_000, "PA-PINE-01 and PA-PINE-02")
        self.assertEqual((row["status"], row["invoice_id"]), ("pick one", None))
        self.assertIn("It names PA-PINE-01 and PA-PINE-02", row["reason"])
        self.assertEqual([c["number"] for c in row["candidates"]], ["PA-PINE-01", "PA-PINE-02"])

    def test_a_whole_payment_recorded_on_one_of_its_two_pay_apps_is_said(self):
        p = self.lines(("901", 120_000), ("902", 80_000))
        self.pay(200_000, "2207", received_on="2026-11-02", qbo_payment_id="77", qbo_total_cents=200_000)
        (said,) = self.sync(p)["problems"]
        self.assertIn("QuickBooks shows $1,200.00 for 2207 now, and $2,000.00 is recorded here", said["error"])
        off(self.state, self.job)
        self.again(self.job["payments_taken_off"][0])
        self.sync(p)
        self.assertEqual((self.on(), [c for _r, c in self.on(self.second)], self.sync(p)["problems"]), ([("2207", 120_000)], [80_000], []))
        self.setUp()
        self.pay(200_000, "2207", received_on="2026-11-02", qbo_payment_id="77", qbo_total_cents=200_000)["qbo_chosen"] = True
        self.assertEqual(self.sync(p)["problems"], [], "a person picked it")

    # 4. One like it long before is named with its date, and the pay apps stay to pick.
    def test_a_number_used_again_a_month_later_is_offered(self):
        self.sync(self.paid(100_000, ref="4471", day="2026-10-02"))
        for row in (self.row("4471", 100_000, "PA-PINE-02", day="2026-11-02"), self.row("4471", 100_000, day="2027-11-02")):
            self.assertEqual((row["status"], row["told"], len(row["candidates"])), ("no match", True, 2))
            self.assertIn("$1,000.00 dated 2026-10-02 is already recorded on Pine kitchen, PA-PINE-01", row["reason"])
        rows = qbo.propose(self.state, [{"line": n, "date": day, "ref": "4471", "customer": self.client, "amount_cents": 100_000, "memo": memo}
                                        for n, day, memo in ((2, "2026-11-02", "PA-PINE-02"), (3, "2026-10-02", "PA-PINE-01"))])
        self.assertEqual([r["status"] for r in rows], ["match", "already recorded"], "the file has both months")
        self.record(rows)
        self.assertEqual(len(self.on(self.second)), 1)

    def test_a_check_on_another_pay_app_than_the_row_names_is_named(self):
        self.pay(100_000, "4471", received_on="2026-11-02")
        row = self.row("4471", 100_000, "PA-PINE-02")
        self.assertEqual((row["status"], len(row["candidates"])), ("no match", 2))
        self.assertIn("PA-PINE-01", row["reason"])

    # 5. A credit is said, and never counted as money.
    def test_a_credit_on_one_pay_app(self):
        p = self.lines(("901", 360_000), credit=10_000)
        report = self.sync(p)
        self.assertEqual(self.on(), [("2207", 350_000)])
        self.assertIn("$100.00 of what QuickBooks shows paid on it (2207, Nov 2, 2026) was a credit", report["problems"][0]["error"])
        off(self.state, self.job)
        self.again(self.job["payments_taken_off"][0])
        self.assertEqual((self.on(), len(self.sync(p)["problems"])), ([("2207", 350_000)], 1))
        domain.settle_short_pay(self.state, self.id, self.inv["id"], "Credit memo", "Sam")
        self.assertEqual(self.sync(p)["problems"], [])
        self.setUp()
        (row,) = self.read(p)
        self.assertEqual((row["status"], row["amount_cents"]), ("match", 350_000))
        self.assertIn("$100.00 more was a credit in QuickBooks", row["reason"])

    def test_a_credit_over_two_pay_apps_is_a_persons_to_place(self):
        p = self.lines(("901", 360_000), ("902", 270_000), credit=40_000)
        report = self.sync(p)
        self.assertEqual((report["recorded"], self.job["payments"], len(report["problems"])), ([], [], 2))
        for said in report["problems"]:
            self.assertIn("$400.00 of that payment was a credit, not money in", said["error"])
            self.assertNotIn("already recorded", said["error"])
        (row,) = self.read(p)
        self.assertEqual((row["status"], row["invoice_id"]), ("no match", None))
        self.assertIn("$400.00 of that was a credit", row["reason"])
        for first in (self.inv, self.second):
            with self.subTest(first=first["number"]):
                self.setUp()
                part = {self.inv["number"]: 360_000, self.second["number"]: 230_000}
                order = [self.inv, self.second] if first["number"] == self.inv["number"] else [self.second, self.inv]
                for n, inv in enumerate(order):
                    self.pay(part[inv["number"]], "2207", inv=inv, received_on="2026-11-02", separate=True)
                    said = self.sync(p)["problems"]
                    self.assertEqual([x["number"] for x in said], [order[1]["number"]] if not n else [self.second["number"]])
                self.assertEqual(domain.qbo_recorded(self.state, "77"), 590_000)
                self.assertIn("$400.00 of what QuickBooks shows paid on it", said[0]["error"])

    def test_a_payment_that_is_all_credit_records_nothing(self):
        report = self.sync(self.lines(("901", 40_000), credit=40_000))
        self.assertEqual((self.job["payments"], len(report["problems"])), ([], 1))
        self.assertIn("$400.00 of what QuickBooks shows paid on it", report["problems"][0]["error"])
        self.assertEqual(self.read(self.lines(("901", 40_000), credit=40_000)), [])

    def test_a_credit_recorded_as_money_before_is_said(self):
        self.pay(360_000, "2207", received_on="2026-11-02", qbo_payment_id="77", qbo_total_cents=360_000)
        p = self.lines(("901", 360_000), credit=10_000)
        self.assertIn("was a credit in QuickBooks, not money in", self.sync(p)["problems"][0]["error"])
        off(self.state, self.job)
        self.again(self.job["payments_taken_off"][0])
        self.assertEqual(self.on(), [("2207", 350_000)])

    # 6. Changed in QuickBooks and changed back.
    def test_a_change_undone_in_quickbooks_leaves_nothing(self):
        self.sync(self.paid(120_000))
        audits = lambda: len(self.state["audit"])
        before = audits()
        for _ in range(2):   # the same change again later is in the activity log again
            self.assertEqual(len(self.sync(self.paid(150_000))["problems"]), 1)
            self.assertEqual(self.sync(self.paid(120_000))["problems"], [])
        self.assertEqual(audits(), before + 2)
        self.assertFalse({"qbo_seen", "qbo_told"} & set(self.job["payments"][0]))
        off(self.state, self.job)
        self.again(self.job["payments_taken_off"][0])
        self.assertEqual(self.on(), [("2207", 120_000)])

    # 7. A long file against years of payments.
    def test_a_long_file_is_read_against_many_payments_without_reading_each_again(self):
        first, n = datetime(2024, 1, 1), 1000
        day = lambda i: (first + timedelta(days=i)).date().isoformat()
        self.job["payments"] = [{"id": f"x{i}", "amount_cents": 1000 + i, "reference": f"CHK {5000 + i}", "invoice_id": self.inv["id"], "matched_at": f"{day(i)}T12:00:00+00:00"} for i in range(n)]
        rows = [{"line": i, "date": day(i), "ref": str(9000 + i), "customer": self.client, "amount_cents": 900_000 + i, "memo": ""} for i in range(n)]
        with mock.patch.object(domain, "pay_facts", side_effect=domain.pay_facts) as reads, mock.patch.object(domain, "same_payment", side_effect=domain.same_payment) as compared:
            qbo.propose(self.state, rows)
        self.assertLess(reads.call_count, 3 * n)
        self.assertLess(compared.call_count, 3 * n)


class QuickBooksHistoryTests(Base):
    """Random QuickBooks days: checks (some over two pay apps, some two real payments alike, some an
    ACH with one number every month, some with a credit in them, some another client's with the same
    numbers and amounts) that show there and are typed in here, before or after, with their number
    written any way, wrong, as "Draw 1" or a date, or none, or come in through the import; taken off,
    recorded again, edited (and the edit undone), moved and voided in QuickBooks; a pay app revised,
    with a new amount or not, and sent again. After a full read, on every pay app:
    - what is recorded and what QuickBooks shows of what stands taken off is each check once:
      together no more than the checks there are (nothing counted twice), and no less, but for what
      the report says it couldn't record (nothing gone unsaid);
    - a check taken off is not put back by the sync;
    - one changed in QuickBooks since it was recorded is said, and nothing more of it recorded;
    - a QuickBooks payment is never recorded for more than its own amount there."""
    CHANGED = ("was voided in QuickBooks", "in QuickBooks now", "now, and")

    def one(self, seed):
        r = random.Random(seed)
        self.setUp()
        theirs = new_job(self.state, contract=1_000_000, retainage=10, customer="Northline GC", name="Elm porch")
        domain.record_progress(self.state, theirs["id"], 400_000)
        apps = [self.inv, self.bill(700_000), send_open(self.state, theirs)]
        jobs = [self.job, self.job, theirs]
        for n, inv in enumerate(apps):
            inv["qbo"] = {"invoice_id": f"90{n + 1}"}
        checks, whose, log = [], {}, []   # whose: a payment's id -> the check a person typed it for

        def live():
            return self.job["payments"] + theirs["payments"]

        def gone():
            return [p for j in (self.job, theirs) for p in j.get("payments_taken_off") or [] if not p.get("again_at")]

        def job_of(p):
            return next(j for j in (self.job, theirs) if any(p is x for x in j["payments"] + (j.get("payments_taken_off") or [])))

        def key(p):
            return job_of(p)["id"], p["id"]

        def check_of(p):
            return next((k for k, c in enumerate(checks) if c["pid"] == p.get("qbo_payment_id")), None) if p.get("qbo_payment_id") else whose.get(key(p))

        def cash(c, n):
            """What came in on a pay app: what QuickBooks shows on it, less the credit."""
            return max(0, c["parts"].get(n, 0) - c["credit"])

        def attempt(what, run):
            before = copy.deepcopy(self.state)
            try:
                run()
                log.append(what)
                return "ok"
            except domain.GateError as exc:
                self.assertEqual(before, self.state, "a refusal changed something")
                log.append(f"{what} refused: {exc}")
                return "asked" if exc.extra.get("same_payment") else ""

        def asked(what, run, k, inv_id):
            """A person who knows the check: another payment when nothing recorded there is it."""
            job = next(j for j, a in zip(jobs, apps) if a["id"] == inv_id)
            done = attempt(what, lambda: run(False))
            if done == "asked" and not any(check_of(p) == k and p["invoice_id"] == inv_id for p in live()):
                done = attempt(f"{what} (another payment)", lambda: run(True))
            if done == "ok":
                whose[key(job["payments"][-1])] = k
            return done == "ok"

        def typed(k):
            c = checks[k]
            ((n, _cents),) = c["parts"].items()
            ref = r.choice(("", c["ref"], *((f"CHK {c['ref']}", f"00{c['ref']}", f"chk#{c['ref']} 11/02") if c["ref"].isdigit() else ()),
                            *(("Draw 1", "ACH Nov 2", "deposit 11-2-26", "2270", "ACH 8834412") if r.random() < .3 else ())))
            asked(f"type {c['pid']} as {ref!r}", lambda sep: domain.match_payment(self.state, jobs[n]["id"], cash(c, n), ref, "Ana", invoice_id=apps[n]["id"],
                                                                                 received_on=c["day"], separate=sep), k, apps[n]["id"])

        def shows(c):
            return {"Id": c["pid"], "TxnDate": c["day"], "TotalAmt": max(0, sum(c["parts"].values()) - c["credit"]) / 100, "PaymentRefNum": c["ref"],
                    "CustomerRef": {"name": "Northline GC" if 2 in c["was"] else "Jones Family"},
                    "Line": [{"Amount": cents / 100, "LinkedTxn": [{"TxnId": f"90{n + 1}", "TxnType": "Invoice"}]} for n, cents in c["parts"].items()]}

        def read(shown):
            log.append(f"sync {[c['pid'] for c in shown]}")
            return self.sync(*[shows(c) for c in shown])

        def imported(shown):
            """The import, by QuickBooks id or from a file, recording what it ticks."""
            by_id = r.random() < .5
            if not by_id:   # a file's row with no number and an amount edited since says nothing of what it was
                shown = [c for c in shown if c["parts"] == c["was"] or c["ref"].isdigit()]
            rows = [row for c in shown for row in qbo.payment_rows([shows(c)], [{"Id": f"90{n + 1}", "DocNumber": a["number"]} for n, a in enumerate(apps)])]
            pids = {row["qbo_id"]: c for row in rows for c in shown if c["pid"] == row["qbo_id"]}
            if not by_id:
                rows = [{k: v for k, v in row.items() if k in ("line", "date", "ref", "customer", "amount_cents", "memo")} | ({"ref": ""} if row["no_number"] else {}) | {"was": row["qbo_id"]} for row in rows]
            for row in qbo.propose(self.state, rows):
                if row["status"] == "match":
                    c = pids[row.get("qbo_id") or row["was"]]
                    asked(f"import {c['pid']}{'' if by_id else ' from a file'}", lambda sep: domain.match_payment(
                        self.state, row["job_id"], row["amount_cents"], row["ref"], "Ana", invoice_id=row["invoice_id"], received_on=row["date"],
                        qbo_payment_id=row.get("qbo_id"), qbo_total_cents=row.get("qbo_total_cents"), separate=sep, not_asked=("other", "far")), checks.index(c), row["invoice_id"])

        def changed():
            """Checks recorded here by their QuickBooks id otherwise than QuickBooks has them now."""
            out = set()
            for c in checks:
                stands = [(apps.index(a), sum(p["amount_cents"] for p in live() if p["invoice_id"] == a["id"] and p.get("qbo_payment_id") == c["pid"])) for a in apps]
                if [x for x in stands if x[1]] == [(n, cash(c, n)) for n in c["parts"] if cash(c, n)]:
                    continue   # what is on is right, whatever part of it a person took off since
                mine = {}
                for p in live() + [g for g in gone() if any(x["invoice_id"] == g["invoice_id"] and x.get("qbo_payment_id") == c["pid"] for x in live())]:
                    if p.get("qbo_payment_id") == c["pid"]:
                        n = next(n for n, a in enumerate(apps) if a["id"] == p["invoice_id"])
                        mine[n] = mine.get(n, 0) + p["amount_cents"]
                if (c["was"] != c["parts"] or c.get("undone")) and mine and any((cash(c, n) if n in c["parts"] else None) != cents for n, cents in mine.items()):
                    out.add(c["pid"])
            return out

        def check(shown, report):
            where = f"seed {seed}: {log}\n{checks}\non {live()}\noff {gone()}\n{report}"
            other = changed()
            said = [x for x in report["problems"] if any(w in x["error"] for w in self.CHANGED)]
            self.assertEqual(len(said) > 0, len(other) > 0, "a change in QuickBooks unsaid, or said of nothing: " + where)
            for n, inv in enumerate(apps):
                real = sum(cash(c, n) for c in checks if c["pid"] not in other)
                on = [p for p in live() if p["invoice_id"] == inv["id"] and p.get("qbo_payment_id") not in other]
                # Every check is in QuickBooks by now, so one taken off that has no id stands for none of them.
                pids = {c["pid"] for c in checks if n in c["parts"]}   # one moved off it or voided stands for nothing on it
                off_it = [p for p in gone() if p["invoice_id"] == inv["id"] and p.get("qbo_payment_id") in pids - other]
                have = sum(p["amount_cents"] for p in on)
                for pid in {p.get("qbo_payment_id") for p in off_it}:   # two parts of one off: no more than all of it stands (record_payment_again)
                    stands = sum((p.get("qbo_seen") or {}).get("cents") or p["amount_cents"] for p in off_it if p.get("qbo_payment_id") == pid)
                    left = next((cash(c, n) for c in checks if c["pid"] == pid), stands) - sum(p["amount_cents"] for p in on if pid and p.get("qbo_payment_id") == pid)
                    # Typed in again under a wrong number, it is recorded, and what was taken off is that check too.
                    left -= sum(p["amount_cents"] for p in on if not p.get("qbo_payment_id") and pid and checks[check_of(p)]["pid"] == pid)
                    have += max(0, min(stands, left))
                about = [x for x in report["problems"] if (x["job_id"], x["number"]) == (jobs[n]["id"], inv["number"]) and x not in said and "may be the payment taken off" not in x["error"]
                         and "was a credit, not money in, so it isn't recorded" not in x["error"]]
                # Named beside the payment recorded that may be it: it is that one, or one more.
                unsure = sum(x["amount_cents"] for x in about if "If they are one payment" in x["error"])
                told = sum(x["amount_cents"] for x in about) - unsure
                self.assertLessEqual(have + told, real, f"counted twice on {inv['number']}: {where}")
                self.assertGreaterEqual(have + told + unsure, real, f"gone unsaid on {inv['number']}: {where}")
                credit = sum(c["parts"].get(n, 0) - cash(c, n) for c in checks)
                if credit and inv["status"] in domain.OPEN_FOR_PAYMENT:
                    self.assertEqual(sum(x["amount_cents"] for x in report["problems"] if (x["job_id"], x["number"]) == (jobs[n]["id"], inv["number"]) and "so it isn't recorded. If the credit" in x["error"]), credit, where)
            for p in gone():   # one taken off by its number is not put back by the sync
                if not p.get("qbo_payment_id") and domain.pay_facts(p)["numbers"]:
                    self.assertFalse([x for x in live() if x.get("qbo_payment_id") == checks[whose[key(p)]]["pid"] and x["recorded_by"] == "QuickBooks"], where)
            for c in checks:
                if c["pid"] not in other:
                    self.assertLessEqual(sum(p["amount_cents"] for p in live() if p.get("qbo_payment_id") == c["pid"]), sum(cash(c, n) for n in c["parts"]), where)

        for step in range(r.randint(6, 14)):
            kind = r.choice(("check", "check", "check", "check", "sync", "sync", "import", "off", "off", "again", "again", "type", "revise", "change", "change"))
            if kind == "check" and len(checks) < 6:
                k = len(checks)
                parts = r.choice(({0: 50_000}, {0: 50_000}, {1: 50_000}, {0: 50_000, 1: 50_000}, {0: 90_000, 1: 50_000}, {2: 50_000}))
                checks.append({"pid": str(77 + k), "ref": r.choice((str(2200 + k), str(2200 + k), f"000{2200 + k}", "ACH", "")), "day": f"2026-11-{2 + k:02d}", "parts": parts, "was": parts, "seen": False})
                checks[k]["credit"] = 10_000 if len(parts) == 1 and r.random() < .15 else 0
                if r.random() < .25:   # an ACH with one number every month
                    checks[k].update(ref=r.choice(("4471", "ACH 4471")), day=f"2026-{9 + k % 3:02d}-0{r.randint(2, 6)}" if k < 3 else f"2026-12-0{k}")
                elif k and r.random() < .3:   # another real payment just like the last one
                    checks[k].update(parts=checks[k - 1]["parts"], was=checks[k - 1]["parts"], day=checks[k - 1]["day"], ref=r.choice(("ACH", "")), credit=checks[k - 1]["credit"])
                if len(checks[k]["parts"]) == 1 and r.random() < .5:
                    typed(k)
            elif kind == "type":
                left = [k for k, c in enumerate(checks) if len(c["parts"]) == 1 and not c["seen"] and k not in whose.values()]
                if left:
                    typed(r.choice(left))
            elif kind in ("sync", "import") and checks:
                shown = [c for c in checks if c["seen"] or r.random() < .7]
                for c in shown:
                    c["seen"] = True
                r.shuffle(shown)
                (read if kind == "sync" else imported)(shown)
            elif kind == "off" and live():
                p = r.choice(live())
                attempt(f"off {p['reference']} {p.get('qbo_payment_id')}", lambda: off(self.state, job_of(p), p))
            elif kind == "again" and gone():
                p = r.choice(gone())
                k = check_of(p)
                asked(f"again {p['reference']} {p.get('qbo_payment_id')}", lambda sep: domain.record_payment_again(self.state, job_of(p)["id"], p["id"], "Sam", separate=sep), k, p["invoice_id"])
            elif kind == "change" and r.random() < .4 and any(c["parts"] != c["was"] for c in checks):
                c = r.choice([c for c in checks if c["parts"] != c["was"]])
                c["parts"], c["undone"] = c["was"], True
                log.append(f"undo {c['pid']}")
            elif kind == "change":
                known = [c for c in checks if len(c["parts"]) == 1 and c["parts"] == c["was"] and any(p.get("qbo_payment_id") == c["pid"] for p in live())]
                if known:
                    c = r.choice(known)
                    ((n, cents),) = c["parts"].items()
                    how, c["parts"] = r.choice((("edit", {n: 40_000}), ("edit", {n: 60_000}), *([("move", {1 - n: cents})] if n < 2 else []), ("void", {})))
                    log.append(f"{how} {c['pid']}")
            elif kind == "revise" and not any(p["invoice_id"] == apps[1]["id"] for p in live()):
                if attempt("revise", lambda: domain.revise_sent_pay_app(self.state, self.id, apps[1]["id"], "Fix", "Sam")) == "ok":
                    if r.random() < .6:
                        attempt("new_amount", lambda: domain.record_progress(self.state, self.id, r.choice((650_000, 800_000))))
                    if r.random() < .6:
                        attempt("send again", lambda: send_open(self.state, self.job))
                    apps[1] = next(i for i in self.job["invoices"] if (i.get("qbo") or {}).get("invoice_id") == "902")
        for c in checks:
            c["seen"] = True
        for _day in range(2):   # and the next day's read says the same
            shown = r.sample(checks, len(checks))
            check(shown, read(shown))
        audits = len(self.state["audit"])
        read(checks)
        self.assertEqual(len(self.state["audit"]), audits, f"seed {seed}: said once in the activity log: {log} {self.state['audit'][audits:]}")
        return log

    sync = QuickBooksTests.sync

    def test_never_counted_twice_and_never_gone_unsaid(self):
        seen = set()
        for seed in range(RUNS):
            seen |= {line.split()[0] for line in self.one(seed)}
        self.assertLessEqual({"type", "sync", "import", "off", "again", "revise", "new_amount", "send", "edit", "undo", "move", "void"}, seen)


# ---------- the property ----------

DROP = {"id", "recorded_at", "words_before", "short_pay_payments", "release_id", "record_id", "waiver_record_id", "approvals", "payer_token", "packet", "address_parts"}


def plain(value):
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items() if k not in DROP}
    return [plain(v) for v in value] if isinstance(value, list) else value


def snapshot(state):
    """Everything that says money, status or what to do, from every place that says it."""
    day = datetime(2026, 11, 20, tzinfo=timezone.utc)
    out = {"csv": {k: build(state) for k, build in exports.BUILDERS.items()}, "metrics": metrics.compute(state, today=day.date()),
           "month": metrics.month_summary(state, 2026, 11), "today": plain(domain.today_rows(state, day)), "digest": domain.daily_digest(state, now=day)}
    out["financials"] = plain(financials.compute(state))
    out["pay_stats"] = plain(paydate.client_stats(state))
    out["jobs"] = []
    for job in state["jobs"]:
        view = domain.job_view(state, job, today=day.date())
        out["jobs"].append({
            "money": view["money"], "status": view["status_label"], "stage": view["stage"], "blockers": view["close_blockers"],
            "flags": [job.get(k) for k in ("waiver_due", "waiver_sent", "legacy_waiver_pending", "external_status", "retainage_released_cents", "work_status")],
            "payments": plain(job["payments"]), "retainage": plain(job.get("retainage_payments") or []),
            "releases": plain(job.get("retainage_waivers") or []), "still_open": domain.still_open(job),
            "invoices": [{"figures": domain.payapp_figures(job, i), "sum": payapp_pdf.summary(job, i), "view": plain({k: i.get(k) for k in (
                "status", "remaining_cents", "waiver_amount_cents", "waiver_stages", "predicted_pay_on", "expected_pay", "final")}),
                **{k: v for k, v in plain(raw).items() if k.startswith(("waiver", "partial_w", "short", "final_w"))}}
                for i, raw in zip(view["invoices"], job["invoices"])],
            "file": job_archive.summary_text(state, job)})
    text = json.dumps(out, default=str)
    for job in state["jobs"]:   # each run makes its own ids
        text = text.replace(job["id"], "JOB").replace(f"pkt-{job['id'][-4:]}", "pkt").replace(job["payer_id"], "PAYER")
    return json.loads(text)


def differences(a, b, at=""):
    if type(a) is type(b) and isinstance(a, dict):
        return [d for k in sorted(set(a) | set(b)) for d in differences(a.get(k, "(none)"), b.get(k, "(none)"), f"{at}/{k}")]
    if type(a) is type(b) and isinstance(a, list) and len(a) == len(b):
        return [d for n, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{at}/{n}")]
    return [] if a == b else [f"{at}: {a!r} != {b!r}"]


class History:
    """A list of steps with fixed amounts, run on a fresh company; step n happens at minute n."""

    def __init__(self, seed_rng):
        r = seed_rng
        self.retainage, self.partial, self.skip = r.choice((0, 10)), r.random() < .75, r.random() < .15
        self.steps = [("bill", 0, r.choice((180_000, 270_000, 450_000)), 0)]
        for n in range(1, r.randint(5, 14)):
            kind = r.choice(("bill", "bill", "pay", "pay", "pay", "pay", "rest", "rest", "short", "waiver", "waiver", "notneeded", "retain", "revise", "approve", "done", "follow"))
            self.steps.append((kind, r.choice((0, 0, 0, 1, 1, 2)), r.choice((50_000, 90_000, 123_456, 180_000, 270_000)), n))

    def run(self, clock, without=None, take_off_after=None):
        """without: leave this step out. take_off_after (step, at): take off what `step` recorded once step `at` is done.
        Returns (state, what each step came to, what the take off came to)."""
        start = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
        clock.at = start
        state = new_state()
        job = new_job(state, contract=1_000_000, retainage=self.retainage)
        state["payers"][0]["partial_waivers"] = self.partial
        if self.skip:
            state["payers"][0]["waiver_not_needed"] = {"reason": "Theirs", "by": "Sam", "at": "2026-01-01"}
        came, made, ended = [], None, None
        for n, (kind, which, cents, _n) in enumerate(self.steps):
            clock.at = start + timedelta(minutes=n + 1)
            if n == without:
                came.append("left out")
            else:
                before = copy.deepcopy(state)
                counts = (len(job["payments"]), len(job.get("retainage_payments") or []))
                try:
                    getattr(self, kind)(state, job, which, cents, n)
                    came.append("ok")
                except domain.GateError:
                    state.clear(), state.update(before)
                    job = state["jobs"][-1]
                    came.append("no")
                if take_off_after and n == take_off_after[0] and came[-1] == "ok":
                    made = ("pay", job["payments"][-1]["id"]) if len(job["payments"]) > counts[0] else ("ret", job["retainage_payments"][-1]["id"])
            if take_off_after and n == take_off_after[1] and made:
                clock.at = start + timedelta(minutes=n + 1, seconds=40)
                before = copy.deepcopy(state)
                shorts = sum("short_pay_at" in i for i in job["invoices"])
                try:
                    (domain.take_off_payment if made[0] == "pay" else domain.take_off_retainage)(state, job["id"], made[1], "Mistake", "Sam")
                    ended = "off" if shorts == sum("short_pay_at" in i for i in job["invoices"]) else "short pay undone"
                except domain.GateError as exc:
                    assert state == before, "a refusal changed something"
                    return state, came, str(exc)
        return state, came, ended

    def app(self, job, which, *statuses):
        apps = [i for i in job["invoices"] if i["status"] in (statuses or domain.BILLED_STATUSES)]
        if len(apps) <= which:
            raise domain.GateError("none")
        return apps[which]

    def nth(self, job, which):
        """By place on the job, so a step means the same pay app in both runs."""
        if len(job["invoices"]) <= which:
            raise domain.GateError("none")
        return job["invoices"][which]

    def bill(self, state, job, which, cents, n):
        if job.get("work_status") != "complete":
            domain.record_progress(state, job["id"], min(1_000_000, (job.get("completed_value_cents") or 0) + cents))
        if not any(i["status"] in domain.DRAFT_STATUSES for i in job["invoices"]):
            raise domain.GateError("nothing to send")
        send_open(state, job)

    def pay(self, state, job, which, cents, n):
        domain.match_payment(state, job["id"], cents, f"R{n}", "Ana", invoice_id=self.nth(job, which)["id"], received_on=f"2026-11-{n + 1:02d}")

    def rest(self, state, job, which, cents, n):
        inv = self.nth(job, which)
        self.amounts = getattr(self, "amounts", {})
        cents = self.amounts.setdefault(n, inv["amount_cents"] - sum(p["amount_cents"] for p in job["payments"] if p["invoice_id"] == inv["id"]))
        domain.match_payment(state, job["id"], cents, f"R{n}", "Ana", invoice_id=inv["id"])

    def short(self, state, job, which, cents, n):
        domain.settle_short_pay(state, job["id"], self.nth(job, which)["id"], "Backcharge", "Sam")

    def waiver(self, state, job, which, cents, n):
        inv = self.nth(job, which)
        if not inv.get("waiver_due") or inv.get("waiver_sent"):
            raise domain.GateError("none due")
        rec = signed_waiver(state, job["id"], domain.suggested_waiver_kind(job, inv), f"W{n}")
        rec["invoice_id"] = inv["id"]
        domain.send_waiver(state, job["id"], "Sam", invoice_id=inv["id"])

    def notneeded(self, state, job, which, cents, n):
        domain.waiver_not_needed(state, job["id"], "Handed over", invoice_id=self.nth(job, which)["id"], actor="Sam")

    def retain(self, state, job, which, cents, n):
        domain.record_retainage_payment(state, job["id"], (cents // 10, 10_000, 5_000)[which], f"R{n}", "Ana")

    def revise(self, state, job, which, cents, n):
        domain.revise_sent_pay_app(state, job["id"], self.nth(job, which)["id"], "Fix", "Sam")

    def approve(self, state, job, which, cents, n):
        inv = self.nth(job, which)
        if inv["status"] != "sent":
            raise domain.GateError("no")
        inv.update(status="approved", approved_by_payer="Dana", approved_at=domain.utcnow(), expected_payment_on="2026-12-01")
        job["external_status"] = "Approved by Dana, expect payment Dec 1, 2026"

    def done(self, state, job, which, cents, n):
        domain.mark_done(state, job["id"], unpaid_reason="Ready", today="2026-11-02")

    def follow(self, state, job, which, cents, n):
        domain.record_follow_up(state, job["id"], "Sam", early=True)


class SameAsWithoutItTests(unittest.TestCase):
    maxDiff = None

    def test_a_history_with_a_payment_taken_off_is_the_history_without_it(self):
        clock = Clock()
        checked = refused = kinds = 0
        seen = set()
        with mock.patch.object(domain, "utcnow", clock):
            for seed in range(RUNS):
                h = History(random.Random(seed))
                paid = [n for n, s in enumerate(h.steps) if s[0] in {"pay", "rest", "retain"}]
                if not paid:
                    continue
                r = random.Random(seed + 10 ** 6)
                target = r.choice(paid)
                at = r.randint(target, len(h.steps) - 1)
                state, came, how = h.run(clock, take_off_after=(target, at))
                if came[target] != "ok" or how is None:
                    continue
                if how == "short pay undone":
                    continue   # accepted for what came in with it, so a person accepts it again
                if any(s[0] == "follow" and c == "ok" for s, c in list(zip(h.steps, came))[target:at + 1]):
                    continue   # a follow-up sent while it read as paid didn't ask for this pay app
                if how != "off":
                    refused += 1
                    seen.add(how.split(".")[0][:20])
                    continue
                other, came_without, _ = h.run(clock, without=target)
                # A step that only the payment made possible (a short pay, a refused second payment) makes another history.
                same = [a == b for n, (a, b) in enumerate(zip(came, came_without)) if n != target]
                if not all(same):
                    continue
                self.assertEqual(differences(snapshot(state), snapshot(other)), [], f"seed {seed}, target {target}, taken off after {at}: {h.steps}")
                checked += 1
        self.assertGreater(checked, RUNS // 12, (checked, refused))
        self.assertGreater(refused, RUNS // 100)
        self.assertGreater(len(seen), 2, seen)


if __name__ == "__main__":
    unittest.main()
