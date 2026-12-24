"""Where the Dec 24 features meet (the review of the combined version): a payment taken off a pay app
past its Georgia date, a job that had one deleted, what the helper says of signatures, a revised pay app
to sign, who may dismiss Past due, and the monthly email with pay apps submitted another way."""

import sys
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import domain
import helper
import metrics
import prompt_pay
from test_hunt_r1c import HttpBase
from test_submitted_another_way import day, ready, submit

T = date.fromisoformat(domain.local_today())
ANSWERS = {"hired": "contractor", "property": "commercial", "owner": "private", "pay_terms": "none", "contract_days": ""}
DANA = {"id": "u1", "name": "Dana", "role": "owner"}


def late():
    """(state, job, pay app): Georgia, submitted 40 days ago, the client paid 30 days ago, nothing in."""
    state, job, inv = ready()
    job["address"] = "1 Oak St, Atlanta, GA 30301"
    inv["created_at"] = f"{day(41)}T15:00:00+00:00"
    submit(state, job, {"on": day(40)})
    prompt_pay.set_terms(state, job["id"], ANSWERS, "Pat", T - timedelta(days=29))
    prompt_pay.set_dates(state, job["id"], inv["id"], {"paid_on": day(30), "paid_how": "phone"}, "Pat", T - timedelta(days=29))
    return state, job, inv


def at(ahead=0):
    return datetime.combine(T + timedelta(days=ahead), time(13), tzinfo=timezone.utc)


def past_due(state):
    return [r for r in domain.today_rows(state, at()) if r["kind"] == "prompt_pay"]


def pay(state, job, inv, cents=None):
    domain.match_payment(state, job["id"], cents or inv["amount_cents"], "CHK 9", "Pat", invoice_id=inv["id"])


def bounce(state, job):
    domain.take_off_payment(state, job["id"], job["payments"][-1]["id"], "The check bounced", "Pat")


class PastDueAgain(unittest.TestCase):
    def emails(self, state):
        return [n for n in range(0, 10) if "past due" in str(domain.daily_digest(state, "https://x.example", at(n)))]

    def test_a_bounced_check_is_said_once_more(self):
        state, job, inv = late()
        self.assertEqual(self.emails(state), [], "said the first morning it was late")
        pay(state, job, inv)
        self.assertEqual(past_due(state), [])
        bounce(state, job)
        self.assertEqual((len(past_due(state)), self.emails(state)), (1, [1]))

    def test_a_dismissal_from_before_the_payment_doesnt_cover_it(self):
        state, job, inv = late()
        domain.dismiss_row(state, job["id"], past_due(state)[0]["key"], "Pat", T)
        pay(state, job, inv)
        bounce(state, job)
        self.assertEqual(len(past_due(state)), 1)

    def test_one_that_was_late_all_along_stays_dismissed(self):
        state, job, inv = late()
        pay(state, job, inv, 1000)
        domain.dismiss_row(state, job["id"], past_due(state)[0]["key"], "Pat", T)
        bounce(state, job)
        self.assertEqual((past_due(state), self.emails(state)), ([], []))


class DeletingTheJob(unittest.TestCase):
    def test_not_once_a_pay_app_went_or_a_payment_was_taken_off(self):
        for paid in (False, True):
            state, job, inv = ready()
            submit(state, job)
            if paid:
                pay(state, job, inv)
                bounce(state, job)
            domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
            domain.void_draft(state, job["id"], "Pat")
            if paid:
                inv["revisions"] = []   # by itself, the payment taken off is enough
            self.assertFalse(domain.can_delete_job(job))
            with self.assertRaises(domain.GateError):
                domain.delete_job(state, job["id"], "Pat")
        state, job, inv = ready()
        domain.void_draft(state, job["id"], "Pat")
        self.assertTrue(domain.can_delete_job(job))
        job["retainage_taken_off"] = [{"amount_cents": 5}]
        self.assertFalse(domain.can_delete_job(job))


