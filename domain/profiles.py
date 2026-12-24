"""Permission profiles (S6): what each person on a company's team may do.

A profile is a name and a set of permissions. Two are built in: Owner, which holds every
permission and can't be changed, and Member, whose permissions an owner can change (it starts
with what members could always do). Only the Owner profile adds, changes or deletes profiles
(A4, server.py's routes are owner=True), so someone holding "team" can't give themselves more.
The company keeps them in state["company"]["profiles"]; each user's profile_id is on their
account (auth.py), and the server checks has_perm() before every gated route and job action
(server.py), so hiding a button on the page is never the only gate.

Deleting the company is not a permission a profile can hold: it belongs to the one Company Admin
(S8, auth.company_admin), who must be an Owner.

Imported as `from domain import profiles`; domain helpers are imported inside functions so the
modules never import each other at load time.
"""

from __future__ import annotations

import re
import secrets
from typing import Any

# (key, the words on the Team page), in the order the page lists them.
PERMISSIONS: list[tuple[str, str]] = [
    ("send_payapps", "Send pay apps"),
    # Stephen, 10 Nov, decision 8: the people named to approve a pay app before it goes hold this.
    ("approve_payapps", "Approve pay apps before they go"),
    ("send_waivers", "Send lien waivers"),
    ("ask_retainage", "Ask for retainage"),
    ("record_payments", "Record payments"),
    ("void", "Delete drafts, pull back sent pay apps and accept short pays"),
    ("close_jobs", "Finish and reopen jobs"),
    ("manage_jobs", "Change a job's contract, change orders and mark work done"),
    ("company", "Edit company details, client settings and connections"),
    ("team", "Manage the team and permissions"),
    ("billing", "Manage billing"),
    ("data", "Export and reset data"),
    ("financials", "See company financials"),
    # H2 (security review, Nov 26): certified payroll, time sheets, lien waivers and contracts, and
    # the job file zip that holds them, are opened only by those who hold this (SENSITIVE_KINDS).
    ("sensitive_docs", "See payroll and sensitive documents"),
]
PERM_KEYS = [k for k, _ in PERMISSIONS]
PERM_WORDS = dict(PERMISSIONS)

OWNER = "owner"
MEMBER = "member"
BUILT_IN = (OWNER, MEMBER)
# What members could do before profiles: record payments; the three sends only where the
# company had "Members can send" on (migrated into the Member profile).
MEMBER_DEFAULT = ["record_payments"]
MEMBER_SENDS = ["send_payapps", "send_waivers", "ask_retainage"]
# Starting points for a new profile (Nov 26 walkthrough: "a template of the typical permissions
# you'd provide to a superintendent versus accountant versus owner"). Picking one fills in the New
# profile form; the name and every box can still change before it is saved, and after. name: the
# button; profile_name: what the new profile is called unless changed (Owner is taken by the
# built-in profile). Everyone, whatever their profile, keeps job records, drafts and documents.
TEMPLATES: list[dict[str, Any]] = [
    {"id": "owner", "name": "Owner", "profile_name": "Co-owner",
     "about": "Everything an owner does, without being an Owner: can't change owners or delete the company.",
     "perms": list(PERM_KEYS)},
    {"id": "office", "name": "Accountant or office", "profile_name": "Accountant",
     "about": "Sends and approves pay apps, waivers and retainage requests, records payments, pulls back mistakes, sees the financials and the bill. Doesn't change jobs, the team or the company.",
     "perms": ["send_payapps", "approve_payapps", "send_waivers", "ask_retainage", "record_payments", "void", "billing", "financials"]},
    # As the Project manager profile of the case company (case_company.py PROFILES): runs the jobs
    # and signs off pay apps; the office sends them (Nov 27 hunt: the two differed).
    {"id": "pm", "name": "Project manager", "profile_name": "Project manager",
     "about": "Runs jobs: changes contracts and change orders, marks work done, finishes jobs, and approves pay apps before they go. The office sends them.",
     "perms": ["approve_payapps", "close_jobs", "manage_jobs"]},
    {"id": "super", "name": "Superintendent", "profile_name": "Superintendent",
     "about": "On site: marks work done and keeps change orders up to date, beside the job records everyone keeps. Sends nothing to clients.",
     "perms": ["manage_jobs"]},
    {"id": "field", "name": "Field", "profile_name": "Field",
     "about": "Job records, photos, tickets and drafts only. Changes no money and sends nothing.",
     "perms": []},
]
MAX_PROFILES = 20
NAME_MAX = 40

