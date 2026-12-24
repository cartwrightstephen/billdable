"""Local Duracash server with company isolation and cookie sessions.

    python3 server.py
    open http://127.0.0.1:8765

Each company has its own JSON file under <data dir>/companies/. Auth lives in
<data dir>/auth.json. The data dir is DURACASH_DATA_DIR, default data/ beside
this file. Only index.html, app.js and styles.css are served from static/; the
page addresses the app uses (/today, /jobs/..., /money/...) all get index.html.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import base64
import gzip
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sys
import re
import threading
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from html import escape as html_escape
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlparse

import alerts
import audit_check
import auth
import backup
import billing
import calendar_feed
import compliance
import day_pages
import contract_import
import doc_check
import docusign
import docusign_http
import day_pages
import domain
import exports
import helper
import importer
import job_archive
import legal
import delivery
import mail_events
import mailer
import metrics
import financials
import gcforms
import migrations
from domain import page_words, profiles, record_words
import monthly
import ocr
import offsite
import once
import outbox
import payapp_pdf
import prompt_pay
import qbo
import qbo_csv
import qbo_sync
import field_import
import qty_import
import qr
import payer_page
import reminders
import sms
import sov
import sov_sheet
import storage
import store
import trial
import twilio_media
import vault
import demo_seed
import waiver_form
from seed import seed_state

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
COMPANIES = storage.DATA_DIR / "companies"
PORT = int(os.environ.get("PORT", "8765"))
HOST = os.environ.get("HOST", "0.0.0.0")
COOKIE = "duracash_session"
DEVICE_COOKIE = "duracash_device"  # this browser signed in with an emailed code: 30 days without one (S7)
SHARE_COOKIE = "duracash_share"  # the key of what this browser shared while signed out (R6-10)
SHARE_HOLDS_PER_HOUR = 10  # holds an hour from one network
PAYER_QUESTIONS_PER_HOUR = 5   # questions from one customer-page link an hour
PAYER_QUESTIONS_PER_DAY = 20   # from all of a company's customer pages a day (the daily email limit is 50)
_COMPANY_LOCKS: dict = {}
_COMPANY_LOCKS_GUARD = threading.Lock()
_DELETED_LOCK = storage.ProcessLock(lambda: _deleted_path().with_name(".deleted_companies.json.lock"))
DISK_FREE_MIN_MB = 200   # /healthz answers 503 below this (R6-06)
INBOUND_PER_HOUR = 120   # posts an hour to one inbound email or text address (R6-07)


def company_lock(company_id: str) -> "storage.ProcessLock":
    """One lock per company: a change loads, edits and saves under it. Companies don't wait on each other.
    The same thread may take it again: a read that brings an old file up to date saves it under it.
    It holds across processes too (M7), through a file in companies/.locks/, so admin.py run while
    the server is up waits for the server's change instead of saving over it."""
    with _COMPANY_LOCKS_GUARD:
        lock = _COMPANY_LOCKS.get(company_id)
        if lock is None:
            lock = _COMPANY_LOCKS[company_id] = storage.ProcessLock(
                lambda: COMPANIES / ".locks" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', company_id)}.lock", reentrant=True)
        return lock


MAX_BODY_BYTES = 1_000_000
DRAIN_BYTES = 16 * 1024 * 1024
MAX_INBOUND_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 5_000
CLIENT_PHONE = "That number belongs to a client. Texts only go to your own team."
BODY_SECONDS = 60  # a request body must arrive within this long in total, however slowly it trickles

# The only files served from static/. Anything else is a 404.
STATIC_FILES = {
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    # Installable app (P3): manifest, icons, and a service worker that caches nothing.
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable-512.png": ("icon-maskable-512.png", "image/png"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
}
# The app's ES modules (P2-8): app.js imports them from /js/, and each screen's views from
# /js/views/ (R1-03); no bundler.
STATIC_FILES.update({f"/{p.relative_to(STATIC).as_posix()}": (p.relative_to(STATIC).as_posix(), "text/javascript; charset=utf-8")
                     for p in sorted([*(STATIC / "js").glob("*.js"), *(STATIC / "js" / "views").glob("*.js")])})
# First path segments that belong to the browser app; each one serves index.html so
# refresh, Back and links in emails land on the same page (the app reads the address).
# The first part of every page address the app opens (static/js/routes.js), old ones included.
APP_SECTIONS = {"dashboard", "jobs", "communications", "data", "money", "automations", "settings", "today", "inbox"}
APP_PATH_RE = re.compile(r"^/(?:[a-z]+)(?:/[A-Za-z0-9_-]{1,64}){0,3}/?$")
_ASSETS: dict = {}


def asset(name: str) -> dict:
    """A static file with its gzip copy and a short content hash, rebuilt when the file changes."""
    path = STATIC / name
    mtime = path.stat().st_mtime_ns
    cached = _ASSETS.get(name)
    if not cached or cached["mtime"] != mtime:
        raw = path.read_bytes()
        cached = {"mtime": mtime, "raw": raw, "gz": gzip.compress(raw, 9, mtime=0),
                  "hash": hashlib.sha256(raw).hexdigest()[:12]}
        _ASSETS[name] = cached
    return cached


def index_html() -> bytes:
    """index.html with each script and stylesheet address carrying its content hash, so a
    browser can keep them for a year and still gets a new copy the moment one changes."""
    page = asset("index.html")["raw"].decode("utf-8")
    for url, (name, _) in STATIC_FILES.items():
        page = page.replace(f'"{url}"', f'"{url}?v={asset(name)["hash"]}"')
    return page.encode("utf-8")


NOT_FOUND_PAGE = b"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Page not found - Duracash</title>
<style>body{font:16px/1.6 system-ui,sans-serif;background:#f6f3ee;color:#1c1915;margin:0;display:grid;place-items:center;min-height:100vh}main{max-width:420px;padding:24px}h1{font:500 32px Georgia,serif;margin:0 0 8px}a{color:#8c3f1d}</style></head>
<body><main><h1>Page not found</h1><p>There is nothing at this address.</p><p><a href="/">Go to Duracash</a></p></main></body></html>"""

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    # No page here uses the microphone, location, payment or USB; the camera is reached through a
    # file input (R6-04), which the browser hands to the phone's camera app.
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=(), payment=(), usb=()",
    # Scripts and styles only from this site's own files: an injected <script>, onerror= or
    # style="" never applies. Pages the server writes with a <style> block get that block's
    # hash added (_csp). P2-8.
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                               "img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
}


def is_helper_admin(user: dict) -> bool:
    """Founders who may answer helper questions: account ids in HELPER_ADMIN_USER_IDS (comma-separated).

    Account ids, not emails: sign-up doesn't verify email, so anyone could register a
    founder's address before the founder does. An id is assigned by the server.
    """
    allowed = {e.strip() for e in os.environ.get("HELPER_ADMIN_USER_IDS", "").split(",") if e.strip()}
    return bool(user) and user.get("id", "") in allowed


# What a contractor reads when no email can go out from this server (Oct 23 note 17): plain
# words, with the missing setting (DURACASH_URL or the mail service) in the server log only.
EMAIL_NOT_SET_UP = "email isn't set up on this server yet; contact Duracash support"


def app_url() -> str | None:
    """The public address used in emailed links (password reset, verification, invites).
    Never taken from the request's Host header, which a stranger controls."""
    url = (os.environ.get("DURACASH_URL") or "").strip().rstrip("/")
    return url if re.match(r"^https?://[^\s/]+", url) else None


ENVIRONMENTS = ("production", "staging", "development")


def env_name() -> str:
    """DURACASH_ENV as the server reads it: production, staging or development (H6). Unset is
    development, which is what a laptop or a test runs as. Anything else (a typo, "prod") is
    "unknown", and the server refuses to start with it (config_problems), as it does with an unset
    value on Render, where a missing setting must never mean the lenient development rules."""
    value = (os.environ.get("DURACASH_ENV") or "").strip().lower()
    if not value:
        return "development"
    return value if value in ENVIRONMENTS else "unknown"


def production() -> bool:
    """DURACASH_ENV=production: no demo tenant, and startup refuses a half-set configuration."""
    return env_name() == "production"


def demo_mode() -> str:
    """DURACASH_DEMO: "on" (writable, the default outside production and staging), "readonly" or "off".
    The demo's password is public, so production defaults to read-only: visitors can look
    around the sample company, and nothing can be changed, reset or locked. Set DURACASH_DEMO=off
    to remove it entirely."""
    value = (os.environ.get("DURACASH_DEMO") or "").strip().lower()
    if value in {"off", "readonly"}:
        return value
    # Default: writable outside production; readonly in production so the sample company
    # is always available for prospects on the landing page. Staging is public too, so its demo
    # is read-only unless DURACASH_DEMO=on says otherwise (M9; render.yaml sets readonly as well).
    if env_name() == "staging":
        return "on" if value == "on" else "readonly"
    return "readonly" if production() else "on"


def demo_enabled() -> bool:
    return demo_mode() != "off"


# What a read-only company may still do (P2-2's "past due: read-only, never deletion"). The
# read-only demo allows less: no password, two-step or team changes, or the demo locks.
DEMO_READ_ONLY_OK = {"_p_helper_ask", "_p_helper_feedback", "_p_sov_parse", "_p_sov_file", "_p_payments_csv", "_p_contract_read", "_p_ping", "_p_qty_preview", "_p_record_words"}
COMPANY_READ_ONLY_OK = DEMO_READ_ONLY_OK | {"_p_password", "_p_sessions_end", "_p_password_code", "_p_two_step", "_p_my_name", "_p_my_sms", "_p_reminder_prefs", "_p_reminder_read", "_p_resend_verify", "_p_helper_admin",
                                             "_p_team_invite", "_p_team_revoke", "_p_team_role", "_p_team_remove", "_p_account_delete",
                                             "_p_qbo_payments", "_p_qbo_disconnect", "_p_billing_checkout", "_p_billing_portal",
                                             "_p_appearance", "_p_profile_save", "_p_profile_delete", "_p_admin_hand_over"}


# The handlers besides "mutate" ones that add or change something and take a save sent again as done
# (once.py): with the lost answer of the first, a second task, file, profile or email would be made.
SENT_ONCE = {"_p_task_add", "_p_task_edit", "_p_task_done", "_p_task_assign", "_p_import_file", "_p_share_claim",
             "_p_compliance_doc_file", "_p_compliance_doc_delete", "_p_client_form_upload",
             "_p_profile_save", "_p_profile_delete", "_p_team_revoke", "_p_team_role", "_p_team_remove", "_p_team_reminders",
             "_p_outbox_retry", "_p_outbox_resend"}
RUNNING = once.Running()


def demo_user() -> dict | None:
    """The demo owner, when the demo is on or read-only and its company exists. Someone who turned
    on two-step sign-in for it (possible when the demo is "on") keeps the password route only."""
    if not demo_enabled() or not company_exists(auth.DEMO_COMPANY_ID):
        return None
    user = auth.user_by_email(auth.DEMO_EMAIL)
    if not user or user.get("company_id") != auth.DEMO_COMPANY_ID or user.get("two_step"):
        return None
    return user


def demo_locked(company_id: str) -> bool:
    """The read-only demo also ignores writes from outside: its inbound addresses are visible to
    every visitor, so mail, texts, "Mark as received" and signatures sent to it change nothing."""
    return company_id == auth.DEMO_COMPANY_ID and demo_mode() == "readonly"


def read_only_reason(company_id: str, state: dict | None = None) -> str:
    """Why this company can't be changed right now, or "" when it can."""
    if company_id == auth.DEMO_COMPANY_ID and demo_mode() == "readonly":
        return "This is the read-only demo. Create your own company to try changes."
    if state is None:
        with company_lock(company_id):
            state = load_company(company_id)
    why = billing.read_only_why(state)
    return f"This company is read-only: {why}. Nothing was changed; your data is kept and can be exported from Settings." if why else ""


def data_notice() -> bool:
    """Show "data may be erased" on the landing page until someone has checked that a
    deploy kept the data (DURACASH_DATA_PERSISTENT=1)."""
    return os.environ.get("DURACASH_DATA_PERSISTENT") != "1"


def on_render() -> bool:
    """Render sets RENDER=true in every service's environment."""
    return bool((os.environ.get("RENDER") or "").strip())


def config_problems() -> list[str]:
    """What stops a start: a DURACASH_ENV the server doesn't know, an unset one on Render (H6), and
    in production a half-set configuration. Empty in development and staging."""
    raw = (os.environ.get("DURACASH_ENV") or "").strip()
    if env_name() == "unknown":
        return [f"DURACASH_ENV is {raw!r}; it must be production, staging or development."]
    if not raw and on_render():
        return ["DURACASH_ENV is not set. On Render set it to production or staging."]
    if not production():
        return []
    problems = []
    if not os.environ.get("DURACASH_DATA_DIR"):
        problems.append("DURACASH_DATA_DIR is not set. Point it at the persistent disk.")
    elif not storage.DATA_DIR.is_dir():
        problems.append(f"DURACASH_DATA_DIR ({storage.DATA_DIR}) does not exist. Is the disk mounted?")
    if os.environ.get("COOKIE_SECURE") != "1":
        problems.append("COOKIE_SECURE must be 1.")
    url = app_url()
    if not url or not url.startswith("https://"):
        problems.append("DURACASH_URL must be the site's https:// address, so emailed links work.")
    # Off-site backups and crash alerts (H1): without them a lost disk loses every company, and a
    # crash or failed backup goes unseen. DURACASH_ALLOW_NO_OFFSITE=1 starts anyway, logged on
    # every start (main), for a deploy that has to come up before they are set.
    if os.environ.get("DURACASH_ALLOW_NO_OFFSITE") != "1":
        problems.extend(recovery_problems())
    return problems


def recovery_problems() -> list[str]:
    """What production lacks for recovering from a lost disk and hearing about trouble (H1)."""
    problems = []
    if not offsite.configured():
        problems.append("Off-site backups are not set up: set BACKUP_S3_ENDPOINT, BACKUP_S3_BUCKET, BACKUP_S3_REGION, "
                        "BACKUP_S3_KEY_ID and BACKUP_S3_SECRET (README.md, Settings).")
    if not offsite.settings()["recipient"]:
        problems.append("BACKUP_AGE_RECIPIENT is not set, so off-site backups can't be encrypted.")
    if not alerts.url():
        problems.append("ALERT_WEBHOOK_URL is not set (an https:// incoming webhook), so crashes and failed backups go unseen.")
    return problems


def health_details() -> dict:
    """What /healthz checks, with the details it no longer shows the public (admin.py health)."""
    writable = True
    try:
        probe = storage.DATA_DIR / f".health-{secrets.token_hex(4)}"
        storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok")
        probe.unlink()
    except OSError:
        writable = False
    try:
        free_mb = shutil.disk_usage(storage.DATA_DIR).free // (1024 * 1024)
    except OSError:
        free_mb = None
    roomy = free_mb is None or free_mb >= DISK_FREE_MIN_MB
    ok = writable and roomy
    return {
        "ok": ok,
        "storage": "ok" if ok else "not writable" if not writable else f"under {DISK_FREE_MIN_MB} MB free",
        "disk_free_mb": free_mb,
        "email": "configured" if mailer.configured() else "not set up",
        "last_backup": backup.newest_time(),
        "offsite_backup": offsite.last_upload() if offsite.configured() else "not set up",
        "alerts": "configured" if alerts.url() else "not set up",
        # Reading scans and photos (ocr.py): off, not installed (on, but tesseract or pdftoppm is missing) or ready.
        "ocr": ocr.status(),
        "ocr_queue": ocr.queue_length(),
        "env": env_name(),
    }


SECRET_PATHS = (
    (re.compile(r"(/api/inbound/(?:email|sms)/)[^/?\s]+"), r"\1[token]"),
    (re.compile(r"(/api/calendar/)[^/?\s]+?(\.ics)"), r"\1[token]\2"),
    (re.compile(r"(/api/mail-events/)[^/?\s]+"), r"\1[token]"),
    (re.compile(r"(/[pso]/[a-z0-9-]+\.)[A-Za-z0-9_-]+"), r"\1[token]"),
)


def redact(text: str) -> str:
    """Paths in the log never carry the secret parts of inbound or calendar addresses, or query strings."""
    text = str(text)
    for pattern, repl in SECRET_PATHS:
        text = pattern.sub(repl, text)
    return re.sub(r"\?[^\s\"]*", "", text)


def log_json(level: str, **fields) -> None:
    record = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "level": level, **fields}
    sys.stderr.write(json.dumps(record, default=str) + "\n")


_LIMITS: dict = {}
_LIMIT_WINDOWS: dict = {}   # key -> its window in seconds, so a key past it can go
_LIMITS_LOCK = threading.Lock()
LIMIT_KEYS = 20_000         # past this many keys, the expired ones go, then the longest idle


def trusted_proxy_hops() -> int:
    """How many proxies in front of the server add to X-Forwarded-For (R6-05): the setting
    TRUSTED_PROXY_HOPS, 1 (Render's) by default. The first request's header shape is logged (M10)."""
    try:
        return max(0, int(os.environ.get("TRUSTED_PROXY_HOPS", "1")))
    except ValueError:
        return 1


_FORWARDED_LOGGED = threading.Event()


def _note_forwarded_shape(entries: int, hops: int) -> None:
    """M10: once per start, the shape of the first X-Forwarded-For seen from a caller, so the
    founders can check TRUSTED_PROXY_HOPS against what Render really sends: how many entries it
    had, never the addresses (the log carries no network addresses). With fewer entries than
    hops, every caller would share one rate limit: that is logged as a warning."""
    if entries == 0 or _FORWARDED_LOGGED.is_set():
        return
    _FORWARDED_LOGGED.set()
    log_json("info" if entries >= hops else "warn", msg="forwarded header shape", entries=entries, trusted_proxy_hops=hops,
             note="" if entries >= hops else "fewer entries than TRUSTED_PROXY_HOPS: rate limits use the proxy's address")


def _local(ip: str) -> bool:
    """A caller on this machine: the tests, the test-contractor loader, a person trying it out."""
    return ip in {"127.0.0.1", "::1", "localhost"}


def _within_limit(key: str, count: int, seconds: int) -> bool:
    """True, and counted, when fewer than `count` events happened for `key` in the last `seconds`."""
    now = time.monotonic()
    with _LIMITS_LOCK:
        if len(_LIMITS) > LIMIT_KEYS:
            _evict_limits(now)
        _LIMIT_WINDOWS[key] = max(seconds, _LIMIT_WINDOWS.get(key, 0))
        recent = [t for t in _LIMITS.get(key, []) if now - t < seconds]
        if len(recent) >= count:
            _LIMITS[key] = recent
            return False
        _LIMITS[key] = recent + [now]
        return True


def _evict_limits(now: float) -> None:
    """Make room in the rate-limit table (under _LIMITS_LOCK) without forgetting the counts that
    still matter: clearing it all would let anyone who can make enough keys (new addresses, say)
    reset everyone's limits. Keys whose window has passed go first; if that isn't enough, those
    idle the longest, down to nine tenths of the cap."""
    longest = 24 * 3600
    for key in [k for k, times in _LIMITS.items() if not times or now - times[-1] >= _LIMIT_WINDOWS.get(k, longest)]:
        _LIMITS.pop(key, None)
        _LIMIT_WINDOWS.pop(key, None)
    extra = len(_LIMITS) - LIMIT_KEYS * 9 // 10
    if extra > 0:
        for key in sorted(_LIMITS, key=lambda k: _LIMITS[k][-1] if _LIMITS[k] else 0)[:extra]:
            _LIMITS.pop(key, None)
            _LIMIT_WINDOWS.pop(key, None)


class BadRequest(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def empty_state(company_name: str) -> dict:
    return {
        "company": {
            "name": company_name,
            "city": "",
            "crew": 0,
            "revenue_band": "",
            "books": "",
        },
        "payers": [],
        "jobs": [],
        "audit": [],
        "email_log": [],
        "schema_version": migrations.SCHEMA_VERSION,
    }


STYLE_BLOCK_RE = re.compile(rb"<style>(.*?)</style>", re.S)


def _csp(policy: str, body: bytes) -> str:
    """Allow exactly the <style> blocks this page carries, by their SHA-256."""
    hashes = sorted({"'sha256-" + base64.b64encode(hashlib.sha256(m.group(1)).digest()).decode() + "'"
                     for m in STYLE_BLOCK_RE.finditer(body)})
    return policy.replace("style-src 'self'", "style-src 'self' " + " ".join(hashes), 1) if hashes else policy


def company_store():
    """SQLite by default, the JSON files with DURACASH_STORAGE=json (store.py, P2-5)."""
    return store.open_store(COMPANIES)


def company_path(company_id: str) -> Path:
    """The JSON layout's file for a company (DURACASH_STORAGE=json)."""
    return COMPANIES / f"{company_id}.json"


def company_exists(company_id: str) -> bool:
    return company_store().exists(company_id)


def company_ids() -> list:
    return company_store().ids() if COMPANIES.exists() else []


class CompanyMissing(Exception):
    """A signed-in company whose data is gone: data was lost (a deploy without the persistent
    disk, a bad restore). The request answers 503 and nothing is saved over it (R6-06): a blank
    company served and saved back would hide the loss and overwrite whatever comes back."""

    MESSAGE = "Your company's data isn't available right now. Nothing was changed; we've been alerted."


def load_company(company_id: str) -> dict:
    state = company_store().load(company_id)
    if state is not None:
        if migrations.migrate(state):
            _write_back_migrated(company_id)
        # Who approves pay apps when nobody is named: the owners as the team has them now (Stephen, 18 Nov).
        domain.set_team_owners(state, auth.owners(company_id))
        return state
    log_json("error", msg="company data missing", company=company_id, folder=str(COMPANIES))
    alerts.notify(f"company-missing:{company_id}", f"company data missing for {company_id}; requests answer 503 until it is restored")
    raise CompanyMissing(company_id)


def storage_cap(company_id: str) -> int:
    """The company's file storage cap (H5): more once it subscribes (importer.storage_cap_bytes)."""
    try:
        state = company_store().load(company_id)
    except Exception:
        state = None
    return importer.storage_cap_bytes(state)


importer.CAP_FOR = storage_cap

UPLOADS_PER_HOUR_USER = 120     # files one person can upload an hour (H5)
UPLOADS_PER_HOUR_COMPANY = 400  # and a whole company


def uploads_per_hour() -> tuple:
    """(per person, per company), from DURACASH_UPLOADS_PER_HOUR_USER / _COMPANY."""
    def num(name: str, default: int) -> int:
        try:
            return max(1, int(os.environ.get(name) or default))
        except ValueError:
            return default
    return num("DURACASH_UPLOADS_PER_HOUR_USER", UPLOADS_PER_HOUR_USER), num("DURACASH_UPLOADS_PER_HOUR_COMPANY", UPLOADS_PER_HOUR_COMPANY)


def _write_back_migrated(company_id: str) -> None:
    """A file from older code is saved in the current shape the first time it is read (R6-08),
    so the disk never waits on the company's next change. Read again under the lock and migrated
    afresh, so a change saved since the first read is kept."""
    with company_lock(company_id):
        fresh = company_store().load(company_id)
        if fresh is not None and company_id not in deleted_companies() and migrations.migrate(fresh):
            company_store().save(company_id, fresh)
            log_json("info", msg="company file brought up to date", company=company_id, schema=migrations.SCHEMA_VERSION)


def _deleted_path() -> Path:
    return storage.DATA_DIR / "deleted_companies.json"


def deleted_companies() -> set:
    try:
        return set(json.loads(_deleted_path().read_text()))
    except (OSError, ValueError):
        return set()


def send_system_email(to: str, subject: str, body: str, company_id: str = "", rid: str = "",
                      shared_limit: bool = True) -> str:
    """An email from Duracash itself (reset, verification, invite, monthly summary). Returns "sent"
    or the reason it wasn't. With a company_id it counts against that company's daily limit like
    any other email; a reset link, which anyone can ask for, is sent without one.
    shared_limit=False: a sign-in or password-change code, held to its own limit per person
    (auth.issue_code) instead, so a flood of reset requests can't stop people signing in (A1)."""
    if not mailer.configured():
        return "email delivery is not set up on this server"
    if not mailer.allowed(to):
        log_json("info", msg="system email held: not on the allow-list", rid=rid, company=company_id)
        return mailer.NOT_ALLOWED
    # However many companies or reset requests there are, the server sends at most 300 of
    # these an hour, so a flood of sign-ups or reset requests can't burn the mail account (R6-05).
    if shared_limit and not _within_limit("system-email", 300, 3600):
        log_json("warn", msg="system email held: hourly limit", rid=rid)
        return "the server's hourly email limit is reached; try again in an hour"
    cfg = mailer.settings()
    if company_id and mailer.sent_in_last_day(company_id) >= cfg["daily_limit"]:
        return f"the daily limit of {cfg['daily_limit']} emails is reached; try tomorrow"
    try:
        msg, _ = mailer.build_message({"to": to, "subject": subject, "body": body}, "", "", [], cfg, sender_name="Duracash")
        error = mailer.send([msg], cfg)[0]
    except Exception as exc:
        error = f"{exc.__class__.__name__}: {exc}"
    if error:
        log_json("warn", msg="system email failed", reason=str(error)[:200], rid=rid)
    elif company_id:
        mailer.record_sent(company_id, 1)
    return "sent" if not error else str(error)


def inbound_address(company_id: str) -> str:
    """The company's inbound email address, when INBOUND_EMAIL_ADDRESS_TEMPLATE is set; else ""."""
    template = os.environ.get("INBOUND_EMAIL_ADDRESS_TEMPLATE", "")
    if "{token}" not in template:
        return ""
    return template.replace("{token}", importer.company_tokens(company_id)["email"])


def delete_company_data(company_id: str) -> int:
    """Remove a company: its users and sessions, company file (and the copy of an imported JSON
    file), reset snapshots, uploads, inbound and calendar addresses, helper and mail records, its
    QuickBooks and DocuSign connections and its Stripe billing record. Backups that hold it expire on their own
    (BACKUP_KEEP_DAYS, backup.purge).
    Used by the owner's Delete the company and by admin.py for a deletion request. Returns how
    many users were removed."""
    removed = auth.delete_company_users(company_id)  # every session of the company ends here
    with company_lock(company_id):
        try:
            customer = str((company_store().load(company_id).get("company", {}).get("billing") or {}).get("customer_id") or "")
        except Exception:  # no company file, or one that doesn't read: nothing to tell Stripe
            customer = ""
        with _DELETED_LOCK:
            gone = sorted(deleted_companies() | {company_id})
            storage.write_json(_deleted_path(), gone)
        company_store().delete(company_id)
        # Reset snapshots, and the copy of its JSON-layout file the SQLite store moved aside on import.
        for path in [*(COMPANIES / "snapshots").glob(f"{company_id}-*.json"), *COMPANIES.glob(f"imported-json-*/{company_id}.json")]:
            try:
                path.unlink()
            except OSError:
                pass
    ocr.forget_company(company_id)   # its files waiting to be read (ocr.py), before the folder they are in
    shutil.rmtree(importer.UPLOADS / company_id, ignore_errors=True)
    importer.forget_company(company_id)
    helper.forget_company(company_id)
    mailer.forget_company(company_id)
    sms.forget_company(company_id)
    reminders.forget_company(company_id)
    qbo.forget_company(company_id)   # its QuickBooks tokens too, revoked at Intuit (H4)
    docusign.forget_company(company_id)   # its DocuSign tokens and envelopes in flight (H4)
    audit_check.reanchor(company_id, None)   # the audit check's anchor of its trail
    # Its Stripe billing record goes too (M5). A failure doesn't undo the deletion: it is alerted,
    # for a person to delete it in Stripe's dashboard.
    try:
        billing.delete_customer(customer)
    except Exception as exc:
        log_json("error", msg="Stripe billing record not deleted", company=company_id, reason=str(exc)[:200])
        alerts.notify(f"stripe-delete:{company_id}", f"{company_id} was deleted but its Stripe billing record wasn't ({exc.__class__.__name__}); delete it in Stripe's dashboard")
    return removed


def new_company_id() -> str:
    """A company id no company, user or invite has, now or before (a deleted id stays taken)."""
    while True:
        company_id = "co-" + secrets.token_hex(4)
        if not (company_exists(company_id) or company_id in deleted_companies() or auth.company_in_use(company_id)):
            return company_id


def save_company(company_id: str, state: dict) -> None:
    # A request that was already running when its company was deleted must not write it back,
    # and must not look as if it did (R6-06): it is refused like any other change that can't be made.
    if company_id in deleted_companies():
        log_json("warn", msg="write to a deleted company refused", company=company_id)
        raise domain.GateError("This company was deleted and can't be changed. Contact support if that is wrong.")
    company_store().save(company_id, state)


def activation_days(state: dict) -> int | None:
    """The business plan's activation measure: days from signup to the first paid pay app sent
    through Duracash (None until then)."""
    t = trial.status(state)
    if t.get("reason") != "paid":
        return None
    return (datetime.fromisoformat(t["ended_at"]).date() - datetime.fromisoformat(t["started_at"]).date()).days


def email_owners_question(company_id: str, asked: dict) -> list:
    """A question sent from the customer's page (R4-08) goes to the owners, with a link to the
    job; it is in the Inbox as well. Returns "address: result" lines for the log."""
    if company_id == auth.DEMO_COMPANY_ID:
        return []
    subject = f"Question on {asked['number']} — {asked['job_name']}"
    link = app_url()
    body = (f"{asked.get('from') or 'The client'} asked on the client page for {asked['number']}:\n\n{asked.get('text', '')}\n\n"
            + (f"Open the job: {link}/jobs/{asked['job_id']}\n" if link else "")
            + "It is in your Inbox too. Reply to the client by email or phone.")
    lines = [f"{to}: {send_system_email(to, subject, body, company_id)}" for to in auth.owner_emails(company_id)]
    for line in lines:
        log_json("info", msg="payer question emailed", company=company_id, result=line.split(": ", 1)[-1][:120])
    return lines


class Site:
    """What outbox.py and monthly.py need from the server (R6-08). Each is looked up when it is
    called, so a test that points COMPANIES somewhere else, or patches load_company, still applies."""

    @staticmethod
    def lock(company_id: str):
        return company_lock(company_id)

    @staticmethod
    def load(company_id: str) -> dict:
        return load_company(company_id)

    @staticmethod
    def save(company_id: str, state: dict) -> None:
        save_company(company_id, state)

    @staticmethod
    def read(company_id: str) -> dict | None:
        """The company's state, or None when its data is missing (that is alerted on its own)."""
        try:
            with company_lock(company_id):
                return load_company(company_id)
        except CompanyMissing:
            return None

    @staticmethod
    def company_ids() -> list:
        return company_ids()

    @staticmethod
    def mutate(company_id: str, fn):
        """A change from the background (the daily QuickBooks sync): fn(state) under the company's
        lock, then saved. Returns what fn returned."""
        with company_lock(company_id):
            state = load_company(company_id)
            out = fn(state)
            domain.prune_assignments(state)
            save_company(company_id, state)
        return out

    @staticmethod
    def deleted() -> set:
        return deleted_companies()

    @staticmethod
    def inbound(company_id: str) -> str:
        return inbound_address(company_id)

    @staticmethod
    def send(to: str, subject: str, body: str, company_id: str = "") -> str:
        return send_system_email(to, subject, body, company_id)

    @staticmethod
    def app_url() -> str | None:
        return app_url()

    @staticmethod
    def log(level: str, **fields) -> None:
        log_json(level, **fields)


SITE = Site()


def demo_state() -> dict:
    """A fresh demo company: Redbud Electric (demo_seed, Stephen, 10 Nov, decision 11) with its
    files written to the demo's uploads, or with DURACASH_DEMO_SEED=hartline the Hartline
    Remodeling data the tests and the browser suite are written against."""
    if demo_seed.legacy():
        return seed_state()
    state, files = demo_seed.build(link_base=app_url() or "", company_id=auth.DEMO_COMPANY_ID)
    demo_seed.write_files(auth.DEMO_COMPANY_ID, files, state.get("files", []))
    return state


def ensure_demo() -> None:
    if not auth.user_by_email(auth.DEMO_EMAIL):
        auth.create_user(
            auth.DEMO_EMAIL,
            auth.DEMO_PASSWORD,
            demo_seed.OLD_OWNER_NAME if demo_seed.legacy() else demo_seed.OWNER_NAME,
            auth.DEMO_COMPANY_ID,
            enforce_policy=False,
        )
    if not company_exists(auth.DEMO_COMPANY_ID):
        save_company(auth.DEMO_COMPANY_ID, demo_state())
    elif not demo_seed.legacy():
        # A demo made from an older seed (Hartline Remodeling, before decision 11) is made again
        # once; after that it keeps what people do in it until someone resets it.
        with company_lock(auth.DEMO_COMPANY_ID):
            current = (company_store().load(auth.DEMO_COMPANY_ID) or {}).get("company", {}).get("demo_seed")
            if current != demo_seed.SEED_VERSION:
                save_company(auth.DEMO_COMPANY_ID, demo_state())
                log_json("info", msg="demo company made again from the new seed", seed=demo_seed.SEED_VERSION, was=current or "hartline")


def _text(body: dict, key: str, default: str = "", limit: int = MAX_TEXT_CHARS) -> str:
    value = body.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str):
        raise BadRequest(f"{key.replace('_', ' ').capitalize()} must be text.")
    if len(value) > limit:
        raise BadRequest(f"{key.replace('_', ' ').capitalize()} is too long (limit {limit:,} characters).")
    return value


def _filled(body: dict, key: str, message: str) -> str:
    """A text field the action can't do without: blank is refused under that field."""
    value = _text(body, key).strip()
    if not value:
        raise domain.GateError(message, fields={key: message})
    return value


def _list(body: dict, key: str) -> list | None:
    """A list from the request body, or None when absent; anything else was not sent by the app."""
    value = body.get(key)
    if value is not None and not isinstance(value, list):
        raise BadRequest(NOT_UNDERSTOOD)
    return value


def _number(body: dict, key: str, label: str, default: int | None = None) -> int:
    """A whole number from the request body; a bad one is refused under its field (409)."""
    return domain.parse_int(body.get(key, default), label, key, default)


# What a 400 says: the request's own wording (a Python exception's text) stays in the log.
NOT_UNDERSTOOD = "Something in the form was not understood. Check the fields and try again."


def _gate(exc: "domain.GateError") -> dict:
    """The 409 reply for a business refusal: the message, what stands in the way, the
    fields to fix, each under its request key, and a link to the page that fixes it."""
    out = {"error": str(exc), "blockers": exc.blockers}
    if exc.fields:
        out["fields"] = exc.fields
    out.update(getattr(exc, "extra", None) or {})
    if getattr(exc, "action", None):
        out["action"] = exc.action
    return out


HEADER_SECONDS = 20   # the request line and headers must all arrive within this long (M8)
_BUSY_BODY = b'{"error": "The server is busy. Try again in a few seconds."}'
BUSY_RESPONSE = (b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nRetry-After: 5\r\n"
                 b"Connection: close\r\nContent-Length: " + str(len(_BUSY_BODY)).encode() + b"\r\n\r\n" + _BUSY_BODY)


def max_connections() -> int:
    """How many connections are served at once (DURACASH_MAX_CONNECTIONS, default 200, M8).
    Each one is a thread; one more is answered 503 straight away and closed."""
    try:
        return max(4, int(os.environ.get("DURACASH_MAX_CONNECTIONS") or 200))
    except ValueError:
        return 200


class _HeaderDeadlines:
    """One watcher thread for every connection still sending its request line and headers: one
    that hasn't finished HEADER_SECONDS after it began is shut, so a client trickling a header a
    byte at a time can't hold a thread for long (the socket timeout alone is per read)."""

    def __init__(self) -> None:
        self._due: dict = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def arm(self, conn, seconds: float) -> None:
        with self._lock:
            self._due[conn] = time.monotonic() + seconds
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._watch, name="header-deadlines", daemon=True)
                self._thread.start()

    def disarm(self, conn) -> None:
        with self._lock:
            self._due.pop(conn, None)

    def _watch(self) -> None:
        import socket
        while True:
            time.sleep(0.25)
            now = time.monotonic()
            with self._lock:
                late = [c for c, due in self._due.items() if due <= now]
                for c in late:
                    self._due.pop(c, None)
            for c in late:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


