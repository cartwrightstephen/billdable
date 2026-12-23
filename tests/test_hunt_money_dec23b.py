"""Money hunt, Dec 23 (second pass): a payment recorded twice, a release for more than is held,
sheets that disagreed with page 1, and figures two places told differently."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain  # noqa: E402
import qbo  # noqa: E402
import qbo_csv  # noqa: E402
import qbo_sync  # noqa: E402
import sov  # noqa: E402
from test_payapp_core import DAY, draft, schedule_job, send  # noqa: E402


def pushed_and_part_paid(number=""):
    """PA-01 for $10,000 in QuickBooks as invoice 77, $5,000 of it recorded here by hand, and the
    same payment as the bookkeeper entered it in QuickBooks."""
    state, job, labor, _materials = schedule_job(retainage=0)
    domain.record_sov_progress(state, job["id"], {labor: "1"})
    inv = send(state, job)
    inv["qbo"] = {"invoice_id": "77", "doc_number": inv["number"], "total_cents": inv["amount_cents"]}
    day = inv["sent_at"][:10]
    domain.match_payment(state, job["id"], 500_000, "", "Sam", invoice_id=inv["id"], received_on=day)
    payment = {"Id": "501", "TxnDate": day, "TotalAmt": 5000.00, "CustomerRef": {"value": "58", "name": "Jones Family"},
               "Line": [{"Amount": 5000.00, "LinkedTxn": [{"TxnId": "77", "TxnType": "Invoice"}]}]}
    if number:
        payment["PaymentRefNum"] = number
    return state, job, inv, payment


class QuickBooksPaymentKeyedInByHandTests(unittest.TestCase):
    def test_the_daily_sync_doesnt_record_it_again(self):
        """Recorded here with no number, then entered in QuickBooks: the sync recorded it a second
        time and the pay app read Paid with half the money in."""
        for number in ("", "2001"):
            with self.subTest(number=number):
                state, job, inv, payment = pushed_and_part_paid(number)
                report = qbo_sync.apply_payments(state, [payment], "QuickBooks")
                self.assertEqual((report["recorded"], report["problems"]), ([], []))
                self.assertEqual([a["number"] for a in report["already"]], [inv["number"]])
                self.assertEqual((inv["status"], len(job["payments"]), domain.job_money(job)["outstanding_cents"]), ("partial", 1, 500_000))
                self.assertEqual(job["payments"][0]["qbo_payment_id"], "501")
                # Read again: known by its QuickBooks id now, and still one payment.
                again = qbo_sync.apply_payments(state, [payment], "QuickBooks")
                self.assertEqual((again["recorded"], again["already"], len(job["payments"])), ([], [], 1))
                self.assertEqual(qbo.propose(state, qbo.payment_rows([payment], []))[0]["status"], "already recorded")

    def test_a_second_payment_of_the_same_amount_is_still_recorded(self):
        state, job, inv, payment = pushed_and_part_paid()
        qbo_sync.apply_payments(state, [payment], "QuickBooks")
        report = qbo_sync.apply_payments(state, [{**payment, "Id": "502"}], "QuickBooks")
        self.assertEqual(len(report["recorded"]), 1)
        self.assertEqual((inv["status"], len(job["payments"])), ("paid", 2))

    def test_another_check_number_or_a_far_date_is_another_payment(self):
        state, job, inv, payment = pushed_and_part_paid("2001")
        job["payments"][0]["reference"] = "1999"
        self.assertEqual(len(qbo_sync.apply_payments(state, [payment], "QuickBooks")["recorded"]), 1)
        state, job, inv, payment = pushed_and_part_paid()
        job["payments"][0]["matched_at"] = "2020-01-01T12:00:00+00:00"
        self.assertEqual(len(qbo_sync.apply_payments(state, [payment], "QuickBooks")["recorded"]), 1)

    def test_the_interactive_read_knows_a_check_keyed_in_with_no_number(self):
        """With a check number in QuickBooks the read offered the hand-recorded payment as a match."""
        state, job, inv, payment = pushed_and_part_paid("2001")
        row = qbo.propose(state, qbo.payment_rows([payment], [{"Id": "77", "DocNumber": inv["number"]}]))[0]
        self.assertEqual(row["status"], "already recorded")
        self.assertIn("Check 2001", row["reason"])

    def test_a_row_with_no_number_takes_the_hand_recorded_payment_first(self):
        state, job, inv, payment = pushed_and_part_paid()
        day = payment["TxnDate"]
        rows = [{"line": 2, "date": day, "ref": "2001", "customer": "Jones Family", "amount_cents": 500_000, "memo": inv["number"]},
                {"line": 3, "date": day, "ref": "", "no_number": True, "customer": "Jones Family", "amount_cents": 500_000, "memo": ""}]
        out = qbo_csv.propose(state, rows)
        self.assertEqual([r["status"] for r in out], ["match", "already recorded"])


class QuickBooksPaymentOnARevisedPayAppTests(unittest.TestCase):
    def test_it_is_reported_not_dropped(self):
        state, job, labor, _materials = schedule_job(retainage=0)
        domain.record_sov_progress(state, job["id"], {labor: "1"})
        inv = send(state, job)
        inv["qbo"] = {"invoice_id": "77", "doc_number": inv["number"], "total_cents": inv["amount_cents"]}
        day = inv["sent_at"][:10]
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "wrong quantity")
        payment = {"Id": "501", "TxnDate": day, "TotalAmt": 5000.00, "CustomerRef": {"value": "58", "name": "Jones Family"},
                   "Line": [{"Amount": 5000.00, "LinkedTxn": [{"TxnId": "77", "TxnType": "Invoice"}]}]}
        self.assertEqual(qbo_sync.open_pushed(state), [inv])   # so the daily read still asks QuickBooks
        report = qbo_sync.apply_payments(state, [payment], "QuickBooks")
        self.assertEqual((report["recorded"], job["payments"]), ([], []))
        self.assertEqual(len(report["problems"]), 1)
        self.assertIn("back to a draft for revision", report["problems"][0]["error"])
        self.assertIn(inv["number"], state["audit"][-1]["detail"])


def paid_in_full_with_retainage_held(retainage=10):
    """All $15,000 billed on PA-01 and paid: $1,500 retainage held."""
    state, job, labor, materials = schedule_job(retainage=retainage)
    domain.record_sov_progress(state, job["id"], {labor: "1", materials: "100"})
    inv = send(state, job)
    domain.match_payment(state, job["id"], inv["amount_cents"], "CHK-1")
    return state, job, labor, materials


class CreditOffRetainageUnderAReleaseDraftTests(unittest.TestCase):
    def setUp(self):
        self.state, self.job, _labor, _materials = paid_in_full_with_retainage_held()
        domain.add_change_order(self.state, self.job["id"], "Credit", -50_000)
        domain.approve_change_order(self.state, self.job["id"], self.job["change_orders"][-1]["id"])
        domain.draft_retainage_release(self.state, self.job["id"], None, "substantial")
        self.release = draft(self.job)

    def test_the_credit_waits_for_the_release_draft(self):
        """The credit came off under a release drafted for all that was held, and the release went
        out for $1,500 with $1,000 held."""
        with self.assertRaises(domain.GateError) as refused:
            domain.apply_credit_to_retainage(self.state, self.job["id"], "CO 1 comes off retainage", "Sam")
        self.assertIn(self.release["number"], str(refused.exception))
        self.assertFalse(self.job.get("retainage_credits"))
        self.assertEqual(domain.job_money(self.job)["retainage_open_cents"], 150_000)

    def test_a_part_release_leaves_room_for_the_credit(self):
        domain.void_draft(self.state, self.job["id"])
        domain.draft_retainage_release(self.state, self.job["id"], 100_000, "substantial")
        with self.assertRaises(domain.GateError):
            domain.apply_credit_to_retainage(self.state, self.job["id"], "too much", "Sam", amount_cents=50_001)
        domain.apply_credit_to_retainage(self.state, self.job["id"], "CO 1 comes off retainage", "Sam")
        self.assertEqual(domain.job_money(self.job)["retainage_open_cents"], 100_000)
        self.assertEqual(send(self.state, self.job)["amount_cents"], 100_000)

    def test_a_release_for_more_than_is_held_doesnt_go(self):
        # However what is held came down under it (data from before the check above, say).
        self.job.setdefault("retainage_credits", []).append({"cents": 50_000, "by": "Sam", "at": domain.utcnow(), "reason": "old"})
        with self.assertRaises(domain.GateError) as refused:
            send(self.state, self.job)
        self.assertIn("$1,000.00 is held now", str(refused.exception))
        self.assertIn(self.release["status"], domain.DRAFT_STATUSES)