# Each job action (server.JOB_ACTIONS) and the permission it needs; None: anyone on the team.
# Every JOB_ACTIONS key must be listed here (tests/test_team.py checks), so a new action is
# given a permission on purpose rather than left open by accident.
JOB_ACTION_PERMS: dict[str, str | None] = {
    "send": "send_payapps", "submit-another-way": "send_payapps",   # the same step without the email (domain/another_way.py)
    "waiver-answer": "send_payapps",   # Is this a lien waiver? answered by someone who can send (JOB_ACTION_ALSO: on a retainage request, ask_retainage)
    "waiver": "send_waivers", "waiver-signed": "send_payapps",   # whether one was signed, and its date (domain/gawaivers.py)
    "waiver-not-needed": "send_waivers",   # the way out of sending one (B2 of the Oct 30 review)
    "retainage": "ask_retainage",
    "match-payment": "record_payments",
    "retainage-paid": "record_payments",
    "payment-take-off": "record_payments", "payment-record-again": "record_payments",   # a payment recorded by mistake (domain/takeoff.py)
    "retainage-credit": "record_payments",
    "overbilling-settled": "record_payments",
    "accept-short-pay": "void",
    "void-draft": "void",
    "void-sent": "void",
    "revise": "void",   # back to a draft, as Pull back is (domain/revise.py)
    "delete": "void",
    "close": "close_jobs",
    "reopen": "close_jobs",
    # Round 1 (Nov 5 audits): what changes the job itself, not a record on it. A Member keeps
    # records, conversations, drafts, progress and documents.
    "done": "manage_jobs", "undo-done": "manage_jobs", "edit": "manage_jobs",
    "approve-co": "manage_jobs", "withdraw-co": "manage_jobs", "include-co": "manage_jobs",
    # Round 2 (Stephen, 10 Nov): pricing a change order saved without one changes the contract
    # (decision 2); approving a pay app is the named approvers' own permission (decision 8).
    "co-price": "manage_jobs", "payapp-approve": "approve_payapps",
    # Nov 27: earlier pay apps and retainage by line change the job's money; a release asks for retainage.
    # Nov 27 audit: deleting a saved job record changes the job's records and field totals.
    "record-delete": "manage_jobs",
    "earlier-payapps": "manage_jobs", "earlier-payapps-remove": "manage_jobs", "line-retainage": "manage_jobs",
    "retainage-release": "ask_retainage", "payapp-retainage": None,
    # Drafting, records, paperwork and follow-ups: everyone on the team.
    "sov-amounts": None, "sov-correct": None, "quantities-undo": None, "waiver-needed": None,
    "progress": None, "sov": None, "sov-progress": None, "draft": None,
    "resolve": None, "packet-skip": None, "packet-soft-check": None, "follow-up": None, "note-contact": None, "paperwork": None,
    "add-co": None, "request-co-signature": None,
    "attach": None, "detach": None, "add-evidence": None, "add-record": None, "attach-record": None, "packet-confirm": None, "packet-recheck": None,
    "edit-record": None, "record-update": None, "daily-record": None, "daily-record-edit": None, "dismiss-row": None, "pencil": None, "pencil-response": None, "pencil-fixed": None,
    "learn-rejection": None, "import-qbo": None,
    # Georgia prompt pay (prompt_pay.py): the job's and contract's answers as Edit job; the day the client was paid as a payment.
    "prompt-pay": "manage_jobs", "prompt-pay-dates": "record_payments",
    # Added on dev by the other streams of the Oct 29 review (anyone, as they shipped).
    "waiver-type": None, "record-work": None, "co-logged": None, "co-work-started": None,
}


# A second permission that takes the action too: whoever asks for retainage answers the questions on
# its request; the domain refuses it for anything that is not one (domain.Answerer).
JOB_ACTION_ALSO: dict[str, str] = {"waiver-answer": "ask_retainage", "waiver-signed": "send_waivers", "prompt-pay-dates": "manage_jobs"}


# The job record kinds whose files take "sensitive_docs" to open (H2): wages and workers' names,
# signed releases of lien rights and the contract's terms. A ticket that is a time sheet too.
SENSITIVE_KINDS = {"payroll", "waiver", "contract"}
SENSITIVE_TICKETS = {"time_sheet"}
# The profiles a company already had that do the office's paperwork get it with the upgrade (the
# Member profile, which field crews usually hold, doesn't: an owner ticks it if they want).
OFFICE_PERMS = {"send_payapps", "send_waivers", "ask_retainage", "financials"}
# What an Outbox email being sent again takes (L1): the permission that sent it the first time.
EMAIL_KIND_PERMS = {"pay_app": "send_payapps", "pay_app_withdrawn": "void", "waiver": "send_waivers", "retainage": "ask_retainage"}


