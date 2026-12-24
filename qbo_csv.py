"""Payments from a QuickBooks CSV export (P2-1, the CSV half of the QuickBooks import).

Until the QuickBooks Online connection is built, the bookkeeper exports received payments
(Reports, e.g. "Transaction List by Date", Export to CSV; rows whose Transaction Type is not
money in, such as invoices and refunds, are skipped) and pastes
them in. Duracash proposes a pay app for each row and records nothing until someone
applies the matches. Matching is keyed on the payment's reference (check number or QuickBooks
number) together with the customer, since two customers can send the same check number; a
reference can be recorded once per job (the amount must agree too: one check can pay two jobs,
and a word like ACH can be every payment's reference), and a payment with no number is known by
its customer, amount and day, so importing the same file twice is harmless. One recorded a few
days from the row's date, keyed in by hand say, leaves the row unticked with the reason.

The column names QuickBooks uses are from memory, not from a real export, so the reader
accepts several spellings and finds the header row below any report-title lines.
"""

from __future__ import annotations

import csv
import io
import itertools
import re
import zipfile
import zlib
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from xml.parsers import expat
from typing import Any

import contract_import
import domain

COLUMNS = {
    "date": {"date", "payment date", "txn date", "transaction date"},
    "ref": {"num", "no.", "no", "ref no", "ref no.", "ref #", "reference", "reference no.", "check no", "check no.", "check #", "payment ref",
            "check number", "check", "ref"},
    "customer": {"customer", "name", "received from", "customer:job", "customer/job", "payer", "customer name", "client", "payer name"},
    "amount": {"amount", "payment", "payment amount", "amount received", "total", "total amount", "paid", "amt", "amount paid"},
    "memo": {"memo", "memo/description", "description", "notes"},
    "type": {"transaction type", "type", "txn type"},
}
# Transaction types that are money in. An unfiltered report also lists invoices, bills and refunds.
MONEY_IN = {"payment", "sales receipt", "deposit", "receive payment"}
PAYAPP_RE = re.compile(r"\bPA-[A-Z0-9]{1,12}-\d{1,4}\b")
MAX_ROWS = 2_000
DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y", "%A, %B %d, %Y", "%m-%d-%Y", "%d.%m.%Y")
MAX_CANDIDATES = 20


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _cents(raw: str) -> int | None:
    t = (raw or "").strip().replace("$", "")
    # A minus goes before or after ("1,250.00-", as some reports write it), or parentheses around;
    # one parenthesis alone, or two signs, isn't a number anyone can be sure of.
    m = re.fullmatch(r"\((?P<paren>[^()-]+)\)|-(?P<before>[^()-]+)|(?P<after>[^()-]+)-|(?P<plain>[^()-]+)", t)
    if not m:
        return None
    negative, t = m.lastgroup != "plain", m[m.lastgroup]
    if "," in t and not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d{1,2})?", t):   # "1234,50" is not 123,450
        return None
    t = t.replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", t):
        return None
    cents = int(round(float(t) * 100))
    return -cents if negative else cents


def _date(raw: str) -> str | None:
    raw = (raw or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


_XL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main}"   # as expat names a tag
MAX_XLSX_XML = 12 * 1024 * 1024  # the most one part of an Excel file may inflate to: 2,000 rows of a dozen columns is about 2 MB
MAX_XLSX_ELEMENTS = 600_000      # the most elements in a part, so empty ones can't keep the server busy
MAX_XLSX_DEPTH = 64              # and how deep they may go
MAX_XLSX_TEXT = 4_000_000        # characters of shared strings, and of CSV: one long string used in every cell stops here
MAX_XLSX_CELL = 32_767           # characters in a cell, Excel's own limit
# A payments export has a dozen columns. Cells past column IV (256) are left out, so a cell
# addressed far to the right can't make a row of millions of empty cells.
MAX_COLS = 256


_COLS: dict[str, int] = {}                          # the letters met so far: a sheet has the same few over and over


def _col(ref: str) -> int:
    """The column number of a cell reference ("A1" is 0), or MAX_COLS for one past the limit."""
    letters = (ref or "").rstrip("0123456789")
    if letters in _COLS:
        return _COLS[letters]
    n = 0
    for ch in re.match(r"[A-Z]*", letters).group(0):
        n = n * 26 + ord(ch) - 64
        if n > MAX_COLS:
            return MAX_COLS
    if len(letters) <= 2 and letters.isascii() and letters.isalpha():
        _COLS[letters] = max(n - 1, 0)
    return max(n - 1, 0)


def _letters(col: int) -> str:
    """The letters of a column number: 0 is "A", 27 is "AB"."""
    out = ""
    col += 1
    while col:
        col, left = divmod(col - 1, 26)
        out = chr(65 + left) + out
    return out


def _rounded(number: str, digits: int) -> str:
    """"30.000000000000004" as "30", "12.5" as "12.5": at most `digits` decimals, no trailing zeros."""
    try:
        value = Decimal(number).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    except InvalidOperation:  # too large to round: keep it as written
        return number
    text = f"{value:f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return "0" if text == "-0" else text


class _Enough(Exception):
    """The rows wanted have been read: the rest is left."""


def _read_part(z: zipfile.ZipFile, name: str, reader: Any, room: list[int] | None = None) -> None:
    """Hand one part to reader.start, .end and .chars as the parser goes by: no tree is built, so
    what's held at any moment is what the reader keeps, however big the part inflates. Past the
    size, element or depth limits it raises ValueError, as does a part that isn't XML. room: the
    elements left for this part and the ones after it, for a workbook read whole."""
    info = z.getinfo(name)
    if info.file_size > MAX_XLSX_XML:
        raise ValueError("too large")
    elements, depth = 0, 0
    most = MAX_XLSX_ELEMENTS if room is None else min(MAX_XLSX_ELEMENTS, room[0])

    def start(tag: str, attrs: dict[str, str]) -> None:
        nonlocal elements, depth
        elements += 1
        depth += 1
        if elements > most or depth > MAX_XLSX_DEPTH:
            raise ValueError("too large")
        reader.start(tag, attrs)

    def end(tag: str) -> None:
        nonlocal depth
        depth -= 1
        reader.end(tag)

    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = reader.chars
    parser.StartDoctypeDeclHandler = contract_import._refuse_doctype
    try:
        with z.open(info) as part:
            while True:
                chunk = part.read(64 * 1024)
                parser.Parse(chunk, not chunk)
                if not chunk:
                    break
    except expat.ExpatError as exc:
        raise ValueError("not XML") from exc
    except _Enough:
        pass
    finally:
        if room is not None:
            room[0] -= elements


