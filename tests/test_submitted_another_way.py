"""A pay app submitted outside Duracash (domain/another_way.py): the same checks, locked figures and
dates as an emailed send, nobody emailed on any path, words that say how it went, how each client takes
pay apps, and the figures to type into a portal, equal to the cent with the PDF and the CSV."""

import copy
import json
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

import approve_help
import calendar_feed
import compliance
import domain
import exports
import gcforms
import helper
import job_archive
import payapp_pdf
import payer_page
import trial
from review_help import reviewed
from test_accounts import ServerCase
from test_money_fuzz import Sequence
from test_packet import draft, new_job, new_state
from waiver_help import signed_waiver

TEXTURA = {"how": "portal", "name": "Textura", "confirmation": "123"}


def day(back=0):
    return (date.fromisoformat(domain.local_today()) - timedelta(days=back)).isoformat()


def ready(retainage=10, terms=30, cents=600_000):
    """(state, job, draft): a signed draft with everything it needs."""
    state = new_state()
    job = new_job(state, retainage=retainage, packet="Invoice.")
    domain.update_payer(state, job["payer_id"], {"payment_terms_days": terms})
    domain.record_progress(state, job["id"], cents)
    inv = draft(job)
    for item in inv["packet"]:
        if not item["present"]:
            domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
    approve_help.sign_all(state, job["id"])
    return state, job, inv


def submit(state, job, how=None, **checks):
    return domain.submit_another_way(state, job["id"], {**TEXTURA, **(how or {})}, "Pat", **checks)


class SameAsASend(unittest.TestCase):
    # The delivery facts: the only ones a submission may differ in.
    ONLY_SUBMITTED = {"submitted"}
    ONLY_SENT = {"payer_token", "payer_link_at"}

    def test_the_state_is_a_sends_but_for_the_delivery(self):
        for retainage in (0, 10):
            with self.subTest(retainage=retainage), mock.patch.object(domain, "utcnow", return_value=f"{day()}T15:00:00+00:00"):
                state, job, _ = ready(retainage)
                other = copy.deepcopy(state)
                domain.approve_and_send(state, job["id"], "Pat")
                domain.submit_another_way(other, job["id"], dict(TEXTURA), "Pat")
                a, b = state["jobs"][0], other["jobs"][0]
                ia, ib = a["invoices"][-1], b["invoices"][-1]
                strip = lambda inv: {k: v for k, v in inv.items() if k not in self.ONLY_SUBMITTED | self.ONLY_SENT}
                self.assertEqual(strip(ia), strip(ib))
                self.assertLessEqual(set(ia) ^ set(ib), self.ONLY_SUBMITTED | self.ONLY_SENT)
                rest = lambda job: {k: v for k, v in job.items() if k not in {"invoices", "external_status"}}
                self.assertEqual(rest(a), rest(b))
                self.assertEqual(domain.job_money(a), domain.job_money(b))
                self.assertEqual(len(state["email_log"]), 1)
                self.assertEqual(other["email_log"], [])
                self.assertEqual(domain.follow_up_due(a, state["payers"][0]), domain.follow_up_due(b, other["payers"][0]))

    def test_a_back_dated_day_sets_every_date(self):
        state, job, inv = ready()
        submit(state, job, {"on": day(10)})
        self.assertEqual((inv["sent_on"], domain.sent_day(inv), inv["sent_at"][:10]), (day(10),) * 3)
        self.assertEqual(inv["due_on"], domain.payment_due_on(state["payers"][0], day=day(10)))
        self.assertNotEqual(inv["due_on"], domain.payment_due_on(state["payers"][0]))
        self.assertEqual(domain.follow_up_due(job, state["payers"][0]).date().isoformat(), day(3))
        # Its figures were locked today, whatever day it was submitted: the trial and "billed since" read that.
        self.assertEqual(domain.locked_at(inv)[:10], domain.utcnow()[:10])

    def test_a_trial_counts_it_from_when_it_was_recorded(self):
        state, job, inv = ready()
        trial.start(state["company"])
        submit(state, job, {"on": day(5)})
        self.assertLess(inv["sent_at"], state["company"]["trial"]["started_at"])
        self.assertEqual(trial.status(state)["pay_apps_sent"], 1)

    def test_the_first_days_it_can_have_gone(self):
        state, job, inv = ready()
        for on in (day(-1), day(200), "12/24/2026", "2026-02-31"):
            with self.subTest(on=on), self.assertRaises(domain.GateError) as raised:
                submit(state, job, {"on": on})
            self.assertEqual(set(raised.exception.fields), {"on"})
        with self.assertRaises(domain.GateError) as raised:
            submit(state, job, {"how": "pigeon"})
        self.assertEqual(set(raised.exception.fields), {"how"})
        self.assertEqual(inv["status"], "awaiting_approval")
        submit(state, job, {"on": day(4)})
        # The next one can't have gone before it, and one the same day still sorts after it.
        domain.record_progress(state, job["id"], 800_000)
        nxt = draft(job)
        for item in nxt["packet"]:
            if not item["present"]:
                domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
        approve_help.sign_all(state, job["id"])
        with self.assertRaises(domain.GateError) as raised:
            submit(state, job, {"on": day(5)})
        self.assertIn(inv["number"], raised.exception.fields["on"])
        submit(state, job, {"on": day(4)})
        self.assertGreater(nxt["sent_at"], inv["sent_at"])


