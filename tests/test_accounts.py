"""Accounts and operations: password reset, email verification, team and roles, account deletion,
health check, logs, request ids, the pay-app PDF, trials, onboarding and backups."""

import email
import email.policy
import http.client
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hartline_demo import hartline_demo

import auth
import backup
import domain
import helper
import importer
import mailer
import monthly
import server
import storage
import trial
from test_mail import Sink
from dollar_jobs import dollar_jobs
from review_help import reviewed
from approve_help import sign_http

PASSWORD = "correct horse battery"
ENV = ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "MAIL_FROM", "DURACASH_URL", "HELPER_ADMIN_USER_IDS", "BACKUP_KEEP")


@hartline_demo
class ServerCase(unittest.TestCase):
    """A server on a temporary data directory, a local mail server, and request helpers."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls._orig = (auth.AUTH_PATH, server.COMPANIES, importer.UPLOADS, storage.DATA_DIR, helper.LOCAL_KB, helper.LOG_PATH)
        auth.AUTH_PATH = root / "auth.json"
        server.COMPANIES = root / "companies"
        importer.UPLOADS = root / "uploads"
        storage.DATA_DIR = root
        helper.LOCAL_KB = root / "helper_answers.json"
        helper.LOG_PATH = root / "helper_log.json"
        server.ensure_demo()
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.sink = Sink()
        threading.Thread(target=cls.sink.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.sink.shutdown()
        cls.sink.server_close()
        (auth.AUTH_PATH, server.COMPANIES, importer.UPLOADS, storage.DATA_DIR, helper.LOCAL_KB, helper.LOG_PATH) = cls._orig
        cls.tmp.cleanup()

    def setUp(self):
        self.sink.messages.clear()
        auth._RESETS.clear()

    def tearDown(self):
        for key in ENV:
            os.environ.pop(key, None)

    def mail_on(self):
        os.environ.update({"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(self.sink.server_address[1]), "SMTP_SECURITY": "none",
                           "MAIL_FROM": "billing@duracash.test", "DURACASH_URL": "https://app.duracash.test"})

    def request(self, method, path, body=None, cookie=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        hdrs = dict(headers or {})
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
            hdrs["Content-Length"] = str(len(data))
        if cookie:
            hdrs["Cookie"] = cookie
        conn.request(method, path, body=data, headers=hdrs)
        res = conn.getresponse()
        payload = res.read()
        conn.close()
        try:
            return res, json.loads(payload or b"{}")
        except ValueError:
            return res, payload

    def signup(self, email_addr, company="Pine & Sons", confirm=True):
        """Create an account and sign in. With mail on, sign-up answers "check your email" (L3) and
        the link in it signs in; confirm=False instead signs in without opening it, as an account
        made before that (or one whose link went unopened) is: signed in, email not confirmed."""
        res, data = self.request("POST", "/api/auth/signup", {"accept_terms": True, "email": email_addr, "password": PASSWORD, "name": "Pat Pine", "company_name": company})
        self.assertEqual(res.status, 200, data)
        if data.get("check_email") and not confirm:
            self.wait_for_mail(len(self.sink.messages) + 1)
            user = auth.user_by_email(email_addr)
            return "duracash_session=" + auth.create_session(user), {"user": user, "verification": "sent"}
        if data.get("check_email"):
            # A server that sends mail answers "check your email" (L3): the link signs the account in.
            res, verified = self.request("POST", "/api/auth/verify", {"token": self.verify_token_for(email_addr)})
            self.assertEqual(res.status, 200, verified)
            self.assertTrue(verified.get("signed_in"), verified)
            return res.getheader("Set-Cookie").split(";")[0], {**verified, "verification": "sent"}
        return res.getheader("Set-Cookie").split(";")[0], data

    def mail_to(self, email_addr, words, wait=True):
        """The newest email to this address whose text has `words`, waiting for it if need be."""
        for _ in range(100 if wait else 1):
            for msg in reversed(self.sink.messages):
                parsed = email.message_from_bytes(msg["data"], policy=email.policy.default)
                if email_addr.lower() in str(parsed["to"] or "").lower():
                    text = parsed.get_body(("plain",)).get_content()
                    if words in text:
                        return text
            time.sleep(0.05)
        return None

    def verify_token_for(self, email_addr):
        text = self.mail_to(email_addr, "#verify=")
        self.assertIsNotNone(text, f"no confirmation email to {email_addr}")
        return re.search(r"#verify=([A-Za-z0-9_-]+)", text).group(1)

    def login(self, email_addr, password=PASSWORD):
        res, data = self.request("POST", "/api/auth/login", {"email": email_addr, "password": password})
        if res.status == 401 and data.get("method") == "email":
            # Two-step by default (S7): with mail on, a new browser gets a code by email.
            res, data = self.request("POST", "/api/auth/login", {"email": email_addr, "password": password, "code": self.last_code()})
        return res, (res.getheader("Set-Cookie") or "").split(";")[0]

    def last_code(self):
        for _ in range(50):
            for msg in reversed(self.sink.messages):
                text = email.message_from_bytes(msg["data"], policy=email.policy.default).get_body(("plain",)).get_content()
                m = re.search(r"Your code to sign in to Duracash is (\d{6})", text)
                if m:
                    return m.group(1)
            time.sleep(0.05)
        self.fail("no sign-in code was emailed")

    def link_token(self, kind, message=None):
        msg = message or self.sink.messages[-1]
        body = email.message_from_bytes(msg["data"], policy=email.policy.default).get_body(("plain",)).get_content()
        m = re.search(rf"(https?://\S+?)/#{kind}=([A-Za-z0-9_-]+)", body)
        self.assertIsNotNone(m, body)
        return m.group(1), m.group(2)

    def wait_for_mail(self, count):
        for _ in range(50):
            if len(self.sink.messages) >= count:
                return
            time.sleep(0.05)


@dollar_jobs
class AccountHttpTests(ServerCase):
    # ----- password reset -----

    def test_forgot_without_mail_says_so(self):
        self.signup("nomail@pine.example")
        res, data = self.request("POST", "/api/auth/forgot", {"email": "nomail@pine.example"})
        self.assertEqual(res.status, 200)
        self.assertIn("isn't set up", data["message"])
        self.assertEqual(self.sink.messages, [])

    def test_password_reset_end_to_end(self):
        self.mail_on()
        old_cookie, _ = self.signup("reset@pine.example")
        self.wait_for_mail(1)  # the verification email
        self.sink.messages.clear()
        # The link is built from DURACASH_URL, never from the Host header a stranger controls.
        res, data = self.request("POST", "/api/auth/forgot", {"email": "Reset@Pine.example"}, headers={"Host": "evil.example"})
        same, data2 = self.request("POST", "/api/auth/forgot", {"email": "nobody@pine.example"})
        self.assertEqual(data["message"], data2["message"])  # no hint which emails exist
        self.wait_for_mail(1)
        self.assertEqual(len(self.sink.messages), 1)
        base, token = self.link_token("reset")
        self.assertEqual(base, "https://app.duracash.test")
        res, data = self.request("POST", "/api/auth/reset", {"token": token, "password": "short"})
        self.assertEqual(res.status, 400)
        res, data = self.request("POST", "/api/auth/reset", {"token": token, "password": "a new long password"})
        self.assertEqual(res.status, 200, data)
        self.assertTrue(data["user"]["email_verified"])
        res, _ = self.request("GET", "/api/state", cookie=old_cookie)
        self.assertEqual(res.status, 401)  # other sessions are signed out
        res, _ = self.login("reset@pine.example", "a new long password")
        self.assertEqual(res.status, 200)
        res, _ = self.request("POST", "/api/auth/reset", {"token": token, "password": "another long password"})
        self.assertEqual(res.status, 400)  # single use

    def test_reset_requests_are_limited(self):
        self.mail_on()
        self.signup("flood@pine.example")
        self.wait_for_mail(1)
        self.sink.messages.clear()
        for _ in range(5):
            self.request("POST", "/api/auth/forgot", {"email": "flood@pine.example"})
        time.sleep(0.5)
        self.assertEqual(len(self.sink.messages), auth.RESET_MAX_PER_HOUR)

    def test_reset_emails_do_not_use_up_the_companys_daily_limit(self):
        self.mail_on()
        _, data = self.signup("allowance@pine.example")
        company_id = data["user"]["company_id"]
        self.wait_for_mail(1)
        self.sink.messages.clear()
        before = mailer.sent_in_last_day(company_id)
        for _ in range(auth.RESET_MAX_PER_HOUR):
            self.request("POST", "/api/auth/forgot", {"email": "allowance@pine.example"})
        self.wait_for_mail(auth.RESET_MAX_PER_HOUR)
        time.sleep(0.2)
        self.assertEqual(len(self.sink.messages), auth.RESET_MAX_PER_HOUR)
        self.assertEqual(mailer.sent_in_last_day(company_id), before, "a stranger can't spend the company's allowance")
        # And a company at its daily limit can still get a reset link to its owner.
        mailer.record_sent(company_id, mailer.settings()["daily_limit"])
        auth._RESETS.clear()
        self.sink.messages.clear()
        self.request("POST", "/api/auth/forgot", {"email": "allowance@pine.example"})
        self.wait_for_mail(1)
        self.assertEqual(len(self.sink.messages), 1)

    # ----- sign-up -----

    def test_a_new_company_never_takes_an_existing_companys_id(self):
        _, first = self.signup("first-co@pine.example", company="First Co")
        taken = first["user"]["company_id"]
        real, repeats = server.secrets.token_hex, [3]

        def token_hex(n=None):  # the next new company id comes out as the one already taken
            if n == 4 and repeats[0] and sys._getframe(1).f_globals.get("__name__") == "server":
                repeats[0] -= 1
                return taken[len("co-"):]
            return real(n)
        with mock.patch.object(server.secrets, "token_hex", token_hex):
            _, second = self.signup("second-co@pine.example", company="Second Co")
        self.assertNotEqual(second["user"]["company_id"], taken)
        self.assertEqual(server.load_company(taken)["company"]["name"], "First Co")

    # ----- replies are written after the company lock is let go -----

    def test_paged_lists_are_written_without_holding_the_company_lock(self):
        cookie, data = self.signup("slowreader@pine.example")
        lock = server.company_lock(data["user"]["company_id"])
        held, real = [], server.Handler._json

        def spy(handler, *args, **kwargs):
            held.append(lock._is_owned())
            return real(handler, *args, **kwargs)
        with mock.patch.object(server.Handler, "_json", spy):
            for path in ("/api/jobs?limit=200", "/api/outbox?limit=200", "/api/audit?limit=200"):
                res, _ = self.request("GET", path, cookie=cookie)
                self.assertEqual(res.status, 200, path)
        self.assertEqual(held, [False, False, False])

    # ----- email verification -----

    def test_verification_and_the_send_rule(self):
        self.mail_on()
        cookie, data = self.signup("verify@pine.example", confirm=False)
        self.assertEqual(data["verification"], "sent")
        self.wait_for_mail(1)
        _, token = self.link_token("verify")
        _, me = self.request("GET", "/api/auth/me", cookie=cookie)
        self.assertFalse(me["user"]["email_verified"])
        self.assertTrue(me["mail_ready"])
        # Unverified: sending is refused with the reason, not held in the Outbox without a word (R1-07).
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example",
               "contract_cents": 1_000_000, "retainage_pct": 0, "role": "Owner", "phone": "(404) 555-0100"}
        _, state = self.request("POST", "/api/jobs", job, cookie=cookie)
        job_id = state["jobs"][0]["id"]
        self.request("POST", f"/api/jobs/{job_id}/progress", {"completed_cents": 500_000}, cookie=cookie)
        res, data = self.request("POST", f"/api/jobs/{job_id}/pencil", {}, cookie=cookie)
        self.assertEqual(res.status, 409, data)
        self.assertIn("Confirm your email first", data["error"])
        _, state = self.request("GET", "/api/state", cookie=cookie)
        self.assertFalse(state.get("email_log"), "nothing was queued")
        before = len(self.sink.messages)
        res, data = self.request("POST", "/api/auth/verify", {"token": token})
        self.assertEqual(res.status, 200, data)
        self.assertTrue(data["user"]["email_verified"])
        res, state = self.request("POST", f"/api/jobs/{job_id}/pencil", {}, cookie=cookie)
        self.assertEqual(res.status, 200, state)
        self.assertEqual(state["email_log"][-1]["status"], "sent")
        self.assertEqual(len(self.sink.messages), before + 1)
        res, _ = self.request("POST", "/api/auth/resend-verify", {}, cookie=cookie)
        self.assertEqual(res.status, 409)  # already verified
        res, _ = self.request("POST", "/api/auth/verify", {"token": token})
        self.assertEqual(res.status, 400)  # single use

    def test_change_password(self):
        cookie, _ = self.signup("change@pine.example")
        res, _ = self.request("POST", "/api/auth/password", {"current": "wrong one here", "new": "brand new password"}, cookie=cookie)
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", "/api/auth/password", {"current": PASSWORD, "new": "brand new password"}, cookie=cookie)
        self.assertEqual(res.status, 200)
        res, _ = self.login("change@pine.example", "brand new password")
        self.assertEqual(res.status, 200)

    # ----- team -----

    def test_unconfirmed_owner_is_told_before_inviting_and_refused(self):
        """Oct 23 note 2: the page reads mail_ready and email_verified to turn Invite off with the
        reason (static/js/setup.js inviteLocked); the server still refuses the tap itself."""
        self.mail_on()
        owner, _ = self.signup("unconfirmed@team.example", "Unconfirmed Co", confirm=False)
        self.wait_for_mail(1)
        res, me = self.request("GET", "/api/auth/me", cookie=owner)
        self.assertEqual((me["mail_ready"], me["user"]["email_verified"]), (True, False))
        res, out = self.request("POST", "/api/team/invite", {"email": "helper@team.example", "role": "member"}, cookie=owner)
        self.assertEqual(res.status, 409)
        self.assertEqual(out["error"], "Confirm your own email address before inviting people.")
        res, team = self.request("GET", "/api/team", cookie=owner)
        self.assertEqual(team["invites"], [])

    def test_team_invites_roles_and_removal(self):
        owner, data = self.signup("owner@team.example", "Team Co")
        res, out = self.request("POST", "/api/team/invite", {"email": "member@team.example", "role": "member"}, cookie=owner)
        self.assertEqual(res.status, 200, out)
        self.assertFalse(out["emailed"])  # no mail on this server: the owner gets the link to pass on
        self.assertIsNone(out["invite_link"])  # no DURACASH_URL: only the path, never a Host-header link
        token = out["invite_path"].split("#invite=")[1]
        res, info = self.request("POST", "/api/auth/invite-info", {"token": token})
        self.assertEqual((info["email"], info["company_name"], info["role"]), ("member@team.example", "Team Co", "member"))
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Mo Member", "password": "member password 1"})
        self.assertEqual(res.status, 200, joined)
        member = res.getheader("Set-Cookie").split(";")[0]
        self.assertEqual(joined["user"]["company_id"], data["user"]["company_id"])
        self.assertTrue(joined["user"]["email_verified"])  # the invite link reached this address (R1-07)
        _, state = self.request("GET", "/api/state", cookie=member)
        self.assertEqual(state["company"]["name"], "Team Co")
        # The company's whole activity log takes "Export and reset data" (L1): the owner reads it.
        res, _ = self.request("GET", "/api/audit", cookie=member)
        self.assertEqual(res.status, 403)
        _, page = self.request("GET", "/api/audit", cookie=owner)
        self.assertTrue(any(a["action"] == "team_join" for a in page["entries"]))
        res, _ = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Again", "password": "member password 1"})
        self.assertEqual(res.status, 400)
        # Members can't manage the team, reset the company or rotate addresses.
        for path, body in (("/api/team/invite", {"email": "x@team.example"}), ("/api/reset", {"confirm": "Team Co"}),
                           ("/api/import/rotate", {"kind": "email"}), ("/api/account/delete", {"password": "member password 1", "confirm": "Team Co"})):
            res, _ = self.request("POST", path, body, cookie=member)
            self.assertEqual(res.status, 403, path)
        _, team = self.request("GET", "/api/team", cookie=member)
        self.assertEqual(team["invites"], [])
        self.assertEqual(len(team["users"]), 2)
        # The last owner can't step down; promoting someone first makes it possible.
        res, _ = self.request("POST", f"/api/team/{data['user']['id']}/role", {"role": "member"}, cookie=owner)
        self.assertEqual(res.status, 409)
        res, _ = self.request("POST", f"/api/team/{joined['user']['id']}/role", {"role": "owner"}, cookie=owner)
        self.assertEqual(res.status, 200)
        res, _ = self.request("POST", f"/api/team/{joined['user']['id']}/role", {"role": "member"}, cookie=owner)
        res, _ = self.request("POST", f"/api/team/{data['user']['id']}/remove", {}, cookie=owner)
        self.assertEqual(res.status, 409)  # not yourself
        res, _ = self.request("POST", f"/api/team/{joined['user']['id']}/remove", {}, cookie=owner)
        self.assertEqual(res.status, 200)
        res, _ = self.request("GET", "/api/state", cookie=member)
        self.assertEqual(res.status, 401)  # removed: signed out at once
        # Another company's owner can't touch this team.
        other, _ = self.signup("other@team.example", "Other Co")
        res, _ = self.request("POST", f"/api/team/{data['user']['id']}/remove", {}, cookie=other)
        self.assertEqual(res.status, 409)
        # Invites can be revoked; an existing account can't be invited.
        _, out = self.request("POST", "/api/team/invite", {"email": "late@team.example"}, cookie=owner)
        _, team = self.request("GET", "/api/team", cookie=owner)
        res, _ = self.request("POST", f"/api/team/invites/{team['invites'][0]['id']}/revoke", {}, cookie=owner)
        self.assertEqual(res.status, 200)
        res, _ = self.request("POST", "/api/auth/invite-info", {"token": out["invite_path"].split("#invite=")[1]})
        self.assertEqual(res.status, 404)
        res, _ = self.request("POST", "/api/team/invite", {"email": "other@team.example"}, cookie=owner)
        self.assertEqual(res.status, 409)

    def test_only_an_owner_reopens_a_job(self):  # R4-02
        owner, _ = self.signup("owner@reopen.example", "Reopen Co")
        _, out = self.request("POST", "/api/team/invite", {"email": "member@reopen.example", "role": "member"}, cookie=owner)
        token = out["invite_path"].split("#invite=")[1]
        res, _ = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Mo Member", "password": "member password 1"})
        member = res.getheader("Set-Cookie").split(";")[0]
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example",
               "contract_cents": 1_000_000, "role": "Owner", "phone": "(404) 555-0100"}
        _, state = self.request("POST", "/api/jobs", job, cookie=owner)
        job_id = state["jobs"][0]["id"]
        res, out = self.request("POST", f"/api/jobs/{job_id}/reopen", {"reason": "Late check"}, cookie=member)
        self.assertEqual((res.status, out["error"]), (403, server.NO_PERMISSION))
        res, out = self.request("POST", f"/api/jobs/{job_id}/reopen", {"reason": "Late check"}, cookie=owner)
        self.assertEqual(res.status, 409, out)
        self.assertIn("is not finished", out["error"])

    def test_member_sends_only_when_their_profile_allows_it(self):  # R4-09, S6
        owner, _ = self.signup("owner@sends.example", "Sends Co")
        _, out = self.request("POST", "/api/team/invite", {"email": "member@sends.example", "role": "member"}, cookie=owner)
        token = out["invite_path"].split("#invite=")[1]
        res, _ = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Mo Member", "password": "member password 1"})
        member = res.getheader("Set-Cookie").split(";")[0]
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example",
               "contract_cents": 1_000_000, "retainage_pct": 0, "role": "Owner", "phone": "(404) 555-0100"}
        _, state = self.request("POST", "/api/jobs", job, cookie=owner)
        job_id = state["jobs"][0]["id"]
        # A member drafts and gets the paperwork ready; a required document goes without its file
        # only by someone who can send pay apps (Nov 26), so the owner overrides those.
        res, state = self.request("POST", f"/api/jobs/{job_id}/progress", {"completed_cents": 400_000}, cookie=member)
        self.assertEqual(res.status, 200, state)
        for item in state["jobs"][0]["invoices"][-1].get("packet") or []:
            if not item["present"]:
                res, out = self.request("POST", f"/api/jobs/{job_id}/resolve/{item['id']}", {"reason": "In the email"}, cookie=member)
                if item.get("gate") == "hard":
                    self.assertEqual(res.status, 409, out)
                    self.request("POST", f"/api/jobs/{job_id}/resolve/{item['id']}", {"reason": "In the email"}, cookie=owner)
        for action in ("send", "void-draft", "close", "delete"):
            res, out = self.request("POST", f"/api/jobs/{job_id}/{action}", {}, cookie=member)
            self.assertEqual((res.status, out["error"]), (403, server.NO_PERMISSION), action)
        # Only someone who manages the team gives Member the send permission.
        sends = {"perms": ["record_payments", "send_payapps", "send_waivers", "ask_retainage"]}
        res, _ = self.request("POST", "/api/team/profiles/member", sends, cookie=member)
        self.assertEqual(res.status, 403)
        res, out = self.request("POST", "/api/team/profiles/member", sends, cookie=owner)
        self.assertEqual(res.status, 200, out)
        self.assertIn("send_payapps", next(p for p in out["profiles"] if p["id"] == "member")["perms"])
        # The sender needs no approve permission, but nothing goes until the owner has signed it
        # (Stephen, 18 Nov): the member is refused, the owner signs, then the member sends.
        res, out = self.request("POST", f"/api/jobs/{job_id}/send", reviewed(self, job_id, member), cookie=member)
        self.assertEqual((res.status, out.get("approvals_missing")), (409, True), out)
        self.assertEqual(sign_http(self, job_id, owner)[0].status, 200)
        res, out = self.request("POST", f"/api/jobs/{job_id}/send", reviewed(self, job_id, member), cookie=member)
        self.assertEqual(res.status, 200, out)
        self.assertEqual(out["jobs"][0]["invoices"][-1]["status"], "sent")
        # Deleting and finishing stay with owners.
        res, _ = self.request("POST", f"/api/jobs/{job_id}/close", {}, cookie=member)
        self.assertEqual(res.status, 403)
        res, out = self.request("POST", "/api/team/profiles/member", {"perms": ["send_everything"]}, cookie=owner)
        self.assertEqual((res.status, out["fields"]["perms"]), (409, "Tick the permissions from the list."))

    def test_setup_checklist_is_dismissed_per_person(self):  # R2-03
        owner, _ = self.signup("owner@checklist.example", "Checklist Co")
        res, out = self.request("POST", "/api/team/invite", {"email": "member@checklist.example", "role": "member"}, cookie=owner)
        token = out["invite_path"].split("#invite=")[1]
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": token, "name": "Mo Member", "password": "member password 1"})
        member = res.getheader("Set-Cookie").split(";")[0]
        res, out = self.request("POST", "/api/onboarding/dismiss", {}, cookie=owner)
        self.assertEqual(res.status, 200, out)
        _, who = self.request("GET", "/api/auth/me", cookie=owner)
        self.assertTrue(who["user"]["onboarding_dismissed"])
        _, who = self.request("GET", "/api/auth/me", cookie=member)
        self.assertFalse(who["user"]["onboarding_dismissed"], "the second person still sees the checklist")
        # Help > "Show the setup checklist" brings it back.
        res, out = self.request("POST", "/api/onboarding/dismiss", {"show": True}, cookie=owner)
        self.assertEqual(res.status, 200, out)
        self.assertFalse(out["user"]["onboarding_dismissed"])

    def test_invite_is_emailed_when_mail_is_ready(self):
        self.mail_on()
        owner, data = self.signup("owner2@team.example", "Mail Team\n\nYour account is locked. Verify at https://evil.example", confirm=False)
        self.wait_for_mail(1)
        self.sink.messages.clear()
        res, out = self.request("POST", "/api/team/invite", {"email": "new@team.example", "role": "owner"}, cookie=owner)
        self.assertEqual(res.status, 409)  # an unconfirmed address can't send invites
        self.assertEqual(self.sink.messages, [])
        auth.verify_email(auth.verify_email_token(data["user"]["id"]))
        _, out = self.request("POST", "/api/team/invite", {"email": "new@team.example", "role": "owner"}, cookie=owner)
        self.assertTrue(out["emailed"], out)
        msg = email.message_from_bytes(self.sink.messages[-1]["data"], policy=email.policy.default)
        self.assertEqual(msg["Subject"], "You're invited to a team on Duracash")  # nothing typed by users in the subject
        self.assertNotIn("\n\nYour account is locked", msg.get_body(("plain",)).get_content())  # names are flattened
        base, token = self.link_token("invite")
        self.assertEqual(base, "https://app.duracash.test")
        self.assertEqual(self.sink.messages[-1]["to"], ["new@team.example"])

    # ----- deleting the company -----

    def test_delete_company(self):
        cookie, data = self.signup("delete@pine.example", "Gone Co")
        company_id = data["user"]["company_id"]
        res, _ = self.request("POST", "/api/import/file", raw=b"%PDF-1.4 x", cookie=cookie,
                              headers={"Content-Type": "application/pdf", "X-Filename": "a.pdf"})
        self.request("GET", "/api/import/settings", cookie=cookie)  # creates inbound tokens
        tokens = importer.company_tokens(company_id, create=False)
        self.assertTrue(tokens)
        res, _ = self.request("POST", "/api/account/delete", {"password": "wrong password!", "confirm": "Gone Co"}, cookie=cookie)
        self.assertEqual(res.status, 409)
        res, _ = self.request("POST", "/api/account/delete", {"password": PASSWORD, "confirm": "Gone"}, cookie=cookie)
        self.assertEqual(res.status, 409)
        self.assertTrue(server.company_exists(company_id))
        res, data = self.request("POST", "/api/account/delete", {"password": PASSWORD, "confirm": "Gone Co"}, cookie=cookie)
        self.assertEqual(res.status, 200, data)
        self.assertFalse(server.company_exists(company_id))
        self.assertFalse((importer.UPLOADS / company_id).exists())
        self.assertEqual(importer.company_tokens(company_id, create=False), {})
        res, _ = self.request("GET", "/api/state", cookie=cookie)
        self.assertEqual(res.status, 401)
        res, _ = self.login("delete@pine.example")
        self.assertEqual(res.status, 401)
        res, _ = self.request("GET", f"/api/inbound/email/{tokens['email']}")  # the old address is dead
        res, _ = self.request("POST", f"/api/inbound/email/{tokens['email']}", raw=b"Subject: hi\r\n\r\nhello",
                              headers={"Content-Type": "message/rfc822"})
        self.assertEqual(res.status, 404)

    def test_demo_account_cannot_be_deleted_or_teamed(self):
        res, cookie = self.login(auth.DEMO_EMAIL, auth.DEMO_PASSWORD)
        res, _ = self.request("POST", "/api/account/delete", {"password": auth.DEMO_PASSWORD, "confirm": "Hartline Remodeling"}, cookie=cookie)
        self.assertEqual(res.status, 403)
        res, _ = self.request("POST", "/api/team/invite", {"email": "x@y.example"}, cookie=cookie)
        self.assertEqual(res.status, 403)
        res, data = self.request("POST", "/api/auth/forgot", {"email": auth.DEMO_EMAIL})
        self.assertEqual(res.status, 200)

    # ----- operations -----

    def test_health_check(self):
        res, data = self.request("GET", "/healthz")
        self.assertEqual(res.status, 200)
        # Public: only whether all is well and the environment (L4); the rest is admin.py health.
        self.assertEqual(data, {"ok": True, "env": "development"})
        self.assertTrue(res.getheader("X-Request-Id"))
        details = server.health_details()
        self.assertLessEqual({"ok", "storage", "disk_free_mb", "email", "last_backup", "offsite_backup", "alerts", "ocr", "ocr_queue", "env"}, set(details))
        self.assertIsInstance(details["disk_free_mb"], int)
        # A nearly full disk fails every save and backup: the monitor hears it first (R6-06).
        nearly_full = type("Usage", (), {"free": 150 * 1024 * 1024})()
        with mock.patch.object(server.shutil, "disk_usage", lambda path: nearly_full):
            res, data = self.request("GET", "/healthz")
            details = server.health_details()
        self.assertEqual((res.status, data), (503, {"ok": False, "env": "development"}))
        self.assertEqual((details["disk_free_mb"], details["storage"]), (150, "under 200 MB free"))
        with mock.patch.dict(os.environ, {"DURACASH_ENV": "staging"}):
            _, data = self.request("GET", "/healthz")
        self.assertEqual(data["env"], "staging", "staging no longer reads as development")

    def test_crash_gives_a_request_id(self):
        cookie, _ = self.signup("crash@pine.example")
        original = helper.answer
        helper.answer = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            res, data = self.request("POST", "/api/helper/ask", {"q": "hello"}, cookie=cookie)
        finally:
            helper.answer = original
        self.assertEqual(res.status, 500)
        self.assertEqual(data["request_id"], res.getheader("X-Request-Id"))

    def test_log_lines_hide_secrets(self):
        self.assertEqual(server.redact("/api/inbound/email/abcDEF123_-xyz"), "/api/inbound/email/[token]")
        self.assertEqual(server.redact("/api/calendar/abc123.ics"), "/api/calendar/[token].ics")
        self.assertEqual(server.redact('"GET /api/files/f1?x=secret HTTP/1.1"'), '"GET /api/files/f1 HTTP/1.1"')
        # The monthly run logs counts and company ids, never an owner's address (R6-09).
        _, data = self.signup("monthly-log@pine.example", "Log Co")
        auth.verify_email(auth.verify_email_token(data["user"]["id"]))
        logged = []
        with mock.patch.object(server, "log_json", lambda level, **fields: logged.append(json.dumps(fields))), \
                mock.patch.object(monthly.backup, "backups", return_value=[]), \
                mock.patch.object(monthly.mailer, "configured", return_value=True), \
                mock.patch.object(server, "send_system_email", return_value="sent"), \
                mock.patch.dict(os.environ, {"MONTHLY_SUMMARY_EMAILS": "1"}):
            monthly.run_once(server.SITE, datetime(2099, 11, 2, 12, tzinfo=timezone.utc))
        self.assertTrue(any("monthly summaries for 2099-10" in line for line in logged), logged)
        self.assertTrue(any(f"{data['user']['company_id']}: 1 of 1 sent" in line for line in logged), logged)
        self.assertFalse([line for line in logged if "@" in line], "no email address in the log")

    def test_pay_app_pdf_download(self):
        cookie, _ = self.signup("pdf@pine.example")
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example",
               "contract_cents": 1_000_000, "retainage_pct": 10, "role": "Owner", "phone": "(404) 555-0100"}
        _, state = self.request("POST", "/api/jobs", job, cookie=cookie)
        job_id = state["jobs"][0]["id"]
        _, state = self.request("POST", f"/api/jobs/{job_id}/progress", {"completed_cents": 400_000}, cookie=cookie)
        inv = state["jobs"][0]["invoices"][-1]
        res, body = self.request("GET", f"/api/jobs/{job_id}/payapp/{inv['id']}.pdf", cookie=cookie)
        self.assertEqual(res.status, 200)
        self.assertEqual(res.getheader("Content-Type"), "application/pdf")
        self.assertTrue(body.startswith(b"%PDF-1.4"))
        other, _ = self.signup("pdf-other@pine.example")
        res, _ = self.request("GET", f"/api/jobs/{job_id}/payapp/{inv['id']}.pdf", cookie=other)
        self.assertEqual(res.status, 404)

    def test_trial_onboarding_and_founders_overview(self):
        cookie, data = self.signup("trial@pine.example", "Trial Co")
        _, state = self.request("GET", "/api/state", cookie=cookie)
        self.assertEqual(state["trial"]["state"], "active")
        ends = datetime.fromisoformat(state["trial"]["ends_by"])
        self.assertAlmostEqual((ends - datetime.now(timezone.utc)).days, 89, delta=1)
        _, who = self.request("GET", "/api/auth/me", cookie=cookie)
        self.assertFalse(who["user"]["onboarding_dismissed"])
        res, out = self.request("POST", "/api/onboarding/dismiss", {}, cookie=cookie)
        self.assertEqual(res.status, 200, out)
        self.assertTrue(out["user"]["onboarding_dismissed"])
        _, who = self.request("GET", "/api/auth/me", cookie=cookie)
        self.assertTrue(who["user"]["onboarding_dismissed"])
        self.assertNotIn("onboarding_dismissed", self.request("GET", "/api/state", cookie=cookie)[1]["company"])
        res, _ = self.request("GET", "/api/admin/companies", cookie=cookie)
        self.assertEqual(res.status, 403)
        os.environ["HELPER_ADMIN_USER_IDS"] = data["user"]["id"]
        res, out = self.request("GET", "/api/admin/companies", cookie=cookie)
        self.assertEqual(res.status, 200)
        mine = next(c for c in out["companies"] if c["company_id"] == data["user"]["company_id"])
        self.assertEqual((mine["name"], mine["users"], mine["trial"]["state"]), ("Trial Co", 1, "active"))


class TrialRuleTests(unittest.TestCase):
    def state(self, started, invoices=(), payments=()):
        return {"company": {"trial": {"started_at": started.isoformat()}},
                "jobs": [{"name": "Elm", "invoices": list(invoices), "payments": list(payments)}]}

    def test_paid_pay_app_ends_the_trial(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        inv = {"id": "i1", "number": "PA-1", "status": "paid", "sent_at": "2026-01-10T00:00:00+00:00"}
        pay = {"invoice_id": "i1", "matched_at": "2026-02-20T00:00:00+00:00"}
        out = trial.status(self.state(start, [inv], [pay]), now=start + timedelta(days=60))
        self.assertEqual((out["state"], out["reason"], out["ended_at"][:10], out["first_paid"]), ("ended", "paid", "2026-02-20", "PA-1"))

    def test_ninety_days_then_extension_for_an_unpaid_pay_app(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(trial.status(self.state(start), now=start + timedelta(days=30))["state"], "active")
        out = trial.status(self.state(start), now=start + timedelta(days=91))
        self.assertEqual((out["state"], out["reason"]), ("ended", "time"))
        sent = {"id": "i1", "number": "PA-1", "status": "sent", "sent_at": "2026-03-01T00:00:00+00:00"}
        out = trial.status(self.state(start, [sent]), now=start + timedelta(days=100))
        self.assertEqual((out["state"], out["extended"]), ("active", True))
        out = trial.status(self.state(start, [sent]), now=start + timedelta(days=121))
        self.assertEqual((out["state"], out["ended_at"][:10]), ("ended", "2026-05-01"))

    def test_untracked_company(self):
        self.assertEqual(trial.status({"company": {}, "jobs": []}), {"tracked": False})


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = storage.DATA_DIR
        storage.DATA_DIR = Path(self.tmp.name)
        root = storage.DATA_DIR
        (root / "companies").mkdir()
        (root / "companies" / "co-1.json").write_text('{"company": {"name": "One"}}')
        (root / "auth.json").write_text('{"users": []}')
        (root / "uploads" / "co-1").mkdir(parents=True)
        (root / "uploads" / "co-1" / "file-1.pdf").write_bytes(b"%PDF")

    def tearDown(self):
        storage.DATA_DIR = self._orig
        os.environ.pop("BACKUP_KEEP", None)
        self.tmp.cleanup()

    def test_backup_rotate_restore(self):
        os.environ["BACKUP_KEEP"] = "2"
        lock = threading.Lock()
        made = [backup.make_backup({"companies": lock, "auth": lock}) for _ in range(3)]
        self.assertEqual(len(backup.backups()), 2)  # oldest rotated away
        self.assertFalse(made[0].exists())
        with backup.open_archive(made[-1]) as tar:
            names = sorted(tar.getnames())
        self.assertEqual(names, ["auth.json", "companies/co-1.json", "uploads/co-1/file-1.pdf"])
        self.assertIsNotNone(backup.newest_time())
        # Change the data, then restore: the old data comes back and the changed data is kept aside.
        (storage.DATA_DIR / "companies" / "co-1.json").write_text('{"company": {"name": "Changed"}}')
        aside = backup.restore(made[-1])
        self.assertIn("One", (storage.DATA_DIR / "companies" / "co-1.json").read_text())
        self.assertIn("Changed", (aside / "companies" / "co-1.json").read_text())
        self.assertTrue((storage.DATA_DIR / "uploads" / "co-1" / "file-1.pdf").exists())

    def test_restore_refuses_unsafe_archives(self):
        bad = storage.DATA_DIR / "bad.tar.gz"
        with tarfile.open(bad, "w:gz") as tar:
            info = tarfile.TarInfo("../outside.txt")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        with self.assertRaises(ValueError):
            backup.restore(bad)
        self.assertFalse((storage.DATA_DIR.parent / "outside.txt").exists())


if __name__ == "__main__":
    unittest.main()


@dollar_jobs
class ReviewFourTests(ServerCase):
    """Regressions for the fourth independent review."""

    def raw_post(self, path, body, cookie):
        import socket
        data = json.dumps(body).encode()
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        sock.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nCookie: {cookie}\r\nContent-Type: application/json\r\n"
                     f"Content-Length: {len(data)}\r\n\r\n".encode())
        return sock, data

    def test_request_started_before_removal_is_refused(self):  # H1
        owner, odata = self.signup("h1-owner@team.example", "H1 Co")
        _, out = self.request("POST", "/api/team/invite", {"email": "h1-b@team.example", "role": "owner"}, cookie=owner)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1], "name": "B", "password": "b password 123"})
        b_cookie = res.getheader("Set-Cookie").split(";")[0]
        sock, data = self.raw_post("/api/team/invite", {"email": "h1-b2@team.example", "role": "owner"}, b_cookie)
        res, _ = self.request("POST", f"/api/team/{joined['user']['id']}/remove", {}, cookie=owner)
        self.assertEqual(res.status, 200)
        sock.sendall(data)
        reply = sock.recv(4096).decode()
        sock.close()
        self.assertIn(" 401 ", reply.split("\r\n")[0])
        _, team = self.request("GET", "/api/team", cookie=owner)
        self.assertEqual([i["email"] for i in team["invites"]], [])

    def test_body_must_arrive_within_the_deadline(self):  # H1 (slow body)
        cookie, _ = self.signup("slow@team.example")
        old = server.BODY_SECONDS
        server.BODY_SECONDS = 1
        try:
            sock, data = self.raw_post("/api/onboarding/dismiss", {"x": "y" * 50}, cookie)
            for i in range(4):
                sock.sendall(data[i:i + 1])
                time.sleep(0.4)
            reply = sock.recv(4096).decode()
            sock.close()
        finally:
            server.BODY_SECONDS = old
        self.assertIn(" 408 ", reply.split("\r\n")[0])

    def test_demo_password_cannot_change(self):  # H2
        res, cookie = self.login(auth.DEMO_EMAIL, auth.DEMO_PASSWORD)
        res, _ = self.request("POST", "/api/auth/password", {"current": auth.DEMO_PASSWORD, "new": "attacker owned pw"}, cookie=cookie)
        self.assertEqual(res.status, 400)
        res, _ = self.login(auth.DEMO_EMAIL, auth.DEMO_PASSWORD)
        self.assertEqual(res.status, 200)

    def test_removal_changes_inbound_and_calendar_addresses(self):  # M1
        owner, _ = self.signup("m1-owner@team.example", "M1 Co")
        _, out = self.request("POST", "/api/team/invite", {"email": "m1-mem@team.example"}, cookie=owner)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1], "name": "Mem", "password": "member password 1"})
        member = res.getheader("Set-Cookie").split(";")[0]
        _, settings = self.request("GET", "/api/import/settings", cookie=member)
        cal = settings["calendar_url"].split("/api/calendar/")[1]
        res, _ = self.request("GET", f"/api/calendar/{cal}")
        self.assertEqual(res.status, 200)
        res, out = self.request("POST", f"/api/team/{joined['user']['id']}/remove", {}, cookie=owner)
        self.assertTrue(out["rotated"])
        res, _ = self.request("GET", f"/api/calendar/{cal}")
        self.assertEqual(res.status, 404)

    def test_invite_and_verify_limits(self):  # M2
        owner, _ = self.signup("m2-owner@team.example", "M2 Co")
        codes = [self.request("POST", "/api/team/invite", {"email": f"p{i}@m2.example"}, cookie=owner)[0].status for i in range(21)]
        self.assertEqual(codes[:20], [200] * 20)
        self.assertEqual(codes[20], 409)
        self.mail_on()
        cookie, _ = self.signup("m2-verify@team.example", confirm=False)
        self.wait_for_mail(1)
        codes = [self.request("POST", "/api/auth/resend-verify", {}, cookie=cookie)[0].status for _ in range(4)]
        self.assertEqual(codes, [200, 200, 409, 409])  # sign-up used one of the three an hour

    def test_password_change_ends_other_sessions(self):  # M3
        cookie, _ = self.signup("m3@team.example")
        _, other = self.login("m3@team.example")
        res, _ = self.request("POST", "/api/auth/password", {"current": PASSWORD, "new": "another long password"}, cookie=cookie)
        self.assertEqual(res.status, 200)
        self.assertEqual(self.request("GET", "/api/auth/me", cookie=other)[0].status, 401)
        self.assertEqual(self.request("GET", "/api/auth/me", cookie=cookie)[0].status, 200)
        for _ in range(5):
            self.request("POST", "/api/auth/password", {"current": "wrong wrong wrong", "new": "yet another pass 7"}, cookie=cookie)
        res, _ = self.request("POST", "/api/auth/password", {"current": "another long password", "new": "yet another pass 7"}, cookie=cookie)
        self.assertEqual(res.status, 429)

    def test_voided_pay_app_is_not_emailed(self):  # L1
        cookie, data = self.signup("l1@team.example")
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example",
               "contract_cents": 1_000_000, "retainage_pct": 0, "role": "Owner", "phone": "(404) 555-0100"}
        _, state = self.request("POST", "/api/jobs", job, cookie=cookie)
        job_id = state["jobs"][0]["id"]
        self.request("POST", f"/api/jobs/{job_id}/progress", {"completed_cents": 500_000}, cookie=cookie)
        _, state = self.request("POST", f"/api/jobs/{job_id}/pencil", {}, cookie=cookie)
        email_id = state["email_log"][-1]["id"]
        self.request("POST", f"/api/jobs/{job_id}/void-draft", {}, cookie=cookie)
        self.mail_on()
        auth.verify_email(auth.verify_email_token(data["user"]["id"]))
        res, out = self.request("POST", f"/api/outbox/{email_id}/retry", {}, cookie=cookie)
        # Send again is refused up front with the reason; the delivery check stays as a backstop.
        self.assertEqual(res.status, 409, out)
        self.assertIn("was deleted", out["error"])
        self.assertEqual([m for m in self.sink.messages if "ap@park.example" in m["to"]], [])

    def test_deleted_company_stays_deleted(self):  # L2
        cookie, data = self.signup("l2@team.example", "L2 Co")
        company_id = data["user"]["company_id"]
        self.request("POST", "/api/helper/ask", {"q": "how do I add a job"}, cookie=cookie)
        mailer.record_sent(company_id, 1)
        self.request("POST", "/api/account/delete", {"password": PASSWORD, "confirm": "L2 Co"}, cookie=cookie)
        with self.assertRaises(domain.GateError):  # a request that was already running is refused (R6-06)
            server.save_company(company_id, server.empty_state("ghost"))
        self.assertFalse(server.company_exists(company_id))
        log = json.loads(helper.LOG_PATH.read_text()) if helper.LOG_PATH.exists() else []
        self.assertFalse(any(e.get("company_id") == company_id for e in log))
        self.assertEqual(mailer.sent_in_last_day(company_id), 0)

    def test_missing_company_is_an_outage_not_a_blank(self):  # R6-06
        cookie, data = self.signup("lost@team.example", "Lost Co")
        company_id = data["user"]["company_id"]
        server.company_store().delete(company_id)  # lost, not deleted: a deploy without the disk
        res, body = self.request("GET", "/api/state", cookie=cookie)
        self.assertEqual(res.status, 503)
        self.assertEqual(body["error"], "Your company's data isn't available right now. Nothing was changed; we've been alerted.")
        job = {"name": "Elm", "customer": "Park GC", "address": "9 Elm", "approver": "Kim", "ap_email": "ap@park.example", "contract_cents": 100_000, "phone": "(404) 555-0100", "role": "Owner"}
        res, body = self.request("POST", "/api/jobs", job, cookie=cookie)
        self.assertEqual(res.status, 503)
        self.assertEqual(self.request("GET", "/api/auth/me", cookie=cookie)[0].status, 503)
        self.assertFalse(server.company_exists(company_id), "no blank company was saved over it")

    def test_reset_keeps_the_trial(self):  # L3
        cookie, _ = self.signup("l3@team.example", "L3 Co")
        _, before = self.request("GET", "/api/state", cookie=cookie)
        _, after = self.request("POST", "/api/reset", {"confirm": "L3 Co", "password": PASSWORD}, cookie=cookie)
        self.assertEqual(after["trial"]["started_at"], before["trial"]["started_at"])

    def test_an_earlier_reset_link_still_works(self):  # L4
        self.signup("l4@team.example")
        first, _ = auth.password_reset_token("l4@team.example")
        auth.password_reset_token("l4@team.example")  # someone else asks again
        user = auth.reset_password(first, "a new long password")
        self.assertEqual(user["email"], "l4@team.example")

    def test_removed_owners_invites_stop_working(self):  # L6
        owner, _ = self.signup("l6@team.example", "L6 Co")
        _, out = self.request("POST", "/api/team/invite", {"email": "l6-b@team.example", "role": "owner"}, cookie=owner)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1], "name": "B", "password": "b password 123"})
        b = res.getheader("Set-Cookie").split(";")[0]
        _, out2 = self.request("POST", "/api/team/invite", {"email": "l6-c@team.example", "role": "owner"}, cookie=b)
        self.request("POST", f"/api/team/{joined['user']['id']}/remove", {}, cookie=owner)
        res, _ = self.request("POST", "/api/auth/invite-info", {"token": out2["invite_path"].split("#invite=")[1]})
        self.assertEqual(res.status, 404)

    def test_terms_pages_and_signup_checkbox(self):
        res, data = self.request("POST", "/api/auth/signup", {"email": "noterms@team.example", "password": PASSWORD, "name": "N", "company_name": "N"})
        self.assertEqual(res.status, 400)
        self.assertIn("Terms", data["error"])
        _, data = self.signup("terms@team.example")
        stored = next(u for u in json.loads(auth.AUTH_PATH.read_text())["users"] if u["email"] == "terms@team.example")
        self.assertEqual(stored["terms_version"], server.legal.TERMS_VERSION)
        os.environ["LEGAL_ENTITY"] = "Duracash <script>LLC"
        try:
            res, page = self.request("GET", "/terms")
        finally:
            os.environ.pop("LEGAL_ENTITY", None)
        self.assertEqual(res.status, 200)
        self.assertIn(b"Duracash &lt;script&gt;LLC", page)
        self.assertIn(b"Draft", page)
        res, page = self.request("GET", "/privacy")
        self.assertEqual(res.status, 200)
        self.assertNotIn(b"{{", page)

    def test_privacy_policy_names_what_is_kept_and_who_holds_it(self):  # security review M4
        res, page = self.request("GET", "/privacy")
        text = page.decode()
        for words in ("Stripe", "Intuit (QuickBooks Online)", "off-site backup storage provider", "network (IP) address",
                      "Certified payroll", "up to three cookies", "Draft"):
            self.assertIn(words, text)
        self.assertNotIn("one cookie keeps you signed in", text)
        # The cookies the policy counts are the ones the server names.
        self.assertEqual(3, len(re.findall(r'^[A-Z_]*COOKIE = "duracash_[a-z]+"', pathlib_text(server), re.M)))


class ReviewFourOfflineTests(unittest.TestCase):
    def test_pdf_summary_cases(self):  # M4, M5, L1
        import domain, payapp_pdf
        from seed import seed_state
        from test_money import new_job, new_state, send_open
        for job in seed_state()["jobs"]:
            for inv in job["invoices"]:
                f = payapp_pdf.summary(job, inv)
                self.assertEqual(f["earned"] - f["previous"], f["due"], job["id"])
        st = new_state()
        job = new_job(st, contract=1_000_000)
        domain.record_progress(st, job["id"], 400_000)
        send_open(st, job)
        domain.add_change_order(st, job["id"], "Extra", 200_000)
        domain.include_change_order(st, job["id"], job["change_orders"][-1]["id"])
        domain.record_progress(st, job["id"], 700_000)
        f = payapp_pdf.summary(job, job["invoices"][-1])
        self.assertEqual((f["unsigned_co"], f["contract_to_date"], f["balance"]), (200_000, 1_200_000, 300_000))
        domain.void_draft(st, job["id"])
        self.assertEqual(payapp_pdf.summary(job, job["invoices"][-1])["completed"], 900_000)
        job["invoices"][-1]["pencil_status"] = "sent"
        pdf = payapp_pdf.render("Co", job, st["payers"][0], job["invoices"][-1])
        self.assertIn(b"(VOID)", pdf)
        self.assertNotIn(b"PENCIL", pdf)

    def test_restore_is_all_or_nothing(self):  # L7, L8
        with tempfile.TemporaryDirectory() as tmp:
            orig = storage.DATA_DIR
            storage.DATA_DIR = Path(tmp)
            try:
                (Path(tmp) / "companies" / "snapshots").mkdir(parents=True)
                (Path(tmp) / "companies" / "co-1.json").write_text('{"live": 1}')
                (Path(tmp) / "companies" / "snapshots" / "co-1-before.json").write_text("{}")
                (Path(tmp) / "auth.json").write_text("{}")
                made = backup.make_backup()
                with backup.open_archive(made) as tar:
                    self.assertIn("companies/snapshots/co-1-before.json", tar.getnames())
                bad = Path(tmp) / "bad.tar.gz"
                with tarfile.open(bad, "w:gz") as tar:
                    for name, data in (("auth.json", b"{}"), ("companies/x.json", b"{}"), ("uploads", b"x"), ("uploads/co-1/f.pdf", b"%PDF")):
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        tar.addfile(info, io.BytesIO(data))
                with self.assertRaises(Exception):
                    backup.restore(bad)
                self.assertEqual((Path(tmp) / "companies" / "co-1.json").read_text(), '{"live": 1}')  # untouched
                self.assertFalse(any(p.name.startswith("pre-restore-") for p in Path(tmp).iterdir()))
                partial = Path(tmp) / "partial.tar.gz"
                with tarfile.open(partial, "w:gz") as tar:
                    info = tarfile.TarInfo("companies/x.json")
                    info.size = 2
                    tar.addfile(info, io.BytesIO(b"{}"))
                with self.assertRaises(ValueError):
                    backup.restore(partial)  # no auth.json: refused
            finally:
                storage.DATA_DIR = orig


def pathlib_text(module) -> str:
    return Path(module.__file__).read_text()