class _SharedStrings:
    """xl/sharedStrings.xml: each <si>'s text."""

    def __init__(self) -> None:
        self.strings: list[str] = []
        self.parts: list[str] | None = None
        self.in_text = self.kept = 0

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _XL + "si":
            self.parts = []
        elif tag == _XL + "t":
            self.in_text += 1

    def end(self, tag: str) -> None:
        if tag == _XL + "t":
            self.in_text -= 1
        elif tag == _XL + "si" and self.parts is not None:
            self.strings.append("".join(self.parts))
            self.parts = None

    def chars(self, text: str) -> None:
        if self.in_text and self.parts is not None:
            self.kept += len(text)
            if self.kept > MAX_XLSX_TEXT:
                raise ValueError("too large")
            self.parts.append(text)


def _style_kind(fmt: int, code: str) -> str:
    """What a number format shows a number as: "date", "datetime", "time", "percent" or "". Words in
    quotes, colours and locales in the format ("0 \"yd\"", [Red]) are not letters of a date."""
    if fmt in (9, 10):
        return "percent"
    if 14 <= fmt <= 17:
        return "date"
    if fmt == 22:
        return "datetime"
    if 18 <= fmt <= 21 or 45 <= fmt <= 47:
        return "time"
    code = re.sub(r"\"[^\"]*\"|\\.|[_*].|\[(?!h+\]|m+\]|s+\])[^\]]*\]", "", code.split(";")[0])
    if "d" in code and "y" in code:
        return "datetime" if "h" in code else "date"
    if "h" in code or "s" in code:
        return "time"
    return "percent" if "%" in code else ""


class _NumberStyles:
    """xl/styles.xml: the cell styles that are dates, times or percents (_style_kind)."""

    def __init__(self) -> None:
        self.custom: dict[int, str] = {}
        self.xfs: list[int] = []
        self.level = 0   # how far inside <cellXfs>: a style is an <xf> directly in it

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _XL + "numFmt":
            self.custom[int(attrs.get("numFmtId", 0))] = (attrs.get("formatCode") or "").lower()[:200]
        if self.level == 1 and tag == _XL + "xf":
            self.xfs.append(int(attrs.get("numFmtId", 0)))
        if self.level or tag == _XL + "cellXfs":
            self.level += 1

    def end(self, tag: str) -> None:
        if self.level:
            self.level -= 1

    def chars(self, text: str) -> None:
        pass

    def found(self) -> dict[int, str]:
        kinds = {k: _style_kind(fmt, self.custom.get(fmt, "")) for k, fmt in enumerate(self.xfs)}
        return {k: kind for k, kind in kinds.items() if kind}


class _Workbook:
    """xl/workbook.xml: the sheets in the order their tabs are, and whether days count from 1904."""

    def __init__(self) -> None:
        self.sheets: list[tuple[str, bool, str]] = []   # (name, shown, relationship id)
        self.day_zero = datetime(1899, 12, 30)

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _XL + "workbookPr" and attrs.get("date1904") in ("1", "true"):
            self.day_zero = datetime(1904, 1, 1)
        elif tag == _XL + "sheet":
            rid = next((v for k, v in attrs.items() if k.endswith("relationships}id")), "")
            self.sheets.append((attrs.get("name", "")[:60], attrs.get("state", "visible") == "visible", rid))

    def end(self, tag: str) -> None:
        pass

    def chars(self, text: str) -> None:
        pass


class _Targets(_Workbook):
    """xl/_rels/workbook.xml.rels: the part each relationship id is."""

    def __init__(self) -> None:
        self.parts: dict[str, str] = {}

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag.endswith("}Relationship"):
            target = attrs.get("Target", "")
            self.parts[attrs.get("Id", "")] = target.lstrip("/") if target.startswith("/") else "xl/" + target


def _shown_sheets(z: zipfile.ZipFile, names: set[str]) -> tuple[list[tuple[str, str]], datetime]:
    """([(name, part)] of the sheets a person sees, in the order of their tabs, day zero)."""
    book, targets = _Workbook(), _Targets()
    if "xl/workbook.xml" in names:
        _read_part(z, "xl/workbook.xml", book)
    if "xl/_rels/workbook.xml.rels" in names:
        _read_part(z, "xl/_rels/workbook.xml.rels", targets)
    shown = [(name, targets.parts.get(rid, "")) for name, visible, rid in book.sheets if visible]
    return [(name, part) for name, part in shown if part in names and part.startswith("xl/worksheets/")], book.day_zero


def _open_workbook(z: zipfile.ZipFile, names: set[str]) -> tuple[str, list[str], datetime]:
    """(the part to read, the sheets a person sees by name with the one read first, day zero): the
    first tab that isn't hidden; or, when the workbook's parts don't say, the first sheet's part."""
    shown, day_zero = _shown_sheets(z, names)
    if shown:
        return shown[0][1], [name for name, _ in shown], day_zero
    parts = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
    first = "xl/worksheets/sheet1.xml"
    return first if first in names else parts[0] if parts else "", [], day_zero


