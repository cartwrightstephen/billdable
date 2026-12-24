"""What the app says and does under Georgia's rules (Dec 24 red flags): who owns the property, the
90 days on a signed waiver, a visit after the work is done, contract payment words, public
retainage, a DBE certificate under recheck, and stored materials on Figures to copy.
Dates are worked by hand. Sources: docs/georgia-prompt-pay.md."""

import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compliance
import domain
import liens
import prompt_pay
import reminders
from test_r2_ga_last_money import GA, pay_app_with_waiver, retainage_job
from test_submitted_another_way import ready
from waiver_help import signed_waiver

D = date.fromisoformat
ROOT = Path(__file__).resolve().parents[1]


def company(client_type="gc", **job):
    return {"company": {"name": "Pine"}, "audit": [], "files": [], "daily_records": [], "inbox": [], "tasks": [], "task_assignments": {}, "email_log": [],
            "payers": [{"id": "p1", "name": "Northline", "ap_email": "ap@n.example", "phone": "(404) 555-0100", "approver": "Sam", "client_type": client_type}],
            "jobs": [{"id": "j1", "name": "Oak", "code": "OAK", "payer_id": "p1", "invoices": [{"id": "i1", "number": "PA-1", "status": "sent", "amount_cents": 50_000}],
                      "payments": [], "change_orders": [], "records": [], "contract_cents": 100_000, "address": "1 Oak St, Atlanta, GA 30301", **job}]}


def look(state, today):
    return compliance.job_liens(state, state["jobs"][0], D(today))


def by_key(picture):
    return {r["key"]: r for r in picture["deadlines"]}


def reminded(state, today):
    d = D(today)
    return [i["text"] for i in reminders.build(state, datetime(d.year, d.month, d.day, 15, tzinfo=timezone.utc)) if i["kind"] == "compliance"]