class Gates(unittest.TestCase):
    """Whatever refuses a send refuses this in the same words, and changes nothing."""
    def both_refuse(self, state, job, **checks):
        said = []
        for call in (lambda s: domain.approve_and_send(s, job["id"], "Pat", **checks),
                     lambda s: domain.submit_another_way(s, job["id"], dict(TEXTURA), "Pat", **checks)):
            trial_state = copy.deepcopy(state)
            before = json.dumps(trial_state["jobs"][0]["invoices"], sort_keys=True)
            with self.assertRaises(domain.GateError) as raised:
                call(trial_state)
            self.assertEqual(json.dumps(trial_state["jobs"][0]["invoices"], sort_keys=True), before)
            self.assertEqual(trial_state["email_log"], [])
            said.append((str(raised.exception), raised.exception.blockers, raised.exception.extra))
        self.assertEqual(said[0], said[1])
        return said[0]

    def test_documents_signature_review_and_form(self):
        state = new_state()
        job = new_job(state, packet="Invoice.")
        self.both_refuse(state, job)   # no draft
        domain.record_progress(state, job["id"], 500_000)
        self.assertTrue(self.both_refuse(state, job)[1])   # documents missing
        for item in draft(job)["packet"]:
            domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
        self.both_refuse(state, job)   # nobody signed
        approve_help.sign_all(state, job["id"])
        self.both_refuse(state, job, reviewed="an older version")

        def their_form(_state, _job_id):
            raise domain.GateError("Their form can't be filled.")
        self.both_refuse(state, job, client_form_check=their_form)
        domain.submit_another_way(state, job["id"], dict(TEXTURA), "Pat", check_only=True)
        self.assertIsNone(draft(job).get("sent_at"))

    def test_an_unconditional_waiver_takes_the_reason(self):
        state, job, inv = ready()
        rec = signed_waiver(state, job["id"], "unconditional_progress")
        inv.setdefault("extra_record_ids", []).append(rec["id"])
        approve_help.sign_all(state, job["id"])
        said = self.both_refuse(state, job)
        self.assertTrue(said[2].get("unconditional_waiver") or said[2].get("waiver_question"), said)


