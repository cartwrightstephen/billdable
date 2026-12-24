"""Daily logs and time sheets from another field app (HeavyJob, Raken, ClockShark, Jobber and any
other that exports a spreadsheet), read into job records.

The founders, Nov 26: "add a space that we can import it into, like HeavyJob, Jobber ... we're not
trying to compete with them, we're trying to sit on top of it."

A CSV or Excel file is kept as an upload (importer.store_bytes: the storage cap and hourly upload
limits apply) and waits on state["field_imports"] for the person who sent it. `read` finds its
column names and which column is which: a preset for an app whose columns are documented (PRESETS),
the columns this company used last time for a file with the same names (state["field_import_maps"]),
or a guess to correct on the mapping screen. `preview` groups the rows by job and day into the job
records they would make and changes nothing. `apply` saves each through domain.save_job_record, as
the New job record form does, and marks it with the file it came from. `undo` deletes them again
while nothing they added was billed.

No row is dropped without a word: one that can't be read is listed with why, one whose job isn't
known waits for a pick, and a quantity that fits no line of the schedule of values is kept in the
record's diary entry.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import importer
import qbo_csv
import qty_import
import sov

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2_000            # as the Excel reader (qbo_csv.MAX_ROWS)
MAX_TEXT = 5_000_000
MAX_COLS = 80
MAX_CELL = 5_010            # past NOTES_MAX, so a longer note is seen to be cut, and said so
MAX_NAME = 200              # a job, person, code or unit cell
MAX_LINES_IN_CELL = 60      # a quote left open can't swallow the rest of the file
MAX_JOBS = 200              # different jobs named in one file
MAX_RECORDS = 300           # job records one file makes
MAX_MAPS = 20               # column choices kept per company
MAX_HISTORY = 100           # imports listed per company
WAIT_DAYS = 7               # a file never imported is deleted when the next one comes
NOTES_MAX = 5_000           # a diary entry, as the form takes
CREW_PER_SHEET = 50         # rows on one time sheet (domain/daily.py _LIST_MAX)
LONG_DAY = 16_000           # thousandths of an hour: a person's day past this is said (a clock with no AM or PM reads long)
SKIP = "skip"               # a job pick: leave these rows out

# What a column can be, in the order the mapping screen asks.
FIELDS: dict[str, str] = {
    "date": "Date",
    "person": "Person", "first_name": "First name", "last_name": "Last name", "email": "Email",
    "hours": "Hours", "ot_hours": "Overtime hours", "dt_hours": "Double time hours",
    "start": "Start time", "end": "End time", "break": "Break, in minutes",
    "job": "Job name", "job_no": "Job number", "address": "Job address",
    "item": "Cost code or item number", "description": "Cost code description or task",
    "quantity": "Quantity", "unit": "Unit",
    "notes": "Notes", "weather": "Weather", "deliveries": "Deliveries",
    "workers": "Number of workers", "time_off": "Time off",
}

# The apps whose columns are published (docs/setup-integrations.md has the sources). `needs`: the
# column names that tell the file apart; `columns`: field -> names, the first one the file has.
PRESETS: dict[str, dict[str, Any]] = {
    "raken": {
        "name": "Raken: Time card by worker",
        "needs": ("last name", "first name", "date", "project name", "cost code #", "hours"),
        "columns": {"date": ("date",), "first_name": ("first name",), "last_name": ("last name",), "hours": ("hours",),
                    "job": ("project name",), "job_no": ("job #",), "item": ("cost code #",),
                    "description": ("cost code description",), "notes": ("payroll notes",)},
    },
    "clockshark": {
        "name": "ClockShark: CSV Export",
        "needs": ("employee first name", "employee last name", "customer job", "start time", "total paid minutes"),
        "columns": {"date": ("start time",), "first_name": ("employee first name",), "last_name": ("employee last name",),
                    "email": ("employee email",), "hours": ("total paid minutes",), "job": ("customer job",), "job_no": ("job number",),
                    "item": ("task code",), "description": ("task",), "notes": ("timesheet notes",), "time_off": ("time off minutes",)},
        "minutes": True,
    },
    "heavyjob_hours": {
        "name": "HeavyJob: Employee Detail (hours)",
        "needs": ("date", "cost code", "regular hours", "all hours"),
        "columns": {"date": ("date",), "person": ("employee code name", "employee name", "employee code"), "hours": ("all hours",),
                    "job": ("job code description", "job description"), "job_no": ("job code",), "item": ("cost code",),
                    "description": ("cost code description",), "notes": ("notes", "external notes")},
    },
    "heavyjob_quantities": {
        "name": "HeavyJob: Cost Code Detail (quantities)",
        "needs": ("job code", "cost code", "date", "actual quantity", "unit"),
        "columns": {"date": ("date",), "job_no": ("job code",), "job": ("job description",), "item": ("cost code",),
                    "description": ("cost code description", "description"), "quantity": ("actual quantity",), "unit": ("unit",)},
    },
    "jobber_visits": {
        "name": "Jobber: Visits report",
        "needs": ("job #", "date", "visit title", "assigned to"),
        "columns": {"date": ("date",), "person": ("assigned to",), "hours": ("time tracked",), "job_no": ("job #",),
                    "address": ("service street",), "notes": ("visit title",)},
        "many_people": True,
    },
}

# For any other file: the names a column usually goes by, best first. Only a starting point: the
# mapping screen shows every choice before anything is read.
GUESSES: dict[str, tuple[str, ...]] = {
    "date": ("date", "work date", "log date", "local date", "entry date", "time card date", "timecard date", "report date", "visit date", "start date"),
    "first_name": ("first name", "employee first name", "fname"),
    "last_name": ("last name", "employee last name", "lname"),
    "person": ("employee", "employee name", "worker", "worker name", "crew member", "team member", "full name", "user", "name", "member",
               "employee code name", "company", "vendor", "assigned to"),
    "email": ("email", "employee email", "email address"),
    "hours": ("all hours", "hours", "total hours", "hours worked", "duration", "time tracked", "regular hours", "reg hours", "regular"),
    "ot_hours": ("ot hours", "overtime hours", "overtime"),
    "dt_hours": ("2nd ot hours", "double time hours", "double time", "dt hours"),
    "start": ("start time", "start", "clock in", "time in", "local start time"),
    "end": ("end time", "end", "clock out", "time out", "local end time"),
    "break": ("total break minutes", "break minutes"),
    "job": ("job name", "project name", "project", "job", "customer job", "job customer", "jobcode", "jobcode 1", "jobsite", "site"),
    "job_no": ("job #", "job number", "job no", "job code", "project number", "project #", "job id"),
    "address": ("address", "job address", "service street", "site address", "location address"),
    "item": ("cost code", "cost code #", "cost code number", "item", "item #", "item number", "task code", "phase", "code"),
    "description": ("cost code description", "description", "task", "activity", "work performed", "service item"),
    "quantity": ("actual quantity", "quantity", "qty", "quantity installed", "installed quantity", "units installed"),
    "unit": ("unit", "uom", "unit of measure", "units"),
    "notes": ("notes", "note", "comments", "comment", "diary", "daily log", "work log", "timesheet notes", "payroll notes"),
    "weather": ("weather", "conditions", "weather conditions"),
    "deliveries": ("deliveries", "delivery", "materials delivered"),
    "workers": ("workers", "number of workers", "# workers", "num workers", "headcount", "crew count"),
    "time_off": ("time off", "time off minutes", "pto", "pto hours"),
}
_KNOWN = {n for names in GUESSES.values() for n in names} | {n for p in PRESETS.values() for names in p["columns"].values() for n in names}

WEATHER_WORDS = (("Rain", r"rain|shower|storm|drizzle"), ("Snow", r"snow|sleet|\bice\b|icy"), ("Wind", r"wind|gust"),
                 ("Heat", r"\bheat\b|\bhot\b"), ("Cold", r"cold|freez"), ("Cloudy", r"cloud|overcast"), ("Clear", r"clear|sun|fair"))


def _refused(message: str, **kw: Any) -> Exception:
    from domain import GateError
    return GateError(message, **kw)


def _head(cell: str) -> str:
    """A column name to compare: "Customer : Job" is "customer job", "Job #" keeps its #."""
    return " ".join(re.sub(r"[^a-z0-9#]+", " ", str(cell or "").lower()).split())


