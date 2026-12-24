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
from datetime import datetime, timedelta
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


def _col(ref: str) -> int:
    """The column number of a cell reference ("A1" is 0), or MAX_COLS for one past the limit."""
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "").group(0):
        n = n * 26 + ord(ch) - 64
        if n > MAX_COLS:
            return MAX_COLS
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
                out["sheets"].append({"at": at, "rows": grid.grid, "unsaved": grid.unsaved, "hidden": grid.hidden_rows, "more": grid.more})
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


NEAR_DAYS = domain.NEAR_DAYS   # a payment with no number keyed in this many days from the books' date is the same one


def _day(payment: dict[str, Any]) -> str:
    return str(payment.get("matched_at") or "")[:10]


_apart = domain.days_apart


def _facts(row: dict[str, Any]) -> dict[str, Any]:
    return domain.pay_facts(ref="" if row.get("no_number") else row["ref"], cents=row["amount_cents"], day=row["date"], qbo_id=row.get("qbo_id"))


def _made_up(payment: dict[str, Any]) -> bool:
    """Recorded with no number or word: Duracash's manual-N, or a QuickBooks payment's "QBO <id>"."""
    return not domain.pay_facts(payment)["ref"]


def _already(row: dict[str, Any], recorded: list, used: set[int], stage: str) -> tuple[dict[str, Any], str, int] | None:
    """(job, day, cents) of the recorded payment (or the parts of a split one) this row already is, or
    None; what it finds is marked used. `day` is "" when it is surely this row. Stage "one" looks
    for a single payment, "split" also for the parts of a split one, and "near" for a payment of
    the same amount dated a few days apart, which may be this one, and `day` is its date."""
    near = stage == "near"
    cust, qid = _norm(row["customer"]), row.get("qbo_id") or ""
    amount, day = row["amount_cents"], row["date"]

    def free(p: dict[str, Any]) -> bool:
        # A QuickBooks payment's own parts are counted by its id (qbo.propose), another's are not this one.
        return id(p) not in used and not (qid and p.get("qbo_payment_id"))

    def take(found: list, when: str = "") -> tuple[dict[str, Any], str, int]:
        used.update(id(p) for _, p in found)
        return found[0][0], when, sum(p["amount_cents"] for _, p in found)

    def nearest(found: list) -> tuple[dict[str, Any], str, int] | None:
        close = sorted(((gap, n, j, p) for n, (j, p) in enumerate(found) if p["amount_cents"] == amount
                        for gap in [_apart(_day(p), day)] if gap is not None and gap <= NEAR_DAYS), key=lambda t: t[:2])
        return take([close[0][2:]], _day(close[0][3])) if close else None

    number = "" if row.get("no_number") else row["ref"]
    if number:
        # A check number is only unique per customer: two customers can both send check 1001.
        # Without a customer column the number alone decides, to stay on the safe side. One check
        # can pay two jobs, so the amount must agree too (the parts of a split add up to it, its
        # rest on any job), and a word used for every payment, like ACH, needs the same day.
        # The number is read as everywhere (domain/samepay.py): "CHK 2207" and 002207 are check 2207.
        mine = _facts(row)
        word = not mine["numbers"]
        reads = {id(p): domain.pay_facts(p) for _, p, _ in recorded}

        def the_same(p: dict[str, Any]) -> bool:
            return reads[id(p)]["ref"] == mine["ref"] if word else reads[id(p)]["numbers"] == mine["numbers"]

        same = [(j, p) for j, p, name in recorded if free(p) and the_same(p) and (not cust or _same(cust, name))]
        # The same check keyed in here with no number typed (manual-N): its customer, amount and
        # day stand in for the number, once the rows with no number have taken theirs (stage one).
        typed_none = None if stage == "one" or not day or not cust else _unnumbered(recorded, free, take, nearest, cust, amount, day, "one" if stage == "split" else stage)
        if near:
            # Not surely this one, so it is named: a word days apart, the number with another amount
            # or a far day, or numbers that agree in part.
            like = [(j, p) for j, p, name in recorded if free(p) and (not cust or _same(cust, name))
                    and (domain.same_payment(mine, reads[id(p)]) in ("maybe", "amount") or not day and not word and the_same(p))]
            return (nearest(same) if word and day else take(like[:1], _day(like[0][1])) if like else None) or typed_none
        if word and day:
            same = [(j, p) for j, p in same if _day(p) == day]
        # Written the same way it is that check whatever the day; else days apart at most.
        one = next(((j, p) for j, p in same if p["amount_cents"] == amount and (word or p["reference"] == number or domain.same_payment(mine, reads[id(p)]) == "number")), None)
        if one:
            return take([one])
        if stage == "one":
            return None
        rest = [(j, p) for j, p, _ in recorded if free(p) and the_same(p) and reads[id(p)]["rest"] and not any(p is q for _, q in same)
                and (not word or not day or _day(p) == day)]
        parts = same + rest
        return take(parts) if same and len(parts) > 1 and sum(p["amount_cents"] for _, p in parts) == amount else typed_none
    if not day:
        return None
    # No number (an ACH, say): recorded with a made-up reference, so the same customer, amount and
    # day stand in for it, and the same file read again stays harmless.
    return _unnumbered(recorded, free, take, nearest, cust, amount, day, stage)