class NobodyIsEmailed(unittest.TestCase):
    def test_not_on_submit_revise_delete_pull_back_or_payment(self):
        state, job, inv = ready()
        submit(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        self.assertNotIn("submitted", inv)
        self.assertEqual(inv["revisions"][-1]["submitted"]["name"], "Textura")
        self.assertIn("submitted through Textura", state["audit"][-1]["detail"])
        approve_help.sign_all(state, job["id"])
        submit(state, job, {"how": "paper"})
        domain.void_sent_pay_app(state, job["id"], inv["id"], "Billed twice", "Pat")
        self.assertIn("still has to be withdrawn there", " ".join(a["detail"] for a in state["audit"] if a["action"] == "void_sent"))
        self.assertEqual(state["email_log"], [])

        state, job, inv = ready()
        submit(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        domain.void_draft(state, job["id"], "Pat")
        self.assertIn("still has to be withdrawn there", state["audit"][-1]["detail"] + state["audit"][-2]["detail"])
        self.assertEqual(state["email_log"], [])

        state, job, inv = ready()
        submit(state, job)
        domain.match_payment(state, job["id"], inv["amount_cents"], "CHK-1")
        self.assertEqual((inv["status"], state["email_log"]), ("paid", []))

    def test_no_email_address_is_needed(self):
        state, job, inv = ready()
        job["playbook_required"] = False   # a job from before the playbook had to be complete
        state["payers"][0]["ap_email"] = ""
        submit(state, job)
        self.assertEqual(inv["status"], "sent")

    def test_a_reminder_the_person_sends_still_goes_and_says_how_it_went(self):
        state, job, inv = ready()
        submit(state, job, {"on": day(20)})
        domain.record_follow_up(state, job["id"], "Pat")
        self.assertEqual([e["kind"] for e in state["email_log"]], ["follow_up"])
        self.assertIn(f"submitted through Textura {day(20)}", state["email_log"][0]["body"])

    def test_an_earlier_emailed_version_is_not_sent_again(self):
        state, job, inv = ready()
        domain.approve_and_send(state, job["id"], "Pat")
        email = state["email_log"][0]
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        email["at"] = "2020-01-01T00:00:00+00:00"
        approve_help.sign_all(state, job["id"])
        submit(state, job)
        self.assertTrue(domain.email_moot(job, email))
        self.assertEqual(len(state["email_log"]), 1)


class ItSaysHowItWent(unittest.TestCase):
    CASES = [({"how": "portal", "name": "Textura", "confirmation": "123"}, "Submitted through Textura on Dec 24, 2026, confirmation 123"),
             ({"how": "portal"}, "Submitted through their portal on Dec 24, 2026"),
             ({"how": "paper"}, "Submitted on paper on Dec 24, 2026"),
             ({"how": "own_email"}, "Submitted by email outside Duracash on Dec 24, 2026"),
             ({"how": "other", "name": "Fax"}, "Submitted another way (Fax) on Dec 24, 2026"),
             ({"how": "other"}, "Submitted another way on Dec 24, 2026")]

    def test_the_words(self):   # tests/js/submitted.test.mjs has the same table
        for went, words in self.CASES:
            self.assertEqual(domain.submitted_text({"submitted": {**went, "on": "2026-12-24"}}), words)
        self.assertEqual((domain.submitted_text({"sent_on": "2026-12-24"}), domain.went_words({})), ("", "sent"))

    def test_every_place_that_tells_it(self):
        state, job, inv = ready()
        submit(state, job, {"on": day(2)})
        said = domain.submitted_text(inv)
        view = domain.job_view(state, job)
        rows = exports.payapps_rows(state)
        places = {
            "status": view["external_status"], "history": state["audit"][-1]["detail"],
            "export": rows[1][rows[0].index("Submitted another way")],
            "job file": job_archive.summary_text(state, job) if hasattr(job_archive, "summary_text") else said,
            "contact": " ".join(r["text"] for r in domain.contact_log(state, job["id"])[0]),
        }
        for place, text in places.items():
            self.assertIn(said, text, place)
            self.assertNotRegex(text, r"(?i)\bemailed (?!nobody)|delivered|opened", place)
        self.assertEqual(rows[1][rows[0].index("Status")], "Submitted")
        pdf = payapp_pdf.for_invoice(state, job["id"], inv["id"])[0]
        self.assertIn(b"Submitted by Pat", pdf)
        self.assertNotIn(b"Sent by", pdf)

    def test_words_from_the_form_are_kept_to_one_line(self):
        state, job, inv = ready()
        submit(state, job, {"name": "Tex\n\ttura" + "x" * 200, "confirmation": "=1+1"})
        self.assertTrue(inv["submitted"]["name"].startswith("Tex tura"))
        self.assertLessEqual(len(inv["submitted"]["name"]), 80)

    def test_the_georgia_clock_runs_from_the_day_submitted(self):
        state, job, inv = ready()
        clock = lambda: [c["sent_on"].isoformat() for c in domain.ga_waiver_clocks(state, job)]
        item = next(i for i in inv["packet"] if i.get("waiver_kind"))
        item.update(present=False, override=None)
        rec = signed_waiver(state, job["id"], "conditional_progress", "Conditional waiver")
        domain.attach_record_to_packet(state, job["id"], item["id"], rec["id"], "Pat")
        domain.confirm_packet_item(state, job["id"], item["id"], "Pat", answer="conditional")
        approve_help.sign_all(state, job["id"])
        submit(state, job, {"on": day(70)})
        self.assertEqual(inv["submitted"]["file_ids"], rec["file_ids"])
        self.assertEqual(clock(), [day(70)])
        clocks = compliance.job_liens(state, job, date.fromisoformat(day()))["waiver_clocks"]
        self.assertEqual([(c["went"], c["sent_on"]) for c in clocks], [("submitted through Textura", day(70))])
        self.assertIn("the lien waiver submitted through Textura", domain.affidavit_rows(state, job, date.fromisoformat(day()))[0]["text"])
        self.assertIn(rec["file_ids"][0], domain._sent_file_ids(state, job))
        self.assertIn("affidavit", [r["kind"] for r in domain.affidavit_rows(state, job, date.fromisoformat(day()))])
        # Revised and submitted again later: the first one's 90 days are the ones that run out first.
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        approve_help.sign_all(state, job["id"])
        submit(state, job, {"how": "paper"})
        self.assertEqual(clock(), [day(70)])
        self.assertEqual(domain.ga_waiver_clocks(state, job)[0]["went"], "submitted through Textura")   # the one whose day it is


class Playbook(unittest.TestCase):
    def test_how_they_take_pay_apps(self):
        state, job, _ = ready()
        payer = state["payers"][0]
        update = lambda **v: domain.update_payer(state, payer["id"], v)
        self.assertEqual(domain.client_takes(payer), "email")
        with self.assertRaises(domain.GateError) as raised:
            update(takes_payapps="portal", portal_name="", portal_url="")
        self.assertEqual(set(raised.exception.fields), {"portal_name"})
        update(takes_payapps="portal", portal_name=" GCPay ", portal_url="gcpay.example.com")
        self.assertEqual((domain.client_takes(payer), payer["portal_name"], payer["portal_url"]), ("portal", "GCPay", "https://gcpay.example.com"))
        update(phone="(404) 555-0111")   # another box keeps it
        self.assertEqual(payer["portal_name"], "GCPay")
        update(takes_payapps="paper", portal_name="GCPay", portal_url="javascript:alert(1)")
        self.assertEqual((domain.client_takes(payer), payer.get("portal_name"), payer.get("portal_url")), ("paper", None, None))
        update(takes_payapps="email")
        self.assertNotIn("takes_payapps", payer)

    def test_only_a_plain_web_address(self):
        for bad in ("javascript:alert(1)", "JaVaScript:alert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://a.example.com", "//evil.example.com",
                    "https://user:pw@a.example.com", "https://a.example.com@evil.example.com", "https://localhost", "https://a b.example.com",
                    'https://a.example.com/"onclick="x', "https://a.example.com/<b>", "https://a.example.com\\@evil.example.com", "https://a.example.com:99999",
                    "https://a.example.com/\x00", "https://" + "a" * 600 + ".example.com"):
            self.assertEqual(domain.clean_portal_url(bad)[0], "", bad)
            self.assertTrue(domain.clean_portal_url(bad)[1], bad)
        for good, kept in (("https://a.example.com/x?y=1#z", "https://a.example.com/x?y=1#z"), ("http://a.example.com", "http://a.example.com"),
                           ("a.example.com:8443/in", "https://a.example.com:8443/in"), ("", "")):
            self.assertEqual(domain.clean_portal_url(good), (kept, ""))

    def test_the_to_do_row_asks_a_portal_client_for_no_email(self):
        state, job, _ = ready()
        payer = state["payers"][0]
        payer["ap_email"] = ""
        row = lambda: next(r["text"] for r in domain.today_rows(state) if r["kind"] == "ready")
        self.assertIn("Add the pay app email", row())
        payer.update(takes_payapps="portal", portal_name="Textura")
        self.assertNotIn("pay app email", row())


class Figures(unittest.TestCase):
    def test_equal_to_the_pdf_and_the_csv_over_many_schedules(self):
        """The rows, totals and summary to type in, against what the PDF prints and the CSV exports."""
        seen, with_rows = 0, 0
        for seed in range(150):
            seq = Sequence(random.Random(9000 + seed))
            for _ in range(18):
                seq.step()
            csv = {r[0]: r for r in exports.payapps_rows(seq.state)}
            for inv in seq.job["invoices"]:
                sheet = domain.payapp_sheet(seq.job, inv)
                printed = [t.replace("\\(", "(").replace("\\)", ")") for t in
                           re.findall(r"\(((?:\\.|[^\\)])*)\) Tj", payapp_pdf.for_invoice(seq.state, seq.id, inv["id"])[0].decode("latin-1"))]
                runs = re.sub(r"\s+", " ", " | ".join(printed))
                money = lambda c: f"{c / 100:,.2f}"
                where = f"seed {seed} {inv['number']}"
                if sheet["totals"]["scheduled"] is not None:
                    with_rows += 1
                    for r in sheet["rows"]:
                        left = " ".join(money(r[k]) for k in ("scheduled", "previous", "this_period", "stored"))
                        right = " ".join([money(r["to_date"]), f"{r['pct']}%", money(r["balance"]), money(r["retainage"])])
                        self.assertRegex(runs, r"(?<![\d,.-])" + re.escape(left) + r" (?:[^|]* )?" + re.escape(right), where)
                        self.assertEqual(r["previous"] + r["this_period"] + r["stored"], r["to_date"], where)
                    t = sheet["totals"]
                    for k in ("scheduled", "previous", "this_period", "stored", "to_date", "balance", "retainage"):
                        self.assertEqual(t[k], sum(r[k] for r in sheet["rows"]), where)
                    self.assertIn("Totals " + " ".join(money(t[k]) for k in ("scheduled", "previous", "this_period", "stored")), runs, where)
                    if inv["status"] != "void":   # a deleted one's sheet is no longer kept in step, and isn't offered
                        self.assertEqual(t["to_date"], sheet["summary"]["completed"], where)
                self.assertEqual(sheet["summary"], payapp_pdf.summary(seq.job, inv))
                if inv["number"] in csv and inv["status"] != "void":
                    self.assertEqual(exports.dollars(sheet["summary"]["due"]), csv[inv["number"]][4], where)
                seen += 1
        self.assertGreater(seen, 300)
        self.assertGreater(with_rows, 200)

    def test_the_client_forms_read_the_same_rows(self):
        self.assertIs(gcforms.sheet_rows, payapp_pdf.sheet_rows)

    def test_a_retainage_release_and_a_change_order_alone_go_the_same_way(self):
        from test_retainage import done_and_paid
        state = new_state()
        job = new_job(state, retainage=10, packet="Invoice.")
        done_and_paid(state, job)
        sent = len(state["email_log"])
        domain.draft_retainage_release(state, job["id"], actor="Pat")
        for item in draft(job)["packet"]:
            if not item["present"]:
                domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
        approve_help.sign_all(state, job["id"])
        inv = draft(job)
        submit(state, job)
        self.assertEqual((inv["status"], len(state["email_log"])), ("sent", sent))
        self.assertEqual(domain.payapp_sheet(job, inv)["summary"]["due"], inv["amount_cents"])


class EveryVersion(unittest.TestCase):
    """The Dec 24 review: a pay app can go more than once, by email and another way, and be recorded
    days after it went."""
    def again(self, state, job, inv):
        """Back to a draft and signed again."""
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        for item in inv["packet"]:
            if not item["present"]:
                domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
        approve_help.sign_all(state, job["id"])

    def pulled(self, state, job, inv):
        """What Pull back emailed and kept, then what Delete draft does to the same pay app revised."""
        out = []
        for back in (lambda s, i: domain.void_sent_pay_app(s, job["id"], i, "Billed twice", "Pat"),
                     lambda s, i: (domain.revise_sent_pay_app(s, job["id"], i, "Wrong", "Pat"), domain.void_draft(s, job["id"], "Pat"))):
            s = copy.deepcopy(state)
            back(s, inv["id"])
            out.append(([e for e in s["email_log"] if e["kind"] == "pay_app_withdrawn"],
                        " ".join(a["detail"] for a in s["audit"] if a["action"] in {"void_sent", "void_draft"})))
        return out

    def test_emailed_then_submitted_tells_the_client_of_the_one_they_hold(self):
        state, job, inv = ready()
        domain.approve_and_send(state, job["id"], "Pat")
        emailed = inv["amount_cents"]
        self.again(state, job, inv)
        submit(state, job)
        inv["amount_cents"] += 12_300   # corrected
        for emails, said in self.pulled(state, job, inv):
            self.assertEqual(len(emails), 1)
            self.assertIn(f"({domain.money(emailed)}), sent {day()}", emails[0]["body"])
            self.assertNotIn(domain.money(inv["amount_cents"]), emails[0]["body"])
            self.assertIn("Submitted through Textura", said)
            self.assertIn("that version still has to be withdrawn there", said)
            self.assertNotIn("emailed nobody", said)

    def test_submitted_then_emailed_still_says_to_withdraw_it_there(self):
        state, job, inv = ready()
        submit(state, job)
        self.again(state, job, inv)
        domain.approve_and_send(state, job["id"], "Pat")
        for emails, said in self.pulled(state, job, inv):
            self.assertEqual(len(emails), 1)
            self.assertIn("confirmation 123; that version still has to be withdrawn there", said)

    def test_submitted_two_ways_names_both(self):
        state, job, inv = ready()
        submit(state, job)
        self.again(state, job, inv)
        submit(state, job, {"how": "paper"})
        for emails, said in self.pulled(state, job, inv):
            self.assertEqual(emails, [])
            self.assertRegex(said, r"through Textura.*on paper.*Duracash emailed nobody, so each still has to be withdrawn there")

    def second(self, state, job, cents=900_000, **how):
        domain.record_progress(state, job["id"], cents)
        inv = draft(job)
        for item in inv["packet"]:
            if not item["present"]:
                domain.resolve_packet_item(state, job["id"], item["id"], reason="test")
        approve_help.sign_all(state, job["id"])
        if how:
            submit(state, job, how)
        return inv

    def test_a_payment_a_later_pay_app_counted_stays(self):
        for back in (0, 1, 3):
            with self.subTest(back=back):
                state, job, inv = ready()
                submit(state, job, {"on": day(10)})
                domain.match_payment(state, job["id"], inv["amount_cents"], "C1")
                later = self.second(state, job, on=day(back))
                with self.assertRaises(domain.GateError) as said:
                    domain.take_off_payment(state, job["id"], job["payments"][0]["id"], "Bounced", "Pat")
                self.assertIn(f"{later['number']} went out after this payment", str(said.exception))

    def test_a_payment_recorded_after_it_went_comes_off(self):
        # Drafted and submitted two days ago, a payment recorded yesterday, the submission today: what
        # the client has never showed the payment.
        for on, refused in ((2, False), (1, True)):
            state, job, inv = ready()
            submit(state, job, {"on": day(10)})
            at = lambda back: mock.patch.object(domain, "utcnow", return_value=f"{day(back)}T15:00:00+00:00")
            with at(2):
                later = self.second(state, job)
            later["created_at"] = f"{day(2)}T15:00:00+00:00"
            with at(1):
                domain.match_payment(state, job["id"], inv["amount_cents"], "C1")
            submit(state, job, {"on": day(on)})
            off = lambda: domain.take_off_payment(state, job["id"], job["payments"][0]["id"], "Bounced", "Pat")
            if refused:
                self.assertRaises(domain.GateError, off)   # the same day: it can have shown it
                continue
            later["unconditional_override"] = {"by": "Pat"}   # an unconditional waiver went with it: it says paid
            self.assertRaises(domain.GateError, off)
            del later["unconditional_override"]
            off()
            self.assertEqual((job["payments"], inv["status"]), ([], "sent"))

    def test_retainage_a_later_pay_app_was_locked_with_stays(self):
        state, job, inv = ready()
        submit(state, job, {"on": day(10)})
        domain.match_payment(state, job["id"], inv["amount_cents"], "C1")
        domain.record_retainage_payment(state, job["id"], 20_000, "R1")
        later = self.second(state, job, on=day(3))
        self.assertEqual(later["contract_at_send"]["released_cents"], 20_000)
        with self.assertRaises(domain.GateError):
            domain.take_off_retainage(state, job["id"], domain.retainage_payment_id(job["retainage_payments"][0], 0), "Bounced", "Pat")

    def test_taking_payments_off_leaves_how_it_went(self):
        state, job, inv = ready()
        submit(state, job, {"on": day(3)})
        was = job["external_status"]
        self.assertIn("Submitted through Textura", was)
        domain.match_payment(state, job["id"], 1000, "a")
        domain.match_payment(state, job["id"], 1000, "b")
        for payment in list(job["payments"]):
            domain.take_off_payment(state, job["id"], payment["id"], "Bounced", "Pat")
        self.assertEqual((inv["status"], job["external_status"]), ("sent", was))

    def test_a_date_noted_about_the_pay_app_before_holds_nothing(self):
        state, job, inv = ready()
        payer = state["payers"][0]
        submit(state, job, {"on": day(20)})
        noted = (date.fromisoformat(day()) + timedelta(days=40)).isoformat()
        with mock.patch.object(domain, "utcnow", return_value=f"{day(1)}T15:00:00+00:00"):
            domain.note_contact(state, job["id"], "Call later", noted, "Pat")
            self.assertEqual(domain.follow_up_due(job, payer).date().isoformat(), noted)
            domain.match_payment(state, job["id"], inv["amount_cents"], "C1")
        later = self.second(state, job, on=day(9))
        self.assertEqual(domain.follow_up_due(job, payer).date().isoformat(), day(2))   # counted from the day it went
        self.assertIn(("follow_up", later["id"]), [(r["kind"], r.get("invoice_id")) for r in domain.today_rows(state)])
        domain.record_follow_up(state, job["id"], "Pat")

    def test_proof_is_of_the_submission_it_was_added_to(self):
        state, job, inv = ready()
        with mock.patch.object(domain, "utcnow", return_value=f"{day()}T00:00:01+00:00"):
            submit(state, job, {"confirmation": "111"})
        domain.add_job_record(state, job["id"], "c111.pdf", "other", "", "Pat")
        rec = job["records"][-1]
        domain.attach_submission_proof(state, job["id"], inv["id"], rec["id"], "Pat")
        self.again(state, job, inv)
        submit(state, job, {"confirmation": "222"})
        self.assertEqual(rec["proof_submitted_at"], inv["revisions"][-1]["submitted"]["at"])
        self.assertNotEqual(rec["proof_submitted_at"], inv["submitted"]["at"])


class OverHttp(ServerCase):
    def made(self, email):
        cookie, _ = self.signup(email)
        self.request("POST", "/api/jobs", {"name": "Elm", "customer": "Elm GC", "contract_cents": 4_000_000, "retainage_pct": 10, "address": "9 Elm St, Atlanta, GA 30307",
                                           "approver": "Al", "ap_email": "ap@elm.example", "phone": "(404) 555-0100", "role": "GC"}, cookie=cookie)
        job = self.request("GET", "/api/state", cookie=cookie)[1]["jobs"][0]
        self.bill(cookie, job["id"])
        return cookie, job["id"]

    def job(self, cookie, jid):
        return self.request("GET", f"/api/jobs/{jid}", cookie=cookie)[1]["job"]

    def bill(self, cookie, jid):
        line = self.job(cookie, jid)["sov"]["lines"][0]["id"]
        res, data = self.request("POST", f"/api/jobs/{jid}/sov-progress", {"done": {line: "0.25"}}, cookie=cookie)
        self.assertEqual(res.status, 200, data)

    def clear(self, cookie, jid):
        for item in self.job(cookie, jid)["invoices"][-1]["packet"]:
            self.request("POST", f"/api/jobs/{jid}/resolve/{item['id']}", {"reason": "On file"}, cookie=cookie)

    def test_the_whole_way(self):
        cookie, jid = self.made("way@example.com")
        res, data = self.request("POST", f"/api/jobs/{jid}/submit-another-way", TEXTURA, cookie=cookie)
        self.assertEqual(res.status, 409, "the documents come first")
        self.clear(cookie, jid)
        stamp = reviewed(self, jid, cookie)
        self.assertEqual(self.request("POST", f"/api/jobs/{jid}/submit-another-way", TEXTURA, cookie=cookie)[0].status, 409, "it must be looked over")
        body = {**TEXTURA, **stamp, "today": day()}
        inv = self.job(cookie, jid)["invoices"][-1]
        # Proof is only for one that was submitted.
        up = lambda: self.request("POST", f"/api/import/file?job={jid}&file=1&kind=other&proof_of={inv['id']}", raw=b"%PDF-1.4\n%%EOF",
                                  cookie=cookie, headers={"X-Filename": "receipt.pdf", "Content-Type": "application/pdf"})
        self.assertEqual(up()[0].status, 409)
        # The same save twice, as when its answer was lost: recorded once.
        once = {"X-Duracash-Request": "0f0e0d0c-0b0a-4908-8706-050403020100"}
        first = self.request("POST", f"/api/jobs/{jid}/submit-another-way", body, cookie=cookie, headers=once)
        again = self.request("POST", f"/api/jobs/{jid}/submit-another-way", body, cookie=cookie, headers=once)
        self.assertEqual((first[0].status, again[0].status, again[1].get("repeated")), (200, 200, True), again[1])
        self.assertEqual(self.request("POST", f"/api/jobs/{jid}/submit-another-way", body, cookie=cookie)[0].status, 409)
        job = self.job(cookie, jid)
        sent = job["invoices"][-1]
        self.assertEqual((sent["status"], sent["submitted"]["confirmation"], sent["emails"] if "emails" in sent else []), ("sent", "123", []))
        self.assertEqual(first[1].get("email_log_total") or 0, 0)
        res, data = up()
        self.assertEqual(res.status, 200, data)
        proof = [r for r in self.job(cookie, jid)["records"] if r.get("proof_invoice_id") == inv["id"]]
        self.assertEqual(len(proof), 1)
        res, sheet = self.request("GET", f"/api/jobs/{jid}/payapp/{inv['id']}/figures", cookie=cookie)
        self.assertEqual((res.status, sheet["summary"]["due"]), (200, sent["amount_cents"]))
        other, _ = self.signup("else@example.com")
        self.assertEqual(self.request("GET", f"/api/jobs/{jid}/payapp/{inv['id']}/figures", cookie=other)[0].status, 404)
        self.assertEqual(self.request("GET", f"/api/jobs/{jid}/payapp/{inv['id']}/figures")[0].status, 401)
        res, data = self.request("POST", f"/api/jobs/{jid}/void-sent/{inv['id']}", {"reason": "Wrong"}, cookie=cookie)
        self.assertEqual((res.status, data.get("email_log_total") or 0), (200, 0), data)

    def test_an_unconfirmed_email_holds_the_send_but_not_this(self):
        self.mail_on()
        with mock.patch.dict(os.environ, {}):
            cookie, _ = self.signup("unconfirmed@example.com", confirm=False)
            self.request("POST", "/api/jobs", {"name": "Elm", "customer": "Elm GC", "contract_cents": 4_000_000, "address": "9 Elm St, Atlanta, GA 30307",
                                               "approver": "Al", "ap_email": "ap@elm.example", "phone": "(404) 555-0100", "role": "GC"}, cookie=cookie)
            jid = self.request("GET", "/api/state", cookie=cookie)[1]["jobs"][0]["id"]
            self.bill(cookie, jid)
            self.clear(cookie, jid)
            stamp = reviewed(self, jid, cookie)
            res, data = self.request("POST", f"/api/jobs/{jid}/send", stamp, cookie=cookie)
            self.assertEqual(res.status, 409)
            self.assertIn("Confirm your email", data["error"])
            before = len(self.sink.messages)
            self.assertEqual(self.request("POST", f"/api/jobs/{jid}/submit-another-way", {**TEXTURA, **stamp}, cookie=cookie)[0].status, 200)
            self.assertEqual(len(self.sink.messages), before)
            # Pulled back: nobody is emailed, so it needs no confirmed email; with an emailed version under it, it does.
            inv = self.job(cookie, jid)["invoices"][-1]
            with mock.patch.object(domain, "emailed_version", return_value=inv):
                res, data = self.request("POST", f"/api/jobs/{jid}/void-sent/{inv['id']}", {"reason": "Wrong"}, cookie=cookie)
                self.assertEqual(res.status, 409)
                self.assertIn("Confirm your email", data["error"])
            self.assertEqual(self.request("POST", f"/api/jobs/{jid}/void-sent/{inv['id']}", {"reason": "Wrong"}, cookie=cookie)[0].status, 200)

    def test_it_takes_the_permission_to_send(self):
        self.assertEqual(domain.profiles.JOB_ACTION_PERMS["submit-another-way"], domain.profiles.JOB_ACTION_PERMS["send"])

    def test_the_read_only_demo_refuses(self):
        with mock.patch.dict(os.environ, {"DURACASH_DEMO": "readonly"}):
            res, _ = self.request("POST", "/api/auth/demo", {})
            cookie = (res.getheader("Set-Cookie") or "").split(";")[0]
            jid = self.request("GET", "/api/state", cookie=cookie)[1]["jobs"][0]["id"]
            res, data = self.request("POST", f"/api/jobs/{jid}/submit-another-way", TEXTURA, cookie=cookie)
            self.assertEqual((res.status, data.get("read_only")), (403, True))


if __name__ == "__main__":
    unittest.main()
