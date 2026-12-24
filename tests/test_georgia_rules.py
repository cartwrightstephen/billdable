"""What the app says and does under Georgia's rules (Dec 24 red flags): who owns the property, the
90 days on a signed waiver, a visit after the work is done, contract payment words, public
retainage, a DBE certificate under recheck, and stored materials on Figures to copy.
Dates are worked by hand. Sources: docs/georgia-prompt-pay.md."""

import json
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compliance
import domain
import liens
import prompt_pay
import reminders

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


if __name__ == "__main__":
    unittest.main()
