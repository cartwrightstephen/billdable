"""A save that is sent again does nothing the second time (Dec 23 hunt, item 2).

A phone can lose the answer to a save that went through. The page then sends the same save again
under the same one-time id (static/js/sends.js), and the server answers with what is true now
instead of recording a second payment. What was saved is kept in the company's own state
(state["recent_requests"]), written in the same save as the change itself: the two are there
together or not at all, in both storage modes and after a restart.

Each person's ids are their own list: no one can see, use up or block another's. A refused save
isn't kept, so the corrected one goes through under the same id.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

HEADER = "X-Duracash-Request"
KEY = "recent_requests"          # in the state: {user id: [{id, sum, at, reply}]}, oldest first
KEEP = 30                        # saves kept for each person
KEEP_HOURS = 24
# A job record and a new job are also kept, half typed, on the person's device for 14 days (static/js/typed.js),
# with the id of a save whose answer was lost. Those ids are known for longer than that, and other saves
# don't push them out: the page says "it won't be recorded twice" on the strength of it.
KEEP_TYPED = 1000
KEEP_TYPED_HOURS = 24 * 15
REPLIES = 5                      # of those, the newest that keep all the handler added to its answer
REPLY_CHARS = 8000               # an answer larger than this isn't kept: the save itself still is
WAIT_SECONDS = 20                # how long a repeat waits for the first one, still running
ID_RE = re.compile(r"[A-Za-z0-9-]{8,64}")

STILL_SAVING = "Duracash is still working on your first try. Wait a moment, then save again."
FIRST_SAVED = "Your first try was saved, without any changes you made after it. Check what was saved before you save this one too."
# What a page adds when it sends the same thing again after a question ("Record it anyway?", "It's another payment"): not a change.
ANSWERS = {"over_ok", "looked_at", "separate"}
# Never summed: the sum is kept in the company's state and its backups, and one of a password, made
# this fast, would let anyone holding those guess it past the account's own slow hash (Reset asks for one).
SECRETS = {"password"}
# Nor the day the page was on when it sent: the same record sent again after midnight is a repeat.
PAGE_DAY = {"today"}


def request_id(headers) -> str:
    """The one-time id a save came with, or "" (none, or not one of ours)."""
    given = (headers.get(HEADER) or "").strip()
    return given if ID_RE.fullmatch(given) else ""


def digest(path: str, what) -> str:
    """What was asked, so an id that comes back with something else is told apart from a repeat."""
    if isinstance(what, dict):
        what = {k: v for k, v in what.items() if k not in ANSWERS | SECRETS | PAGE_DAY}
    return hashlib.sha256(json.dumps([path, what], sort_keys=True).encode()).hexdigest()[:32]


def _recent(state: dict, user_id: str) -> list:
    now = datetime.now(timezone.utc)
    since, typed = ((now - timedelta(hours=h)).isoformat(timespec="seconds") for h in (KEEP_HOURS, KEEP_TYPED_HOURS))
    return [e for e in (state.get(KEY) or {}).get(user_id) or [] if e["at"] >= (typed if e.get("typed") else since)]


def find(state: dict, user_id: str, rid: str) -> dict | None:
    """This person's save with this id, if it went through."""
    return next((e for e in _recent(state, user_id) if e["id"] == rid), None)


def keep(state: dict, user_id: str, rid: str, summed: str, reply: dict | None = None, typed: bool = False) -> None:
    """Keep that this save went through, in the state about to be saved. reply: what the handler
    added to its answer, given again to a repeat. typed: a form the device keeps half typed."""
    entry = {"id": rid, "sum": summed, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **({"typed": True} if typed else {})}
    if reply:
        if len(json.dumps(reply)) <= REPLY_CHARS:
            entry["reply"] = reply
        else:
            entry["reply_left_out"] = True
    everyone = {uid: kept for uid in (state.get(KEY) or {}) if (kept := _recent(state, uid))}
    mine = [e for e in everyone.get(user_id) or [] if e["id"] != rid] + [entry]   # one that ran again (a failed email) is there once
    stay = {id(e) for kind, most in ((False, KEEP), (True, KEEP_TYPED)) for e in [e for e in mine if bool(e.get("typed")) is kind][-most:]}
    mine = [e for e in mine if id(e) in stay]
    for old in mine[:-REPLIES]:
        if said := old.pop("reply", None):
            old["reply_left_out"] = True
            # What the page goes on with, however late: the job it made, and the records an upload made (without them the
            # file is on the job and never on the job record it was picked for).
            if stays := {k: said[k] for k in (("job_id",) if old.get("typed") else ()) + ("uploaded_record_ids",) if said.get(k)}:
                old["reply"] = stays
    everyone[user_id] = mine
    state[KEY] = everyone


class Running:
    """The saves being worked on now, so a repeat that arrives before the first has finished waits
    for it rather than running beside it."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._keys: set = set()

    @contextmanager
    def one(self, key: tuple, wait: float | None = None):
        """Yields True once this is the only one with this key, or False when the first is still
        running after the wait."""
        with self._changed:
            mine = self._changed.wait_for(lambda: key not in self._keys, WAIT_SECONDS if wait is None else wait)
            if mine:
                self._keys.add(key)
        try:
            yield mine
        finally:
            if mine:
                with self._changed:
                    self._keys.discard(key)
                    self._changed.notify_all()
