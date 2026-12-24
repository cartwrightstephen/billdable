"""Georgia Prompt Pay Act dates and late interest (prompt_pay.py). The worked examples are the table
in the research (docs/georgia-prompt-pay.md), to the cent and by hand."""

import json
import re
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import payapp_pdf
import prompt_pay
import server
from approve_help import approve_and_send
from domain import profiles
from review_help import reviewed
from test_accounts import ServerCase
from test_packet import new_job, new_state

D = date.fromisoformat
ANSWERS = {"hired": "contractor", "property": "commercial", "owner": "private", "pay_terms": "none"}
OWNER_ANSWERS = {**ANSWERS, "hired": "owner"}


def make(answers=None, cents=2_000_000, sent="2026-02-20", notice=True, client_type="gc", terms_days=None, **inv):
    """One company, one Georgia job, one pay app sent."""
    invoice = {"id": "i1", "number": "PA-01", "status": "sent", "amount_cents": cents, "sent_at": f"{sent}T15:00:00+00:00", "sent_on": sent, "packet": [], **inv}
    if notice:
        invoice["prompt_pay_notice"] = {"text": prompt_pay.NOTICE_LINE, "at": f"{sent}T15:00:00+00:00"}
    job = {"id": "j1", "name": "Oak", "code": "OAK", "payer_id": "p1", "invoices": [invoice], "payments": [], "change_orders": [], "records": [],
           "contract_cents": 10_000_000, "daily_records": [], "assignee_id": "", "address": "1 Oak St, Atlanta, GA 30301",
           "prompt_pay": dict(ANSWERS if answers is None else answers)}
    state = {"company": {"name": "Pine"}, "jobs": [job], "audit": [], "files": [], "daily_records": [], "inbox": [], "tasks": [], "task_assignments": {},
             "payers": [{"id": "p1", "name": "Northline", "ap_email": "ap@n.example", "phone": "(404) 555-0100", "approver": "Sam", "client_type": client_type}]}
    if terms_days:
        state["payers"][0]["payment_terms_days"] = terms_days
    return state, job, invoice


def look(state, today):
    job = state["jobs"][0]
    return prompt_pay.picture(state, job, job["invoices"][0], D(today))


def said(pic):
    return " ".join(pic["reasons"])


class WorkedExamples(unittest.TestCase):
    """The research's table, one test a row."""

    def check(self, paid_on, today, raw, due, late, cents, base=2_000_000, answers=None, notice=True):
        state, job, inv = make(answers, base, sent=paid_on, notice=notice)
        inv["prompt_pay"] = {"received_on" if (answers or ANSWERS)["hired"] == "owner" else "paid_on": paid_on}
        p = look(state, today)
        self.assertEqual((p["statute"]["raw"], p["due"], p["days_late"], p["interest_cents"]), (raw, due, late, cents))
        self.assertEqual((p["status"], p["due_from"]), ("late", "statute"))
        return p

    def test_plain(self):
        p = self.check("2026-03-02", "2026-05-01", "2026-03-12", "2026-03-12", 50, 32_667)
        self.assertFalse(p["statute"]["moved"])
        self.assertEqual(p["statute"]["note"], "")
        self.assertEqual(p["interest_from"], "2026-03-13", "interest starts the day after the due date")

    def test_weekend_and_month_end(self):
        p = self.check("2026-01-21", "2026-03-02", "2026-01-31", "2026-02-02", 28, 20_000)
        self.assertIn("Sat, Jan 31, 2026", p["statute"]["note"], "the 10th day itself is said too")
        self.assertIn("the due date may be Jan 31, 2026", p["statute"]["note"])
        self.assertIn("O.C.G.A. § 1-3-1(d)(3)", p["cites"])

    def test_due_on_the_31st(self):
        self.check("2026-08-21", "2026-10-15", "2026-08-31", "2026-08-31", 45, 74_194, base=5_000_000)

    def test_holiday(self):
        self.check("2027-05-21", "2027-06-16", "2027-05-31", "2027-06-01", 15, 10_000)

    def test_direct_to_the_owner(self):
        p = self.check("2026-04-01", "2026-05-16", "2026-04-16", "2026-04-16", 30, 30_000, base=3_000_000, answers=OWNER_ANSWERS)
        self.assertIn("O.C.G.A. § 13-11-4(a)", p["cites"])

    def test_not_paid_or_date_unknown(self):
        state, job, inv = make()
        p = look(state, "2026-12-01")
        self.assertEqual((p["status"], p["why"]), ("not_started", "Clock not started: enter when they were paid"))
        self.assertNotIn("due", p)
        self.assertNotIn("statute", p)
        self.assertEqual((p["days_late"], p["interest_cents"]), (0, 0))

    def test_no_notice(self):
        p = self.check("2026-03-02", "2026-05-01", "2026-03-12", "2026-03-12", 50, 0, notice=False)
        self.assertIn("$0 under the Act: it needs a notice", p["interest_why"])


