"""A schedule of values from a client's G703, or from an Excel schedule: a file (.xlsx, .csv) or pasted rows.

The rule here: a figure may be refused or flagged, never silently wrong. So
- columns are taken by their headings (over one to four rows, letter rows and "(D+E)" left out), and
  when a heading that matters is missing, or two columns could be the same figure and differ, no line
  is read: `ask` says why, and the person says which column is which (`columns`, one field a column);
- a line's scheduled value is what the sheet says it is. Quantity and unit price are kept only when
  they multiply to it to the cent; otherwise the line is a lump sum at the value, and that is said;
- a cell that isn't plainly a number, two figures where one belongs, a comma that may have split a
  number, and a formula Excel saved no value for refuse their row, by name;
- subtotals, totals, page headings and blank rows aren't lines, and each total is checked against the
  rows it covers. `check` says whether what was read agrees with the sheet's own total.

Change order rows are left out and said: Duracash adds a line for each signed change order, and the
job's contract amount is without them. When the sheet shows work already billed, `billed` is what the
Earlier pay apps card can be filled in from (domain/payapp_core.py), or the reason it can't be: those
figures too must agree with the sheet to the cent.

Nothing is saved here. sov.parse_rows reads pasted rows through this module when they have headings;
rows with none are read one by one there (sov.read_plain), unless they look like a table (`_doubt`).
"""

from __future__ import annotations

import csv
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import qbo_csv
import sov
from sov import SovError

MAX_FILE_BYTES = 5 * 1024 * 1024   # as a time sheet file (field_import.py)
MAX_TEXT = 2_000_000               # characters of a CSV file
MAX_ROWS = 2_000
MAX_COLS = 60                      # columns shown and read; a G703 has ten, a wide estimate thirty
MAX_WARNINGS = 60
HEADING_ROWS = 60                  # how far down the headings are looked for, under a title block
HEADING_SPAN = 4                   # and over how many rows they may run
UNSAVED = "\x01"                   # a formula cell with no saved value

# What a column can be, as the page offers it when the person says which is which.
FIELDS = {
    "item": "Item number", "description": "Description", "amount": "Scheduled value", "quantity": "Quantity", "unit": "Unit",
    "rate": "Unit price", "previous": "Billed before", "this": "This period", "stored": "Materials stored",
    "to_date": "Total to date", "balance": "Balance to finish", "retainage": "Retainage",
}
BILLING = ("previous", "this", "stored", "to_date")
FIGURES = ("amount", "quantity", "rate")

_DESCRIPTION = {"desc", "scope", "scope of work", "work", "work item", "task", "line item", "name", "activity"}
_ITEM = {"item", "item no", "item number", "item #", "item no #", "no", "#", "line", "line no", "line #", "line number", "code", "cost code", "phase",
         "phase code", "ref", "ref no", "sov #", "sov no"}
_QUANTITY = {"qty", "quantity", "quantities", "count", "units", "est qty", "estimated qty", "estimated quantity", "contract qty", "contract quantity",
             "scheduled qty", "scheduled quantity", "bid qty", "bid quantity", "total qty", "total quantity"}
_UNIT = {"unit", "uom", "um", "u/m", "unit of measure"}
_RATE = {"rate", "unit rate", "unit price", "price", "unit cost", "cost", "each", "price per unit", "cost per unit", "price each", "cost each",
         "contract unit price", "bid unit price", "unit value"}
_AMOUNT = {"amount", "total", "value", "extended", "ext", "line total", "sum", "total amount", "total price", "total cost", "total value", "extended price",
           "extended amount", "extended cost", "extended total", "extension", "item total", "price total"}
_SCHEDULED = re.compile(r"\b(?:scheduled?|contract|subcontract|sov|bid)\s+(?:value|amount|sum|total|price)\b|^(?:original|revised|adjusted)\s+(?:value|amount)$|^(?:scheduled?|contract)$")


# ---------- the cells ----------

_MONEY = re.compile(r"(?:\$\s*(?=\())?(?P<open>\()?\s*(?P<m1>-)?\s*\$?\s*(?P<m2>-)?\s*(?P<num>\d[\d,]*(?:\.\d*)?|\.\d+)\s*(?P<m3>-)?\s*(?P<close>\))?")
_NONE = re.compile(r"\$?\s*-+\s*\$?|n/?a|nil|none|included|incl\.?|n\.?i\.?c\.?", re.I)


