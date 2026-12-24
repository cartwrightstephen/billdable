"""Dec 24 review of the merged hunt fixes, money and dates: a credit against a pay app that is back
for revision or has typed amounts, a revision that lost its number, and figures told two ways."""

import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help  # noqa: E402
import domain  # noqa: E402
import exports  # noqa: E402
import financials  # noqa: E402
import job_archive  # noqa: E402
import metrics  # noqa: E402
import qbo_sync  # noqa: E402
import sov  # noqa: E402
from test_money import new_job, new_state  # noqa: E402


def job_with_schedule(retainage=0):
    """Rough 100 ea at $100 and Trim 100 ea at $50."""
    state = new_state()
    job = new_job(state, contract=1, retainage=retainage)
    domain.save_sov(state, job["id"], [{"item": "1", "description": "Rough", "quantity": "100", "unit": "ea", "rate": "100"},
                                       {"item": "2", "description": "Trim", "quantity": "100", "unit": "ea", "rate": "50"}], "0", update_contract=True)
    return state, job, [line["id"] for line in sov.lines(job)]


def record(state, job, line_id, qty):
    domain.add_daily_record(state, job["id"], "Work", details={"sections": {"quantities": [{"line_id": line_id, "qty": qty}]}})


def draft_of(job):
    return next((inv for inv in job["invoices"] if inv["status"] in domain.DRAFT_STATUSES), None)


def send(state, job, **kw):
    inv = draft_of(job)
    for item in inv["packet"]:
        if item["required"] and not item["present"]:
            domain.resolve_packet_item(state, job["id"], item["id"], "Sam", reason="t")
    approve_help.approve_and_send(state, job["id"], "Sam", reviewed=domain.review_stamp(state, job, inv), **kw)
    return inv


def credit(state, job, cents):
    domain.add_change_order(state, job["id"], "Less work", cents)
    domain.approve_change_order(state, job["id"], job["change_orders"][-1]["id"])


class CreditOnADraftTests(unittest.TestCase):
    def test_one_back_for_revision_stays_when_the_credit_leaves_nothing_on_it(self):
        state, job, (rough, _) = job_with_schedule()
        record(state, job, rough, "4")
        domain.record_sov_progress(state, job["id"], {})
        inv = send(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "x", "Sam")
        inv["qbo"] = {"invoice_id": "9"}
        credit(state, job, -50_000)
        self.assertEqual((draft_of(job)["number"], draft_of(job)["amount_cents"]), (inv["number"], 40_000))
        self.assertIn("comes off the next pay app", next(a["detail"] for a in reversed(state["audit"]) if a["action"] == "draft_kept"))
        # Its QuickBooks payment is spoken about, not dropped.
        said = qbo_sync.apply_payments(state, [{"Id": "1", "TxnDate": "2026-12-24", "TotalAmt": 400,
                                                "Line": [{"Amount": 400, "LinkedTxn": [{"TxnId": "9", "TxnType": "Invoice"}]}]}])
        self.assertTrue(said["problems"])
        # Sent again as it was, the credit comes off the next one.
        send(state, job)
        record(state, job, rough, "60")
        domain.record_sov_progress(state, job["id"], {})
        self.assertEqual(draft_of(job)["amount_cents"], 550_000)

    def test_typed_amounts_dont_come_back_on_a_later_pay_app(self):
        for final in (False, True):
            with self.subTest(final=final):
                state, job, (rough, trim) = job_with_schedule()
                record(state, job, rough, "4")
                domain.record_sov_progress(state, job["id"], {})
                domain.set_payapp_amounts(state, job["id"], {rough: "300.00"})
                credit(state, job, -50_000)
                self.assertIsNone(draft_of(job))
                record(state, job, rough, "60")
                record(state, job, trim, "40")
                if final:
                    domain.mark_done(state, job["id"])
                else:
                    domain.record_sov_progress(state, job["id"], {})
                self.assertEqual(draft_of(job)["amount_cents"], 1_450_000 if final else 790_000)
                self.assertEqual(domain.job_money(job)["unbilled_completed_cents"], 0)

    def test_final_pay_app_ignores_amounts_on_one_set_aside_before_this_fix(self):
        state, job, (rough, _) = job_with_schedule()
        record(state, job, rough, "4")
        domain.record_sov_progress(state, job["id"], {})
        domain.set_payapp_amounts(state, job["id"], {rough: "300.00"})
        credit(state, job, -50_000)
        next(i for i in job["invoices"] if i["id"] == job["sov_replaced_draft"])["sov_overrides"] = {rough: 30_000}
        domain.mark_done(state, job["id"])
        self.assertEqual(draft_of(job)["amount_cents"], 1_450_000)