def may_send_again(user: dict[str, Any], email: dict[str, Any] | None, state: dict[str, Any] | None = None) -> bool:
    """Whether this person may send an Outbox email again, all of it (Send again) or to one of its
    addresses (Resend to this recipient): whoever may take the action that sent it. Follow-ups,
    drafts for review and change order signature requests are anyone's, as they are to send."""
    need = EMAIL_KIND_PERMS.get(str((email or {}).get("kind") or ""))
    return not need or has_perm(user, need, state)


# What a sensitive record or Inbox item is called where its own first line would have been its title.
CLOSED_TITLES = {"payroll": "Certified payroll", "waiver": "Lien waiver", "contract": "Contract", "ticket": "Time sheet"}


def _sensitive_record(record: dict[str, Any]) -> bool:
    return record.get("kind") in SENSITIVE_KINDS or (record.get("kind") == "ticket" and record.get("ticket_type") in SENSITIVE_TICKETS)


def _filed_sensitive(item: dict[str, Any]) -> bool:
    """An Inbox item somebody filed as a sensitive kind, now or before an Undo (which keeps filed_kind)."""
    return item.get("filed_kind") in SENSITIVE_KINDS or (item.get("filed_kind") == "ticket" and item.get("filed_ticket_type") in SENSITIVE_TICKETS)


def sensitive_item(item: dict[str, Any]) -> bool:
    return item.get("kind") in SENSITIVE_KINDS or _filed_sensitive(item)


def closed_title(row: dict[str, Any]) -> str:
    """The title of a sensitive record or Inbox item that has no subject and no file: its kind."""
    kind = next((k for k in (row.get("filed_kind"), row.get("kind")) if k in SENSITIVE_KINDS), "")
    sheet = "time_sheet" in (row.get("filed_ticket_type"), row.get("ticket_type")) or (row.get("filed_kind") == "ticket" and "filed_ticket_type" not in row)
    return CLOSED_TITLES["ticket" if sheet else kind] if sheet or kind else "Private"


def sensitive_file_ids(state: dict[str, Any]) -> set[str]:
    """The ids of the files that take "sensitive_docs" to open: on a job record of a sensitive kind,
    a job's contract, an Inbox item that reads as one, or a compliance W-9 or certified payroll."""
    out: set[str] = set()
    for job in state.get("jobs", []):
        if job.get("contract_file_id"):
            out.add(str(job["contract_file_id"]))
        for record in job.get("records", []):
            if _sensitive_record(record):
                out.update(str(f) for f in record.get("file_ids") or [])
    for item in state.get("inbox", []):
        if sensitive_item(item):
            out.update(str(f) for f in item.get("file_ids") or [])
    # A field app's time sheets, waiting or imported (field_import.py).
    out.update(str(e.get("file_id")) for e in state.get("field_imports") or [])
    out.update(str(f.get("id")) for f in state.get("files", []) if f.get("time_sheets")   # and one long off its list
               or f.get("sensitive"))   # on a job since deleted (keep_closed)
    # Jobs, Compliance: a W-9 or certified payroll (compliance.SENSITIVE_TYPES) is as private as
    # payroll on a job record, by /api/files/<id>, the compliance tab's own link and the export.
    import compliance
    for doc in (state.get("compliance") or {}).get("docs") or []:
        if isinstance(doc, dict) and doc.get("file_id") and doc.get("type") in compliance.SENSITIVE_TYPES:
            out.add(str(doc["file_id"]))
    return out


def _typed_sheet(record: dict[str, Any]) -> bool:
    """A time sheet typed on the form, with no file and nothing from the Inbox: its note is only its
    crew and hours in words, which the diary and its Edit show everyone."""
    return record.get("kind") == "ticket" and not (record.get("file_ids") or record.get("inbox_id") or record.get("private"))


def _same_words(note: Any, text: Any) -> bool:
    """Whether a record's note holds its Inbox item's own text: all of it, or a line of it."""
    note, text = str(note or "").strip(), str(text or "")[:5000]   # as much as a record takes (importer.file_item)
    return bool(note) and (note == text.strip() or any(len(line.strip()) >= 8 and line.strip() in note for line in text.splitlines()))


