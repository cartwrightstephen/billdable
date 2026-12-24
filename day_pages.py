"""A photo of a diary page, on its way into New job record ("Read a photo of the page").

The photo is stored when it is picked (POST /api/import/file?day_page=1: the same limits as every
upload) and waits on state["day_pages"] for the person who sent it: it is not one of the company's
files yet, so no page, list, download or export has it. The background reader (ocr.py) reads it
ahead of files nobody is waiting for; GET /api/day-pages/<file id> tells that one person, in that
one company, how far it is and then the text (domain/page_words.py tidies it). Saving the job
record files the photo (file_pages): a diary page, or a delivery ticket. One taken off the form is
deleted at once (POST /api/day-pages/<file id>/remove), and one left behind after HOLD_HOURS by the
next page anyone sends or by the hourly loop (run). While it waits it counts towards the company's
storage, as every file on the disk does.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import auth
import contract_import
import importer
import ocr
from domain import page_words

HOLD_HOURS = 24      # not the 15 days a file uploaded for a job record waits (domain.daily): that one is on the job already
MAX_WAITING = 10     # pages one person can have waiting; the oldest goes when another comes
READS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
KINDS = {"diary": "Diary page", "delivery": "Delivery ticket"}
WRONG_TYPE = "That file type can't be read. Use a JPEG, PNG or WebP photo, or a PDF."
HEIC = "HEIC photos can't be read. Take the photo here with the camera, or save it as a JPEG first."
OFF = "Photos can't be read right now. Say or type the day instead."
GONE = "That page isn't here any more. Add the photo again."


def available(company_id: str) -> bool:
    """Whether the page offers the button: the reader is on, and this isn't the demo (never read)."""
    return ocr.status() == "ready" and company_id != auth.DEMO_COMPANY_ID


def refusal(ext: str) -> str:
    """Why a file of this type can't be read, or ""."""
    return "" if ext in READS else HEIC if ext in (".heic", ".heif") else WRONG_TYPE


# ---------- waiting for its job record ----------

def _waiting(state: dict[str, Any]) -> list[dict[str, Any]]:
    return state.get("day_pages") or []


def _stale(entry: dict[str, Any], now: str) -> bool:
    return str(entry.get("at") or "") < (datetime.fromisoformat(now) - timedelta(hours=HOLD_HOURS)).isoformat(timespec="seconds")


def sweep(state: dict[str, Any], now: str) -> list[dict[str, Any]]:
    """Take off the pages nobody saved in time. Returns their files, to delete once this is saved."""
    old = [e for e in _waiting(state) if _stale(e, now)]
    if old:
        state["day_pages"] = [e for e in _waiting(state) if e not in old]
    return [e["file"] for e in old]


def hold(state: dict[str, Any], meta: dict[str, Any], user_id: str) -> list[dict[str, Any]]:
    """Keep a stored photo for this person's job record. Returns the files to delete after the save."""
    from domain import utcnow
    now = utcnow()
    dropped = sweep(state, now)
    mine = [e for e in _waiting(state) if e["user_id"] == user_id]
    over = mine[:max(0, len(mine) - MAX_WAITING + 1)]
    state["day_pages"] = [e for e in _waiting(state) if e not in over] + [{"user_id": user_id, "at": now, "file": meta}]
    return dropped + [e["file"] for e in over]


def held(state: dict[str, Any], file_id: str, user_id: str) -> dict[str, Any] | None:
    """The file of a page this person has waiting; None for anyone else's, or one that is gone."""
    from domain import utcnow
    now = utcnow()
    return next((e["file"] for e in _waiting(state) if e["file"]["id"] == file_id and e["user_id"] == user_id and not _stale(e, now)), None)


def remove(state: dict[str, Any], file_id: str, user_id: str) -> list[dict[str, Any]]:
    """Taken off the form. Returns the file to delete; none when it isn't this person's, or is gone."""
    mine = [e for e in _waiting(state) if e["file"]["id"] == file_id and e["user_id"] == user_id]
    if mine:
        state["day_pages"] = [e for e in _waiting(state) if e not in mine]
    return [e["file"] for e in mine]


def discard(company_id: str, metas: list[dict[str, Any]]) -> None:
    """Delete the files, the text read from them, and their place in the reader's queue."""
    importer.discard(company_id, metas)
    for meta in metas:
        ocr.forget_file(company_id, meta["id"])


