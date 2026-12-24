"""Compliance documents and lien deadlines (Siteline comparison, items 7 and 8): the Jobs,
Compliance tab.

Kept in state["compliance"], apart from the jobs, so nothing else's shape changes:

- docs: the company's documents: certificates of insurance, W-9s, contractor licenses, bonds, DBE
  certifications, certified payroll and anything else. Each: {id, type, holder, issuer, number,
  effective_on, expires_on, payer_id, job_id, additional_insured, note, file_id, added_at,
  added_by}. payer_id names the client a document is for (a COI naming them as additional
  insured); blank is the company's own, good for every client. No Social Security or tax ID is
  kept as a field: a W-9 is its file only, and a number shaped like either is refused.
- requirements: what a client (or one of its jobs) needs on file: {id, payer_id, job_id, type,
  additional_insured, note}.
- remind_days: when reminders go before a document expires (30, 14 and 3 days unless changed).
- liens: {job id: the lien inputs}: state, how the company stands to the owner (tier; kept with
  who owns the property on the job, jobowner.py, and shared with prompt pay), first
  and last furnishing (the last read from the latest job record when not typed), the Notice of
  Commencement's filing date, a notice of contest received, a waiver signed outside Duracash,
  what was done when (done) and what the company isn't doing (skipped). liens.py works out the
  dates from these.

Files go through the importer's store (importer.store_bytes), registered on state["files"] with
the importer's kind (insurance, payroll, other) and, for a W-9 or certified payroll, sensitive:
only people with "See payroll and sensitive documents" (sensitive_docs) open those, here and by
/api/files/<id>, and the export with files leaves them out for others (profiles.sensitive_file_ids).

Reminders: reminders.py's "compliance" kind reads reminder_items(): a document expiring within a
reminder day or expired, a client's requirement with nothing current on file, and a lien
deadline coming up on an open job. In the app they are rows on the Dashboard's To Do.

The soft gate: payapp_warnings() says when a job's client needs a certificate of insurance and
the one on file is expired or missing. The pay app page shows it above Approve & send; it never
stops the send.
"""

from __future__ import annotations

import re
import secrets
from datetime import date, datetime, timezone
from typing import Any

import jobowner
import liens

DOC_TYPES: dict[str, dict[str, Any]] = {
    "coi": {"label": "Certificate of insurance (COI)", "file_kind": "insurance", "sensitive": False, "expires": True},
    "w9": {"label": "W-9", "file_kind": "other", "sensitive": True, "expires": False, "no_number": True},
    "license": {"label": "Contractor license", "file_kind": "other", "sensitive": False, "expires": True},
    "bond": {"label": "Bond", "file_kind": "other", "sensitive": False, "expires": True},
    "dbe": {"label": "DBE certification", "file_kind": "other", "sensitive": False, "expires": True, "recheck_from": "2026-09-25"},
    "payroll": {"label": "Certified payroll", "file_kind": "payroll", "sensitive": True, "expires": False, "no_number": True},
    "other": {"label": "Other", "file_kind": "other", "sensitive": False, "expires": True},
}
SENSITIVE_TYPES = {k for k, v in DOC_TYPES.items() if v["sensitive"]}
DEFAULT_REMIND_DAYS = [30, 14, 3]
MAX_REMIND_DAYS = 120
MAX_DOCS = 500
MAX_REQUIREMENTS = 200
TEXT_MAX = 120
NOTE_MAX = 500
# A Social Security number (123-45-6789) or an employer ID (12-3456789), with or without spaces.
_TAX_ID = re.compile(r"\b\d{3}[- ]\d{2}[- ]\d{4}\b|\b\d{2}[- ]\d{7}\b")
_TAX_WORDS = re.compile(r"\b(?:ssn|ein|tin|fein|itin|social security|tax id|taxpayer)\b", re.I)
DOC_ID = r"cdoc-[0-9a-f]{8}"
REQ_ID = r"creq-[0-9a-f]{8}"


def _gate(message: str, fields: dict[str, str] | None = None, extra: dict[str, Any] | None = None):
    import domain
    return domain.GateError(message, fields=fields, extra=extra)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def section(state: dict[str, Any]) -> dict[str, Any]:
    """state["compliance"], with its parts, made on first use."""
    c = state.setdefault("compliance", {})
    c.setdefault("docs", [])
    c.setdefault("requirements", [])
    c.setdefault("liens", {})
    return c


def remind_days(state: dict[str, Any]) -> list[int]:
    saved = (state.get("compliance") or {}).get("remind_days")
    if isinstance(saved, list) and saved and all(isinstance(d, int) and not isinstance(d, bool) for d in saved):
        return sorted({d for d in saved if 0 < d <= MAX_REMIND_DAYS}, reverse=True) or list(DEFAULT_REMIND_DAYS)
    return list(DEFAULT_REMIND_DAYS)


# ---------- checking what a form sends ----------

def _text(body: dict[str, Any], key: str, limit: int = TEXT_MAX) -> str:
    value = body.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _gate("That wasn't understood.", {key: "Enter text here."})
    value = " ".join(value.split()) if limit <= TEXT_MAX else value.strip()
    if len(value) > limit:
        raise _gate(f"Keep it under {limit} characters.", {key: f"Keep it under {limit} characters."})
    return value


def _date(body: dict[str, Any], key: str, label: str) -> str:
    raw = _text(body, key, 10)
    if not raw:
        return ""
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise _gate(f"Enter {label} as a date.", {key: f"Enter {label} as a date."})
    if not 1990 <= day.year <= 2100:
        raise _gate(f"Enter {label} between 1990 and 2100.", {key: f"Enter {label} between 1990 and 2100."})
    return day.isoformat()


def no_tax_ids(value: str, key: str) -> None:
    """Refuse a Social Security or employer ID number, or a field that says it is one."""
    if _TAX_ID.search(value) or _TAX_WORDS.search(value):
        raise _gate("Don't enter Social Security or tax ID numbers. Upload the W-9 file instead; Duracash keeps no tax IDs.",
                    {key: "Don't enter Social Security or tax ID numbers here."})


def _payer_id(state: dict[str, Any], body: dict[str, Any], required: bool = False) -> str:
    pid = _text(body, "payer_id")
    if not pid:
        if required:
            raise _gate("Pick the client.", {"payer_id": "Pick the client."})
        return ""
    if not any(p["id"] == pid for p in state.get("payers", [])):
        raise _gate("Client not found.", {"payer_id": "Client not found."})
    return pid


def _job_id(state: dict[str, Any], body: dict[str, Any], payer_id: str = "") -> str:
    jid = _text(body, "job_id")
    if not jid:
        return ""
    job = next((j for j in state.get("jobs", []) if j["id"] == jid), None)
    if not job:
        raise _gate("Job not found.", {"job_id": "Job not found."})
    if payer_id and job.get("payer_id") != payer_id:
        raise _gate("That job is for another client.", {"job_id": "That job is for another client."})
    return jid


