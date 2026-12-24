"""Payments against the truth (the fourth review, Dec 24): months of one client's checks, typed the way
people type them and read from a file and from QuickBooks, against a ledger of what really came in.
Two rules: no row is ticked for the person when a payment recorded could be the same money, and
someone who does exactly what each line of the sync says ends with the right ledger.
Fixed seeds; LEDGER_RUNS=5000 runs far more."""

import os
import random
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import qbo
import qbo_sync
from test_money import new_job, new_state, send_open
from test_payment_taken_off import Clock, off

RUNS = int(os.environ.get("LEDGER_RUNS", "500"))
FULL = 360_000
WORDS = ("ACH", "wire", "Check", "Draw 1", "")


class Ledger(unittest.TestCase):
    """Pay apps of $3,600.00 each on one client's one or two jobs, each in QuickBooks, and helpers."""

    def setUp(self):
        self.clock = Clock()
        patch = mock.patch.object(domain, "utcnow", self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.start(3, 1)

    def start(self, apps=2, jobs=1):
        self.clock.__init__()
        self.state, self.apps = new_state(), []   # (job, pay app)
        self.jobs = [new_job(self.state, contract=4_000_000, retainage=10, name=name) for name in ("Pine kitchen", "Elm porch")[:jobs]]
        self.job, self.id = self.jobs[0], self.jobs[0]["id"]
        for job in self.jobs:
            for k in range(apps):
                domain.record_progress(self.state, job["id"], 400_000 * (k + 1))
                send_open(self.state, job)
            for inv in job["invoices"]:
                self.apps.append((job, inv))
                inv["qbo"] = {"invoice_id": str(900 + len(self.apps))}
                inv["sent_on"] = (date(2026, 7, 21) + timedelta(days=30 * len(self.apps))).isoformat()   # a month apart, before its own check
        self.client = self.state["payers"][0]["name"]

    def number(self, n):
        return self.apps[n][1]["number"]

    def type(self, n, cents, ref, day, separate=False):
        job, inv = self.apps[n]
        domain.match_payment(self.state, job["id"], cents, ref, "Ana", invoice_id=inv["id"], received_on=day, separate=separate)
        return job["payments"][-1]

    def on(self, n):
        job, inv = self.apps[n]
        return [p for p in job["payments"] if p["invoice_id"] == inv["id"]]

    def held(self):
        return [sum(p["amount_cents"] for p in self.on(n)) for n in range(len(self.apps))]

    def qb(self, pid, ref, day, *parts, credit=0, total=None):
        """A QuickBooks payment: parts are (which pay app, cents); none is a payment on no invoice."""
        out = {"Id": pid, "TxnDate": day, "TotalAmt": (sum(c for _n, c in parts) - credit if total is None else total) / 100, "CustomerRef": {"name": self.client},
               "Line": [{"Amount": c / 100, "LinkedTxn": [{"TxnId": self.apps[n][1]["qbo"]["invoice_id"], "TxnType": "Invoice"}]} for n, c in parts]}
        return {**out, "PaymentRefNum": ref} if ref else out

    def sync(self, *payments):
        return qbo_sync.apply_payments(self.state, list(payments), "QuickBooks")

    def rows(self, *rows):
        """Rows of a file: (day, number, cents, memo)."""
        return qbo.propose(self.state, [{"line": n + 2, "date": day, "ref": ref, "customer": self.client, "amount_cents": cents, "memo": memo} for n, (day, ref, cents, memo) in enumerate(rows)])

    def read(self, *payments):
        return qbo.propose(self.state, qbo.payment_rows(list(payments), [{"Id": i["qbo"]["invoice_id"], "DocNumber": i["number"]} for _j, i in self.apps]))

    def record(self, row, picked=None):
        """A row recorded as the import does it (server.py, payments-apply): ticked, or its pay app picked."""
        to = picked or row
        job = next(j for j in self.jobs if j["id"] == to["job_id"])
        domain.match_payment(self.state, job["id"], row["amount_cents"], row["ref"], "Ana", invoice_id=to["invoice_id"], received_on=row["date"], qbo_payment_id=row.get("qbo_id"),
                             qbo_total_cents=row.get("qbo_total_cents"), separate=bool(picked and row.get("told")), path="apply")
        if picked and row.get("qbo_id"):
            job["payments"][-1]["qbo_chosen"] = True
        return job["payments"][-1]

    def off(self, n, p=None):
        off(self.state, self.apps[n][0], p or self.on(n)[-1])


class FourthReviewTests(Ledger):
    # 1. A row that names no pay app never lands on the next month's.
    def test_a_word_against_a_number_is_named_and_not_ticked(self):
        for typed, ref in [(w, "2207") for w in WORDS + ("deposit", "PA-01", "2270", "Check 2207")] + [("8834412", ""), ("wire", "ACH"), ("ACH", "wire"), ("ACH", "ACH")]:
            for jobs in (1, 2):
                with self.subTest(typed=typed, ref=ref, jobs=jobs):
                    self.start(3 - jobs, jobs)
                    self.type(0, FULL, typed, "2026-10-05")
                    for row in (*self.rows(("2026-10-06", ref, FULL, "")), *self.read(self.qb("1", ref, "2026-10-06", total=FULL))):
                        self.assertIn(row["status"], ("no match", "already recorded"), row["reason"])
                        self.assertIsNone(row["invoice_id"])
                        if row["status"] == "no match":
                            self.assertIn(f"dated 2026-10-05 is already recorded on Pine kitchen, {self.number(0)}", row["reason"])
                            self.assertTrue(row["told"] and row["candidates"])

    def test_a_payment_typed_weeks_late_is_named_too(self):
        for typed in WORDS + ("2270",):
            with self.subTest(typed=typed):
                self.start()
                self.type(0, FULL, typed, "2026-10-20")
                (row,) = self.rows(("2026-10-06", "2207", FULL, ""))
                self.assertEqual((row["status"], row["invoice_id"]), ("no match", None), row["reason"])
                self.assertIn("dated 2026-10-20 is already recorded", row["reason"])

    def test_a_part_payment_typed_late_on_the_pay_app_the_row_names_is_named(self):
        self.type(0, 100_000, "ACH", "2026-10-20")
        (row,) = self.rows(("2026-10-06", "2207", 100_000, self.number(0)))
        self.assertEqual(row["status"], "no match", row["reason"])
        (said,) = self.sync(self.qb("1", "2207", "2026-10-06", (0, 100_000)))["problems"]
        self.assertIn("$1,000.00 (ACH) of Oct 20, 2026 is recorded here", said["error"])
        self.assertEqual(self.held(), [100_000, 0, 0])

    def test_rows_that_name_an_open_pay_app_and_next_months_stay_ticked(self):
        self.type(0, FULL, "ACH", "2026-10-05")
        for rows in ([("2026-10-06", "2207", FULL, self.number(1))], [("2026-11-06", "2301", FULL, "")], [("2026-11-06", "ACH", FULL, "")]):
            (row,) = self.rows(*rows)
            self.assertEqual((row["status"], row["number"]) if rows[0][3] else row["status"], ("match", self.number(1)) if rows[0][3] else "pick one", row["reason"])
        self.start(2)
        self.type(0, FULL, "ACH", "2026-10-05")
        rows = self.rows(("2026-10-06", "2207", FULL, ""), ("2026-11-06", "2301", FULL, ""))
        self.assertEqual([r["status"] for r in rows], ["no match", "match"])

    # 2. A row that names a pay app that isn't open is no other pay app's.
    def test_a_row_naming_a_pay_app_that_is_not_open_ticks_nothing(self):
        def paid():
            self.type(0, FULL, "", "2026-08-01")
        def short():
            self.type(0, 300_000, "", "2026-08-01")
            domain.settle_short_pay(self.state, self.id, self.apps[0][1]["id"], "Backcharge", "Sam")
        def closed():
            self.apps[0][0]["closed"] = True
        def draft():
            self.apps[0][1].update(status="draft", revisions=[{}])
        def fresh():
            self.apps[0][1]["status"] = "draft"
        for state, words in ((paid, "is already paid here"), (short, "was settled with a short pay here"), (closed, "is on a finished job"), (draft, "is back to a draft for revision"),
                             (fresh, "is a draft here, not sent yet"), (lambda: self.apps[0][1].update(status="void"), "was pulled back or deleted here")):
            with self.subTest(words=words):
                self.start(1, 2)
                state()
                for row in (*self.rows(("2026-10-06", "2207", FULL, self.number(0))), *self.read(self.qb("1", "2207", "2026-10-06", (0, FULL)))):
                    self.assertEqual((row["status"], row["invoice_id"]), ("no match", None), row["reason"])
                    self.assertIn(f"{self.number(0)} {words}", row["reason"])
                    self.assertEqual([c["number"] for c in row["candidates"]], [self.number(1)])

    # 3. A word is no check number.
    def test_a_word_used_every_month_is_not_asked_about(self):
        self.type(0, FULL, "ACH", "2026-10-05")
        self.type(1, 60_000, "ACH", "2026-11-25")
        self.type(1, 300_000, "ACH", "2026-12-24")
        self.type(2, FULL, "ACH", "2027-01-24")
        self.assertEqual([p["reference"] for p in self.job["payments"]], ["ACH", f"ACH {self.number(1)}", f"ACH {self.number(1)} (2)", f"ACH {self.number(2)}"])
        with self.assertRaises(domain.GateError) as said:   # the same amount days apart still is
            self.start(2), self.type(0, FULL, "ACH", "2026-10-05"), self.type(1, FULL, "ACH", "2026-10-07")
        self.assertTrue(said.exception.extra.get("same_payment"))

    def test_a_file_of_monthly_ach_draws_is_recorded(self):
        months = [("2026-10-06", "ACH", FULL, self.number(0)), ("2026-11-05", "ACH", FULL, self.number(1)), ("2026-12-04", "ACH", FULL, self.number(2))]
        for row in self.rows(*months):
            self.assertEqual(row["status"], "match")
            self.record(row)
        self.assertEqual((self.held(), {r["status"] for r in self.rows(*months)}), ([FULL] * 3, {"already recorded"}))

    def test_one_check_number_with_another_amount_is_still_asked_about(self):
        self.type(0, FULL, "2207", "2026-10-05")
        for ref in ("2207", "CHK 2207"):
            if ref == "2207":
                with self.assertRaises(domain.GateError) as said:
                    self.type(1, 60_000, ref, "2026-10-05")
                self.assertTrue(said.exception.extra.get("same_payment"))

    def test_the_sync_records_an_ach_beside_one_typed(self):
        self.type(0, 100_000, "ACH", "2026-10-05")
        report = self.sync(self.qb("1", "ACH", "2026-10-05", (0, 100_000)), self.qb("2", "ACH", "2026-11-05", (1, FULL)), self.qb("3", "ACH", "2026-11-20", (0, 50_000)))
        self.assertEqual((report["problems"], self.held()), ([], [150_000, FULL, 0]))
        self.start(3)
        self.type(0, 100_000, "ACH", "2026-10-05")
        report = self.sync(self.qb("3", "ACH", "2026-11-20", (0, 50_000)))   # the first isn't in QuickBooks yet
        self.assertEqual((report["problems"], self.held()), ([], [150_000, 0, 0]))

    def test_the_sync_asks_about_one_check_number_with_another_amount_on_another_pay_app(self):
        check = self.qb("1", "2207", "2026-10-06", (1, FULL))
        self.type(0, 100_000, "CHK 2207", "2026-10-05"), self.type(0, 50_000, "2207", "2026-10-05", separate=True)
        for _ in range(2):
            (said,) = self.sync(check)["problems"]
            self.assertIn(f"is recorded on {self.number(0)} here. If it is one payment, take it off {self.number(0)}, then sync again", said["error"])
            self.off(0, next(p for p in self.on(0) if f"({p['reference']})" in said["error"]))
        self.assertEqual((self.sync(check)["problems"], self.held()), ([], [0, FULL, 0]))
        self.start(3)   # a check split over two pay apps, one part typed
        self.type(0, 100_000, "2207", "2026-10-05")
        self.assertEqual((self.sync(self.qb("1", "2207", "2026-10-06", (0, 100_000), (1, FULL)))["problems"], self.held()), ([], [100_000, FULL, 0]))

    # 4. What the sync says to do is what puts it right.
    def test_what_the_sync_says_to_do_puts_it_right(self):
        check = self.qb("1", "2207", "2026-10-06", (0, 100_000))
        for ref, day in (("2270", "2026-10-06"), ("2207", "2026-10-20"), ("2207/88123", "2026-10-06"), ("ACH", "2026-10-20")):
            with self.subTest(ref=ref, day=day):
                self.start(3)
                self.type(0, 100_000, ref, day)
                (said,) = self.sync(check)["problems"]
                self.assertIn("If they are one payment, take that one off, then record it as 2207 on Oct 6, 2026 with Record a payment", said["error"])
                self.assertNotIn("sync again", said["error"])
                self.off(0)
                (said,) = self.sync(check)["problems"]   # a sync in between
                self.assertIn("If this payment did come in, the same one or another, use Record it again under Payments", said["error"])
                self.type(0, 100_000, "2207", "2026-10-06")
                report = self.sync(check)
                self.assertEqual((report["problems"], report["recorded"], self.held()), ([], [], [100_000, 0, 0]))
                self.start(3)   # the other way: Record it again after that sync
                self.type(0, 100_000, ref, day)
                self.sync(check), self.off(0), self.sync(check)
                domain.record_payment_again(self.state, self.id, self.job["payments_taken_off"][0]["id"], "Sam")
                self.assertEqual((self.sync(check)["problems"], self.held(), self.on(0)[0]["reference"]), ([], [100_000, 0, 0], "2207"))
        self.start(3)
        self.type(0, 90_000, "2207", "2026-10-06")
        self.assertIn("take that one off, then sync again", self.sync(check)["problems"][0]["error"])
        self.off(0), self.sync(check)
        self.assertEqual((self.held(), self.sync(check)["problems"]), ([100_000, 0, 0], []))

    # 5. More typed than came in is said, though the pay app reads Paid.
    def test_more_typed_than_quickbooks_shows_on_a_paid_pay_app_is_said(self):
        for credit in (0, 10_000):
            with self.subTest(credit=credit):
                self.start(3)
                check = self.qb("1", "2207", "2026-10-06", (0, 350_000 + credit), credit=credit)
                self.type(0, FULL, "CHK 2207", "2026-10-06")
                for _ in range(2):
                    said = self.sync(check)["problems"]
                    self.assertEqual(len(said), 1)
                    self.assertIn("QuickBooks shows $3,500.00 (2207, Oct 6, 2026), and $3,600.00 (CHK 2207) is recorded here", said[0]["error"])
                    self.assertEqual("$100.00 more was a credit in QuickBooks, not money in" in said[0]["error"], bool(credit))
                self.off(0)
                said = self.sync(check)["problems"]
                self.assertEqual((self.held(), len(said)), ([350_000, 0, 0], 1 if credit else 0))

    def test_a_credit_over_two_paid_pay_apps_typed_as_money_is_said(self):
        self.type(0, FULL, "2207", "2026-10-06"), self.type(1, FULL, "2207", "2026-10-06", separate=True)
        said = self.sync(self.qb("1", "2207", "2026-10-06", (0, FULL), (1, FULL), credit=10_000))["problems"]
        self.assertTrue(any("was a credit in QuickBooks, not money in" in x["error"] for x in said), said)

    def test_what_was_typed_right_on_a_paid_pay_app_is_quiet(self):
        self.type(0, 200_000, "4471", "2026-10-05"), self.type(0, 160_000, "4471 b", "2026-10-07", separate=True)
        report = self.sync(self.qb("1", "4471", "2026-10-05", (0, 200_000)), self.qb("2", "4471", "2026-10-07", (0, 160_000)))
        self.assertEqual(report["problems"], [])
        self.start()   # one check typed in two parts
        self.type(0, 200_000, "2207", "2026-10-05"), self.type(0, 160_000, "2207", "2026-10-05", separate=True)
        self.assertEqual(self.sync(self.qb("1", "2207", "2026-10-05", (0, FULL)))["problems"], [])


class FifthReviewTests(Ledger):
    """Money held twice by another door: typed on the next pay app, retainage, and earlier pay apps."""

    def asks(self, run):
        with self.assertRaises(domain.GateError) as said:
            run(False)
        self.assertTrue(said.exception.extra.get("same_payment"), said.exception)
        return str(said.exception)

    # 1. Typed again on the next pay app.
    def test_one_already_recorded_and_typed_on_the_other_pay_app_is_asked_about(self):
        for jobs in (1, 2):
            for first in ("sync", "file", "typed"):
                for ref in ("", "ACH", "check", "2270", "2207", "2307", "227"):
                    with self.subTest(jobs=jobs, first=first, ref=ref):
                        self.start(3 - jobs, jobs)
                        if first == "sync":
                            self.sync(self.qb("1", "2207", "2026-10-06", (0, FULL)))
                        elif first == "typed":
                            self.type(0, FULL, "2207", "2026-10-06")
                        else:
                            self.record(self.rows(("2026-10-06", "2207", FULL, self.number(0)))[0])
                        self.assertIn(f"$3,600.00 (2207) of Oct 6, 2026 is already recorded on {self.number(0)}", self.asks(lambda sep: self.type(1, FULL, ref, "2026-10-07", sep)))
                        self.type(1, FULL, ref, "2026-10-07", separate=True)
                        self.assertEqual(self.held(), [FULL, FULL])

    def test_two_checks_in_one_week_and_next_months_are_not_asked_about(self):
        for ref, day in (("2208", "2026-10-06"), ("8834", "2026-10-08"), ("ACH", "2026-11-05"), ("", "2026-11-05"), ("2270", "2026-11-05")):
            with self.subTest(ref=ref, day=day):
                self.start(2)
                self.type(0, FULL, "2207", "2026-10-06"), self.type(1, FULL, ref, day)
                self.assertEqual(self.held(), [FULL, FULL])

    # 2. Typed on the wrong pay app, and QuickBooks has it on the right one.
    def test_the_sync_says_one_typed_on_the_wrong_pay_app(self):
        for typed, ref in (("", ""), ("ACH", "ACH"), ("ACH", "2207"), ("", "2207"), ("2270", "2207"), ("2207", "2207")):
            with self.subTest(typed=typed, ref=ref):
                self.start(2)
                self.type(1, FULL, typed, "2026-10-06")
                check = self.qb("1", ref, "2026-10-06", (0, FULL))
                (said,) = self.sync(check)["problems"]
                self.assertIn(f"If it is one payment, take it off {self.number(1)}, then sync again. If they are two, record this one with Record a payment.", said["error"])
                self.assertEqual(self.held(), [0, FULL])
                self.off(1)
                self.assertEqual((self.sync(check)["problems"], self.held()), ([], [FULL, 0]))

    def test_two_real_payments_quickbooks_shows_are_recorded_with_no_word(self):
        for ref in ("ACH", ""):   # the other pay app is paid, so its payment is never given its QuickBooks id
            for typed in ("ACH", ""):
                with self.subTest(ref=ref, typed=typed):
                    self.start(2)
                    self.type(1, FULL, typed, "2026-10-06")
                    report = self.sync(self.qb("1", ref, "2026-10-06", (0, FULL)), self.qb("2", ref, "2026-10-06", (1, FULL)))
                    self.assertEqual((report["problems"], self.held()), ([], [FULL, FULL]))

    # 3. Retainage recorded with Record retainage paid.
    def with_retainage(self, ref="2230", cents=FULL):
        self.start(2)
        job = new_job(self.state, contract=9_000_000, retainage=10, name="Oak bath")
        domain.record_progress(self.state, job["id"], 4_000_000)
        big = send_open(self.state, job)
        domain.match_payment(self.state, job["id"], big["amount_cents"], "1001", "Ana", invoice_id=big["id"], received_on="2026-04-01")
        big["sent_at"] = "2026-03-01T15:00:00+00:00"
        self.clock.at = self.clock.at.fromisoformat("2026-10-08T15:00:00+00:00")
        domain.record_retainage_payment(self.state, job["id"], cents, ref, "Ana")
        return job

    def test_retainage_recorded_is_known_to_every_path(self):
        self.with_retainage()
        for row in (*self.rows(("2026-10-06", "2230", FULL, "")), *self.read(self.qb("1", "2230", "2026-10-06", total=FULL))):
            self.assertEqual((row["status"], row["invoice_id"]), ("already recorded", None), row["reason"])
            self.assertIn("is already recorded as retainage on Oak bath", row["reason"])
        for ref in ("", "ACH", "2203"):
            (row,) = self.rows(("2026-10-06", ref, FULL, ""))
            self.assertEqual((row["status"], row["told"]), ("no match", True), row["reason"])
            self.assertIn("is already recorded as retainage on Oak bath", row["reason"])
        for ref in ("2230", "", "ACH"):
            self.assertIn("$3,600.00 (2230), entered Oct 8, 2026, is already recorded as retainage on Oak bath", self.asks(lambda sep: self.type(1, FULL, ref, "2026-10-06", sep)))
        (said,) = self.sync(self.qb("1", "2230", "2026-10-06", (1, FULL)))["problems"]
        self.assertIn("take it off the retainage there, then sync again", said["error"])
        job = self.jobs[-1] if self.jobs[-1]["name"] == "Oak bath" else next(j for j in self.state["jobs"] if j["name"] == "Oak bath")
        domain.take_off_retainage(self.state, job["id"], job["retainage_payments"][0]["id"], "Recorded on the wrong job", "Sam")
        self.assertEqual((self.sync(self.qb("1", "2230", "2026-10-06", (1, FULL)))["problems"], self.held()), ([], [0, FULL]))

    def test_retainage_with_no_number_reads_well_and_two_jobs_each_keep_theirs(self):
        first = self.with_retainage("")
        self.assertIn("$3,600.00, entered Oct 8, 2026, is already recorded as retainage on Oak bath", self.asks(lambda sep: self.type(1, FULL, "", "2026-10-06", sep)))
        other = new_job(self.state, contract=9_000_000, retainage=10, name="Fir deck")
        domain.record_progress(self.state, other["id"], 4_000_000)
        big = send_open(self.state, other)
        domain.match_payment(self.state, other["id"], big["amount_cents"], "1002", "Ana", invoice_id=big["id"], received_on="2026-04-01")
        self.assertIn("as retainage on Oak bath", self.asks(lambda sep: domain.record_retainage_payment(self.state, other["id"], FULL, "", "Ana", separate=sep)))
        domain.record_retainage_payment(self.state, other["id"], FULL, "", "Ana", separate=True)
        self.assertEqual(first["retainage_payments"][0]["id"], other["retainage_payments"][0]["id"], "ids are each job's own")
        rows = self.rows(("2026-10-06", "", FULL, ""), ("2026-10-07", "", FULL, ""))
        self.assertEqual({r["reason"].split(" as retainage on ")[1].split(".")[0] for r in rows}, {"Oak bath", "Fir deck"})

    # 4. Earlier pay apps with no date paid, or as totals to date.
    def moved_in(self, summary, paid_on, sent="2026-09-01"):
        self.start(1)
        self.state["jobs"].clear(), self.apps.clear()
        job = new_job(self.state, contract=4_000_000, retainage=10)
        self.jobs, self.job, self.id = [job], job, job["id"]
        n = 2 if summary else 1
        body = {"number": str(n), "period_to": "2026-07-31", "paid": str(FULL * n // 100), "paid_on": paid_on, "lines": {"contract": {"to_date": str(4000 * n)}}}
        domain.import_earlier_payapps(self.state, job["id"], {"summary": body} if summary else {"payapps": [body]}, "Ana")
        domain.record_sov_progress(self.state, job["id"], {job["sov"]["lines"][0]["id"]: f"0.{n + 1}"})
        send_open(self.state, job)
        inv = job["invoices"][-1]
        inv["sent_on"], inv["qbo"] = sent, {"invoice_id": "901"}
        self.apps.append((job, inv))
        return inv

    def test_an_old_check_is_never_ticked_on_the_next_pay_app(self):
        for summary in (False, True):
            for paid_on in ("", "2026-08-10"):
                for days in (["2026-08-05"], ["2026-08-31"], ["2026-09-05"], ["2026-07-05", "2026-08-05"]):
                    if days == ["2026-08-31"] and paid_on and not summary or days == ["2026-09-05"] and paid_on:
                        continue   # weeks after the day it was paid
                    with self.subTest(summary=summary, paid_on=paid_on, days=days):
                        inv = self.moved_in(summary, paid_on)
                        self.assertEqual(inv["amount_cents"], FULL)
                        for row in self.rows(*[(day, str(2101 + k), FULL, "") for k, day in enumerate(days)]):
                            self.assertIsNone(row["invoice_id"], row["reason"])
                            self.assertIn(inv["id"], [c["invoice_id"] for c in row["candidates"]])

    def test_later_draws_after_earlier_pay_apps_stay_ticked(self):
        for summary in (False, True):
            inv = self.moved_in(summary, "")
            for day in ("2026-09-28", "2026-11-04"):
                (row,) = self.rows((day, "2301", FULL, ""))
                self.assertEqual((row["status"], row["number"]), ("match", inv["number"]), row["reason"])

    def test_a_row_dated_before_its_pay_app_went_out_says_so(self):
        self.start(1)
        (row,) = self.rows(("2026-08-01", "2101", FULL, ""))
        self.assertEqual((row["status"], row["invoice_id"]), ("no match", None))
        self.assertIn(f"It is dated before {self.number(0)} was sent on Aug 20, 2026", row["reason"])
        (row,) = self.rows(("2026-08-01", "2101", FULL, self.number(0)))
        self.assertEqual(row["status"], "match", "it names it")

    def test_a_row_that_names_its_pay_app_says_where_the_other_one_is(self):
        self.start(2)
        self.type(0, FULL, "ACH", "2026-10-05")
        (row,) = self.rows(("2026-10-06", "2207", FULL, self.number(1)))
        self.assertEqual((row["status"], row["number"]), ("match", self.number(1)))
        self.assertIn(f"$3,600.00 (ACH) of Oct 5, 2026 is already recorded on {self.number(0)}. Untick this one if it is the same money.", row["reason"])
        rows = self.rows(("2026-10-05", "ACH", FULL, self.number(0)), ("2026-10-06", "2207", FULL, self.number(1)))   # the file shows both
        self.assertNotIn("Untick", rows[1]["reason"])


class LastReviewTests(Ledger):
    def test_a_row_that_is_too_much_or_names_two_says_where_the_other_one_is(self):
        note = "$3,600.00 (ACH) of Oct 6, 2026 is already recorded on {}. Leave this one out if it is the same money."
        for how, status in (("file", "too much"), ("read", "too much"), ("two", "pick one")):
            with self.subTest(how=how, status=status):
                self.start(2, 2)
                self.type(2, FULL, "ACH", "2026-10-06")   # the client's other job, by mistake
                if status == "too much":
                    self.type(0, 100_000, "9911", "2026-09-01")
                memo = self.number(0) + (f" {self.number(1)}" if how == "two" else "")
                (row,) = self.read(self.qb("1", "2207", "2026-10-06", (0, FULL))) if how == "read" else self.rows(("2026-10-06", "2207", FULL, memo))
                self.assertEqual((row["status"], row.get("also")), (status, note.format(self.number(2))), row["reason"])

    def test_with_nothing_like_it_there_is_no_note(self):
        self.start(2, 2)
        self.type(0, 100_000, "9911", "2026-09-01")
        for memo in (self.number(0), f"{self.number(0)} {self.number(1)}"):
            (row,) = self.rows(("2026-10-06", "2207", FULL, memo))
            self.assertFalse(row.get("also"), row)


class LedgerHistoryTests(Ledger):
    """Random months, against what really came in."""

    def one(self, seed):
        r = random.Random(seed)
        self.start(*r.choice(((3, 1), (2, 1), (2, 2))))
        checks, whose, log = [], {}, []   # whose: (job, payment id) -> the check it is
        old = self.before(r)   # one the client paid that is no pay app's here to pay: {check}, always recorded
        for n in range(len(self.apps)):   # a draw a month, whole, short by $100 or a credit, or in two parts
            first = date(2026, 9, 6) + timedelta(days=30 * n + r.randint(-3, 3))
            for cents, credit, day in r.choice((((FULL, 0, 0),), ((FULL, 0, 0),), ((350_000, 0, 0),), ((350_000, 10_000, 0),), ((100_000, 0, 0), (100_000, 0, 16)), ((100_000, 0, 0), (260_000, 0, 10)))):
                k = len(checks)
                checks.append({"pid": str(70 + k), "ref": r.choice((str(2207 + 11 * k),) * 4 + ("ACH", "", "4471")), "day": (first + timedelta(days=day)).isoformat(), "n": n, "cents": cents, "credit": credit})
        books = lambda c, linked=True: self.qb(c["pid"], c["ref"], c["day"], total=c["cents"]) if not c["cents"] or c is old else self.qb(c["pid"], c["ref"], c["day"], *([(c["n"], c["cents"] + c["credit"])] if linked else []), **({"credit": c["credit"]} if linked else {"total": c["cents"]}))
        self.books = books

        def key(job, p):
            return job["id"], p["id"]

        def check_of(job, p):
            return next((c for c in checks if c["pid"] == p.get("qbo_payment_id")), None) if p.get("qbo_payment_id") and not p.get("qbo_by_day") else whose.get(key(job, p))

        def recorded(c):
            if c is old:
                return [(None, None)]
            return [(n, p) for n, (job, _i) in enumerate(self.apps) for p in self.on(n) if check_of(job, p) is c]

        def person(what, run, c, n):
            """Someone who knows the checks: another payment only when nothing recorded is this one."""
            for separate in (False, True):
                try:
                    run(separate)
                except domain.GateError as exc:
                    log.append(f"{what} refused: {exc}")
                    if exc.extra.get("same_payment") and not recorded(c) and not separate:
                        continue
                    return False
                log.append(what)
                job = self.apps[n][0]
                whose[key(job, job["payments"][-1])] = c
                return True

        def typed(c):
            n, cents, ref, day, true = c["n"], c["cents"], c["ref"], c["day"], c["ref"].isdigit()
            how = r.random()
            if how < .55:
                ref = r.choice(WORDS + ((f"CHK {ref}", ref) if true else ()))
            elif how < .7 and true:
                ref = r.choice((ref[:2] + ref[3] + ref[2], f"{ref}/88123"))
            if r.random() < .15 and len(self.apps) > 1:   # on the wrong pay app, its number, a word or nothing
                n = r.choice([k for k in range(len(self.apps)) if k != n])
            if n == c["n"] and r.random() < .25:   # the form's own date, weeks later, or the check's
                late = (date.fromisoformat(day) + timedelta(days=r.randint(8, 20))).isoformat()
                # Not on the very days of another check for as much on the pay app: nothing recorded tells those two apart.
                if not any(x is not c and x["n"] == n and x["cents"] == cents and domain.days_apart(x["day"], late) <= 7 for x in checks):
                    day = late
            elif r.random() < .4:
                day = (date.fromisoformat(day) + timedelta(days=r.randint(-3, 5))).isoformat()
            if n == c["n"] and cents == 350_000 and true and ref in (c["ref"], f"CHK {c['ref']}") and day <= (date.fromisoformat(c["day"]) + timedelta(days=5)).isoformat() and r.random() < .5:
                cents = FULL   # the amount the form fills in
            person(f"type {c['pid']} {cents} {ref!r} {day} on {n}", lambda sep: self.type(n, cents, ref, day, sep), c, n)

        def imported(some):
            by_id, named = r.random() < .4, r.random() < .5
            some = some + [old] * (old is not None and r.random() < .7)
            if by_id:
                rows = [(x, c) for c in some for x in self.read(books(c, linked=named))]
                again = self.read(*[books(c, linked=named) for c in some])
            else:
                again = self.rows(*[(c["day"], c["ref"], c["cents"], self.number(c["n"]) if named and c is not old else "") for c in some])
            by_line = {id(x): (some[k] if not by_id else next(c for c in some if c["pid"] == x["qbo_id"])) for k, x in enumerate(again)}
            log.append(f"read {[c['pid'] for c in some]} by_id={by_id} named={named}")
            for x in again:
                c = by_line[id(x)]
                if c is old:
                    self.assertIsNone(x["invoice_id"], f"seed {seed}: an old check is ticked: {x['reason']}\n{log}\n{c}")
                    continue
                open_now = self.apps[c["n"]][1]["status"] in domain.OPEN_FOR_PAYMENT
                if x["invoice_id"]:
                    there = recorded(c)
                    # A row naming an open pay app stays ticked, and says where the other one is: a person unticks it.
                    if there and named and open_now and "Untick this one if it is the same money" in x["reason"]:
                        continue
                    self.assertFalse(there, f"seed {seed}: ticked, and it is recorded: {x['reason']}\n{log}\n{c}\n{there}")
                    if named or by_id and not there:
                        person(f"import {c['pid']}", lambda sep: self.record(x), c, next(n for n, (_j, i) in enumerate(self.apps) if i["id"] == x["invoice_id"]))
                    elif not there and x["invoice_id"] == self.apps[c["n"]][1]["id"]:   # its reader unticks one put on another pay app
                        person(f"import {c['pid']}", lambda sep: self.record(x), c, c["n"])
                elif x["status"] in ("no match", "pick one") and not recorded(c) and r.random() < .5:
                    pick = next((y for y in x["candidates"] if y["invoice_id"] == self.apps[c["n"]][1]["id"]), None)
                    if pick:
                        person(f"pick {c['pid']}", lambda sep: self.record(x, pick), c, c["n"])

        for c in checks:
            if r.random() < .55:
                typed(c)
            if r.random() < .3:
                imported([x for x in r.sample(checks[:checks.index(c) + 1], r.randint(1, checks.index(c) + 1)) if x["cents"]])
            if r.random() < .25:
                shown = [x for x in checks[:checks.index(c) + 1] if r.random() < .8]
                log.append(f"sync {[x['pid'] for x in shown]}")
                self.sync(*[books(x) for x in shown + [old] * (old is not None)])
            if r.random() < .15:   # changed in QuickBooks after it was linked here
                known = [x for x in checks[:checks.index(c) + 1] if x["cents"] > 100_000 and not x["credit"] and any(p.get("qbo_payment_id") == x["pid"] for _n, p in recorded(x))]
                x = r.choice(known) if known else None
                other = next((y for y in known if x and y["n"] != x["n"] and y["cents"] == x["cents"]), None)
                what = r.choice(("less", "void", "swap" if other else "less")) if x else ""
                if what == "swap":
                    x["n"], other["n"] = other["n"], x["n"]
                elif x:
                    x["cents"] = x["cents"] - 20_000 if what == "less" else 0
                log.append(f"change {what} {x and x['pid']}")
        imported([c for c in checks if c["cents"]])
        truth = [sum(c["cents"] for c in checks if c["n"] == n) for n in range(len(self.apps))]
        self.unfinished = []
        for _turn in range(5 * len(checks) + 5):
            shown = r.sample(checks, len(checks))
            report = self.sync(*[books(c) for c in shown + [old] * (old is not None)])
            log.append(f"sync all: {[(x['number'], x['error']) for x in report['problems']]}")
            if not any(self.follow(x, checks, recorded, person, log, r) for x in r.sample(report["problems"], len(report["problems"]))):
                left = [x for x in self.unfinished if not x[1].get("again_at") and not recorded(x[2])]
                if not any(person("again", lambda sep: domain.record_payment_again(self.state, job["id"], p["id"], "Sam", separate=sep), c, n) for job, p, c, n in left):
                    break
        self.assertEqual(self.held(), truth, f"seed {seed}:\n" + "\n".join(log) + f"\n{checks}\n{[(p['reference'], p['amount_cents'], p['matched_at'][:10], p.get('qbo_payment_id')) for n in range(len(self.apps)) for p in self.on(n)]}")
        return log

    def before(self, r):
        """Money of the client's already here that is no open pay app's: an earlier pay app, totals to date or
        retainage, of the same amount as each draw. Its check, as the books have it, or None most of the time."""
        what = r.choice(("",) * 4 + ("dated", "undated", "totals", "totals undated", "retainage"))
        if not what:
            return None
        job = new_job(self.state, contract=9_000_000, retainage=10, name="Oak bath")
        self.jobs.append(job)
        check = {"pid": "60", "ref": r.choice(("2101", "ACH", "")), "day": "2026-08-05", "n": None, "cents": FULL, "credit": 0}
        if what == "retainage":
            domain.record_progress(self.state, job["id"], 4_000_000)
            big = send_open(self.state, job)
            domain.match_payment(self.state, job["id"], big["amount_cents"], "1001", "Ana", invoice_id=big["id"], received_on="2026-04-01")
            check["day"] = (date(2026, 9, 1) + timedelta(days=r.randint(0, 60))).isoformat()
            domain.record_retainage_payment(self.state, job["id"], FULL, r.choice((check["ref"], "ACH", "")), "Ana")
            job["retainage_payments"][-1]["at"] = (date.fromisoformat(check["day"]) + timedelta(days=r.randint(0, 10))).isoformat() + "T15:00:00+00:00"
        else:
            n = 2 if what.startswith("totals") else 1
            body = {"number": str(n), "period_to": "2026-07-31", "paid": str(FULL * n // 100), "paid_on": "" if what.endswith("undated") else "2026-08-07", "lines": {"contract": {"to_date": str(4000 * n)}}}
            domain.import_earlier_payapps(self.state, job["id"], {"summary": body} if n == 2 else {"payapps": [body]}, "Ana")
        return check

    def follow(self, said, checks, recorded, person, log, r):
        """Does what one line of the sync says, word for word. True when it was something to do."""
        n = next(n for n, (job, inv) in enumerate(self.apps) if (job["id"], inv["number"]) == (said["job_id"], said["number"]))
        text = said["error"]
        job, inv = self.apps[n]

        def money(words):
            return int(words.replace("$", "").replace(",", "").replace(".", ""))

        def shown_check(match):
            """The check of (amount) (number, day) on this pay app."""
            number, day = match[1], match[2]
            return [c for c in checks if c["n"] == n and (c["ref"] or "no number") == number and domain._day_words(c["day"]) == day]

        def there(ref, at=n):
            """The payment of that reference, and of the amount the line gives beside it where it gives one."""
            return next((p for p in self.on(at) if p["reference"] == ref and f"{domain.money(p['amount_cents'])} ({ref})" in text), None) or next(p for p in self.on(at) if p["reference"] == ref)

        names = re.search(r"\((.*?), (\w{3} \d+, \d{4})\)", text)
        c = shown_check(names)[0] if names and shown_check(names) else None
        x = re.search(r"and (?:\$[\d,.]+) \((.*?)\)(?: of \w{3} \d+, \d{4})? is recorded here", text)
        if "If one of them is this payment, take that one off" in text:
            mine = [(k, p) for k, p in (recorded(c) if c else []) if f"({p['reference']}) of {domain._day_words(p['matched_at'][:10])}" in text and (k == n or f"on {self.number(k)}" in text)]
            log.append(f"follow: {'one' if mine else 'none'} {text}")
            if not mine:
                return not recorded(c) and person("record this one", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
            self.off(*mine[0])
            return "then sync again" in text or person("record it", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
        if "If they are one payment, take that one off" in text:
            p = there(x[1])
            one = any(q is p for _n, q in recorded(c))
            log.append(f"follow: {'one' if one else 'two'} {text}")
            if one:
                self.off(n, p)
                if "then sync again" not in text:
                    self.assertIn(f"then record it {'as ' + c['ref'] if c['ref'] else 'with no number'} on {domain._day_words(c['day'])} with Record a payment", text)
                    return person("record it", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
                return True
            return not recorded(c) and person("record this one", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
        if "use Record it again under Payments" in text:
            if recorded(c):
                return False
            gone = next(p for p in job["payments_taken_off"] if p.get("qbo_payment_id") == c["pid"] and not p.get("again_at") and f"({p['reference']})" in text and p["invoice_id"] == inv["id"])
            log.append(f"follow: {text}")
            return person("again", lambda sep: domain.record_payment_again(self.state, job["id"], gone["id"], "Sam", separate=sep), c, n)
        at = re.search(r"and (?:(.*?) for the same amount|\$[\d,.]+ \((.*?)\)(?: of \w{3} \d+, \d{4})?) is recorded on (\S+) here\. If it is one payment, take it off", text)
        if at:
            ref, other = at[1] or at[2], at[3]
            at = next(k for k, (j, i) in enumerate(self.apps) if i["number"] == other and any(p["reference"] == ref for p in self.on(k)))
            p = there(ref, at)
            log.append(f"follow: {text}")
            if any(q is p for _n, q in recorded(c)):
                self.off(at, p)
                return True
            return not recorded(c) and person("record this one", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
        if "If it is one payment, leave it as it is." in text or "take it off the retainage there" in text:
            log.append(f"follow: {text}")
            return not recorded(c) and person("record this one", lambda sep: self.type(n, c["cents"], c["ref"], c["day"], sep), c, n)
        if "If something recorded on it here is wrong, take it off" in text:
            wrong = [p for p in self.on(n) if not any(any(q is p for _n, q in recorded(k)) and k["n"] == n for k in checks)]
            for p in wrong:
                self.off(n, p)
            return bool(wrong)
        moved = re.search(r"\((.*?)\) is on (\S+) in QuickBooks now, and on \S+ here. Take it off (\S+), then sync again\.$", text)
        if moved:
            self.off(n, there(moved[1]))
            log.append(f"follow: {text}")
            return True
        void = re.search(r"\((.*?)\) (?:was voided in QuickBooks|has no money in it)", text)
        if void:
            self.off(n, there(void[1]))
            log.append(f"follow: {text}")
            return True
        less = re.search(r"for (.*) now, and .* is recorded here\. .*Take it off \S+, then sync again and use Record it again\.$", text)
        if less:
            log.append(f"follow: {text}")
            p = there(less[1])
            c = next(c for c in checks if c["pid"] == p["qbo_payment_id"])
            self.off(n, p)
            self.sync(*[self.books(c) for c in r.sample(checks, len(checks))])
            self.unfinished.append((job, p, c, n))   # recorded again once what else is wrong there is off
            return True
        if "was a credit" in text:
            return False
        self.fail(f"a line with nothing to do in it: {text}")

    def test_no_row_is_ticked_twice_and_the_syncs_words_end_right(self):
        said = set()
        for seed in range(RUNS):
            said |= {x.split(":")[0].split()[0] for x in self.one(seed)}
        self.assertLessEqual({"type", "read", "import", "pick", "sync", "follow", "record", "again", "change"}, said)


if __name__ == "__main__":
    unittest.main()