def private_rows(state: dict[str, Any]) -> tuple[dict[str, dict], dict[str, dict]]:
    """The job records and the Inbox items, by id, whose text takes "sensitive_docs" to read:
    - a record of a sensitive kind, one whose Inbox item was filed as one, one filed by somebody the
      item was hidden from ("private"), and one whose file is closed and whose note is that file's
      own text. A note a person typed on an ordinary record stays readable, whatever its file is called;
    - an item that is or was filed as a sensitive kind, or whose file is closed."""
    closed = sensitive_file_ids(state)
    held = lambda row: any(str(f) in closed for f in row.get("file_ids") or [])
    inbox = {str(i.get("id")): i for i in state.get("inbox", [])}
    items = {k: i for k, i in inbox.items() if sensitive_item(i) or held(i)}
    records = {}
    for job in state.get("jobs", []):
        for r in job.get("records", []):
            item = inbox.get(str(r.get("inbox_id") or ""))
            if _sensitive_record(r) and not _typed_sheet(r):
                if item:   # filed as a time sheet before its item kept the type
                    items[str(item["id"])] = item
            elif not (r.get("private") or (item and (_filed_sensitive(item) or (r.get("kind") != "daily" and held(r) and _same_words(r.get("note"), item.get("text")))))):
                continue
            records[str(r.get("id"))] = r
    return records, items