class _SheetRows:
    """A worksheet's rows, written out as CSV as the parser goes by."""

    def __init__(self, shared: list[str], styles: dict[int, str], digits: int | None, times: bool = False, day_zero: datetime = datetime(1899, 12, 30)) -> None:
        self.shared, self.styles, self.digits, self.times, self.day_zero = shared, styles, digits, times, day_zero
        self.out = io.StringIO()
        self.writer = csv.writer(self.out, lineterminator="\n")
        self.rows = 0
        self.line = 1                              # the line of the text the next row starts on
        self.hidden: set[int] = set()              # the lines of rows Excel hides
        self.row_hidden = False
        self.wide = False                          # something stands past the last column kept
        self.cells: dict[int, str] | None = None   # the row being read
        self.cell: dict[str, str] | None = None    # the cell being read: its attributes
        self.value: list[str] | None = None        # its <v>, the first if there are more
        self.inline: list[str] = []                # its <t>s
        self.in_value = self.in_text = self.size = 0

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _XL + "row":
            if self.rows > MAX_ROWS + 20:
                raise _Enough()
            self.rows += 1
            self.cells = {}
            self.row_hidden = attrs.get("hidden") in ("1", "true")
        elif tag == _XL + "c" and self.cells is not None:
            self.cell, self.value, self.inline, self.size = attrs, None, [], 0
            self.in_value = self.in_text = 0   # a cell inside another's value is not Excel's, and must not add to it
        elif self.cell is not None:
            if tag == _XL + "v" and self.value is None:
                self.value = []
                self.in_value = 1
            elif tag == _XL + "t":
                self.in_text += 1

    def end(self, tag: str) -> None:
        if tag == _XL + "v":
            self.in_value = 0
        elif tag == _XL + "t":
            self.in_text = max(0, self.in_text - 1)
        elif tag == _XL + "c" and self.cell is not None:
            col = _col(self.cell.get("r", ""))
            value = self._cell_value()
            if col < MAX_COLS and self.cells is not None:
                self.cells[col] = value.strip()
            elif col >= MAX_COLS and value.strip():
                self.wide = True
            self.cell = None
        elif tag == _XL + "row" and self.cells is not None:
            if self.cells:
                row = [self.cells.get(i, "") for i in range(max(self.cells) + 1)]
                self.writer.writerow(row)
                if self.row_hidden:
                    self.hidden.add(self.line)
                self.line += 1 + sum(len(re.findall(r"\r\n|\r|\n", cell)) for cell in row)
                if self.out.tell() > MAX_XLSX_TEXT:
                    raise ValueError("too large")
            self.cells = None

    def chars(self, text: str) -> None:
        if self.cell is None or not (self.in_value or self.in_text) or self.size >= MAX_XLSX_CELL:
            return
        text = text[:MAX_XLSX_CELL - self.size]
        self.size += len(text)
        if self.in_value:
            self.value.append(text)
        else:
            self.inline.append(text)

    def _cell_value(self) -> str:
        c, kind = self.cell, self.cell.get("t")
        v = "".join(self.value) if self.value is not None else ""
        if kind == "inlineStr":
            return "".join(self.inline)
        if not v:
            return ""
        if kind == "s":
            return self.shared[int(v)] if int(v) < len(self.shared) else ""
        style = self.styles.get(int(c.get("s", 0) or 0), "") if kind in (None, "n") else ""
        if style == "time" and not self.times:
            style = ""
        if style and re.fullmatch(r"\d+(\.\d+)?([eE][-+]?\d+)?", v):
            if style == "percent":
                return _rounded(str(Decimal(v[:40]) * 100), self.digits) + "%" if self.digits is not None else v
            if style == "time" and float(v) < 367:   # a time of day, or [h]:mm hours past 24
                minutes = round(float(v) * 1440)
                return f"{minutes // 60}:{minutes % 60:02d}"
            try:
                at = self.day_zero + timedelta(days=float(v))
                if self.times and style != "date":
                    at += timedelta(seconds=30)
                    return f"{at:%Y-%m-%d} {at.hour}:{at.minute:02d}"
                return at.strftime("%Y-%m-%d" if self.times else "%m/%d/%Y")
            except OverflowError:  # past the year 9999: not a date, keep the number
                return v
        if self.digits is not None and kind in (None, "n") and re.fullmatch(r"-?\d+(\.\d+)?([eE][-+]?\d+)?", v):
            return _rounded(v, self.digits)
        return v


class _SheetGrid(_SheetRows):
    """A worksheet's rows as cells, each with the row number Excel shows, for a sheet whose figures must
    not be guessed at (sov_sheet.py): a formula with no saved value is said (unsaved, as (row, column)),
    never read as an empty cell, and a TRUE or FALSE is not the number 1 or 0."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.grid: list[tuple[int, list[str]]] = []
        self.unsaved: set[tuple[int, int]] = set()
        self.hidden_rows: set[int] = set()
        self.more = False
        self.at = self.kept = self.next_col = 0
        self.formula = False

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _XL + "row":
            self.more = self.rows > MAX_ROWS + 20
            number = attrs.get("r", "")
            self.at = int(number) if re.fullmatch(r"\d{1,7}", number) else self.at + 1
            self.next_col = 0
        elif tag == _XL + "c":
            self.formula = False
            if not attrs.get("r"):   # a cell may leave its address out: it is the one after the last
                attrs = {**attrs, "r": _letters(self.next_col)}
            self.next_col = _col(attrs["r"]) + 1
        elif tag == _XL + "f":
            self.formula = True
        super().start(tag, attrs)

    def _cell_value(self) -> str:
        if self.cell.get("t") == "b" and self.value:
            return "TRUE" if "".join(self.value).strip() == "1" else "FALSE"
        value = super()._cell_value()
        if self.formula and not value and self.cell.get("t") != "str":   # a formula that gives "" is saved as an empty string
            self.unsaved.add((self.at, _col(self.cell.get("r", ""))))
        return value

    def end(self, tag: str) -> None:
        if tag != _XL + "row" or self.cells is None:
            super().end(tag)
            return
        if self.cells:
            row = [self.cells.get(i, "") for i in range(max(self.cells) + 1)]
            self.kept += sum(len(c) + 1 for c in row)
            if self.kept > MAX_XLSX_TEXT:
                raise ValueError("too large")
            self.grid.append((self.at, row))
            if self.row_hidden:
                self.hidden_rows.add(self.at)
        self.cells = None


MAX_SHEETS_READ = 12             # the most sheets of a workbook looked through for a schedule
MAX_WORKBOOK_XML = 24 * 1024 * 1024   # and the most they may inflate to, together
MAX_WORKBOOK_ELEMENTS = 250_000  # and the elements in them, together: about a second of the server's time. 2,000 rows of a dozen cells have 75,000


def read_grids(data: bytes, sheet: int | None = None) -> dict[str, Any] | None:
    """The sheets a person sees of an Excel file, cell by cell, under read_xlsx's limits: {names: every
    one, sheets: [{at: its place in names, rows: [(row number, cells)], unsaved, hidden, more}]}, all of
    them or only the one asked for. Values are the saved ones, a number to six decimals. None when it
    can't be read; a sheet past the limits is left out of sheets."""
    try:
        if contract_import._zip_directory_size(data) > contract_import.MAX_ZIP_DIRECTORY:
            return None
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            shown, day_zero = _shown_sheets(z, names)
            if not shown:
                part = _open_workbook(z, names)[0]
                if not part:
                    return None
                shown = [("", part)]
            shared, styles, left = _SharedStrings(), _NumberStyles(), [MAX_WORKBOOK_ELEMENTS]
            if "xl/sharedStrings.xml" in names:
                _read_part(z, "xl/sharedStrings.xml", shared, left)
            if "xl/styles.xml" in names:
                _read_part(z, "xl/styles.xml", styles, left)
            out: dict[str, Any] = {"names": [name for name, _ in shown], "sheets": []}
            wanted = range(len(shown))[:MAX_SHEETS_READ] if sheet is None else [sheet] if 0 <= sheet < len(shown) else []
            room = MAX_WORKBOOK_XML
            for at in wanted:
                part = shown[at][1]
                room -= z.getinfo(part).file_size
                if room < 0:
                    break
                grid = _SheetGrid(shared.strings, styles.found(), 6, False, day_zero)
                try:
                    _read_part(z, part, grid, left)
                except ValueError:
                    continue
                out["sheets"].append({"at": at, "rows": grid.grid, "unsaved": grid.unsaved, "hidden": grid.hidden_rows, "more": grid.more, "wide": grid.wide})
            return out
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, EOFError, zlib.error, NotImplementedError, RuntimeError):
        return None