class ToSign(unittest.TestCase):
    ASKED = ("which pay apps are waiting for a signature", "what am I waiting to sign", "what is waiting on signatures",
             "what do I need to sign", "how do I sign a pay app", "who hasn't signed the pay app")

    def unsigned(self):
        state, job, inv = ready()
        domain.set_team_owners(state, [DANA, {"id": "u2", "name": "Ben", "role": "owner"}])
        inv["approvals"] = []
        return state, job, inv

    def ask(self, state, q, user=DANA):
        log, helper._log = helper._log, lambda entry: None
        try:
            return helper.answer(q, state, "co-x", user["id"], user=user)
        finally:
            helper._log = log

    def test_the_helper_names_the_pay_apps_to_sign(self):
        state, job, inv = self.unsigned()
        for q in self.ASKED:
            r = self.ask(state, q)
            self.assertEqual(r["matched"], "to-sign", q)
            self.assertIn(f"{inv['number']} for {job['name']}: it needs your signature", r["text"], q)
        # Someone who doesn't sign isn't told it needs theirs.
        said = self.ask(state, self.ASKED[0], {"id": "u9", "name": "Mo", "role": "member"})["text"]
        self.assertNotIn("your signature", said)

    def test_nothing_waiting_and_change_orders_keep_theirs(self):
        state, job, inv = ready()
        domain.add_change_order(state, job["id"], "Extra outlet", 20_000)
        self.assertIn("No pay app on your Dashboard is waiting for a signature", self.ask(state, self.ASKED[0])["text"])
        self.assertIn("1 change order is waiting for the client to sign", self.ask(state, "what is waiting on signatures")["text"])
        self.assertIn("Extra outlet", self.ask(state, "Which change orders are unsigned?")["text"])

    def test_the_interest_notice_and_deleting_a_payment(self):
        state, _, _ = ready()
        for q, want in (("interest notice", "prompt-pay-notice"), ("print the interest notice", "prompt-pay-notice"), ("how do I delete a payment", "take-off-payment"),
                        ("delete a payment", "take-off-payment"), ("remove a payment", "take-off-payment"), ("Notice deadlines", "lien-deadlines")):
            self.assertEqual(self.ask(state, q)["matched"], want, q)

    def test_one_back_for_revision_says_so(self):
        state, job, inv = self.unsigned()
        sign = lambda: [r["text"] for r in domain.today_rows(state) if r["kind"] == "sign" and r["for_user"] == "u1"]
        self.assertNotIn("revision", sign()[0])
        approve_help.sign_all(state, job["id"])
        submit(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "wrong quantity on line 3.", "Pat")
        self.assertIn("It is back for revision: wrong quantity on line 3. Check it is corrected, then sign.", sign()[0])


class MonthlyEmail(unittest.TestCase):
    def test_submitted_another_way_is_counted_apart(self):
        state, job, inv = ready()
        submit(state, job)
        text = lambda: metrics.month_summary(state, T.year, T.month)[1]
        self.assertIn(f"Pay apps sent: 0, for $0.00.\nSubmitted another way: 1, for {domain.money(inv['amount_cents'])}.", text())
        pay(state, job, inv)
        self.assertIn("days from sending or submitting to payment", text())
        state, job, inv = ready()
        domain.approve_and_send(state, job["id"], "Pat")
        pay(state, job, inv)
        self.assertNotIn("ubmit", text())


class DismissOverHttp(HttpBase):
    def test_past_due_takes_the_permission_it_is_shown_for(self):
        import server
        with server.company_lock(self.company):
            state = server.load_company(self.company)
            state["company"]["profiles"] = server.profiles.profiles(state) + [{"id": "field", "name": "Field", "perms": []}]
            server.save_company(self.company, state)
        eve = self.member("eve", "field")
        key = {"key": f"prompt_pay:{self.job_id}:x"}
        self.assertEqual(self.P("dismiss-row", key, cookie=eve)[0], 403)
        self.assertEqual(self.P("dismiss-row", {"key": f"no_record:{self.job_id}:{day(1)}"}, cookie=eve)[0], 200)
        self.assertEqual(self.P("dismiss-row", key)[0], 200)


if __name__ == "__main__":
    unittest.main()