def _plain(cell: str) -> str:
    return " ".join(cell.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").split())


def _number(cell: str, what: str) -> Decimal | None:
    """The cell's number: "$1,250.00", "(1,250.00)", "1,250.00-" or "-$1,250". None for an empty cell,
    a dash or "included". Anything else is refused by name."""
    if UNSAVED in cell:
        raise SovError(f"{what} is a formula with no saved value")
    text = _plain(cell)
    if not text or text == "$" or _NONE.fullmatch(text):
        return None
    m = _MONEY.fullmatch(text) if len(text) <= sov.MAX_CELL else None
    signs = [k for k in ("open", "m1", "m2", "m3") if m and m[k]]
    if not m or bool(m["open"]) != bool(m["close"]) or len(signs) > 1:
        raise SovError(f"{what} must be a plain number, not {text[:30]!r}")
    digits = m["num"]
    if "," in digits and not sov.THOUSANDS_RE.match(digits):
        raise SovError(f"{what} has a comma that isn't between thousands: {text[:30]}")
    if len(digits) > 30:
        raise SovError(f"{what} is too large")
    value = Decimal(digits.replace(",", ""))
    return -value if signs else value


def _money(cell: str, what: str) -> tuple[int | None, bool]:
    """(the cell's dollars in cents, whether it had to be rounded to the cent)."""
    value = _number(cell, what)
    if value is None:
        return None, False
    cents = (value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    if abs(cents) > sov.MAX_RATE_CENTS:
        raise SovError(f"{what} is too large")
    return int(cents), abs(cents - value * 100) > Decimal("0.001")


def _dollars(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) / 100:,.2f}"


def _numeric(cell: str) -> bool:
    text = _plain(cell)
    return len(text) <= sov.MAX_CELL and bool(_MONEY.fullmatch(text.rstrip("%").rstrip()))


def _marker_row(cells: list[str]) -> bool:
    """A row that names the columns by letter ("A", "B", "C - G", "(D + E)") or by number, 1 to n."""
    held = [_plain(c) for c in cells if c]
    if len(held) < 3:
        return False
    letters = [re.sub(r"[()\s]", "", c).upper() for c in held]
    if all(re.fullmatch(r"[A-L](?:[-+/\u00f7][A-L])*%?|%", c) for c in letters):
        return True
    return held == [str(n) for n in range(1, len(held) + 1)]


def column_letter(col: int) -> str:
    return qbo_csv._letters(col)


# ---------- the headings ----------

def _words(text: str) -> str:
    text = re.sub(r"\([^()]{0,60}\)", " ", _plain(text).lower())
    return " ".join(re.sub(r"[^a-z0-9#%/&]", " ", text).replace(" / ", " ").split())


def _field(words: str) -> str:
    """The field a heading names; "other" for one that isn't read, "" for no heading."""
    if not words:
        return ""
    found = _named(words)
    if found == "other":   # the column's letter in the same cell: "A Item No.", "Scheduled Value C"
        bare = re.sub(r"^[a-l] (?=\w)|(?<=\w) [a-l]$", "", words)
        found = _named(bare) if bare != words else found
    return found


def _named(h: str) -> str:
    previous = re.search(r"\b(?:previous|previously|prior|last (?:application|period|billing))\b", h)
    this = re.search(r"\b(?:this|current)\b", h)
    percent = "%" in h or re.search(r"\b(?:percent|percentage|pct)\b", h)
    if re.search(r"\b(?:retainage|retention|retained)\b", h):
        return "other" if percent or previous or this or re.search(r"\b(?:rate|net|less|released)\b", h) else "retainage"
    if percent:
        return "other"
    if re.search(r"\b(?:qty|quantity|quantities|units)\b", h) and (previous or this or re.search(r"\b(?:date|complete|completed|installed|remaining|balance|billed)\b", h)):
        return "other"
    if re.search(r"\bbalance\b|\bto finish\b|\bremaining\b", h):
        return "balance"
    if re.search(r"\bchange orders?\b|\bchanges\b", h):
        return "change"
    if previous:
        return "other" if "stored" in h and "complet" not in h else "previous"
    if re.search(r"\bto ?date\b", h) or re.search(r"\btotal\b", h) and re.search(r"\bcomplet", h):
        return "stored" if "stored" in h and not re.search(r"complet|total|earned|billed|work", h) else "to_date"
    if _SCHEDULED.search(h):
        return "other" if re.search(r"\bunit\b", h) else "amount"
    if this:
        return "other" if "stored" in h and "complet" not in h else "this"
    if re.search(r"\bstored\b", h):
        return "stored"
    for field, names in (("item", _ITEM), ("quantity", _QUANTITY), ("unit", _UNIT), ("rate", _RATE), ("amount", _AMOUNT), ("description", _DESCRIPTION)):
        if h in names:
            return field
    return "description" if re.search(r"\bdescription\b", h) else "other"


def _joined(rows: list[list[str]]) -> list[str]:
    """Each column's heading over these rows, letter rows left out."""
    kept = [r for r in rows if not _marker_row(r)]
    width = max((len(r) for r in kept), default=0)
    return [" ".join(r[c] for r in kept if c < len(r) and r[c]) for c in range(width)]


def _usable(fields: list[str]) -> bool:
    return bool({"description", "item"} & set(fields)) and bool({*FIGURES, *BILLING} & set(fields))


def _find_headings(rows: list[tuple[int, str, list[str]]], anywhere: bool) -> tuple[int, int] | None:
    """(the first heading row's index, how many rows): where the most columns are recognised, the
    fewest rows and the topmost on a tie. Pasted rows look for a two-word heading only in the first
    five rows, so a line further down can't be taken for one."""
    best: tuple[int, int, int] | None = None
    for i in range(min(len(rows), HEADING_ROWS)):
        for span in range(1, HEADING_SPAN + 1):
            if i + span > len(rows):
                break
            last = rows[i + span - 1][2]
            if any(_numeric(c) for c in last) and not _marker_row(last):
                break
            fields = [_field(_words(h)) for h in _joined([r for _, _, r in rows[i:i + span]])]
            count = len(set(fields) - {"", "other"})
            if not _usable(fields) or count < (2 if anywhere or i + span <= 5 else 3):
                continue
            # A second row of three words or more goes on with the headings ("Cost" over "Code"), even
            # when the first alone seems to say as much; a row of one is a section's title.
            goes_on = best is not None and best[1] == i and count == best[0] and sum(1 for c in last if c) >= 3 and not _marker_row(last)
            # On a tie fewer rows win, among rows that overlap: a title line isn't part of the headings,
            # and the same headings repeated on the next page are not the first ones.
            if best is None or goes_on or count > best[0] or (count == best[0] and span < best[2] and i < best[1] + best[2]):
                best = (count, i, span)
    return (best[1], best[2]) if best else None


# ---------- reading a table ----------

TOTAL_WORD = re.compile(r"\b(?:sub\s*-?\s*)?totals?\b|\b(?:brought|carried|balance)\s+forward\b|\bsum of\b", re.I)
GRAND = re.compile(r"^(?:grand\s+totals?|totals?|(?:total\s+)?(?:contract|subcontract|project|job|base\s+(?:bid|contract)|schedule(?:\s+of\s+values)?|sov)\s+(?:totals?|sum|amount|price|value)"
                   r"|totals?\s+(?:base\s+)?(?:contract|subcontract|project|job|schedule|bid|price|amount|cost|value)(?:\s+(?:sum|amount|price|value|of values))?)\s*[:.]*$", re.I)
MARKUP = re.compile(r"^(?:overhead|o\s*&\s*p|profit|mark\s*-?\s*up)(?:\s*(?:and|&|\+|/|,)\s*(?:overhead|profit|fee))*(?:\s+at)?[\s\d.,%()@:-]*$", re.I)   # never "Overhead doors"
RETAINAGE_ROW = re.compile(r"^(?:less\s+)?(?:retainage|retention)(?:\s+(?:held|withheld|to date|amount|\(?\d+(?:\.\d+)?%\)?))*\W*$", re.I)
CO_ITEM = re.compile(r"^P?COR?[\s#.\-]*\d+$", re.I)
CO_TEXT = re.compile(r"^(?:P?COR?\s*(?:#|No\.?|-|\s)\s*\d+\b|(?i:(?:approved |pending |deductive |additive )?change\s+orders?\b))")
_PERCENT = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{1,2})?)\s*%")


def _ask(reason: str, table: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"lines": [], "warnings": [], "op_pct": "", "header": bool(table.get("header")), "ask": reason, "columns": table["columns"], **more}


def _letter_list(cols: list[int], names: list[str]) -> str:
    said = [f"{column_letter(c)}" + (f" (“{names[c][:40]}”)" if c < len(names) and names[c] else "") for c in cols]
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


def _table(rows: list[tuple[int, str, list[str]]], columns: list[str] | None, anywhere: bool) -> dict[str, Any] | None:
    """Where the headings are, what each column is, and the rows under them. None with no headings
    and no columns given."""
    at = _find_headings(rows, anywhere)
    if at is None and columns is None:
        return None
    first, span = at or (0, 0)
    heads = [r for _, _, r in rows[first:first + span]]
    names = _joined(heads)
    body = rows[first + span:]
    width = min(MAX_COLS, max((len(r) for _, _, r in rows[first:]), default=0))
    names += [""] * (width - len(names))
    fields = [_field(_words(h)) for h in names[:width]]
    if columns is not None:
        fields = [(columns[c] if c < len(columns) else "") or "" for c in range(width)]
    shown = []
    for c in range(width):
        samples = []
        for _, _, r in body:
            if c < len(r) and r[c] and len(samples) < 3 and not _marker_row(r):
                samples.append("(no saved value)" if UNSAVED in r[c] else r[c][:40])
        if samples or names[c]:
            shown.append({"n": c, "letter": column_letter(c), "heading": names[c][:80], "samples": samples, "field": fields[c] if fields[c] in FIELDS else ""})
    return {"header": at is not None, "first": first, "span": span, "heads": heads, "names": names, "fields": fields, "body": body, "columns": shown,
            "above": rows[:first], "head_row": rows[first][0] if rows else 0, "given": columns is not None}


def _spans(table: dict[str, Any]) -> list[range]:
    """The columns each column owns: a heading over merged cells, or over a $ sign and its figure, also
    owns the columns beside it with no heading of their own. A choice the person made is one column."""
    fields, names = table["fields"], table["names"]
    if table["given"]:
        return [range(c, c + 1) for c in range(len(fields))]
    headed = [c for c in range(len(fields)) if names[c]]
    out = [range(c, c) for c in range(len(fields))]
    for k, c in enumerate(headed):
        out[c] = range(c, headed[k + 1] if k + 1 < len(headed) else len(fields))
    return out


def _held(row: list[str], cols: range) -> list[str]:
    return [row[c] for c in cols if c < len(row) and row[c] and row[c] != "$"]


def _text(row: list[str], cols: range) -> str:
    """The words in a column's cells; a figure beside them, under no heading, is not part of them."""
    held = [c for c in _held(row, cols) if UNSAVED not in c]
    return " ".join([c for c in held if not _numeric(c) and not re.fullmatch(r"[$\s-]+", _plain(c))] or held[:1])


def _figure(row: list[str], cols: range) -> str:
    """The one figure in a column's cells. A percent beside it (the % column of a merged heading) is not it."""
    held = _held(row, cols)
    if len(held) > 1:
        held = [c for c in held if not c.endswith("%")] or held
    if len(held) > 1:
        raise SovError(f"there are {len(held)} figures where one belongs ({', '.join(h[:16] for h in held[:3])})")
    return held[0] if held else ""