def look(company_id: str, meta: dict[str, Any]) -> dict[str, Any]:
    """How far the reading is: {state: waiting (with ahead, the files before it), reading, read (with
    text, fixes, cut and poor, as page_words.tidy has them) or unread (with why)}."""
    seen = ocr.look(company_id, meta["id"])
    if not seen and meta["ext"] == ".pdf":
        # A PDF with text of its own never waits for the reader: its text is taken as it is.
        try:
            text = contract_import.pdf_text(importer.file_path(company_id, meta).read_bytes())
        except Exception:
            text = ""
        seen = {"state": "read", "text": text}
    if not seen or (seen["state"] in ("waiting", "reading") and ocr.status() != "ready"):
        return {"state": "unread", "why": OFF}
    if seen["state"] == "waiting":
        return {"state": "waiting", "ahead": seen["ahead"]}
    if seen["state"] == "read":
        page = page_words.tidy(seen["text"])
        return {"state": "read", **page} if page["text"] else {"state": "unread", "why": "No words were found on it."}
    if seen["state"] == "unread":
        # "The picture couldn't be read." adds nothing to what the page says already.
        return {"state": "unread", "why": "" if seen["reason"].endswith("couldn't be read.") else seen["reason"] or "The file couldn't be opened."}
    return {"state": "reading"}


# ---------- filed with its job record ----------

def file_pages(state: dict[str, Any], job_id: str, body: dict[str, Any], user_id: str, actor: str) -> int:
    """Turn the pages a New job record names (body["pages"]: [{file_id, as, row}]) into records of the
    job held for that save, on the form's own rows: a diary page under Other documents, a delivery
    ticket on the delivery row it was read into. The save then files them as any file on the form.
    Sent again after an answer that was lost, a page already filed is named as it was. Returns how
    many are gone (left longer than HOLD_HOURS): the rest of the record is saved all the same."""
    from domain import _open_job, add_job_record, hold_for_job_record
    pages = body.pop("pages", None)
    if not isinstance(pages, list) or not pages:
        return 0
    job = _open_job(state, job_id)
    entries = body["entries"] = [dict(e) for e in body.get("entries") or [] if isinstance(e, dict)]
    gone, seen = 0, set()
    for page in pages[:MAX_WAITING]:
        page = page if isinstance(page, dict) else {}
        if str(page.get("file_id") or "") in seen:   # named twice, it is still one photo on one row
            continue
        seen.add(str(page.get("file_id") or ""))
        file_id, kind = str(page.get("file_id") or ""), "delivery" if page.get("as") == "delivery" else "diary"
        meta = held(state, file_id, user_id)
        if meta:
            remove(state, file_id, user_id)
            importer.register_file(state, meta)
            add_job_record(state, job_id, KINDS[kind], "ticket" if kind == "delivery" else "note", "", actor)
            record = job["records"][-1]
            record["file_ids"] = [meta["id"]]
            hold_for_job_record(state, job_id, [record["id"]], actor)
        else:
            record = next((r for r in job.get("records", []) if file_id and file_id in (r.get("file_ids") or [])), None)
            if not record:
                gone += 1
                continue
        if kind == "diary":
            entries.append({"section": "other", "row": 90 + len(entries), "kind": "note", "label": KINDS["diary"], "attachments": [record["id"]]})
            continue
        row = page.get("row") if type(page.get("row")) is int else 0
        entry = next((e for e in entries if e.get("section") == "delivery" and e.get("row", 0) == row), None)
        if entry is None:
            entry = {"section": "delivery", "row": row}
            entries.append(entry)
        attached = entry.get("attachments")
        entry["attachments"] = [*(attached if isinstance(attached, list) else []), record["id"]]
    return gone


def run(site: Any, now: datetime | None = None) -> list[str]:
    """From the hourly loop (monthly.run_once): the pages nobody saved go, in every company."""
    from domain import utcnow
    at = now.isoformat(timespec="seconds") if now else utcnow()
    lines, failed, deleted = [], [], site.deleted()
    for company_id in site.company_ids():
        if company_id in deleted:
            continue
        try:
            state = site.read(company_id)
            if not state or not any(_stale(e, at) for e in _waiting(state)):
                continue
            dropped = site.mutate(company_id, lambda st: sweep(st, at))
        except Exception as exc:   # one company that can't be read or saved doesn't keep the others' photos
            failed.append(f"{company_id} ({exc.__class__.__name__})")
            continue
        discard(company_id, dropped)
        lines.append(f"{company_id}: {len(dropped)} photos of a page left without a job record, deleted")
    if failed:
        raise RuntimeError("photos left without a job record not cleared for " + ", ".join(failed[:5]))
    return lines