def xlsx_to_csv(data: bytes, digits: int | None = None, times: bool = False) -> str:
    """read_xlsx's text."""
    return read_xlsx(data, digits, times)["text"]


def read_xlsx(data: bytes, digits: int | None = None, times: bool = False) -> dict[str, Any]:
    """The first sheet a person sees of an Excel file as CSV text, read with the standard library (R5-04), under
    the same kind of limits as a Word file (contract_import.docx_text): {text, sheets: the names of the
    sheets that aren't hidden, the one read first, hidden: the lines of the text whose rows Excel hides, as a filter does}.
    Numbers stay as written, or with `digits` are rounded to that many decimals (Excel keeps 0.1 * 3
    as 0.30000000000000004), and a percent keeps its %; a cell in a date format becomes MM/DD/YYYY.
    With `times` a time is written as one, 8:30, not as the part of a day Excel keeps (0.354), and a
    date is YYYY-MM-DD, with its time when it has one, so no order of day and month is in question. Anything unreadable, or past the limits, gives the text ""."""
    nothing: dict[str, Any] = {"text": "", "sheets": [], "hidden": set()}
    try:
        if contract_import._zip_directory_size(data) > contract_import.MAX_ZIP_DIRECTORY:
            return nothing
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            shared = _SharedStrings()
            if "xl/sharedStrings.xml" in names:
                _read_part(z, "xl/sharedStrings.xml", shared)
            styles = _NumberStyles()
            if "xl/styles.xml" in names:
                _read_part(z, "xl/styles.xml", styles)
            sheet, sheets, day_zero = _open_workbook(z, names)
            if not sheet:
                return nothing
            rows = _SheetRows(shared.strings, styles.found(), digits, times, day_zero)
            _read_part(z, sheet, rows)
            return {"text": rows.out.getvalue(), "sheets": sheets, "hidden": rows.hidden}
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, EOFError, zlib.error, NotImplementedError, RuntimeError):
        return nothing


def text_of(ext: str, data: bytes) -> str:
    """A payments file's text: CSV as written, an Excel file's first sheet as CSV."""
    if ext == ".xlsx":
        return xlsx_to_csv(data)
    return data.decode("utf-8-sig", "replace") if ext in {".csv", ".txt"} else ""


def looks_like_payments(text: str) -> int:
    """How many payment rows a file has, when it reads as a payments export; 0 otherwise."""
    return len(parse(text)["rows"]) if text.strip() else 0


def parse(text: str) -> dict[str, Any]:
    """{"rows": [{"line", "date", "ref", "customer", "amount_cents", "memo"}], "warnings": [...]}"""
    unreadable = {"rows": [], "warnings": ["The file couldn't be read. Save it again as CSV (UTF-8) and add it again."]}
    # A NUL byte means a UTF-16 or binary file. Newer Pythons' csv reads it without complaint, so
    # it is checked here rather than left to csv.Error, the same on every version.
    if "\x00" in (text or ""):
        return unreadable
    try:
        rows = list(csv.reader(io.StringIO(text or "")))[: MAX_ROWS + 20]
    except csv.Error:  # one cell over 128 KB
        return unreadable
    header_at, cols = None, {}
    for n, row in enumerate(rows[:20]):
        found = {}
        for i, cell in enumerate(row):
            key = cell.strip().lower()
            for name, spellings in COLUMNS.items():
                if key in spellings and name not in found:
                    found[name] = i
        if "amount" in found and ("customer" in found or "ref" in found):
            header_at, cols = n, found
            break
    if header_at is None:
        warning = "No header row with an Amount column and a Customer or Num column was found."
        # Name what the file does have, so the person can rename a column or export another report.
        seen = next(([c.strip() for c in row if c.strip()] for row in rows[:20] if sum(1 for c in row if c.strip()) >= 2), [])
        if seen:
            warning += f" The columns seen: {', '.join(seen[:12])}."
        return {"rows": [], "warnings": [warning]}
    out, warnings = [], []
    for n, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        get = lambda name: row[cols[name]].strip() if name in cols and cols[name] < len(row) else ""
        if not any(c.strip() for c in row):
            continue
        kind = get("type")
        if kind and _norm(kind) not in MONEY_IN and not any(_norm(c).startswith("total") for c in row):
            warnings.append(f"Line {n}: skipped, {'an' if kind[:1].lower() in 'aeiou' else 'a'} {kind} is not money received.")
            continue
        amount = _cents(get("amount"))
        if amount is None:
            if get("customer") or get("ref"):
                warnings.append(f"Line {n}: skipped, the amount {get('amount')!r} isn't a number.")
            continue
        if amount <= 0:
            warnings.append(f"Line {n}: skipped, {get('amount')} is not money received.")
            continue
        # Report totals: a "Total" cell anywhere, or no date, customer or number at all.
        if any(_norm(c).startswith("total") for c in row) or not (get("date") or get("customer") or get("ref")):
            continue
        when = _date(get("date"))
        if get("date") and not when:
            warnings.append(f"Line {n}: the date '{get('date')[:40]}' wasn't read; this payment will be dated today unless you fix the cell.")
        out.append({"line": n, "date": when, "ref": get("ref")[:60], "customer": get("customer")[:120],
                    "amount_cents": amount, "memo": get("memo")[:200]})
    return {"rows": out[:MAX_ROWS], "warnings": warnings[:50]}