def _first_lines(state: dict[str, Any], records: dict[str, dict], items: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    """Titles saved before they were the kind's name (closed_title): the first line of a private
    item's text, as records and pages cut it. ({cut line: title}, {record id: title})."""
    lines: dict[str, str] = {}
    for item in items.values():
        first = (str(item.get("text") or "").strip().splitlines() or [""])[0].strip()
        if first and not item.get("subject") and not item.get("file_ids"):
            lines.update({first[:n].strip(): closed_title(item) for n in (80, 100, 120)})
    return lines, {k: closed_title(r) if _sensitive_record(r) else lines[str(r["label"])] for k, r in records.items() if str(r.get("label")) in lines}


def hidden_records(user: dict[str, Any], state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The records whose note this person is not shown, for an edit (which keeps what it says):
    {id: {"label": the title they are shown, "own": whether they closed it themselves}}."""
    if has_perm(user, "sensitive_docs", state):
        return {}
    records, items = private_rows(state)
    titles = _first_lines(state, records, items)[1]
    return {k: {"label": titles.get(k, r.get("label")), "own": _closed_by(r, user)} for k, r in records.items() if r.get("note")}


def hidden_item(user: dict[str, Any], state: dict[str, Any], item_id: str) -> bool:
    """Whether an Inbox item's text is hidden from this person, who didn't close it themselves."""
    item = private_rows(state)[1].get(item_id)
    return bool(item) and not has_perm(user, "sensitive_docs", state) and not _closed_by(item, user)


# ---------- who closed it: only they, or someone with the permission, may open it again ----------

def _closed_by(row: dict[str, Any], user: dict[str, Any]) -> bool:
    return bool(user.get("id")) and row.get("closed_by") == user["id"]


def closed_now(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What is closed, for a change to be held against (reopened, note_who_closed):
    {"record:ID" | "item:ID" | "file:ID": {"by": the user ids that closed it, "note": a record's note}}."""
    records, items = private_rows(state)
    out: dict[str, dict[str, Any]] = {f"file:{f}": {"by": set()} for f in sensitive_file_ids(state)}
    for what, rows in (("record", records), ("item", items)):
        for k, row in rows.items():
            by = str(row.get("closed_by") or "")
            out[f"{what}:{k}"] = {"by": {by}, "note": row.get("note")}
            for f in row.get("file_ids") or []:
                if f"file:{f}" in out:
                    out[f"file:{f}"]["by"].add(by)
    return out


def reopened(before: dict[str, dict], state: dict[str, Any], user: dict[str, Any]) -> bool:
    """Whether the change opened something closed that this person didn't close themselves. A
    record that is gone opened nothing."""
    now, mine = closed_now(state), {str(user.get("id") or "nobody")}
    there = {f"record:{r.get('id')}" for job in state.get("jobs", []) for r in job.get("records", [])}
    return any(k not in now and was["by"] != mine for k, was in before.items() if not k.startswith("record:") or k in there)


def note_who_closed(before: dict[str, dict], state: dict[str, Any], user: dict[str, Any]) -> None:
    """Keep the id (a name can be changed by anyone) of the person a change closed a record or an
    Inbox item by, so they can put their own mistake right. What came from something closed already
    stays with whoever closed that, and a note somebody else has written on since is nobody's own."""
    me = str(user.get("id") or "")
    mine = lambda key: before.get(key, {}).get("by") == {me or "nobody"}
    if not has_perm(user, "sensitive_docs", state):
        # Their own upload, whose record they have just changed back: the Inbox item says so too, or
        # its file and text would stay closed.
        inbox = {i.get("id"): i for i in state.get("inbox", [])}
        for job in state.get("jobs", []):
            for r in job.get("records", []):
                item = inbox.get(r.get("inbox_id"))
                if item and _filed_sensitive(item) and not _sensitive_record(r) and mine(f"record:{r['id']}") and mine(f"item:{item['id']}"):
                    item["filed_kind"], item["filed_ticket_type"] = r.get("kind"), r.get("ticket_type", "")
    records, items = private_rows(state)
    for what, rows in (("item", items), ("record", records)):
        for k, row in rows.items():
            was = before.get(f"{what}:{k}")
            if was is None:
                source = [before[s] for s in [f"item:{row.get('inbox_id')}", *(f"file:{f}" for f in row.get("file_ids") or [])] if s in before]
                row["closed_by"] = me if all(s["by"] == {me} for s in source) else ""
            elif row.get("closed_by") not in ("", None, me) and row.get("note") != was["note"]:
                row["closed_by"] = ""
    for job in state.get("jobs", []):
        for r in job.get("records", []):
            if "closed_by" in r and str(r.get("id")) not in records:
                r.pop("closed_by")
    for i in state.get("inbox", []):
        if "closed_by" in i and str(i.get("id")) not in items:
            i.pop("closed_by")


def others_time_sheet(user: dict[str, Any], state: dict[str, Any], item_id: str) -> bool:
    """Whether Undo on this Inbox item would take off a time sheet, or a record made sensitive after
    it was filed, that somebody else saved."""
    if has_perm(user, "sensitive_docs", state):
        return False
    item = next((i for i in state.get("inbox", []) if i.get("id") == item_id), None) or {}
    ids = set(item.get("record_ids") or [])
    return any(_sensitive_record(r) and not _closed_by(r, user) and item.get("filed_kind") not in SENSITIVE_KINDS
               for job in state.get("jobs", []) for r in job.get("records", []) if r.get("id") in ids)


def keep_item_closed(state: dict[str, Any], records: list[dict[str, Any]]) -> None:
    """These records are going (Undo, a deleted job): the Inbox items they came from keep the
    sensitive kind they had, so neither the text nor the file opens with the record gone."""
    inbox = {i.get("id"): i for i in state.get("inbox", [])}
    for r in records:
        item = inbox.get(r.get("inbox_id"))
        if item and _sensitive_record(r) and not _filed_sensitive(item):
            item["filed_kind"], item["filed_ticket_type"] = r["kind"], r.get("ticket_type", "")


def keep_closed(state: dict[str, Any], job: dict[str, Any]) -> None:
    """Before a job is deleted: its sensitive files, which stay, are marked on their own entry."""
    closed = sensitive_file_ids(state)
    on_job = {str(f) for r in job.get("records", []) for f in r.get("file_ids") or []} | {str(job.get("contract_file_id") or "")}
    for meta in state.get("files", []):
        if str(meta.get("id")) in on_job & closed:
            meta["sensitive"] = True
    keep_item_closed(state, job.get("records", []))


# ---------- reading ----------

_NOTE_CHANGED = re.compile(r"^(.*? changed the note on '.*?') from '.*' to '.*'\.$", re.DOTALL)
_QUOTING = {"import_filed", "add_record", "edit_record", "record_filed", "contact_noted"}   # audit rows that quote a record


def _as_said(record: dict[str, Any]) -> str:
    """A conversation's note without the date to check again that follows what was said."""
    return re.sub(r" Check again \d{4}-\d\d-\d\d\.$", "", str(record.get("note") or ""))


def readable_audit(state: dict[str, Any]) -> list[dict[str, Any]]:
    """The audit rows as someone without "sensitive_docs" may read them. The saved rows are chained
    (domain/trail.py) and never rewritten: what a private record's note said is left out of a copy.
    A row about a changed note names its record since Dec 24; an older one doesn't, so what it
    quotes is always left out."""
    rows = state.get("audit", [])
    records, items = private_rows(state)
    lines = _first_lines(state, records, items)[0]
    titled = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(x) for x in sorted(lines, key=len, reverse=True)) + r")(?!\w)") if lines else None
    private = set(records) | {a["record_id"] for a in rows if a.get("private") and a.get("record_id")}
    said: dict[str, list[str]] = {}   # what a conversation since closed said, by job
    for job in state.get("jobs", []):
        for r in job.get("records", []):
            if str(r.get("id")) in records and len(_as_said(r)) >= 8:
                said.setdefault(job["id"], []).append(_as_said(r)[:500])

    def read(row: dict[str, Any]) -> dict[str, Any]:
        if row.get("action") not in _QUOTING:
            return row
        text = was = str(row.get("detail") or "")
        if row["action"] == "edit_record" and " changed the note on '" in text and (row.get("private") or not row.get("record_id") or row["record_id"] in private):
            hit = _NOTE_CHANGED.match(text)
            text = f"{hit.group(1) if hit else 'The note on a record was changed'}. What it said is hidden."
        if row["action"] == "contact_noted":
            for note in said.get(row.get("job_id"), []):
                text = text.replace(note, "(hidden)")
        if titled:
            text = titled.sub(lambda m: lines[m.group(0)], text)
        return row if text == was else {**row, "detail": text, "hidden": True}

    return [read(a) for a in rows]


