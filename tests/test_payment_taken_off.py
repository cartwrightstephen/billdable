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
        super().setUp()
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
        self.assertIn("already recorded on this pay app as CHK 2207", str(refused.exception))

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


class QuickBooksHistoryTests(Base):
    """Random QuickBooks days: checks (some over two pay apps) that show there and are typed in
    here, before or after, with a number or without; taken off, recorded again, a pay app revised
    and sent again. Amounts repeat on purpose. After a full read, on every pay app:
    - what is recorded and what stands taken off is each check once: together no more than the
      checks there are (nothing counted twice), and no less, but for what the report says it
      couldn't record (nothing gone unsaid);
    - a QuickBooks payment is never recorded for more than its own amount there."""

    def one(self, seed):
        r = random.Random(seed)
        self.setUp()
        apps = [self.inv, self.bill(700_000)]
        for n, inv in enumerate(apps):
            inv["qbo"] = {"invoice_id": f"90{n + 1}"}
        checks, typed, log = [], {}, []

        def on(inv):
            return [p for p in self.job["payments"] if p["invoice_id"] == inv["id"]]

        def standing(inv):
            return [p for p in self.job.get("payments_taken_off") or [] if p["invoice_id"] == inv["id"] and not p.get("again_at")]

        def attempt(what, run):
            before = copy.deepcopy(self.state)
            try:
                run()
                log.append(what)
                return True
            except domain.GateError as exc:
                self.assertEqual(before, self.state, "a refusal changed something")
                log.append(f"{what} refused: {exc}")
                return False

        def read(shown):
            log.append(f"sync {[c['pid'] for c in shown]}")
            return self.sync(*[{"Id": c["pid"], "TxnDate": c["day"], "TotalAmt": sum(c["parts"].values()) / 100, "PaymentRefNum": c["ref"],
                                "Line": [{"Amount": cents / 100, "LinkedTxn": [{"TxnId": f"90{n + 1}", "TxnType": "Invoice"}]} for n, cents in c["parts"].items()]}
                               for c in shown])

        def check(shown, report):
            told = lambda inv, key: [x["amount_cents"] for x in report[key] if x["number"] == inv["number"]]
            for n, inv in enumerate(apps):
                real = sum(c["parts"].get(n, 0) for k, c in enumerate(checks) if c in shown or (k, n) in typed)
                have = sum(p["amount_cents"] for p in on(inv) + standing(inv))
                where = f"seed {seed}, {inv['number']}: {log}\n{checks}\non {on(inv)}\noff {standing(inv)}\n{report}"
                self.assertLessEqual(have, real, "counted twice: " + where)
                self.assertEqual(have + sum(told(inv, "problems")), real, "gone unsaid: " + where)
                self.assertEqual(sorted(told(inv, "taken_off")), sorted(p["amount_cents"] for p in standing(inv) if p.get("qbo_payment_id") in {c["pid"] for c in shown}), where)
            for c in checks:
                self.assertLessEqual(sum(p["amount_cents"] for p in self.job["payments"] if p.get("qbo_payment_id") == c["pid"]), sum(c["parts"].values()), log)

        for step in range(r.randint(5, 12)):
            kind = r.choice(("check", "check", "check", "sync", "sync", "off", "off", "again", "type", "revise"))
            if kind == "check" and len(checks) < 5:
                k = len(checks)
                parts = r.choice(({0: 50_000}, {0: 50_000}, {1: 50_000}, {0: 50_000, 1: 50_000}, {0: 90_000, 1: 50_000}))
                checks.append({"pid": str(77 + k), "ref": r.choice((str(2200 + k), str(2200 + k), "")), "day": f"2026-11-{2 + k:02d}", "parts": parts, "seen": False})
                if len(parts) == 1 and r.random() < .5:
                    self.type_in(r, checks, k, apps, typed, attempt)
            elif kind == "type":
                left = [k for k, c in enumerate(checks) if len(c["parts"]) == 1 and not c["seen"] and not any(t[0] == k for t in typed)]
                if left:
                    self.type_in(r, checks, r.choice(left), apps, typed, attempt)
            elif kind == "sync" and checks:
                shown = [c for c in checks if c["seen"] or r.random() < .7]
                for c in shown:
                    c["seen"] = True
                r.shuffle(shown)
                read(shown)
            elif kind == "off" and self.job["payments"]:
                p = r.choice(self.job["payments"])
                attempt(f"off {p['reference']} {p.get('qbo_payment_id')}", lambda: off(self.state, self.job, p))
            elif kind == "again":
                gone = [p for p in self.job.get("payments_taken_off") or [] if not p.get("again_at")]
                if gone:
                    p = r.choice(gone)
                    attempt(f"again {p['reference']} {p.get('qbo_payment_id')}", lambda: self.again(p))
            elif kind == "revise" and not on(apps[1]):
                if attempt("revise", lambda: domain.revise_sent_pay_app(self.state, self.id, apps[1]["id"], "Fix", "Sam")):
                    apps[1] = next(i for i in self.job["invoices"] if (i.get("qbo") or {}).get("invoice_id") == "902")
                    if r.random() < .6:
                        attempt("send again", lambda: send_open(self.state, self.job))
        for c in checks:
            c["seen"] = True
        for _day in range(2):   # and the next day's read says the same
            shown = r.sample(checks, len(checks))
            check(shown, read(shown))
        return log

    again = QuickBooksTests.again
    sync = QuickBooksTests.sync

    def type_in(self, r, checks, k, apps, typed, attempt):
        c = checks[k]
        ((n, cents),) = c["parts"].items()
        ref = r.choice(("", f"CHK {c['ref']}" if c["ref"] else "", c["ref"]))
        if attempt(f"type {c['pid']} as {ref!r}", lambda: self.pay(cents, ref, inv=apps[n], received_on=c["day"])):
            typed[(k, n)] = True

    def test_never_counted_twice_and_never_gone_unsaid(self):
        seen = set()
        for seed in range(RUNS):
            seen |= {line.split()[0] for line in self.one(seed)}
        self.assertLessEqual({"type", "sync", "off", "again", "revise", "send"}, seen)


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
