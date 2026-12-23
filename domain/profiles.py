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
    "send": "send_payapps",
    "waiver-answer": "send_payapps",   # Is this a lien waiver? answered by someone who can send (JOB_ACTION_ALSO: on a retainage request, ask_retainage)
    "waiver": "send_waivers",
    "waiver-not-needed": "send_waivers",   # the way out of sending one (B2 of the Oct 30 review)
    "retainage": "ask_retainage",
    "match-payment": "record_payments",
    "retainage-paid": "record_payments",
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
    "edit-record": None, "record-update": None, "daily-record": None, "daily-record-edit": None, "dismiss-row": None, "pencil": None, "pencil-response": None,
    "learn-rejection": None, "import-qbo": None,
    # Added on dev by the other streams of the Oct 29 review (anyone, as they shipped).
    "waiver-type": None, "record-work": None, "co-logged": None, "co-work-started": None,
}


# A second permission that takes the action too: whoever asks for retainage answers the questions on
# its request; the domain refuses it for anything that is not one (domain.Answerer).
JOB_ACTION_ALSO: dict[str, str] = {"waiver-answer": "ask_retainage"}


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


def _sensitive_record(record: dict[str, Any]) -> bool:
    return record.get("kind") in SENSITIVE_KINDS or (record.get("kind") == "ticket" and record.get("ticket_type") in SENSITIVE_TICKETS)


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
        if item.get("kind") in SENSITIVE_KINDS or item.get("filed_kind") in SENSITIVE_KINDS:
            out.update(str(f) for f in item.get("file_ids") or [])
    # A field app's time sheets, waiting or imported (field_import.py).
    out.update(str(e.get("file_id")) for e in state.get("field_imports") or [])
    out.update(str(f.get("id")) for f in state.get("files", []) if f.get("time_sheets"))   # and one long off its list
    # Jobs, Compliance: a W-9 or certified payroll (compliance.SENSITIVE_TYPES) is as private as
    # payroll on a job record, by /api/files/<id>, the compliance tab's own link and the export.
    import compliance
    for doc in (state.get("compliance") or {}).get("docs") or []:
        if isinstance(doc, dict) and doc.get("file_id") and doc.get("type") in compliance.SENSITIVE_TYPES:
            out.add(str(doc["file_id"]))
    return out


def hide_sensitive_text(payload: Any, state: dict[str, Any]) -> Any:
    """`payload` (a page's data) as someone without "sensitive_docs" may see it (H2):
    - without the text of a payroll, time sheet, waiver or contract record or Inbox item: an
      uploaded .txt or .csv puts its contents there (a record's note, an item's text);
    - with the client pages' addresses (/p/...) cut from the emails' copies (the Outbox): a
      client's page serves the files sent with the pay app, signed waivers and certified payroll
      among them, to whoever holds the address.
    Returns a copy where something is hidden; what it shares with `payload` is left as it was."""
    import domain
    # By its files as well as its kind: a time sheet's Inbox item is a plain "ticket", and a payroll
    # record changed to a note keeps its file closed through the item it came from. The text is
    # that file's contents either way, so it is hidden wherever the file can't be opened.
    closed = sensitive_file_ids(state)

    def private(row: dict[str, Any]) -> bool:
        return any(str(f) in closed for f in row.get("file_ids") or [])

    records = {str(r.get("id")) for job in state.get("jobs", []) for r in job.get("records", []) if _sensitive_record(r) or private(r)}
    items = {str(i.get("id")) for i in state.get("inbox", [])
             if i.get("kind") in SENSITIVE_KINDS or i.get("filed_kind") in SENSITIVE_KINDS or private(i)}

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
        if rid in items and out.get("text"):
            out["text"], out["hidden"] = "", True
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