def _unnumbered(recorded: list, free, take, nearest, cust: str, amount: int, day: str, stage: str) -> tuple[dict[str, Any], str, int] | None:
    near = stage == "near"
    loose = [(j, p, name) for j, p, name in recorded if free(p) and _made_up(p)]
    mine = [(j, p) for j, p, name in loose if not cust or _same(cust, name)]
    if near:
        return nearest(mine)
    today = [(j, p) for j, p in mine if _day(p) == day]
    one = next(((j, p) for j, p in today if p["amount_cents"] == amount), None)
    if one:
        return take([one])
    if stage == "one":
        return None
    # Split over two pay apps: the rest may be on another customer's job, recorded the same day.
    rest = [(j, p) for j, p, _ in loose if _day(p) == day]
    pair = next(([a, b] for a in today for b in rest if b[1] is not a[1] and a[1]["amount_cents"] + b[1]["amount_cents"] == amount), None)
    return take(pair) if pair else None


def _off_by_number(row: dict[str, Any], gone: list, live: list) -> dict[str, Any] | None:
    """The payment taken off that a row is, by its check number and amount, unless one still recorded
    is that check. A check split over pay apps is all its parts, recorded and taken off."""
    mine, cust = _facts(row), _norm(row["customer"])
    if not mine["numbers"] or not mine["day"]:
        return None

    def parts(among: list) -> list[dict[str, Any]]:
        out = []
        for _j, p, name in among:
            theirs = domain.pay_facts(p)
            if theirs["numbers"] == mine["numbers"] and not (mine["id"] and theirs["id"]) and (theirs["rest"] or not cust or _same(cust, name)) \
                    and (domain.days_apart(theirs["day"], mine["day"]) or 0) <= NEAR_DAYS:
                out.append(p)
        return out

    def adds_up(among: list[dict[str, Any]], must: list[dict[str, Any]]) -> dict[str, Any] | None:
        """One of `must` in some of `among` that come to the row's amount, the fewest first."""
        for size in range(1, len(among) + 1):
            for some in itertools.combinations(among, size):
                found = next((p for p in some if any(p is m for m in must)), None)
                if found and sum(p["amount_cents"] for p in some) == mine["cents"]:
                    return found
        return None

    on, off = parts(live)[:6], parts(gone)[:6]
    return None if adds_up(on, on) else adds_up(on + off, off)