def _same(cust: str, payer: str) -> bool:
    """A report's customer names this payer: one normalized name holds the other's whole words
    ("Northline GC Inc" and "Northline GC"; not "Grace Roofing" and "Ace Roofing")."""
    return bool(cust and payer) and (f" {payer} " in f" {cust} " or f" {cust} " in f" {payer} ")


LATE_DAYS = domain.LATE_DAYS
NEAR_DAYS = domain.NEAR_DAYS   # a payment with no number keyed in this many days from the books' date is the same one


def _day(payment: dict[str, Any]) -> str:
    return str(payment.get("matched_at") or "")[:10]


def _ordinal(day: str | None) -> int | None:
    try:
        return date.fromisoformat(day or "").toordinal()
    except ValueError:
        return None


def _facts(row: dict[str, Any]) -> dict[str, Any]:
    return domain.pay_facts(ref="" if row.get("no_number") else row["ref"], cents=row["amount_cents"], day=row["date"], qbo_id=row.get("qbo_id"))


class _Recorded:
    """Payments recorded here (or taken off), each read once (domain/samepay.py), and which of them a
    row could be, by amount, number, words or day, so a long file against years of payments is quick."""

    def __init__(self, money: Any, names: dict[str, str]):
        self.all: list[tuple] = []   # (job, payment, client, facts, as recorded: not as QuickBooks shows it now, the money)
        self.days: list[int | None] = []
        self.at: dict[Any, list[int]] = {}
        for m in money:
            j, q = m["job"], m["payment"]
            for p in domain.as_now(q):
                facts = {**m["facts"], "cents": p["amount_cents"]}
                n = len(self.all)
                self.all.append((j, p, names.get(j.get("payer_id"), ""), facts, p is q, m))
                day = _ordinal(facts["day"])
                self.days.append(day)
                for key in (("cents", facts["cents"], day), *(("number", x) for x in facts["numbers"]), ("ref", facts["ref"]), *([("none", facts["day"])] if not facts["ref"] else []),
                            *([("undated", facts["cents"])] if facts["ended"] and not day else []), *(["totals"] if facts["totals"] else [])):
                    self.at.setdefault(key, []).append(n)

    def like(self, mine: dict[str, Any], cust: str) -> list[tuple]:
        """Those a row could be, in the order recorded, each with whether it is the row's client's,
        how it is that payment (samepay.py) and how many days apart. Far from its day, only one of
        its number or its words is looked at."""
        day = _ordinal(mine["day"])
        keys = [*(("cents", mine["cents"], day + n) for n in (range(-LATE_DAYS, LATE_DAYS + 1) if day else ())), *(("number", x) for x in mine["numbers"]), *([("ref", mine["ref"])] if mine["ref"] else []), ("none", mine["day"]), ("undated", mine["cents"]), "totals"]
        found = sorted({n for key in keys for n in self.at.get(key, ())})
        out = []
        for n in found:
            theirs, when = self.all[n][3], self.days[n]
            gap = abs(day - when) if day and when else None
            alike = gap is None or gap <= LATE_DAYS or theirs["totals"] or theirs["cents"] == mine["cents"] and theirs["numbers"] == mine["numbers"]
            *known, money = self.all[n]
            out.append((*known, not cust or _same(cust, self.all[n][2]), domain.same_payment(mine, theirs) if alike else "", gap or 0, money))
        return out


def _key(p: dict[str, Any]) -> Any:
    return (p.get("invoice_id"), p["id"]) if p.get("id") else id(p)   # a payment's id is its job's own


STAGES = ("one", "split", "same", "doubt", *range(NEAR_DAYS + 1), "typo", "other", "far", "late", "early", "undated", "totals")
ORDER = {how: n for n, how in enumerate(domain.LIKE)}   # the surest way of being alike first
AGAIN = STAGES[2:-3] + ("undated", "totals")   # what a row can share with another row's guess (propose)