def _norm(text: Any) -> str:
    """Text to compare, in any case, punctuation and accents: "José" and "Jose" are the same."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", plain.casefold()).split())


def _parts(text: Any) -> set[str]:
    """What a diary entry says, line by line and item by item ("Hours: a; b"), to tell whether a note is in it already."""
    out = set()
    for line in re.split(r"[\n;]", str(text or "")):
        out |= {_norm(line), _norm(line.split(": ", 1)[-1])}
    return out - {""}


def _said(text: str, words: set[str]) -> bool:
    return all(_norm(p) in words or _cut_key(_norm(p)) in words for p in re.split(r"[\n;]", text) if _norm(p))


def _cut_key(part: str) -> str:
    """What stands for a part of the file's words that a diary entry had no room for ("#" is in no word _norm gives)."""
    return "#" + hashlib.sha256(part.encode()).hexdigest()[:16]


def _cut_keys(texts: list[str], kept: str) -> list[str]:
    """The parts of these words that the text kept of them doesn't hold, each as its key: kept on the
    record (cut_words), so the same file brought in again finds them said (Dec 23 hunt: a day with more
    notes than a diary entry takes was saved again on every import)."""
    held = _parts(kept)
    return sorted({_cut_key(_norm(p)) for t in texts for p in re.split(r"[\n;]", t) if _norm(p) and _norm(p) not in held})


# ---------- the file ----------

def text_of(ext: str, data: bytes, about: dict[str, Any] | None = None) -> str:
    """The file as CSV text: the first sheet an Excel file shows, or the text as written (UTF-8, the UTF-16
    Excel saves as Unicode Text, else Windows-1252)."""
    if ext == ".xlsx":
        book = qbo_csv.read_xlsx(data, digits=3, times=True)
        text = book["text"]
        if about is not None:
            about.update(sheets=book["sheets"], hidden=book["hidden"])
        if not text:
            raise _refused("That Excel file couldn't be read. Save it as CSV and try again.")
        return text
    if ext not in {".csv", ".txt"}:
        raise _refused("Choose a CSV or Excel (.xlsx) file. In the app you export from, pick CSV or Excel.")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
    if "\x00" in text:
        raise _refused("That file isn't a CSV. Export it again as CSV or Excel (.xlsx).")
    if len(text) > MAX_TEXT:
        raise _refused("That file is too large to read. Export a shorter range of dates.")
    return text