class TheMath(unittest.TestCase):
    def test_month_ends_clamp_and_do_not_drift(self):
        self.assertEqual(prompt_pay.add_months(D("2026-08-31"), 1), D("2026-09-30"))
        self.assertEqual(prompt_pay.add_months(D("2026-08-31"), 2), D("2026-10-31"), "counted from the due day, not from Sep 30")
        self.assertEqual(prompt_pay.add_months(D("2027-12-31"), 2), D("2028-02-29"))

    def test_whole_cents_rounded_half_up_and_simple(self):
        due = D("2026-03-12")
        self.assertEqual(prompt_pay.interest_cents(50, due, D("2026-04-12")), 1)       # half a cent
        self.assertEqual(prompt_pay.interest_cents(49, due, D("2026-04-12")), 0)
        self.assertEqual(prompt_pay.interest_cents(1_000_000, due, D("2027-03-12")), 120_000, "12 months is 12%, not compounded")
        self.assertEqual(prompt_pay.interest_cents(1_000_000, due, due), 0)
        self.assertEqual(prompt_pay.interest_cents(1_000_000, due, D("2026-03-13")), 323)    # 10000.00 x 1% / 31
        self.assertEqual(prompt_pay.interest_cents(1_000_000, due, D("2026-04-12"), 1_800, "year"), 15_000)
        self.assertIsInstance(prompt_pay.interest_cents(12_345_678_901, due, D("2026-05-01")), int)


class WhoItCovers(unittest.TestCase):
    def excluded(self, words, answers=None, **kw):
        state, job, inv = make(answers, **kw)
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        p = look(state, "2026-05-01")
        self.assertEqual(p["status"], "excluded")
        self.assertIn(words, p["why"])
        self.assertNotIn("statute", p)
        self.assertNotIn("due", p)
        self.assertEqual(p["interest_cents"], 0)
        self.assertEqual(prompt_pay.dashboard_rows(state, job, D("2026-05-01")), [])
        return state, job

    def test_what_is_left_out_says_why_and_shows_no_figures(self):
        self.excluded("12 or fewer units", {**ANSWERS, "property": "homes_12"})
        self.excluded("under 10,000 people", {**ANSWERS, "owner": "small_local"})
        self.excluded("federal", {**ANSWERS, "owner": "federal"})
        self.excluded("before January 1, 1995", {**ANSWERS, "before_1995": True})

    def test_a_homeowner_is_known_to_be_left_out(self):
        state, _ = self.excluded("12 or fewer units", {}, client_type="homeowner")
        self.assertEqual(prompt_pay.facts(state, state["jobs"][0])["property_from"], "client")

    def test_another_state(self):
        state, job, inv = make()
        job["address"] = "1 Oak St, Nashville, TN 37201"
        self.assertIn("in TN", look(state, "2026-05-01")["why"])

    def test_what_is_not_known_is_asked(self):
        state, job, inv = make({}, client_type="other")
        p = look(state, "2026-05-01")
        self.assertEqual(p["status"], "ask")
        self.assertEqual([m["key"] for m in p["missing"]], ["hired", "property", "owner"])
        job["address"] = ""
        self.assertEqual(look(state, "2026-05-01")["missing"][0]["key"], "state")

    def test_what_the_job_says_is_not_asked_twice(self):
        for kind, hired in (("gc", "contractor"), ("sub", "lower"), ("owner", "owner"), ("public", "owner")):
            state, job, inv = make({}, client_type=kind)
            self.assertEqual(prompt_pay.facts(state, job)["hired"], hired, kind)
        self.assertEqual(prompt_pay.facts(*make({}, client_type="owner")[:2])["owner"], "private")
        public = prompt_pay.facts(*make({"property": "commercial"}, client_type="public")[:2])
        self.assertEqual([m["key"] for m in public["missing"]], ["owner"], "which kind of public owner can't be read from the job")
        self.assertTrue(public["owner_public"])
        state, job, inv = make({}, client_type="other")
        state["compliance"] = {"liens": {"j1": {"tier": "lower"}}}
        self.assertEqual(prompt_pay.facts(state, job)["hired_from"], "lien")