class WhoOwnsTheProperty(unittest.TestCase):
    """Item 2: two questions, one saved answer each, read by the lien dates and prompt pay."""

    def test_a_public_job_under_a_contractor_shows_the_bond_and_no_lien_dates(self):
        state = company()
        compliance.set_job_liens(state, "j1", {"last_furnished_on": "2026-09-10"}, "Pat")
        self.assertTrue(any("claim of lien" in t for t in reminded(state, "2026-11-27")))
        prompt_pay.set_terms(state, "j1", {"owner": "public"}, "Pat", D("2026-11-27"))
        p = look(state, "2026-11-27")
        self.assertEqual((p["tier"], p["owner"], p["public"], p["ask_owner"]), ("contractor", "public", True, False))
        self.assertTrue(all(r["status"] == "not_needed" for r in p["deadlines"]))
        self.assertIn("payment bond", " ".join(b["text"] for b in p["bond"]))
        self.assertFalse([b for b in p["bond"] if any(ch.isdigit() for ch in b["text"])], "a checklist, with no dates or counts")
        self.assertEqual(reminded(state, "2026-11-27"), [])

    def test_the_affidavit_deadline_stays_on_a_public_job(self):
        for owner in ("public", "small_local", "federal"):
            state = company()
            compliance.set_job_liens(state, "j1", {"owner": owner, "waiver_signed_on": "2026-09-09"}, "Pat")
            row = by_key(look(state, "2026-11-27"))["affidavit_nonpayment"]
            self.assertEqual((row["counted"], row["status"]), ("2026-12-08", "due_soon"), owner)
            self.assertEqual(len(reminded(state, "2026-11-27")), 1)
            self.assertIn("Affidavit of nonpayment", reminded(state, "2026-11-27")[0])

    def test_not_known_keeps_the_dates_and_asks(self):
        for kind in ("gc", "sub", "other"):
            state = company(kind)
            compliance.set_job_liens(state, "j1", {"last_furnished_on": "2026-09-10"}, "Pat")
            p = look(state, "2026-11-27")
            self.assertEqual((p["owner"], p["public"], p["ask_owner"], by_key(p)["lien_claim"]["status"]), ("", False, True, "due_soon"), kind)
            self.assertTrue(reminded(state, "2026-11-27"))
        for kind in ("owner", "homeowner"):
            self.assertFalse(look(company(kind), "2026-11-27")["ask_owner"], kind)

    def test_one_answer_both_ways(self):
        state = company()
        compliance.set_job_liens(state, "j1", {"tier": "lower", "owner": "federal"}, "Pat")
        f = prompt_pay.facts(state, state["jobs"][0])
        self.assertEqual((f["hired"], f["owner"]), ("lower", "federal"))
        prompt_pay.set_terms(state, "j1", {"hired": "contractor", "owner": "private", "property": "commercial"}, "Pat", D("2026-11-27"))
        p = look(state, "2026-11-27")
        self.assertEqual((p["tier"], p["owner"], p["saved"]["tier"], p["saved"]["owner"]), ("contractor", "private", "contractor", "private"))
        # The rest of each page's answers stay when the other saves.
        compliance.set_job_liens(state, "j1", {"tier": "contractor", "owner": "public"}, "Pat")
        self.assertEqual(state["jobs"][0]["prompt_pay"]["property"], "commercial")
        prompt_pay.set_terms(state, "j1", {"hired": "", "owner": ""}, "Pat", D("2026-11-27"))
        self.assertEqual((look(state, "2026-11-27")["tier_from"], look(state, "2026-11-27")["owner"]), ("client", ""))

    def test_an_owner_changed_later_brings_the_dates_back(self):
        state = company()
        body = {"last_furnished_on": "2026-09-10", "noc_filed_on": "2026-08-01"}
        compliance.set_job_liens(state, "j1", {**body, "owner": "public"}, "Pat")
        self.assertEqual(by_key(look(state, "2026-11-27"))["lien_claim"]["status"], "not_needed")
        compliance.set_job_liens(state, "j1", {**body, "owner": "private"}, "Pat")
        p = look(state, "2026-11-27")
        self.assertEqual((by_key(p)["lien_claim"]["counted"], by_key(p)["lien_claim"]["status"], p["bond"]), ("2026-12-09", "due_soon", []))

    def test_old_saved_jobs_marked_public_stay_public(self):
        state = company()
        state["compliance"] = {"liens": {"j1": {"state": "", "tier": "public", "done": {}, "skipped": []}}}
        p = look(state, "2026-11-27")
        self.assertEqual((p["public"], p["tier"], p["owner"], p["ask_owner"]), (True, "contractor", "", True), "which kind of public owner is asked")
        self.assertTrue(prompt_pay.facts(state, state["jobs"][0])["owner_public"])
        # Saving something else, or who hired you, doesn't lose it; a private owner said on purpose does.
        compliance.set_job_liens(state, "j1", {"tier": "contractor", "owner": "", "last_furnished_on": "2026-09-10"}, "Pat")
        compliance.set_job_liens(state, "j1", {"tier": "contractor", "last_furnished_on": "2026-09-10"}, "Pat")
        self.assertTrue(look(state, "2026-11-27")["public"])
        compliance.set_job_liens(state, "j1", {"owner": "private"}, "Pat")
        self.assertFalse(look(state, "2026-11-27")["public"])
        # A page open since before the change still sends "public" as who hired you.
        compliance.set_job_liens(state, "j1", {"tier": "public"}, "Pat")
        self.assertTrue(prompt_pay.facts(state, state["jobs"][0])["owner"] == "private")

    def test_answers_that_disagree_from_before_use_the_newer(self):
        state = company()
        state["jobs"][0]["prompt_pay"] = {"hired": "owner", "updated_at": "2026-12-01T10:00:00+00:00"}
        state["compliance"] = {"liens": {"j1": {"tier": "lower", "updated_at": "2026-12-02T10:00:00+00:00"}}}
        self.assertEqual((look(state, "2026-12-10")["tier"], prompt_pay.facts(state, state["jobs"][0])["hired"]), ("lower", "lower"))
        state["compliance"]["liens"]["j1"]["updated_at"] = "2026-11-02T10:00:00+00:00"
        self.assertEqual((look(state, "2026-12-10")["tier"], prompt_pay.facts(state, state["jobs"][0])["hired"]), ("owner", "owner"))

    def test_a_lien_step_already_done_still_shows(self):
        state = company()
        compliance.set_job_liens(state, "j1", {"owner": "public", "last_furnished_on": "2026-09-10", "done": {"lien_claim": "2026-10-01"}}, "Pat")
        self.assertEqual((by_key(look(state, "2026-11-27"))["lien_claim"]["status"], reminded(state, "2026-11-27")), ("done", []))

    def test_the_bond_checklist_is_kept(self):
        state = company()
        compliance.set_job_liens(state, "j1", {"owner": "public", "bond": ["copy", "nonsense"]}, "Pat")
        self.assertEqual([b["key"] for b in look(state, "2026-11-27")["bond"] if b["done"]], ["copy"])
        compliance.set_job_liens(state, "j1", {"owner": "public"}, "Pat")
        self.assertEqual([b["key"] for b in look(state, "2026-11-27")["bond"] if b["done"]], ["copy"], "a page that doesn't send it leaves it")

    def test_a_wrong_owner_is_refused(self):
        with self.assertRaises(domain.GateError) as e:
            compliance.set_job_liens(company(), "j1", {"owner": "martian"}, "Pat")
        self.assertIn("owner", e.exception.fields)


