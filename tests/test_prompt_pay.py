"""Georgia Prompt Pay Act dates and late interest (prompt_pay.py). The worked examples are the table
in the research (docs/georgia-prompt-pay.md), to the cent and by hand."""

import json
import random
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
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
        self.assertEqual((look(state, "2026-05-01")["due"], look(state, "2026-05-01")["due_from"]), ("2026-03-23", "client_terms"))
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

    def test_submitted_another_way_the_notice_isnt_taken_as_given(self):
        import approve_help
        self.state["company"][prompt_pay.NOTICE_SETTING] = True
        self.job["prompt_pay"] = dict(ANSWERS)
        approve_help.sign_all(self.state, self.job["id"])
        domain.submit_another_way(self.state, self.job["id"], {"how": "portal", "name": "Textura", "confirmation": "123"}, "Sam")
        inv = self.job["invoices"][0]
        self.assertIn(b"13-11-7", self.pdf(), "the copy they may have handed over stays as it was")
        self.assertEqual(look(self.state, "2030-01-01")["notice"], "")
        inv["prompt_pay"] = {**(inv.get("prompt_pay") or {}), "notice": True}
        self.assertEqual(look(self.state, "2030-01-01")["notice"], "said")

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
        for bad in ("2026-04-13", "soon"):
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
        domain.dismiss_row(state, "j1", "prompt_pay:j1:i1", "Pat", D("2026-05-01"))
        self.assertEqual(self.rows(state, "2026-05-01"), [])
        self.assertIn("a pay app past due", state["audit"][0]["detail"] if "detail" in state["audit"][0] else json.dumps(state["audit"]))
        job["invoices"].append({**inv, "id": "i2", "number": "PA-02", "prompt_pay": {"paid_on": "2026-04-02"}})
        self.assertEqual(len(self.rows(state, "2026-05-01")), 1, "a newer one says so again")

    def test_in_the_daily_email_once(self):
        state, job, inv = self.late()
        self.assertEqual(self.rows(state, "2026-05-01")[0]["digest_on"], "2026-03-13")
        inv["prompt_pay"]["entered_on"] = "2026-04-20"
        self.assertEqual(self.rows(state, "2026-05-01")[0]["digest_on"], "2026-04-21", "known after that morning's email went")
        self.assertIn("prompt_pay", domain.DIGEST_NOUNS)