_HEADER_DEADLINES = _HeaderDeadlines()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._busy = 0
        self._busy_cond = threading.Condition()
        self._slots = threading.BoundedSemaphore(max_connections())

    def busy(self, delta: int) -> None:
        """Count the requests being answered (not idle kept-alive connections), for drain()."""
        with self._busy_cond:
            self._busy += delta
            self._busy_cond.notify_all()

    def drain(self, seconds: float) -> int:
        """After shutdown(): wait up to `seconds` for the requests being answered. Returns how many were left."""
        deadline = time.monotonic() + seconds
        with self._busy_cond:
            while self._busy > 0 and time.monotonic() < deadline:
                self._busy_cond.wait(max(0.0, deadline - time.monotonic()))
            return self._busy

    def process_request(self, request, client_address) -> None:
        # At most max_connections() at once (M8); past that, a short 503 rather than one more thread.
        if not self._slots.acquire(blocking=False):
            try:
                request.settimeout(2)
                request.sendall(BUSY_RESPONSE)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "Duracash"
    sys_version = ""
    # A client that stops sending or reading is dropped after this many seconds.
    timeout = 30

    # One JSON line per request goes to stderr (Render shows it in the service log): method,
    # path with secrets removed, status, milliseconds and a request id. Never headers or cookies.
    _rid = ""
    _t0 = 0.0
    # The save being made under a one-time id (once.py), and what its handler adds to the answer.
    _saving: dict | None = None

    def handle_one_request(self) -> None:
        _HEADER_DEADLINES.arm(self.connection, HEADER_SECONDS)
        try:
            super().handle_one_request()
        finally:
            _HEADER_DEADLINES.disarm(self.connection)

    def parse_request(self) -> bool:
        ok = super().parse_request()   # reads the headers
        _HEADER_DEADLINES.disarm(self.connection)
        return ok

    def log_request(self, code="-", size="-") -> None:
        log_json(
            "info",
            method=getattr(self, "command", ""),
            path=redact(urlparse(getattr(self, "path", "")).path),
            status=int(code) if str(code).isdigit() else str(code),
            ms=round((time.monotonic() - self._t0) * 1000) if self._t0 else None,
            rid=self._rid,
        )

    def log_error(self, format: str, *args) -> None:
        log_json("warn", msg=redact(format % args), rid=self._rid)

    def _crash(self) -> None:
        path = redact(urlparse(self.path).path)
        log_json("error", rid=self._rid, path=path, trace=traceback.format_exc())
        kind = sys.exc_info()[0].__name__ if sys.exc_info()[0] else "Error"
        # Ids in paths (job-1a2b) would make every crash look new; group by the path's shape.
        shape = re.sub(r"/[a-z]+-[0-9a-f]{4,}", "/{id}", path)
        alerts.notify(f"crash:{shape}:{kind}", f"server error {kind} on {self.command} {shape}, request id {self._rid}")
        self._json(500, {"error": "Something went wrong on our side. It has been logged.", "request_id": self._rid})

    def _send(self, code: int, body: bytes, content_type: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            # PDFs go without the page policy (it stops browsers' PDF viewers), and a response
            # that sets its own policy (an uploaded file's sandbox) keeps only that one.
            if k == "Content-Security-Policy" and (content_type == "application/pdf" or k in (headers or {})):
                continue
            if k == "Content-Security-Policy" and content_type.startswith("text/html"):
                v = _csp(v, body)
            self.send_header(k, v)
        if os.environ.get("COOKIE_SECURE") == "1":
            # The site is served over https only: browsers must never try http for a year (R6-05).
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if self._rid:
            self.send_header("X-Request-Id", self._rid)
        if self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            for one in (v if isinstance(v, list) else [v]):   # two Set-Cookie headers (S7)
                self.send_header(k, one)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, code: int, payload: dict, headers: dict | None = None) -> None:
        self._send(code, json.dumps(payload).encode(), "application/json", headers)

    def _read_json(self) -> dict:
        self._require_json()
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError:
            raise BadRequest("Content-Length must be a number.")
        if length < 0:
            raise BadRequest("Content-Length must be a number.")
        if length > MAX_BODY_BYTES:
            self._drain(length)
            raise BadRequest(f"That is too large to send: the limit is {MAX_BODY_BYTES // 1_000_000} MB. Save an Excel file as CSV and try again.", 413)
        if not length:
            return {}
        raw = self._read_body(length)
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError, RecursionError):  # nested too deep, or a number too long to read (L4)
            raise BadRequest("Request body must be valid JSON.")
        if not isinstance(body, dict):
            raise BadRequest("Request body must be a JSON object.")
        return body

    def _read_raw(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            raise BadRequest("Content-Length must be a number.")
        if length < 0:
            raise BadRequest("Content-Length must be a number.")
        if length > limit:
            self._drain(length)
            raise BadRequest(f"Upload is larger than {limit // (1024 * 1024)} MB.", 413)
        return self._read_body(length) if length else b""

    def _drain(self, length: int) -> None:
        """Take in a body refused for its size, up to DRAIN_BYTES and within BODY_SECONDS in total
        (as _read_body: read1 and the socket timeout, since a plain read waits for all it asked for),
        so the answer reaches a browser still sending rather than a broken connection. Then the
        connection closes."""
        self.close_connection = True
        left = min(length, DRAIN_BYTES)
        deadline = time.monotonic() + BODY_SECONDS
        try:
            while left > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self.connection.settimeout(min(self.timeout, remaining))
                chunk = self.rfile.read1(min(left, 65536))
                if not chunk:
                    return
                left -= len(chunk)
        except OSError:   # a timeout is one
            pass
        finally:
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass

    def _read_body(self, length: int) -> bytes:
        """Read exactly `length` bytes within BODY_SECONDS in total. The socket timeout alone is per read,
        so a client sending one byte every few seconds could otherwise hold a request open for hours."""
        deadline = time.monotonic() + BODY_SECONDS
        chunks, left = [], length
        try:
            while left > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BadRequest("The request took too long to arrive.", 408)
                self.connection.settimeout(min(self.timeout, remaining))
                chunk = self.rfile.read1(min(left, 65536))
                if not chunk:
                    raise BadRequest("The request body ended early.")
                chunks.append(chunk)
                left -= len(chunk)
        except (TimeoutError, OSError):
            raise BadRequest("The request took too long to arrive.", 408)
        finally:
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        return b"".join(chunks)

    def _base_url(self) -> str:
        """The site's address for addresses shown in Settings and the Twilio signature check:
        DURACASH_URL when set (R6-07), since Host and X-Forwarded-Host are whatever the caller
        sends; the request's own address only on a server without it (a laptop, a test)."""
        url = app_url()
        if url:
            return url
        proto = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() or ("https" if os.environ.get("COOKIE_SECURE") == "1" else "http")
        host = (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip() or self.headers.get("Host") or f"127.0.0.1:{PORT}"
        return f"{proto}://{host}"

    def _inbound_refused(self, token: str) -> bool:
        """Checks on an inbound webhook before its body is read (R6-07): at most 120 posts an
        hour to one address, and HTTP Basic with INBOUND_WEBHOOK_PASSWORD when that is set (put
        it in the address given to the email service: https://any:PASSWORD@host/...).
        Answers and returns True when refused."""
        if not _within_limit(f"inbound:{token}", INBOUND_PER_HOUR, 3600):
            self._json(429, {"error": "Too many messages to this address this hour. Try again later."})
            return True
        password = os.environ.get("INBOUND_WEBHOOK_PASSWORD", "")
        if password and not self._basic_password_ok(password):
            self._json(401, {"error": "Sign-in required for this address."}, {"WWW-Authenticate": 'Basic realm="Duracash inbound"'})
            return True
        return False

    def _basic_password_ok(self, password: str) -> bool:
        """HTTP Basic's password (any user name) matches, compared in constant time."""
        given = ""
        auth_header = self.headers.get("Authorization") or ""
        if auth_header[:6].lower() == "basic ":
            try:
                given = base64.b64decode(auth_header[6:].strip(), validate=True).decode("utf-8").split(":", 1)[-1]
            except (ValueError, UnicodeDecodeError):
                given = ""
        return hmac.compare_digest(given.encode(), password.encode())

    def _mutate(self, company_id: str, fn, user: dict | None = None, deliver: bool = True, end_trial: bool = True) -> tuple:
        """The one way a company's state is changed (R6-08). Under the company's lock: load, run
        fn(state), which changes it in place, see whether the first paid pay app ends the Stripe
        trial, save, take the snapshot. Then, with the lock released: ask Stripe to end the trial,
        and, with deliver and the signed-in user, send the emails the change approved. A refusal
        becomes its answer (409, 403, 404, or 400 for a body that wasn't understood).
        Returns (status, reply); the caller writes it."""
        try:
            with company_lock(company_id):
                state = load_company(company_id)
                waiting = {e.get("id") for e in state.get("email_log", []) if e.get("status") == "queued"}
                try:
                    fn(state)
                except domain.GateError as exc:
                    if exc.keep_changes:
                        # What the refusal found goes on the page (an item waiting for a look), so there
                        # is a way forward. Saved under this lock: nobody's change comes in between.
                        save_company(company_id, state)
                    raise
                # To Do assignments of rows that are gone, or of an earlier turn of a row, go (C5).
                domain.prune_assignments(state)
                self._keep_sent(state)
                # The first paid pay app ends the free trial (trial.py): tell Stripe, once.
                trial_sub = billing.trial_end_due(state) if end_trial and billing.configured() else None
                save_company(company_id, state)
                # A To Do row is for those whose permissions cover it (a change order to price, Round 2 decision 2).
                payload = domain.light_snapshot(state, perms=profiles.perms_of(user, state) if user else None, today=self._page_day(),
                                                user_id=user["id"] if user else None)
                # Only the emails this change queued: one another person approved (queued, not yet
                # delivered by their own request) goes out under their name, not this user's.
                # Most changes queue none: then the company isn't loaded again just to find that out.
                queued = {e.get("id") for e in state.get("email_log", []) if e.get("status") == "queued" and e.get("id") not in waiting} \
                    if deliver and user is not None else set()
        except store.ChangedElsewhere:
            log_json("warn", msg="save refused: changed by another program", company=company_id, rid=self._rid)
            return 409, {"error": store.ChangedElsewhere.MESSAGE}
        except UnknownAction:
            return 404, {"error": "Unknown action"}
        except OwnerOnly:
            return 403, {"error": NO_PERMISSION}
        except domain.GateError as exc:
            return 409, _gate(exc)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            log_json("warn", msg="request not understood", rid=self._rid, path=redact(urlparse(self.path).path),
                     error=redact(f"{type(exc).__name__}: {exc}")[:300])
            return 400, {"error": NOT_UNDERSTOOD, "request_id": self._rid}
        if trial_sub:
            threading.Thread(target=self._end_stripe_trial, args=(company_id, trial_sub), daemon=True).start()
        if queued:
            # Approved emails go out after the change is saved and the lock is released; the reply
            # is written after that too, so a slow client can't stall other companies.
            payload = outbox.deliver_queued(SITE, company_id, user, only=queued, rid=self._rid) or payload
        return 200, payload

    # ----- a save sent again (once.py) -----

    def _sent_once(self, route: "Route", m: "re.Match", user: dict, what, run) -> None:
        """Run a save that came with a one-time id, or, when this person's save with that id already
        went through, answer with what is true now and do nothing. what: the request, to tell a
        repeat from a changed form sent under the same id (that one is refused, with why). The
        session, the read-only check and the route's permission were checked before this."""
        rid = once.request_id(self.headers)
        if not rid or not (route.access == "mutate" or route.handler in SENT_ONCE):
            run()
            return
        company_id, summed = user["company_id"], once.digest(self.path, what)
        with RUNNING.one((company_id, user["id"], rid)) as mine:
            state = company_state(company_id) if mine else None
            sent = once.find(state, user["id"], rid) if mine else None
            unsent = self._unsent_email(route, m, state, sent) if sent and sent["sum"] == summed else ""
            if unsent:   # it went through, and its email failed on the way: sending it is what is asked
                run = lambda: self._retry_email(user, company_id, unsent)
            if mine and (not sent or unsent):
                self._saving = {"user": user["id"], "id": rid, "sum": summed, "reply": dict((sent or {}).get("reply") or {}),
                                "typed": route.handler == "_m_create_job" or self.path.split("?")[0].endswith("/daily-record")}
                try:
                    run()
                finally:
                    self._saving = None
                return
            if route.access == "user":   # an upload's body is still on its way
                self._drain(self._body_length())
            if not mine:
                self._json(409, {"error": once.STILL_SAVING, "still_saving": True})
            elif sent["sum"] != summed:
                # The job the first try made, so the page can go on with it (its contract file).
                made = (sent.get("reply") or {}).get("job_id") if route.handler == "_m_create_job" else None
                self._json(409, {"error": once.FIRST_SAVED, "first_saved": True, **({"job_id": made} if made else {})})
            else:
                self._json(200, self._said_again(route, m, user, state, sent))

    def _unsent_email(self, route: "Route", m: "re.Match", state: dict, sent: dict) -> str:
        """The email a repeated Send again is about, while it is still to be sent: the one tried
        again, or the new row made for one address. "" for any other save."""
        email_id = {"_p_outbox_retry": lambda: m.group(1), "_p_outbox_resend": lambda: (sent.get("reply") or {}).get("resent_id")}.get(route.handler, str)()
        return next((e["id"] for e in state.get("email_log", []) if email_id and e.get("id") == email_id and outbox.unsent(e)), "")

    def _keep_sent(self, state: dict, **reply) -> None:
        """In _mutate, once the change went in: the save's one-time id goes in the same write.
        reply: what a repeat is told, as _add_to_reply."""
        self._add_to_reply(**reply)
        if self._saving:
            once.keep(state, self._saving["user"], self._saving["id"], self._saving["sum"], self._saving["reply"], typed=self._saving["typed"])
            self._saving = None   # one save per request

    def _add_to_reply(self, **extra) -> None:
        """What the handler will add to its answer, so a repeat is told it too. Never a link or a secret."""
        if self._saving:
            self._saving["reply"].update(extra)

    def _said_again(self, route: "Route", m: "re.Match", user: dict, state: dict, sent: dict) -> dict:
        """The answer to a repeat, in the shape of the handler's own: as things are now, as this person may see them."""
        said = {**(sent.get("reply") or {}), "repeated": True}
        if "day_page" in said:
            return said
        if route.handler.startswith(("_p_team_", "_p_profile_")):
            return {**self._team_reply(user, state), **said}
        out = {**domain.light_snapshot(state, perms=profiles.perms_of(user, state), today=self._page_day(), user_id=user["id"]), **said}
        if "_compliance_" in route.handler:
            out["compliance"] = compliance.view(state, self._viewer_today())
        elif "_client_form_" in route.handler:
            out["client_forms"] = gcforms.client_view(state, m.group(1), admin=is_helper_admin(user))
        return out

    def _body_length(self) -> int:
        try:
            return max(0, int(self.headers.get("Content-Length", "0") or "0"))
        except ValueError:
            return 0

    def _token(self, name: str = COOKIE) -> str | None:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except Exception:
            return None
        morsel = jar.get(name)
        return morsel.value if morsel else None

    def _device_cookie(self, raw: str) -> str:
        secure = "; Secure" if self._secure_cookie() else ""
        return f"{DEVICE_COOKIE}={raw}; Path=/api/auth/login; HttpOnly; SameSite=Lax; Max-Age={60 * 60 * 24 * auth.DEVICE_DAYS}{secure}"

    def _secure_cookie(self) -> bool:
        if os.environ.get("COOKIE_SECURE") == "1":
            return True
        return self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() == "https"

    def _set_cookie(self, token: str | None) -> dict:
        secure = "; Secure" if self._secure_cookie() else ""
        if token:
            value = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={60 * 60 * 24 * auth.SESSION_DAYS}{secure}"
        else:
            value = f"{COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{secure}"
        return {"Set-Cookie": value}

    def _client_ip(self) -> str:
        """The caller's address. Each proxy in front adds the address it saw to the end of
        X-Forwarded-For, so with TRUSTED_PROXY_HOPS proxies (1, Render's, by default) the caller
        is that many entries from the end; earlier entries come from the client and can be made
        up. 0 means no proxy: the socket's address, and the header is ignored."""
        hops = trusted_proxy_hops()
        forwarded = [p.strip() for p in (self.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
        _note_forwarded_shape(len(forwarded), hops)
        return forwarded[-hops] if hops and len(forwarded) >= hops else self.client_address[0]

    def _session_user(self) -> dict | None:
        user, self._signed_out_why = auth.session_check(self._token())
        if user and not demo_enabled() and user["company_id"] == auth.DEMO_COMPANY_ID:
            return None
        return user

    def _signed_out(self) -> dict:
        """The 401 for a request with no live session; an idle sign-out (G2) says so."""
        if getattr(self, "_signed_out_why", "") == "idle":
            return {"error": auth.idle_words(), "idle": True}
        return {"error": "Sign in required."}

    def _require_user(self) -> dict | None:
        user = self._session_user()
        if not user:
            self._json(401, self._signed_out())
            return None
        return user

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_POST(self) -> None:
        self._answer(self._post)

    def _answer(self, run) -> None:
        self._rid, self._t0 = secrets.token_hex(6), time.monotonic()
        busy = getattr(self.server, "busy", None)   # counted for a clean stop on SIGTERM (Server.drain)
        if busy:
            busy(1)
        if not _FORWARDED_LOGGED.is_set():
            _note_forwarded_shape(len([p for p in (self.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]), trusted_proxy_hops())
        self._expired_link = None
        try:
            run()
        except BadRequest as exc:
            self._json(exc.code, {"error": str(exc), "request_id": self._rid})
        except domain.GateError as exc:
            self._json(409, _gate(exc))
        except CompanyMissing:
            self._json(503, {"error": CompanyMissing.MESSAGE, "request_id": self._rid})
        except store.ChangedElsewhere:
            self._json(409, {"error": store.ChangedElsewhere.MESSAGE, "request_id": self._rid})
        except Exception:
            self._crash()
        finally:
            if busy:
                busy(-1)

    # ----- routing (P2-7): one table, one handler per route -----
    # Access levels: "public" (no sign-in), "user" (signed in; the handler reads its own body,
    # if any), "body" (signed in, JSON body read, session checked again after the body
    # arrives), "mutate" (as body, then the handler changes the company's state under the
    # lock; it is saved, approved emails are delivered and the snapshot returned).

    def _dispatch(self, method: str) -> None:
        path = urlparse(self.path).path
        for route in ROUTES:
            if route.method != method:
                continue
            m = route.regex.fullmatch(path)
            if m:
                self._run(route, m)
                return
        if method == "GET":
            self._get_fallback(path)
        elif path.startswith("/api/"):
            # Unknown API calls answer like before: sign in first, then "Not found".
            if self._require_user():
                self._json(404, {"error": "Not found"})
        else:
            self._send(404, NOT_FOUND_PAGE, "text/html; charset=utf-8")

    def _run(self, route: "Route", m: "re.Match") -> None:
        handler = getattr(self, route.handler)
        if route.access == "public":
            handler(m)
            return
        user = self._require_user()
        if not user:
            return
        if route.method == "POST":
            allowed = DEMO_READ_ONLY_OK if user["company_id"] == auth.DEMO_COMPANY_ID and demo_mode() == "readonly" else COMPANY_READ_ONLY_OK
            if route.handler not in allowed:
                why = read_only_reason(user["company_id"])
                if why:
                    self._json(403, {"error": why, "read_only": True})
                    return
        if route.access == "user":
            if route.perm and not has_perm(user, route.perm):
                self._json(403, {"error": NO_PERMISSION})
                return
            if route.method == "POST":
                self._sent_once(route, m, user, [self.headers.get("X-Filename", ""), self._body_length()], lambda: handler(m, user))
            else:
                handler(m, user)
            return
        body = self._read_json()
        # Check the session again now the body is here: someone removed, demoted or signed out
        # while their request was arriving must not finish it with their old rights.
        user = self._session_user()
        if not user:
            self._json(401, self._signed_out())
            return
        if route.owner and user["role"] != "owner":
            self._json(403, {"error": OWNER_ONLY.get(route.handler, NO_PERMISSION)})
            return
        if route.perm and not has_perm(user, route.perm):
            self._json(403, {"error": NO_PERMISSION})
            return
        # The audit trail names the signed-in user. Any "actor" in the body is ignored.
        ctx = Ctx(user=user, body=body, company_id=user["company_id"], actor=user.get("name") or user.get("email") or "owner")
        self._sent_once(route, m, user, body, lambda: handler(m, ctx) if route.access == "body" else self._change(route, m, ctx))

    def _change(self, route: "Route", m: "re.Match", ctx: "Ctx") -> None:
        """A "mutate" route: its handler(state, m, ctx) changes the company's state (_mutate)."""
        handler, body = getattr(self, route.handler), ctx.body
        if route.handler == "_m_job_action" and m.group(2) in DOCUMENT_ACTIONS and m.group(3):
            ctx.read_ahead = _read_ahead(ctx.company_id, m.group(1), m.group(3), _text(body, "record_id"), _text(body, "file_id"))
        elif route.handler == "_m_job_action" and m.group(2) in WAIVER_READING_ACTIONS and not m.group(3):
            ctx.read_ahead = _read_ahead_waivers(ctx.company_id, m.group(1), m.group(2))
        elif route.handler == "_m_payapp_attachments" and _text(body, "action") == "add_record":
            ctx.read_ahead = _read_ahead(ctx.company_id, m.group(1), "", _text(body, "record_id"))
        elif route.handler == "_m_qty_apply":
            try:
                ctx.read_ahead = {"sheet": _sheet_text(body)}   # an Excel file holds up nobody else while it is read
            except domain.GateError as exc:
                self._json(409, _gate(exc))
                return
        elif route.handler == "_m_field_apply":
            with company_lock(ctx.company_id):
                before = load_company(ctx.company_id)
            ctx.read_ahead = {"sheet": self._field_sheet(before, ctx), "users": auth.team(ctx.company_id)["users"]}

        def change(state: dict) -> None:
            fresh = handler(state, m, ctx)
            if fresh is not None and fresh is not state:  # a reset hands back a new company
                state.clear()
                state.update(fresh)
            # A repeat works these two out again (_said_again).
            self._add_to_reply(**{k: v for k, v in ctx.reply.items() if k not in {"compliance", "client_forms"}})

        status, payload = self._mutate(ctx.company_id, change, ctx.user)
        if status == 200 and route.handler == "_m_reset":
            # A reset starts the company's audit trail again: the daily check anchors the new one.
            audit_check.reanchor(ctx.company_id, company_state(ctx.company_id))
        # What a handler adds to its answer (the payments import's row results) rides on the snapshot.
        self._json(status, {**payload, **ctx.reply} if status == 200 and ctx.reply else payload)

    def _get(self) -> None:
        self._dispatch("GET")

    def _post(self) -> None:
        if self._cross_site_refused():
            return
        self._dispatch("POST")

    # Posted by services, not browsers, each with its own check: the email service and Twilio
    # (token and signature or password), the mail provider's events (token), Stripe (signature),
    # and the phone's share menu (Sec-Fetch-Site, _share_target).
    CROSS_SITE_OK = ("/api/inbound/", "/api/mail-events/", "/api/stripe/webhook", "/api/docusign/webhook", "/share")
    # The bodies a cross-site HTML form can send without the browser asking first (M1).
    FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data", "text/plain")

    def _cross_site_refused(self) -> bool:
        """M1: a POST from another site's page is refused, so a signed-in person's browser can't be
        made to sign in, sign out, or change anything by a page elsewhere. SameSite=Lax cookies
        already stop most of it; this checks the Origin header the browser sends with every POST
        (Sec-Fetch-Site where there is none). A request without either is not from a browser page.
        Answers and returns True when refused."""
        path = urlparse(self.path).path
        if path.startswith(self.CROSS_SITE_OK):
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            ok = origin != "null" and urlparse(origin).netloc.lower() in self._own_hosts()
        else:
            ok = (self.headers.get("Sec-Fetch-Site") or "").lower() != "cross-site"
        if not ok:
            log_json("warn", msg="cross-site post refused", path=redact(path), rid=self._rid)
            self.close_connection = True
            self._json(403, {"error": "This request came from another site, so it was refused. Open Duracash and try again."})
        return not ok

    def _own_hosts(self) -> set:
        """This site's host names as a browser addresses it: DURACASH_URL's, and the Host the
        request came to (a browser always sends the one in its address bar)."""
        hosts = {(self.headers.get("Host") or "").strip().lower()}
        forwarded = (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip().lower()
        if forwarded:
            hosts.add(forwarded)
        url = app_url()
        if url:
            hosts.add(urlparse(url).netloc.lower())
        return hosts - {""}

    def _require_json(self) -> None:
        """A JSON route refuses the body types a cross-site form can send (M1)."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype in self.FORM_TYPES:
            raise BadRequest("Send JSON (Content-Type: application/json).", 415)

    def _get_fallback(self, path: str) -> None:
        if path in {"/", "/index.html"} or (APP_PATH_RE.match(path) and path.split("/")[1] in APP_SECTIONS):
            self._send_compressible(200, index_html(), "text/html; charset=utf-8", {"Cache-Control": "no-cache"})
        elif path in STATIC_FILES:
            self._static_asset(*STATIC_FILES[path])
        elif path.startswith("/api/"):
            self._json(404, {"error": "Not found"})
        else:
            self._send(404, NOT_FOUND_PAGE, "text/html; charset=utf-8")

    # ----- GET handlers -----

    def _g_healthz(self, m) -> None:
        # For an uptime monitor: no sign-in, no secrets, 503 when data can't be written or the
        # disk is nearly full (R6-06: a full disk fails every save and every backup). Public, so
        # it says only whether all is well and where (L4); the details are for the founders, from
        # `python3 admin.py health` on the server, and in the log when the check fails.
        details = health_details()
        if not details["ok"]:
            log_json("warn", msg="health check failing", storage=details["storage"], disk_free_mb=details["disk_free_mb"], rid=self._rid)
        self._json(200 if details["ok"] else 503, {"ok": details["ok"], "env": env_name()})

    def _g_team(self, m, user) -> None:
        self._json(200, self._team_reply(user))

    def _g_admin_companies(self, m, user) -> None:
        if not is_helper_admin(user):
            self._json(403, {"error": "Only the Duracash team can see this."})
            return
        self._json(200, {"companies": self._company_overview()})

    def _g_payapp_pdf(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        pdf, name = payapp_pdf.for_invoice(state, m.group(1), m.group(2))
        if not pdf:
            self._json(404, {"error": "Pay app not found."})
            return
        self._send(200, pdf, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"'})

    def _g_payapp_csv(self, m, user) -> None:
        """The pay app in QuickBooks Online's invoice-import layout (R4-11)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        job = next((j for j in state.get("jobs", []) if j["id"] == m.group(1)), None)
        invoice = next((i for i in (job or {}).get("invoices", []) if i["id"] == m.group(2)), None)
        if not invoice:
            self._json(404, {"error": "Pay app not found."})
            return
        try:
            body = qbo.invoice_csv(state, job, invoice)
        except domain.GateError as exc:
            self._json(409, _gate(exc))
            return
        name = re.sub(r"[^A-Za-z0-9._-]", "-", invoice["number"]) + "-quickbooks.csv"
        self._send(200, body.encode("utf-8"), "text/csv; charset=utf-8", {"Content-Disposition": f'attachment; filename="{name}"'})

    def _g_payapp_figures(self, m, user) -> None:
        """The figures to type into a client's portal, as the PDF prints them (domain.payapp_sheet)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        job = next((j for j in state.get("jobs", []) if j["id"] == m.group(1)), None)
        invoice = next((i for i in (job or {}).get("invoices", []) if i["id"] == m.group(2)), None)
        if not invoice:
            self._json(404, {"error": "Pay app not found."})
            return
        self._json(200, domain.payapp_sheet(job, invoice))

    def _g_payapp_page(self, m, user) -> None:
        self._link_page(user, m.group(1), m.group(2), "invoices", "payer_token", "p")

    def _g_co_page(self, m, user) -> None:
        self._link_page(user, m.group(1), m.group(2), "change_orders", "sign_token", "s")

    def _link_page(self, user: dict, job_id: str, item_id: str, key: str, secret: str, prefix: str) -> None:
        """Open a pay app's customer page or a change order's signing page. Their secret
        addresses are never in what the app loads (R6-05); this sends a signed-in person on."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
        item = next((i for i in (job or {}).get(key, []) if i["id"] == item_id), None)
        if not item or not item.get(secret):
            self._json(404, {"error": "There is no page for that yet. It is made when the email goes out."})
            return
        if prefix == "p" and not has_perm(user, "sensitive_docs", state) \
                and set(payer_page.file_ids(state, job, item)) & profiles.sensitive_file_ids(state):
            # The client's page serves the files sent with it, a signed waiver or payroll among them (H2).
            self._json(403, {"error": SENSITIVE_WORDS})
            return
        self._send(303, b"", "text/plain", {"Location": f"/{prefix}/{user['company_id']}.{item[secret]}"})

    def _g_me(self, m) -> None:
        user = self._session_user()
        if not user:
            self._json(401, {"error": "Not signed in.", "data_notice": data_notice(),
                             **({"idle": True, "message": auth.idle_words()} if self._signed_out_why == "idle" else {})})
            return
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, {"user": self._me_user(user, state), "company": state.get("company", {}), "helper_admin": is_helper_admin(user),
                         "mail_ready": bool(mailer.configured() and app_url()),
                         # New job record offers "Read a photo of the page" (day_pages.py).
                         "reads_photos": day_pages.available(user["company_id"]),
                         "idle_minutes": auth.idle_minutes(),
                         # Codes by email (S2's password change, S7's sign-in): the server sends mail.
                         "codes_by_email": mailer.configured(),
                         "read_only": read_only_reason(user["company_id"], state),
                         "billing": billing.standing(state),
                         # Shared to the app from this browser before signing in (R6-10).
                         "held_share": importer.held_count(self._held_key())})

    def _g_demo_available(self, m) -> None:
        self._json(200, {"available": demo_user() is not None})

    def _g_helper_review(self, m, user) -> None:
        if not is_helper_admin(user):
            self._json(403, {"error": "Only the Duracash team can review helper questions."})
            return
        self._json(200, helper.review())

    def _g_state(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, domain.light_snapshot(state, perms=profiles.perms_of(user, state), today=self._page_day(), user_id=user["id"]))

    def _page_day(self) -> str:
        """The day the page says it is where the person is (static/js/app-core.js sends it with
        /api/state and every change), YYYY-MM-DD; light_snapshot keeps it only within a day of UTC's."""
        value = str(self.headers.get("X-Duracash-Today") or "").strip()
        return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else ""

    def _viewer_today(self) -> date:
        """Today where the person is (_page_day), else UTC's; ?today= for a download link, which
        can't send the header."""
        asked = self._page_day() or (parse_qs(urlparse(self.path).query).get("today") or [""])[0]
        return date.fromisoformat(domain.local_today(asked))

    def _paging(self, default_limit: int = 50) -> tuple:
        q = parse_qs(urlparse(self.path).query)
        try:
            offset = max(0, int((q.get("offset") or ["0"])[0]))
            limit = min(200, max(1, int((q.get("limit") or [str(default_limit)])[0])))
        except ValueError:
            raise BadRequest("Offset and limit must be whole numbers.")
        return offset, limit, q

    def _g_jobs(self, m, user) -> None:
        offset, limit, q = self._paging()
        status = (q.get("status") or ["all"])[0]
        if status not in {"open", "closed", "all"}:
            raise BadRequest("Status must be open, closed or all.")
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            page = domain.jobs_page(state, status, offset, limit, (q.get("q") or [""])[0][:100])
            if not has_perm(user, "sensitive_docs", state):
                page = profiles.hide_sensitive_text(page, state)   # as one job's page does (H2)
        self._json(200, page)  # written after the lock is let go: a slow client can't stall the company

    def _g_job(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            job = next((j for j in state["jobs"] if j["id"] == m.group(1)), None)
            if not job:
                self._json(404, {"error": "Job not found."})
                return
            view = domain.job_view(state, job, self._viewer_today())
            if not has_perm(user, "sensitive_docs", state):
                view = profiles.hide_sensitive_text(view, state)   # payroll's text too (H2)
        self._json(200, {"job": view})

    def _g_final_preview(self, m, user) -> None:
        """What Final Pay App would draft, for its confirm box. Changes nothing."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            try:
                preview = domain.final_pay_app_preview(state, m.group(1))
            except domain.GateError as err:
                self._json(409, {"error": str(err)})
                return
        self._json(200, preview)

    def _g_waiver_forms(self, m, user) -> None:
        """The lien waiver forms each state sets (M22), for the waiver page's state picker, and
        which states' filled-in form is switched on (decision 1)."""
        self._json(200, waiver_form.forms_for_page())

    def _g_waiver_form_pdf(self, m, user) -> None:
        """A state's statutory waiver filled in for a job (Stephen, 10 Nov, decision 1), for the
        pay app or retainage release named by ?for=, interim or final. Only ids go in the address. Not found while DURACASH_WAIVER_FORMS doesn't name the job's state."""
        query = parse_qs(urlparse(self.path).query)
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        job = next((j for j in state.get("jobs", []) if j["id"] == m.group(1)), None)
        if not job or domain.job_state(job) not in waiver_form.states_on():
            self._json(404, {"error": "No state form is set up for this job's state."})
            return
        pdf, name, refused = waiver_form.for_waiver(state, job["id"], (query.get("for") or [""])[0], m.group(2))
        if refused:
            self._json(409, {"error": refused})
            return
        self._send(200, pdf, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"'})

    def _g_payer_jobs(self, m, user) -> None:
        """Every job of one client, finished ones too, for its Client playbook card (S10)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            if not any(p["id"] == m.group(1) for p in state.get("payers", [])):
                self._json(404, {"error": "Client not found."})
                return
            jobs = domain.payer_jobs(state, m.group(1))
        self._json(200, {"jobs": jobs})

    def _g_job_archive(self, m, user) -> None:
        """The job file (J9): its record files, pay app PDFs and a summary, in one zip. It holds the
        payroll and waivers too, so it takes "See payroll and sensitive documents" (H2, the route's perm)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        job = next((j for j in state.get("jobs", []) if j["id"] == m.group(1)), None)
        if not job:
            self._json(404, {"error": "Job not found."})
            return
        data, name = job_archive.build(state, job, lambda meta: importer.file_path(user["company_id"], meta))
        self._send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})

    def _p_contract_read(self, m, user) -> None:
        """Read a contract (G4, S12): a .docx, a text PDF, a .txt, or pasted text sent as a .txt,
        as the raw body with its name in X-Filename. Nothing is saved: the answer is what the
        form fills in for the person to check."""
        name = unquote(self.headers.get("X-Filename", "") or "contract.txt")[:200]
        data = self._read_raw(importer.MAX_FILE_BYTES)
        user = self._session_user()  # still signed in now the file has arrived?
        if not user:
            self._json(401, {"error": "Sign in required."})
            return
        company_id = user["company_id"]
        with company_lock(company_id):
            state = load_company(company_id)
        company = state.get("company", {})
        # A scan has no text of its own: what the background reader stored for the same file, kept
        # on one of this company's records, is used instead (ocr.py). Nothing is stored here. Only
        # from a file this person may open: a contract, payroll or waiver's text takes "See payroll
        # and sensitive documents" (H2), as the file itself does.
        files = state.get("files", [])
        if not has_perm(user, "sensitive_docs", state):
            hidden = profiles.sensitive_file_ids(state)
            files = [f for f in files if f.get("id") not in hidden]
        stored_text = (lambda: ocr.text_for_bytes(company_id, files, hashlib.sha256(data).hexdigest())) if ocr.enabled() else None
        self._json(200, contract_import.read(name, data, company_name=company.get("name", ""), ocr_text=stored_text))

    def _g_log_page(self, m, user) -> None:
        offset, limit, q = self._paging()
        key = "email_log" if m.group(1) == "outbox" else "audit"
        # The whole company's activity log (team, billing and data changes too) is with the export (L1);
        # a job's own history stays open to everyone on its page (/api/timeline).
        if key == "audit" and not has_perm(user, "data"):
            self._json(403, {"error": NO_PERMISSION})
            return
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            rows = state.get(key, [])
            if key == "audit" and not has_perm(user, "sensitive_docs", state):
                rows = profiles.readable_audit(state)   # without what payroll's note said (H2)
            if key == "audit" and (q.get("who") or [""])[0] == "people":
                rows = [r for r in rows if r.get("actor") != domain.APP_ACTOR]   # without the app's own entries (round 1, item 14)
            page = domain.page(rows, offset, limit, (q.get("job") or [""])[0])
            if key == "email_log":
                domain.mark_moot(state, page["entries"])
                if not has_perm(user, "sensitive_docs", state):
                    page = profiles.hide_sensitive_text(page, state)   # the client pages' addresses (H2)
        self._json(200, page)

    # ----- Communications and Import/Export (the comms-data stream) -----

    def _g_inbox_page(self, m, user) -> None:
        """Everything that came into the Inbox (C1), filtered and sorted on the server."""
        offset, limit, q = self._paging()
        one = lambda name: (q.get(name) or [""])[0]
        source, status, sort = one("source"), one("status"), one("sort") or "newest"
        if source and source not in domain.SOURCE_LABELS:
            raise BadRequest("Source must be one of " + ", ".join(domain.SOURCE_LABELS) + ".")
        if status and status not in domain.INBOX_STATUSES:
            raise BadRequest("Status must be one of " + ", ".join(domain.INBOX_STATUSES) + ".")
        if sort not in domain.INBOX_SORTS:
            raise BadRequest("Sort must be one of " + ", ".join(domain.INBOX_SORTS) + ".")
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            page = domain.inbox_page(state, offset, limit, source, status, one("job"), sort)
            if not has_perm(user, "sensitive_docs", state):
                page = profiles.hide_sensitive_text(page, state)   # payroll's text too (H2)
        self._json(200, page)

    def _g_sent_payapps(self, m, user) -> None:
        """The Export page's sent pay apps, closed jobs' too (I1)."""
        offset, limit, q = self._paging()
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
            page = domain.sent_payapps_page(state, offset, limit, (q.get("job") or [""])[0])
        self._json(200, page)

    # ----- Billing with Stripe (billing.py) -----

    def _end_stripe_trial(self, company_id: str, subscription_id: str) -> None:
        try:
            billing.end_trial(subscription_id)
        except billing.BillingError as exc:
            # Unmark it so the company's next change asks Stripe again, up to TRIAL_END_TRIES (R6-06).
            tries = []
            self._mutate(company_id, lambda st: tries.append(billing.trial_end_failed(st)), end_trial=False)
            final = bool(tries) and tries[0] >= billing.TRIAL_END_TRIES
            log_json("warn", msg="ending the Stripe trial failed", reason=str(exc)[:200], tries=tries[0] if tries else None)
            alerts.notify("billing:trial-end", f"Couldn't end a Stripe trial ({subscription_id}): {exc}. "
                          + ("Gave up after that many tries; end it in Stripe by hand." if final else "It is tried again on the company's next change."))

    def _g_billing(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, {**billing.standing(state), "trial": trial.status(state)})

    def _p_billing_checkout(self, m, ctx: "Ctx") -> None:
        if ctx.company_id == auth.DEMO_COMPANY_ID or not app_url():
            if ctx.company_id != auth.DEMO_COMPANY_ID:
                log_json("warn", msg="Subscribe needs DURACASH_URL set on the server; Stripe sends people back to it",
                         company=ctx.company_id)
            self._json(409, {"error": "The demo account can't subscribe." if ctx.company_id == auth.DEMO_COMPANY_ID
                             else "Subscribing isn't available on this server yet. Contact Duracash support."})
            return
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        try:
            self._json(200, {"url": billing.checkout_url(state, ctx.company_id, ctx.user.get("email", ""), app_url())})
        except billing.BillingError as exc:
            self._json(409, {"error": str(exc)})

    def _p_billing_portal(self, m, ctx: "Ctx") -> None:
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        try:
            self._json(200, {"url": billing.portal_url(state, app_url() or "")})
        except billing.BillingError as exc:
            self._json(409, {"error": str(exc)})

    def _p_stripe_webhook(self, m) -> None:
        payload = self._read_raw(MAX_BODY_BYTES)
        try:
            event = billing.verify(payload, self.headers.get("Stripe-Signature", ""))
        except billing.BillingError as exc:
            log_json("warn", msg="stripe webhook refused", reason=str(exc), rid=self._rid)
            self._json(400, {"error": str(exc)})
            return
        company_id, customer = billing.company_hint(event)
        known = company_ids()
        if company_id not in known:
            company_id = ""
            for cid in known:
                with company_lock(cid):
                    if customer and (load_company(cid).get("company", {}).get("billing") or {}).get("customer_id") == customer:
                        company_id = cid
                        break
        if not company_id:
            # Answer 200 anyway: Stripe would retry an error for days, and nothing here can use it.
            log_json("info", msg="stripe event for no known company", type=event.get("type"), rid=self._rid)
            self._json(200, {"received": True})
            return

        def apply(st: dict) -> None:
            line = billing.apply(st, event)
            if line:
                domain.audit(st, "", "billing", line, "Stripe")

        self._mutate(company_id, apply)
        self._json(200, {"received": True})

    # ----- QuickBooks Online: the connection and reading payments (qbo.py) -----

    def _qbo_redirect_uri(self) -> str:
        return f"{app_url() or ''}/api/qbo/callback"

    def _g_qbo_status(self, m, user) -> None:
        self._json(200, qbo.status(user["company_id"]))

    def _g_qbo_callback(self, m) -> None:
        q = parse_qs(urlparse(self.path).query)
        arg = lambda k: (q.get(k) or [""])[0][:200]
        try:
            if arg("error"):
                raise qbo.QboError("QuickBooks wasn't connected." + (" You cancelled it." if arg("error") == "access_denied" else ""))
            # Only the signed-in owner who pressed Connect can finish it (no linking someone else's books).
            user = self._session_user()
            company_id = qbo.finish(arg("state"), arg("code"), arg("realmId"), self._qbo_redirect_uri(), user["id"] if user else "")
        except qbo.QboError as exc:
            page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                    f'<title>QuickBooks - Duracash</title></head><body><main><h1>QuickBooks</h1><p>{html_escape(str(exc))}</p>'
                    f'<p><a href="/money/payments">Back to Payments</a></p></main></body></html>')
            self._send(400, page.encode("utf-8"), "text/html; charset=utf-8")
            return
        self._mutate(company_id, lambda st: domain.audit(st, "", "qbo_connected", "QuickBooks was connected.", "QuickBooks"))
        self._send(303, b"", "text/plain", {"Location": "/money/payments"})

    def _g_qbo_reconcile(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        try:
            invoices = qbo.query(user["company_id"], "Invoice")
        except qbo.QboError as exc:
            self._json(409, {"error": str(exc)})
            return
        self._json(200, {"rows": qbo.reconcile(state, invoices), "invoices": len(invoices)})

    def _p_qbo_connect(self, m, ctx: "Ctx") -> None:
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "The demo account can't connect QuickBooks. Use the sample import on a job instead."})
            return
        try:
            if qbo.configured() and not qbo.redirect_ok(self._qbo_redirect_uri()):
                log_json("warn", msg="Connect QuickBooks needs DURACASH_URL set to the site's https address", company=ctx.company_id)
            self._json(200, {"url": qbo.authorize_url(ctx.company_id, ctx.actor, self._qbo_redirect_uri(), ctx.user["id"])})
        except qbo.QboError as exc:
            self._json(409, {"error": str(exc)})

    def _p_qbo_disconnect(self, m, ctx: "Ctx") -> None:
        qbo.disconnect(ctx.company_id)
        self._mutate(ctx.company_id, lambda st: domain.audit(st, "", "qbo_disconnected", f"{ctx.actor} disconnected QuickBooks.", ctx.actor))
        self._json(200, qbo.status(ctx.company_id))

    def _p_qbo_payments(self, m, ctx: "Ctx") -> None:
        days = _number(ctx.body, "days", "the number of days", 1) if "days" in ctx.body else 90
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        try:
            self._json(200, qbo.read_payments(ctx.company_id, state, days))
        except qbo.QboError as exc:
            self._json(409, {"error": str(exc)})

    # ----- QuickBooks Online, writing and syncing (qbo_sync.py) -----

    def _qbo_error(self, exc: Exception) -> None:
        code = getattr(exc, "code", "")
        self._json(409, {"error": str(exc), **({"qbo_code": code} if code else {})})

    def _g_qbo_items(self, m, user) -> None:
        state = company_state(user["company_id"])
        try:
            self._json(200, {"items": qbo_sync.items(user["company_id"]), "mapping": qbo_sync.mapping(state)})
        except qbo.QboError as exc:
            self._qbo_error(exc)

    def _g_qbo_customers(self, m, user) -> None:
        state = company_state(user["company_id"])
        try:
            rows = qbo_sync.customers(user["company_id"])
        except qbo.QboError as exc:
            self._qbo_error(exc)
            return
        self._json(200, {"customers": rows, "suggest": qbo_sync.suggest_links(state, rows)})

    def _qbo_may_map(self, ctx: "Ctx") -> bool:
        # Choosing items and linking clients changes what goes into the books: connections
        # (the route's "company") and the company's financials both.
        if has_perm(ctx.user, "financials"):
            return True
        self._json(403, {"error": NO_PERMISSION})
        return False

    def _p_qbo_settings(self, m, ctx: "Ctx") -> None:
        if not self._qbo_may_map(ctx):
            return
        pick = lambda key: ctx.body.get(key) if isinstance(ctx.body.get(key), dict) else None
        billing, retainage = pick("billing_item"), pick("retainage_item")
        try:
            known = {i["id"]: i for i in qbo_sync.items(ctx.company_id)}
        except qbo.QboError as exc:
            self._qbo_error(exc)
            return
        # The names kept are QuickBooks' own, not what the page sent.
        billing = known.get(str((billing or {}).get("id") or ""))
        retainage = known.get(str((retainage or {}).get("id") or "")) if retainage and retainage.get("id") else None
        if pick("retainage_item") and pick("retainage_item").get("id") and not retainage:
            self._json(409, {"error": "That retainage item isn't in QuickBooks any more. Load the items again."})
            return
        status, payload = self._mutate(ctx.company_id, lambda st: qbo_sync.save_mapping(st, billing, retainage, ctx.actor), ctx.user)
        self._json(status, payload)

    def _p_qbo_link(self, m, ctx: "Ctx") -> None:
        if not self._qbo_may_map(ctx):
            return
        payer_id, customer_id = _text(ctx.body, "payer_id", limit=80), _text(ctx.body, "customer_id", limit=40)
        customer = None
        if customer_id:
            try:
                found = qbo_sync.call(ctx.company_id, "GET", f"customer/{quote(customer_id)}", what="the client").get("Customer") or {}
            except qbo.QboError as exc:
                self._qbo_error(exc)
                return
            customer = {"id": str(found.get("Id") or customer_id), "name": str(found.get("DisplayName") or "")}
        status, payload = self._mutate(ctx.company_id, lambda st: qbo_sync.link_client(st, payer_id, customer, ctx.actor), ctx.user)
        self._json(status, payload)

    def _p_qbo_push(self, m, ctx: "Ctx") -> None:
        job_id, invoice_id = _text(ctx.body, "job_id", limit=80), _text(ctx.body, "invoice_id", limit=80)
        overwrite = ctx.body.get("overwrite") is True
        # One send at a time per company, from reading the pay app to keeping QuickBooks' ids:
        # two presses can't make two customers or two invoices.
        with qbo_sync._push_lock(ctx.company_id):
            state = company_state(ctx.company_id)
            try:
                result = qbo_sync.push(ctx.company_id, state, job_id, invoice_id, overwrite)
            except domain.GateError as exc:
                self._json(409, _gate(exc))
                return
            except qbo.QboError as exc:
                self._qbo_error(exc)
                return
            kept = {}
            status, payload = self._mutate(ctx.company_id, lambda st: kept.update(qbo_sync.apply_push(st, result, ctx.actor)), ctx.user)
        self._json(status, {**payload, "qbo_push": {**kept, "action": result["action"], "customer": result["customer"]}} if status == 200 else payload)

    def _p_qbo_sync(self, m, ctx: "Ctx") -> None:
        state = company_state(ctx.company_id)
        try:
            payments = qbo_sync.fetch_payments(ctx.company_id, state)
        except qbo.QboError as exc:
            self._qbo_error(exc)
            return
        report = {"recorded": [], "problems": [], "already": [], "taken_off": [], "checked": 0}
        status, payload = self._mutate(ctx.company_id, lambda st: report.update(qbo_sync.apply_payments(st, payments, ctx.actor)), ctx.user)
        self._json(status, {**payload, "qbo_sync": report} if status == 200 else payload)

    def _g_timeline(self, m, user) -> None:
        offset, limit, q = self._paging()
        job_id = (q.get("job") or [""])[0]
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        if not any(j["id"] == job_id for j in state["jobs"]):
            self._json(404, {"error": "Job not found."})
            return
        if not has_perm(user, "sensitive_docs", state):
            state = {**state, "audit": profiles.readable_audit(state)}   # what payroll's note said, too (H2)
        self._json(200, domain.timeline_page(state, job_id, offset, limit))

    def _g_export(self, m, user) -> None:
        # Everything the company holds, so owners only (R6-05); without the customer-page and
        # signing-link secrets, which would open those pages to whoever holds the file.
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        if not has_perm(user, "data", state):
            self._json(403, {"error": "Your permissions don't cover exporting the company's data."})
            return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        if not has_perm(user, "sensitive_docs", state):
            state = profiles.hide_sensitive_text(state, state)   # payroll's text stays out, as its files do (H2)
        self._send(200, json.dumps(domain.without_link_secrets(state), indent=2).encode(), "application/json",
                   {"Content-Disposition": f'attachment; filename="duracash-export-{stamp}.json"'})

    def _g_export_files(self, m, user) -> None:
        """Everything with the uploaded files (L4): a zip of the export and each file. Built in a
        temporary file and sent in pieces, so a company with gigabytes of photos never sits in memory."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        if not has_perm(user, "data", state):
            self._json(403, {"error": "Your permissions don't cover exporting the company's data."})
            return
        if not _within_limit(f"export-files:{user['company_id']}", 6, 3600):
            self._json(429, {"error": "The export with files was made several times this hour. Try again later."})
            return
        import tempfile
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        with tempfile.TemporaryFile() as tmp:
            # Payroll, time sheets, waivers and contracts only for those who may open them (H2).
            leave_out = set() if has_perm(user, "sensitive_docs", state) else profiles.sensitive_file_ids(state)
            if leave_out or not has_perm(user, "sensitive_docs", state):
                state = profiles.hide_sensitive_text(state, state)   # and their text out of company.json
            exports.write_company_archive(state, lambda meta: importer.file_path(user["company_id"], meta), tmp, leave_out)
            size = tmp.tell()
            tmp.seek(0)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="duracash-export-with-files-{stamp}.zip"')
            self.send_header("Cache-Control", "no-store")
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            if os.environ.get("COOKIE_SECURE") == "1":
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            if self._rid:
                self.send_header("X-Request-Id", self._rid)
            self.end_headers()
            shutil.copyfileobj(tmp, self.wfile, 256 * 1024)

    def _g_export_csv(self, m, user) -> None:
        """Jobs, pay apps, payments or change orders as a CSV file, finished jobs' too (I1). Open to
        everyone signed in, like Sent pay apps and each pay app's QuickBooks file: the same figures
        each person sees on Money and Jobs. Download everything (the whole company file) needs Export
        and reset data."""
        kind = m.group(1)
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        body = exports.csv_text(state, kind)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        self._send(200, body.encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="duracash-{exports.FILE_NAMES[kind]}-{stamp}.csv"'})

    def _g_file(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        # Payroll, time sheets, waivers and contracts take "See payroll and sensitive documents" (H2).
        if not profiles.may_open_file(user, state, m.group(1)):
            self._json(403, {"error": SENSITIVE_WORDS})
            return
        self._serve_file(user["company_id"], state, m.group(1))

    def _g_payer_page(self, m) -> None:
        self._payer_page_get(m.group(1), m.group(2), m.group(3) or "")

    def _g_co_sign(self, m) -> None:
        self._co_sign_page(m.group(1), m.group(2), "")

    def _g_metrics(self, m, user) -> None:
        period = (parse_qs(urlparse(self.path).query).get("period") or ["90"])[0]
        since = None if period == "all" else datetime.now(timezone.utc).date() - timedelta(days=90)
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, metrics.compute(state, since=since))

    def _g_financials(self, m, user) -> None:
        """Money > Financials: the company's picture as a bank asks for it (financials.py)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, financials.compute(state, today=self._viewer_today()))

    def _g_financials_csv(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        f = financials.compute(state, today=self._viewer_today())
        self._send(200, financials.to_csv(f).encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="financials-{f["as_of"]}.csv"'})

    def _g_import_settings(self, m, user) -> None:
        tokens = importer.company_tokens(user["company_id"])
        base = self._base_url()
        template = os.environ.get("INBOUND_EMAIL_ADDRESS_TEMPLATE", "")
        # The web addresses the email service and Twilio post to are set up by an owner, and
        # anyone holding one can fill the Inbox: members get the forwarding address and the
        # number, not these (R6-07).
        owner = has_perm(user, "company")
        self._json(200, {
            "email_webhook": f"{base}/api/inbound/email/{tokens['email']}" if owner else "",
            "email_address": template.replace("{token}", tokens["email"]) if "{token}" in template else "",
            "sms_webhook": f"{base}/api/inbound/sms/{tokens['sms']}" if owner else "",
            "sms_number": os.environ.get("TWILIO_NUMBER", ""),
            "sms_signature_check": bool(os.environ.get("TWILIO_AUTH_TOKEN")),
            "email_check": "password" if os.environ.get("INBOUND_WEBHOOK_PASSWORD") else "signature" if os.environ.get("INBOUND_SIGNING_KEY") else "",
            "calendar_url": f"{base}/api/calendar/{tokens['calendar']}.ics",
            "max_file_mb": importer.MAX_FILE_BYTES // (1024 * 1024),
            "mail_configured": mailer.configured(),
            "mail_from": mailer.settings()["from"] if mailer.configured() else "",
            "mail_daily_limit": mailer.settings()["daily_limit"],
            "file_types": sorted(e.lstrip(".") for e in importer.ALLOWED_FILES),
        })

    def _g_storage(self, m, user) -> None:
        """Settings, Company: how much of the company's file storage is used (H5)."""
        per_user, per_company = uploads_per_hour()
        self._json(200, {"used_bytes": importer.storage_used_bytes(user["company_id"]), "cap_bytes": storage_cap(user["company_id"]),
                         "max_file_mb": importer.MAX_FILE_BYTES // (1024 * 1024), "uploads_per_hour_user": per_user,
                         "uploads_per_hour_company": per_company})

    def _g_calendar(self, m) -> None:
        company_id = importer.company_for_token(m.group(1), "calendar")
        if not company_id:
            self._json(404, {"error": "Not found"})
            return
        with company_lock(company_id):
            state = load_company(company_id)
        self._send(200, calendar_feed.render(state).encode("utf-8"), "text/calendar; charset=utf-8",
                   {"Content-Disposition": 'inline; filename="duracash.ics"'})

    def _g_legal(self, m) -> None:
        self._send(200, legal.page(m.group(1)).encode("utf-8"), "text/html; charset=utf-8")

    def _g_favicon(self, m) -> None:
        self._send(204, b"", "image/x-icon")

    def _accepts_gzip(self) -> bool:
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _send_compressible(self, code: int, body: bytes, kind: str, headers: dict) -> None:
        headers = {**headers, "Vary": "Accept-Encoding"}
        if kind.startswith("text/html") and "Content-Security-Policy" not in headers:
            headers["Content-Security-Policy"] = _csp(SECURITY_HEADERS["Content-Security-Policy"], body)  # before gzip hides the <style>
        if self._accepts_gzip():
            body, headers["Content-Encoding"] = gzip.compress(body, 6, mtime=0), "gzip"
        self._send(code, body, kind, headers)

    def _static_asset(self, name: str, kind: str) -> None:
        """app.js and styles.css: gzip when the browser accepts it; cached for a year when
        asked for by the current content hash (?v=), otherwise revalidated by ETag."""
        a = asset(name)
        etag = '"' + a["hash"] + '"'
        versioned = parse_qs(urlparse(self.path).query).get("v", [""])[0] == a["hash"]
        headers = {"ETag": etag, "Vary": "Accept-Encoding",
                   "Cache-Control": "public, max-age=31536000, immutable" if versioned else "no-cache"}
        if self.headers.get("If-None-Match") == etag:
            self._send(304, b"", kind, headers)
            return
        body = a["raw"]
        if self._accepts_gzip() and not kind.startswith("image/"):  # PNGs are compressed already
            body, headers["Content-Encoding"] = a["gz"], "gzip"
        self._send(200, body, kind, headers)

    # ----- POST handlers: signing in and public links -----

    def _p_login(self, m) -> None:
        body = self._read_json()
        try:
            # A right password doesn't clear the count of wrong tries until every step has
            # passed (A2): a known password can't be used to keep guessing emailed codes.
            user = auth.verify_login(_text(body, "email"), _text(body, "password"), ip=self._client_ip(), clear_failures=False)
        except auth.RateLimited as exc:
            self._json(429, {"error": str(exc)})
            return
        if not user or (not demo_enabled() and user["company_id"] == auth.DEMO_COMPANY_ID):
            self._json(401, {"error": "Email or password is wrong."})
            return
        cookies = []
        if user.get("two_step"):
            code = _text(body, "code", limit=40)
            if not code:
                self._json(401, {"error": "Enter the 6-digit code from your authenticator app.", "needs_code": True, "method": "app"})
                return
            try:
                ok = auth.totp_check(user["id"], code, self._client_ip())
            except auth.RateLimited as exc:
                self._json(429, {"error": str(exc), "needs_code": True, "method": "app"})
                return
            if not ok:
                self._json(401, {"error": "That code didn't work. Codes change every 30 seconds; a recovery code works once.", "needs_code": True, "method": "app"})
                return
        elif self._email_code_due(user):
            # Two-step by default (S7): from a browser that hasn't signed in with a code in the
            # last 30 days, a 6-digit code goes to the person's email.
            code = _text(body, "code", limit=40).strip()
            if not code:
                sent = self._send_login_code(user)
                if sent is None:
                    # The code couldn't be sent (A1): no session from the password alone. Only
                    # where mail is set up; without it, _email_code_due is False and the
                    # password signs in, with the authenticator set-up asked for after.
                    self._json(503, {"error": "We couldn't send your sign-in code. Try again shortly."})
                    return
                self._json(401, {"error": sent, "needs_code": True, "method": "email", "email": user["email"]})
                return
            else:
                try:
                    ok = auth.login_code_check(user["id"], code, self._client_ip())
                except auth.RateLimited as exc:
                    self._json(429, {"error": str(exc), "needs_code": True, "method": "email", "email": user["email"]})
                    return
                if not ok:
                    self._json(401, {"error": "That code didn't match, or it has expired. Check the newest email, or go back and sign in again for a new code.",
                                     "needs_code": True, "method": "email", "email": user["email"]})
                    return
                user = auth.user_by_email(user["email"]) or user   # the code confirmed the email
                if body.get("remember") is not False:
                    cookies.append(self._device_cookie(auth.remember_device(user["id"])))
        auth.login_succeeded(user["email"])
        session = self._set_cookie(auth.create_session(user, self.headers.get("User-Agent")))["Set-Cookie"]
        self._json(200, {"user": self._me_user(user)}, {"Set-Cookie": [session, *cookies]})

    def _email_code_due(self, user: dict) -> bool:
        """Whether this sign-in needs an emailed code (S7): on a server that sends mail, for
        everyone but the demo, unless this browser is remembered."""
        if user["company_id"] == auth.DEMO_COMPANY_ID or not mailer.configured():
            return False
        # A tester the allow-list can't reach would never get the code, and so could never sign
        # in to staging. Production always asks.
        if not production() and not mailer.allowed(user.get("email", "")):
            return False
        return not auth.device_known(user["id"], self._token(DEVICE_COOKIE))

    def _send_login_code(self, user: dict) -> str | None:
        """Email a sign-in code. Returns what the page shows while it waits for it, or None when
        no code could be sent (then there is no sign-in, A1)."""
        code = auth.issue_code(user["id"], "login")
        if not code:
            return f"Five codes were sent to {user['email']} in the last hour. Enter the newest one."
        subject, text = mailer.login_code_email(user["name"], code)
        status = self._system_email(user["email"], subject, text, shared_limit=False)
        if status != "sent":
            log_json("warn", msg="sign-in code not sent; sign-in refused", reason=str(status)[:200], rid=self._rid)
            return None
        return f"We emailed a 6-digit code to {user['email']}. Enter it to sign in. It works for 10 minutes."

    def _me_user(self, user: dict, state: dict | None = None) -> dict:
        """The signed-in user as the page reads it: their permissions and profile (S6), whether
        they are the Company Admin (S8), and two_step_setup_due (S7): on a server without mail,
        the authenticator app is the second step, and the page asks to set it up."""
        if state is None:
            try:
                state = company_state(user["company_id"])
            except (CompanyMissing, OSError, ValueError):
                state = {}   # the profiles read as the defaults; the company's own pages say what's wrong
        due = user["company_id"] != auth.DEMO_COMPANY_ID and not user.get("two_step") and not mailer.configured()
        pid = profiles.user_profile_id(user)
        return {**user, "two_step_setup_due": due, "perms": profiles.perms_of(user, state),
                "profile_name": profiles.profile_name(state, pid),
                "company_admin": auth.is_company_admin(user["id"], user["company_id"]),
                "owner_names": auth.owner_names(user["company_id"]), "texts_number": sms.settings()["from"]}

    def _uniform_signup(self) -> bool:
        """On a server that sends mail (L3), sign-up answers the same whether or not the email
        already has an account: "check your email". A new account is signed in by the link in
        its confirmation email; an existing one is emailed how to sign in or reset instead."""
        return mailer.configured() and bool(app_url())

    def _signup_reply(self, email: str) -> None:
        self._json(200, {"check_email": True, "email": email,
                         "message": f"Check your email: we sent a link to {email}. Open it to finish and sign in. It works for 3 days. "
                                    "Nothing there? Check spam, or try again in a few minutes."})

    def _send_existing_account_email(self, email: str) -> None:
        account = auth.user_by_email(email)
        if not account or account["company_id"] == auth.DEMO_COMPANY_ID:
            return
        if not _within_limit(f"signup-exists:{account['id']}", 3, 3600):
            return
        url = app_url()
        self._system_email(
            account["email"], "You already have a Duracash account",
            f"Someone tried to create a Duracash account with {account['email']}, which already has one.\n\n"
            f"Sign in here: {url}/\nForgot the password? Choose \"Forgot your password?\" on that page.\n\n"
            "If it wasn't you, ignore this email; nothing about your account changed.")

    def _p_signup(self, m) -> None:
        body = self._read_json()
        if body.get("accept_terms") is not True:
            self._json(400, {"error": "To create an account, accept the Terms of Service and the Privacy Policy."})
            return
        # Five new accounts an hour from one network (R6-05). Someone on this machine isn't counted.
        ip = self._client_ip()
        if not _local(ip) and not _within_limit(f"signup:{ip}", 5, 3600):
            self._json(429, {"error": "Too many new accounts from this network. Try again in an hour."})
            return
        uniform = self._uniform_signup()
        email = _text(body, "email").strip().lower()
        try:
            company_id = new_company_id()
            # Read before the account is saved: a refused name must not leave a user with no company.
            company_name = _text(body, "company_name").strip()
            try:
                user = auth.create_user(_text(body, "email"), _text(body, "password"), _text(body, "name"), company_id,
                                        terms_version=legal.TERMS_VERSION, reminders=auth.new_user_reminders())
            except ValueError as exc:
                if not (uniform and "already exists" in str(exc)):
                    raise
                # The same reply, after as long, as a new account (L3); the email says what to do.
                auth.burn_hash_time(body.get("password"))
                threading.Thread(target=self._send_existing_account_email, args=(email,), daemon=True).start()
                self._signup_reply(email)
                return
            # The company name can wait (R2-02): until it is typed in Account, it is the person's name.
            fresh = empty_state(company_name or str(user.get("name") or "").strip() or "New company")
            trial.start(fresh["company"])
            with company_lock(company_id):
                save_company(company_id, fresh)
            if uniform:
                threading.Thread(target=self._send_verification, args=(user, True), daemon=True).start()
                self._signup_reply(user["email"])
                return
            token = auth.create_session(user, self.headers.get("User-Agent"))
            verification = self._send_verification(user)
            self._json(200, {"user": self._me_user(user), "verification": verification}, self._set_cookie(token))
        except ValueError as exc:
            # An email that already has an account: the page offers "Sign in instead".
            self._json(400, {"error": str(exc), **({"exists": True} if "already exists" in str(exc) else {})})

    def _p_demo(self, m) -> None:
        """Look around before signing up (R2-06): a session as the demo owner, no password typed."""
        self._require_json()
        user = demo_user()
        if not user:
            self._json(404, {"error": "There is no sample company on this server."})
            return
        self._json(200, {"user": user}, self._set_cookie(auth.create_session(user, self.headers.get("User-Agent"))))

    def _p_logout(self, m) -> None:
        self._require_json()
        auth.destroy_session(self._token())
        self._json(200, {"ok": True}, self._set_cookie(None))

    def _p_forgot(self, m) -> None:
        body = self._read_json()
        url = app_url()
        if not (mailer.configured() and url):
            contact = (os.environ.get("LEGAL_EMAIL") or "").strip()
            self._json(200, {"message": "Password reset by email isn't set up on this server yet. "
                             + (f"Email {contact} to reset it." if contact else "Ask the Duracash team to reset it.")})
            return
        requested = _text(body, "email", limit=300)

        def send_reset() -> None:
            found = auth.password_reset_token(requested)
            if found:
                raw, account = found
                self._system_email(
                    account["email"], "Reset your Duracash password",
                    f"Someone asked to reset the password for {account['email']} on Duracash.\n\n"
                    f"Choose a new password here (the link works once, for one hour):\n{url}/#reset={raw}\n\n"
                    "If it wasn't you, ignore this email; your password stays the same.",
                    # Not counted against the company: anyone can ask for a reset, and a stranger
                    # asking again and again must not use up the allowance its pay apps go out on.
                )

        # All the work happens in the background, so the answer takes the same time
        # whether or not the account exists.
        threading.Thread(target=send_reset, daemon=True).start()
        self._json(200, {"message": "If an account exists for that email, a reset link is on its way. It works for one hour."})

    def _p_reset_password(self, m) -> None:
        body = self._read_json()
        try:
            user = auth.reset_password(body.get("token"), body.get("password"))
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})
            return
        if user.get("two_step"):
            # The emailed link proves the inbox, not the phone: two-step accounts still sign in
            # with the code (R6-05).
            self._json(200, {"ok": True, "needs_code": True, "email": user["email"],
                             "message": "Password changed. Sign in with your new password and your authenticator code."})
            return
        self._json(200, {"user": user}, self._set_cookie(auth.create_session(user, self.headers.get("User-Agent"))))

    def _p_verify(self, m) -> None:
        body = self._read_json()
        signing_in: list = []
        try:
            user = auth.verify_email(body.get("token"), signing_in)
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})
            return
        # The link that finishes a sign-up (L3) signs the new account in, unless this browser
        # already has someone signed in.
        if signing_in and not self._session_user():
            auth.login_succeeded(user["email"])
            self._json(200, {"user": user, "signed_in": True}, self._set_cookie(auth.create_session(user, self.headers.get("User-Agent"))))
            return
        self._json(200, {"user": user})

    def _p_invite_info(self, m) -> None:
        body = self._read_json()
        info = auth.invite_info(body.get("token"))
        if not info:
            self._json(404, {"error": "This invite is invalid or has expired. Ask for a new one."})
            return
        with company_lock(info["company_id"]):
            st = load_company(info["company_id"])
        company = st.get("company", {})
        self._json(200, {"email": info["email"], "role": info["role"], "company_name": company.get("name", ""),
                         "profile_name": profiles.profile_name(st, info["profile_id"]), "invited_by": info["invited_by"]})

    def _p_accept_invite(self, m) -> None:
        body = self._read_json()
        if body.get("accept_terms") is not True:
            self._json(400, {"error": "To join, accept the Terms of Service and the Privacy Policy."})
            return
        try:
            user = auth.accept_invite(body.get("token"), body.get("name"), body.get("password"), terms_version=legal.TERMS_VERSION)
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})
            return
        self._mutate(user["company_id"], lambda st: domain.audit(
            st, "", "team_join", f"{user['name']} ({user['email']}) joined the team as {profiles.profile_name(st, user['profile_id'])}.", user["name"]))
        self._json(200, {"user": user}, self._set_cookie(auth.create_session(user, self.headers.get("User-Agent"))))

    def _p_inbound_email(self, m) -> None:
        self._inbound_email(m.group(1))

    def _p_inbound_sms(self, m) -> None:
        self._inbound_sms(m.group(1))

    def _p_mail_events(self, m) -> None:
        self._mail_events(m.group(1))

    def _p_payer_received(self, m) -> None:
        self._payer_received(m.group(1), m.group(2))

    def _p_payer_approve(self, m) -> None:
        self._payer_form(m.group(1), m.group(2), "approve")

    def _p_payer_question(self, m) -> None:
        self._payer_form(m.group(1), m.group(2), "question")

    def _p_co_sign(self, m) -> None:
        self._co_sign_post(m.group(1), m.group(2))

    def _p_share(self, m) -> None:
        self._share_target()

    # ----- POST handlers: signed in -----

    def _p_import_file(self, m, user) -> None:
        self._import_file(user, user.get("name") or user.get("email") or "owner")

    def _p_helper_ask(self, m, ctx: "Ctx") -> None:
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        try:
            reply = helper.answer(_text(ctx.body, "q"), state, ctx.company_id, ctx.user["id"], _text(ctx.body, "view"), _text(ctx.body, "job_id"), user=ctx.user, today=self._page_day())
        except domain.GateError as exc:
            self._json(409, {"error": str(exc)})
            return
        self._json(200, reply)

    def _p_helper_feedback(self, m, ctx: "Ctx") -> None:
        try:
            helper.feedback(_text(ctx.body, "log_id"), ctx.body.get("helpful") is True, _text(ctx.body, "note"), ctx.company_id)
        except domain.GateError as exc:
            self._json(409, {"error": str(exc)})
            return
        self._json(200, {"ok": True})

    def _p_helper_admin(self, m, ctx: "Ctx") -> None:
        if not is_helper_admin(ctx.user):
            self._json(403, {"error": "Only the Duracash team can edit helper answers."})
            return
        try:
            if m.group(1) == "answers":
                saved = helper.save_answer(ctx.body, ctx.user.get("email", ""))
                self._json(200, {"saved": saved, **helper.review()})
            else:
                helper.resolve(_text(ctx.body, "normalized"))
                self._json(200, helper.review())
        except domain.GateError as exc:
            self._json(409, {"error": str(exc)})

    def _p_resend_verify(self, m, ctx: "Ctx") -> None:
        user = ctx.user
        if user.get("email_verified"):
            self._json(409, {"error": "Your email is already verified."})
            return
        result = self._send_verification(user)
        if result != "sent":
            self._json(409, {"error": f"No verification email was sent: {result}."})
            return
        self._json(200, {"ok": True, "message": f"A verification link is on its way to {user['email']}."})

    def _p_password_code(self, m, ctx: "Ctx") -> None:
        """S2: email a 6-digit code that a password change needs on a server that sends mail."""
        user = ctx.user
        if user["company_id"] == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "The demo account's password can't be changed."})
            return
        if not mailer.configured():
            self._json(409, {"error": "Email isn't set up on this server. Your current password is enough."})
            return
        code = auth.issue_code(user["id"], "pwchange")
        if not code:
            self._json(429, {"error": "Five codes were sent in the last hour. Use the newest one, or try again later."})
            return
        subject, text = mailer.password_change_email(user["name"], code)
        status = self._system_email(user["email"], subject, text, shared_limit=False)
        if status != "sent":
            self._json(409, {"error": f"The code couldn't be sent: {status}."})
            return
        self._json(200, {"ok": True, "message": f"A code is on its way to {user['email']}. It works for 15 minutes."})

    def _p_password(self, m, ctx: "Ctx") -> None:
        try:
            # With mail on the server, the emailed code is needed too (S2); without, the current password is enough.
            auth.change_password(ctx.user["id"], ctx.body.get("current"), ctx.body.get("new"), keep_session=self._token(),
                                 code=_text(ctx.body, "code", limit=20), need_code=mailer.configured())
        except auth.RateLimited as exc:
            self._json(429, {"error": str(exc)})
            return
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(200, {"ok": True, "message": "Password changed. Every other device is signed out."})

    def _p_payments_csv(self, m, ctx: "Ctx") -> None:
        # Read a QuickBooks payments export and propose matches; nothing is recorded (P2-1). The
        # export comes pasted (csv), chosen on Payments as an Excel file (xlsx, base64), or as a
        # file already in the Inbox (file_id, R5-04).
        file_id = _text(ctx.body, "file_id")
        xlsx = _text(ctx.body, "xlsx", limit=4_000_000)
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        if file_id:
            meta = next((f for f in state.get("files", []) if f["id"] == file_id), None)
            if not meta or meta["ext"] not in {".csv", ".xlsx", ".txt"}:
                raise domain.GateError("That file isn't a payments export.")
            if not profiles.may_open_file(ctx.user, state, file_id):   # a payroll or time sheet file is read only by those who may open it (H2)
                self._json(403, {"error": SENSITIVE_WORDS})
                return
            try:
                text = qbo_csv.text_of(meta["ext"], importer.file_path(ctx.company_id, meta).read_bytes())
            except OSError:
                raise domain.GateError("That file is no longer on the server. Upload it again.")
        elif xlsx:
            try:
                raw = base64.b64decode(xlsx, validate=True)
            except ValueError:
                raise BadRequest("Send the Excel file again.")
            text = qbo_csv.xlsx_to_csv(raw, digits=3)
            if not text:
                raise domain.GateError("That Excel file couldn't be read. In QuickBooks, export the report to CSV instead.")
        else:
            text = _text(ctx.body, "csv", limit=2_000_000)
        parsed = qbo_csv.parse(text)
        self._json(200, {"rows": qbo_csv.propose(state, parsed["rows"]), "warnings": parsed["warnings"]})

    # Quantities from the contractor's own records (M1): a CSV or Excel sheet read against one
    # job's schedule of values. Preview changes nothing; apply adds what can be added, as a daily
    # record's quantities are. Whoever may record progress may import it (sov-progress).
    def _p_record_words(self, m, ctx: "Ctx") -> None:
        """New job record's Fill in the record: the day in someone's own words, read into a draft of
        the form (domain/record_words.py). Nothing is saved and nothing leaves this server."""
        text = _text(ctx.body, "text", limit=record_words.MAX_WORDS_TEXT)
        state = company_state(ctx.company_id)
        if not may_take(ctx.user, "daily-record", state):
            self._json(403, {"error": NO_PERMISSION})
            return
        if not text.strip():
            message = "Say or type what happened today first."
            raise domain.GateError(message, fields={"said": message})
        job_id = _text(ctx.body, "job_id", limit=80)
        job = domain._open_job(state, job_id) if job_id else None
        today = domain.local_today(_text(ctx.body, "today", limit=10))
        context = record_words.context_for(state, job, auth.team(ctx.company_id)["users"], ctx.user["id"], today)
        # Read off a photo of the page (page), and what was repaired on it (fixes): all of it is to be checked.
        draft = page_words.mark(record_words.read_day(text, context), text, ctx.body.get("fixes"), page=ctx.body.get("page") is True)
        self._json(200, {"job_id": job_id, "draft": draft})

    # A photo of a diary page, waiting for its job record (day_pages.py): the person who sent it, and
    # nobody else, sees how far its reading is, gets its text, and can take it back.
    def _g_day_page(self, m, user) -> None:
        state = company_state(user["company_id"])
        meta = day_pages.held(state, m.group(1), user["id"]) if may_take(user, "daily-record", state) else None
        if not meta:
            self._json(404, {"error": day_pages.GONE})
            return
        self._json(200, day_pages.look(user["company_id"], meta))

    def _p_day_page_remove(self, m, ctx: "Ctx") -> None:
        dropped: list = []
        status, payload = self._mutate(ctx.company_id, lambda st: dropped.extend(day_pages.remove(st, m.group(1), ctx.user["id"])), ctx.user, deliver=False)
        if status == 200:
            day_pages.discard(ctx.company_id, dropped)
        self._json(status, {"ok": True} if status == 200 else payload)

    def _day_page_stored(self, user: dict, meta: dict) -> None:
        """The photo is on the disk: it waits for this person's job record, first in the reader's queue."""
        dropped: list = []

        def add(state: dict) -> None:
            if not may_take(user, "daily-record", state):
                raise OwnerOnly()
            dropped.extend(day_pages.hold(state, meta, user["id"]))
            self._add_to_reply(day_page={"id": meta["id"], "name": meta["name"]})

        status, payload = self._mutate(user["company_id"], add, user, deliver=False)
        day_pages.discard(user["company_id"], dropped if status == 200 else [meta])
        if status == 200:
            ocr.enqueue(user["company_id"], meta, first=True)
        self._json(status, {"day_page": {"id": meta["id"], "name": meta["name"]}} if status == 200 else payload)

    def _p_qty_preview(self, m, ctx: "Ctx") -> None:
        text = _sheet_text(ctx.body)
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        if not may_take(ctx.user, "sov-progress", state):
            self._json(403, {"error": NO_PERMISSION})
            return
        job = domain._job(state, _text(ctx.body, "job_id", limit=80))
        self._json(200, qty_import.preview(state, job, qty_import.parse(text), text))

    def _m_qty_apply(self, state: dict, m, ctx: "Ctx") -> None:
        if not may_take(ctx.user, "sov-progress", state):
            raise OwnerOnly()
        # The preview's basis is required: what is added is what the person saw.
        ctx.reply["quantity_import"] = qty_import.apply(state, _text(ctx.body, "job_id", limit=80), ctx.read_ahead["sheet"], ctx.actor,
                                                        source=_text(ctx.body, "name", limit=200), seen=_text(ctx.body, "basis", limit=80))

    # Daily logs and time sheets from another field app (field_import.py): the file is uploaded and
    # waits for the person who sent it; the preview changes nothing; import saves its job records.
    # Whoever may save a job record may import them; undoing deletes them, so it takes Delete's permission.
    def _p_field_file(self, m, user) -> None:
        """The file, as the raw body with its name in X-Filename, as every upload."""
        if not may_take(user, "daily-record", company_state(user["company_id"])):
            self._json(403, {"error": NO_PERMISSION})
            return
        if self._upload_refused(user):   # the hourly upload limits, as every stored upload (H5)
            return
        filename = importer.safe_name(unquote(self.headers.get("X-Filename", "") or "export.csv"))
        data = self._read_raw(field_import.MAX_FILE_BYTES)
        user = self._session_user()   # still signed in now the upload is here?
        if not user:
            self._json(401, self._signed_out())
            return
        actor, company_id = user.get("name") or user.get("email") or "owner", user["company_id"]
        try:
            sheet = field_import.read_file(Path(filename).suffix.lower(), data)
            meta = importer.store_bytes(company_id, filename, data, actor)
        except domain.GateError as exc:
            self._json(409, _gate(exc))
            return
        look: dict = {}
        dropped: list = []

        def add(state: dict) -> None:
            if not may_take(user, "daily-record", state):
                raise OwnerOnly()
            entry, old = field_import.begin(state, meta, user["id"], actor)
            dropped.extend(old)
            look.update(field_import.first_look(state, entry, sheet))

        status, payload = self._mutate(company_id, add, user, deliver=False)
        importer.discard(company_id, dropped if status == 200 else [meta])
        self._json(status, {"field_import": look} if status == 200 else payload)

    def _field_sheet(self, state: dict, ctx: "Ctx") -> dict:
        """The waiting file's rows, read again from the disk."""
        entry = field_import.pending(state, _text(ctx.body, "id", limit=40), ctx.user["id"])
        meta = next((f for f in state.get("files", []) if f["id"] == entry["file_id"]), None)
        try:
            data = importer.file_path(ctx.company_id, meta).read_bytes() if meta else b""
        except OSError:
            data = b""
        if not data:
            raise domain.GateError("That file is no longer on the server. Choose it again.")
        return field_import.read_file(meta["ext"], data)

    def _p_field_preview(self, m, ctx: "Ctx") -> None:
        with company_lock(ctx.company_id):
            state = load_company(ctx.company_id)
        if not may_take(ctx.user, "daily-record", state):
            self._json(403, {"error": NO_PERMISSION})
            return
        sheet = self._field_sheet(state, ctx)
        entry = field_import.pending(state, _text(ctx.body, "id", limit=40), ctx.user["id"])
        result = field_import.preview(state, entry, sheet, ctx.body, auth.team(ctx.company_id)["users"], domain.local_today(ctx.body.get("today")))
        self._json(200, field_import.public(result))

    def _m_field_apply(self, state: dict, m, ctx: "Ctx") -> None:
        if not may_take(ctx.user, "daily-record", state):
            raise OwnerOnly()
        ctx.reply["field_import"] = field_import.apply(state, _text(ctx.body, "id", limit=40), ctx.read_ahead["sheet"], ctx.body,
                                                       ctx.read_ahead["users"], ctx.user["id"], ctx.actor, domain.local_today(ctx.body.get("today")))

    def _p_field_cancel(self, m, ctx: "Ctx") -> None:
        dropped: list = []
        status, payload = self._mutate(ctx.company_id, lambda st: dropped.extend(
            field_import.cancel(st, _text(ctx.body, "id", limit=40), ctx.user["id"])), ctx.user, deliver=False)
        if status == 200:
            importer.discard(ctx.company_id, dropped)
        self._json(status, {"ok": True} if status == 200 else payload)

    def _m_field_undo(self, state: dict, m, ctx: "Ctx") -> None:
        ctx.reply["field_import"] = field_import.undo(state, _text(ctx.body, "id", limit=40), ctx.actor)

    def _g_field_imports(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        self._json(200, {"imports": field_import.history(state)})

    def _m_payments_apply(self, state: dict, m, ctx: "Ctx") -> None:
        picks = ctx.body.get("payments")
        if not isinstance(picks, list) or not picks or len(picks) > 500:
            raise BadRequest("Send the payments to record.")
        results, parts = [], []   # parts: recorded here from lines that name their own pay app
        for pick in picks:
            if not isinstance(pick, dict):
                continue
            named = pick.get("named") is True
            ref = str(pick.get("reference") or "")[:60]
            # The page's row number comes back with its result, so a refused row stays on the page (R5-03).
            key = pick.get("key") if isinstance(pick.get("key"), (int, str)) else None
            try:
                paid_on = domain.match_payment(state, str(pick.get("job_id") or ""), pick.get("amount_cents"), ref,
                                     ctx.actor, invoice_id=str(pick.get("invoice_id") or "") or None,
                                     received_on=str(pick.get("date") or "") or None,
                                     qbo_payment_id=str(pick.get("qbo_id") or "") or None,
                                     qbo_total_cents=pick.get("qbo_total_cents"), separate=pick.get("separate") is True,
                                     path="apply", parts=parts if named else ())
                parts += paid_on["payments"][-1:] if named else []
                if pick.get("qbo_id") and pick.get("chosen") is True:
                    # Picked by a person, whatever pay app QuickBooks has it on (qbo_sync._changed).
                    job = next(j for j in state["jobs"] if j["id"] == str(pick.get("job_id")))
                    job["payments"][-1]["qbo_chosen"] = True
                results.append({"key": key, "reference": ref, "ok": True})
            except domain.GateError as exc:
                results.append({"key": key, "reference": ref, "ok": False, "error": str(exc), **exc.extra})
        ctx.reply["import_results"] = results

    def _p_two_step(self, m, ctx: "Ctx") -> None:
        step = m.group(1)
        try:
            if step == "begin":
                setup = auth.totp_begin(ctx.user["id"], ctx.body.get("password"))
                # A QR code of the same key, for the phone's authenticator app to scan (R6-05).
                self._json(200, {**setup, "qr": qr.data_uri(setup["uri"])})
            elif step == "enable":
                codes = auth.totp_enable(ctx.user["id"], _text(ctx.body, "code", limit=40))
                self._json(200, {"ok": True, "recovery_codes": codes,
                                 "message": "Two-step sign-in is on. Keep the recovery codes somewhere safe; each works once."})
            else:
                # Two-step sign-in stays on (S7): the authenticator app can only give way to
                # emailed codes, on a server that sends mail.
                if not mailer.configured():
                    raise auth.AuthError("Two-step sign-in stays on. On this server it uses the authenticator app.")
                auth.totp_disable(ctx.user["id"], ctx.body.get("password"), _text(ctx.body, "code", limit=40))
                self._json(200, {"ok": True, "message": "Two-step sign-in now uses codes sent to your email."})
        except auth.RateLimited as exc:
            self._json(429, {"error": str(exc)})
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})

    def _g_sessions(self, m, user) -> None:
        """Settings, My account: where this person is signed in (L2). The sample company's one
        login is shared by every visitor, so it lists only this browser."""
        rows = auth.list_sessions(user["id"], self._token())
        if user["company_id"] == auth.DEMO_COMPANY_ID:
            rows = [r for r in rows if r["current"]]
        self._json(200, {"sessions": rows})

    def _p_sessions_end(self, m, ctx: "Ctx") -> None:
        """Sign out everywhere else, or one other session ({"id": ...}); this one stays (L2)."""
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "The sample company is shared, so its other visitors stay signed in."})
            return
        only = _text(ctx.body, "id", limit=64) or None
        ended = auth.end_sessions(ctx.user["id"], self._token(), only)
        if ended:
            log_json("info", msg="sessions ended by their owner", count=ended, rid=self._rid)
        self._json(200, {"ended": ended, "sessions": auth.list_sessions(ctx.user["id"], self._token())})

    def _p_ping(self, m, ctx: "Ctx") -> None:
        """Stay signed in (G2): the session was checked, and so its last use moved to now."""
        self._json(200, {"ok": True, "idle_minutes": auth.idle_minutes()})

    def _p_onboarding_dismiss(self, m, ctx: "Ctx") -> None:
        """Hide the setup checklist for the signed-in person, or show it again with {"show": true}.
        Kept on their own account, not the company (an old company-wide flag is ignored)."""
        try:
            user = auth.set_onboarding_dismissed(ctx.user["id"], ctx.body.get("show") is not True)
        except auth.AuthError as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(200, {"user": user})

    def _m_import_text(self, state: dict, m, ctx: "Ctx") -> None:
        file_now = (parse_qs(urlparse(self.path).query).get("file") or [""])[0] == "1"
        _stays_private(ctx, state, lambda: self._import_text(state, ctx.body, ctx.actor if file_now else None))

    def _m_inbox(self, state: dict, m, ctx: "Ctx") -> None:
        item_id, verb, body, actor = m.group(1), m.group(2), ctx.body, ctx.actor
        # No manager role exists: what is texted to the company's number is sorted by those who
        # hold "Edit company details, client settings and connections" (owners, and any profile given it).
        item = next((i for i in state.get("inbox", []) if i["id"] == item_id), None)
        if item and item.get("by_text") and not has_perm(ctx.user, "company", state):
            raise domain.GateError("Filing a text needs the permission to edit company details, client settings and connections. Ask an owner.")
        # Filing and un-filing change a file's kind, so neither may open payroll to everybody
        # (filed as payroll, undone, filed again as a note), as an edit of the record may not.
        hidden = profiles.hidden_item(ctx.user, state, item_id)
        if verb == "file":
            _stays_private(ctx, state, lambda: importer.file_item(state, item_id, _text(body, "job_id"), _text(body, "kind"), actor, hidden=hidden))
        elif verb == "dismiss":
            importer.dismiss_item(state, item_id, actor)
        elif verb == "undo":
            if profiles.others_time_sheet(ctx.user, state, item_id):
                raise domain.GateError(NOT_YOURS_TO_OPEN)
            _stays_private(ctx, state, lambda: importer.undo_item(state, item_id, actor, can_pull_back=may_take(ctx.user, "void-sent", state)))
        elif verb == "mark-done":
            # Marking the work done is the Final pay app's step: it takes manage_jobs (Round 1, item 2),
            # whichever page it comes from. Without it the item can still be filed.
            if not may_take(ctx.user, "done", state):
                raise OwnerOnly()
            _stays_private(ctx, state, lambda: importer.file_and_mark_done(state, item_id, actor, _text(body, "kind"), hidden=hidden, today=_senders_day(self, ctx)))
        else:
            raise UnknownAction()

    def _p_sov_parse(self, m, ctx: "Ctx") -> None:
        # Read pasted rows; nothing is saved until the schedule itself is saved.
        # Rows whose columns can't be told come back with none read and `ask`; the person's answer
        # is columns, one field a column (sov_sheet.py).
        try:
            columns = sov_sheet.columns_from(_text(ctx.body, "columns", limit=2_000))
        except sov.SovError as exc:
            raise domain.GateError(str(exc))
        self._json(200, sov_sheet.read_text(_text(ctx.body, "text", limit=200_000), columns))

    def _p_sov_file(self, m, user) -> None:
        """Read a schedule from a chosen Excel or CSV file, as the raw body with its name in X-Filename
        (as the contract reader takes one). Nothing is saved, the file included: the answer is the lines
        to check, or what to ask: which sheet (?sheet=1), which column is which (?columns=item,description,,amount)."""
        name = unquote(self.headers.get("X-Filename", "") or "schedule")[:200]
        data = self._read_raw(sov_sheet.MAX_FILE_BYTES)
        if not self._session_user():   # still signed in now the file has arrived?
            self._json(401, self._signed_out())
            return
        query = parse_qs(urlparse(self.path).query)
        sheet = (query.get("sheet") or [""])[0]
        try:
            columns = sov_sheet.columns_from((query.get("columns") or [""])[0])
        except sov.SovError as exc:
            self._json(409, {"error": str(exc)})
            return
        out = sov_sheet.read_file(name, data, int(sheet) if re.fullmatch(r"\d{1,3}", sheet) else None, columns)
        self._json(409 if out.get("error") else 200, out)

    def _send_again_refused(self, user: dict, company_id: str, email_id: str) -> bool:
        """Sending an email again, whole or to one address, takes what sending it took (L1;
        profiles.may_send_again): a pay app, send_payapps; a waiver, send_waivers. Answers 403
        and returns True when refused."""
        state = company_state(company_id)
        entry = next((e for e in state.get("email_log", []) if e.get("id") == email_id), None)
        if profiles.may_send_again(user, entry, state):
            return False
        self._json(403, {"error": NO_PERMISSION})
        return True

    def _p_outbox_retry(self, m, ctx: "Ctx") -> None:
        self._retry_email(ctx.user, ctx.company_id, m.group(1))

    def _retry_email(self, user: dict, company_id: str, email_id: str) -> None:
        if not self._send_again_refused(user, company_id, email_id):
            self._json(*outbox.retry_email(SITE, company_id, user, email_id, self._rid, saving=self._keep_sent))

    def _p_outbox_resend(self, m, ctx: "Ctx") -> None:
        """Send to this recipient again (Siteline comparison, item 5): one address of an email."""
        if self._send_again_refused(ctx.user, ctx.company_id, m.group(1)):
            return
        self._json(*outbox.resend_to(SITE, ctx.company_id, ctx.user, m.group(1), _text(ctx.body, "email", limit=254), ctx.actor, self._rid,
                                       saving=self._keep_sent))

    def _g_open_pixel(self, m) -> None:
        """The open-tracking image (delivery.py), only in emails of a company that turned it on.
        It always answers with the same image, so it says nothing to whoever asks."""
        company_id, token = m.group(1), m.group(2)
        if company_id not in deleted_companies() and company_exists(company_id):
            with company_lock(company_id):
                state = load_company(company_id)
                entry, row = delivery.find_token(state, token)
                # Turned off since it went: nothing more is recorded.
                if entry and state.get("company", {}).get("open_tracking") is True \
                        and delivery.mark(entry, row["email"], "opened", datetime.now(timezone.utc).isoformat(timespec="seconds")):
                    save_company(company_id, state)
        self._send(200, delivery.PIXEL, "image/gif", {"Cache-Control": "no-store, private", "X-Robots-Tag": "noindex"})

    def _p_rotate(self, m, ctx: "Ctx") -> None:
        kind = _text(ctx.body, "kind")
        if kind not in {"email", "sms", "calendar"}:
            raise BadRequest("Kind must be email, sms or calendar.")
        importer.rotate_token(ctx.company_id, kind)
        self._json(200, {"ok": True})

    # ----- the To Do list's tasks and assignments (tasks-daily stream: G5, T3) -----
    # Owners and members alike add, assign and tick off. The assignee must be on the team, which
    # is read before the company's lock is taken (auth has its own lock).

    def _task_change(self, ctx: "Ctx", run) -> None:
        members = {u["id"]: u.get("name") or u.get("email") or "" for u in auth.team(ctx.company_id)["users"]}
        status, payload = self._mutate(ctx.company_id, lambda st: run(st, members), ctx.user)
        self._json(status, payload)

    def _p_task_add(self, m, ctx: "Ctx") -> None:
        self._task_change(ctx, lambda st, members: domain.add_task(st, ctx.body, members, ctx.actor, ctx.user.get("id", "")))

    def _p_task_edit(self, m, ctx: "Ctx") -> None:
        self._task_change(ctx, lambda st, members: domain.edit_task(st, m.group(1), ctx.body, members, ctx.actor))

    def _p_task_done(self, m, ctx: "Ctx") -> None:
        self._task_change(ctx, lambda st, members: domain.set_task_done(st, m.group(1), ctx.body.get("done", True) is not False, ctx.actor))

    def _p_task_assign(self, m, ctx: "Ctx") -> None:
        self._task_change(ctx, lambda st, members: domain.assign_row(st, _text(ctx.body, "key", limit=200), ctx.body, members, ctx.actor))

    # ----- accounts and team -----

    def _system_email(self, to: str, subject: str, body: str, company_id: str = "", shared_limit: bool = True) -> str:
        return send_system_email(to, subject, body, company_id, self._rid, shared_limit=shared_limit)

    def _send_verification(self, user: dict, signs_in: bool = False) -> str:
        url = app_url()
        if user["company_id"] == auth.DEMO_COMPANY_ID:
            return "the demo account isn't verified"
        if not (mailer.configured() and url):
            if not url:
                log_json("warn", msg="no confirmation email: DURACASH_URL is not set on the server", company=user["company_id"])
            return EMAIL_NOT_SET_UP
        if not _within_limit(f"verify:{user['id']}", 3, 3600):
            return "three links were already sent in the last hour; use the newest, or try later"
        raw = auth.verify_email_token(user["id"], signs_in=signs_in)
        return self._system_email(
            user["email"], "Confirm your email for Duracash",
            f"Hi {user['name']},\n\n" + ("Open this link to confirm your email and sign in to your new account (it works once, for 3 days):"
                                           if signs_in else "Confirm that this is your email address (the link works for 3 days):")
            + f"\n{url}/#verify={raw}\n\n"
            "Duracash emails your pay apps from this address's account, with replies coming back to it, "
            "so we check it first. If you didn't sign up, ignore this email.",
            company_id=user["company_id"],
        )

    # The five team routes are owners only by the route table (R6-08); each answers with the team.

    def _team_change(self, ctx: "Ctx", run, also=None) -> None:
        """run(user) makes the change and returns (what the Activity log says, extra reply fields).
        also(state), if given, changes the company's state with the audit row."""
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(403, {"error": "The demo account's team can't be changed."})
            return
        try:
            detail, note = run(ctx.user)
        except auth.RateLimited as exc:
            self._json(429, {"error": str(exc)})
            return
        except auth.AuthError as exc:
            self._json(409, {"error": str(exc)})
            return
        self._mutate(ctx.company_id, lambda st: (domain.audit(st, "", "team", detail, ctx.user["name"]), also and also(st)))
        self._json(200, {**self._team_reply(ctx.user), **(note or {})})

    def _team_reply(self, user: dict, state: dict | None = None) -> dict:
        """The Team page: the people, the open invites (for those who manage the team) and the
        permission profiles with what each may do (S6)."""
        state = state if state is not None else company_state(user["company_id"])
        data = auth.team(user["company_id"])
        if not has_perm(user, "team", state):
            data["invites"] = []
        names = {p["id"]: p["name"] for p in profiles.profiles(state)}
        for row in (*data["users"], *data["invites"]):
            row["profile_name"] = names.get(row.get("profile_id") or row.get("role"), "Member")
        data["profiles"] = profiles.profiles(state)
        data["permissions"] = [{"key": k, "words": w} for k, w in profiles.PERMISSIONS]
        data["templates"] = profiles.TEMPLATES
        # Each person's notifications, for those who manage the team (Nov 26 walkthrough).
        if has_perm(user, "team", state):
            by_id = auth.team_reminders(user["company_id"])
            for row in data["users"]:
                row["notifications"] = reminders.team_view(by_id.get(row["id"]) or {})
            data["reminders"] = reminders.kinds_and_channels()
        return data

    def _team_rules(self, company_id: str) -> dict:
        """What auth.py's team changes check against: the profile ids that exist, and those that
        hold "manage the team"."""
        state = company_state(company_id)
        return {"profiles": profiles.profile_ids(state), "managers": profiles.holders(state, "team")}

    def _p_team_invite(self, m, ctx: "Ctx") -> None:
        wrong = domain.check_field("email", ctx.body.get("email") if isinstance(ctx.body.get("email"), str) else "", "email", required=True)
        if wrong:  # G1: under the Their email box
            self._json(409, {"error": wrong["email"], "fields": wrong})
            return

        def invite(user: dict) -> tuple:
            company_id = user["company_id"]
            if mailer.configured() and app_url() and not user.get("email_verified"):
                raise auth.AuthError("Confirm your own email address before inviting people.")
            if not _within_limit(f"invite:{company_id}", 20, 24 * 3600):
                raise auth.AuthError("20 invites a day is the limit. Try again tomorrow.")
            raw, invite = auth.create_invite(company_id, ctx.body.get("email"), ctx.body.get("profile_id") or ctx.body.get("role") or "member",
                                             user["name"], actor_id=user["id"], **self._team_rules(company_id),
                                             grantable=profiles.grantable(user, company_state(company_id)),
                                             uniform=self._uniform_signup())
            existing = invite.pop("existing_account", False)
            invite["profile_name"] = profiles.profile_name(company_state(company_id), invite["profile_id"])
            url = app_url()
            note = {"invite_path": f"/#invite={raw}", "invite_link": f"{url}/#invite={raw}" if url else None, "emailed": False,
                    "email_status": EMAIL_NOT_SET_UP if not url else "not sent"}
            if not url:
                log_json("warn", msg="invite not emailed: DURACASH_URL is not set on the server", company=company_id)
            if url:
                with company_lock(company_id):
                    company_name = load_company(company_id).get("company", {}).get("name", "")
                if existing:
                    # An address with an account elsewhere (only on a server that sends mail): it is
                    # told what to do instead, and the inviter sees what any invite shows.
                    subject, text = mailer.invite_existing_email(user["name"], user["email"], company_name, f"{url}/")
                else:
                    subject, text = mailer.invite_email(user["name"], user["email"], company_name, invite["profile_name"], f"{url}/#invite={raw}")
                status = self._system_email(invite["email"], subject, text, company_id=company_id)
                note.update({"emailed": status == "sent", "email_status": status})
                if status == "sent":
                    # Emailed: the link is the invitee's, not the inviter's to try out (L3).
                    note.update({"invite_path": None, "invite_link": None})
            return f"{user['name']} invited {invite['email']} as {invite['profile_name']}.", note

        self._team_change(ctx, invite)

    def _p_team_revoke(self, m, ctx: "Ctx") -> None:
        def revoke(user: dict) -> tuple:
            auth.revoke_invite(user["company_id"], m.group(1), actor_id=user["id"], managers=self._team_rules(user["company_id"])["managers"])
            return f"{user['name']} revoked an invite.", None

        self._team_change(ctx, revoke)

    def _p_team_role(self, m, ctx: "Ctx") -> None:
        def role(user: dict) -> tuple:
            rules = self._team_rules(user["company_id"])
            changed = auth.set_role(user["company_id"], m.group(1), ctx.body.get("profile_id") or ctx.body.get("role"), actor_id=user["id"], **rules,
                                    grantable=profiles.grantable(user, company_state(user["company_id"])))
            name = profiles.profile_name(company_state(user["company_id"]), changed["profile_id"])
            return f"{user['name']} gave {changed['name']} the {name} profile.", None

        # A profile without Approve pay apps takes them off the approvers lists, so no pay app
        # waits on someone who can't approve (Round 2 decision 8).
        self._team_change(ctx, role, also=lambda st: domain.drop_approvers_without(st, approver_pool(ctx.company_id, st)))

    def _p_team_reminders(self, m, ctx: "Ctx") -> None:
        """Set the notifications of one person or several (Nov 26 walkthrough): {user_ids, prefs}.
        Their own later change on My account wins; the Team page shows it."""
        raw, ids = ctx.body.get("prefs"), ctx.body.get("user_ids")
        try:
            if not isinstance(raw, dict):
                raise ValueError("Pick in the app, email or text.")
            prefs = reminders.clean_prefs(raw)
            if not isinstance(ids, list) or not ids or len(ids) > 200 or not all(isinstance(i, str) and i for i in ids):
                raise ValueError("Pick who these are for.")
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return

        def apply(user: dict) -> tuple:
            people = auth.set_team_reminders(user["company_id"], list(dict.fromkeys(ids)), prefs, user["id"],
                                             managers=self._team_rules(user["company_id"])["managers"])
            return f"{user['name']} set the notifications of {', '.join(p['name'] for p in people)}.", None

        self._team_change(ctx, apply)

    def _p_team_remove(self, m, ctx: "Ctx") -> None:
        gone: list = []

        def remove(user: dict) -> tuple:
            if m.group(1) == user["id"]:
                raise auth.AuthError("You can't remove yourself. Ask another owner.")
            removed = auth.remove_user(user["company_id"], m.group(1), actor_id=user["id"], managers=self._team_rules(user["company_id"])["managers"])
            gone.append(removed["id"])
            # They knew the inbound and calendar addresses, so those change too.
            for kind in ("email", "sms", "calendar"):
                importer.rotate_token(user["company_id"], kind)
            return (f"{user['name']} removed {removed['name']} ({removed['email']}) from the team. "
                    "The inbound email, text and calendar addresses were changed."), {"rotated": True}

        # Their open tasks, To Do rows and jobs go to the owner who removed them (G5).
        # They come off every pay app approvers list too, so no pay app waits on them (Round 2 decision 8).
        self._team_change(ctx, remove, also=lambda st: gone and (domain.reassign_open_tasks(st, gone[0], ctx.user["id"], ctx.user["name"], ctx.user["name"]),
                                                                 domain.drop_approver(st, gone[0])))

    def _p_account_delete(self, m, ctx: "Ctx") -> None:
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(403, {"error": "The demo account's team can't be changed."})
            return
        # Deleting the company is the Company Admin's alone (S8), checked here on the server.
        if not auth.is_company_admin(ctx.user["id"], ctx.company_id):
            self._json(403, {"error": "Only the Company Admin can delete the company."})
            return
        self._delete_account(ctx.body, ctx.user)

    def _p_profile_save(self, m, ctx: "Ctx") -> None:
        """Add a permission profile, or change one (S6). Taking "manage the team" off a profile
        is refused if no one would hold it; invites its holders sent stop working."""
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(403, {"error": "The demo account's team can't be changed."})
            return
        profile_id = m.group(1) if m.lastindex else None
        saved: dict = {}

        def change(st: dict) -> None:
            saved.update(profiles.save_profile(st, profile_id, ctx.body.get("name"), ctx.body.get("perms"), ctx.actor))
            # Approve pay apps taken off the profile: its holders come off the approvers lists (decision 8).
            domain.drop_approvers_without(st, approver_pool(ctx.company_id, st))
            self._add_to_reply(profile=dict(saved))

        status, payload = self._mutate(ctx.company_id, change, ctx.user, deliver=False)
        if status != 200:
            self._json(status, payload)
            return
        auth.drop_invites_without(ctx.company_id, self._team_rules(ctx.company_id)["managers"])
        self._json(200, {**self._team_reply(ctx.user), "profile": saved})

    def _p_profile_delete(self, m, ctx: "Ctx") -> None:
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(403, {"error": "The demo account's team can't be changed."})
            return
        in_use = auth.profile_in_use(ctx.company_id, m.group(1))
        status, payload = self._mutate(ctx.company_id, lambda st: profiles.delete_profile(st, m.group(1), in_use, ctx.actor), ctx.user, deliver=False)
        if status != 200:
            self._json(status, payload)
            return
        self._json(200, self._team_reply(ctx.user))

    def _p_admin_hand_over(self, m, ctx: "Ctx") -> None:
        """The Company Admin hands the role to another owner (S8), with their password."""
        def hand_over(user: dict) -> tuple:
            new = auth.hand_over_admin(user["company_id"], user["id"], _text(ctx.body, "user_id"), ctx.body.get("password"))
            return f"{user['name']} handed the Company Admin role to {new['name']}.", None

        self._team_change(ctx, hand_over)

    def _p_appearance(self, m, ctx: "Ctx") -> None:
        """Theme and accent (G9), kept on the person's own account. The sample company is one
        account shared by every visitor, so its look stays in each browser."""
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "In the sample company the look is kept in this browser only."})
            return
        try:
            user = auth.set_appearance(ctx.user["id"], ctx.body.get("theme"), ctx.body.get("accent"))
        except auth.AuthError as exc:
            self._json(409, {"error": str(exc), "fields": {"theme" if "theme" in str(exc) else "accent": str(exc)}})
            return
        self._json(200, {"user": self._me_user(user)})

    def _delete_account(self, body: dict, user: dict) -> None:
        company_id = user["company_id"]
        try:
            right = auth.check_password(user["id"], body.get("password"))
        except auth.RateLimited as exc:
            self._json(429, {"error": str(exc)})
            return
        if not right:
            self._json(409, {"error": "Password is wrong. Nothing was deleted."})
            return
        with company_lock(company_id):
            name = load_company(company_id).get("company", {}).get("name", "")
        if _text(body, "confirm").strip() != name:
            self._json(409, {"error": "Type your company name exactly to confirm. Nothing was deleted."})
            return
        removed = delete_company_data(company_id)
        log_json("info", msg="company deleted", company=company_id, users=removed, rid=self._rid)
        self._json(200, {"ok": True, "message": "Your company and its users were deleted. Backups that still hold it expire on their own."},
                   self._set_cookie(None))

    def _company_overview(self) -> list:
        users = auth.all_users()
        out = []
        for company_id in company_ids():
            with company_lock(company_id):
                try:
                    state = load_company(company_id)
                except (OSError, ValueError, CompanyMissing):
                    continue
            members = [u for u in users if u["company_id"] == company_id]
            if not members:
                continue
            out.append({
                "company_id": company_id,
                "name": state.get("company", {}).get("name", ""),
                "users": len(members),
                "signed_up": min((u.get("created_at", "") for u in members), default=""),
                "jobs": len(state.get("jobs", [])),
                "pay_apps_sent": sum(1 for j in state.get("jobs", []) for i in j.get("invoices", []) if i.get("sent_at")),
                "trial": trial.status(state),
                "billing": billing.standing(state)["status"] or ("none" if billing.configured() else ""),
                "activation_days": activation_days(state),
                "demo": company_id == auth.DEMO_COMPANY_ID,
            })
        return out

    # ----- email delivery -----

    # ----- importing -----

    def _import_file(self, user: dict, actor: str) -> None:
        query = parse_qs(urlparse(self.path).query)
        job_id = (query.get("job") or [""])[0] or None
        file_now = bool(job_id) and (query.get("file") or [""])[0] == "1"
        # What the person said it is (the waiver page's "Take a photo" files a lien waiver); else guessed.
        kind = (query.get("kind") or [""])[0]
        # A photo taken for a missing paperwork item is attached to it, and one taken of a signed
        # change order marks it signed, in the same step as the upload (R3-05, R3-06).
        attach_to = (query.get("attach") or [""])[0] if file_now else ""
        signed_co = (query.get("co") or [""])[0] if file_now else ""
        # The type of a signed lien waiver taken on the waiver page or for a waiver item (M14).
        waiver_kind = (query.get("waiver_kind") or [""])[0] if file_now else ""
        # The paid pay app or retainage release it is for, from that row of the waiver page (B1).
        waiver_for = (query.get("waiver_for") or [""])[0] if file_now else ""
        # A file on its way into the New job record form: that form's save fills in what it is.
        for_job_record = file_now and (query.get("for_job_record") or [""])[0] == "1"
        # Backup for one schedule line's stored materials, and the copy of an earlier pay app (Nov 27).
        sov_line = (query.get("sov_line") or [""])[0] if file_now else ""
        history_of = (query.get("history") or [""])[0] if file_now else ""
        # The proof a pay app was submitted another way (domain/another_way.py).
        proof_of = (query.get("proof_of") or [""])[0] if file_now else ""
        # A photo of a diary page to read into New job record (day_pages.py): it is filed by that save.
        day_page = (query.get("day_page") or [""])[0] == "1"
        filename = unquote(self.headers.get("X-Filename", "") or "upload")
        if self._upload_refused(user):
            return
        data = self._read_raw(importer.MAX_FILE_BYTES)
        user = self._session_user()  # still signed in now the upload has arrived?
        if not user:
            self._json(401, {"error": "Sign in required."})
            return
        actor = user.get("name") or user.get("email") or "owner"
        company_id = user["company_id"]
        if day_page:
            why = day_pages.refusal(Path(importer.safe_name(filename)).suffix.lower()) if day_pages.available(company_id) else day_pages.OFF
            try:
                if why:
                    raise domain.GateError(why)
                self._day_page_stored(user, importer.store_bytes(company_id, filename, data, actor))
            except domain.GateError as exc:
                self._json(409, _gate(exc))
            return
        # Check and write the file before taking the state lock, so a big upload
        # never holds up other companies; delete it again if the import is refused.
        try:
            if filename.lower().endswith(".eml"):
                parsed = importer.parse_email(data)
                stored, skipped = self._store_email_files(company_id, parsed, actor, raw=data, raw_name=filename)
            else:
                parsed, skipped = None, []
                stored = [importer.store_bytes(company_id, filename, data, actor)]
        except domain.GateError as exc:
            self._json(409, _gate(exc))
            return
        # A QuickBooks payments export dropped in the Inbox: the card offers to read it on Payments (R5-04).
        payment_rows = 0
        if parsed is None and stored[0]["ext"] in {".csv", ".xlsx"} and not file_now:
            payment_rows = qbo_csv.looks_like_payments(qbo_csv.text_of(stored[0]["ext"], data))

        # Uploaded in the Inbox with "Which job?" answered: suggested there, filed by a person (R5-07).
        reason = "Added from the job page." if file_now else "was uploaded for this job"
        ahead = _read_ahead(company_id, job_id, attach_to, stored=stored) if attach_to else {}
        made: list[str] = []
        notes: list[str] = []

        def add(state: dict) -> None:
            for meta in stored:
                importer.register_file(state, meta)
            ids = [m["id"] for m in stored]
            if parsed is not None:
                item = importer.add_item(
                    state, "upload", text=parsed.get("text", ""), sender=parsed.get("from", ""), subject=parsed.get("subject", ""),
                    file_ids=ids, job_id=job_id, sent_at=parsed.get("sent_at", ""),
                    extra={"skipped_attachments": skipped} if skipped else None, job_reason=reason)
            else:
                meta = stored[0]
                text = data[:importer.MAX_TEXT_CHARS * 4].decode("utf-8", "replace") if meta["ext"] in {".txt", ".csv"} else ""
                item = importer.add_item(state, "upload", text=text, subject=meta["name"], file_ids=ids, job_id=job_id,
                                         extra={"payments_csv": True, "payment_rows": payment_rows} if payment_rows else None,
                                         job_reason=reason)
            if file_now:
                # Dropped on a job page: the person already chose the job.
                filed = importer.file_item(state, item["id"], job_id, kind if kind in importer.KINDS else item["kind"], actor)
                made.extend(filed["record_ids"])   # the upload's answer names its records: the page's copy of the job can be out of date
                if for_job_record:
                    domain.hold_for_job_record(state, job_id, filed["record_ids"], actor)
                if sov_line:
                    domain.link_record_to_work(state, job_id, filed["record_ids"][0], sov_line_id=sov_line, actor=actor)
                if history_of:
                    domain.attach_history_file(state, job_id, history_of, filed["record_ids"][0], actor)
                if proof_of:
                    if not may_take(user, "submit-another-way", state):
                        raise OwnerOnly()
                    domain.attach_submission_proof(state, job_id, proof_of, filed["record_ids"][0], actor)
                if waiver_kind in domain.WAIVER_KINDS and filed.get("filed_kind") == "waiver":
                    domain.set_waiver_type(state, job_id, filed["record_ids"][0], waiver_kind, actor, for_id=waiver_for, said=False)
                if attach_to:
                    domain.attach_record_to_packet(state, job_id, attach_to, filed["record_ids"][0], actor, read_file=_file_reader(company_id, ahead))
                if signed_co and may_take(user, "approve-co", state):
                    # Who signed the paper copy and when (M9) come with it; without them it is refused.
                    domain.mark_co_signed(state, job_id, signed_co, filed["record_ids"][0], actor,
                                          signer_name=(query.get("signer") or [""])[0], signed_on=(query.get("signed_on") or [""])[0])
                elif signed_co:
                    # Approving it takes manage_jobs (Round 1, item 2): the copy is kept with the change
                    # order as its backup, and it stays pending for someone who can.
                    notes.append(domain.file_signed_co_copy(state, job_id, signed_co, filed["record_ids"][0], actor,
                                                            signer_name=(query.get("signer") or [""])[0], signed_on=(query.get("signed_on") or [""])[0]))
            self._add_to_reply(**({"uploaded_record_ids": made} if made else {}), **({"message": " ".join(notes)} if notes else {}))

        whose = Ctx(user=user, body={}, company_id=company_id, actor=actor)
        status, payload = self._mutate(company_id, lambda st: _stays_private(whose, st, lambda: add(st)), user, deliver=False)   # the snapshot as this person may see it
        if status != 200:
            importer.discard(company_id, stored)
        else:
            _queue_for_ocr(company_id, stored)
        if status == 200 and notes:
            payload = {**payload, "message": " ".join(notes)}
        self._json(status, {**payload, "uploaded_record_ids": made} if status == 200 and made else payload)

    def _upload_refused(self, user: dict) -> bool:
        """The hourly upload limits (H5), checked before the file is read: per person and per
        company. Answers 429 and returns True when one is reached."""
        per_user, per_company = uploads_per_hour()
        if _within_limit(f"upload:user:{user['id']}", per_user, 3600) and _within_limit(f"upload:company:{user['company_id']}", per_company, 3600):
            return False
        try:
            self._drain(int(self.headers.get("Content-Length", "0") or "0"))
        except ValueError:
            self.close_connection = True
        self._json(429, {"error": f"That is a lot of uploads in one hour (the limit is {per_user} a person, {per_company} a company). "
                                  "Nothing was saved; try again later."})
        return True

    def _store_email_files(self, company_id: str, parsed: dict, actor: str, raw: bytes | None = None, raw_name: str = "") -> tuple:
        """Write an email's own file and its attachments to disk; refused attachment types are listed, not fatal."""
        stored, skipped = [], []
        if raw is not None and raw_name:
            stored.append(importer.store_bytes(company_id, raw_name, raw, actor))
        for att in parsed.get("attachments", []):
            try:
                stored.append(importer.store_bytes(company_id, att.get("filename") or "attachment", att.get("data") or b"", actor))
            except domain.GateError as exc:
                skipped.append(str(exc))
        return stored, skipped

    def _import_text(self, state: dict, body: dict, file_as: str | None = None) -> None:
        """Add pasted text to the Inbox; with file_as (a person) and a job, file it straight away."""
        before = {i["id"] for i in state.get("inbox", [])}
        self._import_text_items(state, body)
        job_id = _text(body, "job_id") or None
        if file_as and job_id:
            for item in [i for i in state.get("inbox", []) if i["id"] not in before]:
                importer.file_item(state, item["id"], job_id, item["kind"], file_as)

    def _import_text_items(self, state: dict, body: dict) -> None:
        # Pasted notes or a long email thread can be long; the 1 MB body cap still applies.
        text = _text(body, "text", limit=200_000).strip()
        source = _text(body, "source", "paste")
        if source not in {"paste", "email", "sms", "notes"}:
            source = "paste"
        if not text:
            raise domain.GateError("Paste some text first.")
        job_id = _text(body, "job_id") or None
        if source == "notes":
            chunks = importer.split_notes(text)
            if not chunks:
                raise domain.GateError("Paste some text first.")
            for chunk in chunks:
                importer.add_item(state, "notes", text=chunk["text"], job_id=job_id, note_date=chunk["date"])
            return
        sender = ""
        subject = ""
        if source in {"email", "paste"}:
            header = importer.pasted_headers(text, strict=source == "paste")
            if header is not None:
                above, block = header
                parsed = importer.parse_email(block.encode("utf-8"))
                sender, subject = parsed["from"], parsed["subject"]
                text = "\n\n".join(t for t in (above, parsed["text"]) if t) or text
        importer.add_item(state, source, text=text, sender=sender, subject=subject, job_id=job_id)

    def _inbound_email(self, token: str) -> None:
        company_id = importer.company_for_token(token, "email")
        if not company_id:
            self._json(404, {"error": "Not found"})
            return
        key = os.environ.get("INBOUND_SIGNING_KEY", "")
        # M3: the address alone is not enough in production. Without INBOUND_WEBHOOK_PASSWORD or
        # INBOUND_SIGNING_KEY anyone who learns an address could fill the Inbox, so nothing is taken.
        if production() and not (key or os.environ.get("INBOUND_WEBHOOK_PASSWORD")):
            log_json("warn", msg="inbound email refused: set INBOUND_WEBHOOK_PASSWORD or INBOUND_SIGNING_KEY", rid=self._rid)
            self.close_connection = True
            self._json(503, {"error": "Inbound email isn't set up on this server yet."})
            return
        if self._inbound_refused(token):
            return
        data = self._read_raw(MAX_INBOUND_BYTES)
        if key and not _signed_by_provider(data, self.headers.get("Content-Type") or "", key):
            self._json(401, {"error": "Signature check failed."})
            return
        # The same post twice (a replay, or the provider trying again) files nothing the second time (M3).
        replay = (f"inbound:{company_id}", _replay_key(data, self.headers.get("Content-Type") or "", key))
        if _seen_before(*replay):
            self._json(200, {"ok": True, "ignored": "already received"})
            return
        if demo_locked(company_id):
            self._json(200, {"ok": True, "ignored": "the demo is read-only"})
            return
        # Keep the header as sent: a multipart boundary is case-sensitive.
        try:
            parsed = importer.parse_inbound_email(data, self.headers.get("Content-Type") or "")
        except importer.BadPayload as exc:
            _forget_seen(*replay)
            raise BadRequest(str(exc))
        stored, skipped = self._store_email_files(company_id, parsed, "inbound email")

        def add(state: dict) -> None:
            for meta in stored:
                importer.register_file(state, meta)
            item = importer.add_item(
                state, "email", text=parsed.get("text", ""), sender=parsed.get("from", ""), subject=parsed.get("subject", ""),
                file_ids=[m["id"] for m in stored], sent_at=parsed.get("sent_at", ""),
                extra={"skipped_attachments": skipped} if skipped else None)
            # A payer answering a pay app we sent files itself to that job (P1-3).
            importer.capture_reply(state, item)

        status, payload = self._mutate(company_id, add)
        if status != 200:
            importer.discard(company_id, stored)
            _forget_seen(*replay)   # not filed, so the provider's next try is taken
            self._json(status, payload)
            return
        _queue_for_ocr(company_id, stored)
        self._json(200, {"ok": True})

    def _mail_events(self, token: str) -> None:
        """Bounce and complaint webhook from the mail provider (P1-4); see mail_events.py. The token
        in the address is compared in constant time; with MAIL_EVENTS_PASSWORD set, HTTP Basic's
        password must match too (L4): Postmark and SendGrid both take https://user:PASSWORD@host/...
        as the webhook address. At most 120 posts an hour."""
        secret = os.environ.get("MAIL_EVENTS_TOKEN", "")
        if len(secret) < 16 or not hmac.compare_digest(token.encode(), secret.encode()):
            self._json(404, {"error": "Not found"})
            return
        if not _within_limit("mail-events", INBOUND_PER_HOUR, 3600):
            self._json(429, {"error": "Too many posts this hour. Try again later."})
            return
        password = os.environ.get("MAIL_EVENTS_PASSWORD", "")
        if password and not self._basic_password_ok(password):
            self._json(401, {"error": "Sign-in required for this address."}, {"WWW-Authenticate": 'Basic realm="Duracash mail events"'})
            return
        try:
            body = json.loads(self._read_raw(MAX_BODY_BYTES) or b"null")
        except (ValueError, RecursionError):
            raise BadRequest("Send JSON.")
        failures = mail_events.normalize(body)
        # Delivered and opened, per address (Siteline comparison, item 5; mail_events.py).
        events = [("bounce", f) for f in failures] + [("status", f) for f in mail_events.normalize_status(body)]
        marked = 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if events:
            # The provider doesn't know our companies: each event goes to the one company whose
            # email it is about (its Message-ID, or else the newest delivered email it matches).
            best: dict[int, tuple[str, str]] = {}
            for company_id in company_ids():
                with company_lock(company_id):
                    state = load_company(company_id)
                for i, (kind, f) in enumerate(events):
                    entry = ((kind == "bounce" and mail_events.find(state, f["email"], f["message_id"], f["subject"], f.get("at", "")))
                             or mail_events.find_any(state, f["email"], f["message_id"], f["subject"], f.get("at", "")))
                    if entry and (i not in best or mail_events.when_delivered(entry) > best[i][0]):
                        best[i] = (mail_events.when_delivered(entry), company_id)
            for company_id in dict.fromkeys(c for _, c in best.values()):
                with company_lock(company_id):
                    state = load_company(company_id)
                    hit = [f for i, (kind, f) in enumerate(events) if best.get(i, ("", ""))[1] == company_id
                           and (mail_events.apply(state, f["email"], f["reason"], now, f["message_id"], f["subject"], f.get("at", ""))
                                if kind == "bounce" else
                                mail_events.record_status(state, f["email"], f["status"], f.get("at") or now, f["message_id"], f["subject"], f.get("at", "")))]
                    if hit:
                        save_company(company_id, state)
                        marked += len(hit)
        log_json("info", msg="mail events", received=len(events), marked=marked, rid=self._rid)
        self._json(200, {"ok": True, "marked": marked})

    def _serve_file(self, company_id: str, state: dict, file_id: str) -> None:
        meta = next((f for f in state.get("files", []) if f["id"] == file_id), None)
        target = importer.file_path(company_id, meta) if meta else None
        if not meta or not target.is_file():
            self._json(404, {"error": "File not found."})
            return
        kind, inline = importer.ALLOWED_FILES.get(meta["ext"], ("application/octet-stream", False))
        disposition = "inline" if inline else "attachment"
        ascii_name = meta["name"].encode("ascii", "replace").decode().replace('"', "")
        headers = {
            "Content-Disposition": f'{disposition}; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(meta["name"])}',
            "Cache-Control": "private, max-age=300",
        }
        if meta["ext"] != ".pdf":
            # Browsers' PDF viewers won't open inside a sandboxed document, so PDFs go without it;
            # every other type is an image or a download, where the sandbox costs nothing.
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
        self._send(200, target.read_bytes(), kind, headers)

    def _payer_lookup(self, company_id: str, token: str) -> tuple:
        """(state, job, invoice) for a payer link, or Nones. Deleted companies have no links."""
        if company_id in deleted_companies() or not company_exists(company_id):
            return None, None, None
        with company_lock(company_id):
            state = load_company(company_id)
        job, invoice = payer_page.find(state, token)
        if invoice and payer_page.link_expired(invoice, "invoice"):
            self._expired_link = payer_page.render_expired(state)   # L2: an old link shows why
            return None, None, None
        return (state, job, invoice) if invoice else (None, None, None)

    def _payer_page_get(self, company_id: str, token: str, rest: str) -> None:
        """The payer's page for one pay app (P2-4); no account, the link is the key."""
        state, job, invoice = self._payer_lookup(company_id, token)
        if not invoice:
            self._link_missing()
            return
        private = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
        if rest == "/pdf" and invoice.get("status") != "void":
            pdf, name = gcforms.payer_pdf(state, company_id, job, invoice)   # their own form, when that is all they get
            if not pdf:
                pdf, name = payapp_pdf.for_invoice(state, job["id"], invoice["id"])
            self._send(200, pdf, "application/pdf", {**private, "Content-Disposition": f'inline; filename="{name}"'})
        elif rest.startswith("/file/") and invoice.get("status") != "void":
            file_id = rest.rsplit("/", 1)[-1]
            if file_id not in payer_page.file_ids(state, job, invoice):
                self._send(404, NOT_FOUND_PAGE, "text/html; charset=utf-8")
                return
            self._serve_file(company_id, state, file_id)
        elif rest:
            self._send(404, NOT_FOUND_PAGE, "text/html; charset=utf-8")
        else:
            asked = (parse_qs(urlparse(self.path).query).get("asked") or [""])[0] == "1"
            page = payer_page.render(state, job, invoice, f"/p/{company_id}.{token}", asked=asked)
            self._send_compressible(200, page.encode("utf-8"), "text/html; charset=utf-8", private)

    def _payer_form(self, company_id: str, token: str, form: str) -> None:
        """"Approve for payment" and "Send a question" on the customer's page (R4-08). A refusal
        shows the page again with why; a question is emailed to the company's owners."""
        state, job, invoice = self._payer_lookup(company_id, token)
        if not invoice:
            self._link_missing()
            return
        fields = dict(parse_qsl(self._read_raw(8_000).decode("utf-8", "replace")))
        link = f"/p/{company_id}.{token}"
        if demo_locked(company_id):
            self._send(303, b"", "text/plain", {"Location": link})
            return
        busy = ""
        if form == "question":
            # Each question emails the owners and counts toward the company's daily email limit,
            # so a link passed around can't use it up and stop the pay apps going out.
            if not _within_limit(f"payer-question:{company_id}:{token}", PAYER_QUESTIONS_PER_HOUR, 3600):
                busy = "Too many questions have been sent from this page in the last hour. Please call or email the contractor instead."
            elif not _within_limit(f"payer-questions:{company_id}", PAYER_QUESTIONS_PER_DAY, 24 * 3600):
                busy = "Questions can't be sent from here right now. Please call or email the contractor instead."
        if busy:
            errors = {"form": busy}
            page = payer_page.render(state, job, invoice, link, errors=errors, form=form)
            self._send_compressible(429, page.encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
            return
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        asked: dict = {}

        def act(st: dict) -> None:
            j, inv = payer_page.find(st, token)
            if form == "approve":
                payer_page.approve(st, j, inv, fields.get("name", ""), fields.get("expected_on", ""), now)
            else:
                asked.update(payer_page.ask(st, j, inv, fields.get("name", ""), fields.get("email", ""), fields.get("question", "")),
                             job_id=j["id"], job_name=j["name"], number=inv["number"])

        status, payload = self._mutate(company_id, act)
        if status != 200:
            state, job, invoice = self._payer_lookup(company_id, token)
            errors = payload.get("fields") or {"form": payload.get("error", "That didn't go through.")}
            page = payer_page.render(state, job, invoice, link, errors=errors, form=form)
            self._send_compressible(400, page.encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
            return
        if asked:
            threading.Thread(target=email_owners_question, args=(company_id, asked), daemon=True).start()
        self._send(303, b"", "text/plain", {"Location": link + ("?asked=1" if asked else "")})

    def _payer_received(self, company_id: str, token: str) -> None:
        state, job, invoice = self._payer_lookup(company_id, token)
        if not invoice:
            self._link_missing()
            return
        raw = self._read_raw(4_000)
        if demo_locked(company_id):
            self._send(303, b"", "text/plain", {"Location": f"/p/{company_id}.{token}"})
            return
        name = dict(parse_qsl(raw.decode("utf-8", "replace"))).get("name", "")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")

        def mark(st: dict) -> None:
            j, inv = payer_page.find(st, token)
            if inv:
                payer_page.mark_received(st, j, inv, name, now)

        self._mutate(company_id, mark)
        self._send(303, b"", "text/plain", {"Location": f"/p/{company_id}.{token}"})

    def _share_target(self) -> None:
        """Photos, PDFs and text shared to the installed app from the phone's share menu (P3).
        They land in the Inbox like any upload; nothing is filed without a person. Shared while
        signed out, they are held for this browser until someone signs in (R6-10)."""
        # The phone's share menu posts from the installed app itself (Sec-Fetch-Site "none" or
        # "same-origin"); a form on another website is "cross-site" and could fill this person's
        # Inbox, or the shared-items prompt, with its own files.
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            self._send(303, b"", "text/plain", {"Location": "/communications"})
            return
        user = self._session_user()
        if not user:
            # Signed out (M8): counted, and refused, before the body is read, and held to one
            # file's size rather than the signed-in limit.
            if not _within_limit(f"share-hold:{self._client_ip()}", SHARE_HOLDS_PER_HOUR, 3600):
                self.close_connection = True
                self._send(303, b"", "text/plain", {"Location": "/communications", "Connection": "close"})
                return
            data = self._read_raw(importer.MAX_FILE_BYTES)
            key = importer.hold_share(importer.parse_share(data, self.headers.get("Content-Type") or ""))
            headers = {"Location": "/communications"}
            if key:
                headers.update(self._share_cookie(key))
            self._send(303, b"", "text/plain", headers)
            return
        if self._upload_refused(user):
            return
        data = self._read_raw(MAX_INBOUND_BYTES)
        parsed = importer.parse_share(data, self.headers.get("Content-Type") or "")
        if not read_only_reason(user["company_id"]):
            self._add_shared(user["company_id"], parsed)
        # Read-only: the Inbox page shows why; nothing is stored.
        self._send(303, b"", "text/plain", {"Location": "/communications"})

    def _share_cookie(self, key: str | None) -> dict:
        secure = "; Secure" if self._secure_cookie() else ""
        age = importer.HOLD_MINUTES * 60 if key else 0
        return {"Set-Cookie": f"{SHARE_COOKIE}={key or ''}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}{secure}"}

    def _held_key(self) -> str | None:
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        morsel = jar.get(SHARE_COOKIE)
        return morsel.value if morsel else None

    def _add_shared(self, company_id: str, parsed: dict, user: dict | None = None) -> tuple:
        """Store what a phone shared and put it in the company's Inbox: one item per file, or one
        for the text alone. Returns (status, reply)."""
        stored, skipped = [], []
        for f in parsed["files"]:
            try:
                stored.append(importer.store_bytes(company_id, f["filename"] or "shared file", f["data"], "share"))
            except domain.GateError as exc:
                skipped.append(str(exc))
        text = "\n".join(x for x in (parsed["text"], parsed["url"]) if x).strip()

        def add(state: dict) -> None:
            for meta in stored:
                importer.register_file(state, meta)
                importer.add_item(state, "upload", subject=parsed["title"] or meta["name"], text=text, file_ids=[meta["id"]],
                                  extra={"skipped_attachments": skipped} if skipped else None)
            if not stored and text:
                importer.add_item(state, "paste", subject=parsed["title"], text=text)

        status, payload = self._mutate(company_id, add, user, deliver=False)
        if status != 200:
            importer.discard(company_id, stored)
        else:
            _queue_for_ocr(company_id, stored)
        return status, payload

    def _p_share_claim(self, m, ctx: "Ctx") -> None:
        """Finish adding what was shared before sign-in to this company's Inbox, or {"discard": true}."""
        key = self._held_key()
        held = importer.held_share(key)
        if not held:
            self._json(404, {"error": "Nothing shared is waiting. Share it again."}, self._share_cookie(None))
            return
        if ctx.body.get("discard") is True:
            importer.drop_share(key)
            self._json(200, {"ok": True}, self._share_cookie(None))
            return
        status, payload = self._add_shared(ctx.company_id, held, ctx.user)
        if status == 200:
            importer.drop_share(key)
        self._json(status, payload, self._share_cookie(None) if status == 200 else None)

    def _link_missing(self) -> None:
        """A customer page or signing link that isn't there (404) or is too old (410, L2)."""
        page = getattr(self, "_expired_link", None)
        if page:
            self._send(410, page.encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
            return
        self._send(404, NOT_FOUND_PAGE, "text/html; charset=utf-8")

    def _co_lookup(self, company_id: str, token: str) -> tuple:
        if company_id in deleted_companies() or not company_exists(company_id):
            return None, None, None
        with company_lock(company_id):
            state = load_company(company_id)
        job, co = payer_page.find_co(state, token)
        if co and payer_page.link_expired(co, "co"):
            self._expired_link = payer_page.render_expired(state)
            return None, None, None
        return (state, job, co) if co else (None, None, None)

    def _co_sign_page(self, company_id: str, token: str, error: str) -> None:
        """The change-order signing page (P2-3); the link is the key."""
        state, job, co = self._co_lookup(company_id, token)
        if not co:
            self._link_missing()
            return
        page = payer_page.render_co(state, job, co, f"/s/{company_id}.{token}", error)
        self._send_compressible(200 if not error else 400, page.encode("utf-8"), "text/html; charset=utf-8",
                                {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})

    def _co_sign_post(self, company_id: str, token: str) -> None:
        state, job, co = self._co_lookup(company_id, token)
        if not co:
            self._link_missing()
            return
        form = dict(parse_qsl(self._read_raw(4_000).decode("utf-8", "replace")))
        if demo_locked(company_id):
            self._send(303, b"", "text/plain", {"Location": f"/s/{company_id}.{token}"})
            return
        ip, agent = self._client_ip(), self.headers.get("User-Agent", "")

        def sign(st: dict) -> None:
            j, c = payer_page.find_co(st, token)
            domain.sign_change_order(st, j, c, form.get("name", ""), form.get("agree") == "yes", ip, agent)

        status, payload = self._mutate(company_id, sign)
        if status != 200:
            self._co_sign_page(company_id, token, payload.get("error", "Not signed."))
            return
        self._send(303, b"", "text/plain", {"Location": f"/s/{company_id}.{token}"})

    def _local_development(self) -> bool:
        """No named environment, and the request came from this machine (a proxy's never does)."""
        env = (os.environ.get("DURACASH_ENV") or "").strip().lower()
        return env in {"", "development"} and self.client_address[0] in {"127.0.0.1", "::1"}

    def _inbound_sms(self, token: str) -> None:
        company_id = importer.company_for_token(token, "sms")
        if not company_id:
            self._json(404, {"error": "Not found"})
            return
        if not _within_limit(f"inbound:{token}", INBOUND_PER_HOUR, 3600):
            self._json(429, {"error": "Too many messages to this address this hour. Try again later."})
            return
        data = self._read_raw(MAX_BODY_BYTES)
        if demo_locked(company_id):
            self._json(200, {"ok": True, "ignored": "the demo is read-only"})
            return
        secret = (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip()
        if not secret and not self._local_development():
            # Without the token nobody can tell a text from Twilio from a stranger's post.
            log_json("error", msg="inbound text refused: TWILIO_AUTH_TOKEN is not set", company=company_id, rid=self._rid)
            self._json(403, {"error": "Texts aren't set up on this server."})
            return
        params = dict(parse_qsl(data.decode("utf-8", "replace"), keep_blank_values=True))
        if secret:
            # _base_url: DURACASH_URL, else the address Render's proxy says was asked for. It must
            # match what is registered at Twilio exactly (docs/setup-integrations.md).
            if not twilio_media.signature_ok(self._base_url() + self.path, params, self.headers.get("X-Twilio-Signature"), secret):
                self._json(403, {"error": "Signature check failed."})
                return
        empty = b'<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
        # Twilio answers these words itself. STOP also turns texts off here; none is a message to file.
        if sms.is_stop(params.get("Body", "")) or params.get("OptOutType", "").upper() == "STOP":
            sms.opt_out(params.get("From", ""))
            self._send(200, empty, "text/xml; charset=utf-8")
            return
        if sms.is_keyword(params.get("Body", "")):
            self._send(200, empty, "text/xml; charset=utf-8")
            return
        media = []
        try:
            count = int(params.get("NumMedia", "0") or 0)
        except ValueError:
            count = 0
        for i in range(min(count, 10)):
            if params.get(f"MediaUrl{i}"):
                media.append({"url": params[f"MediaUrl{i}"], "type": params.get(f"MediaContentType{i}", "")})
        text = params.get("Body", "")
        # Download the pictures (outside the lock: it talks to Twilio); what can't be fetched stays a link.
        downloaded, problems = twilio_media.download(media, importer.MAX_FILE_BYTES)
        stored, skipped = self._store_email_files(company_id, {"attachments": downloaded}, "text message")
        got = {f["url"] for f in downloaded}
        links = [m for m in media if m["url"] not in got] if stored or downloaded else media
        if links:
            text += "\n\n" + "\n".join(f"Photo or file sent by text (not downloaded): {m['url']}" for m in links)
        notes = problems + skipped
        sender = params.get("From", "")
        member = auth.member_by_phone(company_id, sms.e164(sender))

        def add(state: dict) -> None:
            for meta in stored:
                importer.register_file(state, meta)
            extra = {"by_text": True, "unknown_sender": not member, **({"media": media} if media else {})}
            if notes:
                extra["skipped_attachments"] = notes
            item = importer.add_item(state, "sms", text=text, sender=sender, file_ids=[m["id"] for m in stored], extra=extra)
            # After the job match, which reads the number and not the name. It only ever suggests:
            # a person files every text, whoever sent it.
            item["from"] = f"{member['name'] if member else 'Unknown sender'} ({sender})"[:200]

        status, _ = self._mutate(company_id, add)
        if status != 200:
            importer.discard(company_id, stored)
        else:
            _queue_for_ocr(company_id, stored)
        body = b'<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
        self._send(200 if status == 200 else 409, body, "text/xml; charset=utf-8")

    # ----- state-changing handlers ("mutate": run under the lock, saved, snapshot returned) -----

    def _m_reset(self, state: dict, m, ctx: "Ctx") -> dict:
        company_id = ctx.company_id
        if company_id == auth.DEMO_COMPANY_ID:
            return demo_state()
        name = state.get("company", {}).get("name", "New company")
        if _text(ctx.body, "confirm").strip() != name:
            raise domain.GateError("Reset not done. Type your company name exactly to confirm.",
                                   ["Reset deletes every job, client and record in this company."])
        # As Delete asks for it: a session left open on a shared computer can't wipe the company (R6-05).
        try:
            right = auth.check_password(ctx.user["id"], ctx.body.get("password"))
        except auth.RateLimited as exc:
            raise domain.GateError(f"Reset not done. {exc}")
        if not right:
            raise domain.GateError("Reset not done. Your password is wrong.", fields={"password": "Enter your password to confirm."})
        if company_exists(company_id):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            storage.write_json(COMPANIES / "snapshots" / f"{company_id}-before-reset-{stamp}.json", state)
        # A reset doesn't restart the trial or drop the Stripe subscription (billing.record).
        # Nor drop the permission profiles: the team's accounts still point at them (A5).
        kept = {k: v for k, v in state.get("company", {}).items() if k in {"trial", "billing", "profiles"}}
        t = trial.status(state)
        if t.get("state") == "ended" and t.get("reason") == "paid":
            # Worked out from the pay apps the reset deletes: write down how it ended.
            kept["trial"] = {**kept.get("trial", {}), "ended": {k: t[k] for k in ("ended_at", "first_paid", "first_paid_job")}}
        fresh = empty_state(name)
        fresh["company"].update(kept)
        return fresh

    def _m_create_job(self, state: dict, m, ctx: "Ctx") -> None:
        body = ctx.body
        # The job's tasks go to the person it is assigned to: the one who made it, unless the
        # form picked another team member (jobs-clients, for tasks-daily's To Do).
        # A picked person must be on the team; the maker, when not on it (support signed in as the
        # company), leaves the job unassigned rather than refusing it.
        picked = _text(body, "assignee_id")
        try:
            assignee_id, assignee_name = _assignee(ctx, picked or ctx.user.get("id", ""))
        except domain.GateError:
            if picked:
                raise
            assignee_id, assignee_name = "", ""
        job = domain.create_job(
            state, _text(body, "name"), _text(body, "customer"), _number(body, "contract_cents", "the contract amount", 0),
            address=_text(body, "address"), approver=_text(body, "approver"), ap_email=_text(body, "ap_email"),
            phone=_text(body, "phone"), role=_text(body, "role"),
            # Blank or left out: what the client usually holds (round 1, item 1).
            retainage_pct=None if body.get("retainage_pct") in (None, "") else _number(body, "retainage_pct", "the retainage percent", 0),
            # "packet_notes" is what pages from before R1-04 send; it is a note on the job record now.
            note=_text(body, "note") or _text(body, "packet_notes"),
            contract_number=_text(body, "contract_number"), actor=ctx.actor,
            # "Same as ABC Builders?" answered with "keep the new name" (Oct 23 note 5).
            new_customer=body.get("new_customer") is True,
            # Round 1: an open job of the same name is asked about, unless kept as a new job.
            ask_same_job=body.get("new_job") is not True,
            # The page says when a person answered who signs off (domain.signer_answered).
            approver_confirmed=body.get("approver_confirmed") is True,
            # J1: the address in four parts; a page that sends only "address" still works.
            address_parts=_address_parts(body), client_type=_text(body, "client_type"),
            started_on=_text(body, "started_on"), anticipated_end_on=_text(body, "anticipated_end_on"),
            period_end_day=_text(body, "period_end_day"),
            assignee_id=assignee_id, assignee_name=assignee_name,
            # S12: what an imported contract said about the client's pay app day and terms.
            payer_days={k: body.get(k) for k in ("payapp_due_day", "payment_terms_days") if k in body},
            # The page's own date: the start date when none was typed (review C3).
            today=_text(body, "today"),
            # Every new job has a schedule of values: one lump-sum line until the person sets one.
            auto_schedule=True, schedule_lines=body.get("sov_lines"), schedule_op=body.get("sov_op_pct"),
        )
        if body.get("days_after_paid") not in (None, ""):   # confirmed from an imported contract: counted from when the client is paid
            prompt_pay.confirm_after_paid(state, job["id"], body["days_after_paid"], ctx.actor, self._viewer_today())
        ctx.reply["job_id"] = job["id"]   # kept with the save's one-time id: a repeat is told which job it made
        _zip_warning(ctx)

    def _m_job_action(self, state: dict, m, ctx: "Ctx") -> None:
        job_id, action, item = m.group(1), m.group(2), m.group(3)
        entry = JOB_ACTIONS.get(action)
        if not entry or entry[0] != (item is not None):
            raise UnknownAction()
        if not may_take(ctx.user, action, state):
            raise OwnerOnly()
        entry[1](self, state, job_id, item, ctx)

    def _m_payapp_attachments(self, state: dict, m, ctx: "Ctx") -> None:
        """What a draft pay app's email carries (M4): {action, record_id | file_id}."""
        body = ctx.body
        domain.change_payapp_attachments(state, m.group(1), m.group(2), _text(body, "action"),
                                         _text(body, "record_id") or _text(body, "file_id"), ctx.actor, read_file=_file_reader(ctx.company_id, ctx.read_ahead))

    def _m_payer_suggestion(self, state: dict, m, ctx: "Ctx") -> None:
        domain.answer_packet_suggestion(state, m.group(1), m.group(2), m.group(3) == "add", ctx.actor)

    def _m_company_update(self, state: dict, m, ctx: "Ctx") -> None:
        domain.update_company(state, ctx.body, ctx.actor)
        co = state.get("company") or {}
        _zip_warning(ctx, {"state": co.get("state"), "zip": co.get("zip")})

    def _m_approvers(self, state: dict, m, ctx: "Ctx") -> None:
        """Who approves pay apps before they go (Round 2 decision 8): the company's list, or one
        client's, which replaces it (same_as_company takes it off)."""
        ids = _list(ctx.body, "user_ids") or []
        if any(not isinstance(x, str) for x in ids):
            raise BadRequest(NOT_UNDERSTOOD)
        payer_id = m.group(1) if m.groups() else ""
        domain.set_payapp_approvers(state, ids, approver_pool(ctx.company_id, state), payer_id=payer_id,
                                    same_as_company=ctx.body.get("same_as_company") is True, actor=ctx.actor)

    def _p_my_name(self, m, ctx: "Ctx") -> None:
        # The name rule (G1): at least one letter or number. Refused under the box (409 fields).
        wrong = domain.check_field("name", ctx.body.get("name") if isinstance(ctx.body.get("name"), str) else "", "name", required=True)
        try:
            if wrong:
                raise auth.AuthError(wrong["name"])
            user = auth.update_name(ctx.user["id"], ctx.body.get("name"))
        except auth.AuthError as exc:
            self._json(409, {"error": str(exc), "fields": {"name": str(exc)}})
            return
        if ctx.company_id:
            # Pay app approvers lists show the name as it is now (B25).
            with company_lock(ctx.company_id):
                state = load_company(ctx.company_id)
                if domain.rename_approver(state, user["id"], user.get("name", "")):
                    save_company(ctx.company_id, state)
        self._json(200, {"user": self._me_user(user)})

    def _p_my_sms(self, m, ctx: "Ctx") -> None:
        """My account: this person's mobile number and whether they agreed to texts (Decision 7)."""
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "The demo account can't save a phone number.", "fields": {"phone": "The demo account can't save a phone number."}})
            return
        typed = _text(ctx.body, "phone").strip()
        phone = sms.e164(typed)
        agreed = ctx.body.get("sms_opt_in") is True
        wrong = ""
        if typed and not phone:
            wrong = "Enter a US mobile number, like (404) 555-0123."
        elif agreed and not phone:
            wrong = "Enter your mobile number to get texts."
        elif phone and phone in sms.client_numbers(company_state(ctx.company_id)):
            wrong = CLIENT_PHONE
        elif agreed and not auth.sms_proven(ctx.user["id"], phone):
            # Agreeing takes effect once a code texted to the number comes back; nothing changes until then.
            code = auth.issue_sms_code(ctx.user["id"], phone)
            if not code:
                other = auth.sms_live_number(ctx.user["id"])
                self._json(429, {"error": f"Five codes were asked for in the last hour, so none was sent to {sms.shown(phone)}. "
                                          + (f"Use the newest one, which went to {sms.shown(other)}, or try again later." if other else "Use the newest one, or try again later.")})
                return
            result = sms.send_code(company_state(ctx.company_id), ctx.company_id, ctx.user["id"], code)
            if result == "sent":
                self._json(200, {"user": self._me_user(auth.session_public(ctx.user["id"]) or ctx.user), "code_sent": True, "sent_to": phone})
                return
            auth.drop_sms_codes(ctx.user["id"])
            wrong = {sms.NOT_SET_UP: "Texts aren't set up on this server, so this number can't be confirmed.",
                     sms.NOT_ALLOWED: "This number isn't on this server's allow-list.",
                     sms.READ_ONLY: "Texts are off while this company is read-only.",
                     sms.CLIENT_NUMBER: CLIENT_PHONE,
                     sms.STOPPED: f"This number replied STOP earlier, so nothing can be texted to it. Text START to {sms.shown(sms.settings()['from'])} first, then try again."}.get(result, "The code couldn't be sent. Check the number and try again.")
        if wrong:
            self._json(409, {"error": wrong, "fields": {"phone": wrong}})
            return
        self._json(200, {"user": self._me_user(auth.set_sms(ctx.user["id"], phone, agreed))})

    def _p_my_sms_confirm(self, m, ctx: "Ctx") -> None:
        """The code texted to the number came back: it is this person's, and texts are on."""
        code = ctx.body.get("code")
        wrong = ""
        if sms.is_client_number(company_state(ctx.company_id), auth.sms_code_number(ctx.user["id"], code)):
            auth.drop_sms_codes(ctx.user["id"])   # a client was given this number since the code went
            wrong = CLIENT_PHONE
        else:
            try:
                self._json(200, {"user": self._me_user(auth.confirm_sms_code(ctx.user["id"], code))})
                return
            except auth.AuthError as exc:
                wrong = str(exc)
        self._json(409, {"error": wrong, "fields": {"sms_code": wrong}})

    def _reminders_reply(self, user: dict, state: dict) -> dict:
        return reminders.page(state, user, datetime.now(timezone.utc))

    def _g_reminders(self, m, user) -> None:
        self._json(200, self._reminders_reply(auth.session_public(user["id"]) or user, company_state(user["company_id"])))

    def _p_reminder_prefs(self, m, ctx: "Ctx") -> None:
        if ctx.company_id == auth.DEMO_COMPANY_ID:
            self._json(409, {"error": "The demo account can't turn reminders on."})
            return
        raw = ctx.body.get("prefs")
        try:
            if not isinstance(raw, dict):
                raise ValueError("Pick in the app, email or text.")
            prefs = reminders.clean_prefs(raw)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        person = auth.session_public(ctx.user["id"]) or ctx.user
        if not person.get("sms_opt_in"):
            # Only a Text newly ticked: one the owner set for them (waiting for their agreement)
            # doesn't stop them saving the rest.
            had = person.get("reminders") or {}
            fields = {k: "Add your mobile number and agree to texts above first." for k, c in prefs.items() if "text" in c and "text" not in (had.get(k) or [])}
            if fields:
                self._json(409, {"error": next(iter(fields.values())), "fields": fields})
                return
        user = auth.set_reminders(ctx.user["id"], prefs)
        self._json(200, self._reminders_reply(user, company_state(ctx.company_id)))

    def _p_reminder_read(self, m, ctx: "Ctx") -> None:
        reminders.mark_read(ctx.company_id, ctx.user["id"], _text(ctx.body, "id"))
        self._json(200, self._reminders_reply(auth.session_public(ctx.user["id"]) or ctx.user, company_state(ctx.company_id)))

    def _m_payer_update(self, state: dict, m, ctx: "Ctx") -> None:
        payer = domain.update_payer(state, m.group(1), ctx.body, ctx.actor)
        if ctx.body.get("approver") and domain.signer_defaulted(payer):
            ctx.reply["signer_needs_confirming"] = True

    def _m_payer_missing(self, state: dict, m, ctx: "Ctx") -> None:
        domain.fill_missing_client_details(state, m.group(1), ctx.body, ctx.actor)

    def _m_payer_waiver_needed(self, state: dict, m, ctx: "Ctx") -> None:
        domain.client_waiver_needed_again(state, m.group(1), ctx.actor)

    def _m_payer_add(self, state: dict, m, ctx: "Ctx") -> None:
        domain.add_payer(state, ctx.body, ctx.actor)

    def _m_payer_merge(self, state: dict, m, ctx: "Ctx") -> None:
        domain.merge_payer(state, m.group(1), _text(ctx.body, "into"), ctx.actor)

    def _m_payer_delete(self, state: dict, m, ctx: "Ctx") -> None:
        domain.delete_payer(state, m.group(1), ctx.actor)



    # ----- compliance documents and lien deadlines (Jobs, Compliance; compliance.py, liens.py) -----

    def _compliance_view(self, company_id: str) -> dict:
        return compliance.view(company_state(company_id), self._viewer_today())

    def _g_compliance(self, m, user) -> None:
        self._json(200, self._compliance_view(user["company_id"]))

    def _m_compliance_doc_add(self, state: dict, m, ctx: "Ctx") -> None:
        doc = compliance.add_doc(state, ctx.body, ctx.actor)
        ctx.reply.update({"doc_id": doc["id"], "compliance": compliance.view(state, self._viewer_today())})

    def _m_compliance_doc_update(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.update_doc(state, m.group(1), ctx.body, ctx.actor)
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _m_compliance_doc_checked(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.confirm_doc(state, m.group(1), ctx.body, ctx.actor, self._viewer_today())
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _m_compliance_requirement_add(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.add_requirement(state, ctx.body, ctx.actor)
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _m_compliance_requirement_delete(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.delete_requirement(state, m.group(1), ctx.actor)
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _m_compliance_settings(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.set_remind_days(state, ctx.body, ctx.actor)
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _m_compliance_liens(self, state: dict, m, ctx: "Ctx") -> None:
        compliance.set_job_liens(state, m.group(1), ctx.body, ctx.actor, self._viewer_today())
        ctx.reply["compliance"] = compliance.view(state, self._viewer_today())

    def _p_compliance_doc_delete(self, m, ctx: "Ctx") -> None:
        """Delete a document and its file: the file leaves the disk once the change is saved."""
        gone: list = []
        status, payload = self._mutate(ctx.company_id, lambda state: gone.extend(compliance.delete_doc(state, m.group(1), ctx.actor)), ctx.user)
        if status == 200:
            importer.discard(ctx.company_id, gone)
            payload = {**payload, "compliance": self._compliance_view(ctx.company_id)}
        self._json(status, payload)

    def _p_compliance_doc_file(self, m, user) -> None:
        """A document's file as the raw body, its name in X-Filename (as the job record's uploads).
        Written before the lock, as the Inbox's uploads; deleted again if the change is refused."""
        filename = unquote(self.headers.get("X-Filename", "") or "upload")
        if self._upload_refused(user):   # the hourly upload limits, as every stored upload (H5)
            return
        data = self._read_raw(importer.MAX_FILE_BYTES)
        user = self._session_user()
        if not user:
            self._json(401, {"error": "Sign in required."})
            return
        if not has_perm(user, "company"):
            self._json(403, {"error": NO_PERMISSION})
            return
        company_id, actor = user["company_id"], user.get("name") or user.get("email") or "owner"
        try:
            compliance.find_doc(company_state(company_id), m.group(1))
            meta = importer.store_bytes(company_id, filename, data, actor)
        except domain.GateError as exc:
            self._json(409, _gate(exc))
            return
        old: list = []
        status, payload = self._mutate(company_id, lambda state: old.extend(compliance.attach_file(state, m.group(1), meta, actor)), user)
        if status == 200:
            importer.discard(company_id, old)
            payload = {**payload, "compliance": self._compliance_view(company_id)}
        else:
            importer.discard(company_id, [meta])
        self._json(status, payload)

    def _g_compliance_doc_file(self, m, user) -> None:
        """A document's file. A W-9 or certified payroll opens only for those with "See payroll and
        sensitive documents", as /api/files/<id> (profiles.may_open_file)."""
        state = company_state(user["company_id"])
        doc = next((d for d in (state.get("compliance") or {}).get("docs", []) if d["id"] == m.group(1)), None)
        if not doc or not doc.get("file_id"):
            self._json(404, {"error": "File not found."})
            return
        if not profiles.may_open_file(user, state, doc["file_id"]):
            self._json(403, {"error": SENSITIVE_WORDS})
            return
        self._serve_file(user["company_id"], state, doc["file_id"])


    # ----- the client's own forms (gcforms.py) -----

    def _client_forms_reply(self, company_id: str, payer_id: str, user: dict) -> dict:
        with company_lock(company_id):
            state = load_company(company_id)
        return gcforms.client_view(state, payer_id, admin=is_helper_admin(user))

    def _g_client_forms(self, m, user) -> None:
        try:
            self._json(200, self._client_forms_reply(user["company_id"], m.group(1), user))
        except domain.GateError as exc:
            self._json(404, {"error": str(exc)})

    def _p_client_form_upload(self, m, user) -> None:
        """A client's blank form, as the raw body with its name in X-Filename (as the job page's
        uploads). Read and stored before the company's lock; removed again if it is refused."""
        payer_id, form_type = m.group(1), m.group(2)
        if form_type not in gcforms.FORM_TYPES:
            self._json(404, {"error": "Not found"})
            return
        filename = unquote(self.headers.get("X-Filename", "") or "form.pdf")
        if self._upload_refused(user):   # the hourly upload limits, as every stored upload (H5)
            return
        data = self._read_raw(importer.MAX_FILE_BYTES)
        user = self._session_user()   # still signed in, and still allowed, now the upload is here?
        if not user:
            self._json(401, self._signed_out())
            return
        if not has_perm(user, "company"):
            self._json(403, {"error": NO_PERMISSION})
            return
        actor = user.get("name") or user.get("email") or "owner"
        company_id = user["company_id"]
        name = importer.safe_name(filename)
        if not name.lower().endswith(".pdf"):
            name = (name.rsplit(".", 1)[0] if "." in name else name) + ".pdf"
        try:
            info = gcforms.read_upload(data)
            meta = importer.store_bytes(company_id, name, data, actor)
        except domain.GateError as exc:
            self._json(409, _gate(exc))
            return
        admin = is_helper_admin(user)
        dropped: list = []   # versions past gcforms.MAX_VERSIONS: their files leave the disk (and the storage count)

        def add(st: dict) -> None:
            before = {m["id"]: m for m in gcforms.file_metas(st)}
            gcforms.add_template(st, payer_id, form_type, meta, info, actor, duracash=admin)
            after = {m["id"] for m in gcforms.file_metas(st)}
            dropped.extend(m for fid, m in before.items() if fid not in after)
        status, payload = self._mutate(company_id, add, user)
        if status != 200:
            importer.discard(company_id, [meta])
            self._json(status, payload)
            return
        importer.discard(company_id, dropped)
        self._json(200, {**payload, "client_forms": self._client_forms_reply(company_id, payer_id, user)})

    def _m_client_form_match(self, state: dict, m, ctx: "Ctx") -> None:
        gcforms.save_mapping(state, m.group(1), m.group(2), ctx.body, ctx.actor)
        ctx.reply["client_forms"] = gcforms.client_view(state, m.group(1), admin=is_helper_admin(ctx.user))

    def _m_client_form_note(self, state: dict, m, ctx: "Ctx") -> None:
        if not is_helper_admin(ctx.user):
            raise OwnerOnly()   # only the Duracash team says it set a form up
        gcforms.set_note(state, m.group(1), m.group(2), _text(ctx.body, "note", limit=gcforms.MAX_NOTE), ctx.actor)
        ctx.reply["client_forms"] = gcforms.client_view(state, m.group(1), admin=True)

    def _m_client_form_retire(self, state: dict, m, ctx: "Ctx") -> None:
        gcforms.retire(state, m.group(1), m.group(2), ctx.actor)
        ctx.reply["client_forms"] = gcforms.client_view(state, m.group(1), admin=is_helper_admin(ctx.user))

    def _m_client_form_send(self, state: dict, m, ctx: "Ctx") -> None:
        gcforms.set_send(state, m.group(1), _text(ctx.body, "send"), ctx.actor)
        ctx.reply["client_forms"] = gcforms.client_view(state, m.group(1), admin=is_helper_admin(ctx.user))

    def _g_client_form_pdf(self, m, user) -> None:
        """The blank as uploaded, or a preview with made-up values (?grid=1: a half-inch grid to
        read positions off; fields filled are outlined)."""
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        tpl = next((t for t in gcforms.templates(state, m.group(1), active_only=False) if t["id"] == m.group(2)), None)
        if not tpl:
            self._json(404, {"error": "That form isn't set up for this client."})
            return
        name = re.sub(r"[^A-Za-z0-9._-]", "-", f"{tpl['form_type']}-v{tpl['version']}-{m.group(3)}") + ".pdf"
        try:
            if m.group(3) == "blank":
                pdf = gcforms.blank_bytes(user["company_id"], tpl)
            else:
                values, rows = gcforms.sample_values(state, m.group(1))
                grid = (parse_qs(urlparse(self.path).query).get("grid") or [""])[0] == "1"
                pdf, _ = gcforms.fill_template(user["company_id"], tpl, values, rows, grid=grid, boxes=grid)
        except OSError:
            self._json(404, {"error": "The client's blank form is missing from storage. Upload it again."})
            return
        except domain.GateError as exc:
            self._json(409, {"error": str(exc)})
            return
        self._send(200, pdf, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"})

    def _g_payapp_client_forms(self, m, user) -> None:
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        try:
            self._json(200, gcforms.payapp_view(state, m.group(1), m.group(2)))
        except domain.GateError as exc:
            self._json(404, {"error": str(exc)})

    def _g_payapp_client_form_pdf(self, m, user) -> None:
        """One pay app, or a lien waiver for it, filled in on the client's form: the preview
        before sending, and the waiver to print and sign."""
        if m.group(3) not in gcforms.FORM_TYPES:
            self._json(404, {"error": "Not found"})
            return
        with company_lock(user["company_id"]):
            state = load_company(user["company_id"])
        try:
            pdf, name, problems = gcforms.for_invoice(state, user["company_id"], m.group(1), m.group(2), m.group(3))
        except domain.GateError as exc:
            self._json(409, {"error": str(exc)})
            return
        if not pdf:
            self._json(404, {"error": problems[0] if problems else "Not found"})
            return
        self._send(200, pdf, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"})


# DocuSign's handlers (docusign_http.py) join the request handler.
docusign_http.install(Handler, sys.modules[__name__])


class UnknownAction(Exception):
    """A job action the route table doesn't know: answered with 404."""


class OwnerOnly(Exception):
    """A job action only an owner may take: answered with 403."""


@dataclass
class Ctx:
    """A signed-in request with its JSON body."""
    user: dict
    body: dict
    company_id: str
    actor: str
    # Fields a "mutate" handler adds to the snapshot it answers with.
    reply: dict = field(default_factory=dict)
    # Files the document check will want, read before the company's lock (_read_ahead).
    read_ahead: dict = field(default_factory=dict)


@dataclass
class Route:
    method: str
    pattern: str
    handler: str
    access: str = "public"
    owner: bool = False   # only the Owner profile
    perm: str = ""        # the permission it needs (S6, domain/profiles.py PERMISSIONS)

    def __post_init__(self) -> None:
        self.regex = re.compile(self.pattern)


TOKEN_LINK = r"([a-z0-9-]{1,40})\.([A-Za-z0-9_-]{20,64})"
ROUTES = [
    # One block per work stream for its new routes (the first match wins, so these come before
    # the catch-alls below, like /api/jobs/<id>/<action>). Each stream adds lines to its own block.
    # == stream: foundation ==

    # == stream: comms-data ==
    Route("GET", r"/api/inbox", "_g_inbox_page", "user"),
    Route("GET", r"/api/payapps/sent", "_g_sent_payapps", "user"),
    Route("GET", r"/api/export/(jobs|payapps|payments|change-orders)\.csv", "_g_export_csv", "user"),
    Route("GET", r"/api/import/field", "_g_field_imports", "user"),
    Route("POST", r"/api/import/field/file", "_p_field_file", "user"),
    Route("POST", r"/api/import/field/preview", "_p_field_preview", "body"),
    Route("POST", r"/api/import/field/apply", "_m_field_apply", "mutate"),
    Route("POST", r"/api/import/field/cancel", "_p_field_cancel", "body"),
    Route("POST", r"/api/import/field/undo", "_m_field_undo", "mutate", perm="manage_jobs"),   # as Delete on a job record

    # == stream: tasks-daily ==
    Route("POST", r"/api/tasks/assign", "_p_task_assign", "body"),
    Route("POST", r"/api/tasks/(task-[0-9a-f]{8})/done", "_p_task_done", "body"),
    Route("POST", r"/api/tasks/(task-[0-9a-f]{8})", "_p_task_edit", "body"),
    Route("POST", r"/api/tasks", "_p_task_add", "body"),
    Route("POST", r"/api/record-words", "_p_record_words", "body"),
    Route("GET", r"/api/day-pages/(file-[0-9a-f]{16})", "_g_day_page", "user"),
    Route("POST", r"/api/day-pages/(file-[0-9a-f]{16})/remove", "_p_day_page_remove", "body"),

    # == stream: jobs-clients ==
    Route("GET", r"/api/payers/([^/]+)/jobs", "_g_payer_jobs", "user"),
    Route("GET", r"/api/payers/([^/]+)/client-forms", "_g_client_forms", "user"),
    Route("GET", r"/api/payers/([^/]+)/client-forms/(gcf-[0-9a-f]{10})/(blank|sample)\.pdf", "_g_client_form_pdf", "user"),
    Route("POST", r"/api/payers/([^/]+)/client-forms/upload/([a-z_]+)", "_p_client_form_upload", "user", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/client-forms/(gcf-[0-9a-f]{10})/match", "_m_client_form_match", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/client-forms/(gcf-[0-9a-f]{10})/note", "_m_client_form_note", "mutate"),
    Route("POST", r"/api/payers/([^/]+)/client-forms/(gcf-[0-9a-f]{10})/retire", "_m_client_form_retire", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/client-forms/send", "_m_client_form_send", "mutate", perm="company"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)/client-forms", "_g_payapp_client_forms", "user"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)/client-form/([a-z_]+)\.pdf", "_g_payapp_client_form_pdf", "user"),
    Route("GET", r"/api/jobs/([^/]+)/archive/job-file\.zip", "_g_job_archive", "user", perm="sensitive_docs"),
    Route("POST", r"/api/contract/read", "_p_contract_read", "user"),

    # == stream: payapps-cos ==

    # == stream: docusign == (docusign_http.py)
    Route("GET", r"/api/docusign/status", "_g_docusign_status", "user"),
    Route("GET", r"/api/docusign/callback", "_g_docusign_callback"),
    Route("GET", r"/api/docusign/return", "_g_docusign_return"),
    Route("POST", r"/api/docusign/connect", "_p_docusign_connect", "body", perm="company"),
    Route("POST", r"/api/docusign/disconnect", "_p_docusign_disconnect", "body", perm="company"),
    Route("POST", r"/api/docusign/settings", "_p_docusign_settings", "body", perm="company"),
    Route("POST", r"/api/docusign/sign", "_p_docusign_sign", "body"),
    Route("POST", r"/api/docusign/check", "_p_docusign_check", "body"),
    Route("POST", r"/api/docusign/webhook", "_p_docusign_webhook"),

    # == stream: paperwork-waivers-retainage ==
    Route("GET", r"/api/waiver-forms", "_g_waiver_forms", "user"),
    Route("POST", r"/api/jobs/([^/]+)/payapp/([^/]+)/attachments", "_m_payapp_attachments", "mutate"),

    # == stream: settings-auth ==
    Route("POST", r"/api/auth/ping", "_p_ping", "body"),
    Route("GET", r"/api/auth/sessions", "_g_sessions", "user"),
    Route("POST", r"/api/auth/sessions/end", "_p_sessions_end", "body"),
    Route("POST", r"/api/auth/password/code", "_p_password_code", "body"),
    Route("POST", r"/api/me/appearance", "_p_appearance", "body"),
    # Only the Owner profile adds, changes or deletes profiles (A4): someone who manages the
    # team can't give their own profile everything.
    Route("POST", r"/api/team/profiles", "_p_profile_save", "body", perm="team", owner=True),
    Route("POST", r"/api/team/profiles/([^/]+)", "_p_profile_save", "body", perm="team", owner=True),
    Route("POST", r"/api/team/profiles/([^/]+)/delete", "_p_profile_delete", "body", perm="team", owner=True),
    Route("POST", r"/api/team/admin", "_p_admin_hand_over", "body"),

    # == stream: compliance ==
    Route("GET", r"/api/compliance", "_g_compliance", "user"),
    Route("GET", r"/api/compliance/docs/(" + compliance.DOC_ID + r")/file", "_g_compliance_doc_file", "user"),
    Route("POST", r"/api/compliance/docs", "_m_compliance_doc_add", "mutate", perm="company"),
    Route("POST", r"/api/compliance/docs/(" + compliance.DOC_ID + r")/file", "_p_compliance_doc_file", "user", perm="company"),
    Route("POST", r"/api/compliance/docs/(" + compliance.DOC_ID + r")/delete", "_p_compliance_doc_delete", "body", perm="company"),
    Route("POST", r"/api/compliance/docs/(" + compliance.DOC_ID + r")/checked", "_m_compliance_doc_checked", "mutate", perm="company"),
    Route("POST", r"/api/compliance/docs/(" + compliance.DOC_ID + r")", "_m_compliance_doc_update", "mutate", perm="company"),
    Route("POST", r"/api/compliance/requirements", "_m_compliance_requirement_add", "mutate", perm="company"),
    Route("POST", r"/api/compliance/requirements/(" + compliance.REQ_ID + r")/delete", "_m_compliance_requirement_delete", "mutate", perm="company"),
    Route("POST", r"/api/compliance/settings", "_m_compliance_settings", "mutate", perm="company"),
    Route("POST", r"/api/compliance/liens/([^/]+)", "_m_compliance_liens", "mutate", perm="manage_jobs"),

    # pages and feeds
    Route("GET", r"/healthz", "_g_healthz"),
    Route("GET", r"/(terms|privacy)", "_g_legal"),
    Route("GET", r"/favicon\.ico", "_g_favicon"),
    Route("GET", r"/api/calendar/([^/]+?)\.ics", "_g_calendar"),
    Route("GET", r"/p/" + TOKEN_LINK + r"(/pdf|/file/[A-Za-z0-9_-]{1,64})?", "_g_payer_page"),
    Route("GET", r"/s/" + TOKEN_LINK, "_g_co_sign"),
    Route("GET", r"/o/" + TOKEN_LINK + r"\.gif", "_g_open_pixel"),
    # signed-in reads
    Route("GET", r"/api/auth/me", "_g_me"),
    Route("GET", r"/api/auth/demo-available", "_g_demo_available"),
    Route("GET", r"/api/state", "_g_state", "user"),
    Route("GET", r"/api/jobs", "_g_jobs", "user"),
    Route("GET", r"/api/jobs/([^/]+)/final-preview", "_g_final_preview", "user"),
    Route("GET", r"/api/jobs/([^/]+)", "_g_job", "user"),
    Route("GET", r"/api/(outbox|audit)", "_g_log_page", "user"),
    Route("GET", r"/api/timeline", "_g_timeline", "user"),
    Route("GET", r"/api/export", "_g_export", "user"),
    Route("GET", r"/api/export/with-files\.zip", "_g_export_files", "user"),
    Route("GET", r"/api/team", "_g_team", "user"),
    Route("GET", r"/api/metrics", "_g_metrics", "user", perm="financials"),
    Route("GET", r"/api/financials\.csv", "_g_financials_csv", "user", perm="financials"),
    Route("GET", r"/api/financials", "_g_financials", "user", perm="financials"),
    Route("GET", r"/api/qbo/status", "_g_qbo_status", "user"),
    Route("GET", r"/api/billing", "_g_billing", "user"),
    Route("GET", r"/api/qbo/reconcile", "_g_qbo_reconcile", "user", perm="financials"),
    Route("GET", r"/api/qbo/callback", "_g_qbo_callback"),
    Route("GET", r"/api/qbo/items", "_g_qbo_items", "user", perm="financials"),
    Route("GET", r"/api/qbo/customers", "_g_qbo_customers", "user", perm="financials"),
    Route("GET", r"/api/import/settings", "_g_import_settings", "user"),
    Route("GET", r"/api/storage", "_g_storage", "user"),
    Route("GET", r"/api/files/([^/]+)", "_g_file", "user"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)\.pdf", "_g_payapp_pdf", "user"),
    Route("GET", r"/api/jobs/([^/]+)/waiver-form/(interim|final)\.pdf", "_g_waiver_form_pdf", "user"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)\.csv", "_g_payapp_csv", "user"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)/figures", "_g_payapp_figures", "user"),
    Route("GET", r"/api/jobs/([^/]+)/payapp/([^/]+)/page", "_g_payapp_page", "user"),
    Route("GET", r"/api/jobs/([^/]+)/co/([^/]+)/page", "_g_co_page", "user"),
    Route("GET", r"/api/helper/review", "_g_helper_review", "user"),
    Route("GET", r"/api/admin/companies", "_g_admin_companies", "user"),
    # signing in, and links people outside the company use
    Route("POST", r"/api/auth/login", "_p_login"),
    Route("POST", r"/api/auth/signup", "_p_signup"),
    Route("POST", r"/api/auth/demo", "_p_demo"),
    Route("POST", r"/api/auth/logout", "_p_logout"),
    Route("POST", r"/api/auth/forgot", "_p_forgot"),
    Route("POST", r"/api/auth/reset", "_p_reset_password"),
    Route("POST", r"/api/auth/verify", "_p_verify"),
    Route("POST", r"/api/auth/invite-info", "_p_invite_info"),
    Route("POST", r"/api/auth/accept-invite", "_p_accept_invite"),
    Route("POST", r"/api/inbound/email/([^/]+)", "_p_inbound_email"),
    Route("POST", r"/api/inbound/sms/([^/]+)", "_p_inbound_sms"),
    Route("POST", r"/api/mail-events/([^/]+)", "_p_mail_events"),
    Route("POST", r"/p/" + TOKEN_LINK + r"/received", "_p_payer_received"),
    Route("POST", r"/p/" + TOKEN_LINK + r"/approve", "_p_payer_approve"),
    Route("POST", r"/p/" + TOKEN_LINK + r"/question", "_p_payer_question"),
    Route("POST", r"/s/" + TOKEN_LINK + r"/sign", "_p_co_sign"),
    Route("POST", r"/share", "_p_share"),
    Route("POST", r"/api/stripe/webhook", "_p_stripe_webhook"),
    # signed in
    Route("POST", r"/api/import/file", "_p_import_file", "user"),
    Route("POST", r"/api/helper/ask", "_p_helper_ask", "body"),
    Route("POST", r"/api/helper/feedback", "_p_helper_feedback", "body"),
    Route("POST", r"/api/helper/(answers|resolve)", "_p_helper_admin", "body"),
    Route("POST", r"/api/auth/resend-verify", "_p_resend_verify", "body"),
    Route("POST", r"/api/auth/password", "_p_password", "body"),
    Route("POST", r"/api/auth/2fa/(begin|enable|disable)", "_p_two_step", "body"),
    Route("POST", r"/api/import/payments-csv", "_p_payments_csv", "body"),
    Route("POST", r"/api/import/quantities/preview", "_p_qty_preview", "body"),
    Route("POST", r"/api/import/rotate", "_p_rotate", "body", perm="company"),
    Route("POST", r"/api/qbo/connect", "_p_qbo_connect", "body", perm="company"),
    Route("POST", r"/api/billing/checkout", "_p_billing_checkout", "body", perm="billing"),
    Route("POST", r"/api/billing/portal", "_p_billing_portal", "body", perm="billing"),
    Route("POST", r"/api/qbo/disconnect", "_p_qbo_disconnect", "body", perm="company"),
    Route("POST", r"/api/qbo/payments", "_p_qbo_payments", "body", perm="record_payments"),
    # Sending pay apps to QuickBooks and what they go in on: the financials permission (qbo_sync.py);
    # choosing items and linking clients also needs "company" (connections), checked in the handler.
    Route("POST", r"/api/qbo/push", "_p_qbo_push", "body", perm="financials"),
    Route("POST", r"/api/qbo/settings", "_p_qbo_settings", "body", perm="company"),
    Route("POST", r"/api/qbo/link", "_p_qbo_link", "body", perm="company"),
    Route("POST", r"/api/qbo/sync", "_p_qbo_sync", "body", perm="record_payments"),
    Route("POST", r"/api/onboarding/dismiss", "_p_onboarding_dismiss", "body"),
    Route("POST", r"/api/team/invite", "_p_team_invite", "body", perm="team"),
    Route("POST", r"/api/team/invites/([^/]+)/revoke", "_p_team_revoke", "body", perm="team"),
    Route("POST", r"/api/team/reminders", "_p_team_reminders", "body", perm="team"),
    Route("POST", r"/api/team/([^/]+)/role", "_p_team_role", "body", perm="team"),
    Route("POST", r"/api/team/([^/]+)/remove", "_p_team_remove", "body", perm="team"),
    Route("POST", r"/api/account/delete", "_p_account_delete", "body"),   # the Company Admin only (S8)
    Route("POST", r"/api/sov/parse", "_p_sov_parse", "body"),
    Route("POST", r"/api/sov/file", "_p_sov_file", "user"),
    Route("POST", r"/api/outbox/([^/]+)/retry", "_p_outbox_retry", "body"),
    Route("POST", r"/api/outbox/([^/]+)/resend", "_p_outbox_resend", "body"),
    Route("POST", r"/api/share/claim", "_p_share_claim", "body"),
    # changes to the company's state
    Route("POST", r"/api/reset", "_m_reset", "mutate", perm="data"),
    Route("POST", r"/api/jobs", "_m_create_job", "mutate"),
    Route("POST", r"/api/jobs/([^/]+)/([a-z-]+)(?:/([^/]+))?", "_m_job_action", "mutate"),
    Route("POST", r"/api/payers/([^/]+)/suggestion/([^/]+)/(add|dismiss)", "_m_payer_suggestion", "mutate", perm="company"),
    Route("POST", r"/api/payers", "_m_payer_add", "mutate"),
    Route("POST", r"/api/payers/([^/]+)/update", "_m_payer_update", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/missing", "_m_payer_missing", "mutate"),
    Route("POST", r"/api/payers/([^/]+)/waiver-needed", "_m_payer_waiver_needed", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/merge", "_m_payer_merge", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/delete", "_m_payer_delete", "mutate", perm="company"),
    Route("POST", r"/api/import/payments-apply", "_m_payments_apply", "mutate", perm="record_payments"),
    Route("POST", r"/api/import/quantities/apply", "_m_qty_apply", "mutate"),
    Route("POST", r"/api/import/text", "_m_import_text", "mutate"),
    Route("POST", r"/api/inbox/([^/]+)/([a-z-]+)", "_m_inbox", "mutate"),
    Route("POST", r"/api/company", "_m_company_update", "mutate", perm="company"),
    Route("POST", r"/api/approvers", "_m_approvers", "mutate", perm="company"),
    Route("POST", r"/api/payers/([^/]+)/approvers", "_m_approvers", "mutate", perm="company"),
    Route("POST", r"/api/auth/name", "_p_my_name", "body"),
    Route("POST", r"/api/auth/sms", "_p_my_sms", "body"),
    Route("POST", r"/api/auth/sms/confirm", "_p_my_sms_confirm", "body"),
    Route("GET", r"/api/reminders", "_g_reminders", "user"),
    Route("POST", r"/api/reminders/prefs", "_p_reminder_prefs", "body"),
    Route("POST", r"/api/reminders/read", "_p_reminder_read", "body"),
]


def _sheet_text(body: dict) -> str:
    """A sheet sent as CSV text ("csv") or an Excel file ("xlsx", base64), as CSV text."""
    xlsx = _text(body, "xlsx", limit=MAX_BODY_BYTES)
    if xlsx:
        try:
            raw = base64.b64decode(xlsx, validate=True)
        except ValueError:
            raise BadRequest("Send the Excel file again.")
        text = qbo_csv.xlsx_to_csv(raw, digits=3)
        if not text:
            raise domain.GateError("That Excel file couldn't be read. Save it as CSV and try again.")
        return text
    text = _text(body, "csv", limit=qty_import.MAX_TEXT)
    if not text.strip():
        raise domain.GateError("Choose a CSV or Excel file with the quantities.")
    return text


def _add_co(st: dict, job_id: str, c: Ctx) -> None:
    """New change order (M7-M9): the reason is always checked here, so a request without one is refused."""
    body = c.body
    items = _list(body, "items") or []
    support = _list(body, "support_record_ids") or []
    if any(not isinstance(x, dict) for x in items) or any(not isinstance(x, str) for x in support):
        raise BadRequest(NOT_UNDERSTOOD)
    domain.add_change_order(
        st, job_id, _text(body, "title"), _number(body, "amount_cents", "the change order amount", 0), c.actor,
        description=_text(body, "description"), schedule_days=_number(body, "schedule_days", "the schedule change in days", 0),
        reason=_text(body, "reason"), pricing=_text(body, "pricing"), contract_ref=_text(body, "contract_ref"),
        items=[{"label": _text(x, "label"), "amount_cents": domain.parse_int(x.get("amount_cents"), "the amount", f"item_amount_{n}", 0)}
               for n, x in enumerate(items)],
        support_record_ids=support, work_started_on=_text(body, "work_started_on"),
    )


def _price_co(st: dict, job_id: str, co_id: str, c: Ctx) -> None:
    items = _list(c.body, "items") or []
    if any(not isinstance(x, dict) for x in items):
        raise BadRequest(NOT_UNDERSTOOD)
    domain.price_change_order(st, job_id, co_id, _number(c.body, "amount_cents", "the change order amount", 0),
                              [{"label": _text(x, "label"), "amount_cents": domain.parse_int(x.get("amount_cents"), "the amount", f"item_amount_{n}", 0)}
                               for n, x in enumerate(items)], c.actor)


def approver_pool(company_id: str, state: dict) -> dict:
    """{user id: name} of the team members whose permissions include approving pay apps (Round 2
    decision 8): the only people who can be named as approvers."""
    return {u["id"]: u.get("name") or u.get("email") or "" for u in auth.team(company_id)["users"]
            if profiles.has_perm(u, domain.APPROVE_PERM, state)}


def _co_args(ctx: Ctx) -> dict:
    return {"link_base": app_url(), "company_id": ctx.company_id}


def _request_co_signature(st: dict, job_id: str, co_id: str, c: Ctx) -> str:
    """The contractor reads plain words when signing links can't be made; the reason is logged here."""
    if not app_url():
        log_json("warn", msg="no signing link: DURACASH_URL is not set on the server", company=c.company_id)
    return domain.request_co_signature(st, job_id, co_id, c.actor, **_co_args(c))


def _confirmed(c: Ctx, what: str = "the pay app") -> None:
    """Emails go out from the signed-in person's address, so on a server that sends mail it must
    be confirmed first. The Outbox used to hold them without a word (mailer.UNVERIFIED); now the
    tap that would send is refused with the reason, before anything changes (R1-07)."""
    if c.company_id != auth.DEMO_COMPANY_ID and mailer.configured() and not c.user.get("email_verified"):
        raise domain.GateError(f"Confirm your email first so {what} goes out from you. Open the link we emailed you, or send it again.")


def _revise(state: dict, job_id: str, invoice_id: str, ctx: "Ctx") -> None:
    """Revise a sent pay app: its PDF as the client got it is saved first, as a file of the company."""
    def save_pdf(job: dict, invoice: dict) -> str:
        pdf, _ = payapp_pdf.for_invoice(state, job["id"], invoice["id"])
        if not pdf:
            return ""
        name = f"{invoice['number']} as {'submitted' if invoice.get('submitted') else 'sent'} {domain.sent_day(invoice)}.pdf"
        meta = importer.save_file(state, ctx.company_id, name, pdf, ctx.actor)
        meta["revision_of"] = invoice["id"]
        return meta["id"]
    domain.revise_sent_pay_app(state, job_id, invoice_id, _text(ctx.body, "reason"), ctx.actor, save_pdf=save_pdf, report=ctx.reply)


def _sends(what: str, run):
    """A JOB_ACTIONS handler that emails the payer: refused until the sender's email is confirmed."""
    def handler(h, st, j, i, c):
        _confirmed(c, what)
        return run(h, st, j, i, c)
    return handler


def _import_qbo(h, st, j, i, c):
    if c.company_id != auth.DEMO_COMPANY_ID:
        raise domain.GateError("The sample import only runs on the demo account. Connect QuickBooks on Settings, Company to read your payments.")
    domain.import_sample_qbo_payment(st, j, c.actor)


def _progress(h, st, j, i, c):
    """Progress in dollars: the total done so far, or this draw (period_cents), which the
    domain adds to what is already billed (R3-01)."""
    body = c.body
    runs_to = _text(body, "period_to")   # the date the pay app runs to (R4-04); blank is today
    if body.get("period_cents") not in (None, ""):
        return domain.record_progress(st, j, 0, _text(body, "notes"), c.actor, period_cents=_number(body, "period_cents", "this draw"), period_end=runs_to)
    return domain.record_progress(st, j, _number(body, "completed_cents", "the total done so far", 0), _text(body, "notes"), c.actor, period_end=runs_to)


def _sov_progress(h, st, j, i, c):
    """Progress on the schedule of values. With amounts (line id -> dollars), the draft then bills
    those amounts on its lines: "Bill by dollars instead" on a one-line schedule (Round 1, item 10)
    sends the line's % done and the exact dollars typed. One request: a refused amount leaves no draft."""
    amounts = c.body.get("amounts")
    done = c.body.get("done")
    if isinstance(amounts, dict) and amounts:
        # A draw under a tenth of a percent keeps its dollars; a new amount on the open draft at
        # the same quantities changes only its amounts (Round 1 hunt).
        done = domain.done_for_amounts(st, j, done, amounts)
        if domain.drafted_at(st, j, done) and not c.body.get("stored"):
            return domain.set_payapp_amounts(st, j, amounts, c.actor, period_end=_text(c.body, "period_to") or None, notes=_text(c.body, "notes"))
    out = domain.record_sov_progress(st, j, done, _text(c.body, "notes"), c.actor, stored=c.body.get("stored"),
                                     period_end=_text(c.body, "period_to"), keep_amounts=isinstance(amounts, dict) and bool(amounts))
    if isinstance(amounts, dict) and amounts:
        job = next(x for x in st["jobs"] if x["id"] == j)
        draft = next((inv for inv in job["invoices"] if inv["status"] in domain.DRAFT_STATUSES), None)
        drafted = {e["line_id"]: e["amount_cents"] for e in (draft or {}).get("sov_sheet") or []}
        changed = {k: v for k, v in amounts.items() if not (isinstance(v, str) and v.strip() and _cents_or_none(v) == drafted.get(k))}
        if changed:
            out = domain.set_payapp_amounts(st, j, changed, c.actor)
    return out


def _cents_or_none(text: str) -> "int | None":
    try:
        return sov.to_cents(text, "Amount")
    except sov.SovError:
        return None


def _may_change_contract(c: "Ctx", st: dict) -> bool:
    """A schedule saved as the new contract amount changes the contract: that takes manage_jobs
    (Round 1, item 2), the same as Edit job. Without it the request is refused, not half-done."""
    if c.body.get("update_contract") is not True:
        return False
    if not may_take(c.user, "edit", st):
        raise OwnerOnly()
    return True


def _retainage(h, st, j, i, c):
    """Ask for retainage: all of it, or amount_cents of it (R4-07). With an unconditional waiver in
    the closeout documents, only an owner gives the reason it goes (M14)."""
    amount = c.body.get("amount_cents")
    override = _text(c.body, "unconditional_override").strip()
    if override and c.user.get("role", "owner") != "owner":
        raise domain.GateError("Only an owner can ask for retainage with an unconditional waiver attached.")
    return domain.chase_retainage(st, j, c.actor, amount_cents=None if amount in (None, "") else _number(c.body, "amount_cents", "the retainage to ask for"),
                                  unconditional_override=override, read_file=_file_reader(c.company_id, c.read_ahead),
                                  today=_senders_day(h, c))


def _answerer(c: "Ctx", st: dict) -> "domain.Answerer":
    """Who is answering which waiver a file is, from their profile (domain.Answerer): setting or
    changing a waiver answer, by any route, takes send_payapps (ask_retainage on a retainage
    request), and an unconditional answer is taken back only by whoever gave it or an owner."""
    return domain.Answerer(send_payapps=profiles.has_perm(c.user, "send_payapps", st), ask_retainage=profiles.has_perm(c.user, "ask_retainage", st),
                           owner=c.user.get("role", "owner") == "owner", id=str(c.user.get("id") or ""))


NOT_YOURS_TO_OPEN = "Payroll, time sheets, lien waivers and contracts can be changed to another kind only by someone with \"See payroll and sensitive documents\"."


def _stays_private(c: "Ctx", st: dict, change) -> dict:
    """An edit of a job record or an Inbox item by someone who can't open payroll and sensitive files:
    it can't make one of those files, or the text of one with no file, a kind that everybody reads
    (payroll changed to a note, then downloaded). What they made that kind themselves they may
    change back, so who closed it is kept by their user id (profiles.note_who_closed)."""
    before = profiles.closed_now(st)
    done = change()
    if not profiles.has_perm(c.user, "sensitive_docs", st) and profiles.reopened(before, st, c.user):
        raise domain.GateError(NOT_YOURS_TO_OPEN)
    profiles.note_who_closed(before, st, c.user)
    return done


def _shown(body: dict) -> list | None:
    """The records a page was showing when Confirm was tapped; None from a page that doesn't say."""
    shown = body.get("shown")
    return [str(r) for r in shown] if isinstance(shown, list) else None


def _skip_item(st: dict, j: str, i: str, c: "Ctx") -> dict:
    """Not needed. A whole client's rule or list is the client's settings: without that permission
    the whole client is refused, and any other item comes off this pay app only."""
    on_client = profiles.has_perm(c.user, "company", st)
    whole_client = c.body.get("whole_client") is True
    if whole_client and not on_client:
        raise OwnerOnly()
    return domain.skip_packet_item(st, j, i, _text(c.body, "reason"), c.actor, whole_client=whole_client, on_client=on_client,
                                   may_override=profiles.has_perm(c.user, "send_payapps", st))


def _senders_day(h, c: "Ctx") -> str:
    """The person's own date as the page sent it: `today` in the body, else the header every
    change carries (_page_day). The domain keeps it only within a day of UTC's (local_today)."""
    return _text(c.body, "today") or (h._page_day() if hasattr(h, "_page_day") else "")


def _submit_another_way(h, st, j, i, c):
    """Approve & send for a pay app submitted outside Duracash (domain/another_way.py): the same checks,
    and no email, so it doesn't wait for the person's own email to be confirmed (_sends)."""
    said = domain.check_waiver_signed(c.body, h._viewer_today())   # was a waiver signed with it (domain/gawaivers.py)
    draft = next((x["id"] for job in st.get("jobs", []) if job["id"] == j for x in job.get("invoices", []) if x.get("status") in domain.DRAFT_STATUSES), "")
    job = _send_payapp(h, st, j, i, c, outside={k: _text(c.body, k, limit=200) for k in ("how", "name", "confirmation", "on")})
    if said and draft and c.body.get("check_only") is not True:
        domain.set_waiver_signed(st, j, draft, said, c.actor, h._viewer_today())
    return job


def _resolve(h, st, j, i, c):
    """I have this. On a lien waiver it can say too whether one was signed, and its date (domain/gawaivers.py)."""
    said = domain.check_waiver_signed(c.body, h._viewer_today())
    job = domain.resolve_packet_item(st, j, i, c.actor, reason=_text(c.body, "reason"), may_override=profiles.has_perm(c.user, "send_payapps", st))
    item, inv = domain._find_packet_item(job, i)
    if said and domain.is_waiver_item(item):
        domain.set_waiver_signed(st, j, inv["id"] if inv else domain.RETAINAGE_WAIVER, said, c.actor, h._viewer_today(), upcoming=True)
    return job


def _pull_back(h, st, j, i, c):
    """Pull back emails the client, unless every version was submitted another way. It asks whether a
    waiver was signed where nobody has said (domain/gawaivers.py)."""
    if c.body.get("waiver_answer") and domain.check_waiver_signed(c.body, h._viewer_today()):
        domain.set_waiver_signed(st, j, i, c.body, c.actor, h._viewer_today())
    inv = next((x for job in st.get("jobs", []) if job["id"] == j for x in job.get("invoices", []) if x["id"] == i), {})
    if domain.emailed_version(inv):
        _confirmed(c, "the email")
    return domain.void_sent_pay_app(st, j, i, _text(c.body, "reason"), c.actor)


def _send_payapp(h, st, j, i, c, outside: dict | None = None):
    """Approve & send. Sending with a signed unconditional waiver attached takes a reason, and
    only an owner may give one (M14)."""
    override = _text(c.body, "unconditional_override").strip()
    if override and c.user.get("role", "owner") != "owner":
        raise domain.GateError("Only an owner can send a pay app with an unconditional waiver attached.")
    soft = c.body.get("soft_checks")

    def their_form(state: dict, job_id: str) -> None:
        # A client whose emails carry their own form: refused while that form can't be filled right.
        # Asked by approve_and_send after a stale screen, hard stops and soft checks, before the
        # waivers and approvals: those are about this pay app; this is about the client's setup.
        problems = gcforms.send_problems(state, job_id)
        if problems:
            raise domain.GateError(problems[0] + (f" ({len(problems) - 1} more on the pay app page.)" if len(problems) > 1 else ""),
                                   extra={"client_form": True})
    return domain.approve_and_send(st, j, c.actor, unconditional_override=override, reviewed=_text(c.body, "reviewed"),
                                   read_file=_file_reader(c.company_id, c.read_ahead), soft_checks=soft if isinstance(soft, dict) else None,
                                   today=_senders_day(h, c), client_form_check=their_form, check_only=c.body.get("check_only") is True, outside=outside, **_co_args(c))


def _dismiss_row(h, st, j, i, c):
    """Dismiss a reminder. A pay app past due is dismissed for the whole company, so only by someone
    who is shown it."""
    key = _text(c.body, "key")
    if key.split(":")[0] == prompt_pay.KIND and not profiles.has_perm(c.user, prompt_pay.ROW_PERM, st):
        raise OwnerOnly()
    return domain.dismiss_row(st, j, key, c.actor, h._viewer_today())


def _take_payment_off(h, st: dict, j: str, c: "Ctx") -> None:
    """Take this payment off (domain/takeoff.py): a pay app payment, or with `retainage` one of the
    retainage payments. check_only changes nothing and replies with what would change (take_off),
    refused as the real one is, so the page's confirm says it before anyone agrees to it."""
    payment, retainage = _text(c.body, "payment_id"), c.body.get("retainage") is True
    if c.body.get("check_only") is True:
        c.reply["take_off"] = domain.take_off_preview(st, j, payment, retainage)
        return
    if retainage:
        domain.take_off_retainage(st, j, payment, _text(c.body, "reason"), c.actor)
    else:
        domain.take_off_payment(st, j, payment, _text(c.body, "reason"), c.actor, h._viewer_today().isoformat())


def _received_on(body: dict) -> str | None:
    """The date a payment came in (YYYY-MM-DD, R3-02); blank is today. Not a date, or a day
    still to come, is refused under the field."""
    text = _text(body, "received_on").strip()
    if not text:
        return None
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise domain.GateError("Enter the date received, like 2026-10-27.", fields={"received_on": "Enter the date received, like 2026-10-27."})
    # One day past today in UTC is allowed: where the person is, it may already be tomorrow.
    if day > (datetime.now(timezone.utc) + timedelta(days=1)).date():
        raise domain.GateError("Enter a date that has already happened.", fields={"received_on": "Enter a date that has already happened."})
    return text


def _address_parts(body: dict) -> dict | None:
    """The job address's four boxes (J1), or None when the page sent the one-line address."""
    keys = ("street", "city", "state", "zip")
    return {k: _text(body, k, limit=200) for k in keys} if any(k in body for k in keys) else None


def _zip_warning(c: "Ctx", parts: dict | None = None) -> None:
    """A ZIP from another state is asked about, not refused (Nov 27 audit): the reply carries
    warnings.zip with the page's own question, for an address saved by a script, an import or a
    page that didn't ask. parts: the address's four boxes; else the body's, or its one-line address."""
    parts = parts if parts is not None else (_address_parts(c.body) or domain.validate.split_address(_text(c.body, "address")) or {})
    question = domain.validate.zip_state_question(parts.get("zip"), parts.get("state"))
    if question:
        c.reply.setdefault("warnings", {})["zip"] = question


def _assignee(c: Ctx, user_id: str) -> tuple:
    """(id, name) of the team member a job is assigned to; someone not on the team is refused."""
    if not user_id:
        return "", ""
    person = next((u for u in auth.team(c.company_id)["users"] if u["id"] == user_id), None)
    if not person:
        raise domain.GateError("Pick someone on your team.", fields={"assignee_id": "Pick someone on your team."})
    return person["id"], person.get("name") or person.get("email") or ""


def _edit_job(h, st, j, i, c):
    body = c.body
    updates = {k: _text(body, k) for k in ("name", "address", "contract_number", "started_on", "anticipated_end_on", "period_end_day") if k in body}
    updates.update(_address_parts(body) or {})
    if "assignee_id" in body:
        updates["assignee_id"], updates["assignee_name"] = _assignee(c, _text(body, "assignee_id"))
    if "contract_cents" in body:
        updates["contract_cents"] = _number(body, "contract_cents", "the contract amount", 0)
    if "retainage_pct" in body:
        updates["retainage_pct"] = _number(body, "retainage_pct", "the retainage percent", 0)
    domain.edit_job(st, j, updates, c.actor, waivers_stop_ok=body.get("waivers_stop_ok") is True)
    if any(k in body for k in ("street", "city", "state", "zip", "address")):
        _zip_warning(c)


# Who may do what (S6): each person's permission profile (domain/profiles.py). Every job action
# is listed in profiles.JOB_ACTION_PERMS with the permission it needs, or None for anyone.
NO_PERMISSION = "Your permissions don't cover that. Someone who manages the team can change them."
SENSITIVE_WORDS = ("Opening payroll, time sheets, lien waivers and contracts needs the permission "
                   "\"See payroll and sensitive documents\". Someone who manages the team can give it.")
# What an owner-only route says to anyone else: only an owner can, so asking a manager won't help.
OWNER_ONLY = {h: "Only an owner can add, change or delete permission profiles." for h in ("_p_profile_save", "_p_profile_delete")}


def company_state(company_id: str) -> dict:
    with company_lock(company_id):
        return load_company(company_id)


def has_perm(user: dict, perm: str, state: dict | None = None) -> bool:
    """Whether this person's profile holds the permission (the server's gate for every route
    flagged perm= and for the checks inside handlers)."""
    return profiles.has_perm(user, perm, state if state is not None else company_state(user["company_id"]))


def may_take(user: dict, action: str, state: dict) -> bool:
    """Whether this person may take this job action (mirrored by mayTake in static/js/jobs.js)."""
    return profiles.may_take(user, action, state)


# /api/jobs/<job>/<action>[/<item>]: action -> (takes an item id, handler(handler, state, job_id, item, ctx)).
def _read_stored(company_id: str, meta: dict) -> "doc_check.ReadFile | None":
    """A stored file read for the document check; None if it is gone. A scan or a photo has no text
    of its own: what the background reader stored for it, if it has, is read in its place (ocr.py)."""
    ext = str(meta.get("ext") or "").lower()
    try:
        read = doc_check.prepare(ext, b"" if ext in doc_check.PICTURES else importer.file_path(company_id, meta).read_bytes())
    except OSError:
        return None
    return doc_check.with_stored_text(read, ext, lambda: ocr.text_for(company_id, meta.get("id")))


def _save_job_record(state: dict, job_id: str, ctx: "Ctx") -> dict:
    """New job record's save, with the photos of its page it was read from (day_pages.py)."""
    gone = day_pages.file_pages(state, job_id, ctx.body, ctx.user["id"], ctx.actor)
    if gone:
        ctx.reply["pages_gone"] = gone
    return domain.save_job_record(state, job_id, _text(ctx.body, "notes"), ctx.actor, ctx.body, ctx.reply, gate_over=True,
                                  hidden=profiles.hidden_records(ctx.user, state))


def _queue_for_ocr(company_id: str, stored: list) -> None:
    """Scans and photos just stored wait for the background reader, when it is on (ocr.enqueue
    decides: OCR ready, no text by today's reader, not the demo). Never raises."""
    for meta in stored:
        ocr.enqueue(company_id, meta)


def _ocr_text_arrived(company_id: str, file_id: str) -> None:
    """A scan or a photo's text was just stored by the background reader (ocr.after_read). Two things
    worked out without it when the file came in are worked out again, under the company's lock:
    the kind suggested for an Inbox item nobody has filed, when its name gave none
    (importer.text_arrived), and what a record's files read as for the waiver question
    (waiver_read: the answer picked first, and whether "Is this a lien waiver?" is asked). Nothing
    else changes: a person's answer, an item's check, what is in or missing and anything filed stay
    as they are, and a company that can't be changed is left alone."""
    text = ocr.text_for(company_id, file_id)
    if not text or company_id in deleted_companies() or not company_exists(company_id):
        return
    with company_lock(company_id):
        state = load_company(company_id)
        if read_only_reason(company_id, state):
            return
        changed = importer.text_arrived(state, file_id, text)
        for job in state.get("jobs", []):
            for rec in job.get("records", []):
                was = domain._read_now(rec)
                if not was or file_id not in (rec.get("file_ids") or []):
                    continue
                del rec["waiver_read"]
                if not domain._read_waiver(state, rec, _file_reader(company_id)):
                    rec["waiver_read"] = was
                changed = changed or rec["waiver_read"] != was
        if changed:
            save_company(company_id, state)


ocr.after_read(_ocr_text_arrived)


def _read_ahead(company_id: str, job_id: str, item_id: str, record_id: str = "", file_id: str = "", stored: tuple | list = ()) -> dict:
    """Read the files a document check is about to want, before the company's lock is taken, so a
    big file holds up nobody else: {file id: what doc_check.prepare got}. The files the item already
    has, the record or file on its way to it, and those just stored."""
    with company_lock(company_id):
        state = load_company(company_id)
    job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
    item = domain._find_packet_item(job, item_id)[0] if job else None
    wanted = {a.get("record_id") for a in (item or {}).get("attachments", [])} | {record_id}
    ids = {fid for r in (job or {}).get("records", []) if r["id"] in wanted for fid in r.get("file_ids") or []} | {file_id}
    metas = {m["id"]: m for m in state.get("files", []) if m["id"] in ids}
    metas.update({m["id"]: m for m in stored})
    return {fid: _read_stored(company_id, meta) for fid, meta in metas.items()}


def _read_ahead_waivers(company_id: str, job_id: str, action: str) -> dict:
    """The same for Approve & send, the waiver step and the retainage request: what goes with the
    draft for a send, the job's waivers for the waiver step, the closeout documents for the
    request. A file
    missed here (one that came on since) is read under the lock by _file_reader."""
    with company_lock(company_id):
        state = load_company(company_id)
    job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
    if not job:
        return {}
    if action in {"send", "submit-another-way"}:
        draft = next((i for i in job.get("invoices", []) if i.get("status") in domain.DRAFT_STATUSES), {})
        going = {a.get("record_id") for item in draft.get("packet") or [] for a in item.get("attachments", [])} | set(draft.get("extra_record_ids") or [])
        records = [r for r in job.get("records", []) if r["id"] in going]
    elif action == "retainage":
        going = {a.get("record_id") for item in job.get("closeout_packet") or [] for a in item.get("attachments", [])}
        records = [r for r in job.get("records", []) if r["id"] in going]
    else:
        records = [r for r in job.get("records", []) if r.get("kind") == "waiver"]
    ids = {fid for r in records for fid in r.get("file_ids") or []}
    return {m["id"]: _read_stored(company_id, m) for m in state.get("files", []) if m["id"] in ids}


def _file_reader(company_id: str, ahead: dict | None = None):
    """What the document check reads a stored file with (domain.read_file): what _read_ahead got,
    or for a file that came onto the item since, read now."""
    def read(meta: dict) -> "doc_check.ReadFile | None":
        if ahead and meta["id"] in ahead:
            got = ahead[meta["id"]]
            # Read before the lock with no text, and the background reader has stored its text since:
            # read again here, under the lock, so its own update of the record can't be lost in between.
            if got is None or got.failed or not doc_check.no_text(got) or not ocr.text_for(company_id, meta["id"]):
                return got
        return _read_stored(company_id, meta)
    return read


DOCUMENT_ACTIONS = {"attach-record", "packet-confirm", "packet-recheck", "attach"}
WAIVER_READING_ACTIONS = {"send", "submit-another-way", "waiver", "retainage"}


JOB_ACTIONS = {
    "done": (False, lambda h, st, j, i, c: domain.mark_done(st, j, c.actor, _text(c.body, "notes"), period_end=_text(c.body, "period_to"),
                                                                     unpaid_reason=_text(c.body, "unpaid_reason"), today=_senders_day(h, c))),
    "progress": (False, _progress),
    "sov": (False, lambda h, st, j, i, c: domain.save_sov(st, j, _list(c.body, "lines"), c.body.get("op_pct"), _may_change_contract(c, st), c.actor,
                                                          may_change_contract=may_take(c.user, "edit", st))),
    "sov-progress": (False, _sov_progress),
    "sov-amounts": (False, lambda h, st, j, i, c: domain.set_payapp_amounts(st, j, c.body.get("amounts"), c.actor)),
    "sov-correct": (False, lambda h, st, j, i, c: domain.correct_field_total(st, j, _text(c.body, "line_id"), c.body.get("qty"), _text(c.body, "reason"), c.actor,
                                                                             below_billed=c.body.get("below_billed") is True)),
    "quantities-undo": (True, lambda h, st, j, i, c: domain.undo_quantity_import(st, j, i, c.actor, below_billed=c.body.get("below_billed") is True)),
    "waiver-needed": (False, lambda h, st, j, i, c: domain.waiver_needed_after_all(st, j, c.actor)),
    "overbilling-settled": (False, lambda h, st, j, i, c: domain.settle_overbilling(st, j, _text(c.body, "reason"), c.actor)),
    # Is this a lien waiver? A person's answer for a file going out that reads as one (the Nov 6 redesign).
    "waiver-answer": (True, lambda h, st, j, i, c: domain.answer_waiver_question(st, j, i, _text(c.body, "answer"), c.actor, shown=_shown(c.body), answerer=_answerer(c, st))),
    "retainage-credit": (False, lambda h, st, j, i, c: domain.apply_credit_to_retainage(st, j, _text(c.body, "reason"), c.actor,
                                                                                         amount_cents=_number(c.body, "amount_cents", "the amount") if c.body.get("amount_cents") not in (None, "") else None)),
    # "I have this" on a hard stop is an override: only someone who can send pay apps (Nov 26).
    "resolve": (True, _resolve),
    # Whether a lien waiver was signed for a pay app (its id) or the retainage, and its dates (Dec 24).
    "waiver-signed": (True, lambda h, st, j, i, c: domain.set_waiver_signed(st, j, i, c.body, c.actor, h._viewer_today())),
    # A soft gate's answer at Review & send: checked, or not needed this time (Nov 26).
    "packet-soft-check": (True, lambda h, st, j, i, c: domain.soft_check_packet_item(st, j, i, _text(c.body, "answer"), c.actor, _text(c.body, "note"))),
    "draft": (False, lambda h, st, j, i, c: domain.draft_invoice(st, j, actor=c.actor, strict=True)),
    "send": (False, _sends("the pay app", _send_payapp)),
    "submit-another-way": (False, _submit_another_way),
    "follow-up": (False, _sends("the follow-up", lambda h, st, j, i, c: domain.record_follow_up(st, j, c.actor, early=c.body.get("early") is True, **_co_args(c)))),
    "match-payment": (False, lambda h, st, j, i, c: domain.match_payment(st, j, _number(c.body, "amount_cents", "the payment amount"), _text(c.body, "reference"), c.actor,
                                                                         invoice_id=_text(c.body, "invoice_id") or None, received_on=_received_on(c.body),
                                                                         separate=c.body.get("separate") is True)),
    "payment-take-off": (False, lambda h, st, j, i, c: _take_payment_off(h, st, j, c)),
    "payment-record-again": (False, lambda h, st, j, i, c: domain.record_payment_again(st, j, _text(c.body, "payment_id"), c.actor, separate=c.body.get("separate") is True)),
    "waiver": (False, _sends("the waiver", lambda h, st, j, i, c: domain.send_waiver(st, j, c.actor, invoice_id=_text(c.body, "invoice_id") or None, kind=_text(c.body, "kind") or None,
                                                                                    release_id=_text(c.body, "release_id") or None, confirm_final=c.body.get("confirm_final") is True,
                                                                                    looked_at=_text(c.body, "looked_at"), check_only=c.body.get("check_only") is True,
                                                                                    read_file=_file_reader(c.company_id, c.read_ahead), answerer=_answerer(c, st)))),
    # The type of a signed waiver on the job record, and which paid pay app or release it is for (B1).
    "waiver-type": (True, lambda h, st, j, i, c: domain.set_waiver_type(st, j, i, _text(c.body, "kind"), c.actor, for_id=_text(c.body, "for_id"), answerer=_answerer(c, st))),
    # No waiver goes out through Duracash for this payment: handed over outside it, or not needed (B2).
    "waiver-not-needed": (False, lambda h, st, j, i, c: domain.waiver_not_needed(st, j, _text(c.body, "reason"), invoice_id=_text(c.body, "invoice_id") or None,
                                                                              release_id=_text(c.body, "release_id") or None, actor=c.actor)),
    "record-work": (True, lambda h, st, j, i, c: domain.link_record_to_work(st, j, i, _text(c.body, "co_id"), _text(c.body, "sov_line_id"), c.actor)),
    "retainage": (False, _sends("the request", _retainage)),
    "note-contact": (False, lambda h, st, j, i, c: domain.note_contact(st, j, _text(c.body, "text"), _text(c.body, "next_on"), c.actor)),
    "retainage-paid": (False, lambda h, st, j, i, c: domain.record_retainage_payment(st, j, _number(c.body, "amount_cents", "the retainage received"), _text(c.body, "reference"), c.actor,
                                                                                       separate=c.body.get("separate") is True)),
    "add-co": (False, lambda h, st, j, i, c: _add_co(st, j, c)),
    # A change order is approved by a signature: online (request-co-signature) or a signed
    # copy on the job record, with who signed it and when. A bare status flip is not accepted (P2-3).
    "approve-co": (True, lambda h, st, j, i, c: domain.mark_co_signed(st, j, i, _text(c.body, "record_id"), c.actor,
                                                                       signer_name=_text(c.body, "signer_name"), signed_on=_text(c.body, "signed_on"))),
    "request-co-signature": (True, _sends("the request", lambda h, st, j, i, c: _request_co_signature(st, j, i, c))),
    # Stephen's Oct 29 review: the client logged a signed change order on their end (M8), and the
    # day work on it started (M9).
    "co-logged": (True, lambda h, st, j, i, c: domain.mark_co_logged(st, j, i, c.body.get("logged") is not False, c.actor)),
    "co-work-started": (True, lambda h, st, j, i, c: domain.set_co_work_started(st, j, i, _text(c.body, "work_started_on"), c.actor)),
    "include-co": (True, lambda h, st, j, i, c: domain.include_change_order(st, j, i, c.actor)),
    "withdraw-co": (True, lambda h, st, j, i, c: domain.withdraw_change_order(st, j, i, c.actor)),
    "void-draft": (False, lambda h, st, j, i, c: domain.void_draft(st, j, c.actor)),
    "pencil": (False, _sends("the draft", lambda h, st, j, i, c: domain.send_pencil(st, j, c.actor))),
    "pencil-response": (False, lambda h, st, j, i, c: domain.record_pencil_response(st, j, c.body.get("agreed") is True, _text(c.body, "note"), c.actor)),
    "pencil-fixed": (False, lambda h, st, j, i, c: domain.ask_for_signatures(st, j, c.actor)),
    "add-evidence": (False, lambda h, st, j, i, c: domain.add_evidence(st, j, _filled(c.body, "label", "Enter what this evidence is."), _text(c.body, "kind", "note"), c.actor)),
    "add-record": (False, lambda h, st, j, i, c: _stays_private(c, st, lambda: domain.add_job_record(st, j, _text(c.body, "label"), _text(c.body, "kind", "note"), _text(c.body, "note"), c.actor))),
    "edit-record": (True, lambda h, st, j, i, c: _stays_private(c, st, lambda: domain.edit_record(st, j, i, _text(c.body, "label"), _text(c.body, "kind"), c.actor, _text(c.body, "note") if "note" in c.body else None,
                                                                          answerer=_answerer(c, st), hidden=profiles.hidden_records(c.user, st)))),
    "attach-record": (True, lambda h, st, j, i, c: domain.attach_record_to_packet(st, j, i, _text(c.body, "record_id"), c.actor, read_file=_file_reader(c.company_id, c.read_ahead),
                                                                                   looked=c.body.get("looked") is True, answer=_text(c.body, "answer"), answerer=_answerer(c, st))),
    "packet-confirm": (True, lambda h, st, j, i, c: domain.confirm_packet_item(st, j, i, c.actor, looked=c.body.get("looked") is True, read_file=_file_reader(c.company_id, c.read_ahead),
                                                                                shown=_shown(c.body), answer=_text(c.body, "answer"), answerer=_answerer(c, st))),
    "packet-recheck": (True, lambda h, st, j, i, c: c.reply.update(domain.recheck_reply(st, j, i, read_file=_file_reader(c.company_id, c.read_ahead), shown=_shown(c.body)))),
    "detach": (True, lambda h, st, j, i, c: domain.detach_packet_item(st, j, i, c.actor)),
    "packet-skip": (True, lambda h, st, j, i, c: _skip_item(st, j, i, c)),
    "learn-rejection": (False, lambda h, st, j, i, c: domain.learn_rejection(st, j, _filled(c.body, "reason", "Enter why the client sent the pay app back."), c.actor)),
    "import-qbo": (False, _import_qbo),
    # Closeout documents missing take a reason (Round 2 decision 4), recorded like "I have this".
    "close": (False, lambda h, st, j, i, c: domain.close_job(st, j, c.actor, closeout_override=_text(c.body, "closeout_override"))),
    # Round 2 (Stephen, 10 Nov): price a change order saved without one (decision 2), and a named
    # approver approves the draft pay app (decision 8).
    "co-price": (True, lambda h, st, j, i, c: _price_co(st, j, i, c)),
    # Approving is signing (Stephen, 18 Nov): the typed name, the title if given, and as with a
    # client's change order signature, the network address and browser.
    "payapp-approve": (False, lambda h, st, j, i, c: domain.approve_payapp(st, j, c.actor, c.user.get("id", ""),
                                                                          invoice_id=_text(c.body, "invoice_id"), seen=_text(c.body, "stamp"),
                                                                          signature=_text(c.body, "signature", limit=200), title=_text(c.body, "title", limit=200),
                                                                          on=domain.own_day(_senders_day(h, c)),
                                                                          ip=h._client_ip(), user_agent=h.headers.get("User-Agent", ""))),
    "reopen": (False, lambda h, st, j, i, c: domain.reopen_job(st, j, _text(c.body, "reason"), c.actor)),
    "undo-done": (False, lambda h, st, j, i, c: domain.undo_mark_done(st, j, c.actor)),
    "accept-short-pay": (True, lambda h, st, j, i, c: domain.settle_short_pay(st, j, i, _text(c.body, "reason"), c.actor)),
    "void-sent": (True, _pull_back),
    # Back to a draft to correct it, keeping what went as a revision (domain/revise.py).
    "revise": (True, lambda h, st, j, i, c: _revise(st, j, i, c)),
    "edit": (False, _edit_job),
    # Pay-app core (Nov 27): a job started mid-project with its earlier pay apps, retainage by line
    # and for one pay app, and the retainage-only pay app.
    "earlier-payapps": (False, lambda h, st, j, i, c: domain.import_earlier_payapps(st, j, c.body, c.actor)),
    "earlier-payapps-remove": (False, lambda h, st, j, i, c: domain.remove_earlier_payapps(st, j, c.actor)),
    "line-retainage": (False, lambda h, st, j, i, c: domain.set_line_retainage(st, j, c.body.get("pcts"), c.actor)),
    "payapp-retainage": (False, lambda h, st, j, i, c: domain.set_payapp_retainage(st, j, c.body.get("pct"), c.actor)),
    "retainage-release": (False, lambda h, st, j, i, c: domain.draft_retainage_release(
        st, j, None if c.body.get("amount_cents") in (None, "") else _number(c.body, "amount_cents", "the retainage to bill"),
        _text(c.body, "stage", "final"), c.actor, period_end=_text(c.body, "period_to"), notes=_text(c.body, "notes"))),
    # Dismiss a Dashboard reminder (Nov 26): no job record that day, a change order with no work.
    # Georgia prompt pay (prompt_pay.py): the answers about the job, and one pay app's dates.
    "prompt-pay": (False, lambda h, st, j, i, c: prompt_pay.set_terms(st, j, c.body, c.actor, h._viewer_today())),
    "prompt-pay-dates": (True, lambda h, st, j, i, c: prompt_pay.set_dates(st, j, i, c.body, c.actor, h._viewer_today())),
    "dismiss-row": (False, _dismiss_row),
    "paperwork": (False, lambda h, st, j, i, c: domain.set_job_paperwork(st, j, c.body, c.actor,
                                                                         may_override=profiles.has_perm(c.user, "send_payapps", st))),
    "delete": (False, lambda h, st, j, i, c: domain.delete_job(st, j, c.actor, waivers_stop_ok=c.body.get("waivers_stop_ok") is True)),
    # The New job record form: the Diary and the day's details, and each document section (T11, T12, M1).
    # A quantity past what its line has left asks first (gate_over; over_ok records it anyway, Nov 26).
    # A New job record can re-file an upload still waiting for its form, so it is held to the same rule.
    "daily-record": (False, lambda h, st, j, i, c: _stays_private(c, st, lambda: _save_job_record(st, j, c))),
    # Edit on a saved job record (Nov 26): the same form, with the rows it saved (domain.update_job_record).
    "daily-record-edit": (True, lambda h, st, j, i, c: _stays_private(c, st, lambda: domain.update_job_record(st, j, i, _text(c.body, "notes"), c.actor, c.body, c.reply, answerer=_answerer(c, st),
                                                                                                          hidden=profiles.hidden_records(c.user, st)))),
    "record-delete": (True, lambda h, st, j, i, c: domain.delete_record(st, j, i, c.actor, c.reply)),
    "record-update": (True, lambda h, st, j, i, c: _stays_private(c, st, lambda: domain.update_record(st, j, i, c.actor, c.body, c.reply, answerer=_answerer(c, st),
                                                                                                hidden=profiles.hidden_records(c.user, st)))),
    "attach": (True, lambda h, st, j, i, c: domain.add_packet_attachment(st, j, i, _text(c.body, "name"), c.actor, file_id=_text(c.body, "file_id"), read_file=_file_reader(c.company_id, c.read_ahead),
                                                                         looked=c.body.get("looked") is True, answer=_text(c.body, "answer"), answerer=_answerer(c, st))),
}

REPLAY_SECONDS = 24 * 3600
_SEEN: dict[str, float] = {}
_SEEN_LOCK = threading.Lock()


def _replay_key(data: bytes, raw_ctype: str, key: str) -> str:
    """What makes one inbound post unique: the provider's signing token when it is signed (Mailgun
    sends a new one with every post), else the post itself."""
    if key:
        nonce = str(importer.provider_fields(data, raw_ctype).get("token") or "")
        if nonce:
            return "token:" + nonce
    return "body:" + hashlib.sha256(data).hexdigest()


def _seen_before(scope: str, key: str, now: float | None = None) -> bool:
    """True when this key came in the last REPLAY_SECONDS (and so it is a repeat); else noted now.
    In memory: a restart forgets, which the signature's 15-minute window covers for signed posts."""
    now = time.monotonic() if now is None else now
    full = f"{scope}:{key}"
    with _SEEN_LOCK:
        if len(_SEEN) > 50_000:
            for k in [k for k, t in _SEEN.items() if now - t >= REPLAY_SECONDS]:
                _SEEN.pop(k, None)
        when = _SEEN.get(full)
        if when is not None and now - when < REPLAY_SECONDS:
            return True
        _SEEN[full] = now
        return False


def _forget_seen(scope: str, key: str) -> None:
    with _SEEN_LOCK:
        _SEEN.pop(f"{scope}:{key}", None)


def _signed_by_provider(data: bytes, raw_ctype: str, key: str, now: float | None = None) -> bool:
    """Mailgun's signature (R6-07): `signature` is the hex HMAC-SHA256 of `timestamp` + `token`
    under the signing key, and the timestamp is within 15 minutes."""
    fields = importer.provider_fields(data, raw_ctype)
    stamp, nonce, signature = (str(fields.get(k) or "") for k in ("timestamp", "token", "signature"))
    try:
        fresh = abs((now or time.time()) - int(stamp)) <= 15 * 60
    except ValueError:
        return False
    expected = hmac.new(key.encode(), (stamp + nonce).encode(), hashlib.sha256).hexdigest()
    return fresh and bool(nonce) and hmac.compare_digest(expected, signature)


SCHEMA_MARKER = "schema_version.json"


def _marker_path() -> Path:
    return storage.DATA_DIR / SCHEMA_MARKER


def _has_data() -> bool:
    return auth.AUTH_PATH.exists() or bool(company_ids())


def backup_before_upgrade(log=None) -> Path | None:
    """H7: a data upgrade can't be rolled back by putting the old code back (it refuses company
    files from newer code), so before this code upgrades anything it backs everything up once:
    duracash-<time>-pre-upgrade-schema<N>.tar.gz, with the other backups. The marker file says which
    schema the data was last opened with; a missing marker (data from before it, or just restored)
    counts as older. Returns the backup made, or None when none was due. A failed backup raises:
    the server doesn't upgrade data it couldn't back up first."""
    log = log or (lambda msg: log_json("info", msg=msg))
    want = {"schema": migrations.SCHEMA_VERSION, "auth_steps": len(migrations.AUTH_STEPS)}
    try:
        seen = json.loads(_marker_path().read_text())
    except (OSError, ValueError):
        seen = None
    if isinstance(seen, dict) and int(seen.get("schema") or 0) > want["schema"]:
        # Old code on newer data: Render's Rollback after a schema change (docs/runbooks.md, runbook 1).
        msg = (f"the data was last opened with schema {seen.get('schema')} and this code knows up to {want['schema']}: "
               "companies already upgraded won't open. Deploy the newer code again, or restore the pre-upgrade backup (runbook 2).")
        log_json("error", msg=msg)
        alerts.notify("schema:newer", msg)
        return None
    due = _has_data() and not (isinstance(seen, dict) and int(seen.get("schema") or 0) >= want["schema"]
                               and int(seen.get("auth_steps") or 0) >= want["auth_steps"])
    made = None
    if due:
        made = backup.make_backup(BACKUP_LOCKS, label=f"pre-upgrade-schema{want['schema']}")
        log(f"backup before the data upgrade written: {made.name}")
    storage.write_json(_marker_path(), want)
    return made


BACKUP_LOCKS = {"auth": auth.LOCK, "tokens": importer.TOKENS_LOCK, "deleted": _DELETED_LOCK, "qbo": qbo.LOCK, "docusign": docusign.LOCK}
DRAIN_SECONDS = 20   # Render waits 30 seconds after SIGTERM before it stops the container


def stop_on_sigterm(server: "Server") -> None:
    """A deploy or restart sends SIGTERM (L4): stop taking new connections, let the requests already
    running finish (Server.drain), then exit, rather than being cut off mid-save. The background
    reader (ocr.py) is told at once: it kills the program it is running, and that file waits again."""
    import signal

    def stop(signum, frame) -> None:
        log_json("info", msg="SIGTERM: finishing the requests in progress, then stopping")
        ocr.stop(timeout=0)   # the background reader kills the program it runs; that file waits for the next start
        threading.Thread(target=server.shutdown, name="shutdown", daemon=True).start()

    signal.signal(signal.SIGTERM, stop)


def startup_warnings() -> list[str]:
    """What production starts with but should be told about (L4, Nov 27 audit): the bounce webhook
    (/api/mail-events/<MAIL_EVENTS_TOKEN>) on with only its token, no MAIL_EVENTS_PASSWORD. It stays
    optional, as not every mail provider can send a password."""
    out = []
    if production() and os.environ.get("MAIL_EVENTS_TOKEN") and not os.environ.get("MAIL_EVENTS_PASSWORD"):
        out.append("MAIL_EVENTS_PASSWORD is not set: the bounce webhook is checked by the token in its address alone. "
                   "Set a password and give it to the mail provider as HTTP Basic auth.")
    return out


def main() -> None:
    # The server key (H3, vault.py): production and staging refuse to start without it; a laptop
    # makes one in the data directory.
    key_problem = vault.problem()
    if key_problem:
        log_json("error", msg=f"Refusing to start: {key_problem}")
        sys.exit(1)
    vault.master()
    problems = config_problems()
    if problems:
        for problem in problems:
            log_json("error", msg=f"Refusing to start ({env_name()}): {problem}")
        sys.exit(1)
    if production() and os.environ.get("DURACASH_ALLOW_NO_OFFSITE") == "1":
        for problem in recovery_problems():
            log_json("warn", msg=f"Starting anyway (DURACASH_ALLOW_NO_OFFSITE=1): {problem}")
    for warning in startup_warnings():
        log_json("warn", msg=warning)
    # One server per data directory (M7): a second copy started on the same disk is refused, before
    # it backs anything up or writes the schema marker the running server's next start reads.
    try:
        storage.claim_data_dir("server")
    except storage.DataDirBusy as exc:
        log_json("error", msg=f"Refusing to start: {exc}")
        sys.exit(1)
    try:
        backup_before_upgrade()
    except Exception as exc:
        storage.release_data_dir("server")
        log_json("error", msg=f"Refusing to start: the backup before the data upgrade failed ({exc.__class__.__name__}: {exc}). "
                              "Free disk space, or restore, and deploy again.")
        alerts.notify("backup:pre-upgrade", "the backup before a data upgrade failed; the server did not start")
        sys.exit(1)
    auth.upgrade_file(migrations.AUTH_STEPS)
    if demo_enabled():
        ensure_demo()
    server = Server((HOST, PORT), Handler)
    browse = "http://127.0.0.1" if HOST in {"0.0.0.0", ""} else f"http://{HOST}"
    print(f"Duracash running at {browse}:{PORT}{' (production)' if production() else ''}")
    print(f"Data directory: {storage.DATA_DIR}")
    if demo_enabled():
        print(f"Demo login: {auth.DEMO_EMAIL} / {auth.DEMO_PASSWORD}")
    backup.start_scheduler(BACKUP_LOCKS, log=lambda msg: log_json("info", msg=msg))
    monthly.start(SITE)
    stop_on_sigterm(server)
    ocr.start()   # reads scans and photos in the background, when OCR_ENABLED=1 and its programs are installed
    server.serve_forever()
    left = server.drain(DRAIN_SECONDS)
    server.server_close()
    reader_stopped = ocr.stop(timeout=5)
    log_json("info" if not left and reader_stopped else "warn", msg="stopped", unfinished_requests=left,
             **({} if reader_stopped else {"ocr": "the background reader was still running"}))


if __name__ == "__main__":
    main()