def _records(text: str) -> tuple[list[tuple[int, list[str]]], bool]:
    """The rows that hold anything, each with the line it starts on, and whether there were more
    than are read. A quoted cell may run over lines, up to MAX_LINES_IN_CELL."""
    lines = [line + "\n" for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    top = [line for line in lines if line.strip()][:15]
    # The one that takes a line apart into the most column names known here; the commonest otherwise
    # (a note full of commas doesn't make a semicolon file a comma one).
    delimiter = max(",\t;", key=lambda d: (max((sum(1 for c in line.split(d) if _head(c) in _KNOWN) for line in top), default=0), sum(line.count(d) for line in top)))
    out: list[tuple[int, list[str]]] = []
    at = 0
    while at < len(lines):
        if not lines[at].strip():
            at += 1
            continue
        window = lines[at:at + MAX_LINES_IN_CELL]
        used = 1
        if '"' in lines[at]:
            # Strictly first: a quote left open that a later row's quote closes would take that row
            # into this one's cell. Then this line alone, as written.
            row = []
            for source, strict in ((window, True), (window[:1], False)):
                reader = csv.reader(source + ["\n"], delimiter=delimiter, strict=strict)
                try:
                    row = next(reader, [])
                    used = reader.line_num
                except csv.Error:
                    used = len(source) + 1
                if used <= len(source):
                    break
        if '"' not in lines[at] or used > 1 and used > len(source):
            # No quotes, or one never closed: this line alone, so the rows after it are still read.
            row, used = lines[at].rstrip("\n").split(delimiter), 1
        cells = [c.strip()[:MAX_CELL] for c in row[:MAX_COLS]]
        if any(cells):
            if len(out) > MAX_ROWS + 15:
                return out, True
            out.append((at + 1, cells))
        at += max(used, 1)
    return out, False


def read(text: str) -> dict[str, Any]:
    """{columns: the names as written, heads: to compare, rows: [(line number, cells)], more}.
    The names are on the first row, or under a report's title lines: the row of the first 15 with
    the most names known here, else the first row as wide as the widest."""
    records, more = _records(text)
    if not records:
        raise _refused("That file has no rows.")
    top = records[:15]
    known = [sum(1 for c in cells if _head(c) in _KNOWN) for _, cells in top]
    if max(known) >= 2:
        at = known.index(max(known))
    else:
        width = [sum(1 for c in cells if c) for _, cells in top]
        at = width.index(max(width))
    columns = records[at][1]
    rows = records[at + 1:]
    if not rows:
        raise _refused("That file has column names and no rows under them. Pick a range of dates with entries and export it again.")
    return {"columns": columns, "heads": [_head(c) for c in columns], "rows": rows[:MAX_ROWS], "more": more or len(rows) > MAX_ROWS}


def read_file(ext: str, data: bytes) -> dict[str, Any]:
    """`read`, from the file itself; with, of an Excel file, the sheets a person sees (sheets, the one
    read first) and which rows are hidden (hidden, by the line they start on)."""
    about: dict[str, Any] = {"sheets": [], "hidden": set()}
    return {**read(text_of(ext, data, about)), **about}


def _signature(heads: list[str]) -> str:
    return hashlib.sha256(json.dumps(heads).encode()).hexdigest()[:24]


def _named(heads: list[str], columns: dict[str, tuple[str, ...]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for field, names in columns.items():
        for name in names:
            if name in heads and heads.index(name) not in out.values():
                out[field] = heads.index(name)
                break
    return out


def suggest(state: dict[str, Any], sheet: dict[str, Any]) -> dict[str, Any]:
    """Which column is which: {mapping, app (a preset's key), name, saved (the day this company's own
    choice was kept), sure: no need to ask first}."""
    from domain import GateError
    heads = sheet["heads"]
    kept = next((m for m in state.get("field_import_maps") or [] if m["signature"] == _signature(heads)), None)
    if kept:
        return {"mapping": {"day_first": False, **kept["mapping"]}, "app": kept.get("app", ""), "name": kept["name"], "saved": kept["at"][:10], "sure": True}
    for key, preset in PRESETS.items():
        if all(n in heads for n in preset["needs"]):
            mapping: dict[str, Any] = dict(_named(heads, preset["columns"]))
            mapping["minutes"], mapping["day_first"] = bool(preset.get("minutes")), False
            try:
                clean_mapping(mapping, sheet)
                sure = True
            except GateError:   # a column the preset wants was left out of the export: ask
                sure = False
            return {"mapping": mapping, "app": key, "name": preset["name"], "saved": "", "sure": sure}
    guessed = _named(heads, GUESSES)
    if "hours" in guessed and heads[guessed["hours"]] not in ("regular hours", "reg hours", "regular"):
        guessed.pop("ot_hours", None)   # the hours are a total already: overtime on top would count twice
        guessed.pop("dt_hours", None)
    if "workers" in guessed and "hours" in heads:
        guessed["hours"] = heads.index("hours")   # each worker's, not the total beside it
    if "hours" in guessed:
        for f in ("start", "end", "break"):
            guessed.pop(f, None)
    return {"mapping": {**guessed, "minutes": False, "day_first": False}, "app": "", "name": "", "saved": "", "sure": False}


def clean_mapping(raw: Any, sheet: dict[str, Any]) -> dict[str, Any]:
    """The mapping screen's choice, checked: known fields, columns the file has, and enough of them."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    for field in FIELDS:
        value = raw.get(field)
        if value in (None, "", -1, "-1"):
            continue
        try:
            n = int(value)
        except (TypeError, ValueError, OverflowError):
            n = -1
        if isinstance(value, bool) or not 0 <= n < len(sheet["columns"]):
            raise _refused("Pick a column of this file.", fields={field: "Pick a column of this file."})
        out[field] = n
    out["minutes"] = raw.get("minutes") in (True, "1", "minutes")
    out["day_first"] = raw.get("day_first") in (True, "1", "day")
    errors = {}
    if "date" not in out:
        errors["date"] = "Pick the column with the date."
    timed = "hours" in out or ("start" in out and "end" in out)
    who = any(f in out for f in ("person", "first_name", "last_name", "email"))
    if timed and not who and "workers" not in out:
        errors["person"] = "Pick the column with who worked the hours."
    if not timed and not any(f in out for f in ("quantity", "notes", "weather", "deliveries", "workers")):
        errors["hours"] = "Pick the column with the hours, or a quantity or notes column."
    # Hours counted twice: one column picked for two kinds of hours, or overtime on top of a total.
    used = {out["hours"]} if "hours" in out else set()
    for field in ("ot_hours", "dt_hours"):
        if field in out and out[field] in used:
            errors[field] = "This column is picked already. Its hours would count twice."
        elif field in out and "hours" in out and re.search(r"\b(all|total|totals)\b", sheet["heads"][out["hours"]]):
            errors[field] = f"{sheet['columns'][out['hours']][:60]} counts these hours already. Leave this one out."
        used.add(out.get(field, -1))
    if errors:
        raise _refused("Pick the columns below.", fields=errors)
    return out


# ---------- cells ----------

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


_SLASHED = re.compile(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
_ISO = re.compile(r"(?<!\d)\d{4}[-/]\d{1,2}[-/]\d{1,2}(?!\d)")


def date_order(sheet: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    """The file's dates written with slashes (03/11/2026): {day_first: the order chosen, written: whether
    there are any, offer: whether the other order reads some this one can't, message, unsure}. unsure: one
    can only be read the other way and none only this way, so the rest aren't guessed. An ISO date, one with
    its month in words and an Excel date say the same in either order."""
    chosen, written, days, months = bool(mapping.get("day_first")), False, "", ""
    for _, cells in sheet["rows"]:
        text = cells[mapping["date"]][:60] if mapping["date"] < len(cells) else ""
        hit = None if _ISO.match(text) else _SLASHED.search(text)
        if hit:
            written = True
            first, second = int(hit.group(1)), int(hit.group(2))
            if second <= 12 < first <= 31:
                days = days or hit.group(0)
            elif first <= 12 < second <= 31:
                months = months or hit.group(0)
    other, this = (months, days) if chosen else (days, months)
    here, there = ("day first", "month first") if chosen else ("month first", "day first")
    message = ""
    if other and this:
        message = f"Some dates in this file can only be read {there}, like {other}, and some {here}, like {this}. The rows that can't be read {here} are left out."
    elif other:
        message = f"The dates in this file look {there}, like {other}, so 03/11/2026 can't be told from {'November 3' if chosen else 'March 11'}. Those rows are left out."
    return {"day_first": chosen, "written": written, "offer": bool(other), "message": message, "unsure": other if not this else ""}


def _days_named(raw: str) -> int:
    """How many different days a cell names: "11/23/2026 - 11/29/2026" is two."""
    text = raw[:60]
    return len(set(_ISO.findall(text)) or {hit.group(0) for hit in _SLASHED.finditer(text)})


def day_of(raw: str, day_first: bool = False) -> str:
    """The day a cell names, YYYY-MM-DD, or "". US order (month first) for 11/3/2026 unless day_first; a time after
    the day is ignored; a bare number of five digits is an Excel day."""
    text = raw.strip()[:60]
    y = m = d = 0
    if hit := re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", text):
        y, m, d = (int(g) for g in hit.groups())
    elif hit := _SLASHED.search(text):
        m, d, y = (int(g) for g in hit.groups())
        if day_first:
            m, d = d, m
    elif hit := re.search(r"\b([A-Za-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})\b", text):
        m, d, y = _MONTHS.get(hit.group(1)[:3].lower(), 0), int(hit.group(2)), int(hit.group(3))
    elif hit := re.search(r"\b(\d{1,2})[ -]([A-Za-z]{3,9})\.?,?[ -](\d{4})\b", text):
        d, m, y = int(hit.group(1)), _MONTHS.get(hit.group(2)[:3].lower(), 0), int(hit.group(3))
    elif re.fullmatch(r"[3-6]\d{4}(\.\d+)?", text):
        return (date(1899, 12, 30) + timedelta(days=int(float(text)))).isoformat()
    try:
        return date(y + 2000 if 0 < y < 100 else y, m, d).isoformat()
    except ValueError:
        return ""


_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?"   # a comma only between thousands: "7,5" is not 75
_ODD_COMMA = re.compile(r"\d,(?!\d{3}(?!\d))")          # "7,5", "30,50"
_NOTHING = re.compile(r"[-\u2013\u2014]*|n/?a|none|nil", re.I)   # what a sheet puts in an empty number cell


def hours_of(raw: str, minutes: bool = False) -> int | None:
    """Hours in thousandths: "8", "7.75", "7:45", "7h 45m", "8 hrs", "45 min"; a bare number is in
    minutes when the column is. None when it isn't a time."""
    text = raw.strip().lower()[:30]
    if hit := re.fullmatch(r"(\d{1,3}):([0-5]\d)(?::[0-5]\d)?", text):
        value = Decimal(hit.group(1)) + Decimal(hit.group(2)) / 60
    elif hit := re.fullmatch(r"(\d{1,3}) ?h(?:ours?|rs?)?,? ?(\d{1,2}) ?m(?:in(?:ute)?s?)?", text):
        value = Decimal(hit.group(1)) + Decimal(hit.group(2)) / 60
    else:
        hit = re.fullmatch(rf"({_NUMBER}) ?(?:(h(?:ours?|rs?)?)|(m(?:in(?:ute)?s?)?))?", text)
        try:
            value = Decimal(hit.group(1).replace(",", "") if hit else "")
        except InvalidOperation:
            return None
        if abs(value) > 1_000_000:
            return None
        if hit.group(3) or minutes and not hit.group(2):
            value /= 60
    return int((value * 1000).to_integral_value())


def _clock(raw: str) -> int | None:
    """The minute of the day in "7:00 AM", "07:00" or "2026-11-03 15:30:00"."""
    hit = re.search(r"(?<!\d)(\d{1,2}):([0-5]\d)(?::[0-5]\d)?\s*([AaPp])?", raw[:60])
    if not hit:
        return None
    hour = int(hit.group(1))
    if hit.group(3):
        hour = hour % 12 + (12 if hit.group(3).lower() == "p" else 0)
    return hour * 60 + int(hit.group(2)) if hour < 24 else None


def names_of(raw: str, many: bool = False) -> list[str]:
    """Who a cell names. "Smith, John" is John Smith; "1042 - John Smith" drops the code; several
    people (Jobber's Assigned to, or a list) come apart."""
    text = " ".join(raw.split())
    if many or ";" in text or text.count(",") > 1 or " & " in text:
        return [n for n in (p.strip()[:80] for p in re.split(r"[,;]| & | and ", text)) if n]
    text = re.sub(r"^(?=\S*\d)[A-Za-z0-9]+ ?[-:] ?", "", text) or text
    if text.count(",") == 1:
        last, first = (p.strip() for p in text.split(","))
        if last and first and not re.fullmatch(r"(jr|sr|i+|iv)\.?|llc\.?|inc\.?|co\.?", first, re.I):
            text = f"{first} {last}"
    return [text[:80].strip()] if text.strip() else []


_TOTAL = re.compile(r"(?:(?:sub|grand|daily|weekly|day|week|job|report)[\s-]*)?totals?(?:\s*[:=-].*|\s+(?:for|hours|hrs|of)\b.*)?|.*[\s:-](?:sub[\s-]?)?totals?:?", re.I)


def _is_total(cell: str) -> bool:
    """A total or subtotal row's words, first or last ("Total: 16", "Maria Reyes Total"); never a
    name that only begins so ("Total Comfort Heating", "Overhead Door Co")."""
    return bool(_TOTAL.fullmatch(cell.strip()[:MAX_NAME]))


def _listed(numbers: list[int]) -> str:
    """"2, 3 and 4", or the first few and how many more."""
    words = [str(n) for n in numbers[:5]] + ([f"{len(numbers) - 5} more"] if len(numbers) > 5 else [])
    return " and ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def _hours_text(milli: int) -> str:
    return sov.fmt_qty(milli).replace(",", "")


# ---------- matching ----------

LIKELY = "Looks like it"   # a guess: offered first, and never picked for the person


_STREETS = {"street": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr", "lane": "ln", "boulevard": "blvd", "court": "ct", "circle": "cir",
            "place": "pl", "parkway": "pkwy", "highway": "hwy", "trail": "trl", "terrace": "ter", "north": "n", "south": "s", "east": "e", "west": "w"}


def _place(address: Any) -> str:
    """An address to compare: "12 Oak Street, Decatur" is "12 oak st decatur"."""
    return " ".join(_STREETS.get(w, w) for w in _norm(address).split())


def _same_place(said: str, own: str) -> bool:
    """The whole address, or the start of the job's own when it has a number, a street and its kind ("12 Oak St")."""
    said, own = _place(said), _place(own)
    return bool(said) and (said == own or len(said.split()) >= 3 and bool(importer._street(said)) and own.startswith(f"{said} "))


def match_job(state: dict[str, Any], name: str, number: str, address: str) -> tuple[str, str]:
    """The open job a row's own words name, and how it was matched, or "" and why not. Its number,
    name or address in full; else what the Inbox would suggest from them, as LIKELY. Never a guess between two."""
    jobs = [j for j in state.get("jobs", []) if not j.get("closed")]
    names = {_norm(name)}
    if ":" in name:                                      # ClockShark's and QuickBooks Time's "Customer : Job"
        names.add(_norm(name.rsplit(":", 1)[1]))
    codes = {_norm(number)}
    if hit := re.match(r"\s*([A-Za-z0-9.-]*\d[A-Za-z0-9.-]*|[A-Z]{3,8}) ?[-:] ?(.+)", name):   # "1042 - Oak Street"
        codes.add(_norm(hit.group(1)))
        names.add(_norm(hit.group(2)))
    names.discard("")
    codes.discard("")
    hits = {
        "number": [j for j in jobs if codes & {_norm(j.get("code")), _norm(j.get("contract_number"))} - {""}],
        "name": [j for j in jobs if _norm(j.get("name")) in names],
        "address": [j for j in jobs if _same_place(address, j.get("address") or "")],   # 12 Oak Avenue is only likely, below
    }
    found = {j["id"]: j for group in hits.values() for j in group}
    closed = [j for j in state.get("jobs", []) if j.get("closed")]
    numbered = next((j for j in closed if codes & {_norm(j.get("code")), _norm(j.get("contract_number"))} - {""}), None)
    finished = numbered or next((j for j in closed if _norm(j.get("name")) in names), None)
    if numbered and not hits["number"]:
        found = {}   # the number is a finished job's: an open one of the same name isn't it
    if len(found) == 1:
        how = next(k for k, group in hits.items() if group)
        return next(iter(found)), f"Same {how}"
    if found:
        return "", "More than one job fits."
    if finished:
        return "", f"{finished['name']} is finished, so it takes no new job records."
    # Each on its own: a number beside an address ("12", "Oak Lane") isn't the street 12 Oak.
    guesses = [importer.match_job(state, said) for said in (name, address) if said.strip()]
    likely = {g["job_id"] for g in guesses if g.get("job_id") and not re.search(r"\bclient\b|job code", g.get("reason", ""))}
    if len(likely) == 1:
        return likely.pop(), LIKELY
    if likely:
        return "", "More than one job fits."
    return "", "No open job has this name, number or address." if (name + number + address).strip() else "The file names no job."


def _person(users: list[dict[str, Any]], name: str, email: str) -> dict[str, str]:
    """A team member by email, else by name when only one has it; anyone else is an outside worker."""
    mail = email.strip().lower()
    by_mail = [u for u in users if mail and str(u.get("email") or "").lower() == mail]
    by_name = [u for u in users if _norm(name) and _norm(u.get("name")) == _norm(name)]
    hits = by_mail or by_name
    if len(hits) == 1:
        return {"name": str(hits[0].get("name") or hits[0].get("email") or name)[:80], "member_id": hits[0]["id"]}
    return {"name": (name or email.strip())[:80], "member_id": ""}


def _had(milli: int, recorded: list[int]) -> bool:
    """The day's figure is recorded already: by one record, or by all of the day's together."""
    return bool(recorded) and (milli in recorded or milli == sum(recorded))


def _recorded(state: dict[str, Any], job: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What the job's records already hold for each day: {day: {crew: [(name, member, milli)],
    quantities: {line: [milli]}, words: what every diary entry says (_parts)}}."""
    out: dict[str, dict[str, Any]] = {}
    day_for = lambda day: out.setdefault(str(day or "")[:10], {"crew": [], "quantities": {}, "words": set()})
    for rec in job.get("records", []):
        if rec.get("kind") != "ticket" or rec.get("ticket_type") != "time_sheet":
            continue
        crew = rec.get("crew") or ([{"name": re.sub(r"^Time sheet: ?", "", str(rec.get("label") or "")), "hours_milli": rec["hours_milli"]}]
                                   if rec.get("hours_milli") else [])
        day_for(rec.get("on_date") or rec.get("added_at"))["crew"].extend((_norm(p["name"]), p.get("member_id") or "", p["hours_milli"]) for p in crew)
    ids = set(job.get("daily_records") or [])
    from domain.daily import record_day
    for rec in state.get("daily_records", []):
        if rec.get("id") not in ids:
            continue
        entry = day_for(record_day(rec))
        for q in (rec.get("sections") or {}).get("quantities") or []:
            entry["quantities"].setdefault(q["line_id"], []).append(q["qty_milli"])
        for k in ("notes", "weather_note", "deliveries"):
            entry["words"] |= _parts(rec.get(k))
        entry["words"] |= set(rec.get("cut_words") or [])
    return out


# ---------- rows to job records ----------

def _parse_rows(sheet: dict[str, Any], mapping: dict[str, Any], app: str, today: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows that say something, rows left out with why)."""
    from domain import START_BACK_DAYS
    many = bool((PRESETS.get(app) or {}).get("many_people"))
    earliest = (date.fromisoformat(today) - timedelta(days=START_BACK_DAYS)).isoformat()
    order = date_order(sheet, mapping)
    figures = [mapping[f] for f in ("hours", "ot_hours", "dt_hours", "quantity") if f in mapping]
    # One 7,5 in the file and its 1,250 may be one and a quarter: neither is read.
    decimal_comma = any(_ODD_COMMA.search(cells[at]) for _, cells in sheet["rows"] for at in figures if at < len(cells))
    good, left = [], []
    for n, cells in sheet["rows"]:
        def cell(field: str) -> str:
            at = mapping.get(field)
            return cells[at] if isinstance(at, int) and not isinstance(at, bool) and at < len(cells) else ""

        def leave(why: str) -> None:
            left.append({"n": n, "what": " · ".join(c for c in cells if c)[:120], "why": why})

        first = next((c for c in cells if c), "")
        name = cell("person") or " ".join(x for x in (cell("first_name"), cell("last_name")) if x)
        day = day_of(cell("date"), order["day_first"])
        if any(_is_total(cell(f)) for f in ("date", "person", "last_name", "job", "job_no", "item", "description")) or not day and (
                _is_total(first) or sov.TOTAL_RE.match(first)):
            leave("It looks like a total.")
            continue
        if not day:
            leave(f"\"{cell('date')[:40]}\" isn't a date." if cell("date") else "It has no date.")
            continue
        if _days_named(cell("date")) > 1:
            leave("It names more than one day.")
            continue
        if order["unsure"] and _SLASHED.search(cell("date")) and not _ISO.match(cell("date")):
            leave(f"Its day could be read two ways: this file's dates look {'month' if order['day_first'] else 'day'} first, like {order['unsure']}.")
            continue
        if day > today or day < earliest:
            leave("Its date is in the future." if day > today else "Its date is too long ago.")
            continue
        off = "" if _NOTHING.fullmatch(cell("time_off")) or cell("time_off").lower() in ("no", "false") else cell("time_off")
        if off and hours_of(off) != 0:
            leave("It is time off, not work on a job.")
            continue
        hours: int | None = 0
        less = False
        if "hours" in mapping:
            said = {f: "" if _NOTHING.fullmatch(cell(f)) else cell(f) for f in ("hours", "ot_hours", "dt_hours")}
            comma = next((c for c in said.values() if _ODD_COMMA.search(c) or decimal_comma and "," in c), "")
            if comma:
                leave(f"Its hours, \"{comma[:20]}\", have a comma in them. Write them like 7.5.")
                continue
            for f in said:
                part = hours_of(said[f], mapping["minutes"]) if said[f] else 0
                less = less or (part or 0) < 0
                hours = None if part is None or hours is None else hours + part
        elif cell("start") and cell("end"):
            start, end = _clock(cell("start")), _clock(cell("end"))
            pause = hours_of(cell("break"), True) if cell("break") else 0
            hours = None if start is None or end is None or pause is None else round(((end - start) % 1440) * 1000 / 60) - pause
        if less:
            leave("Its hours are less than zero. Take a correction off by hand, on the job record it corrects.")
            continue
        if hours is None or hours < 0:
            leave("Its hours couldn't be read.")
            continue
        workers = 0
        if cell("workers"):
            count = hours_of(cell("workers"))
            if count is None or count < 0 or count % 1000:
                leave("Its number of workers couldn't be read.")
                continue
            workers = count // 1000
        qty = cell("quantity")
        if _NOTHING.fullmatch(qty) or re.search(r"\d", qty) and not re.search(r"[1-9]", qty):
            qty = ""
        short = lambda field: cell(field)[:MAX_NAME]
        row = {"n": n, "day": day, "people": names_of(name[:MAX_NAME * 3], many), "email": short("email"), "hours": hours, "workers": workers,
               "job": short("job"), "job_no": short("job_no"), "address": short("address"), "item": short("item"), "description": short("description"),
               "qty": qty[:40], "unit": short("unit")[:20], "notes": " ".join(cell("notes").split()), "weather": " ".join(short("weather").split()),
               "deliveries": " ".join(cell("deliveries").split()), "cells": tuple(cells), "wide": any(cells[len(sheet["columns"]):]),
               "odd": bool(decimal_comma and "," in qty)}
        if hours and not row["people"] and not row["email"] and not workers:
            leave("It has hours and nobody's name.")
            continue
        if not (hours or workers or qty or row["notes"] or row["weather"] or row["deliveries"]):
            leave("It has no hours, quantity or notes.")
            continue
        good.append(row)
    return good, left


def _job_key(row: dict[str, Any]) -> str:
    return " | ".join(_norm(row[k]) for k in ("job", "job_no", "address"))[:300]


def _quantities(job: dict[str, Any], rows: list[dict[str, Any]], seen: dict[str, list[int]], prepared: Any, blocked: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """One day's quantities on the job's schedule lines, added up per line; what fits none, in words
    for the diary entry; and warnings. An app that repeats the day's quantity on each person's row
    (same code, quantity and unit, another name) means it once."""
    lines = sov.lines(job)
    by_line: dict[str, dict[str, Any]] = {}
    kept, warnings = [], []
    counted: dict[tuple, set[str]] = {}
    for row in rows:
        if not row["qty"]:
            continue
        whole = bool(re.search(r"[A-Za-z%]$", row["qty"])) or not row["unit"]
        sized = not whole and bool(re.match(r"[\d.,]", row["unit"]))   # a unit of "100 LF"
        raw = row["qty"] if whole else f"{row['qty']}{' x' if sized else ''} {row['unit']}"
        what = " ".join(x for x in (row["item"], row["description"]) if x) or "no cost code"
        key, who = (_norm(row["item"]), _norm(row["description"]), _norm(raw)), _norm(" ".join(row["people"]) or row["email"])
        if who:
            if counted.get(key) and who not in counted[key]:
                if len(counted[key]) == 1:
                    warnings.append(f"Row {row['n']}: {raw} of {what} is on more than one person's row, so it is counted once.")
                counted[key].add(who)
                continue
            counted.setdefault(key, set()).add(who)
        if blocked:
            kept.append(f"{raw} {what}"[:200])
            continue
        line, why = qty_import._match(lines, row["item"][:20], row["description"][:200], prepared)
        milli = 0
        if line:
            if qty_import._lump(line) and not raw.endswith("%"):
                why = f"{line['description']} is a lump sum, billed by % done."
            elif row["odd"]:
                why = "This file writes 30,5 for 30.5, so its commas can't be told apart."
            elif sized:
                why = f"Its unit is {row['unit']}, but {qty_import._name(line)} is measured in {line['unit']}."
            else:
                milli, why = qty_import._amount(line, raw)
        if why or not line:
            kept.append(f"{raw} {what}"[:200])
            warnings.append(f"Row {row['n']}: {raw} of {what} stays in the diary entry, not on the schedule of values. {why}")
            continue
        entry = by_line.setdefault(line["id"], {"line_id": line["id"], "line": qty_import._name(line), "milli": 0, "rows": []})
        entry["milli"] += milli
        entry["rows"].append(row["n"])
    out = []
    by_id = {line["id"]: line for line in lines}
    for entry in by_line.values():
        entry["add"] = qty_import.qty_text(by_id[entry["line_id"]], entry["milli"])
        had = seen.get(entry["line_id"], [])
        entry["duplicate"] = _had(entry["milli"], had)
        entry["clash"] = bool(had) and not entry["duplicate"]
        if entry["clash"]:
            line = by_id[entry["line_id"]]
            warnings.append(f"{entry['line']} already has {qty_import.qty_text(line, sum(had))} recorded on this day; this adds {entry['add']}.")
        out.append(entry)
    if len(out) > CREW_PER_SHEET:
        kept.extend(f"{e['add']} {e['line']}" for e in out[CREW_PER_SHEET:])
        warnings.append(f"Only the first {CREW_PER_SHEET} schedule lines of the day are added; the rest stay in the diary entry.")
        out = out[:CREW_PER_SHEET]
    if blocked and kept:
        warnings.append(f"{blocked} The quantities stay in the diary entry.")
    return out, kept, warnings


def _build(state: dict[str, Any], job: dict[str, Any], day: str, rows: list[dict[str, Any]], recorded: dict[str, Any], again: bool,
           users: list[dict[str, Any]], prepared: Any, blocked: str, source: str) -> dict[str, Any]:
    """One job record: what the page shows of it, and `body`, what save_job_record is given."""
    had = recorded.get(day) or {"crew": [], "quantities": {}, "words": set()}
    warnings: list[str] = []
    crew: dict[str, dict[str, Any]] = {}
    notes: list[str] = []
    codes: list[tuple[str, str, int]] = []   # (cost code, person, hours)
    workers = 0
    for row in rows:
        who = " and ".join(row["people"]) or row["email"]
        code = " ".join(x for x in (row["item"], row["description"]) if x)
        if row["workers"]:
            workers += row["workers"]
            each = f", {_hours_text(row['hours'])} h each ({_hours_text(row['hours'] * row['workers'])} h)" if row["hours"] else ""
            notes.append(f"{who or 'Workers'}: {row['workers']} worker{'' if row['workers'] == 1 else 's'}{each}{f', {code}' if code else ''}")
        elif row["hours"] and len(row["people"]) > 1:
            notes.append(f"{who}: {_hours_text(row['hours'])} h together")
            warnings.append(f"Row {row['n']}: {_hours_text(row['hours'])} h is for {who} together, so it goes in the diary entry, not on the time sheet.")
        elif row["hours"]:
            person = _person(users, row["people"][0] if row["people"] else "", row["email"])
            entry = crew.setdefault(person["member_id"] or _norm(person["name"]), {**person, "milli": 0})
            entry["milli"] += row["hours"]
            if code:
                codes.append((code, person["member_id"] or _norm(person["name"]), row["hours"]))
        if row["notes"]:
            notes.append(row["notes"] if row["workers"] or not who else f"{who}: {row['notes']}")
    clash = False
    for key, p in list(crew.items()):
        same = [h for h in had["crew"] if (p["member_id"] and h[1] == p["member_id"]) or h[0] == _norm(p["name"])]
        p["duplicate"] = _had(p["milli"], [h[2] for h in same])
        clash = clash or bool(same) and not p["duplicate"]
        if same and not p["duplicate"]:
            warnings.append(f"{p['name']} already has {_hours_text(sum(h[2] for h in same))} h recorded on this day; this adds {_hours_text(p['milli'])} h.")
        if p["milli"] > 168_000:
            warnings.append(f"{p['name']} has {_hours_text(p['milli'])} h on one day, more than a time sheet takes, so it goes in the diary entry.")
            notes.append(f"{p['name']}: {_hours_text(p['milli'])} h")
            del crew[key]
        elif p["milli"] > LONG_DAY:
            warnings.append(f"{p['name']} has {_hours_text(p['milli'])} h on one day.")
    seen_rows: dict[tuple, list[int]] = {}
    for row in rows:
        if row["hours"] or row["qty"] or row["workers"]:
            seen_rows.setdefault(row["cells"], []).append(row["n"])
    for same_rows in [ns for ns in seen_rows.values() if len(ns) > 1][:10]:
        warnings.append(f"Rows {_listed(same_rows)} say exactly the same, and each is counted. If one is a copy, take it out of the file.")
    wide = [row["n"] for row in rows if row["wide"]]
    if wide:
        warnings.append(f"Row{'' if len(wide) == 1 else 's'} {_listed(wide)} ha{'s' if len(wide) == 1 else 've'} more cells than there are column names. "
                        "A comma that isn't in quotes moves every figure after it: check them.")
    quantities, kept, more = _quantities(job, rows, had["quantities"], prepared, blocked)
    warnings += more
    unique = lambda texts: list(dict.fromkeys(t for t in texts if t))
    fresh = lambda texts: [t for t in unique(texts) if again or not _said(t, had["words"])]
    notes, kept = unique(notes), unique(kept)
    weather, deliveries = unique(r["weather"] for r in rows), unique(r["deliveries"] for r in rows)
    new_crew = [p for p in crew.values() if again or not p["duplicate"]]
    new_quantities = [q for q in quantities if again or not q["duplicate"]]
    said = {"notes": fresh(notes), "kept": fresh(kept), "weather": fresh(weather), "deliveries": fresh(deliveries)}
    duplicates = (sum(p["duplicate"] for p in crew.values()) + sum(q["duplicate"] for q in quantities)
                  + sum(1 for t in notes + kept + weather + deliveries if _said(t, had["words"])))
    body: dict[str, Any] = {}
    if new_crew or new_quantities or any(said.values()):
        diary = [f"Imported from {source}."] + said["notes"]
        by_code: dict[str, int] = {}
        for code, who, milli in codes:
            if any((p["member_id"] or _norm(p["name"])) == who for p in new_crew):
                by_code[code] = by_code.get(code, 0) + milli
        if by_code:
            diary.append("Hours by cost code: " + "; ".join(f"{c} {_hours_text(h)} h" for c, h in by_code.items()))
        if said["kept"]:
            diary.append("Quantities not on the schedule of values: " + "; ".join(said["kept"]))
        text = "\n".join(diary)
        cut: list[str] = []
        if len(text) > NOTES_MAX:
            text = text[:NOTES_MAX - 40].rstrip() + "\n(cut here: the rest is in the file)"
            warnings.append("The notes are longer than a diary entry takes, so the end is cut. The whole text stays in the file.")
            cut += _cut_keys(said["notes"] + said["kept"], text)
        body = {"notes": text, "date": day}
        sheets = [new_crew[i:i + CREW_PER_SHEET] for i in range(0, len(new_crew), CREW_PER_SHEET)]
        body["entries"] = [{"section": "time_sheets", "row": n, "crew": [
            {"name": p["name"], "hours": _hours_text(p["milli"]), **({"member_id": p["member_id"]} if p["member_id"] else {})} for p in sheet]}
            for n, sheet in enumerate(sheets)]
        count = len(new_crew) + (workers if said["notes"] else 0)
        if 0 < count <= 500:
            body["crew_count"] = count
            body["crew_names"] = [p["name"] for p in new_crew[:CREW_PER_SHEET]]
        if said["weather"]:
            whole = "; ".join(said["weather"])
            body["weather"] = next((w for w, words in WEATHER_WORDS if re.search(words, whole, re.I)), "")
            body["weather_note"] = whole[:200]
            cut += _cut_keys(said["weather"], whole[:200])
        if said["deliveries"]:
            body["deliveries"] = "; ".join(said["deliveries"])[:2000]
            cut += _cut_keys(said["deliveries"], body["deliveries"])
        if cut:
            body["cut_words"] = cut
        if new_quantities:
            body["sections"] = {"quantities": [{"line_id": q["line_id"], "qty": _percent_or_qty(job, q)} for q in new_quantities]}
    return {
        "key": f"{job['id']}|{day}", "job_id": job["id"], "job": job["name"], "day": day, "rows": [r["n"] for r in rows],
        "crew": [{"name": p["name"], "hours": _hours_text(p["milli"]), "member": bool(p["member_id"]), "duplicate": p["duplicate"]} for p in crew.values()],
        "quantities": [{k: q[k] for k in ("line", "add", "duplicate", "line_id", "milli")} for q in quantities],
        "notes": [t[:300] for t in notes[:20]], "weather": "; ".join(weather)[:200], "deliveries": "; ".join(deliveries)[:300],
        "warnings": warnings, "duplicates": duplicates, "again": again, "nothing_new": not body, "body": body,
        "clash": clash or any(q["clash"] for q in quantities),
    }


def _percent_or_qty(job: dict[str, Any], q: dict[str, Any]) -> str:
    """The quantity as the form's box takes it: a lump sum's thousandths as a %."""
    line = next(line for line in sov.lines(job) if line["id"] == q["line_id"])
    return _hours_text(q["milli"] * 100 if qty_import._lump(line) else q["milli"])


def _digest(sheet: dict[str, Any]) -> str:
    """The file's rows, whatever its name or type."""
    return hashlib.sha256(json.dumps([sheet["heads"], [cells for _, cells in sheet["rows"]]]).encode()).hexdigest()[:32]


def _billed_before(state: dict[str, Any], job: dict[str, Any], rec: dict[str, Any]) -> list[str]:
    """A pay app that went to the client and ran to this day or later, billing a line this record
    adds to: the work may be on it already, typed there by hand, and would be billed again."""
    from domain import DRAFT_STATUSES
    lines = {q["line_id"]: q["line"] for q in rec["quantities"] if rec["again"] or not q["duplicate"]}
    out = []
    for inv in sov.live_invoices(job):
        ran_to = str(inv.get("period_to") or inv.get("sent_at") or "")[:10]
        if inv.get("status") in DRAFT_STATUSES or ran_to < rec["day"]:
            continue
        billed = [lines[e["line_id"]] for e in inv.get("sov_lines") or [] if e["line_id"] in lines and e.get("amount_cents")]
        if billed:
            out.append(f"{inv['number']} ran to {_day_words(ran_to)} and billed {', '.join(billed[:5])}. If this day's work is on it already, importing it bills it twice: leave this job record out.")
    return out[:3]


def _day_words(day: str) -> str:
    import domain
    return domain._day_words(day)


def _source_words(entry: dict[str, Any], app: str) -> str:
    preset = PRESETS.get(app)
    return f"{preset['name'].split(':')[0]} ({entry['name']})" if preset else entry["name"]


def preview(state: dict[str, Any], entry: dict[str, Any], sheet: dict[str, Any], body: dict[str, Any],
            users: list[dict[str, Any]], today: str) -> dict[str, Any]:
    """What importing would make, changing nothing. body: {mapping, jobs: {the file's job: a job id
    or "skip"}, off: [record keys left out], on: [record keys ticked that start unticked, `held`], again: [record keys whose recorded parts go in too]}."""
    from domain.daily import quantities_blocked
    guess = suggest(state, sheet)
    mapping = clean_mapping(body.get("mapping"), sheet) if body.get("mapping") is not None else clean_mapping(guess["mapping"], sheet)
    app = guess["app"]
    picks = body.get("jobs") if isinstance(body.get("jobs"), dict) else {}
    listed = lambda key: {str(k) for k in body.get(key) or []} if isinstance(body.get(key), list) else set()
    off, again, ticked = listed("off"), listed("again"), listed("on")
    good, left = _parse_rows(sheet, mapping, app, today)
    kept_jobs = next((m.get("jobs") or {} for m in state.get("field_import_maps") or [] if m["signature"] == _signature(sheet["heads"])), {})
    open_jobs = {j["id"]: j for j in state.get("jobs", []) if not j.get("closed")}

    named: dict[str, dict[str, Any]] = {}
    if len({_job_key(row) for row in good}) > MAX_JOBS:
        raise _refused(f"That file names more than {MAX_JOBS} jobs. Check the job columns, or export fewer jobs at a time.")
    for row in good:
        key = _job_key(row)
        if key not in named:
            text = " · ".join(dict.fromkeys(x for x in (row["job"], row["job_no"], row["address"]) if x))[:200]
            pick = str(picks.get(key) or "")
            if pick == SKIP or (pick and pick in open_jobs):
                job_id, how = pick, "Picked"
            elif key in picks:
                job_id, how = "", "Pick a job."
            elif key.strip(" |") and kept_jobs.get(key) in open_jobs:
                job_id, how = kept_jobs[key], "As last time"
            else:
                job_id, how = match_job(state, row["job"], row["job_no"], row["address"])
            guess_id = ""
            if how == LIKELY:   # the person says whether it is
                guess_id, job_id, how = job_id, "", f"Looks like {open_jobs[job_id]['name']}. Pick it if it is."
            named[key] = {"key": key, "text": text, "rows": 0, "job_id": job_id, "how": how, "guess": guess_id}
        named[key]["rows"] += 1

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in good:
        job_id = named[_job_key(row)]["job_id"]
        if job_id and job_id != SKIP:
            groups.setdefault((row["day"], job_id), []).append(row)
    if len(groups) > MAX_RECORDS:
        raise _refused(f"That file would make {len(groups)} job records; {MAX_RECORDS} at a time is the most. Export a shorter range of dates.")
    # The day each job was put in Duracash: a start date nobody gave is that day, and says nothing.
    made_on = {a.get("job_id"): str(a.get("at") or "")[:10] for a in state.get("audit", []) if a.get("action") == "create_job"}
    records = []
    of_job: dict[str, tuple] = {}
    source = _source_words(entry, app)
    added: dict[str, int] = {}   # what the records before this one put on each schedule line
    for (day, job_id), rows in sorted(groups.items()):
        job = open_jobs[job_id]
        if job_id not in of_job:
            of_job[job_id] = (_recorded(state, job), qty_import._prepare(sov.lines(job)), quantities_blocked(job))
        recorded, prepared, blocked = of_job[job_id]
        key = f"{job_id}|{day}"
        rec = _build(state, job, day, rows, recorded, key in again, users, prepared, blocked, source)
        started = str(job.get("started_on") or "")[:10]
        if started and day < started != made_on.get(job_id):
            rec["warnings"].append(f"This day is before the job started, {_day_words(started)}.")
        billed = _billed_before(state, job, rec)
        rec["warnings"] += billed
        # What may count work twice is imported only when the person ticks it.
        why = ("this day already has other figures" if rec.pop("clash") else "") or ("a pay app already sent may bill this day's work" if billed else "")
        rec["held"] = f"Not ticked: {why}. Tick it to import it anyway." if why and not rec["nothing_new"] else ""
        rec["on"] = key not in off and not rec["nothing_new"] and (not rec["held"] or key in ticked)
        if rec["on"]:
            # The New job record form asks before going over a line (its soft gate); here it is said first.
            by_id = {line["id"]: line for line in sov.lines(job)}
            for q in rec["quantities"]:
                if q["duplicate"] and not rec["again"]:
                    continue
                line = by_id[q["line_id"]]
                room = max(0, line["qty_milli"] - sov.field_total(line) - added.get(line["id"], 0))
                if q["milli"] > room:
                    rec["warnings"].append(f"{q['add']} is more than the {qty_import.qty_text(line, room)} left on {q['line']}. "
                                           "What fits is added; the rest stays on the job record.")
                added[line["id"]] = added.get(line["id"], 0) + min(q["milli"], room)
        records.append(rec)
    waiting = sum(j["rows"] for j in named.values() if not j["job_id"])
    warnings = []
    same = next((e for e in reversed(state.get("field_imports") or []) if e["status"] == "done" and e.get("digest") == _digest(sheet)), None)
    if same:
        warnings.append(f"The same rows were imported on {_day_words(same['at'])} by {same['by']}, to {', '.join(same['jobs'])[:200]}. Importing them to another job, or again, counts them twice.")
    hidden = sum(1 for n, _ in sheet["rows"] if n in sheet.get("hidden", ()))
    if hidden:
        used = sum(1 for r in records if r["on"] for n in r["rows"] if n in sheet["hidden"])
        rows_are = "1 row of this file is" if hidden == 1 else f"{hidden} rows of this file are"
        count = "None of them are" if not used else ("It is" if hidden == 1 else "All of them are") if used == hidden else "1 of them is" if used == 1 else f"{used} of them are"
        warnings.append(f"{rows_are} hidden in Excel, as a filter does. {count} included below.")
    if len(sheet.get("sheets") or []) > 1:
        others = [f'"{name}"' for name in sheet["sheets"][1:6]]
        warnings.append(f'Only the sheet "{sheet["sheets"][0]}" was read, not {" or ".join(others)}. Save another sheet as its own file to import it.')
    warnings += [f"Only the first {MAX_ROWS:,} rows were read. Export a shorter range of dates for the rest."] if sheet["more"] else []
    result = {
        "id": entry["id"], "name": entry["name"], "app": app, "app_name": guess["name"], "saved": guess["saved"], "columns": sheet["columns"],
        "mapping": mapping, "jobs": sorted(named.values(), key=lambda j: (bool(j["job_id"]), j["text"].lower())),
        "records": records, "left_out": left[:100], "left_out_total": len(left), "waiting_rows": waiting,
        "skipped_rows": sum(j["rows"] for j in named.values() if j["job_id"] == SKIP),
        "dates": {k: v for k, v in date_order(sheet, mapping).items() if k != "unsure"}, "hidden_rows": hidden, "held": sum(1 for r in records if r["held"] and not r["on"]),
        "warnings": warnings, "can_import": 0 if waiting else sum(1 for r in records if r["on"]),
    }
    result["basis"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()[:32]
    return result


def public(result: dict[str, Any]) -> dict[str, Any]:
    """The preview as the page gets it, without what each record is saved from."""
    return {**result, "records": [{k: v for k, v in r.items() if k != "body"} for r in result["records"]]}


# ---------- the file waiting, importing it, and undoing it ----------

def pending(state: dict[str, Any], import_id: str, user_id: str) -> dict[str, Any]:
    """The file this person sent that isn't imported yet: nobody else's (it holds people's hours)."""
    entry = next((e for e in state.get("field_imports") or [] if e["id"] == import_id), None)
    if not entry or entry["user_id"] != user_id:
        raise _refused("That file isn't here any more. Choose it again.")
    if entry["status"] != "waiting":
        raise _refused("That file was already imported. To bring it in again, choose it again.")
    return entry


def begin(state: dict[str, Any], meta: dict[str, Any], user_id: str, actor: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Keep the uploaded file as this person's import, in place of one they left waiting. Returns the
    entry and the files to delete once this is saved."""
    from domain import utcnow
    stale = (datetime.fromisoformat(utcnow()) - timedelta(days=WAIT_DAYS)).isoformat()
    old = [e for e in state.get("field_imports") or [] if e["status"] == "waiting" and (e["user_id"] == user_id or e["at"] < stale)]
    dropped = [f for e in old for f in _forget(state, e)]
    importer.register_file(state, meta)
    entry = {"id": "fim-" + secrets.token_hex(5), "file_id": meta["id"], "name": meta["name"], "user_id": user_id, "by": actor,
             "at": utcnow(), "status": "waiting"}
    state.setdefault("field_imports", []).append(entry)
    return entry, dropped


def _forget(state: dict[str, Any], entry: dict[str, Any]) -> list[dict[str, Any]]:
    state["field_imports"] = [e for e in state["field_imports"] if e is not entry]
    metas = [f for f in state.get("files", []) if f["id"] == entry["file_id"]]
    state["files"] = [f for f in state.get("files", []) if f["id"] != entry["file_id"]]
    return metas


def cancel(state: dict[str, Any], import_id: str, user_id: str) -> list[dict[str, Any]]:
    """Cancel before importing: the entry goes, and its file (returned, to delete after the save)."""
    return _forget(state, pending(state, import_id, user_id))


def apply(state: dict[str, Any], import_id: str, sheet: dict[str, Any], body: dict[str, Any], users: list[dict[str, Any]],
          user_id: str, actor: str, today: str) -> dict[str, Any]:
    """Save the preview's job records, each as the New job record form saves one, all or none. What
    is saved is what the person saw: another basis is refused. Returns {records, jobs}."""
    from domain import GateError, _job, audit, save_job_record, utcnow
    entry = pending(state, import_id, user_id)
    result = preview(state, entry, sheet, body, users, today)
    if body.get("basis") != result["basis"]:
        raise GateError("Something changed since this preview: a job record, a schedule of values or a job. Look at the new preview, then import.",
                        extra={"stale_preview": True})
    if result["waiting_rows"]:
        raise GateError("Pick a job for every row, or leave those rows out.")
    chosen = [r for r in result["records"] if r["on"]]
    if not chosen:
        raise GateError("There is nothing to import: every row is left out or already recorded.")
    now = utcnow()
    source = _source_words(entry, result["app"])
    made = []
    for rec in chosen:
        try:
            save_job_record(state, rec["job_id"], rec["body"]["notes"], actor, {**rec["body"], "today": today})
        except GateError as exc:
            raise GateError(f"{rec['job']}, {rec['day']}: {exc} Nothing was imported.") from exc
        daily = state["daily_records"][-1]
        mark = {"id": entry["id"], "file": entry["name"], "at": now}
        daily["imported"] = mark
        if rec["body"].get("cut_words"):
            daily["cut_words"] = list(rec["body"]["cut_words"])   # what the file says that it had no room for (_cut_keys)
        for row in _job(state, rec["job_id"])["records"]:
            if row.get("daily_record_id") == daily["id"]:
                row["imported"], row["source"] = mark, f"Imported from {source}"[:200]
        made.append({"job_id": rec["job_id"], "daily_id": daily["id"]})
    jobs = {r["job_id"]: r["job"] for r in chosen}
    for job_id in jobs:
        n = sum(1 for m in made if m["job_id"] == job_id)
        audit(state, job_id, "field_import", f"{actor} imported {n} job record{'' if n == 1 else 's'} from {source}.", actor)
    entry.update(status="done", at=now, app=result["app"], source=source, made=made, digest=_digest(sheet), jobs=list(jobs.values()),
                 left_out=result["left_out_total"] + result["skipped_rows"], duplicates=sum(r["duplicates"] for r in result["records"] if not r["again"]))
    _keep_columns(state, sheet, result, entry, now)
    done = [e for e in state["field_imports"] if e["status"] != "waiting"]
    old = {e["id"] for e in done[:-MAX_HISTORY]}
    gone = {e["file_id"] for e in done[:-MAX_HISTORY]}
    for meta in state.get("files", []):
        if meta["id"] in gone:
            meta["time_sheets"] = True   # off the list, and still people's hours (profiles.sensitive_file_ids)
    state["field_imports"] = [e for e in state["field_imports"] if e["id"] not in old]
    return {"id": entry["id"], "records": len(made), "jobs": list(jobs.values())}


def _keep_columns(state: dict[str, Any], sheet: dict[str, Any], result: dict[str, Any], entry: dict[str, Any], now: str) -> None:
    """The company's own choice for files with these column names: which is which, and which job each
    of the file's job names is, so next week's export opens on its preview."""
    maps = state.setdefault("field_import_maps", [])
    signature = _signature(sheet["heads"])
    old = next((m for m in maps if m["signature"] == signature), {})
    jobs = {**(old.get("jobs") or {}), **{j["key"]: j["job_id"] for j in result["jobs"] if j["job_id"] != SKIP and j["key"].strip(" |")}}
    kept = {"signature": signature, "name": result["app_name"] or entry["name"], "app": result["app"], "mapping": result["mapping"],
            "jobs": dict(list(jobs.items())[-MAX_JOBS:]), "at": now, "by": entry["by"], "from": entry["id"]}
    state["field_import_maps"] = ([m for m in maps if m is not old] + [kept])[-MAX_MAPS:]


def _undo_blocked(state: dict[str, Any], entry: dict[str, Any]) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[str]]:
    """The import's job records still there, and why they can't all come off."""
    from domain import DRAFT_STATUSES
    from domain.daily import _billed_since, changed_since, record_day
    jobs = {j["id"]: j for j in state.get("jobs", [])}
    daily = {d["id"]: d for d in state.get("daily_records", [])}
    there, why = [], []
    for made in entry.get("made") or []:
        job, rec = jobs.get(made["job_id"]), daily.get(made["daily_id"])
        if not job or not rec:
            continue   # deleted by hand since
        there.append((job, rec))
        if job.get("closed"):
            why.append(f"{job['name']} is finished.")
            continue
        ids = {r["id"] for r in job.get("records", []) if r.get("daily_record_id") == rec["id"]}
        sent = _billed_since(job, rec) or next((inv for inv in job.get("invoices", []) if inv.get("status") not in DRAFT_STATUSES
                                                for item in inv.get("packet") or [] for a in item.get("attachments") or [] if a.get("record_id") in ids), None)
        if sent:
            why.append(f"{job['name']}, {record_day(rec)}: it may be billed on {sent['number']}, which has gone to the client.")
    for job in {job["id"]: job for job, _ in there}.values():
        if not job.get("closed"):
            why += changed_since(state, job, [rec for j, rec in there if j is job])
    return there, list(dict.fromkeys(why))


def undo(state: dict[str, Any], import_id: str, actor: str, check: bool = True) -> dict[str, Any]:
    """Undo import: every job record it made comes off, as Delete takes one off, or none do when one
    may be billed or a line's field total was changed by hand since. An open draft that billed them is
    drafted again without them (domain.draft_follows_records). The file stays with the import, marked undone."""
    from domain import GateError, audit, delete_job_record, draft_follows_records, revision_keeps_work, utcnow
    from domain.daily import _added_rows
    entry = next((e for e in state.get("field_imports") or [] if e["id"] == import_id and e["status"] != "waiting"), None)
    if not entry:
        raise GateError("That import isn't here any more.")
    if entry["status"] == "undone":
        raise GateError("That import was already undone.")
    there, why = _undo_blocked(state, entry)
    if why:
        raise GateError("This import can't be undone, and nothing was changed.", why)
    jobs = {job["id"]: job for job, _ in there}
    if check:   # a pay app the client holds, back for revision, isn't left with nothing to bill
        for job in jobs.values():
            revision_keeps_work(state, job, lambda trial: undo(trial, import_id, actor, check=False), "Undoing this import")
    added = {(job["id"], row["line_id"]) for job, rec in there for row in _added_rows(rec)}
    before = {i: {line["id"]: sov.field_total(line) for line in sov.lines(job) if (i, line["id"]) in added} for i, job in jobs.items()}
    for job, rec in there:
        delete_job_record(state, job["id"], rec["id"], actor, follow=False)   # the draft once, after all of them
    drafts = [said for i, job in jobs.items() if (said := draft_follows_records(state, job, before[i], "this import", why="after an import was undone"))]
    for i, job in jobs.items():
        audit(state, i, "field_import_undone", f"{actor} undid the import of {entry['name']}.", actor)
    entry["status"], entry["undone"] = "undone", {"by": actor, "at": utcnow(), "drafts": drafts}
    # What this import taught (the columns, each name's job) may be why it is undone: asked again.
    state["field_import_maps"] = [m for m in state.get("field_import_maps") or [] if m.get("from") != entry["id"]]
    return {"id": entry["id"], "records": len(there), "drafts": drafts}


def history(state: dict[str, Any], limit: int = 10) -> list[dict[str, Any]]:
    """The last imports, newest first, for the page."""
    out = []
    for e in reversed([e for e in state.get("field_imports") or [] if e["status"] != "waiting"]):
        out.append({"id": e["id"], "name": e["name"], "source": e["source"], "file_id": e["file_id"], "by": e["by"], "at": e["at"], "status": e["status"],
                    "records": len(e.get("made") or []), "jobs": e.get("jobs") or [], "left_out": e.get("left_out", 0),
                    "drafts": (e.get("undone") or {}).get("drafts") or []})
        if len(out) >= limit:
            break
    return out


def first_look(state: dict[str, Any], entry: dict[str, Any], sheet: dict[str, Any]) -> dict[str, Any]:
    """What the page needs right after the upload: the columns with a few rows, which column is
    which, and whether to ask about them first."""
    guess = suggest(state, sheet)
    return {**guess, "app_name": guess["name"], "id": entry["id"], "name": entry["name"], "columns": sheet["columns"], "sample": [cells for _, cells in sheet["rows"][:5]],
            "rows": len(sheet["rows"]), "fields": FIELDS}