class ReviewDec24(unittest.TestCase):
    """The independent review's findings, one test each (Dec 24)."""

    def dates(self, state, today="2026-05-01", **body):
        return prompt_pay.set_dates(state, "j1", "i1", {"paid_how": "Phone", **body}, "Pat", D(today))

    def rows(self, state, day):
        return [r for r in domain.today_rows(state, datetime(2026, 5, 1, 15, tzinfo=timezone.utc), D(day)) if r["kind"] == "prompt_pay"]

    def digests(self, state, first, days=5):
        """The mornings whose email names a pay app past due (11:00 UTC, when it goes)."""
        out = []
        for n in range(days):
            day = D(first) + timedelta(days=n)
            got = domain.daily_digest(state, "", datetime(day.year, day.month, day.day, 11, tzinfo=timezone.utc))
            if got and "past due" in json.dumps(got):
                out.append(day.isoformat())
        return out

    def nothing_left(self, state, words, day="2026-05-01"):
        p = look(state, day)
        self.assertEqual((p["status"], p["days_late"], p["interest_cents"], p["left_cents"], p["reminder"]), ("nothing_left", 0, 0, 0, ""))
        self.assertIn(words, p["why"])
        self.assertEqual(self.rows(state, day), [])

    def test_zero_is_an_answer_and_blank_is_not(self):
        state, job, inv = make()
        self.dates(state, paid_on="2026-03-02", paid_cents=0, withheld_cents=0)
        self.assertEqual((inv["prompt_pay"]["paid_cents"], inv["prompt_pay"]["withheld_cents"]), (0, 0))
        self.nothing_left(state, "they have not been paid for this work")
        self.dates(state, paid_on="2026-03-02", paid_cents="", withheld_cents=None)
        self.assertNotIn("paid_cents", inv["prompt_pay"])
        self.assertNotIn("withheld_cents", inv["prompt_pay"])
        self.assertEqual(look(state, "2026-05-01")["interest_cents"], 32_667)
        self.dates(state, paid_cents=0)
        self.assertEqual(inv["prompt_pay"]["paid_cents"], 0, "kept with no day too")
        self.assertIn("have not been paid", said(look(state, "2026-05-01")))
        with self.assertRaises(domain.GateError) as e:   # not dropped without a word
            self.dates(state, paid_cents=500)
        self.assertIn("paid_on", e.exception.fields)

    def test_zero_under_a_contract_date_that_stands_on_its_own(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 30})
        self.dates(state, paid_on="2026-03-02", paid_cents=0)
        p = look(state, "2026-05-01")
        self.assertEqual((p["status"], p["due"], p["left_cents"], p["interest_cents"]), ("late", "2026-03-22", 2_000_000, 0))
        self.assertIn("they have not been paid for this work, so no interest", p["interest_why"])
        for more in ({"contract_from": "paid"}, {"pay_clause": "when_paid"}):
            job["prompt_pay"] = {**ANSWERS, "pay_terms": "days", "contract_days": 30, **more}
            self.assertEqual(look(state, "2026-05-01")["status"], "nothing_left", more)

    def test_all_they_were_paid_is_passed_on(self):
        state, job, inv = make()
        self.dates(state, paid_on="2026-03-02", paid_cents=1_500_000)
        self.assertIn("$15,000.00 of PA-01", look(state, "2026-05-01")["reminder"], "only what they were paid for")
        self.assertTrue(self.rows(state, "2026-05-01")[0]["text"].startswith("Part of PA-01"))
        job["payments"].append({"id": "pay1", "invoice_id": "i1", "amount_cents": 1_500_000, "matched_at": "2026-03-05T12:00:00+00:00"})
        inv["status"] = "partial"
        self.nothing_left(state, "passed on all they were paid")
        # The rest came on Apr 30, paid off: what was owed by Mar 12 had come on Mar 5.
        job["payments"].append({"id": "pay2", "invoice_id": "i1", "amount_cents": 500_000, "matched_at": "2026-04-30T12:00:00+00:00"})
        inv["status"] = "paid"
        self.assertEqual((look(state, "2026-05-01")["status"], look(state, "2026-05-01")["days_late"]), ("paid_on_time", 0))

    def test_all_of_it_held_back(self):
        for answers, key in ((ANSWERS, "paid_on"), (OWNER_ANSWERS, "received_on"), ({**ANSWERS, "pay_terms": "days", "contract_days": 10}, "paid_on")):
            state, job, inv = make(answers)
            self.dates(state, **{key: "2026-03-02"}, withheld_cents=2_000_000, withheld_why="Bad work")
            self.nothing_left(state, "held back or disputed")
        state, job, inv = make()
        self.dates(state, paid_on="2026-03-02", withheld_cents=500_000)
        self.assertIn("$15,000.00 of PA-01", look(state, "2026-05-01")["reminder"])
        state, job, inv = make()   # before any day too
        self.dates(state, withheld_cents=2_000_000)
        self.assertEqual(look(state, "2026-05-01")["reminder"], "")

    def test_paid_before_the_pay_app_went(self):
        state, job, inv = make()   # sent Feb 20
        with self.assertRaises(domain.GateError) as e:
            self.dates(state, paid_on="2026-02-02")
        self.assertIn("If the money was for this work, tick", e.exception.fields["paid_on"])
        self.dates(state, paid_on="2026-02-02", paid_early=True)
        self.assertIs(inv["prompt_pay"]["paid_early"], True)
        p = look(state, "2026-03-20")
        self.assertEqual((p["statute"]["due"], p["due"], p["days_late"], p["interest_from"]), ("2026-02-12", "2026-02-20", 28, "2026-02-21"))
        self.assertEqual(p["interest_cents"], 20_000, "one month from the day it went")
        self.assertIn("ask a Georgia attorney", p["early"])
        self.assertEqual(look(state, "2026-02-20")["status"], "running")
        self.dates(state, paid_on="2026-03-02", paid_early=True)
        self.assertNotIn("paid_early", inv["prompt_pay"], "only on a day that is early")
        state, job, inv = make(OWNER_ANSWERS)
        with self.assertRaises(domain.GateError):
            self.dates(state, received_on="2026-02-18", paid_early=True)

    def test_the_clients_terms_are_not_called_the_contracts(self):
        state, job, inv = make({k: v for k, v in ANSWERS.items() if k != "pay_terms"}, due_on="2026-03-23", terms_days=30)
        self.dates(state, paid_on="2026-03-02")
        p = look(state, "2026-05-01")
        self.assertEqual((p["due_from"], p["contract"]["from"]), ("client_terms", "client"))
        self.assertIn("If this job's contract sets its own payment days", said(p))
        self.assertIn("the client's payment terms", p["interest_only_if"])

    def test_one_percent_on_contract_days_is_only_if_willful(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 30, "contract_from": "paid"})
        self.dates(state, paid_on="2026-03-02")
        self.assertEqual(look(state, "2026-05-01")["interest_only_if"], "only if they broke your contract's payment days willfully")
        job["prompt_pay"]["rate_bp"] = 100
        self.assertEqual(look(state, "2026-05-01")["interest_only_if"], "")
        job["prompt_pay"] = dict(ANSWERS)
        self.assertEqual(look(state, "2026-05-01")["interest_only_if"], "")

    def test_a_contract_that_replaces_the_act_keeps_its_own_clock(self):
        own = {**ANSWERS, "replaces_act": True, "pay_terms": "days", "contract_days": 30}
        state, job, inv = make(own)
        p = look(state, "2026-05-01")
        self.assertEqual((p["status"], p["due"], p["days_late"], p["interest_cents"]), ("late", "2026-03-22", 40, 0))
        self.assertEqual(len(self.rows(state, "2026-05-01")), 1)
        for more, words in (({"contract_from": "paid"}, "counts its days from the day they were paid"), ({"pay_clause": "if_paid"}, "says pay if paid"),
                            ({"hired": "owner"}, "the day they received the pay app")):
            job["prompt_pay"] = {**own, **more}
            p = look(state, "2026-05-01")
            self.assertEqual(p["status"], "not_started", more)
            self.assertIn(words, said(p))
            self.assertNotIn("13-11-4", said(p))

    def test_why_the_interest_is_zero(self):
        state, job, inv = make({**ANSWERS, "rate_bp": 0})
        self.dates(state, paid_on="2026-03-02")
        p = look(state, "2026-05-01")
        self.assertEqual((p["interest_cents"], p["interest_why"]), (0, "Your contract sets the late interest at 0%, so none is estimated."))

    def test_the_doc_names_the_public_retainage_rule(self):
        doc = (Path(__file__).resolve().parents[1] / "docs/georgia-prompt-pay.md").read_text()
        self.assertIn("13-10-80", doc)
        self.assertNotIn("did not cover a date", doc)
        self.assertIn("If the payer got the money for this work before the sub sent its pay app", doc)

    def test_the_email_names_one_already_late_when_it_was_entered(self):
        state, job, inv = make()
        self.dates(state, today="2026-04-20", paid_on="2026-03-02")
        self.assertEqual(self.digests(state, "2026-04-20"), ["2026-04-21"], "that day's email had gone")
        self.dates(state, today="2026-04-25", paid_on="2026-03-02", notice=True)
        self.assertEqual(self.digests(state, "2026-04-20", 10), ["2026-04-21"], "said once")
        state, job, inv = make()
        self.dates(state, today="2026-03-05", paid_on="2026-03-02")
        self.assertEqual(self.digests(state, "2026-03-05", 20), ["2026-03-13"])

    def test_the_email_names_one_late_from_the_jobs_answers(self):
        state, job, inv = make({**ANSWERS, "pay_terms": "days", "contract_days": 90})
        self.dates(state, today="2026-03-05", paid_on="2026-03-02")
        prompt_pay.set_terms(state, "j1", dict(ANSWERS), "Pat", D("2026-04-20"))
        self.assertEqual(self.digests(state, "2026-04-20"), ["2026-04-21"])
        prompt_pay.set_terms(state, "j1", {**ANSWERS, "rate": "2"}, "Pat", D("2026-04-28"))
        self.assertEqual(self.digests(state, "2026-04-20", 12), ["2026-04-21"], "an answer that made nothing late says nothing again")

    def test_a_dismissal_ends_when_it_goes_again_or_the_day_changes(self):
        state, job, inv = make()
        self.dates(state, paid_on="2026-03-02")
        domain.dismiss_row(state, "j1", "prompt_pay:j1:i1", "Pat", D("2026-05-01"))
        self.assertEqual(self.rows(state, "2026-05-01"), [])
        self.dates(state, paid_on="2026-04-15")
        self.assertEqual(len(self.rows(state, "2026-05-01")), 1, "a corrected day")
        domain.dismiss_row(state, "j1", "prompt_pay:j1:i1", "Pat", D("2026-05-01"))
        inv.update(sent_on="2026-03-01", sent_at="2026-03-01T15:00:00+00:00")   # revised and sent again, the id kept
        self.assertEqual(len(self.rows(state, "2026-05-01")), 1)

    def test_a_dismissal_lasts_and_covers_every_pay_app_it_named(self):
        state, job, inv = make()
        inv["prompt_pay"] = {"paid_on": "2026-03-02"}
        two = {**inv, "id": "i2", "number": "PA-02", "prompt_pay": {"paid_on": "2026-04-02"}}
        job["invoices"].append(two)
        domain.dismiss_row(state, "j1", "prompt_pay:j1:i2", "Pat", D("2026-05-01"))
        two["status"] = "paid"
        self.assertEqual(self.rows(state, "2026-05-01"), [], "PA-01 was named in it")
        state["dismissed_rows"]["prompt_pay:j1:i2"]["at"] = "2026-01-01T00:00:00+00:00"
        domain.dismiss_row(state, "j1", "no_record:j1:2026-04-30", "Mo")
        self.assertEqual(self.rows(state, "2026-05-01"), [], "another reminder dismissed doesn't bring it back")

    def test_two_states(self):
        for typed, address in (("GA", "1 Oak St, Nashville, TN 37201"), ("TN", "1 Oak St, Atlanta, GA 30301")):
            state, job, inv = make()
            self.dates(state, paid_on="2026-03-02")
            job["address"] = address
            state["compliance"] = {"liens": {"j1": {"state": typed}}}
            p = look(state, "2026-05-01")
            self.assertEqual(p["status"], "ask")
            self.assertIn(f"its lien dates say {typed}", p["missing"][0]["label"])
            self.assertEqual(self.rows(state, "2026-05-01"), [])
        job["address"] = ""
        self.assertIn("typed on its lien dates", look(state, "2026-05-01")["why"])