class RevisionNumberTests(unittest.TestCase):
    def test_it_keeps_its_number_when_it_first_went_as_a_draft_for_review(self):
        state, job, (rough, _) = job_with_schedule()
        record(state, job, rough, "10")
        domain.record_sov_progress(state, job["id"], {})
        domain.send_pencil(state, job["id"])
        domain.record_pencil_response(state, job["id"], True, "ok")
        inv = send(state, job)
        domain.correct_field_total(state, job["id"], rough, "5", "wrong", "Sam", below_billed=True)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "x", "Sam")
        self.assertEqual((draft_of(job)["number"], draft_of(job)["amount_cents"]), (inv["number"], 50_000))


class SameFigureEverywhereTests(unittest.TestCase):
    def test_retainage_received_is_in_the_job_file_and_the_monthly_email(self):
        state, job, (rough, _) = job_with_schedule(retainage=10)
        record(state, job, rough, "10")
        domain.record_sov_progress(state, job["id"], {})
        inv = send(state, job)
        domain.match_payment(state, job["id"], inv["amount_cents"], "C1")
        domain.record_retainage_payment(state, job["id"], 10_000, "C2")
        text = job_archive.summary_text(state, job)
        listed = text[text.index("Payments:"):text.index("Change orders:")]
        self.assertIn("Received: $1,000.00", text)
        self.assertRegex(listed, r"\$900\.00  C1")
        self.assertRegex(listed, r"\$100\.00  retainage  C2")
        now = datetime.now(timezone.utc)
        self.assertIn("Retainage received: $100.00.", metrics.month_summary(state, now.year, now.month)[1])

    def test_the_day_work_finished_is_the_persons_own(self):
        state, job, _ = job_with_schedule()
        domain.mark_done(state, job["id"], today=(d := date.fromordinal(datetime.now(timezone.utc).date().toordinal() - 1).isoformat()))
        self.assertEqual(job["completed_on"], d)
        self.assertEqual(dict(zip(*exports.jobs_rows(state)))["Done"], d)
        self.assertIn(f"Work finished: {d}", job_archive.summary_text(state, job))
        self.assertEqual(financials.compute(state)["open_jobs"], 1)

    def test_days_to_payment_count_from_the_day_it_was_sent_there(self):
        """Sent at 8:30 pm on Nov 30 in Atlanta and paid that day: 0 days, not -1; done and sent the
        same evening still counts as done and sent."""
        state, job, _ = job_with_schedule()
        domain.mark_done(state, job["id"])
        inv = send(state, job)
        job.update(completed_at="2026-12-01T01:00:00+00:00", completed_on="2026-11-30")
        inv.update(sent_at="2026-12-01T01:30:00+00:00", sent_on="2026-11-30")
        domain.match_payment(state, job["id"], inv["amount_cents"], "C", received_on="2026-11-30")
        said = metrics.compute(state)
        self.assertEqual((said["sent_to_paid_average_days"], said["done_to_sent_jobs"], said["done_to_sent_median_days"]), (0, 1, 0))
        self.assertIn("on average 0.0 days", metrics.month_summary(state, 2026, 11)[1])


if __name__ == "__main__":
    unittest.main()