def _already(row: dict[str, Any], mine: dict[str, Any], among: list[tuple], used: dict[Any, str], stage: str | int, own: bool, named: bool) -> tuple[list[tuple], bool] | None:
    """The recorded payment (or the parts of a split one) this row already is, and whether that is
    sure, or None; what it finds is marked used. A check number is only unique per client: two
    clients can both send check 1001, so without a client column the number alone decides, to stay on
    the safe side. The surest first, in the order of STAGES:
      "one"    a single payment: its check number, or its words (or none) and its very day
      "split"  the parts of a split one, and a check typed here with no number on its day
      "same"   the same number and amount, up to three weeks apart: nearer to it than a row of another amount
      "doubt"  a check number that agrees in part, or with another amount
      0 to 7   the same amount, so many days apart
      "typo", "other"  the same amount days apart at most, under a number one slip away, or another
      "far"    the same number and amount long before or after: an ACH can carry one number every month
      "late"   the same amount, dated here up to three weeks after the row: typed late with the form's own date
      "early"  the same, dated here before the row, for a row that names no pay app
      "undated", "totals"  what was entered with Earlier pay apps, with no date paid or as totals to date
    Which of them count for a row that names a pay app, and for one that names none, is samepay.LIKE's.
    own: those looked at are on a pay app the row names; named: it names one, so a payment on another
    is never surely this one. A row that names none is matched by its amount alone, so any payment
    recorded for that amount in those days could be it, whatever words or number each has."""
    qid, number = row.get("qbo_id") or "", "" if row.get("no_number") else row["ref"]
    amount, day, cust = row["amount_cents"], row["date"], row["customer"]
    word = bool(number) and not mine["numbers"]
    free = [x for x in among if not (qid and x[1].get("qbo_payment_id"))   # its own parts are counted by its id (qbo.propose), another's are not this one
            and (_key(x[1]) not in used or stage == "doubt" and qid and used[_key(x[1])] == qid)]   # a check typed whole is each part QuickBooks has of it

    def take(found: list[tuple], sure: bool = True) -> tuple[list[tuple], bool]:
        used.update((_key(x[1]), "" if sure else qid) for x in found)
        return found, sure and (own or not named or len(found) > 1)

    def names_it(x: tuple) -> bool:
        return domain.what_to_do("named" if named else "unnamed", x[6], own) in ("link", "name")

    def the_same(x: tuple) -> bool:
        return x[3]["ref"] == mine["ref"] if word else x[3]["numbers"] == mine["numbers"]

    ours = [x for x in free if x[5]]
    if stage == "one":
        for x in ours:
            theirs = x[3]
            if theirs["cents"] != amount:
                continue
            if number and not day:
                sure = theirs["ref"] == mine["ref"]
            elif number and not word:
                sure = x[6] == "number" or not theirs["day"] and theirs["ref"] == mine["ref"]
            else:
                sure = bool(day) and theirs["ref"] == mine["ref"] and theirs["day"] == day and theirs["numbers"] == mine["numbers"]   # typed with none, QuickBooks may have had one since
            if sure:
                return take([x])
        return None
    if stage == "split":
        if number:
            parts = [x for x in ours if the_same(x) and x[4] and (not word or not day or x[3]["day"] == day)]
            rest = [x for x in free if not x[5] and the_same(x) and x[4] and x[3]["rest"] and (not word or not day or x[3]["day"] == day)]
            if parts and len(parts + rest) > 1 and sum(x[3]["cents"] for x in parts + rest) == amount \
                    and (word or not day or all(x[7] <= NEAR_DAYS for x in parts + rest)):
                return take(parts + rest)
        if not day or number and not cust:
            return None
        # The same payment keyed in here with no number typed (manual-N): its client, amount and day
        # stand in for the number. Split over two pay apps, the rest may be on another client's job.
        today = [x for x in free if not x[3]["ref"] and x[3]["day"] == day and x[3]["numbers"] <= mine["numbers"]]
        one = next((x for x in today if x[5] and x[3]["cents"] == amount), None)
        if one:
            return take([one])
        pair = next(([a, b] for a in today if a[5] for b in today if b[1] is not a[1] and a[3]["cents"] + b[3]["cents"] == amount), None)
        return take(pair) if pair else None
    if not day:
        return take([x], False) if stage == "far" and number and not word and (x := next((x for x in ours if the_same(x)), None)) else None
    found = []
    for x in ours:
        how, gap = x[6], x[7]
        if not names_it(x):
            continue
        if stage == "doubt":
            fits = how in ("maybe", "amount")
        elif stage in ("same", "far"):
            fits = how == "far" and (stage == "far" or gap <= LATE_DAYS)
        elif stage in ("typo", "other"):
            fits = how == stage
        elif stage in ("late", "early"):
            fits = how in domain.WEEKS and (x[3]["day"] > day) == (stage == "late")
        elif stage in ("undated", "totals"):
            fits = how == stage
        else:
            fits = how in ("day", "half") and gap == stage
        if fits:
            found.append((gap, bool(x[3]["numbers"]) != bool(mine["numbers"]), len(found), x))
    if found and stage == "totals":
        return [min(found)[3]], False   # several checks came in it, so it isn't used up
    return take([min(found)[3]], False) if found else None


def _off_by_number(mine: dict[str, Any], gone: list[tuple], live: list[tuple]) -> dict[str, Any] | None:
    """The payment taken off that a row is, by its check number and amount, unless one still recorded
    is that check. A check split over pay apps is all its parts, recorded and taken off."""
    if not mine["numbers"] or not mine["day"]:
        return None

    def parts(among: list[tuple]) -> list[dict[str, Any]]:
        return [p for _j, p, _name, theirs, _now, ours, _how, gap, _money in among if theirs["numbers"] == mine["numbers"] and not (mine["id"] and theirs["id"])
                and (theirs["rest"] or ours) and gap <= NEAR_DAYS]

    def adds_up(among: list[dict[str, Any]], must: list[dict[str, Any]]) -> dict[str, Any] | None:
        """One of `must` in some of `among` that come to the row's amount, the fewest first."""
        for size in range(1, len(among) + 1):
            for some in itertools.combinations(among, size):
                found = next((p for p in some if any(p is m for m in must)), None)
                if found and sum(p["amount_cents"] for p in some) == mine["cents"]:
                    return found
        return None

    off = parts(gone)[:6]
    on = parts(live)[:6] if off else []
    return None if not off or adds_up(on, on) else adds_up(on + off, off)