# ---------- an independent calculator, written from the research note and not from prompt_pay.py ----------

def nth(y, m, weekday, n):
    days = [date(y, m, 1) + timedelta(days=k) for k in range(31) if (date(y, m, 1) + timedelta(days=k)).month == m]
    return [d for d in days if d.weekday() == weekday][n]


def holidays(y):
    out = {nth(y, 1, 0, 2), nth(y, 2, 0, 2), nth(y, 5, 0, -1), nth(y, 9, 0, 0), nth(y, 10, 0, 1), nth(y, 11, 3, 3)}
    for d in (date(y, 1, 1), date(y, 6, 19), date(y, 7, 4), date(y, 11, 11), date(y, 12, 25), date(y + 1, 1, 1)):
        out |= {d, d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d}
    return out


def note_due(trigger, days):
    d = trigger + timedelta(days=days)
    while d.weekday() > 4 or d in holidays(d.year):
        d += timedelta(days=1)
    return d


def note_interest(base, due, as_of, monthly):
    """base x rate x (full months since due + leftover days / days in that part month)."""
    def month_on(n):
        total = due.month - 1 + n
        for day in range(due.day, 0, -1):
            try:
                return date(due.year + total // 12, total % 12 + 1, day)
            except ValueError:
                pass
    n = 0
    while month_on(n + 1) <= as_of:
        n += 1
    exact = base * monthly * (n + Fraction((as_of - month_on(n)).days, (month_on(n + 1) - month_on(n)).days))
    return int(exact + Fraction(1, 2))


def note_says(c):
    """{late, days, interest, asks for} for a case, by the note and the founders' answers to the review."""
    owner = c["hired"] == "owner"
    act = None if c["replaces"] or not c["trigger"] else note_due(c["trigger"], 15 if owner else 10)
    tied = c["clause"] or c["from"] == "paid"   # the contract waits for their being paid
    if c["days"]:
        start = (c["trigger"] if owner or c["from"] == "paid" else c["sent"])
        main = start and start + timedelta(days=c["days"])
    else:
        main = act
    if not c["trigger"] and not (c["replaces"] and main and not c["clause"]):
        return None
    if c["days"] and c["clause"]:
        main = max(main, act or c["trigger"])
    main = max(main, c["sent"])
    unpaid = c["amount"] - c["received"]
    got = unpaid if owner or c["paid_cents"] is None else max(0, min(unpaid, c["paid_cents"] - c["received"]))
    under_act = max(0, got - (c["held"] or 0))
    asks = under_act if not c["days"] or tied else max(0, unpaid - (c["held"] or 0))
    late = max(0, (c["today"] - main).days) if asks else 0
    interest = 0
    if late and c["notice"] and act:
        since = act if not owner and main < c["trigger"] else main
        rate = Fraction(1, 100) if c["rate"] is None else Fraction(c["rate"][0], 10_000) / (12 if c["rate"][1] == "year" else 1)
        interest = note_interest(under_act, max(since, c["sent"]), c["today"], rate) if c["today"] > since else 0
    return {"late": late > 0, "days": late, "interest": interest, "asks": asks}


class RandomCases(unittest.TestCase):
    def test_against_the_notes_own_calculator(self):
        rng = random.Random(1311)
        seen = {}
        for n in range(4000):
            sent = date(2026, 1, 1) + timedelta(days=rng.randrange(700))
            amount = rng.choice([1, 99, 123_457, 2_000_000, 5_000_000])
            owner = rng.random() < 0.25
            days = rng.choice([0, 0, 7, 30, 45])
            some = lambda *extra: rng.choice([None, 0, amount, amount // 2, amount // 3, *extra])
            c = {"hired": "owner" if owner else rng.choice(["contractor", "lower"]), "sent": sent, "amount": amount, "days": days,
                 "trigger": None if rng.random() < 0.1 else sent + timedelta(days=rng.randrange(0, 60) if owner else rng.randrange(-30, 60)),
                 "from": rng.choice(["payapp", "paid"]) if days and not owner else "", "clause": rng.random() < 0.3 and not owner,
                 "replaces": bool(days) and rng.random() < 0.25, "rate": rng.choice([None, None, (0, "month"), (150, "month"), (1800, "year")]),
                 "paid_cents": None if owner else some(amount * 2), "held": some(), "received": rng.choice([0, 0, amount // 3, amount // 2]), "notice": rng.random() < 0.8}
            c["today"] = max(sent, c["trigger"] or sent) + timedelta(days=rng.randrange(0, 200))
            answers = {**ANSWERS, "hired": c["hired"], **({"pay_terms": "days", "contract_days": days} if days else {}), **({"contract_from": "paid"} if c["from"] == "paid" else {}),
                       **({"pay_clause": "when_paid"} if c["clause"] else {}), **({"replaces_act": True} if c["replaces"] else {}),
                       **({"rate_bp": c["rate"][0], "rate_per": c["rate"][1]} if c["rate"] else {})}
            state, job, inv = make(answers, amount, sent=sent.isoformat(), notice=c["notice"])
            if c["received"]:
                inv["status"] = "partial"
                job["payments"].append({"id": "p", "invoice_id": "i1", "amount_cents": c["received"], "matched_at": f"{c['today']}T12:00:00+00:00"})
            # Through the save, as the page sends it: a blank box is "", and 0 is 0.
            blank = lambda v: "" if v is None else v
            body = {"received_on" if owner else "paid_on": c["trigger"].isoformat() if c["trigger"] else "", "paid_how": "Phone", "paid_early": True,
                    "paid_cents": blank(c["paid_cents"] if c["trigger"] else c["paid_cents"] and None), "withheld_cents": blank(c["held"])}
            if not c["trigger"]:
                c["paid_cents"] = c["paid_cents"] and None
            prompt_pay.set_dates(state, "j1", "i1", body, "Pat", c["today"])
            got, want = look(state, c["today"].isoformat()), note_says(c)
            if want is None:
                self.assertEqual((got["status"], got["days_late"], got["interest_cents"]), ("not_started", 0, 0), c)
            else:
                self.assertEqual({"late": got["status"] == "late", "days": got["days_late"], "interest": got["interest_cents"], "asks": got["left_cents"]}, want, (c, got))
                self.assertEqual(got["status"] == "nothing_left", want["asks"] == 0, c)
                self.assertEqual(bool(got["reminder"]), want["late"], c)
                if want["late"]:
                    self.assertIn(domain.money(want["asks"]), got["reminder"])
            self.assertEqual(len(prompt_pay.dashboard_rows(state, job, c["today"])), int(bool(want and want["late"])), c)
            seen[got["status"]] = seen.get(got["status"], 0) + 1
        self.assertGreater(min(seen.get(k, 0) for k in ("late", "running", "nothing_left", "not_started")), 100, seen)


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
