"""The people who must sign a pay app are told (Dec 24): each approver who hasn't signed has a To Do
row that opens the pay app to sign and a line in their own daily email, and the sender's row says
who it waits for instead of "Ready to send". The rows go by the same signatures that let it go."""

import json
import shutil
import subprocess
import sys
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import domain
import monthly
import server
from domain import profiles
from test_accounts import ServerCase
from test_money import clear_packet, new_job, new_state
import test_team  # the module, so its tests aren't collected again here
from test_team import JOB

NOW = datetime(2026, 11, 10, 13, 0, tzinfo=timezone.utc)
DANA = {"id": "u-own", "name": "Dana"}
POOL = {"u-own": "Dana", "u-ana": "Ana", "u-ben": "Ben", "u-cy": "Cy"}
ALL = list(profiles.PERM_KEYS)
SENDER = ["send_payapps", "record_payments"]


class Case(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        domain.set_team_owners(self.state, [DANA])
        self.job = new_job(self.state, contract=1_000_000)
        self.job["name"] = "Oak St"
        domain.record_progress(self.state, self.job["id"], 300_000, "a")
        self.inv = clear_packet(self.state, self.job)

    def approvers(self, *ids):
        domain.set_payapp_approvers(self.state, list(ids), POOL)

    def rows(self, uid, perms=ALL):
        return [r for r in domain.rows_with_perms(domain.today_rows(self.state, NOW), perms, uid) if r["kind"] in ("ready", "sign")]

    def said(self, uid, perms=ALL):
        return [(r["kind"], r["label"]) for r in self.rows(uid, perms)]

    def sign(self, uid):
        domain.approve_payapp(self.state, self.job["id"], POOL[uid], uid, signature=f"{POOL[uid]} Ruiz")

    def attach(self):
        self.state["files"] = [{"id": "f-new", "name": "insurance.pdf", "ext": ".pdf", "size": 9}]
        domain.add_packet_attachment(self.state, self.job["id"], self.inv["packet"][0]["id"], "insurance.pdf", "Sam", file_id="f-new", answer="other")

    def digest(self, uid, owner, perms=ALL):
        return domain.daily_digest(self.state, "https://app.example", NOW, user_id=uid, owner=owner, perms=perms,
                                   team_perms={"u-own": ALL, "u-ana": ["approve_payapps"], "u-ben": ["approve_payapps"], "u-cy": SENDER})


class Rows(Case):
    def test_each_approver_has_a_row_and_the_sender_sees_who_it_waits_for(self):
        self.approvers("u-ana", "u-ben")
        (row,) = self.rows("u-ana", ["approve_payapps"])
        self.assertEqual((row["kind"], row["label"], row["button"], row["assignee_id"], row["ball_in_court"]), ("sign", "To sign", "Review & sign", "u-ana", "us"))
        self.assertIn(f"{self.inv['number']} for Oak St needs your signature.", row["text"])
        self.assertEqual(row["path"], f"/money/pay-app/{self.job['id']}/{self.inv['id']}")
        self.assertEqual(self.said("u-ben"), [("sign", "To sign")])
        self.assertEqual(self.said("u-own"), [("ready", "Waiting for Ana's and Ben's signatures")])
        self.assertEqual(self.said("u-cy", SENDER), [("ready", "Waiting for Ana's and Ben's signatures")])

    def test_the_row_goes_when_they_sign_and_comes_back_when_the_pay_app_changes(self):
        self.approvers("u-ana", "u-ben")
        self.sign("u-ana")
        self.assertEqual(self.said("u-ana"), [("ready", "Waiting for Ben's signature")])
        self.sign("u-ben")
        for uid in POOL:
            self.assertEqual(self.said(uid), [("ready", "Ready to send")])
        domain.record_progress(self.state, self.job["id"], 450_000, "b")
        clear_packet(self.state, self.job)
        self.assertEqual((self.said("u-ana"), self.said("u-ben")), ([("sign", "To sign")],) * 2)
        self.assertEqual(self.said("u-cy"), [("ready", "Waiting for Ana's and Ben's signatures")])

    def test_someone_who_signs_and_sends_sees_one_row(self):
        self.assertEqual(self.said("u-own"), [("sign", "To sign")])   # nobody named: the owner signs
        self.sign("u-own")
        self.assertEqual(self.said("u-own"), [("ready", "Ready to send")])

    def test_nothing_to_sign_while_documents_are_missing_or_the_client_has_it(self):
        self.approvers("u-ana")
        self.inv["packet"][0]["present"] = False
        self.assertEqual(self.rows("u-ana"), [])
        self.inv["packet"][0]["present"] = True
        domain.send_pencil(self.state, self.job["id"], "Sam")
        self.assertEqual(self.rows("u-ana"), [])
        # The client wants changes: it is fixed first, since the change would clear a signature.
        domain.record_pencil_response(self.state, self.job["id"], False, "Fix the rail", "Sam")
        self.assertEqual([r["kind"] for r in self.rows("u-ana")], ["ready"])
        self.assertIn("Fix the rail. Fix it, then", self.rows("u-ana")[0]["text"])
        self.inv["pencil_status"] = "agreed"
        self.assertEqual([r["kind"] for r in self.rows("u-ana")], ["sign"])

    def test_a_fix_made_after_the_client_wanted_changes_is_asked_to_be_signed(self):
        self.approvers("u-ana")
        domain.send_pencil(self.state, self.job["id"], "Sam")
        domain.record_pencil_response(self.state, self.job["id"], False, "Send the new insurance", "Sam")
        self.assertEqual(self.said("u-ana"), [("ready", "Waiting for Ana's signature")])
        # The fix is a document, so the draft keeps its number and the client's answer.
        self.attach()
        self.assertEqual(self.said("u-ana"), [("sign", "To sign")])
        self.assertIn("The client wanted changes: Send the new insurance. Fixed since.", self.rows("u-own")[0]["text"])
        self.assertNotIn("Fix it", self.rows("u-own")[0]["text"])
        self.assertEqual(self.inv["pencil_status"], "corrections", "what they said is kept")
        # One answered before the version was kept waits as it did.
        self.inv.pop("pencil_answer_stamp")
        self.assertEqual(self.said("u-ana"), [("ready", "Waiting for Ana's signature")])

    def test_a_fix_the_draft_does_not_show_is_said_and_then_asked_to_be_signed(self):
        self.approvers("u-ana", "u-ben")
        self.sign("u-ben")
        with self.assertRaises(domain.GateError):
            domain.ask_for_signatures(self.state, self.job["id"], "Sam")
        domain.send_pencil(self.state, self.job["id"], "Sam")
        domain.record_pencil_response(self.state, self.job["id"], False, "The address is 14 Pine St", "Sam")
        self.job["address"] = "14 Pine St"
        (row,) = self.rows("u-own")
        self.assertEqual((row["fix"], self.said("u-ana")), ("1", [("ready", "Waiting for Ana's signature")]))
        domain.ask_for_signatures(self.state, self.job["id"], "Sam"), domain.ask_for_signatures(self.state, self.job["id"], "Sam")
        self.assertEqual(self.said("u-ana"), [("sign", "To sign")])
        self.assertIn("1 pay app to sign", self.digest("u-ana", False, ["approve_payapps"])[0])
        (row,) = self.rows("u-own")
        self.assertNotIn("fix", row)
        self.assertIn("The client wanted changes: The address is 14 Pine St. Fixed since.", row["text"])
        self.assertEqual(self.said("u-ben"), [("ready", "Waiting for Ana's signature")], "Ben's signature stays")
        self.assertEqual([a["detail"] for a in self.state["audit"] if a["action"] == "pencil_fixed"],
                         [f"Sam marked the client's changes to {self.inv['number']} as fixed and asked for signatures."])
        # A second round of changes waits again.
        domain.send_pencil(self.state, self.job["id"], "Sam")
        domain.record_pencil_response(self.state, self.job["id"], False, "And the phone", "Sam")
        self.assertEqual(self.said("u-ana"), [("ready", "Waiting for Ana's signature")])

    def test_a_due_date_set_while_it_waited_goes_once_it_can_be_sent(self):
        self.approvers("u-ana")
        key = self.rows("u-own")[0]["key"]
        domain.assign_row(self.state, key, {"assignee_id": "u-own", "due": "2026-12-20"}, POOL, "Dana", now=NOW)
        self.assertEqual(self.rows("u-own")[0]["due"], "2026-12-20")
        self.sign("u-ana")
        row = self.rows("u-own")[0]
        self.assertEqual((row["label"], row["due"], row["assignee_id"]), ("Ready to send", "", "u-own"))
        domain.prune_assignments(self.state, NOW)
        self.assertNotIn("due_override", self.state["task_assignments"][key])
        self.assertNotIn("row_waits", self.state["task_assignments"][key])
        # Set while it can be sent, it holds; so does one saved before this was kept.
        domain.assign_row(self.state, key, {"due": "2026-12-01"}, POOL, "Dana", now=NOW)
        self.state["task_assignments"][key].pop("row_waits")
        self.assertEqual(self.rows("u-own")[0]["due"], "2026-12-01")

    def test_a_client_with_nobody_to_approve_keeps_one_row_whose_page_says_so(self):
        domain.set_payapp_approvers(self.state, [], POOL, payer_id=self.job["payer_id"])
        self.assertEqual([r["kind"] for r in self.rows("u-own")], ["ready"])

    def test_words_for_who_it_waits_for(self):
        self.assertEqual([domain.signature_words(n) for n in (["Ana"], ["Ana", "Ben"], ["Ana", "Ben", "Cy"])],
                         ["Ana's signature", "Ana's and Ben's signatures", "3 signatures"])

    def test_a_draw_reads_draw(self):
        self.approvers("u-ana")
        self.state["company"]["billing_style"] = "draws"
        self.assertNotIn("pay app", " ".join(r["text"].lower() for uid in ("u-ana", "u-own") for r in self.rows(uid)))

    def test_only_the_approver_can_have_the_row(self):
        self.approvers("u-ana")
        self.job["assignee_id"], self.job["assignee_name"] = "u-cy", "Cy"
        (row,) = self.rows("u-ana")
        self.assertEqual(row["assignee_id"], "u-ana", "the job's own assignee can't sign it")
        with self.assertRaises(domain.GateError) as refused:
            domain.assign_row(self.state, row["key"], {"assignee_id": "u-cy"}, POOL, "Dana", now=NOW)
        self.assertIn("Only Ana can sign", str(refused.exception))
        domain.assign_row(self.state, row["key"], {"assignee_id": "u-ana", "due": "2026-11-12"}, POOL, "Dana", now=NOW)
        self.assertEqual(self.rows("u-ana")[0]["due"], "2026-11-12")
        # An assignment on the row to send stays while it waits, and after.
        sender = self.rows("u-own")[0]["key"]
        domain.assign_row(self.state, sender, {"assignee_id": "u-own"}, POOL, "Dana", now=NOW)
        self.sign("u-ana")
        domain.prune_assignments(self.state, NOW)
        self.assertEqual([(r["key"], r["assignee_id"]) for r in self.rows("u-own")], [(sender, "u-own")])
        self.assertEqual(list(self.state["task_assignments"]), [sender], "the signed row's date went with it")

    def test_a_cutoff_near_is_on_every_row_of_the_pay_app(self):
        self.approvers("u-ana")
        payer = next(p for p in self.state["payers"] if p["id"] == self.job["payer_id"])
        payer["payapp_due_day"] = 12
        self.job["started_on"] = "2026-10-01"
        # To sign is for now, whenever the client's cutoff is; the row to send is due by it.
        self.assertEqual([self.rows(uid)[0]["due"] for uid in ("u-ana", "u-own")], ["", "2026-11-12"])
        for uid in ("u-ana", "u-own"):
            self.assertEqual(self.rows(uid)[0]["text"].count(" by Nov "), 1)
            self.assertLessEqual(self.rows(uid)[0]["rank"], 1.5)


class DailyEmail(Case):
    def test_the_approver_is_told_and_the_owner_reads_who_it_waits_for(self):
        self.approvers("u-ana")
        subject, body = self.digest("u-ana", False, ["approve_payapps"])
        self.assertIn("1 pay app to sign", subject)
        self.assertIn(f"- Oak St: To sign. {self.inv['number']} for Oak St needs your signature.", body)
        self.assertIn(f"https://app.example/money/pay-app/{self.job['id']}/{self.inv['id']}", body)
        subject, body = self.digest("u-own", True)
        self.assertIn("1 pay app waiting for a signature", subject)
        self.assertIn("Waiting for Ana's signature", body)
        self.assertNotIn("your signature", body)
        self.assertIsNone(self.digest("u-ben", False), "not one of the approvers")
        self.sign("u-ana")
        self.assertIsNone(self.digest("u-ana", False, ["approve_payapps"]))
        self.assertIn("1 pay app to send", self.digest("u-own", True)[0])

    def test_an_owner_who_signs_reads_one_line(self):
        _, body = self.digest("u-own", True)
        self.assertEqual(body.count("- Oak St:"), 1)
        self.assertIn("needs your signature", body)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class PageAgrees(Case):
    def test_the_job_page_says_the_same_sentence(self):
        jobs_js = (Path(__file__).resolve().parents[1] / "static" / "js" / "jobs.js").as_uri()
        code = "const { nextStep, jobStatus } = await import(process.argv[1]); let b=''; for await (const c of process.stdin) b += c; console.log(JSON.stringify(nextStep(JSON.parse(b))));"
        for ids in (["u-ana"], ["u-ana", "u-ben"], ["u-ana", "u-ben", "u-cy"]):
            self.approvers(*ids)
            view = json.dumps(domain.job_view(self.state, self.job))
            out = subprocess.run(["node", "--input-type=module", "-e", code, jobs_js], input=view, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout), self.rows("u-own")[0]["text"])
        # The client wanted changes: before the fix, and after it.
        domain.send_pencil(self.state, self.job["id"], "Sam")
        domain.record_pencil_response(self.state, self.job["id"], False, "Send the insurance", "Sam")
        for words in ("Fix it, then", "Fixed since."):
            out = subprocess.run(["node", "--input-type=module", "-e", code, jobs_js], input=json.dumps(domain.job_view(self.state, self.job)), capture_output=True, text=True)
            self.assertEqual(json.loads(out.stdout), self.rows("u-own")[0]["text"])
            self.assertIn(words, self.rows("u-own")[0]["text"])
            self.attach()