def _same_figures(table: dict[str, Any], spans: list[range], cols: list[int]) -> bool:
    """Whether these columns say the same on every row, but for cells left empty."""
    for _, _, row in table["body"]:
        try:
            values = {v for c in cols if (v := _number(_figure(row, spans[c]), "")) is not None}
        except SovError:
            return False
        if len(values) > 1:
            return False
    return True


def _pick(table: dict[str, Any], spans: list[range]) -> tuple[dict[str, list[int]], str, str]:
    """({field: its columns, the one read first}, why the person must say which is which or "", why
    the billed columns can't be used or "")."""
    fields, names = table["fields"], table["names"]
    cols: dict[str, list[int]] = {}
    for c, f in enumerate(fields):
        if f in FIELDS or f == "change":
            cols.setdefault(f, []).append(c)
    if "description" in cols:   # "Line item" beside "Description of Work" is the number, not the words
        # and of two others ("Work", "Scope of Work") the one with words on more rows.
        cols["description"].sort(key=lambda c: ("description" not in _words(names[c]), -sum(1 for _, _, r in table["body"] if c < len(r) and re.search(r"[A-Za-z]{2}", r[c]))))
    elif "item" in cols and not table["given"]:
        words = sum(1 for _, _, r in table["body"] if any(re.search(r"[A-Za-z]{3}", x) for x in _held(r, spans[cols["item"][0]])))
        if words * 2 >= len(table["body"]):
            cols["description"] = cols.pop("item")
    if "description" not in cols:
        return cols, "no column says what each line is", ""
    if not {*FIGURES} & set(cols):
        return cols, "no column is headed as the scheduled value", ""
    for f in FIGURES:
        if len(cols.get(f, [])) > 1:
            if not _same_figures(table, spans, cols[f]):
                return cols, f"columns {_letter_list(cols[f], names)} could each be the {FIELDS[f].lower()}, and they differ", ""
    if "amount" in cols and not table["given"] and any(f in cols for f in (*BILLING, "balance", "retainage")) and _words(names[cols["amount"][0]]) in _AMOUNT:
        # "Total" beside "This period" may as well be the total to date.
        return cols, f"column {_letter_list(cols['amount'][:1], names)} could be the scheduled value or what is billed", ""
    if "amount" not in cols and any(f in cols for f in BILLING) and "quantity" not in cols:
        return cols, "no column is headed as the scheduled value", ""
    doubled = next((f for f in (*BILLING, "retainage") if len(cols.get(f, [])) > 1 and not _same_figures(table, spans, cols[f])), "")
    return cols, "", f"Columns {_letter_list(cols[doubled], names)} could each be “{FIELDS[doubled]}”, and they differ." if doubled else ""


def _read_table(table: dict[str, Any], file: bool) -> dict[str, Any]:
    spans = _spans(table)
    cols, unsure, billed_problem = _pick(table, spans)
    if unsure:
        return _ask(f"Duracash can't be sure which column is which: {unsure}.", table)
    names = table["names"]
    warnings: list[str] = []
    notes: list[str] = []
    above = [(n, r) for n, _, r in table["above"]]
    # Another table above this one (a summary, say) has figures in it: its rows aren't only titles.
    counted = sum(1 for _, r in above if any(re.search(r"[A-Za-z]{3}", c) for c in r) and any(re.search(r"\d[.,]\d\d", c) and _numeric(c) for c in r))
    if counted:
        warnings.append(f"The headings read are on row {table['head_row']}. The rows above them have figures too, and weren't read: check that none of them is a line.")
    elif len(above) <= 4:
        warnings += [f"Row {n} ({next((c for c in r if c), '')[:80]}) skipped: text above the header." for n, r in above]
    else:
        warnings.append(f"Rows {above[0][0]} to {above[-1][0]} skipped: text above the headings on row {table['head_row']}.")
    in_thousands = [c for f in FIGURES for c in cols.get(f, []) if re.search(r"\b000s?\b|\bthousands?\b|\$\s*k\b", names[c], re.I)]
    if in_thousands:
        warnings.insert(0, f"Column {_letter_list(in_thousands, names)} says its figures are in thousands. They were read as written, so put each line's full amount in before you save.")
    head_rows = {tuple(_words(c) for c in r if c) for r in table["heads"]}
    head_width = max((c + 1 for c in range(len(names)) if names[c]), default=0)
    head_cells = sum(1 for h in names if h)
    billing = [f for f in BILLING if f in cols]
    # A column headed "Price" or "Cost" with no quantity column is the line's price, not a unit's.
    if "rate" in cols and "quantity" not in cols and "amount" not in cols:
        cols["amount"] = cols.pop("rate")

    # Where the column beside a heading has figures of its own on some rows, a figure found only there isn't the heading's.
    crowded = {c for f in FIGURES for c in cols.get(f, []) if any(c < len(row) and row[c] not in ("", "$") and sum(1 for x in _held(row, spans[c]) if not x.endswith("%")) > 1 for _, _, row in table["body"])}

    events: list[dict[str, Any]] = []
    rounded: list[int] = []
    unsaved: list[int] = []
    in_cos = False
    tables_checked = 0
    for index, (n, how, row) in enumerate(table["body"]):
        if _marker_row(row) or tuple(_words(c) for c in row if c) in head_rows:
            continue
        # An item number in front of the words is not a figure: "1  General conditions" is a heading.
        numbered = len(row) > 1 and sov.ITEM_RE.match(row[0]) and any(re.search(r"[A-Za-z]", c) for c in row[1:])
        figures_in_row = any(_numeric(c) or UNSAVED in c for c in row[1 if numbered else 0:])
        tables_checked += not figures_in_row and sum(1 for c in row if c) >= 3
        if not table["given"] and not figures_in_row and sum(1 for c in row if c) >= 3 and tables_checked < 200 and _other_headings(table, index):
            warnings.append(f"Row {n} starts a second table with other headings. It and the rows under it weren't read: load them on their own.")
            events.append({"kind": "stop"})
            break
        text = lambda f: _text(row, spans[cols[f][0]]) if f in cols else ""
        item, desc = text("item"), text("description")
        if not desc or not re.search(r"[A-Za-z]", desc):
            # "GRAND TOTAL" sits in whichever cell its merge starts in; a line's words sit in theirs.
            words = [c for c in row if re.search(r"[A-Za-z]{2}", c) and not _NONE.fullmatch(_plain(c)) and UNSAVED not in c]
            label = next((c for c in words if TOTAL_WORD.search(c) or MARKUP.match(c) or RETAINAGE_ROW.match(c)), "")
            if label or (not desc and item and re.search(r"[A-Za-z]{3}", item) and not CO_ITEM.match(item)):
                desc, item = label or item, "" if (label or item) == item else item
        name = desc[:200] or item
        if not re.search(r"[A-Za-z]", name):   # called by the first words on its row
            name = next((c for c in row if re.search(r"[A-Za-z]{2}", c) and UNSAVED not in c), name)
        said = f"Row {n}" + (f" ({name[:80]})" if name else "")
        if item == desc:
            item = ""

        short = how == "space" and sum(1 for c in row if c) < head_cells
        entry: dict[str, Any] = {"n": n, "said": said, "item": item, "desc": desc, "unit": text("unit"), "amount": None, "error": "", "bill": {}, "bill_error": ""}
        is_total = bool(TOTAL_WORD.search(desc) or RETAINAGE_ROW.match(desc) or GRAND.match(desc) and any(e["kind"] == "line" for e in events))
        try:
            if short and figures_in_row:
                # Copied from a PDF, an empty cell leaves no gap: the figures can't be put to columns.
                got = [c for c in row if _numeric(c) and not c.endswith("%") and c != item]
                if not is_total or not got:
                    raise SovError("has fewer columns than the heading row, so its figures can't be told apart")
                entry["amount"], _ = _money(got[0] if billing else got[-1], "Amount")
                billed_problem = billed_problem or f"{said} has fewer columns than the heading row."
            else:
                if how == "comma" and len(row) > head_width and not table["given"] and any(row[head_width:]):
                    raise SovError("has more cells than the heading row; a comma inside a number may have split it")
                if how == "comma" and "amount" in cols and _split_thousands(row, spans[cols["amount"][0]]):
                    raise SovError("a comma inside a number may have split it into two cells")
                for f in FIGURES:
                    if f not in cols or f != "amount" and MARKUP.match(desc) and "%" in "".join(row):
                        continue
                    cells = [x for c in cols[f] if (x := _figure(row, spans[c]))]
                    if cells and any(c in crowded and not (c < len(row) and row[c]) for c in cols[f]):
                        raise SovError(f"its figure ({cells[0][:20]}) is in a column with no heading")
                    if cells and not _figure(row, spans[cols[f][0]]):   # "Total" says the same elsewhere, but here it is on its own
                        raise SovError(f"its figure ({cells[0][:20]}) isn't under “{names[cols[f][0]]}” but in another column")
                    cell = cells[0] if cells else ""
                    if f == "amount":
                        entry["amount"], off = _money(cell, "Scheduled value")
                        if off:
                            rounded.append(n)
                    else:
                        entry[f] = _number(cell, "Quantity" if f == "quantity" else "Unit price")
                if desc and not re.search(r"[A-Za-z]", desc):
                    raise SovError(f"its description is only {desc[:20]!r}, so a cell may be out of place")
                if entry["unit"] and _numeric(entry["unit"]) and not is_total:
                    raise SovError(f"the unit is a number ({entry['unit'][:20]}), so a cell may be out of place")
        except SovError as exc:
            if UNSAVED in "".join(row) and "formula" in str(exc):
                unsaved.append(n)
            entry["error"], entry["amount"] = str(exc).rstrip("."), None
        if not short:
            _read_billing(entry, row, cols, spans, billing)

        has_figure = entry["error"] or any(entry.get(f) is not None for f in FIGURES)
        billed_here = any(entry["bill"].get(f) for f in BILLING) or entry["bill_error"]
        if not desc and not item and not has_figure and not billed_here:
            continue
        if is_total:
            entry["kind"] = "total"
            in_cos = False
        elif not desc and not entry["error"]:
            entry["kind"] = "total?"   # a figure with no words: the sum under a column, or something missing
        elif not has_figure:
            if billed_here:
                entry["kind"], entry["error"] = "line", "has work billed and no scheduled value"
            else:
                in_cos = bool(CO_TEXT.match(desc))
                entry["kind"] = "title"
                if MARKUP.match(desc):
                    entry["kind"] = "markup"
        elif in_cos or CO_TEXT.match(desc) or CO_ITEM.match(item):
            entry["kind"] = "co"
        elif MARKUP.match(desc) and not billing and not entry["error"] and _PERCENT.search(" ".join(row)):
            entry["kind"] = "markup"
        else:
            entry["kind"] = "line"
        entry["pct"] = (p := _PERCENT.search(" ".join(row))) and p[1]
        events.append(entry)

    made = _lines_from(events, warnings, notes, unsaved)
    if not made["lines"] and not table["given"] and any(e["kind"] == "stop" or e.get("error") and e["n"] not in unsaved for e in events):
        return _ask("No row could be read under the headings found, so they may not be what they seem.", table, **{"warnings": warnings[:MAX_WARNINGS]})
    check, sheet_total = _check(events, made, warnings, notes)
    if rounded:
        warnings.append(f"{_rows(rounded)}: the scheduled value had more than two decimals and was rounded to the cent.")
    if "change" in cols and any(_nonzero(row, spans[c]) for c in cols["change"] for _, _, row in table["body"]):
        warnings.append(f"Column {_letter_list(cols['change'], names)} has changes to the contract. They weren't added: enter them as change orders on the job.")
    unread = [h[:40] for c, h in enumerate(names) if h and table["fields"][c] == "other" and not re.search(r"%|percent|pct", h, re.I) and any(_nonzero(row, spans[c]) for _, _, row in table["body"])]
    if unread:
        notes.append(f"Columns not used: {', '.join(unread[:8])}.")
    bare = [c for f in ("item", "description", "unit") if f in cols for c in spans[cols[f][0]] if c != cols[f][0] and any(_nonzero(row, range(c, c + 1)) for _, _, row in table["body"])]
    if bare:
        warnings.append(f"Column {_letter_list(sorted(bare), names)} has figures and no heading, and wasn't read.")
    out = {"lines": made["lines"], "warnings": warnings[:MAX_WARNINGS] + ([f"And {len(warnings) - MAX_WARNINGS} more."] if len(warnings) > MAX_WARNINGS else []),
           "op_pct": made["op_pct"], "header": table["header"], "notes": notes, "check": check, "columns": table["columns"],
           "total_cents": made["cents"]}
    if billing:
        billed = _billed(events, made, cols, check, sheet_total, billed_problem)
        if billed:
            out["billed"] = billed
    return out