def propose(state: dict[str, Any], rows: list[dict[str, Any]], here: Any = ()) -> list[dict[str, Any]]:
    """A proposed pay app for each row, and why. Changes nothing. here: the rows, by place, that
    are recorded by their QuickBooks id (qbo.propose), so they are no other payment. A row can carry
    `part`, the pay app QuickBooks has it on, or `leave`, why none is picked for it (qbo.propose)."""
    payers = {p["id"]: p for p in state.get("payers", [])}
    open_apps = []
    for job in state.get("jobs", []):
        if job.get("closed"):
            continue
        for inv in job.get("invoices", []):
            if inv.get("status") in domain.OPEN_FOR_PAYMENT:
                paid = sum(p["amount_cents"] for p in job.get("payments", []) if p.get("invoice_id") == inv["id"])
                open_apps.append((job, inv, inv["amount_cents"] - paid))
    names_of = {i: _norm(p.get("name", "")) for i, p in payers.items()}
    on_app = {i["id"]: i.get("number") for j in state.get("jobs", []) for i in j.get("invoices", [])}
    apps_of: dict[str, list[tuple]] = {}
    for job in state.get("jobs", []):
        for inv in job.get("invoices", []):
            apps_of.setdefault(inv.get("number") or "", []).append((job, inv))

    def not_open(number: str) -> str:
        """Why a pay app a row names takes no payment here, in words."""
        job, inv = next((x for x in reversed(apps_of[number]) if x[1].get("status") != "void"), apps_of[number][-1])   # the number of one deleted is used again
        status = inv.get("status")
        return f"{number} " + ("was pulled back or deleted here" if status == "void" else "is on a finished job" if job.get("closed")
                               else "is back to a draft for revision" if status in domain.DRAFT_STATUSES and inv.get("revisions") else "is a draft here, not sent yet" if status in domain.DRAFT_STATUSES
                               else "was settled with a short pay here" if inv.get("short_pay_cents") else "is already paid here")

    all_money = list(domain.recorded_money(state))
    recorded = _Recorded((m for m in all_money if not m["off"]), names_of)

    def choice(job: dict[str, Any], inv: dict[str, Any], owed: int) -> dict[str, Any]:
        return {"job_id": job["id"], "job": job["name"], "invoice_id": inv["id"], "number": inv["number"], "owed_cents": owed}

    # A payment a person took off (domain/takeoff.py) and the books still show: never ticked for them.
    # By its QuickBooks id or its check number it is known before any row is taken for a payment
    # still recorded: the check that bounced isn't the one that replaced it.
    gone = _Recorded((m for m in all_money if m["off"] and not m["again"]), names_of)
    ours = {number for number in on_app.values() if number}
    names = [{on_app.get(row["part"])} if row.get("part") else set(PAYAPP_RE.findall(f"{row['memo']} {row['ref']}")) for row in rows]
    facts = [_facts(row) for row in rows]
    custs = [_norm(row["customer"]) for row in rows]
    live_like = [[] if n in here else recorded.like(facts[n], custs[n]) for n in range(len(rows))]
    gone_like = [[] if n in here else gone.like(facts[n], custs[n]) for n in range(len(rows))]

    def of(among: list, n: int, own: bool) -> list:
        return [x for x in among if on_app.get(x[1].get("invoice_id")) in names[n]] if own else among

    by_id: dict[str, list[dict[str, Any]]] = {}
    for x in gone.all:
        if x[1].get("qbo_payment_id"):
            by_id.setdefault(x[1]["qbo_payment_id"], []).append(x[1])
    # Of a part of a QuickBooks payment, only what is on its own pay app can be the part taken off.
    taken_as: list[dict[str, Any] | None] = [None if n in here else _off_by_number(facts[n], *(of(among, n, bool(rows[n].get("part"))) for among in (gone_like[n], live_like[n])))
                                             for n in range(len(rows))]
    numbered = {_key(p) for p in taken_as if p}
    for n, row in enumerate(rows):   # one only guessed to be this payment (qbo_by_day) may be another row's by its number
        off = next((p for p in reversed(by_id.get(row.get("qbo_id") or "", [])) if not row.get("part") or p.get("invoice_id") == row["part"]), None)
        if off and n not in here and not (off.get("qbo_by_day") and _key(off) in numbered):
            taken_as[n] = off

    # Which recorded payment each row already is: each one stands for one row only, the surest first
    # and then the nearest day, so one payment keyed in by hand doesn't hide a second. Every row
    # takes its own payment before any row takes two as a split, whatever the row order, and one on
    # the pay app the row names comes before one on another.
    turns = [(stage, own) for stage in STAGES for own in (True, False)]

    def look(among: list[list], used: dict[Any, str], done: list) -> list[tuple[list[tuple], bool] | None]:
        seen: list[tuple[list[tuple], bool] | None] = [None] * len(rows)
        waiting = [n for n in range(len(rows)) if among[n] and not done[n]]
        for stage, own in turns:
            for n in waiting:
                some = of(among[n], n, own)
                if some:
                    seen[n] = _already(rows[n], facts[n], some, used, stage, own, bool(names[n] & ours))
            waiting = [n for n in waiting if seen[n] is None]
            if (stage, own) == ("split", False):   # from here on only what is like it in one of the ways
                among = [[x for x in like if x[6] or not rows[n]["date"]] for n, like in enumerate(among)]
                waiting = [n for n in waiting if among[n]]
        # One taken by another row on a guess only can as well be this row's, so it is named here too: neither is ticked.
        # Not one dated before the row ("early"): last month's, typed late, is that by last month's row.
        guessed = {_key(x[1]) for found in seen if found and not found[1] for x in found[0]}
        free = {key: by for key, by in used.items() if key not in guessed}
        for n in waiting if guessed else ():
            seen[n] = next(filter(None, (_already(rows[n], facts[n], some, dict(free), stage, own, bool(names[n] & ours))
                                         for stage in AGAIN for own in (True, False) for some in [of(among[n], n, own)] if some)), None)
        return seen

    seen_as = look(live_like, {}, taken_as)
    # The payments recorded that some row here is, or is near the day of: they are that row's, not another's (qbo_sync.left_over).
    # One weeks away counts only against a likeness that is weeks apart too.
    stands = {_key(x[1]): x[6] not in domain.WEEKS for found in seen_as if found for x in found[0]}
    # The rest of what was taken off is found the way a recorded one is; the pay apps stay to pick from.
    maybe_off = [False] * len(rows)
    for n, found in enumerate(look(gone_like, {_key(p): "" for p in taken_as if p}, [a or b for a, b in zip(seen_as, taken_as)])):
        if found:
            taken_as[n], maybe_off[n] = found[0][0][1], found[0][0][6] in ("typo", "other", "far", *domain.WEEKS)

    out = []
    for n, row in enumerate(rows):
        result = {**row, "status": "no match", "reason": "No open pay app has this number, or this client and amount.",
                  "job_id": None, "invoice_id": None, "number": None, "candidates": []}
        cust, named = custs[n], names[n]
        found, sure = seen_as[n] or ([], False)
        seen, like, kind = (found[0][0], found[0][1], found[0][8]["kind"]) if found else (None, {}, "")
        on_it = "as retainage on" if kind == "retainage" else "on"
        who = f" from {row['customer']}" if row["customer"] else ""
        # One number and amount far apart, on the pay app the row names, with nothing owed on it any more: no second one fits there.
        late = bool(seen) and not sure and on_app.get(like.get("invoice_id")) in named and found[0][6] == "far" \
            and not any(i["id"] == like["invoice_id"] for _j, i, _r in open_apps)
        if seen and (sure or late):
            if row["ref"] and not row.get("no_number"):
                what = "Check" if row["ref"].isdigit() else "Payment"
                reason = f"{what} {row['ref']}{who} for {domain.money(row['amount_cents'])} is already recorded {on_it} {seen['name']}."
            else:
                reason = f"A payment{who} for {domain.money(row['amount_cents'])} on {row['date']} is already recorded {on_it} {seen['name']}."
            result.update(status="already recorded", reason=f"{reason} It is dated {_day(like)} here." if late else reason)
            out.append(result)
            continue
        fits = [(j, i, r) for j, i, r in open_apps if (i["id"] == row["part"] if row.get("part") else i["number"] in named)]
        known = sorted(named & ours)   # one back to a draft, or paid, counts too: a part of the payment may be its
        hit = fits[0] if len(fits) == 1 and (row.get("part") or len(known) == 1) and not row.get("leave") else None
        reason, same = None, []
        if row.get("leave"):
            result["reason"] = row["leave"]
        elif hit and row.get("part"):
            reason = f"QuickBooks has {'this much of it' if row['amount_cents'] != row.get('qbo_total_cents') else 'it'} on {hit[1]['number']}."
        elif row.get("part"):
            result["reason"] = f"QuickBooks has {'this much of it' if row['amount_cents'] != row.get('qbo_total_cents') else 'it'} on {on_app[row['part']]}, and {not_open(on_app[row['part']])}."
        elif fits and len(known) > 1:   # how much of it is each one's isn't in the file
            result.update(status="pick one", reason=f"It names {' and '.join(known)}. Pick one if all of it is for that one. If not, record each part with Record a payment.")
        elif hit:
            reason = f"The memo or number names {hit[1]['number']}."
        elif known:   # its own words say whose it is, so no other pay app is picked for its amount
            result["reason"] = f"{'. '.join(not_open(number) for number in known)}. Pick a pay app only if this payment is for that one."
        else:
            same = [(j, i, r) for j, i, r in open_apps
                    if r == row["amount_cents"] and cust and _same(cust, names_of.get(j.get("payer_id"), ""))]
            if len(same) == 1 and row["date"] and row["date"] < domain.sent_day(same[0][1]):
                # Money that came in before it went out paid something else: one entered with Earlier pay apps, say.
                early = same[0][1]
                result["reason"] = f"It is dated before {early['number']} was sent on {domain._day_words(domain.sent_day(early))}, so it isn't picked for it. If it is for that one, pick it."
            elif len(same) == 1:
                hit, reason = same[0], f"Same client and exactly the {domain.money(row['amount_cents'])} still owed."
            elif len(same) > 1:
                result.update(status="pick one", reason=f"{len(same)} open pay apps for this client are for this amount. Pick one.")
        if known and not seen and not taken_as[n]:
            # It names a pay app, so it isn't unticked for this. One recorded elsewhere that no row here is can be the same money all the same.
            others = [(ORDER[x[6]], x[7], k, x) for k, x in enumerate(live_like[n]) if x[5] and not (_key(x[1]) in stands and (stands[_key(x[1])] or x[6] in domain.WEEKS))
                      and domain.what_to_do("named", x[6], on_app.get(x[1].get("invoice_id")) in known) == "note"]
            if others:
                words = domain.money_words(min(others)[3][8])
                if hit and row["amount_cents"] <= hit[2]:
                    reason = f"{reason} {words}. Untick this one if it is the same money."
                else:   # too much, or one to pick: on its own, so it stays when the row is split (payimport.js)
                    result["also"] = f"{words}. Leave this one out if it is the same money."
        if row.get("note") and reason:
            reason = f"{reason} {row['note']}"
        result["told"] = bool(seen or taken_as[n])   # a payment named: picking a pay app says it is another one
        if seen:
            # Recorded on another date, pay app or number (keyed in by hand, say): maybe this payment, so
            # nothing is ticked, and the pay apps stay to pick from if it is another one.
            hit, same = None, []
            on = f", {on_app[like['invoice_id']]}" if on_app.get(like.get("invoice_id")) else ""
            dated = " with no date paid" if like.get("undated") else f" dated {_day(like)}" if _day(like) else ""
            result.update(status="no match", reason=f"{domain.money_words(found[0][8])}. If it isn't, pick its pay app." if kind == "totals" else
                                                    f"A payment{who} for {domain.money(like['amount_cents'])}{dated} is already "
                                                    f"recorded {on_it} {seen['name']}{on}. If this is a different payment, pick its pay app.")
        if taken_as[n]:
            off, hit, same = taken_as[n], None, []
            result.update(status="no match", reason=f"This may be the payment {off['taken_off_by']} took off {off['number']} on {domain._day_words(off['taken_off_at'])}: "
                                                    f"{off['taken_off_reason']}. If it is another one, pick its pay app." if maybe_off[n] else f"{off['taken_off_by']} took this payment off {off['number']} on {domain._day_words(off['taken_off_at'])}: "
                                                    f"{off['taken_off_reason']}. Pick a pay app only to record it again.")
        # The pay apps a person can pick from: the ones that fit, then this customer's, then the rest.
        mine = [(j, i, r) for j, i, r in open_apps if cust and _same(cust, names_of.get(j.get("payer_id"), ""))]
        ordered = (same if len(same) > 1 else fits) + mine + open_apps
        seen_ids: set[str] = set()
        for j, i, r in ordered:
            if i["id"] not in seen_ids and len(seen_ids) < MAX_CANDIDATES:
                seen_ids.add(i["id"])
                result["candidates"].append(choice(j, i, r))
        if hit:
            job, inv, remaining = hit
            if known:
                result["named_id"] = inv["id"]
            if row["amount_cents"] > remaining:
                # Nothing is picked: the person can record what is owed and place the rest (R5-03).
                result.update(status="too much", split=choice(job, inv, remaining),
                              reason=f"{domain.money(row['amount_cents'])} is more than the {domain.money(remaining)} owed on {inv['number']}.")
            else:
                result.update(status="match", reason=reason, job_id=job["id"], job=job["name"], invoice_id=inv["id"], number=inv["number"])
        out.append(result)
    return out