class Http(ServerCase):
    join = test_team.TeamHttpTests.join

    def setUp(self):
        super().setUp()
        tag = self._testMethodName.replace("_", "")[-14:]
        self.owner, data = self.signup(f"owner-{tag}@todo.example", "Todo Co")
        self.company = data["user"]["company_id"]
        res, out = self.request("POST", "/api/team/profiles", {"name": "Checker", "perms": ["approve_payapps"]}, cookie=self.owner)
        self.assertEqual(res.status, 200, out)
        self.ana, self.ana_user = self.join(self.owner, f"ana-{tag}@todo.example", out["profile"]["id"])
        _, state = self.request("POST", "/api/jobs", JOB, cookie=self.owner)
        self.job_id = state["jobs"][0]["id"]
        res, out = self.request("POST", "/api/approvers", {"user_ids": [self.ana_user["id"]]}, cookie=self.owner)
        self.assertEqual(res.status, 200, out)
        self.progress("0.3")

    def progress(self, done):
        _, state = self.request("GET", "/api/state", cookie=self.owner)
        line = state["jobs"][0]["sov"]["lines"][0]
        _, out = self.request("POST", f"/api/jobs/{self.job_id}/sov-progress", {"done": {line["id"]: done}}, cookie=self.owner)
        for item in out["jobs"][0]["invoices"][-1]["packet"]:
            self.request("POST", f"/api/jobs/{self.job_id}/resolve/{item['id']}", {"reason": "In hand"}, cookie=self.owner)

    def rows(self, cookie):
        _, state = self.request("GET", "/api/state", cookie=cookie)
        return [(r["kind"], r["label"]) for r in state["today_rows"] if r["kind"] in ("sign", "ready")]

    def ask(self, cookie):
        _, out = self.request("POST", "/api/helper/ask", {"q": "What needs my attention today?"}, cookie=cookie)
        return json.dumps(out)

    def test_signing_takes_the_row_off_and_the_owner_can_send(self):
        self.assertEqual(self.rows(self.ana), [("sign", "To sign")])
        self.assertEqual(self.rows(self.owner), [("ready", f"Waiting for {self.ana_user['name']}'s signature")])
        self.assertIn("To sign", self.ask(self.ana))
        self.assertNotIn("To sign", self.ask(self.owner))
        _, data = self.request("GET", f"/api/jobs/{self.job_id}", cookie=self.ana)
        inv = next(i for i in data["job"]["invoices"] if i["status"] == "awaiting_approval")
        res, out = self.request("POST", f"/api/jobs/{self.job_id}/payapp-approve",
                                {"invoice_id": inv["id"], "stamp": inv["approval"]["stamp"], "signature": "Ana Ruiz"}, cookie=self.ana)
        self.assertEqual(res.status, 200, out)
        self.assertEqual([r["label"] for r in out["today_rows"] if r["kind"] in ("sign", "ready")], ["Ready to send"], "the reply to signing agrees")
        self.assertEqual((self.rows(self.ana), self.rows(self.owner)), ([("ready", "Ready to send")],) * 2)
        self.progress("0.5")
        self.assertEqual(self.rows(self.ana), [("sign", "To sign")])

    def test_the_step_and_the_questions_over_http(self):
        said = lambda out: [(r["kind"], r.get("fix", "")) for r in out["today_rows"] if r["kind"] in ("sign", "ready")]
        self.request("POST", f"/api/jobs/{self.job_id}/pencil", {}, cookie=self.owner)
        _, out = self.request("POST", f"/api/jobs/{self.job_id}/pencil-response", {"agreed": False, "note": "The address"}, cookie=self.owner)
        self.assertEqual(said(out), [("ready", "1")])
        res, out = self.request("POST", f"/api/jobs/{self.job_id}/pencil-fixed", {}, cookie=self.owner)
        self.assertEqual((res.status, said(out)), (200, [("ready", "")]), out)
        self.assertEqual(self.rows(self.ana), [("sign", "To sign")])
        # A payment typed twice is asked about, and saved when the answer is that they are two.
        inv = out["jobs"][0]["invoices"][-1]
        with server.company_lock(self.company):
            state = server.load_company(self.company)
            state["jobs"][0]["invoices"][-1]["status"] = "sent"
            server.save_company(self.company, state)
        typed = {"amount_cents": 10_000, "reference": "CHK 2207", "invoice_id": inv["id"], "received_on": "2026-11-02"}
        for body, status in ((typed, 200), ({**typed, "reference": "02207"}, 409), ({**typed, "reference": "02207", "separate": True}, 200)):
            res, out = self.request("POST", f"/api/jobs/{self.job_id}/match-payment", body, cookie=self.owner)
            self.assertEqual((res.status, out.get("same_payment", False)), (status, status == 409), out)
        self.assertEqual(len(out["jobs"][0]["payments"]), 2)

    def test_a_repeated_save_answers_with_the_approvers_own_row(self):
        res, _ = self.request("POST", "/api/approvers", {"user_ids": [self.ana_user["id"]]}, cookie=self.owner)
        said = []
        for _again in range(2):
            res, out = self.request("POST", "/api/tasks", {"title": "Call the GC"}, cookie=self.ana, headers={"X-Duracash-Request": "repeat-me-0001"})
            self.assertEqual(res.status, 200, out)
            said.append((out.get("repeated", False), [r["kind"] for r in out["today_rows"] if r["kind"] in ("sign", "ready")]))
        self.assertEqual(said, [(False, ["sign"]), (True, ["sign"])])

    def test_the_daily_email_goes_to_an_approver_with_a_confirmed_email(self):
        with server.company_lock(self.company):
            state = server.load_company(self.company)
        def lines():
            return {addr: d for addr, d in monthly._digests(state, self.company, "https://app.example", datetime.now(timezone.utc))}
        self.assertIn("needs your signature", lines()[self.ana_user["email"]][1])   # joining by the emailed link confirms it
        unconfirmed = [{**u, "email_verified": False} for u in auth.all_users()]
        with mock.patch.object(auth, "all_users", return_value=unconfirmed):
            self.assertNotIn(self.ana_user["email"], lines())


if __name__ == "__main__":
    unittest.main()