def hide_sensitive_text(payload: Any, state: dict[str, Any]) -> Any:
    """`payload` (a page's data) as someone without "sensitive_docs" may see it (H2):
    - without the text of a payroll, time sheet, waiver or contract record or Inbox item
      (private_rows): an uploaded .txt or .csv puts its contents there (a record's note, an item's
      text), and one with no subject or file was titled by its first line;
    - without what the audit trail quotes of them, where the payload is the whole company (an export);
    - with the client pages' addresses (/p/...) cut from the emails' copies (the Outbox): a
      client's page serves the files sent with the pay app, signed waivers and certified payroll
      among them, to whoever holds the address.
    Returns a copy where something is hidden; what it shares with `payload` is left as it was."""
    import domain
    records, items = private_rows(state)
    lines, titles = _first_lines(state, records, items)
    said = {_as_said(r) for r in records.values() if r.get("note")}
    if payload is state:
        payload = {**state, "audit": readable_audit(state)}

    def walk(value: Any) -> Any:
        if isinstance(value, list):
            return [walk(v) for v in value]
        if not isinstance(value, dict):
            return value
        out = {k: walk(v) for k, v in value.items()}
        if isinstance(out.get("body"), str) and "/p/" in out["body"]:
            out["body"] = domain.CLIENT_PAGE_IN_TEXT.sub("/p/[link]", out["body"])
        rid = str(value.get("id") or "")
        if rid in records and out.get("note"):
            out["note"], out["hidden"] = "", True
        if rid in titles and out.get("label"):
            out["label"] = titles[rid]
        if rid in items and out.get("text"):
            if "subject" in out and not out["subject"] and not out.get("file_ids"):
                out["subject"] = closed_title(items[rid])   # what the page titles it by
            out["text"], out["hidden"] = "", True
            if out.get("amounts"):
                out["amounts"] = []   # read from that text
        if rid in items and out.get("title") in lines:
            out["title"] = lines[out["title"]]
        if value.get("record_id") in titles and out.get("name") in lines:
            out["name"] = titles[value["record_id"]]
        if isinstance(out.get("last_contact"), dict) and out["last_contact"].get("text") in said:
            out["last_contact"]["text"] = "(hidden)"
        return out

    return walk(payload)


def may_open_file(user: dict[str, Any], state: dict[str, Any], file_id: str) -> bool:
    """Whether this person may download this file (server.py's /api/files/<id>)."""
    return has_perm(user, "sensitive_docs", state) or file_id not in sensitive_file_ids(state)


def grant_sensitive_docs(state: dict[str, Any]) -> None:
    """H2: "sensitive_docs" is new, and what it gates was anyone's before. A custom profile that does
    the office's paperwork (OFFICE_PERMS) gets it; Member and the others don't. Owner holds every
    permission without it being stored. Safe to run again."""
    for p in _company(state).get("profiles") or []:
        if not isinstance(p, dict) or p.get("id") in BUILT_IN or not isinstance(p.get("perms"), list):
            continue
        if OFFICE_PERMS & set(p["perms"]) and "sensitive_docs" not in p["perms"]:
            p["perms"].append("sensitive_docs")