def propose(state: dict[str, Any], rows: list[dict[str, Any]], here: Any = ()) -> list[dict[str, Any]]:
    """A proposed pay app for each row, and why. Changes nothing. here: the rows, by place, that
    are recorded by their QuickBooks id (qbo.propose), so they are no other payment."""
    payers = {p["id"]: p for p in state.get("payers", [])}
    open_apps = []
    for job in state.get("jobs", []):
        if job.get("closed"):
            continue
        for inv in job.get("invoices", []):
            if inv.get("status") in domain.OPEN_FOR_PAYMENT:
                paid = sum(p["amount_cents"] for p in job.get("payments", []) if p.get("invoice_id") == inv["id"])
                open_apps.append((job, inv, inv["amount_cents"] - paid))
    recorded = [(j, p, _norm(payers.get(j.get("payer_id"), {}).get("name", "")))
                for j in state.get("jobs", []) for q in j.get("payments", []) if q.get("reference") for p in domain.as_now(q)]
    def choice(job: dict[str, Any], inv: dict[str, Any], owed: int) -> dict[str, Any]:
        return {"job_id": job["id"], "job": job["name"], "invoice_id": inv["id"], "number": inv["number"], "owed_cents": owed}

    # A payment a person took off (domain/takeoff.py) and the books still show: never ticked for them.
    # By its QuickBooks id or its check number it is known before any row is taken for a payment
    # still recorded: the check that bounced isn't the one that replaced it.
    gone = [(j, p, _norm(payers.get(j.get("payer_id"), {}).get("name", ""))) for j, q in domain.taken_off(state) if q.get("reference") for p in domain.as_now(q)]
    by_id = {p["qbo_payment_id"]: p for _j, p, _name in gone if p.get("qbo_payment_id")}
    taken_as: list[dict[str, Any] | None] = [None if n in here else _off_by_number(row, gone, recorded) for n, row in enumerate(rows)]
    numbered = {id(p) for p in taken_as if p}
    for n, row in enumerate(rows):   # one only guessed to be this payment (qbo_by_day) may be another row's by its number
        off = by_id.get(row.get("qbo_id") or "")
        if off and n not in here and not (off.get("qbo_by_day") and id(off) in numbered):
            taken_as[n] = off

    # Which recorded payment each row already is: each one stands for one row only, the same day
    # first and then a few days apart, so one payment keyed in by hand doesn't hide a second.
    # Every row takes its own payment before any row takes two as a split, whatever the row order.
    used: set[int] = set()
    seen_as: list[tuple[dict[str, Any], str, int] | None] = [None] * len(rows)
    # A payment on the pay app the row names comes before one on another.
    on_app = {i["id"]: i.get("number") for j in state.get("jobs", []) for i in j.get("invoices", [])}
    names = [set(PAYAPP_RE.findall(f"{row['memo']} {row['ref']}")) for row in rows]

    def of(among: list, n: int, own: bool) -> list:
        return [x for x in among if on_app.get(x[1].get("invoice_id")) in names[n]] if own else among

    turns = [(stage, own) for stage in ("one", "split", "near") for own in (True, False)]
    for stage, own in turns:
        for n, row in enumerate(rows):
            if seen_as[n] is None and not taken_as[n] and n not in here:
                seen_as[n] = _already(row, of(recorded, n, own), used, stage)

    # The rest of what was taken off is found the way a recorded one is; the pay apps stay to pick from.
    used_off: set[int] = {id(p) for p in taken_as if p}
    for stage, own in turns if gone else ():
        for n, row in enumerate(rows):
            if not seen_as[n] and not taken_as[n] and n not in here:
                before = set(used_off)
                if _already(row, of(gone, n, own), used_off, stage):
                    taken_as[n] = next(p for _j, p, _name in gone if id(p) in used_off - before)

    out = []
    for n, row in enumerate(rows):
        result = {**row, "status": "no match", "reason": "No open pay app has this number, or this client and amount.",
                  "job_id": None, "invoice_id": None, "number": None, "candidates": []}
        cust = _norm(row["customer"])
        seen, maybe, like_cents = seen_as[n] or (None, "", 0)
        who = f" from {row['customer']}" if row["customer"] else ""
        if seen and not maybe:
            if row["ref"] and not row.get("no_number"):
                what = "Check" if row["ref"].isdigit() else "Payment"
                reason = f"{what} {row['ref']}{who} for {domain.money(row['amount_cents'])} is already recorded on {seen['name']}."
            else:
                reason = f"A payment{who} for {domain.money(row['amount_cents'])} on {row['date']} is already recorded on {seen['name']}."
            result.update(status="already recorded", reason=reason)
            out.append(result)
            continue
        named = set(PAYAPP_RE.findall(f"{row['memo']} {row['ref']}"))
        hit = next(((j, i, r) for j, i, r in open_apps if i["number"] in named), None)
        reason, same = None, []
        if hit:
            reason = f"The memo or number names {hit[1]['number']}."
        else:
            same = [(j, i, r) for j, i, r in open_apps
                    if cust and _same(cust, _norm(payers.get(j.get("payer_id"), {}).get("name", ""))) and r == row["amount_cents"]]
            if len(same) == 1:
                hit, reason = same[0], f"Same client and exactly the {domain.money(row['amount_cents'])} still owed."
            elif len(same) > 1:
                result.update(status="pick one", reason=f"{len(same)} open pay apps for this client are for this amount. Pick one.")
        result["told"] = bool(seen or taken_as[n])   # a payment named: picking a pay app says it is another one
        if maybe:
            # Recorded a few days from this date (keyed in by hand, say): likely this payment, so
            # nothing is ticked, and the pay apps stay to pick from if it is another one.
            hit, same = None, []
            result.update(status="no match", reason=f"A payment{who} for {domain.money(like_cents)} dated {maybe} is already "
                                                    f"recorded on {seen['name']}. If this is a different payment, pick its pay app.")
        if taken_as[n]:
            off, hit, same = taken_as[n], None, []
            result.update(status="no match", reason=f"{off['taken_off_by']} took this payment off {off['number']} on {domain._day_words(off['taken_off_at'])}: "
                                                    f"{off['taken_off_reason']}. Pick a pay app only to record it again.")
        # The pay apps a person can pick from: the ones that fit, then this customer's, then the rest.
        mine = [(j, i, r) for j, i, r in open_apps if cust and _same(cust, _norm(payers.get(j.get("payer_id"), {}).get("name", "")))]
        ordered = (same if len(same) > 1 else []) + mine + open_apps
        seen_ids: set[str] = set()
        for j, i, r in ordered:
            if i["id"] not in seen_ids and len(seen_ids) < MAX_CANDIDATES:
                seen_ids.add(i["id"])
                result["candidates"].append(choice(j, i, r))
        if hit:
            job, inv, remaining = hit
            if row["amount_cents"] > remaining:
                # Nothing is picked: the person can record what is owed and place the rest (R5-03).
                result.update(status="too much", split=choice(job, inv, remaining),
                              reason=f"{domain.money(row['amount_cents'])} is more than the {domain.money(remaining)} owed on {inv['number']}.")
            else:
                result.update(status="match", reason=reason, job_id=job["id"], job=job["name"], invoice_id=inv["id"], number=inv["number"])
        out.append(result)
    return out