def _type(body: dict[str, Any]) -> str:
    kind = _text(body, "type")
    if kind not in DOC_TYPES:
        raise _gate("Pick the kind of document.", {"type": "Pick the kind of document."})
    return kind


def _audit(state: dict[str, Any], job_id: str, action: str, detail: str, actor: str) -> None:
    import domain
    domain.audit(state, job_id, action, detail, actor)


# ---------- documents ----------

def _doc_fields(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    kind = _type(body)
    spec = DOC_TYPES[kind]
    out = {"type": kind, "holder": _text(body, "holder"), "issuer": _text(body, "issuer"), "number": _text(body, "number", 60),
           "effective_on": _date(body, "effective_on", "the effective date"), "expires_on": _date(body, "expires_on", "the expiry date"),
           "note": _text(body, "note", NOTE_MAX)}
    for key in ("holder", "issuer", "number", "note"):
        no_tax_ids(out[key], key)
    if spec.get("no_number") and out["number"]:
        raise _gate(f"A {spec['label']} keeps no number here. Upload its file.", {"number": "Leave this blank; upload the file."})
    if out["effective_on"] and out["expires_on"] and out["expires_on"] < out["effective_on"]:
        raise _gate("The expiry date is before the effective date.", {"expires_on": "Enter an expiry date on or after the effective date."})
    out["payer_id"] = _payer_id(state, body)
    out["job_id"] = _job_id(state, body, out["payer_id"])
    if out["job_id"] and not out["payer_id"]:
        out["payer_id"] = next(j.get("payer_id", "") for j in state["jobs"] if j["id"] == out["job_id"])
    out["additional_insured"] = body.get("additional_insured") is True and kind == "coi"
    if out["additional_insured"] and not out["payer_id"]:
        raise _gate("Pick the client named as additional insured.", {"payer_id": "Pick the client named as additional insured."})
    return out


def find_doc(state: dict[str, Any], doc_id: str) -> dict[str, Any]:
    doc = next((d for d in section(state)["docs"] if d["id"] == doc_id), None)
    if not doc:
        raise _gate("Document not found.")
    return doc


def add_doc(state: dict[str, Any], body: dict[str, Any], actor: str) -> dict[str, Any]:
    c = section(state)
    if len(c["docs"]) >= MAX_DOCS:
        raise _gate(f"Up to {MAX_DOCS} documents. Delete old ones first.")
    doc = {"id": "cdoc-" + secrets.token_hex(4), **_doc_fields(state, body), "file_id": "", "added_at": _now(), "added_by": actor}
    c["docs"].append(doc)
    _audit(state, doc["job_id"], "compliance_doc_add", f"{actor} added {doc_words(state, doc)}.", actor)
    return doc


def update_doc(state: dict[str, Any], doc_id: str, body: dict[str, Any], actor: str) -> dict[str, Any]:
    doc = find_doc(state, doc_id)
    fields = _doc_fields(state, {**{k: doc.get(k) for k in ("type",)}, **body})
    if fields["type"] != doc["type"] and doc.get("file_id") and DOC_TYPES[doc["type"]]["sensitive"] != DOC_TYPES[fields["type"]]["sensitive"]:
        raise _gate("Delete this document and add it again to change it to that kind.", {"type": "Delete it and add it again as that kind."})
    if any((fields[k] or "") != (doc.get(k) or "") for k in ("type", "holder", "issuer", "number", "effective_on", "expires_on")):
        for k in ("checked_on", "checked_by", "checked_at"):   # another certificate: confirmed again
            doc.pop(k, None)
    doc.update(fields)
    doc["updated_at"], doc["updated_by"] = _now(), actor
    _audit(state, doc["job_id"], "compliance_doc_update", f"{actor} updated {doc_words(state, doc)}.", actor)
    return doc


def needs_check(doc: dict[str, Any]) -> bool:
    """A DBE certification nobody has confirmed since 49 CFR 26.111 had every firm rechecked (effective
    Sept 25, 2026): the paper on file can show dates that no longer hold."""
    return bool(DOC_TYPES.get(doc.get("type"), {}).get("recheck_from")) and not doc.get("checked_on")


def confirm_doc(state: dict[str, Any], doc_id: str, body: dict[str, Any], actor: str, today: date) -> dict[str, Any]:
    """The person confirmed the certification with the certifier, on checked_on. Sent again it corrects the
    day; undo: True takes it back (a blank day is a day forgotten, and is refused)."""
    doc = find_doc(state, doc_id)
    since = DOC_TYPES.get(doc.get("type"), {}).get("recheck_from")
    if not since:
        raise _gate("Only a DBE certification is confirmed this way.")
    if body.get("undo") is True:
        if not doc.get("checked_on"):
            raise _gate("That was taken back already. Look at the page again.")
        was = doc["checked_on"]
        for k in ("checked_on", "checked_by", "checked_at"):
            doc.pop(k, None)
        doc["checks"] = int(doc.get("checks") or 0) + 1   # each change made to it: the page sends the count it was showing (seen)
        _audit(state, doc.get("job_id", ""), "compliance_doc_update", f"{actor} took back that {doc_words(state, doc)} was confirmed with the certifier (checked {was}). It needs checking again.", actor)
        return doc
    day = _date(body, "checked_on", "the day you checked")
    if not day or day > today.isoformat():
        raise _gate("Enter the day you checked.", {"checked_on": "Enter the day you checked with the certifier, not a day to come."})
    if day < since:
        raise _gate("Check it again.", {"checked_on": "Enter a day on or after Sep 25, 2026, when the recheck of every firm began."})
    doc["checked_on"], doc["checked_by"], doc["checked_at"] = day, actor, _now()
    doc["checks"] = int(doc.get("checks") or 0) + 1
    _audit(state, doc.get("job_id", ""), "compliance_doc_update", f"{actor} confirmed {doc_words(state, doc)} with the certifier, checked {day}.", actor)
    return doc


def delete_doc(state: dict[str, Any], doc_id: str, actor: str) -> list[dict[str, Any]]:
    """Take the document off, and its file off the company's files. Returns the file metas to
    delete from disk once the change is saved."""
    doc = find_doc(state, doc_id)
    c = section(state)
    c["docs"] = [d for d in c["docs"] if d["id"] != doc_id]
    gone = [m for m in state.get("files", []) if m["id"] == doc.get("file_id")]
    if gone:
        state["files"] = [m for m in state["files"] if m["id"] != doc["file_id"]]
    _audit(state, doc.get("job_id", ""), "compliance_doc_delete", f"{actor} deleted {doc_words(state, doc)}{' and its file' if gone else ''}.", actor)
    return gone


def attach_file(state: dict[str, Any], doc_id: str, meta: dict[str, Any], actor: str) -> list[dict[str, Any]]:
    """Register an uploaded file (importer.store_bytes) as the document's file, replacing the
    one it had. Returns the replaced file metas, to delete from disk once saved."""
    import importer
    doc = find_doc(state, doc_id)
    spec = DOC_TYPES[doc["type"]]
    meta = {**meta, "kind": spec["file_kind"], "compliance_doc_id": doc_id}
    if spec["sensitive"]:
        meta["sensitive"] = True
    old = [m for m in state.get("files", []) if m["id"] == doc.get("file_id")]
    if old:
        state["files"] = [m for m in state["files"] if m["id"] != doc["file_id"]]
    importer.register_file(state, meta)
    doc["file_id"] = meta["id"]
    _audit(state, doc.get("job_id", ""), "compliance_doc_file", f"{actor} uploaded the file for {doc_words(state, doc)}.", actor)
    return old


def is_sensitive_file(state: dict[str, Any], file_id: str) -> bool:
    """A W-9 or certified payroll's file: it takes "See payroll and sensitive documents" to open,
    like payroll on a job record (domain.profiles.sensitive_file_ids, which reads SENSITIVE_TYPES)."""
    from domain import profiles
    meta = next((m for m in state.get("files", []) if m["id"] == file_id), None)
    return bool(meta and (meta.get("sensitive") or file_id in profiles.sensitive_file_ids(state)))


def doc_words(state: dict[str, Any], doc: dict[str, Any]) -> str:
    label = DOC_TYPES.get(doc.get("type"), DOC_TYPES["other"])["label"]
    payer = next((p.get("name", "") for p in state.get("payers", []) if p["id"] == doc.get("payer_id")), "")
    return f"the {label}{' for ' + payer if payer else ''}"


def doc_status(doc: dict[str, Any], today: date, warn_days: int) -> str:
    """current, expiring (within the first reminder day), expired, no_expiry, or needs_check (needs_check)."""
    exp = liens._day(doc.get("expires_on"))
    if needs_check(doc) and not (exp and exp < today):
        return "needs_check"
    if not exp:
        return "no_expiry"
    if exp < today:
        return "expired"
    return "expiring" if (exp - today).days <= warn_days else "current"


def _replaced(docs: list[dict[str, Any]]) -> set[str]:
    """Documents a newer one of the same kind and holder (client, job, additional insured) takes
    over from, a renewed COI: no reminders for the old one. Newer is a later effective date; when
    neither has one, a later expiry date. A document with no expiry date never takes over from a
    dated one by being undated (Nov 27 hunt: an old undated COI silenced the renewed one)."""
    def key(d: dict[str, Any]) -> tuple:
        return (d.get("type"), d.get("payer_id", ""), d.get("job_id", ""), d.get("additional_insured", False))

    def newer(b: dict[str, Any], a: dict[str, Any]) -> bool:
        if b.get("effective_on") or a.get("effective_on"):
            return bool(b.get("effective_on")) and b["effective_on"] > (a.get("effective_on") or "")
        return bool(b.get("expires_on")) and bool(a.get("expires_on")) and b["expires_on"] > a["expires_on"]

    return {a["id"] for a in docs if a.get("type") not in {"payroll", "other"}
            and any(b is not a and key(b) == key(a) and newer(b, a) for b in docs)}


# ---------- requirements ----------

def add_requirement(state: dict[str, Any], body: dict[str, Any], actor: str) -> dict[str, Any]:
    c = section(state)
    if len(c["requirements"]) >= MAX_REQUIREMENTS:
        raise _gate(f"Up to {MAX_REQUIREMENTS} requirements.")
    kind = _type(body)
    payer_id = _payer_id(state, body, required=True)
    req = {"id": "creq-" + secrets.token_hex(4), "type": kind, "payer_id": payer_id, "job_id": _job_id(state, body, payer_id),
           "additional_insured": body.get("additional_insured") is True and kind == "coi", "note": _text(body, "note", NOTE_MAX),
           "added_at": _now(), "added_by": actor}
    no_tax_ids(req["note"], "note")
    c["requirements"].append(req)
    _audit(state, req["job_id"], "compliance_requirement_add", f"{actor} noted that {_payer_name(state, payer_id)} needs a {DOC_TYPES[kind]['label']}"
           f"{' naming them as additional insured' if req['additional_insured'] else ''}.", actor)
    return req


def delete_requirement(state: dict[str, Any], req_id: str, actor: str) -> None:
    c = section(state)
    req = next((r for r in c["requirements"] if r["id"] == req_id), None)
    if not req:
        raise _gate("Requirement not found.")
    c["requirements"] = [r for r in c["requirements"] if r["id"] != req_id]
    _audit(state, req.get("job_id", ""), "compliance_requirement_delete",
           f"{actor} took off {_payer_name(state, req['payer_id'])}'s need for a {DOC_TYPES[req['type']]['label']}.", actor)


def merge_client(state: dict[str, Any], from_id: str, into_id: str) -> dict[str, int]:
    """Two clients merged (domain.merge_payer): what the removed one needed on file, and the
    documents naming it, belong to the one that stays, so the COI it asked for still warns and
    reminds. A requirement or document the kept client has already, word for word, isn't kept
    twice. {"requirements", "docs"}: how many moved."""
    c = state.get("compliance") or {}
    moved = {"requirements": 0, "docs": 0}
    for part, same in (("requirements", ("type", "job_id", "additional_insured")), ("docs", None)):
        rows, kept = c.get(part) or [], []
        for row in rows:
            if row.get("payer_id") != from_id:
                kept.append(row)
                continue
            twin = {**row, "payer_id": into_id}
            # The same need (its note aside), or the same document all through (its id and who added it aside).
            mine = (lambda r: tuple(r.get(k) or "" for k in same)) if same else \
                (lambda r: sorted((k, repr(v)) for k, v in r.items() if k not in {"id", "added_at", "added_by"}))
            if any(o is not row and o.get("payer_id") == into_id and mine(o) == mine(twin) for o in rows):
                continue
            row["payer_id"] = into_id
            kept.append(row)
            moved[part] += 1
        if part in c:
            c[part] = kept
    return moved


def _payer_name(state: dict[str, Any], payer_id: str) -> str:
    return next((p.get("name", "") for p in state.get("payers", []) if p["id"] == payer_id), "") or "The client"


def meets(req: dict[str, Any], doc: dict[str, Any]) -> bool:
    """Whether a document is the kind a requirement asks for, for that client and job. A COI
    naming the client as additional insured must be that client's own; one filed for a job meets
    only that job's requirement."""
    if doc.get("type") != req["type"]:
        return False
    # A job's own document is for that job only: it doesn't meet a client-wide requirement (Nov 27).
    if doc.get("job_id") and doc["job_id"] != req.get("job_id"):
        return False
    if req.get("additional_insured"):
        return doc.get("payer_id") == req["payer_id"] and bool(doc.get("additional_insured"))
    return doc.get("payer_id", "") in {"", req["payer_id"]}


def requirement_status(state: dict[str, Any], req: dict[str, Any], today: date) -> tuple[str, dict[str, Any] | None]:
    """(met | needs_check | expired | missing, the best document): met by a document not expired;
    needs_check when the only ones are DBE certifications nobody has confirmed; expired when only
    expired ones fit."""
    fits = [d for d in section(state)["docs"] if meets(req, d)]
    live = [d for d in fits if not liens._day(d.get("expires_on")) or liens._day(d["expires_on"]) >= today]
    if live and all(needs_check(d) for d in live):
        return "needs_check", max(live, key=lambda d: d.get("expires_on") or "9999")
    if live:
        return "met", max((d for d in live if not needs_check(d)), key=lambda d: d.get("expires_on") or "9999")
    if fits:
        return "expired", max(fits, key=lambda d: d.get("expires_on") or "")
    return "missing", None


def _reqs_for_job(state: dict[str, Any], job: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in section(state)["requirements"] if r["payer_id"] == job.get("payer_id") and (not r.get("job_id") or r["job_id"] == job["id"])]


def payapp_warnings(state: dict[str, Any], job: dict[str, Any], today: date) -> list[str]:
    """The soft gate before a pay app goes: the client needs a certificate of insurance and the
    one on file has expired, or there is none. Warnings only; nothing is refused."""
    out = []
    for req in _reqs_for_job(state, job):
        if req["type"] != "coi":
            continue
        status, doc = requirement_status(state, req, today)
        who = _payer_name(state, req["payer_id"])
        named = " naming them as additional insured" if req.get("additional_insured") else ""
        if status == "expired":
            out.append(f"{who} needs a certificate of insurance{named}. The one on file expired {liens._day(doc['expires_on']):%b} {liens._day(doc['expires_on']).day}, {liens._day(doc['expires_on']).year}.")
        elif status == "missing":
            out.append(f"{who} needs a certificate of insurance{named}, and none is on file.")
    return out


# ---------- lien inputs ----------

AFFIDAVIT = "affidavit_nonpayment"


def typed_waivers(state: dict[str, Any], job_id: str) -> list[dict[str, Any]]:
    """The waivers typed on the lien dates, not about a pay app here: [{id, dated_on, filed, skipped, ended,
    old}] (domain/gawaivers.py's marks), the last of them the one in the box. Before Dec 25 there was one date
    and one "done" for the whole job: the filing is that date's, unless it was filed before the
    waiver was dated; then nobody knows whose it is (_loose_affidavit)."""
    saved = ((state.get("compliance") or {}).get("liens") or {}).get(job_id) or {}
    if "waivers" in saved:
        return saved["waivers"]
    on = str(saved.get("waiver_signed_on") or "")
    if not on:
        return []
    done = str((saved.get("done") or {}).get(AFFIDAVIT) or "")
    return [{"id": "t1", "dated_on": on, **({"filed": {"on": done, "old": True}} if done and done >= on else {}),
             **({"skipped": {"old": True}} if AFFIDAVIT in (saved.get("skipped") or []) else {})}]


def _loose_affidavit(state: dict[str, Any], job_id: str) -> dict[str, Any]:
    """An affidavit marked before each waiver had its own, that no typed date accounts for: {filed_on, skipped}."""
    saved = ((state.get("compliance") or {}).get("liens") or {}).get(job_id) or {}
    mine = [] if "waivers" in saved else typed_waivers(state, job_id)
    done = str((saved.get("done") or {}).get(AFFIDAVIT) or "")
    return {"filed_on": "" if any(t.get("filed") for t in mine) else done, "skipped": AFFIDAVIT in (saved.get("skipped") or []) and not mine}


def _row_change(saved: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """The body for a change to one row (set_job_liens): only that row's, whatever else came with it."""
    full = {k: body[k] for k in ("affidavit", "later_work") if k in body}
    mark, step = body.get("mark"), body.get("bond_step")
    if isinstance(mark, dict):
        key = str(mark.get("key") or "")
        done, skipped = {k: v for k, v in (saved.get("done") or {}).items() if k != key}, [k for k in saved.get("skipped") or [] if k != key]
        if mark.get("filed_on"):
            done[key] = mark["filed_on"]
        elif mark.get("skip"):
            skipped.append(key)
            if (saved.get("done") or {}).get(key):
                done[key] = saved["done"][key]
        full.update(done=done, skipped=skipped)
    if isinstance(step, dict):
        full["bond"] = [k for k in saved.get("bond") or [] if k != step.get("key")] + ([step.get("key")] if step.get("on") else [])
    return full


def _stale_box(saved: str, body: dict[str, Any], on: str, settled: bool) -> bool:
    """Whether the waiver date box is to be left alone: the person didn't change it, or the page sent no
    waiver_was (what the box was showing) with a blank. One changed on a page that showed another date than the
    one saved now is refused: it would delete or change a waiver the person hasn't seen."""
    if body.get("waiver_another") is True:
        return not on
    was = _text(body, "waiver_was") if "waiver_was" in body else None
    if on == saved or on == was or not on and was is None:
        return True
    if saved and was != saved and not (was is None and settled):
        message = "The waiver date saved here has changed since this page was opened. Open the page again, then enter it."
        raise _gate(message, {"waiver_signed_on": message})
    return False


def _keep_typed(state: dict[str, Any], job_id: str, boxed: str, body: dict[str, Any], on: str) -> list[dict[str, Any]]:
    """The typed waivers with the box's new date saved. boxed: the date saved in the box, which says which
    waiver it is about: the last one, when it is that one's date. That one is corrected, or taken off by a
    blank, unless this is another waiver, or its affidavit is done with or it has ended. A box that was
    showing none of them changes none: what is typed there is a new one beside them."""
    another = body.get("waiver_another") is True
    typed = [dict(t) for t in typed_waivers(state, job_id)]
    last = typed[-1] if typed and boxed and typed[-1]["dated_on"] == boxed else None
    settled = bool(last) and any(last.get(k) for k in ("filed", "skipped", "ended"))
    if not on:
        return typed[:-1] if last and not settled else typed
    mine = last if last and not another and not settled else None
    # Two waivers can carry one date, and so can one waiver entered twice: only the person knows.
    if body.get("waiver_same_ok") is not True and any(t["dated_on"] == on and not t.get("ended") for t in typed if t is not mine):
        raise _gate(f"A waiver dated {liens._day(on):%b} {liens._day(on).day}, {liens._day(on).year} is here already, still unpaid. Is this another waiver with the same date?", extra={"waiver_same": True})
    if mine:
        mine["dated_on"] = on
        return typed
    return [*typed, {"id": f"t{1 + max([int(t['id'][1:]) for t in typed] or [0])}", "dated_on": on}]


def _merge(state: dict[str, Any], job: dict[str, Any], saved: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """The answers but the waiver date as they are to be: those in the body, and the saved ones where it has none.
    was: what the page was showing in each box it sends. A box that still says that wasn't changed there,
    and one changed there and here since is refused, beside it."""
    who = jobowner.owner(state, job)
    now = {k: str(saved.get(k) or "") for k in ("state", *liens.DATE_INPUTS) if k != "waiver_signed_on"}
    now.update(tier=jobowner.saved_hired(state, job)[0], owner=who["owner"] if who["from"] == "saved" else "")
    was, out = body.get("was") if isinstance(body.get("was"), dict) else {}, dict(now)
    for key in now:
        if key not in body:
            continue
        new = _date(body, key, "the date") if key in liens.DATE_INPUTS else _text(body, key).upper() if key == "state" else _text(body, key)
        if key in was and new != now[key]:
            shown = _text(was, key).upper() if key == "state" else _text(was, key)
            if new == shown:
                continue
            if shown != now[key]:
                message = "This was changed since the page was opened. Open the page again, then change it."
                raise _gate(message, {key: message})
        out[key] = new
    return out


def _set_affidavit(state: dict[str, Any], job: dict[str, Any], out: dict[str, Any], change: dict[str, Any], actor: str, today: date) -> None:
    """One waiver's affidavit: {waiver: its ref, filed_on | skip | undo}, or for a typed one ended (paid or
    given back). ref "before" is the mark from before each waiver had its own, which only comes off."""
    ref = _text(change, "waiver")
    filed = _date(change, "filed_on", "the day it was filed")
    if filed and filed > today.isoformat():
        raise _gate("Enter the day it was filed, not a day to come.", {"filed_on": "Enter the day it was filed, not a day to come."})
    if ref == "before":
        out["done"].pop(AFFIDAVIT, None)
        out["skipped"] = [k for k in out["skipped"] if k != AFFIDAVIT]
        return
    if not ref.startswith("typed:"):
        from domain import set_affidavit
        set_affidavit(state, job, ref, {"filed_on": filed, "skip": change.get("skip") is True}, actor)
        return
    rec = next((t for t in out["waivers"] if f"typed:{t['id']}" == ref), None)
    if not rec:
        raise _gate("That waiver isn't here any more. Look at the page again.")
    if "ended" in change:
        rec.pop("ended", None)
        if change["ended"] is True:
            rec["ended"] = {"by": actor, "at": _now()}
        return
    from domain import mark_affidavit
    mark_affidavit(rec, {"filed_on": filed, "skip": change.get("skip") is True}, actor, _now())


def set_job_liens(state: dict[str, Any], job_id: str, body: dict[str, Any], actor: str, today: date | None = None) -> dict[str, Any]:
    """Save a job's lien inputs: those in the body, all else stays as it is saved (_merge). A blank date clears it;
    tier blank is "from the client's type". row: a button on one
    row, or one step of the bond checklist. Only that changes, whatever else the page it came from was showing:
    mark {key, filed_on, skip or undo}, bond_step {key, on}, affidavit or later_work."""
    today = today or datetime.now(timezone.utc).date()
    job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
    if not job:
        raise _gate("Job not found.")
    saved = section(state)["liens"].get(job_id) or {}
    row = body.get("row") is True
    if row:
        body = _row_change(saved, body)
    out: dict[str, Any] = {}
    now = _merge(state, job, saved, body)
    code = now["state"]
    if code and not re.fullmatch(r"[A-Z]{2}", code):
        raise _gate("Enter the two-letter state.", {"state": "Enter the two-letter state, like GA."})
    out["state"] = code
    # Who hired you and who owns the property are kept once, with prompt pay (jobowner.py). "public" as
    # who hired you is a page from before they were two questions.
    tier, said = now["tier"], now["owner"]
    if tier and tier not in liens.TIERS and tier != "public":
        raise _gate("Pick who hired you.", {"tier": "Pick who hired you."})
    if said and said not in jobowner.OWNERS:
        raise _gate("Pick who owns the property.", {"owner": "Pick who owns the property."})
    out["tier"] = tier
    if "tier" not in body and not tier and saved.get("tier") == "public":
        out["tier"] = "public"   # as it is: not answered now
    elif not said and tier != "public" and (saved.get("tier") == "public" or saved.get("public")):
        out["public"] = True   # said to be public before, and nobody has said which kind since
    for key in liens.DATE_INPUTS:
        out[key] = _date(body, key, "the date") if key == "waiver_signed_on" else now[key]
    if {"first_furnished_on", "last_furnished_on"} & set(body) and out["first_furnished_on"] and out["last_furnished_on"] and out["last_furnished_on"] < out["first_furnished_on"]:
        raise _gate("The last day of work is before the first.", {"last_furnished_on": "Enter a day on or after the first day of work."} if "last_furnished_on" in body
                    else {"first_furnished_on": "Enter a day on or before the last day of work."})
    keys = {d["key"] for rules in liens.STATE_RULES.values() for d in rules["deadlines"]}
    done_in = body.get("done") if isinstance(body.get("done"), dict) else saved.get("done") or {}
    done = {}
    for key, value in done_in.items():
        if key in keys and value:
            done[key] = _date({key: value}, key, "the date it was done")
    was_loose = _loose_affidavit(state, job_id)
    marked = done.pop(AFFIDAVIT, "")
    out["done"] = done
    skipped_in = body.get("skipped") if isinstance(body.get("skipped"), list) else saved.get("skipped") or []
    out["skipped"] = sorted({k for k in skipped_in if isinstance(k, str) and k in keys})
    # Each waiver has its own affidavit. The job's one mark from before stays only where nobody knows whose it is.
    skip_marked = AFFIDAVIT in out["skipped"]
    out["skipped"] = [k for k in out["skipped"] if k != AFFIDAVIT] + ([AFFIDAVIT] if was_loose["skipped"] else [])
    if was_loose["filed_on"]:
        done[AFFIDAVIT] = was_loose["filed_on"]
    boxed = str(saved.get("waiver_signed_on") or "")
    typed_now = typed_waivers(state, job_id)
    leave = "waiver_signed_on" not in body or _stale_box(boxed, body, out["waiver_signed_on"], bool(typed_now) and any(typed_now[-1].get(k) for k in ("filed", "skipped", "ended")))
    if leave:
        out["waivers"], out["waiver_signed_on"] = [dict(t) for t in typed_now], boxed
    else:
        out["waivers"] = _keep_typed(state, job_id, boxed, body, out["waiver_signed_on"])
        out["waiver_signed_on"] = out["waivers"][-1]["dated_on"] if out["waivers"] and out["waiver_signed_on"] else ""
    change = body["affidavit"] if isinstance(body.get("affidavit"), dict) else None
    if change is None:   # a page open since before sends the job's one mark: taken only where one waiver can be meant
        had = (saved.get("done") or {}).get(AFFIDAVIT, ""), AFFIDAVIT in (saved.get("skipped") or [])
        if marked and marked != had[0] or skip_marked and not had[1]:
            from domain import ga_waiver_clocks
            rows = [c["ref"] for c in ga_waiver_clocks(state, job) if not c["filed_on"] and not c["ref"].startswith("typed:")] + [f"typed:{t['id']}" for t in out["waivers"] if not any(t.get(k) for k in ("filed", "ended"))]
            if len(rows) != 1:
                raise _gate("There is more than one waiver here. Open the page again and mark the one it was for." if rows else "Say which waiver it was for. Open the page again.")
            change = {"waiver": rows[0], **({"filed_on": marked} if marked and marked != had[0] else {"skip": True})}
    bond_in = body.get("bond") if isinstance(body.get("bond"), list) else saved.get("bond") or []
    bond = [b["key"] for b in liens.bond_steps("lower") if b["key"] in bond_in]
    if bond:
        out["bond"] = bond
    # A record after the work was marked done: contract work, or a repair or warranty visit (_furnishing).
    later = {**(saved.get("later_work") or {})}
    record_days = {str(r.get("id") or ""): day for day, r in _record_days(state, job)}
    for rid, kind in (body["later_work"] if isinstance(body.get("later_work"), dict) else {}).items():
        if rid not in record_days:
            raise _gate("That job record isn't on this job.")
        if kind and kind not in LATER_WORK:
            raise _gate("Say whether it was contract work, or a repair or warranty visit.")
        later.pop(rid, None)
        if kind:
            later[rid] = {"as": kind, "day": record_days[rid], "by": actor, "at": _now()}
    if later:
        out["later_work"] = later
    out["updated_at"], out["updated_by"], out["turn"] = _now(), actor, int(saved.get("turn") or 0) + 1   # turn: the page sends the one it was showing (seen)
    import prompt_pay
    from domain import job_state, stop_waivers
    gone = stop_waivers(state, job, body.get("waivers_stop_ok") is True, "the job is no longer in Georgia") if (code or job_state(job)) != "GA" else ""
    late_before = prompt_pay.late_now(state, job, today)   # who owns it is a prompt pay answer too
    if change:
        _set_affidavit(state, job, out, change, actor, today)
    section(state)["liens"][job_id] = out
    if "tier" in body and tier != "public":
        jobowner.keep(job, hired=tier)
    if "owner" in body:
        jobowner.keep(job, owner=said)
    prompt_pay.mark_newly_late(state, job, late_before, today)
    _audit(state, job_id, "lien_dates_update", f"{actor} updated the lien dates.{gone}", actor)
    return out


def _tier(state: dict[str, Any], job: dict[str, Any]) -> tuple[str, str]:
    """(who hired the company, where it came from: "saved" or "client")."""
    said, _ = jobowner.saved_hired(state, job)
    if said:
        return said, "saved"
    from domain import client_type_of
    payer = next((p for p in state.get("payers", []) if p["id"] == job.get("payer_id")), {})
    return liens.TIER_FROM_CLIENT.get(client_type_of(payer), "owner"), "client"


def _record_days(state: dict[str, Any], job: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(day, record) for the job's records, first to last. The day each is for where the crew is: a US
    evening's record has a UTC time on the next day, which would put the lien deadlines a day late. One
    saved before its day was kept counts from the earliest day it could have been, not record_day's UTC day."""
    from domain import earliest_day, record_day
    days = [(str(r.get("day") or earliest_day(r.get("at")) or record_day(r))[:10], r) for r in state.get("daily_records", [])
            if isinstance(r, dict) and r.get("job_id") == job["id"]]
    return sorted((d for d in days if liens._day(d[0])), key=lambda d: d[0])


def _done_day(job: dict[str, Any]) -> str:
    """The person's own day the work was marked done; before that was kept, the earliest day it could
    have been (8:30 pm in Atlanta is the next day in UTC): never a deadline a day late. "" while it goes on."""
    from domain import earliest_day
    if job.get("work_status") != "complete" or not liens._day(job.get("completed_at")):
        return ""
    return str(job.get("completed_on") or earliest_day(job["completed_at"]) or job["completed_at"])[:10]


LATER_WORK = {"contract", "repair"}   # work under the contract, or a repair or warranty visit


def _furnishing(state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """The first and last days of work from the job's records: {first, last, last_from, later, before}.
    The last is the latest record's day, else the day the work was marked done. A record after that day
    doesn't move it by itself (Dec 24): whether a later visit counts depends on what it was for, so it is
    in `later` with what the person said (as: "contract", "repair" or ""), and only contract work moves
    the date. before: the last day without those, when one moved it."""
    from domain import job_started_on
    days, done = _record_days(state, job), _done_day(job)
    first = job_started_on(state, job) or (days[0][0] if days else "")
    work = [d for d, _ in days if not done or d <= done]
    last, last_from = (work[-1], "job_record") if work else (done, "work_done") if done else ("", "")
    said = ((state.get("compliance") or {}).get("liens", {}).get(job["id"]) or {}).get("later_work") or {}
    later = []
    for day, r in days if done else []:
        if day > done:
            answer = said.get(str(r.get("id") or "")) or {}
            later.append({"id": str(r.get("id") or ""), "day": day, "text": " ".join(str(r.get("notes") or "").split())[:120],
                          "as": answer.get("as", "") if answer.get("day") == day else "", "by": answer.get("by", "")})
    moved = [r["day"] for r in later if r["as"] == "contract"]
    return {"first": first, "last": max(moved) if moved else last, "last_from": "job_record" if moved else last_from, "later": later, "before": last if moved else ""}


def job_liens(state: dict[str, Any], job: dict[str, Any], today: date) -> dict[str, Any]:
    """One job's lien picture: its inputs (saved, else worked out), the state's rules and each
    deadline, and the Georgia waivers Duracash sent that are still on their 90 days."""
    from domain import job_money, job_state
    saved = (state.get("compliance") or {}).get("liens", {}).get(job["id"]) or {}
    code = saved.get("state") or job_state(job)
    rules = liens.rules_for(code)
    tier, tier_from = _tier(state, job)
    who = jobowner.owner(state, job)
    saved = {**saved, "tier": tier if tier_from == "saved" else "", "owner": who["owner"] if who["from"] == "saved" else ""}   # as the form shows them
    work = _furnishing(state, job)
    first, last, last_from = work["first"], work["last"], work["last_from"]
    inputs = {**{k: saved.get(k, "") for k in liens.DATE_INPUTS}, "tier": tier, "public": who["public"], "done": saved.get("done") or {}, "skipped": saved.get("skipped") or []}
    inputs["first_furnished_on"] = saved.get("first_furnished_on") or first
    inputs["last_furnished_on"] = saved.get("last_furnished_on") or last
    m = job_money(job)
    owed = (m["outstanding_cents"] + m["retainage_open_cents"] + m["unbilled_completed_cents"]) > 0
    out = {"job_id": job["id"], "closed": bool(job.get("closed")), "job": job.get("name", ""), "payer_id": job.get("payer_id", ""), "state": code, "state_name": rules["name"] if rules else "",
           "supported": bool(rules), "statute": rules["statute"] if rules else "", "counting": rules["counting"] if rules else "",
           "tier": tier, "tier_from": tier_from, "owner": who["owner"], "public": who["public"], "ask_owner": bool(rules) and not who["owner"],
           "bond": liens.bond_steps(tier, saved.get("bond")) if rules and who["public"] else [], "bond_note": liens.BOND_NOTE + (" " + liens.BOND_PRIME if tier == "owner" else ""),
           "saved": saved, "inputs": inputs,
           "first_from": "saved" if saved.get("first_furnished_on") else ("job" if first else ""),
           "last_from": "saved" if saved.get("last_furnished_on") else last_from,
           "owed": owed, "work_done": job.get("work_status") == "complete", "deadlines": [], "waiver_clocks": [], "typed_ended": [],
           "later_records": [] if saved.get("last_furnished_on") else work["later"], "earlier_lien": None,
           "waiver_note": rules.get("waiver_note", "") if rules else ""}
    if not rules:
        return out
    affidavit = next((d for d in rules["deadlines"] if d["key"] == AFFIDAVIT), None)
    others = {**rules, "deadlines": [d for d in rules["deadlines"] if d is not affidavit]}
    remind, done_with = remind_days(state)[0], {"owed": owed, "work_done": out["work_done"]}
    out["deadlines"] = liens.deadlines(others, inputs, today, remind, **done_with)
    if affidavit:
        out["deadlines"] += _affidavit_rows(state, job, rules, affidavit, inputs, today, remind, out)
    claim = next((d for d in rules["deadlines"] if d["key"] == "lien_claim"), None)
    if claim and work["before"] and not saved.get("last_furnished_on") and not who["public"]:
        # A later visit moved it: the date before that one is the safer to file by, so it stays on the page.
        out["earlier_lien"] = {"last_on": work["before"], "file_by": liens.count(liens._day(work["before"]), claim, rules.get("holidays", "us_federal"))["file_by"].isoformat()}
    return out


def _affidavit_rows(state: dict[str, Any], job: dict[str, Any], rules: dict[str, Any], rule: dict[str, Any], inputs: dict[str, Any], today: date, remind: int,
                    out: dict[str, Any]) -> list[dict[str, Any]]:
    """A row for each waiver out (domain/gawaivers.py), each with its own Done, Undo and Not doing (waiver: its
    ref), soonest first; the plain "not needed" row when there is none. Fills out["waiver_clocks"]
    (those with no affidavit yet) and out["typed_ended"]."""
    from domain import date_words, ga_waiver_clocks
    alone = {**rules, "deadlines": [rule]}
    clocks, rows = ga_waiver_clocks(state, job), []
    for c in sorted(clocks, key=lambda c: c["sent_on"]):
        words = liens.affidavit_day_words(c["sent_on"], today)
        row = liens.deadlines(alone, {**inputs, "waiver_signed_on": c["sent_on"].isoformat(), "done": {AFFIDAVIT: c["filed_on"]} if c["filed_on"] else {},
                                      "skipped": [AFFIDAVIT] if c["skipped"] else []}, today, remind)[0]
        about = f"{c['what']}: waiver {c['went']} {liens.day_name(c['sent_on'])}"
        row.update(waiver=c["ref"], about=about, typed=c["ref"].startswith("typed:"), **{"from": f"waiver {c['went']}"})
        notes = [words] if row["status"] not in {"done", "skipped"} else []
        if c["filed_on"] > c["takes_effect"].isoformat():
            notes.append("Filed after day 90: the waiver may already be in effect. Ask a Georgia attorney.")
        if c["old"]:
            notes.append("Duracash used to keep one answer for the job, and took it as this waiver's. If it was for another one, change it here and mark that one.")
        row["note"] = " ".join([*notes, date_words(c).strip()]).strip()
        rows.append(row)
        if not c["filed_on"]:
            out["waiver_clocks"].append({**{k: c[k] for k in ("ref", "what", "went", "date_known", "pulled_back", "skipped")}, "words": words,
                                         **{k: c[k].isoformat() for k in ("sent_on", "takes_effect", "file_by")}})
    loose = _loose_affidavit(state, job["id"])
    if loose["filed_on"] or loose["skipped"]:
        row = liens.deadlines(alone, {**inputs, "waiver_signed_on": ""}, today, remind)[0]
        row.update(status="done" if loose["filed_on"] else "skipped", done_on=loose["filed_on"], waiver="before", about="Which waiver isn't known",
                   note="Marked when Duracash kept one mark for the whole job. Mark the waiver it was for, then tap Undo here.")
        rows.append(row)
    out["typed_ended"] = [{"waiver": f"typed:{t['id']}", "dated_on": t["dated_on"], "by": t["ended"].get("by", "")} for t in typed_waivers(state, job["id"]) if t.get("ended")]
    return rows or liens.deadlines(alone, {**inputs, "waiver_signed_on": "", "done": {}, "skipped": []}, today, remind)


def _finished_with_a_waiver_out(state: dict[str, Any]) -> list[dict[str, Any]]:
    from domain import ga_waiver_clocks
    return [j for j in state.get("jobs", []) if j.get("closed") and any(not c["filed_on"] for c in ga_waiver_clocks(state, j))]


# ---------- the page ----------

def view(state: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """GET /api/compliance: every document with its status, every requirement with whether it is
    met, the lien picture of each open job, and the pay app warnings by job."""
    today = today or datetime.now(timezone.utc).date()
    c = state.get("compliance") or {}
    days = remind_days(state)
    replaced = _replaced(c.get("docs") or [])
    docs = []
    for d in c.get("docs") or []:
        exp = liens._day(d.get("expires_on"))
        docs.append({**d, "type_label": DOC_TYPES.get(d.get("type"), DOC_TYPES["other"])["label"],
                     "status": "replaced" if d["id"] in replaced else doc_status(d, today, days[0]),
                     "days_left": (exp - today).days if exp else None, "sensitive": d.get("type") in SENSITIVE_TYPES,
                     "payer": _payer_name(state, d["payer_id"]) if d.get("payer_id") else ""})
    reqs = []
    for r in c.get("requirements") or []:
        status, doc = requirement_status(state, r, today)
        reqs.append({**r, "type_label": DOC_TYPES[r["type"]]["label"], "status": status, "doc_id": doc["id"] if doc else "",
                     "payer": _payer_name(state, r["payer_id"])})
    open_jobs = [j for j in state.get("jobs", []) if not j.get("closed")]
    return {"types": [{"key": k, "label": v["label"], "sensitive": v["sensitive"], "expires": v["expires"], "no_number": bool(v.get("no_number"))} for k, v in DOC_TYPES.items()],
            "tiers": [[k, v] for k, v in liens.TIERS.items()], "owners": [[k, v] for k, v in jobowner.OWNERS.items()], "states": sorted(liens.STATE_RULES), "remind_days": days,
            "docs": docs, "requirements": reqs, "jobs": [job_liens(state, j, today) for j in [*open_jobs, *_finished_with_a_waiver_out(state)]],
            "warnings": {j["id"]: w for j in open_jobs for w in [payapp_warnings(state, j, today)] if w},
            "not_legal_advice": liens.NOT_LEGAL_ADVICE, "today": today.isoformat()}


def set_remind_days(state: dict[str, Any], body: dict[str, Any], actor: str) -> list[int]:
    raw = body.get("remind_days")
    if not isinstance(raw, list) or not raw or len(raw) > 5:
        raise _gate("Enter one to five numbers of days.", {"remind_days": "Enter one to five numbers of days, like 30, 14, 3."})
    days = set()
    for v in raw:
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit())):
            raise _gate("Enter whole numbers of days.", {"remind_days": "Enter whole numbers of days, like 30, 14, 3."})
        n = int(v)
        if not 1 <= n <= MAX_REMIND_DAYS:
            raise _gate(f"Enter days from 1 to {MAX_REMIND_DAYS}.", {"remind_days": f"Enter days from 1 to {MAX_REMIND_DAYS}."})
        days.add(n)
    section(state)["remind_days"] = sorted(days, reverse=True)
    _audit(state, "", "compliance_settings", f"{actor} set compliance reminders to {', '.join(map(str, sorted(days, reverse=True)))} days before.", actor)
    return section(state)["remind_days"]


# ---------- reminders (reminders.py, kind "compliance") ----------

PATH = "/jobs/compliance"


def reminder_items(state: dict[str, Any], today: date, jobs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What is worth a reminder today: {kind, key, job_id, job, text, path, assignee_id}. A
    key changes at each reminder day, so 30, 14 and 3 days before each come round once more."""
    c = state.get("compliance") or {}
    days = remind_days(state)
    replaced = _replaced(c.get("docs") or [])
    out = []

    def item(key: str, text: str, job: dict[str, Any] | None = None) -> None:
        out.append({"kind": "compliance", "key": f"compliance:{key}", "job_id": job["id"] if job else "", "job": job.get("name", "") if job else "Company documents",
                    "text": text, "path": PATH, "assignee_id": (job or {}).get("assignee_id") or ""})

    for d in c.get("docs") or []:
        exp = liens._day(d.get("expires_on"))
        if d["id"] not in replaced and doc_status(d, today, 0) == "needs_check" and not (d.get("job_id") and d["job_id"] not in jobs):
            item(f"doc:{d['id']}:check", "The DBE certification needs checking: every DBE firm is being rechecked (49 CFR 26.111). Confirm it with the certifier.")
        if not exp or d["id"] in replaced or not DOC_TYPES.get(d.get("type"), {}).get("expires", True):
            continue
        # A document filed for one job goes quiet with it: closed or deleted, nobody renews its bond.
        if d.get("job_id") and d["job_id"] not in jobs:
            continue
        left = (exp - today).days
        what = doc_words(state, d)
        what = what[0].upper() + what[1:]
        if left < 0:
            item(f"doc:{d['id']}:expired", f"{what} expired {exp:%b} {exp.day}. Upload the new one.")
        else:
            step = min((n for n in days if left <= n), default=None)
            if step is not None:
                item(f"doc:{d['id']}:{step}", f"{what} expires {exp:%b} {exp.day} ({left} day{'' if left == 1 else 's'}). Ask for the renewal.")
    open_payers = {j.get("payer_id") for j in jobs.values()}
    for r in c.get("requirements") or []:
        if r["payer_id"] not in open_payers or (r.get("job_id") and r["job_id"] not in jobs):
            continue
        status, _ = requirement_status(state, r, today)
        if status not in {"met", "needs_check"}:   # one to check has its own reminder above
            job = jobs.get(r.get("job_id")) if r.get("job_id") else None
            named = " naming them as additional insured" if r.get("additional_insured") else ""
            item(f"req:{r['id']}:{status}", f"{_payer_name(state, r['payer_id'])} needs a {DOC_TYPES[r['type']]['label']}{named}; "
                 f"{'the one on file has expired' if status == 'expired' else 'none is on file'}.", job)
    finished = _finished_with_a_waiver_out(state)   # only their waivers are reminded of
    for job in [*jobs.values(), *finished]:
        picture = job_liens(state, job, today)
        for row in picture["deadlines"]:
            if job in finished and not row.get("typed"):
                continue
            if row["key"] == AFFIDAVIT and not row.get("typed"):
                continue   # the To Do and the daily email carry a pay app's own waiver (domain/gawaivers.py)
            # An optional step (the preliminary notice) shows on the page but doesn't nag.
            if row["status"] != "due_soon" or row["optional"] or (row["key"] == "lien_claim" and not picture["owed"]):
                continue
            step = min((n for n in days if row["days_left"] <= n), default=days[-1])
            due = liens._day(row["file_by"])
            if row.get("waiver"):   # each typed waiver its own; the first keeps the key it always had
                which = "" if row["waiver"] == "typed:t1" else f":{row['waiver']}"
                start = liens._day(row["from_on"])
                item(f"lien:{job['id']}:{row['key']}{which}:{'last' if due < today else step}",
                     f"{row['label']}, for the waiver dated {start:%b} {start.day}: {liens.affidavit_day_words(start, today)} Not legal advice; confirm with your attorney.", job)
                continue
            if due < today:
                # The counted day fell on a weekend or holiday and the safe day before it has gone:
                # the statute's last day is still ahead, so that is the date to say, once more (its own key).
                last = liens._day(row["last_day"])
                item(f"lien:{job['id']}:{row['key']}:last", f"{row['label']}: the last day to file is {last:%b} {last.day} ({row['cite']}). "
                     "Not legal advice; confirm with your attorney.", job)
                continue
            item(f"lien:{job['id']}:{row['key']}:{step}", f"{row['label']}: file by {due:%b} {due.day} ({row['cite']}). Not legal advice; confirm with your attorney.", job)
    return out
