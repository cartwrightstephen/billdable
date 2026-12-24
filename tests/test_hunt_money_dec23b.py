"""Money hunt, Dec 23 (second pass): a payment recorded twice, a release for more than is held,
sheets that disagreed with page 1, and figures two places told differently."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain  # noqa: E402
import exports  # noqa: E402
import financials  # noqa: E402
import job_archive  # noqa: E402
import metrics  # noqa: E402
import payapp_pdf  # noqa: E402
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
        # Another number can be a typo or an ACH trace, so it is asked about until QuickBooks shows both (the third review of Dec 24).
        report = qbo_sync.apply_payments(state, [payment], "QuickBooks")
        self.assertEqual((report["recorded"], len(job["payments"])), ([], 1))
        self.assertIn("If they are two, record this one with Record a payment", report["problems"][0]["error"])
        report = qbo_sync.apply_payments(state, [payment, {**payment, "Id": "502", "PaymentRefNum": "1999"}], "QuickBooks")
        self.assertEqual((len(report["recorded"]), report["problems"], len(job["payments"])), (1, [], 2))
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


def rows_agree(case, job, inv):
    """Page 1 and the continuation sheet say the same: contract, completed to date, and this period."""
    f = payapp_pdf.summary(job, inv)
    cols = [sov.sheet_columns(e, inv["retainage_pct"]) for e in inv["sov_sheet"]]
    extra = sov.co_rows(job, inv)
    case.assertEqual(sum(c["scheduled"] for c in cols) + sum(r["scheduled_cents"] for r in extra), f["contract_to_date"])
    case.assertEqual(sum(c["to_date"] for c in cols) + sum(r["to_date_cents"] for r in extra), f["completed"])
    case.assertEqual(sum(c["this_period"] for c in cols) + sum(r["this_cents"] for r in extra), inv["gross_cents"])


def audits(state, action):
    return [a["detail"] for a in state["audit"] if a["action"] == action]


def sign_co(state, job, cents, title="Extra"):
    domain.add_change_order(state, job["id"], title, cents)
    co = job["change_orders"][-1]
    domain.approve_change_order(state, job["id"], co["id"])
    return co


class ReleaseSheetTests(unittest.TestCase):
    def test_a_change_order_billed_unsigned_is_on_the_release_sheet(self):
        state, job, labor, _materials = schedule_job(retainage=10)
        domain.add_change_order(state, job["id"], "Extra", 100_000)
        co = job["change_orders"][-1]
        domain.include_change_order(state, job["id"], co["id"])
        domain.record_sov_progress(state, job["id"], {labor: "0.5"})
        domain.approve_change_order(state, job["id"], co["id"])
        rows_agree(self, job, draft(job))
        pa1 = send(state, job)
        domain.match_payment(state, job["id"], pa1["amount_cents"], "CHK-1")
        domain.draft_retainage_release(state, job["id"], None, "substantial")
        rel = draft(job)
        self.assertEqual([e["to_date_cents"] for e in rel["sov_sheet"]], [500_000, 0, 100_000])
        rows_agree(self, job, rel)

    def test_one_signed_while_the_release_is_a_draft_goes_on_its_sheet(self):
        for cents in (100_000, -50_000):
            with self.subTest(cents=cents):
                state, job, labor, _materials = schedule_job(retainage=10)
                domain.record_sov_progress(state, job["id"], {labor: "0.5"})
                send(state, job)
                domain.draft_retainage_release(state, job["id"], None, "substantial")
                rel = draft(job)
                sign_co(state, job, cents)
                self.assertIs(draft(job), rel)
                rows_agree(self, job, rel)


class ChangeOrderSignedUnderADraftTests(unittest.TestCase):
    def test_page_one_and_the_sheet_agree(self):
        for cents, gross in ((100_000, 500_000), (-50_000, 450_000)):
            with self.subTest(cents=cents):
                state, job, labor, _materials = schedule_job(retainage=10)
                domain.record_sov_progress(state, job["id"], {labor: "0.5"}, notes="North wall")
                number = draft(job)["number"]
                sign_co(state, job, cents)
                d = draft(job)
                self.assertEqual((d["number"], d["gross_cents"], d["progress_notes"]), (number, gross, "North wall"))
                rows_agree(self, job, d)
                rows_agree(self, job, send(state, job))

    def test_one_signed_after_it_went_is_on_the_sheet_once_revised(self):
        for cents in (100_000, -50_000):
            with self.subTest(cents=cents):
                state, job, labor, _materials = schedule_job(retainage=10)
                domain.record_sov_progress(state, job["id"], {labor: "0.5"})
                inv = send(state, job)
                sign_co(state, job, cents)
                rows_agree(self, job, inv)   # as sent, without it
                domain.revise_sent_pay_app(state, job["id"], inv["id"], "Quantity on line 1")
                self.assertEqual((len(inv["sov_sheet"]), inv["gross_cents"]), (3, 500_000))
                rows_agree(self, job, inv)

    def test_amounts_typed_on_the_draft_stay(self):
        for cents, gross in ((100_000, 300_000), (-50_000, 250_000)):
            with self.subTest(cents=cents):
                state, job, labor, _materials = schedule_job(retainage=10)
                domain.record_sov_progress(state, job["id"], {labor: "0.5"})
                domain.set_payapp_amounts(state, job["id"], {labor: "3000"})
                domain.set_payapp_retainage(state, job["id"], "5")
                sign_co(state, job, cents)
                d = draft(job)
                self.assertEqual((d["sov_overrides"], d["gross_cents"], d["retainage_pct_override"]), ({labor: 300_000}, gross, 5))
                rows_agree(self, job, d)

    def test_a_credit_larger_than_the_typed_amounts_waits(self):
        """Drafted again, the draft would have gone back to the suggested amounts: $5,000, not the $300 typed."""
        state, job, labor, _materials = schedule_job(retainage=10)
        domain.record_sov_progress(state, job["id"], {labor: "0.5"})
        domain.set_payapp_amounts(state, job["id"], {labor: "300"})
        sign_co(state, job, -50_000)
        d = draft(job)
        self.assertEqual((d["sov_overrides"], d["gross_cents"]), ({labor: 30_000}, 30_000))
        self.assertIn("comes off the next pay app", audits(state, "draft_kept")[0])
        rows_agree(self, job, d)
        send(state, job)
        domain.record_sov_progress(state, job["id"], {labor: "0.6"})
        nxt = draft(job)
        self.assertEqual(nxt["gross_cents"], 600_000 - 30_000 - 50_000)
        rows_agree(self, job, nxt)

    def test_a_credit_that_leaves_nothing_sets_the_draft_aside(self):
        state, job, labor, _materials = schedule_job(retainage=10)
        domain.record_sov_progress(state, job["id"], {labor: "0.01"})
        number = draft(job)["number"]
        sign_co(state, job, -50_000)
        self.assertFalse([i for i in job["invoices"] if i["status"] in domain.DRAFT_STATUSES])
        domain.record_sov_progress(state, job["id"], {labor: "0.2"})
        d = draft(job)
        self.assertEqual((d["number"], d["gross_cents"]), (number, 150_000))
        rows_agree(self, job, d)

    def test_a_draft_the_client_has_keeps_its_amount(self):
        state, job, labor, _materials = schedule_job(retainage=10)
        domain.record_sov_progress(state, job["id"], {labor: "0.5"})
        d = draft(job)
        d["pencil_status"], d["pencil_sent_at"] = "sent", d["created_at"]
        sign_co(state, job, -50_000)
        self.assertIs(draft(job), d)
        self.assertEqual(d["gross_cents"], 500_000)
        rows_agree(self, job, d)


def paid_and_released():
    """PA-01 for all of Labor and half of Materials, paid, then a release draft of the $1,250 held."""
    state, job, labor, materials = schedule_job(retainage=10)
    domain.record_sov_progress(state, job["id"], {labor: "1", materials: "50"})
    inv = send(state, job)
    domain.match_payment(state, job["id"], inv["amount_cents"], "CHK-1")
    domain.draft_retainage_release(state, job["id"], None, "substantial")
    return state, job, draft(job), materials


class ReleaseDraftLeftAloneTests(unittest.TestCase):
    def test_a_new_retainage_percent_leaves_the_release(self):
        state, job, rel, _materials = paid_and_released()
        domain.edit_job(state, job["id"], {"retainage_pct": 5}, "Sam")
        self.assertIs(draft(job), rel)
        self.assertEqual((job["retainage_pct"], rel["amount_cents"]), (5, 125_000))
        said = audits(state, "edit_job")[-1]
        self.assertIn(f"{rel['number']}, a retainage release, left as it was", said)
        self.assertNotIn("drafted again", said)

    def test_an_unsigned_change_order_waits_for_the_next_progress_pay_app(self):
        state, job, rel, materials = paid_and_released()
        domain.add_change_order(state, job["id"], "Extra", 100_000)
        co = job["change_orders"][-1]
        domain.include_change_order(state, job["id"], co["id"])
        self.assertIn("next progress pay app", audits(state, "include_co")[-1])
        self.assertNotIn("unsigned CO 1 on PA", audits(state, "include_co")[-1])
        self.assertFalse([b for b in domain.blocker_items(job) if b["kind"] == "co"])
        send(state, job)
        self.assertEqual(rel["status"], "sent")
        domain.record_sov_progress(state, job["id"], {materials: "60"})
        self.assertIn(co["id"], [l.get("co_id") for l in draft(job)["lines"]])
        self.assertTrue([b for b in domain.blocker_items(job) if b["kind"] == "co"], "it waits for the signature there")

    def test_it_can_be_withdrawn_and_keeps_a_release_from_being_the_final_one(self):
        state, job, _rel, _materials = paid_and_released()
        domain.add_change_order(state, job["id"], "Extra", 100_000)
        co = job["change_orders"][-1]
        domain.include_change_order(state, job["id"], co["id"])
        self.assertIn("CO 1 is not signed", domain.still_open(job, draft(job)))
        domain.withdraw_change_order(state, job["id"], co["id"])
        self.assertEqual(co["status"], "withdrawn")


def finished(by_release):
    """A finished job whose $1,500 retainage came in, on a release pay app or recorded on its own."""
    state, job, _labor, _materials = schedule_job(retainage=10)
    domain.mark_done(state, job["id"])
    last = send(state, job)
    domain.match_payment(state, job["id"], last["amount_cents"], "CHK-1", invoice_id=last["id"])
    for item in job["closeout_packet"]:
        domain.resolve_packet_item(state, job["id"], item["id"], reason="In the binder")
    if by_release:
        domain.draft_retainage_release(state, job["id"], None, "substantial")
        rel = send(state, job)
        domain.match_payment(state, job["id"], 150_000, "CHK-2", invoice_id=rel["id"])
    else:
        domain.record_retainage_payment(state, job["id"], 150_000, "CHK-2")
    return state, job


class RetainageReceivedTests(unittest.TestCase):
    def test_both_ways_of_collecting_it_read_the_same(self):
        for by_release in (True, False):
            with self.subTest(by_release=by_release):
                state, job = finished(by_release)
                self.assertEqual(metrics.compute(state)["retainage_collected_cents"], 150_000)
                self.assertEqual(domain.job_stage(job)["key"], "retainage_released")
                text = job_archive.summary_text(state, job)
                self.assertIn("Received: $15,000.00\n", text)
                self.assertIn("Retainage released: $1,500.00\n", text)

    def test_a_job_that_never_held_any_isnt_released(self):
        state, job, _labor, _materials = schedule_job(retainage=0)
        domain.mark_done(state, job["id"])
        last = send(state, job)
        domain.match_payment(state, job["id"], last["amount_cents"], "CHK-1")
        self.assertEqual(domain.job_stage(job)["key"], "work_done")

    def test_the_exports_agree_on_what_was_received(self):
        for by_release in (True, False):
            with self.subTest(by_release=by_release):
                state, job = finished(by_release)
                head, row = exports.jobs_rows(state)
                paid = sum(float(r[5]) for r in exports.payments_rows(state)[1:])
                self.assertEqual((row[head.index("Received")], paid), ("15000.00", 15_000.0))
                self.assertEqual(financials.compute(state)["collected_12m_cents"], domain.job_money(job)["collected_cents"])


class MoneyParsingTests(unittest.TestCase):
    def test_a_minus_after_the_figure_is_money_out(self):
        for raw, cents in (("1,250.00-", -125_000), ("$500.00-", -50_000), ("-500.00", -50_000), ("(500.00)", -50_000), ("$1,250.00", 125_000),
                           ("(500.00", None), ("500.00)", None), ("--500", None), ("-500-", None), ("(-500)", None), ("-", None), ("()", None)):
            with self.subTest(raw=raw):
                self.assertEqual(qbo_csv._cents(raw), cents)

    def test_a_refund_row_is_left_out_and_said(self):
        out = qbo_csv.parse('Date,Num,Customer,Amount\n12/01/2026,1001,Jones Family,"1,250.00-"\n12/02/2026,1002,Jones Family,500.00\n')
        self.assertEqual([r["amount_cents"] for r in out["rows"]], [50_000])
        self.assertIn("is not money received", out["warnings"][0])

    def test_a_pasted_schedule_row_doesnt_take_another_cell_for_it(self):
        """The rate "500.00-" was passed over and the quantity, 1, read as a $1.00 rate."""
        out = sov.parse_rows("Labor\t1\tLS\t500.00-")
        self.assertEqual(out["lines"], [])
        self.assertIn("500.00-", out["warnings"][0])


class EarlierPayAppTests(unittest.TestCase):
    def credit_job(self):
        state, job, labor, _materials = schedule_job(retainage=0)
        sign_co(state, job, -50_000, "Deduct")
        return state, job, labor, next(l["id"] for l in sov.lines(job) if l.get("co_id"))

    def enter(self, state, job, *apps):
        domain.import_earlier_payapps(state, job["id"], {"payapps": [
            {"number": str(n), "period_to": DAY, "lines": lines, "paid": "0"} for n, lines in enumerate(apps, start=1)]})

    def test_an_earlier_pay_app_cant_be_revised(self):
        state, job, labor, _materials = schedule_job(retainage=10)
        self.enter(state, job, {labor: {"pct": "20"}})
        one = domain.imported_invoices(job)[0]
        with self.assertRaises(domain.GateError) as ctx:
            domain.revise_sent_pay_app(state, job["id"], one["id"], "Fix it")
        self.assertIn("billed before Duracash", str(ctx.exception))
        self.assertEqual(one["status"], "sent")

    def test_a_credit_is_taken_within_its_amount(self):
        for spec in ({"to_date": "300"}, {"to_date": "-900"}, {"amount": "-500.01"}):
            with self.subTest(spec=spec):
                state, job, labor, credit = self.credit_job()
                with self.assertRaises(domain.GateError) as ctx:
                    self.enter(state, job, {labor: {"pct": "50"}, credit: spec})
                self.assertIn("is a credit", ctx.exception.blockers[0])
        state, job, labor, credit = self.credit_job()
        with self.assertRaises(domain.GateError):   # and what was taken doesn't come back
            self.enter(state, job, {labor: {"pct": "50"}, credit: {"to_date": "-400"}}, {labor: {"pct": "60"}, credit: {"to_date": "-100"}})

    def test_the_rest_of_a_part_taken_credit_shows_this_period(self):
        state, job, labor, credit = self.credit_job()
        self.enter(state, job, {labor: {"pct": "50"}, credit: {"pct": "50"}})
        rows_agree(self, job, domain.imported_invoices(job)[0])
        domain.record_sov_progress(state, job["id"], {labor: "0.6"})
        d = draft(job)
        c = sov.sheet_columns(next(e for e in d["sov_sheet"] if e["line_id"] == credit))
        self.assertEqual((c["previous"], c["this_period"], c["to_date"], d["gross_cents"]), (-25_000, -25_000, -50_000, 75_000))
        rows_agree(self, job, d)

    def test_totals_to_date_of_nothing_are_refused(self):
        """Every line at $0 made a $0 pay app that read Paid."""
        state, job, labor, materials = schedule_job(retainage=10)
        with self.assertRaises(domain.GateError):
            domain.import_earlier_payapps(state, job["id"], {"summary": {"number": "3", "period_to": DAY, "lines": {labor: {"to_date": "0"}, materials: {"to_date": "0"}}, "paid": "0"}})
        self.assertEqual(job["invoices"], [])


class ScheduleUnderARevisionTests(unittest.TestCase):
    def test_it_stays_fixed_while_the_client_holds_the_pay_app(self):
        state, job, labor, _materials = schedule_job(retainage=10)
        domain.record_sov_progress(state, job["id"], {labor: "0.5"})
        inv = send(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Quantity on line 1")
        with self.assertRaises(domain.GateError) as ctx:
            domain.save_sov(state, job["id"], [{"description": "Other work", "quantity": "1", "unit": "LS", "rate": "15000"}], "")
        self.assertIn("fixed once a pay app has been sent", str(ctx.exception))
        view = domain._sov_view(job)
        self.assertEqual((view["editable"], view["sent"]), (False, inv["number"]))
        domain.record_sov_progress(state, job["id"], {labor: "0.4"})   # what revising is for still works
        self.assertEqual(draft(job)["gross_cents"], 400_000)
        self.assertFalse(domain._sov_view(job)["editable"], "drafted again, it is still the one they hold")


class SameAmountTwiceTests(unittest.TestCase):
    def test_taking_two_as_one_is_said_on_the_job(self):
        state, job, inv, payment = pushed_and_part_paid()
        report = qbo_sync.apply_payments(state, [payment], "QuickBooks")
        self.assertEqual((report["already"][0]["number"], report["already"][0]["day"]), (inv["number"], inv["sent_at"][:10]))
        said = [a["detail"] for a in state["audit"] if a["action"] == "qbo_synced" and a["job_id"] == job["id"]]
        self.assertEqual(len(said), 1)
        self.assertIn("If they are two payments, record the other one", said[0])


if __name__ == "__main__":
    unittest.main()