def _company(state: dict[str, Any]) -> dict[str, Any]:
    return state.setdefault("company", {})


def default_profiles(members_can_send: bool = False) -> list[dict[str, Any]]:
    """The two built-in profiles a company starts with (Owner's permissions are never stored)."""
    member = MEMBER_DEFAULT + (MEMBER_SENDS if members_can_send else [])
    return [{"id": OWNER, "name": "Owner", "built_in": True, "locked": True},
            {"id": MEMBER, "name": "Member", "built_in": True, "perms": [k for k in PERM_KEYS if k in member]}]


def profiles(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Every profile with its permissions filled in: Owner first, then Member, then custom ones.
    A company file from before profiles reads as the defaults."""
    stored = _company(state).get("profiles")
    if not isinstance(stored, list) or not stored:
        stored = default_profiles(bool(_company(state).get("members_can_send")))
    out = []
    for p in stored:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        perms = PERM_KEYS if p["id"] == OWNER else [k for k in PERM_KEYS if k in (p.get("perms") or [])]
        out.append({**p, "perms": list(perms)})
    if not any(p["id"] == OWNER for p in out):
        out.insert(0, default_profiles()[0] | {"perms": list(PERM_KEYS)})
    if not any(p["id"] == MEMBER for p in out):
        out.insert(1, default_profiles()[1])
    return out


def profile(state: dict[str, Any], profile_id: str) -> dict[str, Any] | None:
    return next((p for p in profiles(state) if p["id"] == profile_id), None)


def profile_ids(state: dict[str, Any]) -> list[str]:
    return [p["id"] for p in profiles(state)]


def profile_name(state: dict[str, Any], profile_id: str) -> str:
    p = profile(state, profile_id)
    return p["name"] if p else "Member"


def user_profile_id(user: dict[str, Any]) -> str:
    """A person's profile: profile_id on their account, or, for accounts from before profiles,
    their role (owner or member)."""
    return str(user.get("profile_id") or user.get("role") or MEMBER)


def perms_of(user: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """What this person may do. A profile that no longer exists gives Member's permissions."""
    pid = user_profile_id(user)
    p = profile(state, pid) or profile(state, MEMBER)
    return list(p["perms"]) if p else []


def has_perm(user: dict[str, Any], perm: str, state: dict[str, Any]) -> bool:
    if perm not in PERM_WORDS:
        raise KeyError(f"unknown permission {perm}")
    return perm in perms_of(user, state)


def may_take(user: dict[str, Any], action: str, state: dict[str, Any]) -> bool:
    """Whether this person may take this job action (mirrored by mayTake in static/js/jobs.js)."""
    need = JOB_ACTION_PERMS.get(action)
    return need is None or has_perm(user, need, state) or (action in JOB_ACTION_ALSO and has_perm(user, JOB_ACTION_ALSO[action], state))


def grantable(user: dict[str, Any], state: dict[str, Any]) -> set[str]:
    """The profiles this person may give someone (an invite, a change of profile): every one for
    an Owner; for anyone else who manages the team, Member (the company's starting profile, as
    an owner set it) and those that can do nothing they can't, so holding "team" doesn't lead to
    a Co-owner profile for themselves or anyone else (A4)."""
    if user_profile_id(user) == OWNER:
        return set(profile_ids(state))
    mine = set(perms_of(user, state))
    return {p["id"] for p in profiles(state) if p["id"] == MEMBER or (p["id"] != OWNER and set(p["perms"]) <= mine)}


def holders(state: dict[str, Any], perm: str) -> set[str]:
    """The ids of the profiles that hold this permission."""
    return {p["id"] for p in profiles(state) if perm in p["perms"]}


def save_profile(state: dict[str, Any], profile_id: str | None, name: Any, perms: Any, actor: str) -> dict[str, Any]:
    """Add a profile (profile_id None) or change one. Owner can't be changed; Member can be given
    other permissions but keeps its name. Names are unique on the team."""
    from domain import GateError, audit
    company = _company(state)
    current = profiles(state)
    existing = next((p for p in current if p["id"] == profile_id), None) if profile_id else None
    if profile_id and not existing:
        raise GateError("That profile no longer exists.")
    if existing and existing.get("locked"):
        raise GateError("The Owner profile holds every permission and can't be changed.")
    errors: dict[str, str] = {}
    if existing and existing["id"] == MEMBER:
        clean_name = existing["name"]
    else:
        clean_name = " ".join(str(name or "").split()) if isinstance(name, str) else ""
        if not clean_name or not re.search(r"[A-Za-z0-9]", clean_name):
            errors["name"] = "Name the profile, like Office manager."
        elif len(clean_name) > NAME_MAX:
            errors["name"] = f"Shorten the name to {NAME_MAX} characters or fewer."
        elif any(p["name"].lower() == clean_name.lower() and p["id"] != profile_id for p in current):
            errors["name"] = "Another profile has that name."
    if not isinstance(perms, list) or any(not isinstance(k, str) or k not in PERM_WORDS for k in perms):
        errors["perms"] = "Tick the permissions from the list."
    if errors:
        raise GateError("Profile not saved.", fields=errors)
    clean_perms = [k for k in PERM_KEYS if k in perms]
    if not existing and len(current) >= MAX_PROFILES:
        raise GateError(f"A company can have up to {MAX_PROFILES} profiles.")
    stored = [{k: v for k, v in p.items() if not (p["id"] == OWNER and k == "perms")} for p in current]
    if existing:
        before = existing["perms"]
        for p in stored:
            if p["id"] == existing["id"]:
                p["name"], p["perms"] = clean_name, clean_perms
        added = [PERM_WORDS[k] for k in clean_perms if k not in before]
        removed = [PERM_WORDS[k] for k in before if k not in clean_perms]
        renamed = clean_name != existing["name"]
        if not (added or removed or renamed):
            company["profiles"] = stored
            return next(p for p in profiles(state) if p["id"] == existing["id"])
        what = "; ".join(x for x in (
            f"renamed from {existing['name']}" if renamed else "",
            f"can now: {', '.join(added).lower()}" if added else "",
            f"can no longer: {', '.join(removed).lower()}" if removed else "") if x)
        audit(state, "", "team", f"{actor} changed the {clean_name} profile: {what}.", actor)
        saved_id = existing["id"]
    else:
        saved_id = "prof-" + secrets.token_hex(4)
        stored.append({"id": saved_id, "name": clean_name, "perms": clean_perms})
        audit(state, "", "team", f"{actor} added the {clean_name} profile: "
              f"{', '.join(PERM_WORDS[k] for k in clean_perms).lower() or 'no permissions'}.", actor)
    company["profiles"] = stored
    return next(p for p in profiles(state) if p["id"] == saved_id)


def delete_profile(state: dict[str, Any], profile_id: str, in_use: bool, actor: str) -> None:
    """Delete a custom profile no one holds (people and open invites move to another first)."""
    from domain import GateError, audit
    p = profile(state, profile_id)
    if not p:
        raise GateError("That profile no longer exists.")
    if p["id"] in BUILT_IN:
        raise GateError(f"The {p['name']} profile is built in and can't be deleted.")
    if in_use:
        raise GateError(f"Someone on the team or an open invite has the {p['name']} profile. Give them another profile first.")
    _company(state)["profiles"] = [{k: v for k, v in q.items() if not (q["id"] == OWNER and k == "perms")}
                                   for q in profiles(state) if q["id"] != profile_id]
    audit(state, "", "team", f"{actor} deleted the {p['name']} profile.", actor)


def grant_manage_jobs(state: dict[str, Any]) -> None:
    """Round 1: manage_jobs is new, and what it gates was anyone's before. A custom profile that
    could delete drafts or finish jobs gets it; Member and the custom profiles that couldn't do
    either don't (an owner ticks it for them). Owner holds every permission without it being stored.
    Safe to run again."""
    for p in _company(state).get("profiles") or []:
        if not isinstance(p, dict) or p.get("id") in BUILT_IN or not isinstance(p.get("perms"), list):
            continue
        if ("void" in p["perms"] or "close_jobs" in p["perms"]) and "manage_jobs" not in p["perms"]:
            p["perms"].append("manage_jobs")


def migrate_company(state: dict[str, Any]) -> None:
    """settings-auth (S6): give a company file its profiles. "Members can send", the switch the
    profiles replace, becomes the Member profile's three send permissions, and the switch is
    retired. Safe to run again: a file that has profiles is left alone, but the switch is dropped."""
    company = _company(state)
    if not isinstance(company.get("profiles"), list) or not company["profiles"]:
        company["profiles"] = default_profiles(bool(company.get("members_can_send")))
    company.pop("members_can_send", None)