def _nonzero(row: list[str], cols: range) -> bool:
    return any(_numeric(c) and re.search(r"[1-9]", c) for c in _held(row, cols))


def _rows(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"Row {numbers[0]}"
    said = [str(n) for n in numbers[:12]]
    return f"Rows {', '.join(said[:-1])} and {said[-1]}" if len(numbers) <= 12 else f"Rows {', '.join(said)} and {len(numbers) - 12} more"


def _split_thousands(row: list[str], cols: range) -> bool:
    """"30,000" with no quotes in a comma file is 30 and 000: a short number, then exactly three digits."""
    c = cols.start
    return (c + 1 < len(row) and re.fullmatch(r"-?\(?\$?\d{1,3}", row[c]) is not None and re.fullmatch(r"\d{3}(?:\.\d{1,2})?\)?", row[c + 1]) is not None)


def _other_headings(table: dict[str, Any], index: int) -> bool:
    """A heading row further down whose columns aren't the first one's (another table on the sheet)."""
    for span in range(1, HEADING_SPAN + 1):
        rows = [r for _, _, r in table["body"][index:index + span]]
        if len(rows) < span or any(_numeric(c) for c in rows[-1]):
            return False
        fields = [_field(_words(h)) for h in _joined(rows)]
        if _usable(fields) and len(set(fields) - {"", "other"}) >= 3:
            mine = {(c, f) for c, f in enumerate(table["fields"]) if f in FIELDS}
            return not {(c, f) for c, f in enumerate(fields) if f in FIELDS} <= mine
    return False


def _read_billing(entry: dict[str, Any], row: list[str], cols: dict[str, list[int]], spans: list[range], billing: list[str]) -> None:
    """The row's billed columns, and whether they agree with each other and with the scheduled value."""
    if not billing:
        return
    bill, problem = entry["bill"], ""
    for f in (*billing, *(x for x in ("balance", "retainage") if x in cols)):
        try:
            cells = [x for c in cols[f] if (x := _figure(row, spans[c]))]
            if cells and cells[0].endswith("%") and f == "retainage":
                bill["retainage_pct"] = True
                continue
            bill[f], _ = _money(cells[0] if cells else "", FIELDS[f])
        except SovError as exc:
            if f == "retainage":
                bill["retainage_bad"] = True
            else:
                problem = problem or f"{exc}"
    parts = [bill.get(f) for f in ("previous", "this", "stored")]
    if bill.get("to_date") is None and any(p is not None for p in parts) and "this" in billing:
        bill["to_date"] = sum(p or 0 for p in parts)
    elif bill.get("to_date") is not None and "previous" in billing and "this" in billing and abs(sum(p or 0 for p in parts) - bill["to_date"]) > 1:
        problem = problem or f"billed before, this period and stored add up to {_dollars(sum(p or 0 for p in parts))}, but its total to date is {_dollars(bill['to_date'])}"
    entry["bill_error"] = problem
    if not problem and entry["amount"] is not None and bill.get("balance") is not None and bill.get("to_date") is not None \
            and abs(entry["amount"] - bill["to_date"] - bill["balance"]) > 1:
        entry["off"] = f"the scheduled value less the total to date is {_dollars(entry['amount'] - bill['to_date'])}, but its balance to finish is {_dollars(bill['balance'])}"


def _lines_from(events: list[dict[str, Any]], warnings: list[str], notes: list[str], unsaved: list[int]) -> dict[str, Any]:
    """The schedule's lines, from the rows that are lines; what was left out is said."""
    markups = [e for e in events if e["kind"] == "markup"]
    after = events[events.index(markups[0]) + 1:] if markups else []
    base = sum(_worth(e) or 0 for e in events if e["kind"] == "line")
    op_pct = ""
    if markups:
        first = markups[0]
        bp = int(Decimal(first["pct"]) * 100) if first["pct"] else 0
        alone = len(markups) == 1 and not any(e["kind"] == "line" for e in after)
        if first["pct"] and bp <= sov.MAX_OP_BP and alone and (first["amount"] is None or sov.markup(base, bp) == first["amount"]):
            op_pct = first["pct"]
            first["kind"] = "op"
            first["amount"] = sov.markup(base, bp)
            warnings.append(f"{first['said']} read as overhead and profit of {op_pct}%; check it below.")
        for e in markups:
            if e["kind"] == "op":
                continue
            if e["amount"] is None:
                e["kind"] = "title"
                warnings.append(f"{e['said']} looks like a total or markup row and was skipped.")
            else:   # its own dollars, which a percent on the lines wouldn't come to
                e["kind"] = "line"
                warnings.append(f"{e['said']} was read as a line of its own, at the sheet's {_dollars(e['amount'])}.")
    lines: list[dict[str, Any]] = []
    cents = 0
    titles: list[str] = []
    if unsaved:
        many = len(unsaved) > 1
        warnings.append(f"{_rows(unsaved)}: {'the figures are formulas' if many else 'the figure is a formula'} with no saved value, so {'they weren’t' if many else 'it wasn’t'} read. "
                        "Open the file in Excel, save it, and choose it again.")
    for e in events:
        said = e.get("said", "")
        if e["kind"] == "title":
            if e["desc"] and not MARKUP.match(e["desc"]):
                titles.append(e["desc"][:40])
            continue
        if e["kind"] not in ("line", "co"):
            continue
        if e["error"]:
            if e["n"] not in unsaved:
                text = e["error"]
                warnings.append(f"{said}: {text}. The row wasn't read.")
            continue
        e["amount"] = _worth(e) if e["amount"] is None else e["amount"]
        if e["kind"] == "co":
            continue
        line, said_so = _line(e)
        if said_so:
            warnings.append(f"{said}{said_so}")
        if e.get("off"):
            warnings.append(f"{said}: {e['off']}. Check the line's figures.")
        if line is None:
            continue
        if len(lines) >= sov.MAX_LINES:
            warnings.append(f"Stopped at {sov.MAX_LINES} lines.")
            e["dropped"] = True
            for later in events[events.index(e):]:
                if later["kind"] == "line":
                    later["line"] = None
            break
        e["line"] = line
        lines.append(line)
        cents += 0 if line.get("needs_price") else sov.extend(sov.to_milli(line["quantity"]), sov.to_cents(line["rate"]))
    cos = [e for e in events if e["kind"] == "co" and not e["error"] and e["amount"]]
    if cos:
        warnings.append(f"{len(cos)} change order row{'s' if len(cos) != 1 else ''}, {_dollars(sum(e['amount'] for e in cos))}, left out: "
                        "enter each under Change orders on the job, and it adds its own line when it is signed.")
    if titles:
        notes.append(f"Rows with no figure, not loaded as lines: {', '.join(titles[:12])}{f' and {len(titles) - 12} more' if len(titles) > 12 else ''}.")
    op = sov.markup(cents, int(Decimal(op_pct) * 100)) if op_pct else 0
    return {"lines": lines, "cents": cents + op, "op_pct": op_pct}


def _worth(e: dict[str, Any]) -> int | None:
    """What a row comes to: its scheduled value, or quantity times unit price when it has none."""
    if e.get("error"):
        return None
    if e["amount"] is not None:
        return e["amount"]
    q, r = e.get("quantity"), e.get("rate")
    if r is None:
        return None
    if (r * 100) % 1:
        return None
    if q is None:
        return int(r * 100)
    return sov.extend(int(q * 1000), int(r * 100)) if (q * 1000) % 1 == 0 else None


def _line(e: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """(the line, what to say about it): quantity and unit price only when they come to the scheduled value."""
    q, r, a = e.get("quantity"), e.get("rate"), e["amount"]
    out = {"item": e["item"][:12], "description": e["desc"][:200], "unit": e["unit"][:12], "quantity": "1", "rate": ""}
    said = ""
    milli = int(q * 1000) if q is not None and (q * 1000) % 1 == 0 else None
    cents = int(r * 100) if r is not None and (r * 100) % 1 == 0 else None
    if q is not None and abs(q) * 1000 > sov.MAX_QTY_MILLI or r is not None and abs(r) * 100 > sov.MAX_RATE_CENTS:
        return None, ": the quantity or unit price is too large. The row wasn't read."
    if (q is not None and q < 0) or (r is not None and r < 0) or (a is not None and a < 0):
        amount = f" ({_dollars(a)})" if a is not None else ""
        return None, f" has a negative number{amount}, and a schedule line can't be less than zero, so it was left out. Take it off another line, or enter it as a change order."
    if a == 0 or (q == 0 and a is None) or (r == 0 and a is None):
        return None, " has a zero or negative number; skipped."
    if a is None and r is None:   # a count with no price comes in with the price to fill in
        if milli is None:
            return None, ": the quantity can have at most three decimals. The row wasn't read."
        out.update(quantity=_qty(milli), needs_price=True)
        return out, f": {(sov.fmt_qty(milli) + ' ' + e['unit']).strip()} has no price. Enter the unit rate before you save."
    if q is not None and r is not None and milli is not None and cents is not None and sov.extend(milli, cents) == a:
        return {**out, "quantity": _qty(milli), "rate": f"{cents / 100:.2f}", "unit": out["unit"] or ("LS" if milli == 1000 else "ea")}, ""
    if a is None:
        return None, ": the unit price or quantity has too many decimals. The row wasn't read."
    if q is None and r is not None and cents == a:
        return {**out, "rate": f"{a / 100:.2f}", "unit": out["unit"] or "LS"}, " has a unit price and no quantity, so it was read as one."
    if q is not None and r is not None:
        came = int((q * r * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        said = (f": quantity × rate is {_dollars(came)}, but the row says {_dollars(a)}. Read as a lump sum of {_dollars(a)}; check it.")
    elif q is not None and milli and a * 1000 % milli == 0:
        rate = a * 1000 // milli
        return {**out, "quantity": _qty(milli), "rate": f"{rate / 100:.2f}", "unit": out["unit"] or ("LS" if milli == 1000 else "ea")}, ""
    elif q is not None:
        said = ": amount doesn't divide evenly by the quantity, so it was read as a lump sum."
    elif r is not None:
        said = f": there is a unit price and no quantity. Read as a lump sum of {_dollars(a)}; check it."
    return {**out, "rate": f"{a / 100:.2f}", "unit": "LS" if said else out["unit"] or "LS"}, said


def _qty(milli: int) -> str:
    return sov.fmt_qty(milli).replace(",", "")


def _check(events: list[dict[str, Any]], made: dict[str, Any], warnings: list[str], notes: list[str]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """({status: "match", "differs" or "none", message, sheet_cents}, the grand total's row)."""
    found = _totals(events)
    parents = _rolled_up(events)
    if parents and found["status"] != "match":
        trial = _totals(events, parents)
        if trial["status"] == "match" or found["status"] == "none":
            # "1 General conditions 30,000" over 1.1 and 1.2, which add up to it: the heading's own sum.
            for e in parents:
                line = e.pop("line", None)
                if line is not None:
                    made["lines"].remove(line)
                    made["cents"] -= e["amount"]
                e["kind"] = "parent"
                warnings.append(f"{e['said']} is the sum of the rows numbered under it, so it was read as their heading.")
            found = trial
    agreed = found["agreed"]
    if len(agreed) > 3:
        warnings.append(f"{_rows([e['n'] for e in agreed])} are totals of the rows above them and were skipped.")
    else:
        warnings += [f"{e['said']} looks like a total or markup row and was skipped." for e in agreed]
    for e, words in found["said"]:
        warnings.append(f"{e['said']} {words}")
    left = [e for e in events if e["kind"] in ("line", "co") and not e["error"] and e["amount"] and not e.get("line")]
    cos = sum(e["amount"] for e in left if e["kind"] == "co")
    others = sum(e["amount"] for e in left if e["kind"] == "line")
    read = f"{len(made['lines'])} line{'' if len(made['lines']) == 1 else 's'}, {_dollars(made['cents'])}"
    grand, sheet_cents = found["grand"], found["cents"]
    if found["status"] == "match":
        if left and made["cents"] != sheet_cents:
            parts = ([f"change orders of {_dollars(cos)}"] if cos else []) + ([f"other rows of {_dollars(others)}"] if others else [])
            message = f"With the {' and '.join(parts)} left out, that agrees with the sheet's total of {_dollars(sheet_cents)}."
        elif made["cents"] == sheet_cents:
            message = f"That agrees with the sheet's total of {_dollars(sheet_cents)}."
        else:   # lines that couldn't be loaded (past the most a schedule has)
            message = f"The sheet's total is {_dollars(sheet_cents)}, so {_dollars(abs(sheet_cents - made['cents']))} of it wasn't loaded."
            found["status"] = "differs"
    elif found["status"] == "differs":
        gap = found["sum"] - sheet_cents
        message = (f"The sheet's total is {_dollars(sheet_cents)}, but the rows read add up to {_dollars(found['sum'])}: {_dollars(abs(gap))} {'more' if gap > 0 else 'less'}. "
                   "Check the rows below against the sheet before you save.")
    else:
        message = found["why"] or "The sheet has no total to check them against. Compare them with the contract."
    if found["status"] != "match":
        _same_as_others(events, notes)
    return {"status": found["status"], "message": message, "read": read, "sheet_cents": sheet_cents}, grand


def _totals(events: list[dict[str, Any]], without: list[dict[str, Any]] = ()) -> dict[str, Any]:
    """Each total row against the rows it covers: the ones since a heading or a total, or all of them."""
    running, starts, covered, amounts = 0, [(0, 0)], set(), 0
    grand: dict[str, Any] | None = None
    said: list[tuple[dict[str, Any], str]] = []
    agreed: list[dict[str, Any]] = []
    sum_at_grand = 0
    unread = False
    since: list[dict[str, Any]] = []
    stopped = False
    for e in events:
        if e["kind"] == "stop":
            stopped = True
            continue
        if e["kind"] == "title":
            starts.append((running, amounts))
            continue
        if e["kind"] in ("line", "co", "op"):
            if any(e is p for p in without):
                starts.append((running, amounts))
                continue
            unread = unread or bool(e["error"])
            if e["amount"]:
                running += e["amount"]
                amounts += 1
                since.append(e)
            continue
        if e["kind"] == "parent" or e["amount"] is None:
            if e["error"]:
                said.append((e, "looks like a total and couldn't be read, so nothing was checked against it."))
                unread = True
            continue
        total, words = e["amount"], e["desc"]
        whole = total == running and amounts > 0
        part = next((at for was, at in starts if running - was == total and at < amounts), None)
        if part is not None:
            covered.update(range(part, amounts))
        if whole or part is not None or GRAND.match(words):
            agreed.append(e)
        if e["kind"] == "total?" and not whole and part is None:
            said.append((e, f"has {_dollars(total)} and no description, and isn't the sum of the rows above it. It wasn't read."))
            unread = True
        elif whole or GRAND.match(words):
            if whole or part is None or not re.match(r"^totals?\W*$", words, re.I):
                grand = {**e, "whole": whole}
                sum_at_grand, since = running, []
        elif part is None and total:
            said.append((e, f"looks like a total or markup row and was skipped. It says {_dollars(total)}, which isn't the sum of the rows above it."))
        starts.append((running, amounts))
    out = {"grand": grand, "cents": None, "sum": running, "said": said, "agreed": agreed, "why": "", "status": "none"}
    if grand is None:
        if amounts and len(covered) == amounts and not said and not unread and not stopped:
            return {**out, "status": "match", "cents": running}
        if said:
            out["why"] = "The sheet's totals don't all agree with its rows. Check the rows below against the sheet before you save."
        return out
    out.update(cents=grand["amount"], sum=sum_at_grand)
    if not grand["whole"]:
        return {**out, "status": "differs"}
    later = [e for e in since if e["kind"] != "co"]
    if later:
        n = len(later)
        return {**out, "grand": None, "why": f"The total on row {grand['n']} agrees with the rows above it, but {n} line{' comes' if n == 1 else 's come'} after it. Check {'it' if n == 1 else 'them'} against the sheet."}
    if unread:
        return {**out, "why": f"The sheet's total of {_dollars(grand['amount'])} agrees with the rows read, but some rows couldn't be read. Check them below."}
    return {**out, "status": "match"}


def _rolled_up(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows whose value is the sum of the rows numbered under them (1 over 1.1 and 1.2)."""
    rows = [e for e in events if e["kind"] == "line" and not e["error"] and e["amount"]]
    found: list[dict[str, Any]] = []
    for i in range(len(rows) - 1, -1, -1):
        stem = re.sub(r"[.\-]0*$", "", rows[i]["item"])
        if not stem:
            continue
        under = []
        for e in rows[i + 1:]:
            if not re.match(re.escape(stem) + r"[.\-]\d", e["item"]):
                break
            if not any(e is p for p in found):
                under.append(e["amount"])
        if under and sum(under) == rows[i]["amount"]:
            found.append(rows[i])
    return found


def _same_as_others(events: list[dict[str, Any]], notes: list[str]) -> None:
    """With no total to say so, a row that is the sum of the rows above or below it may be a total or a heading."""
    rows = [e for e in events if e["kind"] == "line" and not e["error"] and e["amount"]]
    before = 0
    for i, e in enumerate(rows):
        after, hit = 0, i >= 2 and before == e["amount"]
        for k in range(i + 1, min(len(rows), i + 40)):
            after += rows[k]["amount"]
            if after >= e["amount"]:
                hit = hit or (after == e["amount"] and k > i + 1)
                break
        if hit:
            notes.append(f"{e['said']}: its {_dollars(e['amount'])} is also the sum of rows next to it. If it is a total or a heading, take the line off.")
        before += e["amount"]


def _billed(events: list[dict[str, Any]], made: dict[str, Any], cols: dict[str, list[int]], check: dict[str, Any],
            grand: dict[str, Any] | None, problem: str) -> dict[str, Any] | None:
    """What the sheet shows as billed, for the Earlier pay apps card: {to_date_cents, previous_cents,
    previous_problem, stored_cents, retainage_cents, retainage_note}, with each line's own figures on it
    (billed: {to_date_cents, previous_cents}); {problem} when it can't be carried to the cent; None when
    nothing is billed."""
    rows = [e for e in events if e["kind"] in ("line", "co")]
    if not any(e["bill"].get(f) for e in events if "bill" in e for f in BILLING) and not any(e["bill_error"] for e in rows):
        return None
    loaded = [e for e in rows if e.get("line")]
    sums = {f: sum(e["bill"].get(f) or 0 for e in loaded) for f in (*BILLING, "retainage")}
    for e in rows:
        if problem:
            break
        bill = e["bill"]
        any_billed = any(bill.get(f) for f in BILLING)
        if e["bill_error"]:
            problem = f"{e['said']}: {e['bill_error']}."
        elif not e.get("line") and any_billed:
            problem = (f"{e['said']} is a change order with work billed on it. Change orders come in after the schedule, so enter the earlier pay apps by hand once they are on the job."
                       if e["kind"] == "co" else f"{e['said']} has work billed on it and wasn't loaded as a line.")
        elif e.get("line") and not e["line"].get("needs_price") and any((bill.get(f) or 0) < 0 for f in BILLING):
            problem = f"{e['said']} has a negative figure billed."
        elif e.get("line") and (bill.get("to_date") or 0) > (e["amount"] or 0):
            problem = f"{e['said']} is billed {_dollars(bill['to_date'])} to date, more than its scheduled value."
        elif e.get("line") and bill.get("to_date") is None and any_billed and ("to_date" in cols or "this" in cols):
            problem = f"{e['said']} has no total to date."
    if not problem and check["status"] == "differs":
        problem = "The rows don't add up to the sheet's total."
    if not problem and any(e["kind"] == "stop" for e in events):
        problem = "The sheet has a second table that wasn't read."
    if not problem and grand:
        for f in BILLING:
            said = grand["bill"].get(f)
            if said is not None and f in cols and said != sums[f]:
                problem = f"The sheet's total for “{FIELDS[f]}” is {_dollars(said)}, but its lines add up to {_dollars(sums[f])}."
                break
        if grand["bill_error"] and not problem:
            problem = f"{grand['said']}: {grand['bill_error']}."
    if not problem and made["op_pct"]:
        problem = "Overhead and profit is a percent on top of the lines, so what was billed on it can't be told."
    if problem:
        return {"problem": problem}
    if not sums["to_date"] and not sums["previous"]:
        return None
    out: dict[str, Any] = {"to_date_cents": sums["to_date"] or None, "previous_cents": None, "previous_problem": "", "stored_cents": sums["stored"],
                           **_retainage(loaded, grand, cols, sums)}
    if "previous" in cols and sums["previous"] and sums["previous"] != sums["to_date"]:
        if sums["stored"]:
            # G703 column D leaves stored materials out, and F doesn't say when they were billed.
            out["previous_problem"] = "The sheet has materials stored, and doesn't say how much of them was billed before this period."
        else:
            out["previous_cents"] = sums["previous"]
    if not out["to_date_cents"] and not out["previous_cents"]:
        return {"problem": out["previous_problem"] or "The sheet has no total to date."}
    for e in loaded:
        e["line"]["billed"] = {"to_date_cents": e["bill"].get("to_date") or 0, "previous_cents": e["bill"].get("previous") or 0}
    return out


def _retainage(loaded: list[dict[str, Any]], grand: dict[str, Any] | None, cols: dict[str, list[int]], sums: dict[str, int]) -> dict[str, Any]:
    """{retainage_cents: held to date, or None when the sheet doesn't plainly say; retainage_note: why}."""
    none = lambda why: {"retainage_cents": None, "retainage_note": why}
    if "retainage" not in cols:
        return none("The sheet has no retainage column.")
    if any(e["bill"].get("retainage_pct") for e in loaded) or (grand and grand["bill"].get("retainage_pct")):
        return none("The sheet shows retainage as a percent.")
    if any(e["bill"].get("retainage_bad") for e in loaded):
        return none("The sheet's retainage column has something that isn't a figure.")
    held = [e["bill"]["retainage"] for e in loaded if e["bill"].get("retainage") is not None]
    bottom = grand["bill"].get("retainage") if grand else None
    if not held:
        if bottom is None:
            return none("The sheet's retainage column is empty.")
        held = [bottom]
    total = sum(held)
    if bottom is not None and bottom != total:
        return none(f"The sheet's retainage total is {_dollars(bottom)}, but its lines add up to {_dollars(total)}.")
    if total < 0 or total > (sums["to_date"] or 0) or any((e["bill"].get("retainage") or 0) > (e["bill"].get("to_date") or 0) for e in loaded):
        return none("The sheet's retainage is more than what is billed.")
    if total and max(held) <= 100 and sums["to_date"] > 10_000:
        return none("The sheet's retainage column looks like a percent.")
    return {"retainage_cents": total, "retainage_note": ""}


# ---------- pasted rows ----------

def _records(text: str, delimiter: str) -> tuple[list[tuple[int, str, list[str]]], bool]:
    """A file's or a paste's rows as (line number, how it was split, cells), blank ones left out, and
    whether there were more than are read. A quoted cell may run over lines; a quote left open is read
    as that line alone, so it can't swallow the rows after it."""
    lines = [line + "\n" for line in text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    how = {"\t": "tab", ",": "comma", ";": "tab"}[delimiter]
    out: list[tuple[int, str, list[str]]] = []
    at = 0
    while at < len(lines):
        used, row = 1, None
        if '"' in lines[at]:
            window = lines[at:at + 20]
            reader = csv.reader(window + ["\n"], delimiter=delimiter, strict=True)
            try:
                row = next(reader, [])
                used = reader.line_num
            except csv.Error:
                row = None
            if used > len(window):
                row, used = None, 1
        if row is None:
            row, used = lines[at].rstrip("\n").split(delimiter), 1
        cells = [" ".join(c.split())[:200] for c in row[:MAX_COLS]]
        if any(cells):
            if len(out) >= MAX_ROWS:
                return out, True
            out.append((at + 1, how, cells))
        at += max(used, 1)
    return out, False


def _text_rows(text: str) -> tuple[list[tuple[int, str, list[str]]], bool]:
    if "\t" in text:
        return _records(text, "\t")
    more = text.count("\n") > MAX_ROWS
    return sov._split_lines(text), more


def _more(out: dict[str, Any], more: bool) -> dict[str, Any]:
    if more:
        out["warnings"].insert(0, f"Only the first {MAX_ROWS:,} rows were read. The rest weren't.")
        if out.get("check"):
            out["check"].update(status="differs", message="The sheet is longer than can be read, so its total can't be checked.")
        out.pop("billed", None)
    return out


def read_headed(text: str) -> dict[str, Any] | None:
    """Pasted rows with a heading row, or None when they have none (sov.parse_rows)."""
    rows, more = _text_rows(text)
    table = _table(rows, None, anywhere=False)
    return _more(_read_table(table, file=False), more) if table else None


def read_text(text: str, columns: list[str] | None = None) -> dict[str, Any]:
    """Pasted rows for the schedule editor: by their headings, by the columns the person chose, or, with
    neither, one by one when each row says what its figures are; a table that doesn't is asked about."""
    rows, more = _text_rows(text)
    table = _table(rows, columns, anywhere=False)
    if table:
        return _more(_read_table(table, file=False), more)
    why = _doubt(rows)
    if why:
        return _ask(f"The rows have no headings Duracash knows, and {why}.", _table(rows, [], anywhere=False))
    out = sov.read_plain([r for _, _, r in rows] if "\t" not in text else sov._split_rows(text))
    out["notes"] = _plain_notes(rows)
    cents = sum(sov.extend(sov.to_milli(line["quantity"]), sov.to_cents(line["rate"])) for line in out["lines"] if not line.get("needs_price"))
    if out["op_pct"]:
        cents += sov.markup(cents, sov.to_bp(out["op_pct"]))
    n = len(out["lines"])
    out["total_cents"] = cents
    out["check"] = {"status": "none", "message": "There is no heading row, so check each line." if n else "", "sheet_cents": None, "read": f"{n} line{'' if n == 1 else 's'}, {_dollars(cents)}"}
    return _more(out, more)


def _plain_figures(row: list[str]) -> list[tuple[int, str]]:
    held = [(c, x) for c, x in enumerate(row) if _numeric(x)]
    if held and held[0][0] == 0 and len(held) > 1 and sov.ITEM_RE.match(row[0]):
        held = held[1:]
    return held


def _doubt(rows: list[tuple[int, str, list[str]]]) -> str:
    """Why rows with no headings can't be read one by one, or "": figures that aren't plainly quantity,
    unit price and amount, as a G703's are when its heading row wasn't copied."""
    places: set[int] = set()
    if len(rows) > 1 and sum(1 for c in rows[0][2] if c) >= 3 and not any(_numeric(c) for c in rows[0][2]) and _plain_figures(rows[1][2]):
        return "the first row looks like headings"
    for n, (_, how, row) in enumerate(rows, start=1):
        got = _plain_figures(row)
        if not got or not any(re.search(r"[A-Za-z]", c) for c in row):
            continue
        places.add(got[0][0])
        if len(got) == 1:
            continue
        if any(x.endswith("%") for _, x in got) and not MARKUP.match(next((c for c in row if re.search(r"[A-Za-z]", c)), "")):
            return f"row {n} has a percent among its figures"
        if len(got) > 3:
            return f"row {n} has {len(got)} figures"
        if "$" in got[0][1]:
            return f"the first figure on row {n} is dollars, not a quantity"
        unit = sum(1 for c in row if re.search(r"[A-Za-z]", c)) > 1
        if not unit and re.search(r"\.\d\d$", got[0][1]):
            return f"the first figure on row {n} looks like dollars, not a quantity"
        first, second = got[0][1], got[1][1]
        if len(got) == 2 and not unit and all(re.sub(r"\D", "", x.split(".")[0])[3:] for x in (first, second)):
            return f"row {n} has two figures that both look like dollars"
        if len(got) == 3 and not unit:
            try:
                q, r, a = (_number(x, "") for _, x in got)
            except SovError:
                continue
            if q is not None and r is not None and a is not None and abs(q * r - a) >= Decimal("0.01"):
                return f"on row {n} the first two figures don't multiply to the third"
    if len(places) > 1 and all(how == "tab" and len(_plain_figures(r)) < 2 for _, how, r in rows):
        return "the figures are in different columns"
    return ""


def _plain_notes(rows: list[tuple[int, str, list[str]]]) -> list[str]:
    bare = [n for n, (_, _, r) in enumerate(rows, start=1) if len(got := _plain_figures(r)) == 2 and not any(re.search(r"[A-Za-z]", c) for c in r[got[0][0] + 1:])]
    return [f"{_rows(bare)}: read as a quantity, then a unit price. Check {'it' if len(bare) == 1 else 'them'}."] if bare else []


# ---------- files ----------

NOT_READ = {
    "xls": "That is an older Excel file (.xls), or one with a password. In Excel, use Save As, pick Excel Workbook (.xlsx) with no password, and choose that file.",
    "pdf": "That is a PDF. Copy the schedule's rows from it and paste them in the box, or ask for the Excel file. A contract in PDF is read with Import contract on New job.",
    "other": "Choose an Excel file (.xlsx) or a CSV. From another app, export or save the schedule as one of those.",
    "bad": "That Excel file couldn't be read. Open it in Excel, save it as Excel Workbook (.xlsx) or CSV, and choose that file.",
    "empty": "That file has no rows.",
}


def file_problem(name: str, data: bytes) -> str:
    """Why a file isn't one this reads, by its name and by what is in it; "" for one that is."""
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext == "pdf" or data[:5] == b"%PDF-":
        return NOT_READ["pdf"]
    if ext == "xls" or data[:4] == b"\xd0\xcf\x11\xe0":
        return NOT_READ["xls"]
    if ext not in ("xlsx", "csv"):
        return NOT_READ["other"]
    if not data:
        return NOT_READ["empty"]
    if ext == "xlsx" and data[:2] != b"PK":
        return NOT_READ["bad"]
    if ext == "csv" and (data[:2] == b"PK" or data[:512].lstrip()[:1] == b"<"):
        return NOT_READ["other"]
    return ""


def _csv_text(data: bytes) -> str:
    """The file's text: UTF-8, the UTF-16 Excel saves as Unicode Text, else Windows-1252."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    return "" if "\x00" in text else text


def read_file(name: str, data: bytes, sheet: int | None = None, columns: list[str] | None = None) -> dict[str, Any]:
    """A chosen file, for the schedule editor: read_text's answer, with sheets (the workbook's names) and
    sheet (the one read). With several sheets that could be the schedule, or none, pick_sheet asks which.
    {error} for a file that can't be read."""
    problem = file_problem(name, data)
    if problem:
        return {"error": problem}
    if name.lower().endswith(".csv"):
        text = _csv_text(data)
        if not text.strip():
            return {"error": NOT_READ["other"] if text == "" and data.strip() else NOT_READ["empty"]}
        if len(text) > MAX_TEXT:
            return {"error": "That file is too long to be a schedule of values. Save only the schedule's rows and choose that file."}
        top = [line for line in text.splitlines() if line.strip()][:20]
        delimiter = max(",\t;", key=lambda d: sum(1 for line in top if d in line) * 1000 + min(999, sum(line.count(d) for line in top)))
        rows, more = _records(text, delimiter)
        return _file_answer(rows, more, set(), columns)
    book = qbo_csv.read_grids(data, sheet)
    if book is None or (not book["sheets"] and sheet is not None):
        return {"error": NOT_READ["bad"]}
    names = [n or f"Sheet {k + 1}" for k, n in enumerate(book["names"])]
    grids = [(g, _grid_rows(g)) for g in book["sheets"]]
    if sheet is None:
        fits = [(g, rows) for g, rows in grids if rows and _find_headings(rows, anywhere=True)]
        filled = [(g, rows) for g, rows in grids if rows]
        if len(book["names"]) == 1 or len(fits) == 1 and len(grids) == len(names) or len(filled) == 1 and len(grids) == len(names):
            fits = fits or filled or grids
        else:
            likely = [g["at"] for g, _ in fits]
            return {"lines": [], "warnings": [], "op_pct": "", "header": False, "sheets": names, "sheet": None, "likely": likely,
                    "pick_sheet": "Which sheet has the schedule?" + (f" {len(likely)} of them look like one." if len(likely) > 1 else "")}
        if not fits:
            return {"error": NOT_READ["bad"]}
        grid, rows = fits[0]
    else:
        grid, rows = grids[0]
    if not rows:
        return {"error": f"The sheet “{names[grid['at']]}” is empty." if len(names) > 1 else NOT_READ["empty"], **({"sheets": names} if len(names) > 1 else {})}
    return {**_file_answer(rows, grid["more"], grid["hidden"], columns), "sheets": names, "sheet": grid["at"]}


def _grid_rows(grid: dict[str, Any]) -> list[tuple[int, str, list[str]]]:
    out = []
    for n, cells in grid["rows"]:
        row = [UNSAVED if (n, c) in grid["unsaved"] else " ".join(x.split())[:200] for c, x in enumerate(cells[:MAX_COLS])]
        if any(row):
            out.append((n, "cell", row))
    return out[:MAX_ROWS]


def _file_answer(rows: list[tuple[int, str, list[str]]], more: bool, hidden: set[int], columns: list[str] | None) -> dict[str, Any]:
    if not rows:
        return {"error": NOT_READ["empty"]}
    table = _table(rows, columns, anywhere=True)
    if table is None:
        return _ask("Duracash found no headings it knows, like Description of Work and Scheduled Value.", _table(rows, [], anywhere=True))
    out = _read_table(table, file=True)
    seen = [n for n, _, _ in table["body"] if n in hidden]
    if seen and not out.get("ask"):
        out["warnings"].insert(0, f"{_rows(seen)} {'is' if len(seen) == 1 else 'are'} hidden in Excel, and {'was' if len(seen) == 1 else 'were'} read like the others.")
    return _more(out, more)


def columns_from(raw: str) -> list[str] | None:
    """The person's choice of columns, "item,description,,amount": one field a column, "" for one not
    used. None when none was sent; refused when it can't be read with."""
    if not raw.strip():
        return None
    chosen = [c.strip() for c in raw[:2000].split(",")][:MAX_COLS]
    used = [c for c in chosen if c]
    if any(c not in FIELDS for c in used):
        raise SovError("Pick what each column is from the list.")
    twice = next((c for c in used if used.count(c) > 1), "")
    if twice:
        raise SovError(f"Two columns are picked as {FIELDS[twice]}. Pick one.")
    if "description" not in used:
        raise SovError("Pick the column with each line's description.")
    if not {*FIGURES} & set(used):
        raise SovError("Pick the column with the scheduled value, or the quantity and unit price.")
    return chosen