class ThePicture(unittest.TestCase):
    def test_the_sent_day_never_starts_the_clock(self):
        state, job, inv = make()
        for day in ("2026-03-15", "2027-03-15"):
            self.assertEqual(look(state, day)["status"], "not_started")
        state, job, inv = make(OWNER_ANSWERS)
        p = look(state, "2027-03-15")
        self.assertEqual((p["status"], p["why"], p["sent_on"]), ("not_started", "Clock not started: enter when they received it", "2026-02-20"))

    def test_running_then_late_the_day_after(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        self.assertEqual((look(state, "2026-03-12")["status"], look(state, "2026-03-12")["days_late"]), ("running", 0))
        self.assertEqual((look(state, "2026-03-13")["status"], look(state, "2026-03-13")["days_late"]), ("late", 1))

    def test_the_base_is_the_smaller_of_owed_and_what_they_were_paid_less_what_is_held(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02", "paid_cents": 1_500_000}
        self.assertEqual(look(state, "2026-04-12")["base_cents"], 1_500_000)
        self.assertEqual(look(state, "2026-04-12")["interest_cents"], 15_000)
        inv["prompt_pay"]["paid_cents"] = 9_000_000
        self.assertEqual(look(state, "2026-04-12")["base_cents"], 2_000_000)
        inv["prompt_pay"].update(withheld_cents=500_000, withheld_why="Punch list")
        p = look(state, "2026-04-12")
        self.assertEqual((p["base_cents"], p["interest_cents"]), (1_500_000, 15_000))
        self.assertIn("$5,000.00 is held back or disputed: Punch list", said(p))
        inv["prompt_pay"].update(withheld_cents=9_000_000)
        self.assertEqual((look(state, "2026-04-12")["base_cents"], look(state, "2026-04-12")["interest_cents"]), (0, 0))

    def test_part_paid_and_a_payment_taken_off(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02", "paid_cents": 1_500_000}
        job["payments"].append({"id": "pay1", "invoice_id": "i1", "amount_cents": 500_000, "matched_at": "2026-03-20T12:00:00+00:00"})
        inv["status"] = "partial"
        p = look(state, "2026-04-12")
        self.assertEqual(p["base_cents"], 1_000_000, "15,000 they had, less 5,000 passed on")
        self.assertIn("Interest on that part has likely ended", said(p))
        job["payments_taken_off"] = [job["payments"].pop()]
        self.assertEqual(look(state, "2026-04-12")["base_cents"], 1_500_000)

    def test_paid_late_and_on_time(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        inv["status"] = "paid"
        job["payments"].append({"id": "pay1", "invoice_id": "i1", "amount_cents": 2_000_000, "matched_at": "2026-03-20T12:00:00+00:00"})
        p = look(state, "2026-12-01")
        self.assertEqual((p["status"], p["days_late"], p["interest_cents"]), ("paid_late", 8, 0), "to the day it was paid, not today")
        self.assertIn("likely ended", p["interest_why"])
        job["payments"][0]["matched_at"] = "2026-03-10T12:00:00+00:00"
        self.assertEqual(look(state, "2026-12-01")["status"], "paid_on_time")
        inv.pop("prompt_pay")
        self.assertIsNone(look(state, "2026-12-01"), "paid, and nobody said when: nothing to show or ask")

    def test_drafts_void_and_imported_have_none(self):
        for change in ({"status": "draft"}, {"status": "void"}, {"imported": True}):
            state, job, inv = make(**change)
            self.assertIsNone(look(state, "2026-05-01"), change)

    def test_retainage(self):
        state, job, inv = make(retainage_release=True)
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        p = look(state, "2026-05-01")
        self.assertEqual(p["due"], "2026-03-12")
        self.assertEqual(p["cites"][0], "O.C.G.A. § 13-11-6")
        state, job, inv = make(OWNER_ANSWERS, retainage_release=True)
        self.assertEqual(look(state, "2026-05-01")["status"], "excluded")


class TheContract(unittest.TestCase):
    def test_its_days_lead_and_the_act_is_a_reference(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 30, "contract_from": "paid"})
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        p = look(state, "2026-05-01")
        self.assertEqual((p["due"], p["due_from"], p["statute"]["due"]), ("2026-04-01", "contract", "2026-03-12"))
        self.assertEqual((p["days_late"], p["interest_cents"]), (30, 20_000))
        self.assertIn("only a reference", said(p))

    def test_from_the_pay_app(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 45})
        p = look(state, "2026-05-01")
        self.assertEqual((p["status"], p["contract"]["due"]), ("not_started", "2026-04-06"), "its date is said, the Act's clock isn't started")
        inv["prompt_pay"] = {"paid_on": "2026-04-20"}
        p = look(state, "2026-05-30")
        self.assertEqual((p["due"], p["days_late"]), ("2026-04-06", 54))
        self.assertEqual(p["interest_from"], "2026-05-01", "no interest for days before they had the money: the Act's Apr 30 is due")
        self.assertEqual(p["interest_cents"], 20_000)

    def test_pay_when_paid_never_calls_it_late_before_they_were_paid(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 45, "pay_clause": "if_paid"})
        self.assertIn("nothing is called late until", said(look(state, "2026-05-01")))
        inv["prompt_pay"] = {"paid_on": "2026-04-20"}
        p = look(state, "2026-05-04")
        self.assertEqual((p["due"], p["due_from"], p["days_late"]), ("2026-04-30", "clause", 4))
        self.assertIn("pay if paid", said(p))

    def test_the_clients_terms_are_used_and_none_goes_back_to_the_act(self):
        answers = {k: v for k, v in ANSWERS.items() if k != "pay_terms"}
        state, job, inv = make(answers, due_on="2026-03-23", terms_days=30)
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        self.assertEqual((look(state, "2026-05-01")["due"], look(state, "2026-05-01")["due_from"]), ("2026-03-23", "contract"))
        job["prompt_pay"]["pay_terms"] = "none"
        self.assertEqual(look(state, "2026-05-01")["due"], "2026-03-12")

    def test_its_own_rate(self):
        state, job, inv = make({**ANSWERS, "rate_bp": 1_800, "rate_per": "year"})
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        p = look(state, "2026-04-12")
        self.assertEqual((p["interest_cents"], p["rate_words"]), (30_000, "18% a year, from your contract"))
        inv.pop("prompt_pay_notice")
        self.assertEqual(look(state, "2026-04-12")["interest_cents"], 0, "the notice is still needed")

    def test_a_contract_that_replaces_the_act(self):
        state, job, inv = make({**ANSWERS, "replaces_act": True})
        self.assertEqual([m["key"] for m in look(state, "2026-05-01")["missing"]], ["contract_days"])
        job["prompt_pay"].update(pay_terms="days", contract_days=30)
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        p = look(state, "2026-05-01")
        self.assertNotIn("statute", p)
        self.assertEqual((p["due"], p["interest_cents"]), ("2026-03-22", 0))
        self.assertIn("replaces the Prompt Pay Act", p["interest_why"])


class TheNotice(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.job = new_job(self.state, packet="Invoice.")
        self.job["address"] = "1 Oak St, Atlanta, GA 30301"
        domain.record_progress(self.state, self.job["id"], 400_000)
        for item in self.job["invoices"][0]["packet"]:
            domain.resolve_packet_item(self.state, self.job["id"], item["id"], "Sam", reason="x")

    def pdf(self):
        return payapp_pdf.for_invoice(self.state, self.job["id"], self.job["invoices"][-1]["id"])[0]

    def test_off_by_default_and_then_nothing_changes(self):
        self.assertIs(domain.COMPANY_SWITCHES[prompt_pay.NOTICE_SETTING], False)
        self.assertNotIn(b"13-11-7", self.pdf())
        approve_and_send(self.state, self.job["id"], "Sam")
        self.assertNotIn("prompt_pay_notice", self.job["invoices"][0])

    def test_on_it_is_printed_recorded_and_one_already_sent_never_changes(self):
        off = self.pdf()
        stamp = domain.review_stamp(self.state, self.job, self.job["invoices"][0])
        self.state["company"][prompt_pay.NOTICE_SETTING] = True
        self.assertNotEqual(stamp, domain.review_stamp(self.state, self.job, self.job["invoices"][0]), "what was reviewed didn't carry it")
        self.assertIn(b"13-11-7", self.pdf())
        approve_and_send(self.state, self.job["id"], "Sam")
        self.assertEqual(self.job["invoices"][0]["prompt_pay_notice"]["text"], prompt_pay.NOTICE_LINE)
        self.state["company"][prompt_pay.NOTICE_SETTING] = False
        self.assertIn(b"13-11-7", self.pdf(), "it keeps what it went with")
        self.assertNotIn(b"13-11-7", off)

    def test_sent_without_it_stays_without_it(self):
        approve_and_send(self.state, self.job["id"], "Sam")
        self.state["company"][prompt_pay.NOTICE_SETTING] = True
        self.assertNotIn(b"13-11-7", self.pdf())
        self.job["prompt_pay"] = dict(ANSWERS)
        self.assertEqual(look(self.state, "2030-01-01")["notice"], "")

    def test_only_on_georgia_jobs_the_act_covers(self):
        self.state["company"][prompt_pay.NOTICE_SETTING] = True
        self.job["prompt_pay"] = {"property": "homes_12"}
        self.assertNotIn(b"13-11-7", self.pdf())
        self.job["prompt_pay"] = {}
        self.job["address"] = "1 Oak St, Nashville, TN 37201"
        self.assertNotIn(b"13-11-7", self.pdf())

    def test_a_revision_starts_again(self):
        self.state["company"][prompt_pay.NOTICE_SETTING] = True
        approve_and_send(self.state, self.job["id"], "Sam")
        inv = self.job["invoices"][0]
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        domain.revise_sent_pay_app(self.state, self.job["id"], inv["id"], "Line 3")
        self.assertNotIn("prompt_pay", inv)
        self.assertNotIn("prompt_pay_notice", inv)


class Saving(unittest.TestCase):
    TODAY = D("2026-04-12")

    def dates(self, state, **body):
        return prompt_pay.set_dates(state, "j1", "i1", body, "Pat", self.TODAY)

    def test_dates(self):
        state, job, inv = make(notice=False)
        with self.assertRaises(domain.GateError) as e:
            self.dates(state, paid_on="2026-03-02")
        self.assertIn("paid_how", e.exception.fields)
        for bad in ("2026-04-13", "2026-02-19", "soon"):
            with self.assertRaises(domain.GateError) as e:
                self.dates(state, paid_on=bad, paid_how="Phone")
            self.assertIn("paid_on", e.exception.fields, bad)
        self.assertNotIn("prompt_pay", inv, "nothing saved")
        self.dates(state, paid_on="2026-03-02", paid_how="Their office told us", paid_cents=1_000_000, notice=True)
        self.assertEqual((inv["prompt_pay"]["entered_on"], inv["prompt_pay"]["updated_by"]), ("2026-04-12", "Pat"))
        self.assertEqual((look(state, "2026-04-12")["notice"], look(state, "2026-04-12")["interest_cents"]), ("said", 10_000))
        self.assertIn("Northline was paid Mar 2, 2026 (Their office told us)", json.dumps(state["audit"]))
        self.dates(state)
        self.assertEqual(look(state, "2026-04-12")["status"], "not_started", "a cleared day stops the clock")

    def test_the_owners_day(self):
        state, job, inv = make(OWNER_ANSWERS)
        self.dates(state, received_on="2026-02-20")
        self.assertEqual(look(state, "2026-04-12")["due"], "2026-03-09", "Mar 7 is a Saturday")
        self.assertEqual(look(state, "2026-04-12")["statute"]["raw"], "2026-03-07")

    def test_terms(self):
        state, job, inv = make({})
        with self.assertRaises(domain.GateError) as e:
            prompt_pay.set_terms(state, "j1", {"hired": "x", "pay_terms": "days", "contract_days": "0", "rate": "a lot"})
        self.assertEqual(set(e.exception.fields), {"hired", "contract_days", "rate"})
        with self.assertRaises(domain.GateError):
            prompt_pay.set_terms(state, "j1", {"pay_terms": "none", "contract_days": "30"})
        with self.assertRaises(domain.GateError):
            prompt_pay.set_terms(state, "j1", {})
        prompt_pay.set_terms(state, "j1", {"property": "commercial", "owner": "private", "pay_terms": "days", "contract_days": "30", "rate": "1.5%", "rate_per": "month"})
        self.assertEqual({k: job["prompt_pay"][k] for k in ("property", "contract_days", "contract_from", "rate_bp")},
                         {"property": "commercial", "contract_days": 30, "contract_from": "payapp", "rate_bp": 150})
        self.assertNotIn("hired", job["prompt_pay"], "blank reads the job")

    def test_a_closed_job_and_a_draft_are_refused(self):
        state, job, inv = make(status="draft")
        with self.assertRaises(domain.GateError):
            self.dates(state, notice=True)


class Dashboard(unittest.TestCase):
    def rows(self, state, day):
        got = domain.today_rows(state, datetime(2026, 5, 1, 15, tzinfo=timezone.utc), D(day))
        return [r for r in got if r["kind"] == "prompt_pay"]

    def late(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02", "entered_on": "2026-03-05"}
        return state, job, inv

    def test_only_when_really_late(self):
        state, job, inv = make()
        self.assertEqual(self.rows(state, "2026-05-01"), [], "no date entered, no row")
        state, job, inv = self.late()
        self.assertEqual(self.rows(state, "2026-03-12"), [])
        row = self.rows(state, "2026-05-01")[0]
        self.assertEqual((row["invoice_id"], row["perm"], row["path"]), ("i1", "record_payments", "/money/pay-app/j1/i1"))
        self.assertNotRegex(row["text"], r"\$|\d{4}|interest", "no legal date or interest without the note")

    def test_one_row_for_a_job_and_dismissed_until_a_newer_one(self):
        state, job, inv = self.late()
        job["invoices"].append({**inv, "id": "i2", "number": "PA-02", "prompt_pay": {"paid_on": "2026-04-02"}})
        rows = self.rows(state, "2026-05-01")
        self.assertEqual([r["invoice_id"] for r in rows], ["i2"])
        self.assertIn("PA-01", rows[0]["text"])
        job["invoices"].pop()
        domain.dismiss_row(state, "j1", "prompt_pay:j1:i1", "Pat")
        self.assertEqual(self.rows(state, "2026-05-01"), [])
        self.assertIn("a pay app past due", state["audit"][0]["detail"] if "detail" in state["audit"][0] else json.dumps(state["audit"]))
        job["invoices"].append({**inv, "id": "i2", "number": "PA-02", "prompt_pay": {"paid_on": "2026-04-02"}})
        self.assertEqual(len(self.rows(state, "2026-05-01")), 1, "a newer one says so again")

    def test_in_the_daily_email_once(self):
        state, job, inv = self.late()
        self.assertEqual(self.rows(state, "2026-05-01")[0]["digest_on"], "2026-03-13")
        inv["prompt_pay"]["entered_on"] = "2026-04-20"
        self.assertEqual(self.rows(state, "2026-05-01")[0]["digest_on"], "2026-04-20", "known only then")
        self.assertIn("prompt_pay", domain.DIGEST_NOUNS)


class Wording(unittest.TestCase):
    def test_the_note_is_the_researchs(self):
        self.assertTrue(prompt_pay.NOT_LEGAL_ADVICE.startswith("This is an estimate based on Georgia's Prompt Pay Act and the dates you entered. It is not legal advice."))
        self.assertIn("whether your client has been paid", prompt_pay.NOT_LEGAL_ADVICE)
        self.assertTrue(prompt_pay.NOT_LEGAL_ADVICE.endswith("Talk to a Georgia attorney before you make a claim or rely on these numbers."))

    def test_the_reminder_is_polite_and_never_threatens(self):
        state, job, inv = make()
        first = look(state, "2026-05-01")["reminder"]
        self.assertIn("Have you been paid for this work yet", first)
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        late = look(state, "2026-05-01")["reminder"]
        self.assertIn("PA-01 for Oak, $20,000.00", late)
        for text in (first, late):
            self.assertTrue(text.startswith("Hi Sam,") and text.endswith("Pine"), text)
            self.assertNotRegex(text.lower(), r"interest|act\b|o\.c\.g\.a|attorney|legal|lien|must|penalt|late")

    def test_words_people_read(self):
        source = (Path(__file__).resolve().parents[1] / "prompt_pay.py").read_text() + (Path(__file__).resolve().parents[1] / "static/js/views/promptpay.js").read_text()
        for word in (r"\bcustomers?\b", r"\bpacket\b", r"AI.Assisted"):
            self.assertIsNone(re.search(word, source.replace('p.kind == "packet"', ""), re.I), word)


class Http(ServerCase):
    def setUp(self):
        super().setUp()
        self.owner, _ = self.signup(f"pp{id(self)}@example.com", "Pine")
        res, data = self.request("POST", "/api/jobs", {"name": "Oak", "customer": "Northline", "address": "1 Oak St, Atlanta, GA 30301", "approver": "Sam",
                                                       "ap_email": "ap@n.example", "phone": "(404) 555-0100", "contract_cents": 1_000_000, "retainage_pct": 0, "role": "GC",
                                                       "client_type": "gc", "new_customer": True, "approver_confirmed": True, "packet": "Pay application"}, cookie=self.owner)
        self.assertEqual(res.status, 200, data)
        self.job_id = data["jobs"][0]["id"]
        self.line = data["jobs"][0]["sov"]["lines"][0]["id"]
        self.assertEqual(data["prompt_pay_words"]["not_legal_advice"], prompt_pay.NOT_LEGAL_ADVICE)

    def join(self, owner, addr):
        """A member: may record payments, and nothing else."""
        res, out = self.request("POST", "/api/team/invite", {"email": addr, "profile_id": "member"}, cookie=owner)
        self.assertEqual(res.status, 200, out)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1],
                                                                       "name": "Mo", "password": "member password 1"})
        self.assertEqual(res.status, 200, joined)
        return res.getheader("Set-Cookie").split(";")[0]

    def post(self, action, body, cookie=None, **headers):
        return self.request("POST", f"/api/jobs/{self.job_id}/{action}", body, cookie=cookie or self.owner, headers=headers)

    def send(self):
        res, out = self.post("sov-progress", {"done": {self.line: "0.4"}, "notes": "", "period_to": ""})
        self.assertEqual(res.status, 200, out)
        job = self.request("GET", f"/api/jobs/{self.job_id}", cookie=self.owner)[1]["job"]
        for item in job["invoices"][-1]["packet"]:
            self.post(f"resolve/{item['id']}", {"reason": "Sent it already"})
        res, out = self.post("send", reviewed(self, self.job_id, self.owner))
        self.assertEqual(res.status, 200, out)
        return self.request("GET", f"/api/jobs/{self.job_id}", cookie=self.owner)[1]["job"]

    def test_from_the_setting_to_the_dates_and_who_may(self):
        self.assertEqual(self.request("POST", "/api/company", {"ga_interest_notice": True}, cookie=self.owner)[0].status, 200)
        inv = self.send()["invoices"][0]
        self.assertEqual(inv["prompt_pay_view"]["status"], "ask")
        member = self.join(self.owner, f"m{id(self)}@example.com")   # record payments only
        self.assertEqual(self.post("prompt-pay", {"property": "commercial", "owner": "private"}, cookie=member)[0].status, 403)
        self.assertEqual(self.post("prompt-pay", {"property": "commercial", "owner": "private"})[0].status, 200)
        today = datetime.now(timezone.utc).date().isoformat()
        res, out = self.post(f"prompt-pay-dates/{inv['id']}", {"paid_on": today, "paid_how": "They emailed us"}, cookie=member, **{"X-Duracash-Today": today})
        self.assertEqual(res.status, 200, out)
        view = self.request("GET", f"/api/jobs/{self.job_id}", cookie=self.owner)[1]["job"]["invoices"][0]["prompt_pay_view"]
        self.assertEqual((view["status"], view["notice"]), ("running", "printed"))
        self.assertEqual(self.post("prompt-pay-dates/nope", {})[0].status in (400, 404, 409, 422), True)

    def test_someone_who_edits_jobs_may_enter_the_day_and_someone_with_neither_may_not(self):
        self.assertEqual(profiles.JOB_ACTION_PERMS["prompt-pay-dates"], "record_payments")
        self.assertEqual(profiles.JOB_ACTION_ALSO["prompt-pay-dates"], "manage_jobs")

    def test_a_read_only_company_saves_nothing(self):
        from unittest import mock
        import billing
        inv = self.send()["invoices"][0]
        with mock.patch.object(billing, "read_only_why", lambda state: "the trial ended"):
            self.assertGreaterEqual(self.post("prompt-pay", {"property": "commercial"})[0].status, 400)
            self.assertGreaterEqual(self.post(f"prompt-pay-dates/{inv['id']}", {"notice": True})[0].status, 400)

    def test_the_read_only_demo_refuses_changes(self):
        from unittest import mock
        res, _ = self.request("POST", "/api/auth/demo", {})
        demo = res.getheader("Set-Cookie").split(";")[0]
        _, state = self.request("GET", "/api/state", cookie=demo)
        job = state["jobs"][0]["id"]
        with mock.patch.object(server, "demo_mode", lambda: "readonly"):
            res, out = self.request("POST", f"/api/jobs/{job}/prompt-pay", {"property": "commercial"}, cookie=demo)
        self.assertEqual(res.status, 403, out)


if __name__ == "__main__":
    unittest.main()