def on_paper(sent="2026-09-20", **waiver):
    """PA-01 submitted through a portal on `sent` with no waiver file here; waiver: what was said about one."""
    state, job, inv = ready()
    job["address"] = GA
    domain.submit_another_way(state, job["id"], {"how": "portal", "name": "Textura", "confirmation": "1", "on": domain.local_today()}, "Pat")
    inv.update(sent_on=sent, sent_at=f"{sent}T15:00:00+00:00")
    inv["submitted"].update(on=sent, at=f"{sent}T15:00:00+00:00")
    if waiver:
        said(state, job, inv["id"], **waiver)
    return state, job, inv


def said(state, job, which, today="2026-11-27", **waiver):
    domain.set_waiver_signed(state, job["id"], which, {f"waiver_{k}": v for k, v in waiver.items()}, "Pat", D(today))


def clock(state, job):
    return [(c["sent_on"].isoformat(), c["takes_effect"].isoformat()) for c in domain.ga_waiver_clocks(state, job)]


def kinds(state, job, today):
    return [r["kind"] for r in domain.affidavit_rows(state, job, D(today))]


class NinetyDaysOnAWaiver(unittest.TestCase):
    """Item 3: a waiver signed on paper or in a portal has its 90 days too, from its earliest date."""

    def test_it_asks_when_nothing_here_says(self):
        state, job, inv = on_paper()
        view = domain.job_view(state, job)["invoices"][-1]
        self.assertEqual((clock(state, job), view["waiver_ask"]), ([], True))
        said(state, job, inv["id"], answer="no")
        self.assertEqual((clock(state, job), domain.job_view(state, job)["invoices"][-1]["waiver_ask"]), ([], False))
        job["address"] = "1 Main St, Rochester, NY 14604"
        self.assertNotIn("waiver_ask", domain.job_view(state, job)["invoices"][-1])

    def test_the_earliest_of_form_signing_and_sending(self):
        for dated, signed, start in (("2026-09-10", "2026-09-12", "2026-09-10"),   # dated before it was signed
                                     ("2026-09-18", "2026-09-15", "2026-09-15"),
                                     ("2026-09-30", "", "2026-09-20"), ("", "", "2026-09-20")):
            state, job, _ = on_paper(answer="yes", kind="interim", dated_on=dated, signed_on=signed)
            self.assertEqual(clock(state, job), [(start, (D(start) + timedelta(days=90)).isoformat())])

    def test_a_waiver_file_sent_here_counts_from_the_date_on_it(self):
        state, job, inv = pay_app_with_waiver()
        sent = D(clock(state, job)[0][0])
        self.assertIn("date on the waiver", domain.affidavit_rows(state, job, sent + timedelta(days=70))[0]["text"])
        before = (sent - timedelta(days=9)).isoformat()
        said(state, job, inv["id"], sent.isoformat(), answer="yes", kind="interim", dated_on=before)
        self.assertEqual(clock(state, job)[0][0], before)
        said(state, job, inv["id"], sent.isoformat(), answer="no")
        self.assertEqual(clock(state, job)[0][0], sent.isoformat(), "the file still went")

    def test_one_signed_in_docusign_counts_from_that_day(self):
        state, job, _ = pay_app_with_waiver()
        sent = D(clock(state, job)[0][0])
        rec = next(r for r in job["records"] if r["kind"] == "waiver")
        rec["signed_on"] = (sent - timedelta(days=2)).isoformat()
        self.assertEqual(clock(state, job)[0][0], rec["signed_on"])

    def test_the_whole_of_day_90_is_there_to_file_in(self):
        state, job, _ = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")   # day 90 is Wed Dec 9
        self.assertEqual([kinds(state, job, d) for d in ("2026-11-08", "2026-11-09", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-16", "2026-12-17")],
                         [[], ["affidavit"], ["affidavit"], ["affidavit"], ["waiver_in_effect"], ["waiver_in_effect"], []])
        self.assertEqual(domain.affidavit_rows(state, job, D("2026-12-10"))[0]["digest_on"], "2026-12-10")

    def test_file_by_the_last_business_day_on_or_before_day_89(self):
        # Day 90: Wed Dec 9; Sat Dec 12; Mon Dec 14; Christmas (Fri); New Year's Day (Fri); Sat Dec 26 (day 89 is Christmas)
        for dated, by, day90 in (("2026-09-10", "Tue, Dec 8, 2026", "Wed, Dec 9"), ("2026-09-13", "Fri, Dec 11, 2026", "Sat, Dec 12"), ("2026-09-15", "Fri, Dec 11, 2026", "Mon, Dec 14"),
                                 ("2026-09-26", "Thu, Dec 24, 2026", "Fri, Dec 25"), ("2026-10-03", "Thu, Dec 31, 2026", "Fri, Jan 1"), ("2026-09-27", "Thu, Dec 24, 2026", "Sat, Dec 26")):
            state, job, _ = on_paper(sent="2026-10-05", answer="yes", kind="interim", dated_on=dated)
            words = f"File by {by}: day 90 is {day90}, {'2027' if 'Jan' in day90 else '2026'}, and it isn't settled whether that day still counts."
            today = D("2026-12-08")
            self.assertIn(words, domain.affidavit_rows(state, job, today)[0]["text"], dated)
            p = compliance.job_liens(state, job, today)
            self.assertEqual((by_key(p)["affidavit_nonpayment"]["note"], p["waiver_clocks"][0]["words"]), (words, words))
            compliance.set_job_liens(state, job["id"], {"waiver_signed_on": dated}, "Pat")
            self.assertTrue([t for t in reminded(state, "2026-12-08") if words in t], reminded(state, "2026-12-08"))

    def test_after_the_safe_day_it_says_so_and_day_90_is_never_promised(self):
        state, job, _ = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-09-10"}, "Pat")
        words = "The safe day to file, Tue, Dec 8, 2026, has passed: day 90 is Wed, Dec 9, 2026, and it isn't settled whether that day still counts. Ask a Georgia attorney today."
        self.assertIn(words, domain.affidavit_rows(state, job, D("2026-12-09"))[0]["text"])
        self.assertIn(words, " ".join(reminded(state, "2026-12-09")))
        self.assertEqual(by_key(compliance.job_liens(state, job, D("2026-12-09")))["affidavit_nonpayment"]["status"], "due_soon")

    def test_never_later_than_day_90(self):
        row = by_key(self.typed("2026-09-13"))["affidavit_nonpayment"]
        self.assertEqual((row["counted"], row["file_by"], row["last_day"], row["moved"]), ("2026-12-12", "2026-12-11", "2026-12-12", False), "never later than day 90")

    def typed(self, on):
        state = company()
        compliance.set_job_liens(state, "j1", {"waiver_signed_on": on}, "Pat")
        return look(state, "2026-12-01")

    def test_a_pay_app_pulled_back_keeps_the_clock_until_the_waiver_is_back(self):
        for what in ("returned", "replaced"):
            state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
            domain.void_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
            self.assertEqual(clock(state, job), [("2026-09-10", "2026-12-09")])
            self.assertIn("pulled back", domain.affidavit_rows(state, job, D("2026-12-01"))[0]["text"])
            new = {"kind": "interim", "dated_on": "2026-11-20"} if what == "replaced" else {}
            said(state, job, inv["id"], settled=what, **new)
            self.assertEqual(clock(state, job), [("2026-11-20", "2027-02-18")] if new else [])
            self.assertEqual(kinds(state, job, "2026-12-01"), [])
            said(state, job, inv["id"], settled="")
            self.assertEqual(clock(state, job)[0], ("2026-09-10", "2026-12-09"), "said by mistake")

    def test_revised_with_another_waiver_the_first_ones_days_run_out_first(self):
        state, job, inv = pay_app_with_waiver()
        first = clock(state, job)
        domain.revise_sent_pay_app(state, job["id"], inv["id"], "Wrong quantity", "Pat")
        self.assertEqual(clock(state, job), first, "back to a draft, the client still holds it")
        for item in inv["packet"]:
            if domain.is_waiver_item(item):
                item["attachments"] = []
        inv["extra_record_ids"] = []
        self.assertEqual(clock(state, job), first, "taken off the draft since")
        said(state, job, inv["id"], domain.local_today(), settled="returned")
        self.assertEqual(clock(state, job), [])

    def test_a_draft_never_sent_has_none(self):
        state, job, inv = ready()
        job["address"] = GA
        said(state, job, inv["id"], answer="yes", kind="interim", dated_on="2026-09-10")
        self.assertEqual(clock(state, job), [])
        domain.void_draft(state, job["id"], "Pat")
        self.assertEqual(clock(state, job), [])

    def test_paid_in_full_ends_it_a_part_payment_doesnt(self):
        state, job, inv = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        domain.match_payment(state, job["id"], 100, "part", invoice_id=inv["id"])
        self.assertEqual(len(clock(state, job)), 1)
        domain.match_payment(state, job["id"], inv["amount_cents"] - 100, "rest", invoice_id=inv["id"])
        self.assertEqual(clock(state, job), [])

    def test_the_final_waiver_for_the_retainage(self):
        state, job = retainage_job()
        said(state, job, "retainage", answer="yes", kind="final", dated_on="2026-09-10")
        self.assertEqual([(c["what"], c["sent_on"].isoformat()) for c in domain.ga_waiver_clocks(state, job)], [("Retainage", "2026-09-10")])
        domain.record_retainage_payment(state, job["id"], 100_000, "all")
        self.assertEqual(clock(state, job), [])

    def test_the_answers_are_checked(self):
        state, job, inv = on_paper()
        for bad, field in (({"answer": "yes"}, "waiver_kind"), ({"answer": "maybe"}, "waiver_answer"), ({"answer": "yes", "kind": "interim", "dated_on": "soon"}, "waiver_dated_on"),
                           ({"answer": "yes", "kind": "interim", "signed_on": "2026-11-28"}, "waiver_signed_on"), ({"settled": "lost"}, "waiver_settled")):
            with self.assertRaises(domain.GateError) as e:
                said(state, job, inv["id"], **bad)
            self.assertIn(field, e.exception.fields)
        with self.assertRaises(domain.GateError):
            said(state, job, "nope", answer="no")

    def test_the_lien_dates_page_shows_it_on_a_public_job_too(self):
        state, job, _ = on_paper(answer="yes", kind="interim", dated_on="2026-09-10")
        compliance.set_job_liens(state, job["id"], {"owner": "public"}, "Pat")
        p = compliance.job_liens(state, job, D("2026-12-01"))
        self.assertEqual(p["waiver_clocks"][0]["takes_effect"], "2026-12-09")
        row = by_key(p)["affidavit_nonpayment"]
        self.assertEqual((row["counted"], row["status"]), ("2026-12-09", "due_soon"))
        # The To Do and the daily email already carry it: one reminder, not two.
        self.assertEqual(reminded(state, "2026-12-01"), [])
        # A date typed on the page is another waiver, with its own row.
        counted = lambda: [r["counted"] for r in compliance.job_liens(state, job, D("2026-12-01"))["deadlines"] if r["key"] == "affidavit_nonpayment"]
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-09-25"}, "Pat")
        self.assertEqual(counted(), ["2026-12-09", "2026-12-24"])
        compliance.set_job_liens(state, job["id"], {"waiver_signed_on": "2026-09-05", "waiver_was": "2026-09-25"}, "Pat")
        self.assertEqual(counted(), ["2026-12-04", "2026-12-09"])

    def test_through_the_server(self):
        from domain import profiles
        self.assertEqual(profiles.JOB_ACTION_PERMS["waiver-signed"], "send_payapps")


class AVisitAfterTheWorkIsDone(unittest.TestCase):
    """Item 4: a record after the job was marked complete doesn't move the lien deadline in silence."""

    def done(self, *records, on="2026-09-10"):
        state = company(work_status="complete", completed_on=on, completed_at=f"{on}T15:00:00+00:00")
        state["daily_records"] = [{"id": f"d{n}", "job_id": "j1", "day": day, "notes": "Reset a grille", "at": f"{day}T15:00:00+00:00"} for n, day in enumerate(records)]
        return state

    def test_the_earlier_date_stays_and_it_asks(self):
        p = look(self.done("2026-09-08", "2026-10-20"), "2026-11-01")
        self.assertEqual((p["inputs"]["last_furnished_on"], by_key(p)["lien_claim"]["counted"]), ("2026-09-08", "2026-12-07"))
        later = p["later_records"][0]
        self.assertEqual((later["id"], later["day"], later["as"], later["text"]), ("d1", "2026-10-20", "", "Reset a grille"))
        self.assertEqual(look(self.done("2026-10-20"), "2026-11-01")["inputs"]["last_furnished_on"], "2026-09-10", "no record before it: the day it was marked done")
        self.assertEqual(look(self.done("2026-09-10"), "2026-11-01")["later_records"], [], "the same day is the work itself")

    def test_a_repair_keeps_it_contract_work_moves_it_and_shows_the_earlier_one(self):
        state = self.done("2026-09-08", "2026-10-20", "2026-10-27")
        compliance.set_job_liens(state, "j1", {"later_work": {"d2": "repair"}}, "Pat")
        self.assertEqual(look(state, "2026-11-01")["inputs"]["last_furnished_on"], "2026-09-08")
        compliance.set_job_liens(state, "j1", {"later_work": {"d1": "contract"}}, "Pat")
        p = look(state, "2026-11-01")
        self.assertEqual((p["inputs"]["last_furnished_on"], [r["as"] for r in p["later_records"]]), ("2026-10-20", ["contract", "repair"]))
        self.assertEqual((by_key(p)["lien_claim"]["counted"], p["earlier_lien"]["last_on"], p["earlier_lien"]["file_by"]), ("2027-01-18", "2026-09-08", "2026-12-07"))
        kept = state["compliance"]["liens"]["j1"]["later_work"]["d1"]
        self.assertEqual((kept["as"], kept["day"], kept["by"]), ("contract", "2026-10-20", "Pat"))
        # Another save of the dates keeps the answers; taking one back asks again.
        compliance.set_job_liens(state, "j1", {"noc_filed_on": "2026-08-01"}, "Pat")
        self.assertEqual(len(state["compliance"]["liens"]["j1"]["later_work"]), 2)
        compliance.set_job_liens(state, "j1", {"later_work": {"d1": ""}}, "Pat")
        self.assertEqual(look(state, "2026-11-01")["inputs"]["last_furnished_on"], "2026-09-08")

    def test_a_record_moved_to_another_day_is_asked_about_again(self):
        state = self.done("2026-09-08", "2026-10-20")
        compliance.set_job_liens(state, "j1", {"later_work": {"d1": "contract"}}, "Pat")
        state["daily_records"][1]["day"] = "2026-11-15"
        p = look(state, "2026-11-20")
        self.assertEqual((p["later_records"][0]["as"], p["inputs"]["last_furnished_on"]), ("", "2026-09-08"))

    def test_a_typed_day_leads_and_a_running_job_is_as_before(self):
        state = self.done("2026-09-08", "2026-10-20")
        compliance.set_job_liens(state, "j1", {"last_furnished_on": "2026-09-09"}, "Pat")
        p = look(state, "2026-11-01")
        self.assertEqual((p["inputs"]["last_furnished_on"], p["later_records"]), ("2026-09-09", []))
        state = self.done("2026-09-08", "2026-10-20")
        state["jobs"][0]["work_status"] = "in_progress"
        self.assertEqual(look(state, "2026-11-01")["inputs"]["last_furnished_on"], "2026-10-20")

    def test_a_wrong_answer_is_refused(self):
        state = self.done("2026-09-08", "2026-10-20")
        for bad in ({"d1": "perhaps"}, {"nope": "repair"}):
            with self.assertRaises(domain.GateError):
                compliance.set_job_liens(state, "j1", {"later_work": bad}, "Pat")


class PublicRetainage(unittest.TestCase):
    """Item 7: a public client's job doesn't start at 10%, and over 5% on a Georgia state or local job says so."""

    def make(self, retainage=None, **kw):
        from test_playbook_required import new_job, new_state
        state = new_state()
        return state, new_job(state, name="School gym", client="Decatur Schools", client_type="public", retainage_pct=retainage, **kw)

    def test_a_blank_is_asked_and_nothing_is_a_normal_answer(self):
        self.assertIsNone(domain.jobinfo.default_retainage_pct({"client_type": "public"}))
        self.assertEqual(domain.jobinfo.default_retainage_pct({"client_type": "public", "retainage_pct": 5}), 5, "the playbook's own figure")
        with self.assertRaises(domain.GateError) as e:
            self.make()
        self.assertEqual(list(e.exception.fields), ["retainage_pct"])
        for pct in (0, 5, 10):
            state, job = self.make(pct)
            self.assertEqual(job["retainage_pct"], pct)
        self.assertIsNone(domain.job_view(*self.make(0))["retainage_usual"], "0% is a normal answer: nothing to warn about")

    def notice(self, pct, owner="", client_type="gc", address=GA, line=None, draft=None):
        state = company(client_type, address=address, retainage_pct=pct)
        job = state["jobs"][0]
        if owner:
            job["prompt_pay"] = {"owner": owner}
        if line is not None:
            job["sov"] = {"lines": [{"id": "l1", "retainage_pct": line}]}
        if draft is not None:
            job["invoices"].append({"id": "i2", "number": "PA-2", "status": "draft", "amount_cents": 1, "retainage_pct_override": draft})
        return domain.jobinfo.public_retainage_notice(state, job)

    def test_over_five_percent_on_a_state_or_local_job_says_the_rule_and_its_exceptions(self):
        text = self.notice(10, "public")
        for words in ("10%", "O.C.G.A. 13-10-80", "5%", "state DOT road", "$250,000 or less", "45 days or less", "July 1, 2025", "$150,000"):
            self.assertIn(words, text)
        self.assertTrue(self.notice(6, "small_local"))
        for quiet in (dict(pct=5, owner="public"), dict(pct=0, owner="public"), dict(pct=10, owner="federal"), dict(pct=10, owner="private"), dict(pct=10),
                      dict(pct=10, owner="public", address="1 Main St, Rochester, NY 14604")):
            self.assertEqual(self.notice(**quiet), "", quiet)

    def test_a_public_client_whose_kind_isnt_said_is_told_when_it_applies(self):
        self.assertIn("If the owner is the state or a local government", self.notice(10, client_type="public"))

    def test_a_line_or_this_pay_apps_own_percent_counts_too(self):
        self.assertIn("10%", self.notice(5, "public", line=10))
        self.assertIn("8%", self.notice(5, "public", draft=8))

    def test_nobodys_rate_is_changed(self):
        state, job = self.make(10)
        prompt_pay.set_terms(state, job["id"], {"owner": "public"}, "Pat", D("2026-11-27"))
        self.assertTrue(domain.job_view(state, job)["retainage_notice"])
        self.assertEqual(job["retainage_pct"], 10)


class PaidAfterTheClientIsPaid(unittest.TestCase):
    """Item 6: "within N days after the contractor receives payment" isn't N days from the day sent."""

    def read(self, words):
        import contract_import
        text = "Contractor: Ironleaf General Contractors, LLC. Subcontract sum $40,000.00 for the tile work at 418 Oak Street, Decatur, GA 30030. " + words
        return contract_import.read("c.txt", text.encode(), company_name="Hartline Tile")

    def test_the_days_are_offered_not_filled(self):
        for words, days in (("Subcontractor shall be paid within 7 days after Contractor receives payment from Owner.", 7),
                            ("Progress payments are due within ten (10) days after receipt of payment from the Owner.", 10),
                            ("Payment will be made within 14 calendar days of Contractor's receipt of payment by Owner.", 14),
                            ("Contractor will pay Subcontractor within 5 days of being paid by the Owner.", 5),
                            ("Net 10 days after Contractor is paid by Owner.", 10),
                            ("Upon receipt of payment from Owner, Contractor shall pay Subcontractor within 7 days.", 7)):
            r = self.read(words)
            self.assertNotIn("payment_terms_days", r["fields"], words)
            self.assertNotIn("payment_terms_days", r["found"])
            self.assertEqual(r["after_paid"]["days"], days, words)
            self.assertNotIn("pay-if-paid", json.dumps(r).lower())

    def test_days_from_the_invoice_or_pay_app_fill_as_before(self):
        for words in ("Payment within 30 days after receipt of the invoice.", "Contractor shall pay within 30 days of receipt of Subcontractor's payment application.",
                      "Payment terms: net 30.", "When the work is accepted, Subcontractor is paid within 30 days.", "Paid within 30 days after receipt of payment application."):
            r = self.read(words)
            self.assertEqual(r["fields"].get("payment_terms_days"), 30, words)
            self.assertNotIn("after_paid", r, words)

    def test_both_in_one_contract(self):
        r = self.read("Invoices are paid within 30 days after receipt. Retainage is paid within 10 days after Contractor receives payment from Owner.")
        self.assertEqual((r["fields"]["payment_terms_days"], r["after_paid"]["days"]), (30, 10))

    def test_confirmed_on_new_job_it_counts_from_the_day_the_client_is_paid(self):
        state = company()
        job = state["jobs"][0]
        prompt_pay.confirm_after_paid(state, "j1", 7, "Pat")
        self.assertEqual({k: job["prompt_pay"].get(k) for k in ("pay_terms", "contract_days", "contract_from", "pay_clause")},
                         {"pay_terms": "days", "contract_days": 7, "contract_from": "paid", "pay_clause": None})
        for bad in (0, 1000, "soon", True):
            with self.assertRaises(domain.GateError):
                prompt_pay.confirm_after_paid(state, "j1", bad, "Pat")


class DbeRecheck(unittest.TestCase):
    """Item 8: 49 CFR 26.111 has every DBE firm rechecked, so a certificate on file isn't proof it still stands."""

    def filed(self, expires="2027-06-30", kind="dbe"):
        state = company()
        doc = compliance.add_doc(state, {"type": kind, "expires_on": expires}, "Pat")
        compliance.add_requirement(state, {"type": kind, "payer_id": "p1"}, "Pat")
        return state, doc

    def status(self, state, today="2026-12-24"):
        v = compliance.view(state, D(today))
        return v["docs"][0]["status"], v["requirements"][0]["status"]

    def test_it_needs_checking_until_the_certifier_confirms(self):
        for expires in ("2027-06-30", ""):
            state, doc = self.filed(expires)
            self.assertEqual(self.status(state), ("needs_check", "needs_check"))
            self.assertIn("needs checking", " ".join(reminded(state, "2026-12-24")))
            compliance.confirm_doc(state, doc["id"], {"checked_on": "2026-12-20"}, "Pat", D("2026-12-24"))
            self.assertEqual(self.status(state)[1], "met")
            self.assertEqual((compliance.view(state, D("2026-12-24"))["docs"][0]["checked_on"], doc["checked_by"]), ("2026-12-20", "Pat"))
            self.assertEqual(reminded(state, "2026-12-24"), [])

    def test_expired_is_still_expired_and_other_documents_are_as_before(self):
        state, _ = self.filed("2026-12-01")
        self.assertEqual(self.status(state), ("expired", "expired"))
        state, doc = self.filed(kind="license")
        self.assertEqual(self.status(state), ("current", "met"))
        with self.assertRaises(domain.GateError):
            compliance.confirm_doc(state, doc["id"], {"checked_on": "2026-12-20"}, "Pat", D("2026-12-24"))

    def test_the_date_it_was_checked(self):
        state, doc = self.filed()
        for bad in ("", "2026-12-25", "2026-09-24"):   # not said, still to come, before the rule
            with self.assertRaises(domain.GateError) as e:
                compliance.confirm_doc(state, doc["id"], {"checked_on": bad}, "Pat", D("2026-12-24"))
            self.assertIn("checked_on", e.exception.fields)
        compliance.confirm_doc(state, doc["id"], {"checked_on": "2026-12-20"}, "Pat", D("2026-12-24"))
        compliance.update_doc(state, doc["id"], {"expires_on": "2027-06-30", "note": "Portal copy"}, "Pat")
        self.assertEqual(self.status(state)[0], "current", "a note changes nothing")
        compliance.update_doc(state, doc["id"], {"expires_on": "2028-06-30"}, "Pat")
        self.assertEqual(self.status(state)[0], "needs_check", "another certificate is checked again")


class StoredMaterialsToCopy(unittest.TestCase):
    """Item 10: stored materials on a pay app is a balance; what came in and what was installed this
    period are other figures, shown only where they are known."""

    def sheet(self, *lines):
        """One line each: (stored on the pay app before, stored on this one, work this period)."""
        line = lambda n, stored, prev, this: {"line_id": f"l{n}", "item": str(n), "description": f"Line {n}", "scheduled_cents": 1_000_000, "prev_work_cents": prev,
                                              "work_this_cents": this, "amount_cents": this, "stored_cents": stored, "to_date_cents": prev + this + stored}
        job = {"id": "j1", "name": "Oak", "retainage_pct": 0, "contract_cents": 5_000_000, "change_orders": [], "payments": [], "invoices": [
            {"id": "i1", "number": "PA-1", "status": "sent", "amount_cents": 1, "lines": [], "sov_sheet": [line(n, b, 0, 0) for n, (b, _, _) in enumerate(lines)]},
            {"id": "i2", "number": "PA-2", "status": "draft", "amount_cents": 1, "lines": [], "sov_sheet": [line(n, s, 0, w) for n, (_, s, w) in enumerate(lines)]}]}
        return domain.payapp_sheet(job, job["invoices"][1])

    def stored(self, row):
        return tuple(row[k] for k in ("stored", "stored_change", "stored_received", "stored_installed"))

    def test_by_line(self):
        rows = self.sheet((0, 50_000, 0), (50_000, 0, 60_000), (50_000, 30_000, 0), (50_000, 50_000, 0), (50_000, 0, 10_000), (0, 0, 5_000))["rows"]
        self.assertEqual([self.stored(r) for r in rows], [
            (50_000, 50_000, 50_000, 0),      # nothing was stored before: all of it came in
            (0, -50_000, 0, 50_000),          # all of it used, and the work billed covers it
            (30_000, -20_000, None, None),    # some in and some out can't be told apart
            (50_000, 0, None, None),
            (0, -50_000, None, None),         # gone, but the work billed is less than it: not known to be installed
            (0, 0, 0, 0)])

    def test_the_totals(self):
        self.assertEqual(self.stored(self.sheet((0, 50_000, 0), (40_000, 0, 40_000))["totals"]), (50_000, 10_000, 50_000, 40_000))
        self.assertEqual(self.stored(self.sheet((0, 50_000, 0), (40_000, 10_000, 0))["totals"]), (60_000, 20_000, None, None))


if __name__ == "__main__":
    unittest.main()
