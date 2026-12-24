"""A schedule of values from a client's G703, or from an Excel schedule: a file (.xlsx, .csv) or pasted rows.

The rule here: a figure may be refused or flagged, never silently wrong. So
- columns are taken by their headings (over one to four rows, letter rows and "(D+E)" left out), and
  when a heading that matters is missing, or two columns could be the same figure and differ, no line
  is read: `ask` says why, and the person says which column is which (`columns`, one field a column);
- a line's scheduled value is what the sheet says it is. Quantity and unit price are kept only when
  they multiply to it to the cent; otherwise the line is a lump sum at the value, and that is said;
- a cell that isn't plainly a number, two figures where one belongs, a comma that may have split a
  number, and a formula Excel saved no value for refuse their row, by name;
- a column with figures that isn't read is named, and when it could be the price or the quantity the
  lines are asked about instead (`_unread`);
- subtotals, totals, page headings and blank rows aren't lines, and each total is checked against the
  rows it covers. `check` says whether what was read agrees with the sheet's own total.

Change order rows are left out and said: Duracash adds a line for each signed change order, and the
job's contract amount is without them. When the sheet shows work already billed, `billed` is what the
Earlier pay apps card can be filled in from (domain/payapp_core.py), or the reason it can't be. Every
line billed must be borne out by another column (the balance to finish, the percent complete, or before
+ this period + stored = to date): with nothing to compare it with, it isn't offered.

Nothing is saved here. sov.parse_rows reads pasted rows through this module when they have headings;
rows with none are read one by one there (sov.read_plain), unless they look like a table (`_doubt`).
"""

from __future__ import annotations

import csv
import re
from functools import lru_cache
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import qbo_csv
import sov
from sov import SovError

MAX_FILE_BYTES = 5 * 1024 * 1024   # as a time sheet file (field_import.py)
MAX_TEXT = 2_000_000               # characters of a CSV file
MAX_ROWS = 2_000
MAX_CELL = 300                     # characters of a cell; a line's description keeps 200, and says when it was cut
MAX_COLS = 60                      # columns shown and read; a G703 has ten, a wide estimate thirty
MAX_WARNINGS = 60
HEADING_ROWS = 60                  # how far down the headings are looked for, under a title block
HEADING_SPAN = 4                   # and over how many rows they may run
UNSAVED = "\x01"                   # a formula cell with no saved value
# What one read may cost, in cells looked at (about a microsecond each), over every sheet and every check
# together: a crafted file of two thousand rows asks for billions. Past it the person says what is what.
MAX_WORK = 900_000

# What a column can be, as the page offers it when the person says which is which.
FIELDS = {
    "item": "Item number", "description": "Description", "amount": "Scheduled value", "quantity": "Quantity", "unit": "Unit",
    "rate": "Unit price", "previous": "Billed before", "this": "This period", "stored": "Materials stored",
    "to_date": "Total to date", "balance": "Balance to finish", "retainage": "Retainage", "pct": "Percent complete",
}
# Columns known for what they are and not read as a figure of the line: the change orders' amounts, how many
# were put in so far, the work to date without its stored materials, retainage told some other way, and
# Procore's Override (the line's value when it is filled, instead of quantity x price).
# "made" is a column the value is already made of (Procore's Subtotal beside its Override).
KNOWN = ("change", "progress", "work", "held", "override", "made")
BILLING = ("previous", "this", "stored", "to_date")
FIGURES = ("amount", "quantity", "rate")

_DESCRIPTION = {"desc", "scope", "scope of work", "scope item", "work", "work item", "work performed", "task", "line item", "name", "title", "activity", "trade", "category", "task name", "part name", "digitizer item", "portion of the work", "portion of work"}
_ITEM = {"item", "item no", "item number", "item #", "item no #", "no", "#", "line", "line no", "line #", "line number", "code", "cost code", "phase",
         "phase code", "ref", "ref no", "sov #", "sov no", "budget code", "bid item", "bid item no", "pay item", "pay item no", "div", "div no", "division", "division no", "csi", "csi code", "csi division", "spec section", "section", "specification section",
         "biditem", "lin", "bid package", "contract item"}
_CODE = re.compile(r"(?<!total )(?<!/)\b(?:number|no|#|code|item)$")          # "SOV Position Number", "Account Code": never a price or a count
_BEST_ITEM = re.compile(r"^(?:item|line|bid ?item|pay item|contract item|sov|task code|lin)\b|^(?:no|#)$")
_QUANTITY = {"qty", "quantity", "quantities", "count", "units", "est qty", "estimated qty", "estimated quantity", "contract qty", "contract quantity",
             "scheduled qty", "scheduled quantity", "bid qty", "bid quantity", "total qty", "total quantity"}
_UNIT = {"unit", "uom", "um", "u/m", "unit of measure", "unit description", "unit type", "weight/measure"}
_UNIT_LIKE = re.compile(r"\buom\b|\bunits? of meas\w*")
_BARE = re.compile(r"(?:(?:bid|contract|subcontract|sov|schedule|scheduled|client|owner|sell|selling|sale|sales) )?(?:price|cost)")   # one, or the whole line's? The sheet's total or the person says
_RATE = {"rate", "unit rate", "unit price", "price", "unit cost", "cost", "each", "price per unit", "cost per unit", "price each", "cost each",
         "contract unit price", "bid unit price", "unit bid price", "unit value"}
_PER = re.compile(r"(?:(?:price|cost|rate) ?)?(?:/|per )(?:unit|ea|each|item|[lsc][fy]|sq|hr|hour|ton)|unit (?:bid|contract|sell|selling|sale) price|bid unit price")   # "$/Unit", "Price/SQ"
_AMOUNT = {"amount", "total", "value", "extended", "ext", "line total", "sum", "total amount", "total price", "total cost", "total value", "extended price",
           "dollar amount", "dollar value", "item amount", "line amount", "line item total", "base bid", "bid", "lump sum", "subtotal", "sub total", "value of work", "revenue", "revenue budget", "revenue amount",
           "extended amount", "extended cost", "extended total", "extension", "item total", "price total"}
_SCHEDULED = re.compile(r"\b(?:scheduled?|contract|subcontract|sov|bid)\s+(?:value|amount|sum|total|price)\b|^(?:original|revised|adjusted|current)\s+(?:value|amount|(?:sub)?contract(?:\s+(?:value|amount|sum|total|price))?)$|^(?:scheduled?|contract)$|^schedule of value$"
                        r"|^(?:total )?value of (?:bid )?item$|^bid item value$|^(?:est|estimated?) amount$|^(?:current|new|original|revised) sov$|^(?:sub)?contract (?:sum|value|amount) to date$")
_STRONG = re.compile(r"\b(?:scheduled?|(?:sub)?contract|sov)\b|\bvalue of (?:bid )?item$|^bid item value$|^est\w* amount$|^revenue\b")   # the whole line's, whatever stands beside it
_WITH_COS = re.compile(r"\b(?:w/|with|incl|includes|including|plus) ?(?:the |all )?(?:approved |executed )?(?:cos?|c o s?|change orders?|changes)\b")   # never "Acme Co"
_CLIENTS = re.compile(r"(?:client|owner|sell|selling|sale|sales) (?:price|total|amount)")   # what the client pays, beside the contractor's cost
_SHORT = {"amt": "amount", "amts": "amount", "sch": "scheduled", "sched": "scheduled", "schd": "scheduled", "values": "value", "compl": "completed", "comp": "completed"}
_BILLED_WORDS = {"billed", "invoiced", "work completed", "work complete", "completed", "amount billed", "amount invoiced", "billed amount", "invoiced amount", "completed work"}
_STARTED = re.compile(r"\b(?:billed|billings?|invoiced?|draws?|completed?|earned|paid|payments?|received|installed|incorporated|progress|requisitions?)\b|\b(?:previous|prev|prior|this|current)\b.*\bcosts?\b")
_PAID = re.compile(r"\b(?:paid|payments?|received|collected|costs?|spent|expended|net)\b")
_QUANTITY_LIKE = re.compile(r"\b(?:qty|quantity|quantities|units|count|pieces|pcs|hours|hrs|lf|sf|sy|cy|sq|length|measure|takeoff|no of)\b")
_PCT_WORDS = re.compile(r"%|\b(?:percent|percentage|pct|complete|completed|completion|billed|done|work|total|to|date|of|g|c|and|stored|scheduled|value|bid|item)\b|/")


# ---------- the cells ----------

_MONEY = re.compile(r"(?:\$\s*(?=\())?(?P<open>\()?\s*(?P<m1>-)?\s*\$?\s*(?P<m2>-)?\s*(?P<num>\d[\d,]*(?:\.\d*)?|\.\d+)\s*(?P<m3>-)?\s*(?P<close>\))?")
_NONE = sov.NO_FIGURE_RE


def _plain(cell: str) -> str:
    if cell.isascii():           # nearly every cell, and this runs for each of them many times over
        return " ".join(cell.split())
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
    if cell[:1].isalpha():
        return False
    text = _plain(cell)
    return len(text) <= sov.MAX_CELL and bool(_MONEY.fullmatch(text.rstrip("%").rstrip()))


def _marker_row(cells: list[str]) -> bool:
    """A row that names the columns by letter ("A", "B", "C - G", "(D + E)") or by number, 1 to n."""
    held = [_plain(c) for c in cells if c]
    if len(held) < 3 or len(held[-1]) > 15:
        return False
    if not re.search(r"[A-La-l%]", held[0]) and held[0] != "1":   # most rows, told apart at once
        return False
    letters = [re.sub(r"[()\s]", "", c).upper() for c in held]
    if all(re.fullmatch(r"[A-L](?:[-+/\u00f7][A-L])*%?|%", c) for c in letters):
        return True
    return held == [str(n) for n in range(1, len(held) + 1)]


def column_letter(col: int) -> str:
    return qbo_csv._letters(col)


# ---------- the headings ----------

_JOINED = re.compile(r"(?<=[a-z])(?=[A-Z])")
_NET_OF = re.compile(r"\bnet of\b|\bless ret")          # "(net of retainage)" is the heading's meaning, not an aside
_KEY_WORDS = ("quantity", "scheduled", "previous", "retainage", "description", "materials", "completed", "balance", "override", "current")


def _words(text: str) -> str:
    if " " not in text and _JOINED.search(text):   # "CostCodeDescription"
        text = _JOINED.sub(" ", text)
    text = re.sub(r"\([^()]{0,60}\)", lambda m: " net " if _NET_OF.search(m[0]) else " ", _plain(text).lower())
    words = re.sub(r"[^a-z0-9#%/&]", " ", text).replace(" / ", " ").split()
    return " ".join(w if w == "comp" and "worker" in text else _SHORT.get(w, w) for w in words)


# "(D + E)", "(incl. previous)": what the column is made of, not which figure it is.
_ASIDE = re.compile(r"[+&=*]|\bx\b|\band\b|\bor\b|\bincl|\bwith\b|\bw/|\bplus\b")
_RET = r"ret(?:ainage|ention|ained|\b)"
_NET = re.compile(rf"\bnet\b|\b(?:payable|due) to ?date\b|\b(?:less|after|minus|without|excl\w*) (?:\w+ ){{0,2}}{_RET}|\bless (?:\d+ )*\d+ ?%")
# "Scheduled Value (each)", "Bid Amount per LF": what one of them is worth, whatever else the heading calls it.
_FOR_ONE = re.compile(r"^each\b|\b(?:each|unit)$|(?:/|\bper ) ?(?:unit|each|ea|[lsc][fy]|(?:lin\w*|sq\w*|cu\w*) (?:ft|foot|feet|yd|yard|yards)|foot|feet|yard|tons?|hr|hour|day)\b")
_MONEY_WORD = re.compile(r"\b(?:price|cost|rate|value|amount|sum)\b")


@lru_cache(maxsize=4096)
def _opened(heading: str, every: bool = False) -> str:
    """The heading's words with what its brackets say of it: _words leaves them out to find what the column
    is, and what they say can still make it another figure. every: the ones that only say what is in it too."""
    return _words(re.sub(r"\(([^()]{0,60})\)", lambda m: f" {m[1]} " if every or not _ASIDE.search(m[1].lower()) else " ", _plain(heading)))


def _for_one(heading: str) -> bool:
    return bool(_FOR_ONE.search(_opened(heading, True)) or re.search(r"\(\s*(?:each|unit)\s*\)", heading, re.I))


def _net_of(heading: str) -> bool:
    """Whether a column of what was billed has the retainage out of it already."""
    return bool(_NET.search(_opened(heading, True)))


@lru_cache(maxsize=4096)
def _head(heading: str) -> str:
    """The field a heading names: by its words, then by what it says in brackets ("Billed to Date (Net)",
    "Retainage (This Period)", "Amount (per unit)")."""
    words = _words(heading)
    found = _field(words)
    if found in (*BILLING, "billed") and _net_of(heading):
        return "other"
    if found == "retainage":
        return "held" if _kept(heading) else found
    if found in FIGURES and re.search(r"\(\s*current\s*\)", heading, re.I):
        return found              # as "Current Amount" is: what it is worth now, and _price_words says so
    if found in (*FIGURES, *BILLING, "billed") and (said := _opened(heading)) != words:
        if found == "amount" and re.search(rf"\b(?:less|after|minus) (?:\w+ )?{_RET}", said):
            return "other"
        if found == "amount" and _for_one(heading):
            return "rate"
        more = _field(said)
        if more != found and more in (*BILLING, "billed", "balance", "progress", "rate", "change"):
            return more
    return found


def _one_off(word: str, key: str) -> bool:
    """One letter wrong, missing, added or swapped with the next: "qunatity", "scheuled"."""
    if word == key or abs(len(word) - len(key)) > 1:
        return False
    at = next((i for i, (a, b) in enumerate(zip(word, key)) if a != b), min(len(word), len(key)))
    a, b = word[at:], key[at:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or len(a) > 1 and len(b) > 1 and a[0] == b[1] and a[1] == b[0] and a[2:] == b[2:]


def _spelled(words: str) -> str:
    """The heading with a misspelled key word put right."""
    words = re.sub(r"(?<=\bscheduled )(\w{4,6})$", lambda m: "value" if _one_off(m[1], "value") else m[1], words)
    return " ".join(next((k for k in _KEY_WORDS if _one_off(w, k)), w) if 7 <= len(w) <= 12 and w not in ("schedule", "pervious", "material", "complete", "balanced") else w for w in words.split())


def _bare_letter(words: str) -> str:
    return re.sub(r"^[a-l]\d? (?=\S)|(?<=\w) [a-l]$", "", words)


@lru_cache(maxsize=4096)
def _field(words: str) -> str:
    """The field a heading names; "other" for one that isn't read, "" for no heading."""
    if not words:
        return ""
    found = _named(words)
    if found in ("other", "quantity"):   # the column's letter in the same cell: "A Item No.", "Scheduled Value C"
        bare = _bare_letter(words)
        found = _named(bare) if found == "other" and bare != words else found
        if found in ("other", "quantity") and (right := _spelled(bare)) != bare:
            found = _named(right)
    return found


def _net_billed(h: str) -> bool:
    """"Net Billed to Date": the work billed with the retainage already out of it."""
    return bool(re.search(r"\bnet\b", h) and re.search(r"\bto ?date\b|\btotal\b", h) and re.search(r"\b(?:complet\w*|billed|billings?|earned|invoiced)\b", h))


def _kept(heading: str) -> str:
    """What a retainage heading that isn't plainly what is held says: "out" for retainage released or paid,
    "net" for what is left of it, "part" for one period's; "" for a rate, and for another figure told with or
    without its retainage ("Balance to Finish, Including Retainage"), which leave the Retainage column as it is."""
    h = " ".join(re.sub(r"(?:\b\d+ )*\b\d+ ?%|\bif (?:\w+ )?rate\b|\b(?:through|thru|as of|end of) this \w+", " ", _opened(heading, True)).split())   # "Retainage 10% Released"
    if "%" in h or re.search(r"\b(?:percent|percentage|pct|rate)\b", h):
        return ""
    if re.search(r"^ret(?:ainage|ention) (?:after|less|net of) (?!this|the last|last)", h):
        return "net"
    if re.search(r"\bret(?:ainage|ention|ained) (?:\w+ )?(?:released?|returned|paid|billed|invoiced|received|due)\b|\b(?:released|returned|paid|billed|invoiced|received) (?:\w+ )?ret(?:ainage|ention)\b", h):
        return "out"
    if "+" in heading or re.search(r"&|\b(?:less|minus|incl\w*|plus|with|subject|before|after|excl\w*|finish|earned|completed?)\b", h):
        return ""
    if re.search(r"^(?:net|remaining|balance(?: of)?) ret(?:ainage|ention)\b|\bret(?:ainage|ention) (?:\w+ )?(?:net|balance|remaining)$", h):
        return "net"
    return "part" if re.search(r"\b(?:previous|previously|prev|prior|last|this|current|period|month)\b", h) else ""


def _started_words(h: str) -> bool:
    return bool(_STARTED.search(h) or re.search(r"\bto ?date\b", h))


def _named(h: str) -> str:
    previous = re.search(r"\b(?:previous|previously|prev|prior|last (?:application|period|billing))\b", h)
    this = re.search(r"\b(?:this|current)\b", h)
    percent = "%" in h or re.search(r"\b(?:percent|percentage|pct)\b", h)
    if re.search(r"\b(?:retainage|retention|retained)\b", h):   # "Retainage 5%" heads the dollars held; "Retainage %" the rate
        percent = percent and not re.search(r"\d ?%", h)
        return "held" if percent or previous or this or re.search(r"\b(?:period|month|rate|net|less|released|returned|received|remaining|balance|including|incl|includes|plus|due|paid|subject|before|after|excluding|excl)\b|&|\b(?:billed|invoiced) ret|\bret\w+ (?:billed|invoiced)\b", h) else "retainage"
    if m := re.fullmatch(r"(?:scheduled value|contract information) (unit|units|qty|quantity|item quantity|unit price)", h):
        return _named(m[1])       # a heading over several columns, in the first one's name
    if _WITH_COS.search(h) and _SCHEDULED.search(h):
        return "amount"           # "Scheduled Value w/ COs": the value, and _price_words says what is in it
    if re.search(r"^(?:[a-l]\d? )?change\b|\bchange orders?\b|\bchanges\b", h):   # "Change This Period" is the contract's, not the work's
        return "change"
    if re.fullmatch(r"override(?: amount| value| total)?(?: (?:this|current|for) period)?", h):
        return "override"
    if percent and re.search(r"\bof (?:the )?(?:total|contract|job|project)\b", h) and not _STARTED.search(h):
        return "other"            # each line's share of the contract
    if percent:   # of the work done: what the billed columns are checked against
        return "other" if previous or this or _PCT_WORDS.sub("", h).strip() else "pct"
    if re.search(r"\b(?:qty|quantity|quantities|units)\b", h) and (previous or this or re.search(r"\b(?:date|complete|completed|installed|incorporated|in the work|remaining|balance|billed|done)\b", h)) or (previous or re.search(r"\btotal\b", h)) and re.search(r"\binstall(?:ed)?$", h):
        return "progress"
    if re.search(r"\b(?:waste|wastage|measured)\b", h):
        return "other"
    if h in _UNIT or _UNIT_LIKE.search(h):
        return "unit"
    if re.search(r"\bbalance\b|\bto finish\b|\bremaining\b", h):
        return "balance"
    if (previous or this) and re.search(r"\bunit (?:price|cost|rate)\b|\bprice\b|\brate\b", h):
        return "other"            # a price, whenever it is of: not what was billed
    if (previous or this) and _PAID.search(h):
        return "other"            # money in, or the job's own cost: net of retainage, and not what was billed
    if previous:
        return "other" if "stored" in h and "complet" not in h else "previous"
    if h in _BILLED_WORDS:
        return "billed"           # the total to date, when the balance bears it out (_settled)
    if _FOR_ONE.search(h) and (_MONEY_WORD.search(h) or not re.search(r"\bunit$", h)) and not re.search(r"^(?:scheduled value|contract information) unit$|\b[a-l] scheduled value unit$", h) and not _started_words(h):
        if (whole := " ".join(_FOR_ONE.sub(" ", h).split())) and _named(whole) in ("amount", "rate"):
            return "rate"         # "Contract Amount Each"; never "Value Engineering Each"
    if _SCHEDULED.fullmatch(h) or _CLIENTS.fullmatch(h):   # "Current Contract" is the contract, not this period
        return "amount"
    if re.search(r"\bto ?date\b", h) and re.search(r"\b(?:paid|payments?|received|collected|cost|costs|hours|hrs|spent|expended)\b", h):
        return "other"            # money in, or the job's own cost: not what was billed
    if _net_billed(h):
        return "other"            # retainage is out of it already
    if re.search(r"\bto ?date\b", h) or not this and re.search(r"\btotal\b", h) and re.search(r"\b(?:complet\w*|billed|billings?|earned|invoiced)\b", h):
        return "stored" if "stored" in h and not re.search(r"complet|total|earned|billed|work", h) else "to_date"
    if _SCHEDULED.search(h):
        return "rate" if _PER.fullmatch(h) else "other" if re.search(r"\bunit\b", h) else "amount"
    if this:
        return "other" if "stored" in h and "complet" not in h else "this"
    if re.search(r"\bstored\b|\bmaterials? on (?:site|hand)\b|^on site$", h):
        return "stored"
    if _PER.fullmatch(h):
        return "rate"
    for field, names in (("item", _ITEM), ("quantity", _QUANTITY), ("unit", _UNIT), ("rate", _RATE), ("amount", _AMOUNT), ("description", _DESCRIPTION)):
        if h in names:
            return field
    if re.search(r"\bdescription\b", h):
        return "description"
    if _CODE.search(h) and not re.search(r"\b(?:tax|invoice|application|phone|page|per|price|value|amount|qty|quantity)\b", h):
        return "item"
    if re.search(r"\b(?:price|cost|rate)\b", h):
        return "rate" if re.search(r"\b(?:unit|per|each)\b", h) and not re.search(r"\b(?:labou?r|materials?|equipment)\b", h) else "other"
    return "quantity" if re.search(r"\b(?:qty|quantity|quantities)\b", h) else "other"   # "Plan Quantity", "Approx. Qty"


def _joined(rows: list[list[str]]) -> list[str]:
    """Each column's heading over these rows, letter rows left out."""
    kept = [r for r in rows if not _marker_row(r)]
    width = max((len(r) for r in kept), default=0)
    return [" ".join(r[c] for r in kept if c < len(r) and r[c]) for c in range(width)]


def _usable(fields: list[str]) -> bool:
    return bool({"description", "item"} & set(fields)) and bool({*FIGURES, *BILLING} & set(fields))


class _TooMuch(Exception):
    """The read would cost more than MAX_WORK."""


def _spend(work: list[int], cells: int) -> None:
    work[0] -= cells
    if work[0] < 0:
        raise _TooMuch()


def _find_headings(rows: list[tuple[int, str, list[str]]], anywhere: bool, work: list[int]) -> tuple[int, int] | None:
    """(the first heading row's index, how many rows): where the most columns are recognised, the
    fewest rows and the topmost on a tie. Pasted rows look for a two-word heading only in the first
    five rows, so a line further down can't be taken for one."""
    best: tuple[int, int, int] | None = None
    known: dict[str, str] = {"": ""}
    for i in range(min(len(rows), HEADING_ROWS)):
        for span in range(1, HEADING_SPAN + 1):
            if i + span > len(rows):
                break
            last = rows[i + span - 1][2]
            if any(_numeric(c) or _DOT_THOUSANDS.fullmatch(c) and not re.search(r"[A-Za-z]", c) for c in last) and not _marker_row(last):   # 86.417.776 is a figure too
                break
            names = _joined([r for _, _, r in rows[i:i + span]])
            for h in names:
                if h not in known:
                    _spend(work, 40)
                    known[h] = _head(h)
            fields = [known[h] for h in names]
            count = len(set(fields) - {"", "other", "pct", "billed", *KNOWN})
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

_UNIT_WORD = re.compile(r"(?:ls|ea|each|lf|sf|sy|cy|tn|tons?|sq|hrs?|gal|ac|lot)\.?", re.I)
_LUMP = re.compile(r"(?:l\.?\s?s\.?|lump(?:\s+sum)?|lot|job|allow(?:ance)?)", re.I)
_ERROR = re.compile(r"#(?:DIV/0!|REF!|N/A|VALUE!|NAME\?|NUM!|NULL!)")
_LEFT_OUT = re.compile(r"n\.?i\.?c\.?|not in contract|(?:included|incl\.?|excluded|by others|by owner)", re.I)
_EMPTY_ERROR = re.compile(r"#DIV/0!")                 # what an empty row's percent gives; #N/A is a lookup that failed
_CHECK_ROW = re.compile(r"^(?:check|chk|ck|proof)(?:\s+(?:total|sum|figure))?\W*$", re.I)
_CONTRACT_SUM = re.compile(r"^(?:original|base|revised|adjusted|current|new)\s+(?:sub)?contract(?:\s+(?:sum|amount|value|price))?\W*$", re.I)
_PENDING = re.compile(r"\b(?:pending|proposed|unapproved|unsigned|not\s+(?:yet\s+)?(?:approved|signed))\b", re.I)
_GENERIC = re.compile(r"^(?:materials?|labou?r|equipment|equip\.?|subcontract(?:or)?s?|subs?|tools|rentals?|freight|delivery|tax|sales tax|other|misc\.?|miscellaneous|hotels?|lodging|meals|per diem|fuel|travel|engineering|supervision"
                      r"|(?:labou?r|materials?|equipment)\s*(?:&|and|/|,)\s*(?:labou?r|materials?|equipment))\W*$", re.I)

TOTAL_WORD = re.compile(r"\b(?:sub\s*-?\s*)?totals?\b|\b(?:brought|carried|balance)\s+forward\b|\bsum of\b|^(?:(?:carried|brought)\s+)?(?:forward\s+)?from\s+(?:the\s+)?(?:previous\s+|last\s+|prior\s+)?(?:page|sheet)\b", re.I)
GRAND = re.compile(r"^(?:grand\s+totals?|totals?|(?:total\s+)?(?:contract|subcontract|project|job|base\s+(?:bid|contract)|schedule(?:\s+of\s+values)?|sov)\s+(?:totals?|sum|amount|price|value)"
                   r"|totals?\s+(?:base\s+)?(?:contract|subcontract|project|job|schedule|bid|price|amount|cost|value)(?:\s+(?:sum|amount|price|value|of values))?)\s*[:.]*$", re.I)
MARKUP = re.compile(r"^(?:overhead|o\s*&\s*p|profit|mark\s*-?\s*up)(?:\s*(?:and|&|\+|/|,)\s*(?:overhead|profit|fee))*(?:\s+at)?[\s\d.,%()@:-]*$", re.I)   # never "Overhead doors"
RETAINAGE_ROW = re.compile(r"^(?:less\s+)?(?:retainage|retention)(?:\s+(?:held|withheld|to date|amount|\(?\d+(?:\.\d+)?%\)?))*\W*$", re.I)
# A change order adds its own line when it is signed, so its row is left out of the schedule. Only plain
# words do that: a looser one keeps its line and says it may be one, and "CO2 sensors" is work like any other.
_CO_CODE = r"(?:P?CO|P?COR|[OSC]CO|CCD|C\.\s?O\.?|C/O)"
CO_ITEM = re.compile(rf"^{_CO_CODE}[\s#.\-]*\d+$", re.I)
CO_CLEAR = re.compile(rf"\b(?i:change\s+(?:orders?|directives?)|contract\s+modifications?)\s*(?i:#|no\.?|number)?\s*-?\s*\d+\b|(?<![\w.]){_CO_CODE}\s*(?:#|(?i:no)\.?\s*)\s*\d+\b"
                      r"|^(?:PCO|P?COR|[OSC]CO|CCD)[\s.\-]*\d+$"
                      r"|^(?i:(?:(?:approved|pending|executed|signed|deductive|additive|owner|subcontract)\s+)*change\s+orders?)\b(?!\s+(?i:allowance|contingency|management|processing|markup|fee|coordination))")
_NOT_CO = re.compile(r"^C\.?O\.?\s*-?\s*2?\s*(?:sens|detect|monitor|alarm|gas\b|syst|tank|suppress)|^C\.O\.\s*-?\s*\d+\s*(?:\"|''|\u201d|-?\s*in\b|-?\s*inch)", re.I)
CO_LOOSE = re.compile(rf"(?<![\w.]){_CO_CODE}[\s.\-]*(?<!\bCO)(?<!\bCO[\s\-])\d{{1,3}}\b|(?<![\w.])CO[\s\-]*(?!0*2\b)\d{{1,3}}\b" r"|^CO\s*-?\s*0*2\b|\b(?:ASI|CE|CWO|RFP|T\s*&\s*M)\b[\s#.\-]*(?i:no\.?|ticket|tag)?[\s#.\-]*\d+|(?i:\b(?:change|bulletin|mod|modification|extra\s+work(?:\s+orders?)?|field\s+(?:order|directive)|work\s+directive|amendment|supplement(?:al)?\s+agreement)\s*(?:#|no\.?|number)?\s*-?\s*\d+\b"
                      r"|\bchange\s+(?:orders?|directives?|requests?)\b|\b(?:change|chg)\.?\s+ord(?:er)?s?\b)"
                      r"|(?<![\w.])(?:CR|RCO|FCO|CHG)[\s#.\-]*(?:(?i:no)\.?\s*)?\d+\b|^CO\s+(?i:one|two|three|four|five|six|seven|eight|nine|ten)\b"
                      r"|^(?i:contract\s+amendment\b|amendment\s*[:\-\u2013\u2014]|supplemental\s+agreement\b|extras?(?:\s*:|\s+[\-\u2013\u2014])\s*\S|(?:additional|added)\s+work\s*[:\-\u2013\u2014]\s*\S)")
CO_LOOSE_ITEM = re.compile(r"^(?:CE|CR|RCO|FCO|CHG|ASI|CWO|MOD|EWO)[\s#.\-]*\d+$", re.I)
CO_TITLE = re.compile(r"\b(?i:change\s+orders?)\b|(?<![\w.])(?:P?CO['\u2019]?[sS]|C\.\s?O\.?['\u2019]?[sS])(?!\w)"
                      r"|^(?i:(?:(?:approved|pending|contract|executed|signed|owner)\s+)*changes(?:\s+to\s+(?:the\s+)?contract)?|(?:approved|pending|contract)\s+modifications)\W*$")
CO_NOT_TITLE = re.compile(r"\b(?:no|not|excl\w*|without|before|prior\s+to|less|incl\w*|with|plus|and|original|base)\b", re.I)
CO_LOOSE_TITLE = re.compile(r"^(?:(?:approved|pending)\s+)?(?:modifications?|(?:contract\s+)?amendments?|supplemental\s+agreements?|additions(?:\s*(?:and|&|/)\s*deduct\w*)?|adds?\s*(?:and|&|/)\s*deducts?|change\s+requests?|co\s+log|extras?|extra\s+work|(?:additional|added)\s+work|bulletins?|t\s*&\s*m(?:\s+(?:work|tickets?))?)\W*$", re.I)
CO_PART = re.compile(r"^(?:not\s+yet\s+|un)?(?:approved|pending|executed|signed|proposed|submitted|additive|additions?|deductive|deductions?|deducts?|adds?|credits?|continued|cont'?d)\b", re.I)
BASE_TITLE = re.compile(r"^(?:base|original)\b", re.I)


def _co_row(desc: str, item: str) -> str:
    """"clear" for a change order's row, "loose" for one that may be, "" for any other."""
    if CO_ITEM.match(item):
        return "clear"
    if _NOT_CO.match(desc):
        return ""
    return "clear" if CO_CLEAR.search(desc) else "loose" if CO_LOOSE.search(desc) or CO_LOOSE_ITEM.match(item) else ""


def _co_cell(row: list[str], cols: dict[str, list[int]]) -> str:
    """"CO # 2" in a column whose heading isn't known, on a sheet with no item column."""
    return "" if "item" in cols else next((x for x in row if x and CO_ITEM.match(x)), "")


_CO_NUMBER = re.compile(r"(?:p ?c ?o|c ?o|c/o|p?cor|change orders?|change) (?:#|no|num|number)|p?co|c/o")   # a heading over the change order's number
_CO_KIND = re.compile(r"\b(?:type|phase|category|class|kind|status|group|source|section|division|code)\b")       # and over a word or a code for what the row is
_CO_WORD = re.compile(r"(?:(?:approved|pending|executed|signed|additive|deductive|owner)\s+)*(?:change\s+orders?|c\.?o\.?|c/o)\s*(?:#|no\.?)?\s*\d*", re.I)
_CO_NEAR = re.compile(r"\bchange|\bchg|c\.?\s?o\b|c/o|co[\s#.\-]*\d|\bp?cor\b|\bccd\b", re.I)


def _co_columns(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]]) -> list[tuple[int, str]]:
    """The columns beside the words and the figures that may say a row is a change order: (column,
    "number", "kind" or "words"). Only the ones that say so somewhere."""
    if table["given"] and not any(table["names"]):
        return []
    read = {k for f, held in cols.items() if f not in ("item", "description", "change", "progress", "held") for c in held for k in spans[c]}
    read |= {k for f in ("item", "description") for c in cols.get(f, [])[:1] for k in spans[c]}
    out = []
    for c, name in enumerate(table["names"]):
        words = _words(name)
        if c in read or not words:
            continue
        kind = "number" if _CO_NUMBER.fullmatch(words) or _CO_NUMBER.fullmatch(_bare_letter(words)) else "kind" if _CO_KIND.search(words) else "" if table["raw"][c] in ("change", "progress", "held") else "words"
        if kind and any(c < len(r) and r[c] and (kind == "number" or _CO_NEAR.search(r[c])) for _, _, r in table["body"]):
            out.append((c, kind))
    return out


def _co_marked(row: list[str], marked: list[tuple[int, str]]) -> str:
    """What those columns say of a row: "clear" only for a code or the words themselves in a short cell. A
    note, or a bare number under CO #, keeps the line and says it may be a change order."""
    found = ""
    for c, kind in marked:
        cell = _plain(row[c]) if c < len(row) else ""
        if not cell or _NONE.fullmatch(cell):
            continue
        if kind != "words" and (CO_ITEM.match(cell) or kind == "kind" and _CO_WORD.fullmatch(cell)):
            return "clear"
        if kind == "number":
            # 0 or "Base" is the contract's own; dollars are what the change comes to, not its number.
            found = found or ("loose" if re.search(r"[1-9]", cell) and not re.search(r"[$.,]|\d{4}", cell) or _CO_WORD.fullmatch(cell) else "")
        elif CO_CLEAR.search(cell) or CO_ITEM.match(cell) and not _NOT_CO.match(cell):
            found = "loose"
    return found


def _co_title(desc: str) -> str:
    """The same for a title over rows: "loose" too when it names change orders beside other work."""
    if CO_TITLE.search(desc):
        if BASE_TITLE.match(desc) or re.search(r"\b(?:no|excl\w*|without|not\s+incl\w*)\b", desc, re.I):
            return ""
        return "loose" if CO_NOT_TITLE.search(desc) else "clear"
    return "clear" if CO_CLEAR.search(desc) else "loose" if CO_LOOSE_TITLE.match(desc) else ""


_PERCENT = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{1,2})?)\s*%")


def _ask(reason: str, table: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"lines": [], "warnings": [], "op_pct": "", "header": bool(table.get("header")), "ask": reason, "columns": table["columns"], **more}


def _letter_list(cols: list[int], names: list[str], most: int = 0) -> str:
    said = [f"{column_letter(c)}" + (f" (“{names[c][:40]}”)" if c < len(names) and names[c] else "") for c in cols[:most or len(cols)]]
    if most and len(cols) > most:
        return f"{', '.join(said)} and {len(cols) - most} more"
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


_QUALIFIER = re.compile(r"(?:(?:net|gross|each|unit|per|after|before|less|excl\w*|incl\w*|with|without|plus|released|paid|held|this|current|previous|prior|last|period|month|to|date|revised|adjusted|amended|of|"
                        r"retainage|retention|change|orders?|cos?|[lsc][fy]|tons?|hour|remaining|\d+ ?%)(?: |$))+")


def _goes_with(row: list[str], names: list[str]) -> bool:
    """Whether a row only says more of the headings over or under it: each of its cells is by a figure's
    heading, and has nothing but the words that change what the figure is."""
    held = [(c, x) for c, x in enumerate(row) if x and x != "$"]
    return bool(held) and all(c < len(names) and names[c] and _head(names[c]) not in ("item", "description", "unit") and _QUALIFIER.fullmatch(_opened(x, True)) for c, x in held)


def _table(rows: list[tuple[int, str, list[str]]], columns: list[str] | None, anywhere: bool, work: list[int] | None = None) -> dict[str, Any] | None:
    """Where the headings are, what each column is, and the rows under them. None with no headings
    and no columns given."""
    work = work or [MAX_WORK]
    try:
        at = _find_headings(rows, anywhere, work)
    except _TooMuch:
        at = None
    if at is None and columns is None:
        return None
    if at is None:   # headings nobody knows, over the columns the person picked: not a line
        picked = [c for c, f in enumerate(columns or []) if f in FIGURES]
        for i, (_, _, r) in enumerate(rows[:HEADING_ROWS]):
            if any(c < len(r) and _numeric(r[c]) for c in picked):
                break
            if picked and any(c < len(r) and re.search(r"[A-Za-z]", r[c]) for c in picked) and not any(_numeric(x) for x in r):
                at = (i, 1)
    first, span = at or (0, 0)
    heads = [r for _, _, r in rows[first:first + span]]
    names = _joined(heads)
    if at is not None and not _marker_row(rows[first + span - 1][2]):   # "(Net)" or "per LF" on a line of its own, over or under its heading
        if first and _goes_with(rows[first - 1][2], names):
            first, span = first - 1, span + 1
        if first + span < len(rows) and _goes_with(rows[first + span][2], names):
            span += 1
        heads = [r for _, _, r in rows[first:first + span]]
        names = _joined(heads)
    body = rows[first + span:]
    width = min(MAX_COLS, max((len(r) for _, _, r in rows[first:]), default=0))
    names += [""] * (width - len(names))
    fields = [_head(h) for h in names[:width]]
    if columns is None and "description" not in fields:
        # Words down a column with no heading, beside the item numbers: what each line is.
        worded = [c for c in range(width) if not names[c] and 2 * sum(1 for _, _, r in body if c < len(r) and re.search(r"[A-Za-z]{3}", r[c])) > len(body)]
        if len(worded) == 1 and "item" in fields:
            fields[worded[0]] = "description"
    raw, chosen = fields, []
    if columns is not None:   # a column left as Not used is still known for a percent, a change or a count done
        chosen = [(columns[c] if c < len(columns) else "") or "" for c in range(width)]
        fields = [f or (raw[c] if raw[c] in ("pct", *KNOWN) and raw[c] != "override" else "") for c, f in enumerate(chosen)]
        if "pct" in chosen:
            fields = ["" if f == "pct" and not chosen[c] else f for c, f in enumerate(fields)]
    shown = []
    for c in range(width):
        samples = []
        for _, _, r in body:
            if c < len(r) and r[c] and len(samples) < 3 and not _marker_row(r):
                samples.append("(no saved value)" if UNSAVED in r[c] else r[c][:40])
        if samples or names[c]:
            shown.append({"n": c, "letter": column_letter(c), "heading": names[c][:80], "samples": samples, "field": fields[c] if fields[c] in FIELDS else ""})
    return {"header": at is not None, "first": first, "span": span, "heads": heads, "names": names, "fields": fields, "body": body, "columns": shown,
            "above": rows[:first], "head_row": rows[first][0] if rows else 0, "given": columns is not None, "raw": raw,
            "picked": set(chosen), "work": work, "memo": {}}


def _spans(table: dict[str, Any]) -> list[range]:
    """The columns each column owns: a heading over merged cells, or over a $ sign and its figure, also
    owns the columns beside it with no heading of their own. A choice the person made is one column."""
    fields, names = table["fields"], table["names"]
    if table["given"]:
        return [range(c, c + 1) for c in range(len(fields))]
    headed = [c for c in range(len(fields)) if names[c] or fields[c]]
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
    if len(held) > 1 and cols.start < len(row) and _numeric(row[cols.start]) and not any(re.search(r"\d", c) or UNSAVED in c for c in held if c != row[cols.start]):
        return row[cols.start]   # "ask Joe" typed beside it; "plus 500 tax" could change it
    if len(held) > 1:
        raise SovError(f"there are {len(held)} figures where one belongs ({', '.join(h[:16] for h in held[:3])})")
    return held[0] if held else ""


_BAD = Decimal("NaN")                # a cell that isn't a figure (_read_down)


def _read_down(table: dict[str, Any], span: range, percent: bool = False) -> list[Decimal | None]:
    """The figure in a column on each row, None for an empty cell and _BAD for one that isn't a figure.
    Read once, however many columns it is set beside; the rows that name the columns are empty."""
    memo, key = table["memo"], (span.start, span.stop, percent)
    if key not in memo:
        _spend(table["work"], 4 * len(table["body"]))
        out: list[Decimal | None] = []
        for row, marks in zip((r for _, _, r in table["body"]), _marks(table)):
            try:
                cell = "" if marks else _figure(row, span)
                out.append(_number(cell.rstrip("%") if percent else cell, "") if cell else None)
            except SovError:
                out.append(_BAD)
        memo[key] = out
    return memo[key]


def _marks(table: dict[str, Any]) -> list[bool]:
    """Which rows only name the columns by letter."""
    if "marks" not in table["memo"]:
        table["memo"]["marks"] = [_marker_row(r) for _, _, r in table["body"]]
    return table["memo"]["marks"]


def _cents_down(table: dict[str, Any], span: range) -> list[int | None]:
    """The same in cents: 0 for an empty cell, None for one that isn't a figure or is too large."""
    memo, key = table["memo"], (span.start, span.stop, "cents")
    if key not in memo:
        most = Decimal(sov.MAX_RATE_CENTS)
        out: list[int | None] = []
        for v in _read_down(table, span):
            cents = 0 if v is None else None if v is _BAD else (v * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
            out.append(None if cents is None or abs(cents) > most else int(cents))
        memo[key] = out
    return memo[key]


def _same_figures(table: dict[str, Any], spans: list[range], cols: list[int]) -> bool:
    """Whether these columns say the same on every row, but for cells left empty."""
    _spend(table["work"], len(table["body"]) * max(1, len(cols) // 4))
    return not any(_BAD in held or len(set(held) - {None}) > 1 for held in zip(*(_read_down(table, spans[c]) for c in cols)))


def _pick(table: dict[str, Any], spans: list[range]) -> tuple[dict[str, list[int]], str, str]:
    """({field: its columns, the one read first}, why the person must say which is which or "", why
    the billed columns can't be used or "")."""
    fields, names = table["fields"], table["names"]
    cols: dict[str, list[int]] = {}
    for c, f in enumerate(fields):
        if f in FIELDS or f in KNOWN:
            cols.setdefault(f, []).append(c)
    if "description" in cols:   # "Line item" beside "Description of Work" is the number, not the words
        # one that names a code ("Budget Code Description") comes last, and of two others the one with words on more rows.
        worded = {c: sum(1 for _, _, r in table["body"] if c < len(r) and re.search(r"[A-Za-z]{2}", r[c])) for c in cols["description"]}
        most = max(worded.values())
        cols["description"].sort(key=lambda c: (not worded[c], worded[c] * 2 < most, bool(re.search(r"\b(?:code|budget|cost|phase|category|trade)\b", _words(names[c]))), "description" not in _words(names[c]), -worded[c]))
    if len(cols.get("item", [])) > 1:   # the line's own number, before a contract number that is the same on every row
        differ = {c: len({r[c] for _, _, r in table["body"] if c < len(r) and r[c]}) for c in cols["item"]}
        cols["item"].sort(key=lambda c: (not differ[c], not _BEST_ITEM.search(_bare_letter(_words(names[c]))), differ[c] < 2, c))
    if "description" not in cols and "item" in cols and not table["given"]:
        for c in cols["item"]:
            words = sum(1 for _, _, r in table["body"] if any(re.search(r"[A-Za-z]{3}", x) for x in _held(r, spans[c])))
            if words * 2 >= len(table["body"]):
                cols["description"] = [c]
                cols["item"] = [x for x in cols["item"] if x != c]
                if not cols["item"]:
                    del cols["item"]
                break
    if "description" not in cols:
        return cols, "no column says what each line is", ""
    if not {*FIGURES} & set(cols):
        return cols, "no column is headed as the scheduled value", ""
    for f in FIGURES:
        if len(cols.get(f, [])) > 1:
            if not _same_figures(table, spans, cols[f]):
                return cols, f"columns {_letter_list(cols[f], names)} could each be the {FIELDS[f].lower()}, and they differ", ""
    if "amount" in cols and not table["given"] and any(f in cols for f in (*BILLING, "balance", "retainage")) and _bare_letter(_words(names[cols["amount"][0]])) in _AMOUNT and not _is_value(table, spans, cols) and not (
            "progress" in cols and "quantity" in cols and "rate" in cols and _multiplies(table, spans, cols["quantity"][0], cols["rate"][0], cols["amount"][0])):   # the quantity done has a column of its own
        # "Total" beside "This period" may as well be the total to date.
        return cols, f"column {_letter_list(cols['amount'][:1], names)} could be the scheduled value or what is billed", ""
    if "amount" not in cols and any(f in cols for f in BILLING) and "quantity" not in cols:
        return cols, "no column is headed as the scheduled value", ""
    doubled = next((f for f in (*BILLING, "retainage") if len(cols.get(f, [])) > 1 and not _same_figures(table, spans, cols[f])), "")
    return cols, "", f"Columns {_letter_list(cols[doubled], names)} could each be “{FIELDS[doubled]}”, and they differ." if doubled else ""


def _suggested(table: dict[str, Any]) -> dict[str, Any]:
    """The table with one of its value columns put forward when there are several: the last one before the
    billed columns (a revised value stands after the original), and a bill's bare Amount as this period."""
    fields = list(table["fields"])
    values, billed = [c for c, f in enumerate(fields) if f == "amount"], [c for c, f in enumerate(fields) if f in BILLING]
    if len(values) > 1:
        strong = [c for c in values if _STRONG.search(_bare_letter(_words(table["names"][c])))] or values
        strong = [c for c in values if c in strong or re.search(r"\b(?:revised|adjusted|current|to date)\b", _words(table["names"][c]))]
        best = max([c for c in strong if not billed or c < billed[0]] or strong[:1])
        for c in values:
            if c != best:
                fields[c] = "this" if "previous" in fields and "this" not in fields and c not in strong else ""
    seen = False
    for c, f in enumerate(fields):
        if f == "pct":
            fields[c], seen = "" if seen else f, True
    return {**table, "columns": [{**x, "field": fields[x["n"]] if fields[x["n"]] in FIELDS else ""} for x in table["columns"]]}


def _cents(row: list[str], span: range) -> int | None:
    """The dollars in a column on this row, 0 when it is empty, None when it isn't a figure."""
    try:
        return _money(_figure(row, span), "")[0] or 0
    except SovError:
        return None


def _every(table: dict[str, Any], spans: list[range], columns: list[int], holds: Any) -> bool:
    """Whether holds(the columns' cents) on every row with figures in them, and there is such a row."""
    seen, visited = False, 0
    try:
        for figures, held in zip(zip(*(_read_down(table, spans[c]) for c in columns)), zip(*(_cents_down(table, spans[c]) for c in columns))):
            visited += 1
            if not any(v is not None and v is not _BAD for v in figures) and not any(
                    v is _BAD and any(_numeric(x) for x in _held(table["body"][visited - 1][2], spans[c])) for v, c in zip(figures, columns)):
                continue
            if None in held or not holds(*held):
                return False
            seen = seen or all(held[:2])
        return seen
    finally:
        _spend(table["work"], visited * max(1, len(columns) // 4))


def _multiplies(table: dict[str, Any], spans: list[range], quantity: int, rate: int, amount: int) -> bool:
    """Whether quantity times price is the amount on every row with a price and an amount, and more than one of something is."""
    key = ("times", spans[quantity], spans[rate], spans[amount])
    if key in table["memo"]:
        return table["memo"][key]
    many, visited, cent = False, 0, Decimal("0.01")
    fits = True
    for q, r, a in zip(*(_read_down(table, spans[c]) for c in (quantity, rate, amount))):
        visited += 1
        if q is _BAD or r is _BAD or a is _BAD:
            if any(_numeric(x) for c in (rate, amount) for x in _held(table["body"][visited - 1][2], spans[c])):
                fits = False
                break
        elif r and a:
            if q is None or abs(q * r - a) > cent:
                fits = False
                break
            many = many or q != 1
    _spend(table["work"], visited)
    table["memo"][key] = fits and many
    return fits and many


def _is_value(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]]) -> bool:
    """"Amount" beside billed columns is the scheduled value when it less the total to date is the balance on every row."""
    return len(cols["amount"]) == 1 and "to_date" in cols and "balance" in cols and _every(
        table, spans, [cols["amount"][0], cols["to_date"][0], cols["balance"][0]], lambda a, done, left: abs(a - done - left) <= 1)


def _settled(table: dict[str, Any], spans: list[range]) -> dict[str, Any]:
    """The table with the headings that say little settled by what stands under them and beside them:
    Units over words is the unit, a bare Total that is what was billed is the total to date, Billed that
    the balance bears out is too, and a client's price beside the contractor's cost is the value."""
    fields, names, words = list(table["fields"]), table["names"], [_bare_letter(_words(h)) for h in table["names"]]
    if table["given"]:
        return table
    where = lambda f: [c for c, x in enumerate(fields) if x == f]
    held = lambda c: [x for _, _, r in table["body"] for x in _held(r, spans[c])]
    only_words = lambda c: bool(h := held(c)) and not any(_numeric(x) for x in h)
    for c in where("quantity"):
        if words[c] == "units" and not where("unit") and only_words(c):
            fields[c] = "unit"
    if "digitizer item" in words and where("unit") and not where("quantity") and not where("amount") and len(where("rate")) == 1 and words[where("rate")[0]] == "unit value":
        fields[where("rate")[0]] = "quantity"      # a takeoff's Unit value is how many
    if where("override") and not any(where(f) for f in FIGURES):   # on every line that has a figure, it is the value; on some of them, the value is somewhere else
        over, aside = where("override")[0], set(where("item") + where("description"))
        if all(_nonzero(r, spans[over]) for (_, _, r), marks in zip(table["body"], _marks(table)) if not marks and any(_nonzero(r, spans[c]) for c in range(len(fields)) if c not in aside)):
            fields[over] = "amount"
    values = where("amount")
    bare = [c for c in values if words[c] in ("schedule", "scheduled", "contract")]
    made = {v for v in values if any(_multiplies(table, spans, q, r, v) for q in where("quantity") for r in where("rate"))} if bare and len(values) > 1 else set()
    for c in bare:   # "Schedule" over A, B: which bid schedule, not what it is worth
        if only_words(c) or made - {c}:
            fields[c] = "other"
    if len(where("amount")) > 1:   # Current SOV at 0.00 on every row, beside New SOV
        empty = [c for c in where("amount") if not any(re.search(r"[1-9]", x) for x in held(c))]
        for c in empty if len(empty) < len(where("amount")) else []:
            fields[c] = "other"
    for c in where("this"):   # Original, Change, Change, Current: the contract's four columns
        if words[c] in ("current", "current value") and "change" in fields[max(0, c - 1):c]:
            fields[c] = "amount"
    values = where("amount")
    if where("override") and len(values) == 2 and any(words[c] in ("subtotal", "sub total") for c in values):   # the export's own answer stands in a last Amount
        sub, last = sorted(values, key=lambda c: words[c] not in ("subtotal", "sub total"))
        if _every(table, spans, [last, sub, where("override")[0]], lambda a, s, o: a in (s, o)) or _every(table, spans, [last, where("override")[0], sub], lambda a, o, s: a in (s, o)):
            fields[sub] = fields[where("override")[0]] = "made"
    quantity, rates, values = where("quantity"), where("rate"), where("amount")
    if len(quantity) == 1 and len(rates) == 2 and not values:   # "$/Unit | Cost", where one is the quantity times the other
        fits = [v for r, v in (rates, rates[::-1]) if _multiplies(table, spans, quantity[0], r, v)]
        if len(fits) == 1:
            fields[fits[0]] = "amount"
            rates, values = where("rate"), fits
    cost = lambda c: bool(re.search(r"\bcosts?\b", words[c]))
    if not quantity and len(rates) == len(values) == 1:   # Hours | Rate | Total: what the price is multiplied by is the quantity
        counts = [c for c, f in enumerate(fields) if f == "other" and names[c] and not cost(c) and _multiplies(table, spans, c, rates[0], values[0])]
        if len(counts) == 1:
            fields[counts[0]] = "quantity"
    elif len(quantity) == 1 and len(values) == 1 and len(rates) > 1:   # Unit Cost | Unit Price: the one the total is made of, unless that is the cost
        fits = [c for c in rates if _multiplies(table, spans, quantity[0], c, values[0])]
        if len(fits) == 1 and not cost(fits[0]) and all(cost(c) for c in rates if c != fits[0]):
            fields = ["other" if c in rates and c != fits[0] else f for c, f in enumerate(fields)]
    elif len(quantity) == 1 and len(values) == 2 and not rates:   # Bid Price | Bid Total
        fits = [(r, v) for r, v in (values, values[::-1]) if not cost(r) and _multiplies(table, spans, quantity[0], r, v)]
        if len(fits) == 1:
            fields[fits[0][0]] = "rate"
    if len(where("rate")) == 1:   # "This Period | Period Cost": how many, then what they come to
        for c in [c for f in BILLING for c in where(f)]:
            if c + 1 < len(fields) and fields[c + 1] == "other" and names[c + 1] and _multiplies(table, spans, c, where("rate")[0], c + 1):
                fields[c] = "progress"
    done, stored = where("to_date"), where("stored")
    if len(done) == 2 and len(stored) == 1:   # an EJCDC form's work to date, then with its stored materials
        work, both = sorted(done, key=lambda c: "stored" in words[c])
        if "stored" in words[both] and "stored" not in words[work] and _every(table, spans, [both, work, stored[0]], lambda t, w, s: abs(t - w - s) <= 1):
            fields[work] = "work"
    before = where("previous")
    if len(before) > 1 and (where("to_date") or where("balance")):   # an invoice export's retainage, told again after the work
        ended = max(where("to_date") + where("balance"))
        for c in before[1:]:
            if c > ended > before[0] and any(re.search(r"\bret(?:ained|ainage|ention)\b", w) for w in words[c + 1:c + 3]):
                fields[c] = "held"
    values = where("amount")
    if len(values) == 2 and not where("this") and len(where("previous")) == len(where("to_date")) == 1:   # "Amount" under This Period
        weak = [c for c in values if not _STRONG.search(words[c])]
        if len(weak) == 1 and _every(table, spans, [where("to_date")[0], weak[0], where("previous")[0], *where("stored")], lambda done, *parts: abs(done - sum(parts)) <= 1):
            fields[weak[0]] = "this"
    strong = [c for c in where("amount") if _STRONG.search(words[c])]
    billed = [c for f in ("previous", "this", "stored") for c in where(f)]
    left = where("balance")
    against = lambda c: (len(left) == 1 and _every(table, spans, [strong[0], c, left[0]], lambda a, done, rest: abs(a - done - rest) <= 1)
                         or len(billed) == len({fields[b] for b in billed}) > 1 and _every(table, spans, [c, *billed], lambda done, *parts: abs(done - sum(parts)) <= 1))
    if len(strong) == 1 and not where("to_date"):
        rest = [c for c in where("amount") if c != strong[0]]
        if len(rest) == 1 and words[rest[0]] in ("total", "total amount") and (left or billed) and against(rest[0]):
            fields[rest[0]] = "to_date"
        elif not rest and len(where("billed")) == 1 and not where("previous") and not where("this") and against(where("billed")[0]):
            fields[where("billed")[0]] = "to_date"
    elif len(where("amount")) == 1 and not where("to_date") and len(where("billed")) == 1 and len(left) == 1 and not where("previous") and not where("this"):
        strong = where("amount")
        if against(where("billed")[0]):
            fields[where("billed")[0]] = "to_date"
    fields = ["other" if f == "billed" or f in BILLING and _net_of(names[c]) else f for c, f in enumerate(fields)]
    sells = [c for c in where("amount") if _CLIENTS.fullmatch(words[c])]
    costs = [c for c, f in enumerate(fields) if f in ("amount", "rate") and re.search(r"\bcosts?\b", words[c])]
    sold = len(sells) == 1 and bool(costs) and len(where("quantity")) < 2 and set(where("amount")) <= {*sells, *costs} and _whole_sells(table, spans, sells[0], where("quantity"), costs, fields)
    if sold:
        fields = ["other" if c in costs else f for c, f in enumerate(fields)]
    if fields == table["fields"]:
        return table
    return {**table, "sold": sold, "fields": fields, "columns": [{**x, "field": fields[x["n"]] if fields[x["n"]] in FIELDS else ""} for x in table["columns"]]}


def _whole_sells(table: dict[str, Any], spans: list[range], sell: int, quantity: list[int], costs: list[int], fields: list[str]) -> bool:
    """Whether the client's price is the whole line's, not the price of one: on every row it is at least
    what the whole line costs, and on one of them the quantity tells the two apart. With no quantity
    column there is only the line, unless a cost is headed as for one."""
    apart = not quantity
    if not quantity and any(re.search(r"\b(?:unit|per|each)\b", _words(table["names"][c])) for c in costs):
        return False
    for _, _, row in table["body"]:
        price = _cents(row, spans[sell])
        if not price or quantity and not _held(row, spans[quantity[0]]):
            continue
        try:
            count = (_number(_figure(row, spans[quantity[0]]), "") or 0) if quantity else 1
        except SovError:
            return False
        whole = [_cents(row, spans[c]) or 0 for c in costs if fields[c] == "amount"] + [int((_cents(row, spans[c]) or 0) * count) for c in costs if fields[c] == "rate"]
        if not whole or not max(whole) or price < max(whole):
            return False
        apart = apart or count >= 2
    return apart


def _unread(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]]) -> list[int]:
    """The columns with a heading and figures that no field was found for."""
    if table["given"]:
        return []
    used = {c for held in cols.values() for c in held}
    out = []
    body = [r for _, _, r in table["body"] if not _marker_row(r)]
    for c, h in enumerate(table["names"]):
        if h and c not in used and not re.search(r"%|\b(?:percent|percentage|pct)\b", h, re.I):
            figures = [x for r in body for x in _held(r, spans[c]) if _numeric(x) and re.search(r"[1-9]", x)]
            if any(not x.endswith("%") for x in figures):
                out.append(c)
    return out


def _unknown(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]]) -> list[int]:
    """Every column nothing is known of: a heading that isn't one read, or figures under no heading."""
    known = {k for held in cols.values() for c in held for k in spans[c]}
    body = [r for _, _, r in table["body"] if not _marker_row(r)]
    return [c for c, h in enumerate(table["names"]) if c not in known
            and not (h and re.search(r"%|\b(?:percent|pct)\b", h, re.I)) and any(c < len(r) and _numeric(r[c]) and (h or re.search(r"[1-9]", r[c])) for r in body)]


def _uncertain(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]], unread: list[int]) -> str:
    """Why the lines' values can't be told without guessing, or "": a column that isn't read could be
    the price, or the quantity beside it."""
    names = table["names"]
    if table["given"]:
        return ""
    column = lambda c: _letter_list([c], names)
    if "amount" not in cols and "rate" in cols and "quantity" not in cols:
        c = cols["rate"][0]
        if done := [k for k in cols.get("progress", []) if any(_nonzero(row, spans[k]) for _, _, row in table["body"]) and not _summed(table, spans, c)]:   # "Qty (This Period) | Price"
            return f"column {column(c)} may be the price of one, and column {column(done[0])} how many"
        if not _BARE.fullmatch(_bare_words(names[c])) or _for_one(names[c]):
            return f"column {column(c)} is a price for one, and no column is headed as the quantity"
        if unread:
            return f"column {column(unread[0])} has figures too, so column {column(c)} may not be the whole price"
        units = {x.strip(".").lower() for _, _, r in table["body"] for x in (_held(r, spans[cols["unit"][0]]) if "unit" in cols else [])}
        if units - {"ls", "lump", "lump sum", "lot", "job", "ea", "each", "1"}:
            return f"column {column(c)} may be a price for one unit, and no column is headed as the quantity"
        return ""
    weak = "amount" in cols and not _STRONG.search(_bare_letter(_words(names[cols["amount"][0]]))) and not table.get("sold")   # "Bid Price" or "Total" could be for one
    if {"amount", "rate", "quantity"} <= set(cols):   # "Bid Price" and "Price": which is for one?
        fits = apart = 0
        for q, r, a in zip(*(_read_down(table, spans[cols[f][0]]) for f in ("quantity", "rate", "amount"))):
            if q is _BAD or r is _BAD or a is _BAD:
                continue
            if q and r and a and abs(q) != 1 and q * a == r:   # -1 at 200 is -200, and says nothing
                return f"column {column(cols['rate'][0])} is the quantity times column {column(cols['amount'][0])}, so it may be the scheduled value"
            if q and a and r is None and q != 1 and _BARE.fullmatch(_bare_words(names[cols["amount"][0]])):
                return f"columns {_letter_list([cols['amount'][0], cols['rate'][0]], names)} are both prices, and one of them is blank on some rows"
            if q and r and a and q != 1:
                near = abs(q * r - a) <= abs(a) / 100
                fits, apart = fits + near, apart + (not near)
        if weak and apart > 1 and not fits:
            return f"column {column(cols['amount'][0])} is read as the value, but it isn't the quantity times column {column(cols['rate'][0])} on any row"
    if {"amount", "rate"} <= set(cols):   # "Units Complete" times the price: what was earned so far, not what the line is worth
        rate, value = cols["rate"][0], cols["amount"][0]
        done = next((c for c in cols.get("progress", []) if _multiplies(table, spans, c, rate, value)), None)
        if done is not None and not ("quantity" in cols and _multiplies(table, spans, cols["quantity"][0], rate, value)):
            return f"column {column(value)} is column {column(done)} times the price, so it may be what is billed and not the scheduled value"
    if {"amount", "rate"} <= set(cols) and "quantity" not in cols and _BARE.fullmatch(_bare_words(names[cols["amount"][0]])):
        return f"columns {_letter_list([cols['amount'][0], cols['rate'][0]], names)} are both prices, and no column is headed as the quantity"
    if "amount" in cols and "unit" in cols and not {"quantity", "rate"} & set(cols):   # "LF | Bid Price": of the line, or of one foot?
        c = cols["amount"][0]
        if (_BARE.fullmatch(_bare_words(names[c])) and re.search(r"\b(?:price|cost)\b", _words(names[c])) and not _summed(table, spans, c)
                and any(_UNIT_WORD.fullmatch(x) and not _LUMP.fullmatch(x) for _, _, r in table["body"] for x in _held(r, spans[cols["unit"][0]]))):
            return f"column {column(c)} may be the price of one, and no column is headed as the quantity"
    if not unread:
        return ""
    if "amount" in cols and not weak:
        c = cols["amount"][0]
        counts = [k for k in unread if _QUANTITY_LIKE.search(_words(names[k]))]
        if counts and "quantity" not in cols and _BARE.fullmatch(_bare_words(names[c])) and not _summed(table, spans, c):   # "LF | Contract Price"
            return f"column {column(c)} may be the price of one, and column {column(counts[0])} how many"
        return ""
    # Where the other columns add up or multiply to the value on every row, they are what it is made of.
    rows = filled = made_up = 0
    here, over, apart = ({c: 0 for c in unread} for _ in range(3))
    nothing = [None] * len(table["body"])
    figures = zip(*(_read_down(table, spans[cols[f][0]]) if f in cols else nothing for f in ("quantity", "rate", "amount")))
    beside = zip(*(_read_down(table, spans[c], True) for c in unread))
    for (q, r, a), across in zip(figures, beside):
        if q is _BAD or r is _BAD or a is _BAD:
            continue
        value = a if a is not None else q * r if q is not None and r is not None else None
        if value is None and q is None and r is None:
            continue
        rows += 1
        others, held = [], []
        for c, x in zip(unread, across):
            if x and x is not _BAD:
                here[c] += 1
                others.append(x)
                held.append((c, x))
        if others:
            filled += 1
            near = lambda x: value is not None and abs(x - value) <= Decimal("0.01")
            parts = near(sum(others))
            made_up += parts or any(near(x) for x in others) or a is not None and q is not None and r is not None and near(q * r)
            # What explains quantity x price explains only itself: the others may still be what the client pays.
            for c, x in held:
                over[c] += value is not None and abs(x) > abs(value)
                apart[c] += not parts and not near(x)
    for c in unread:
        if re.search(r"\bbalanced\b", _words(names[c])):   # HeavyBid's own figure, beside the price that was bid
            continue
        if apart[c] and re.search(r"\b(?:price|sell|selling|sale|client|owner|bid)\b", _opened(names[c], True)) or here[c] and over[c] * 2 > here[c] and not _STARTED.search(_opened(names[c], True)):
            return f"column {column(c)} differs from what the lines come to, and may be their real price"
        if apart[c] and re.search(r"\b(?:mark ?up|margin|profit)\b", _opened(names[c], True)):
            if "amount" in cols and any(re.search(r"\bcosts?\b", _words(names[k])) and _every(table, spans, [cols["amount"][0], k, c], lambda v, cost, more: abs(v - cost - more) <= 1) for k in unread if k != c):
                continue           # the cost and the markup come to the price that is read
            return f"column {column(c)} isn't in what the lines come to, so they may be at cost"
    unread = [c for c in unread if not re.search(r"\b(?:paid|payments?|received)\b", _words(names[c]))]   # money in is no part of a price
    if not unread:
        return ""
    c = max(unread, key=lambda c: here[c])
    if not filled or made_up == filled or here[c] * 2 < rows and not _QUANTITY_LIKE.search(_words(names[c])):
        return ""
    if weak:
        return f"column {column(cols['amount'][0])} is read as the value, but column {column(c)} has figures too"
    return f"column {column(c)} has figures that aren't read, and may be part of the price"


def _bare_words(heading: str) -> str:
    return _bare_letter(_words(heading))


def _summed(table: dict[str, Any], spans: list[range], c: int) -> bool:
    """Whether a total row under this column is the sum of the figures above it."""
    running = 0
    for _, _, row in table["body"]:
        cents = _cents(row, spans[c]) or 0
        if cents and any(TOTAL_WORD.search(x) for x in row):
            return cents == running
        running += cents
    return False


def _price_of(events: list[dict[str, Any]], cols: dict[str, list[int]], names: list[str], given: bool, warnings: list[str]) -> tuple[bool, str]:
    """With quantity and price columns and no line totals: (whether the price is the whole line's, why
    it can't be told or ""), by the total under it. A total that fits is put as the row's own value, so
    it is checked like any other."""
    c = cols["rate"][0]
    bare = not given and bool(_BARE.fullmatch(_bare_words(names[c]))) and not _for_one(names[c])
    column = _letter_list([c], names)
    extended = plain = 0
    fits = whole = other = False
    for e in events:
        rate = e.get("rate")
        if e["kind"] in ("line", "co") and not e["error"]:
            extended += _worth(e) or 0
            plain += int((rate or 0) * 100)
        elif e["kind"] in ("total", "total?") and not e["error"] and e["amount"] is None and rate and extended:
            cents = int(rate * 100)
            if cents == extended:
                e["amount"] = cents
                fits = fits or extended != plain   # one of each so far: it says nothing about the price
            elif cents == plain:
                whole = True
            else:
                other = True
    if whole:
        return (True, "") if bare and not other and not fits else (False, f"the total under column {column} adds up the prices without the quantities")
    if bare and other and not fits:
        return False, f"column {column} could be the price of one or of the whole line, and the total under it is neither"
    if (bare or not given and _words(names[c]) not in _RATE and _for_one(names[c]) and re.search(r"\b(?:value|amount|sum|contract|extended|extension|total)\b", _words(names[c]))) and not fits and any(e["kind"] == "line" and e.get("rate") and e.get("quantity") not in (None, 1) for e in events):
        warnings.append(f"Column {column} was read as the price of one, times the quantity. If it is the whole line's price, tap Change what each column is and pick Scheduled value.")
    return False, ""


_THREE = re.compile(r"\$?\s*[-(]?\s*\$?\s*[1-9]\d{0,2}\.\d{3}\s*[-)]?")
_DOT_THOUSANDS = re.compile(r"\D*\d{1,3}(?:(?:\.\d{3})+,\d{1,2}|(?:\.\d{3}){2,})\D*|[^\d,]*\d+,\d{1,2}\D*")   # 1.250,50 or 1.250.000 or 91,25


def _dotted(table: dict[str, Any], span: range, field: str, valued: bool) -> bool:
    """Whether this column may write its thousands with a dot: 30.000 for thirty thousand. Another figure
    on the sheet does (1.250,50), or a file with semicolons, from where that is usual; or the column has a
    zero at the end, which Excel's own numbers don't; or every figure of dollars in it could be one."""
    held = [(how, _plain(x)) for _, how, r in table["body"] for x in _held(r, span) if _numeric(x) and re.search(r"[1-9]", x)]
    three = [(how, x) for how, x in held if _THREE.fullmatch(x)]
    if not three:
        return False
    if any(_DOT_THOUSANDS.fullmatch(_plain(x)) for _, _, r in table["body"] for x in r if x[-1:].isdigit() or x[-1:] in ")-"):
        return True
    if field in ("quantity", "rate") and (valued or any(re.search(r"\d{4}\.\d|,\d{3}\.\d|\.\d{1,2}\D*$|^0?\.", x) for _, x in held)):
        return False   # checked against the line's value instead, or "1250.000" and "0.5" say the dot is a decimal point
    return (any(re.search(r"0\D*$", x) or how == "semi" for how, x in three)
            or field not in ("quantity", "rate") and all(_THREE.fullmatch(x) or re.fullmatch(r"\D*\d{1,3}\D*", x) for _, x in held))


def _undotted(cell: str, dotted: bool) -> str:
    if dotted and _THREE.fullmatch(_plain(cell)):
        raise SovError(f"{cell[:20]} could be {cell[:20].split('.')[0].lstrip('$ (-')} or {cell[:20].strip('$ ()-').replace('.', ',')}, so it isn't read")
    return cell


def _read_table(table: dict[str, Any], file: bool) -> dict[str, Any]:
    try:
        return _read_rows(table, file)
    except _TooMuch:
        return _ask("This sheet has too many rows and columns that could each be the quantity, the price or the value.", _suggested(table))


def _read_rows(table: dict[str, Any], file: bool) -> dict[str, Any]:
    spans = _spans(table)
    if table["given"]:
        # What the headings say of the columns the person left as Not used: a percent, a change, a count done.
        auto = {**table, "given": False, "fields": table["raw"]}
        try:
            table = {**table, "raw": _settled(auto, _spans(auto))["fields"]}
        except _TooMuch:          # the person's own answer is read all the same
            pass
        table["work"] = [MAX_WORK]
        table["fields"] = [f or (r if r in KNOWN else "") for f, r in zip(table["fields"], table["raw"])]
    table = _settled(table, spans)
    cols, unsure, billed_problem = _pick(table, spans)
    if unsure:
        return _ask(f"Duracash can't be sure which column is which: {unsure}.", _suggested(table))
    names = table["names"]
    warnings: list[str] = []
    notes: list[str] = []
    above = [(n, r) for n, _, r in table["above"]]
    # Another table above this one (a summary, say) has figures in it: its rows aren't only titles.
    counted = sum(1 for _, r in above if any(re.search(r"[A-Za-z]{3}", c) for c in r) and (any(re.search(r"\d[.,]\d\d", c) and _numeric(c) for c in r) or sum(1 for c in r if _numeric(c)) > 2))
    if counted:
        warnings.append(f"The headings read are on row {table['head_row']}. The rows above them have figures too, and weren't read (row{'s' if len(above) > 1 else ''} {_rows([n for n, _ in above]).split(' ', 1)[1]}): check that none of them is a line.")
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
    if "amount" in cols and "quantity" in cols and "rate" not in cols and not table["given"] and not table.get("settled") and not table.get("sold") and _BARE.fullmatch(_bare_words(names[cols["amount"][0]])):
        cols["rate"] = cols.pop("amount")   # "Bid Price" beside a quantity
    unread = _unread(table, spans, cols)
    unsure = _uncertain(table, spans, cols, unread)
    if unsure:
        return _ask(f"Duracash can't be sure what each line comes to: {unsure}.", _suggested(table))
    # A column headed "Price" or "Cost" and nothing beside it is the line's price, not a unit's.
    if "rate" in cols and "quantity" not in cols and "amount" not in cols:
        cols["amount"] = cols.pop("rate")
    dotted = {c: _dotted(table, spans[c], f, "amount" in cols) for f in (*FIGURES, *BILLING, "balance", "retainage") for c in cols.get(f, [])}

    # Where the column beside a heading has figures of its own on some rows, a figure found only there isn't the heading's.
    crowded = {c for f in FIGURES for c in cols.get(f, []) if any(c < len(row) and row[c] not in ("", "$") and sum(1 for x in _held(row, spans[c]) if not x.endswith("%")) > 1 for _, _, row in table["body"])}

    # The title block, printed again above the headings on each page: the same words, whatever the page number.
    plain = lambda row: tuple(w for c in row if (w := re.sub(r"[\d\W]+", " ", c.lower()).strip()))
    figures = lambda row: tuple(x for x in row if _numeric(x))
    titles = {plain(r) for _, r in above} - {()}
    same = {(plain(r), figures(r)) for _, r in above}      # "Application No. 4", its 4 under a money column
    again: list[int] = []

    events: list[dict[str, Any]] = []
    rounded: list[int] = []
    unsaved: list[int] = []
    in_cos = seen_cos = untitled = False   # under a change order heading; one was seen; and rows went on after its end
    co_sum = 0
    under: list[dict[str, Any]] = []       # titles among the change orders that aren't plainly theirs
    after: list[int] = []
    loose: list[dict[str, Any]] = []       # lines that may be change orders
    in_loose = False
    pending = after_heading = False
    section, under_it = "", 0              # the heading these rows are under, and the lines' sum when it came
    over_used = False
    base = [0, 0, 0]                       # the lines so far: their sum, how many, and the change orders' sum
    overridden: list[int] = []
    not_over: list[int] = []
    unused: list[str] = []
    override = cols["override"][0] if "override" in cols and ("amount" not in cols or _bare_words(names[cols["amount"][0]]) in ("subtotal", "sub total")) else None
    tables_checked = 0
    head_first = {h[0] for h in head_rows if h}
    marked = _co_columns(table, spans, cols)
    plainly = {k for f in ("description", "item", *FIGURES) for c in cols.get(f, []) for k in spans[c]}
    passed: set[int] = set()               # rows that are headings once more, or a form's empty ones
    for index, (n, how, row) in enumerate(table["body"]):
        _spend(table["work"], 20 + len(row))
        if _marks(table)[index] or _words(next((c for c in row if c), "")) in head_first and tuple(_words(c) for c in row if c) in head_rows:
            after_heading = True
            passed.add(n)
            continue
        if not any(_numeric(c) for c in row) and _headings_again(row, table, 2 if after_heading else 3):
            after_heading = True
            passed.add(n)
            continue
        after_heading = False
        if _empty_row(row, cols.get("item", []), plainly):
            if not any(re.search(r"[A-Za-z]", x) and not _ERROR.fullmatch(x) for x in row):
                passed.add(n)
            continue
        if titles and plain(row) in titles and ((plain(row), figures(row)) in same or not any(_nonzero(row, spans[c]) for f in FIGURES for c in cols.get(f, []))):
            again.append(n)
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
        item, desc = text("item"), next((t for c in cols["description"] if (t := _text(row, spans[c]))), "")
        if item and re.search(r"[A-Za-z]", desc) and TOTAL_WORD.search(item):   # "Subtotal for" in one cell, "Division 15" in the next
            item, desc = "", f"{item} {desc}"
        if not desc or not re.search(r"[A-Za-z]", desc):
            # "GRAND TOTAL" sits in whichever cell its merge starts in; a line's words sit in theirs.
            words = [c for c in row if re.search(r"[A-Za-z]{2}", c) and not _NONE.fullmatch(_plain(c)) and UNSAVED not in c and not _ERROR.fullmatch(c)]
            label = next((c for c in words if TOTAL_WORD.search(c) or MARKUP.match(c) or RETAINAGE_ROW.match(c)), "")
            if label or (not desc and item and re.search(r"[A-Za-z]{3}", item) and not CO_ITEM.match(item)):
                desc, item = label or item, "" if (label or item) == item else item
                if label and not re.search(r"\d", label):   # "Total" under Unit Price is the row's name, not its price
                    row = ["" if c == label else c for c in row]
        name = desc[:200] or item
        if not re.search(r"[A-Za-z]", name):   # called by the first words on its row
            name = next((c for c in row if re.search(r"[A-Za-z]{2}", c) and UNSAVED not in c and not _ERROR.fullmatch(c)), name)
        said = f"Row {n}" + (f" ({name[:80]})" if name else "")
        if item == desc:
            item = ""

        short = how == "space" and sum(1 for c in row if c) < head_cells
        entry: dict[str, Any] = {"n": n, "said": said, "item": item, "desc": desc, "unit": text("unit"), "amount": None, "error": "", "bill": {}, "bill_error": "", "row": row}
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
                marks: dict[str, str] = {}   # "NIC", "Included" or a dash: there, and no figure
                for f in FIGURES:
                    if f not in cols or f != "amount" and MARKUP.match(desc) and "%" in "".join(row):
                        continue
                    cells = [_undotted(x, dotted[c]) for c in cols[f] if (x := _figure(row, spans[c]))]
                    if cells and any(c in crowded and not (c < len(row) and row[c]) for c in cols[f]):
                        raise SovError(f"its figure ({cells[0][:20]}) is in a column with no heading")
                    if cells and not _figure(row, spans[cols[f][0]]):   # "Total" says the same elsewhere, but here it is on its own
                        raise SovError(f"its figure ({cells[0][:20]}) isn't under “{names[cols[f][0]]}” but in another column")
                    cell = cells[0] if cells else ""
                    if f == "quantity" and _LUMP.fullmatch(_plain(cell)):   # "LS" for how many
                        entry["unit"] = entry["unit"] or "LS"
                        entry[f] = Decimal(1) if "rate" in cols and _figure(row, spans[cols["rate"][0]]) else None
                        continue
                    if f == "amount":
                        entry["amount"], off = _money(cell, "Scheduled value")
                        if off:
                            rounded.append(n)
                    else:
                        entry[f] = _number(cell, "Quantity" if f == "quantity" else "Unit price")
                        if f == "quantity" and cell and not entry[f]:
                            entry["none"] = True
                    if cell and entry[f] is None:
                        marks[f] = cell
                price, count = entry.get("rate"), entry.get("quantity")
                worded = lambda x: re.search(r"[A-Za-z]", x or "")
                aside = _figure(row, spans[override]) if override is not None else ""
                if entry["amount"] is None and not is_total:
                    # Only an empty cell is worked out from the others: with a word there, its price is known and it isn't in the contract.
                    mark = marks.get("amount") or (marks["rate"] if worded(marks.get("rate")) else "")
                    if mark and (price is not None or worded(mark) and count is not None):
                        entry.update(amount=0, marked=mark)
                    elif mark and MARKUP.match(desc):
                        entry["marked"] = mark
                    elif price is not None and count is not None and "amount" in cols:
                        entry["blank"] = True
                if not is_total and _NONE.fullmatch(_plain(aside)) and worded(aside):
                    entry.update(amount=0, marked=aside)
                elif aside and not is_total and not (_money(aside, "Override")[0]) and _worth(entry):
                    not_over.append(n)
                if override is not None and (over := _money(aside, "Override")[0]):
                    if not is_total and entry["amount"] not in (None, 0, over) or entry.get("quantity") and entry.get("rate"):
                        overridden.append(n)
                    over_used = True
                    entry.pop("marked", None)
                    entry.pop("blank", None)
                    entry["amount"] = over + ((entry["amount"] or 0) if is_total else 0)
                if desc and not re.search(r"[A-Za-z]", desc):
                    raise SovError(f"its description is only {desc[:20]!r}, so a cell may be out of place")
                if entry["unit"] and _numeric(entry["unit"]) and not is_total:
                    raise SovError(f"the unit is a number ({entry['unit'][:20]}), so a cell may be out of place")
        except SovError as exc:
            if UNSAVED in "".join(row) and "formula" in str(exc):
                unsaved.append(n)
            entry["error"], entry["amount"] = str(exc).rstrip("."), None
        if not short:
            _read_billing(entry, row, cols, spans, billing, how == "comma", dotted)
        entry["at"] = [c for c, x in enumerate(row) if _numeric(x) and not x.endswith("%") and re.search(r"[1-9]", x) and x != item]
        entry["figures"] = bool(entry["at"])

        has_figure = entry["error"] or any(entry.get(f) is not None for f in FIGURES)
        # A signature or a date under the billed columns, with no money on the row, isn't work billed.
        no_money = not any(_numeric(x) for f in (*BILLING, "balance", "retainage") for c in cols.get(f, []) for x in _held(row, spans[c]))
        if entry["bill_error"] and not has_figure and no_money:
            entry["bill_error"] = ""
        billed_here = any(entry["bill"].get(f) for f in BILLING) or entry["bill_error"]
        if not desc and not item and not has_figure and not billed_here:
            continue
        if not is_total and not entry["error"] and entry["amount"]:
            if _CHECK_ROW.match(desc) and (last := next((e for e in reversed(events) if e["kind"] in ("total", "line", "co")), None)) and last["kind"] == "total" and (last["error"] or last["amount"] == entry["amount"]):
                events.append({**entry, "kind": "skip"})
                warnings.append(f"{said} {'stands under a total that wasn’t read' if last['error'] else 'repeats the total above it'} and was skipped.")
                continue
            # "Original Contract" under the lines, "Revised Contract" under the change orders: their sums.
            # And the heading's own name again, on what the rows under it come to.
            if _CONTRACT_SUM.match(desc) and base[1] > 1 and entry["amount"] in (base[0], base[0] + base[2]) or (
                    section and not item and desc.strip(" :;-").casefold() == section.casefold() and entry["amount"] == base[0] - under_it):
                is_total = True
                entry["own"] = not _CONTRACT_SUM.match(desc)
        if is_total:
            entry["kind"], entry["section"] = "total", section
            section = section if re.search(r"\bpage\b|\bforward\b", desc, re.I) else ""
            # A page's total, or one of rows that go on, leaves the change orders open: only their own total or the sheet's ends them.
            if in_cos and not re.search(r"\bpage\b|\bforward\b", desc, re.I) and (GRAND.match(desc) or _CONTRACT_SUM.match(desc) or re.search(r"\bchange", desc, re.I) or entry["amount"] == co_sum):
                in_cos, untitled = False, True
        elif not desc and not entry["error"]:
            entry["kind"] = "total?"   # a figure with no words: the sum under a column, or something missing
        elif not has_figure:
            if billed_here:
                entry["kind"], entry["error"] = "line", "has work billed and no scheduled value"
            else:
                entry["kind"] = "title"
                if MARKUP.match(desc):
                    entry["kind"] = "markup"
                elif _co_title(desc) == "clear" or seen_cos and CO_PART.match(desc):
                    in_cos, seen_cos, co_sum, in_loose = True, True, 0, False
                    pending = bool(_PENDING.search(desc))
                elif _co_title(desc) == "loose" and not in_cos:
                    in_loose = True
                elif BASE_TITLE.match(desc) or not in_cos:
                    in_cos = untitled = False
                    in_loose = in_loose and not BASE_TITLE.match(desc)   # "Electrical" under Extras is still an extra
                else:
                    under.append(entry)
                if entry["kind"] == "title" and not in_cos:
                    section, under_it = desc.strip(" :;-") if len(desc) <= 60 else section, base[0]
        elif entry.get("none") and entry.get("rate") and not entry["amount"] and not entry["error"] and not billed_here:
            entry["kind"] = "skip"         # a unit price for something that isn't in the job
            unused.append(name[:40])
        elif in_cos or _co_row(desc, item or _co_cell(row, cols)) == "clear" or marked and _co_marked(row, marked) == "clear":
            entry["kind"] = "co"
            entry["pending"] = in_cos and pending or bool(_PENDING.search(desc))
            co_sum += entry["amount"] or 0
            if under and "rows" not in under[-1]:
                under[-1]["rows"] = True
        elif MARKUP.match(desc) and not billing and not entry["error"] and _PERCENT.search(" ".join(row)):
            entry["kind"] = "markup"
        else:
            entry["kind"] = "line"
        if entry["kind"] == "line":
            entry["section"] = section
        if entry["kind"] in ("line", "co") and not entry["error"]:
            base = [base[0] + (_worth(entry) or 0), base[1] + 1, base[2]] if entry["kind"] == "line" else [base[0], base[1], base[2] + (entry["amount"] or 0)]
        if entry["kind"] == "line" and (in_loose or _co_row(desc, item or _co_cell(row, cols)) or marked and _co_marked(row, marked)):
            loose.append(entry)
            entry["loose"] = True
        if untitled and entry["kind"] == "line":
            after.append(n)
        entry["pct"] = (p := _PERCENT.search(" ".join(row))) and p[1]
        events.append(entry)

    warnings += [f"{e['said']}: the rows under it come after the change orders, so they were left out with them. If they are part of the contract, add them as lines." for e in under if e.get("rows")]
    if loose:
        said = loose[0]["said"] if len(loose) == 1 else _rows([e["n"] for e in loose])
        warnings.append(f"{said} may be {'a change order' if len(loose) == 1 else 'change orders'}. If so, take {'the line' if len(loose) == 1 else 'those lines'} off and enter {'it' if len(loose) == 1 else 'them'} under Change orders on the job.")
    if after:
        warnings.append(f"{_rows(after)} {'comes' if len(after) == 1 else 'come'} after the change orders and {'was' if len(after) == 1 else 'were'} read as part of the contract. Take off any that is a change order.")
    if "amount" not in cols and "rate" in cols and "quantity" in cols:
        whole, unsure = _price_of(events, cols, names, table["given"], warnings)
        if whole:
            c = cols["rate"][0]
            out = _read_table({**table, "settled": True, "fields": ["amount" if k == c else f for k, f in enumerate(table["fields"])],
                               "columns": [{**x, "field": "amount"} if x["n"] == c else x for x in table["columns"]]}, file)
            if out.get("used"):
                out["used"] = re.sub(r"(column [A-Z]+)\.", r"\1, as each whole line's price: that adds up to the sheet's total.", out["used"], count=1)
            return out
        if unsure:
            return _ask(f"Duracash can't be sure what each line comes to: {unsure}.", table)
    apart = {*unread, *(c for c in range(len(names)) if not names[c] and not any(c in spans[k] for held in cols.values() for k in held))}
    for e in events:   # its only figure is where nothing is read: it isn't a heading
        if e["kind"] == "title" and (at := [c for c in e["at"] if c in apart or any(c in spans[k] for k in unread)]):
            e["kind"] = "skip"
            warnings.append(f"{e['said']} has a figure only in column {_letter_list(at, names, 3)}, which isn't read, so it wasn't loaded. If it is a line, add it.")
    named = {k for f in ("description", "item") for c in cols.get(f, []) for k in spans[c]}
    for e in events:   # a heading in every way but for a figure that isn't the line's value
        if e["kind"] == "title" and (at := [c for c in e["at"] if c not in named]):
            e["beside"] = True
            warnings.append(f"{e['said']} has a figure in column {_letter_list(at, names, 3)} and none for its value, so it wasn't loaded. If it is a line, add it.")
    if unused:
        notes.append(f"Rows with a unit price and no quantity, not loaded as lines: {', '.join(unused[:12])}{f' and {len(unused) - 12} more' if len(unused) > 12 else ''}.")
    if not_over:
        notes.append(f"{_rows(not_over)}: {_column(override, names)} has a dash or a zero, so the line's other figures were used.")
    if overridden:
        notes.append(f"{_rows(overridden)}: the figure in {_column(override, names)} was used, not the quantity times the unit price.")
    beside = next((c for c, f in enumerate(table["raw"] if table["given"] else table["fields"]) if f == "override"), None)
    if override is None and beside is not None:
        apart = [e["n"] for e in events if e["kind"] == "line" and not e["error"] and (over := _cents(e["row"], spans[beside])) and over != _worth(e)]
        if apart:
            warnings.append(f"{_rows(apart)}: the figure in {_column(beside, names)} isn't the value that was read. If it is what the line is worth, change the line.")
    _own_names(events)
    _sectioned(events, notes)
    made = _lines_from(events, warnings, notes, unsaved)
    if not made["lines"] and not table["given"] and any(e["kind"] == "stop" or e.get("error") and e["n"] not in unsaved for e in events):
        return _ask("No row could be read under the headings found, so they may not be what they seem.", table, warnings=_in_order(events, warnings))
    check, sheet_total = _check(events, made, warnings, notes, table["work"])
    if rounded:
        warnings.append(f"{_rows(rounded)}: the scheduled value had more than two decimals and was rounded to the cent.")
    for e in events:           # worked out from its quantity and its price, with "NIC" in some column that isn't read
        if e.get("line") and e.get("rate") and e.get("quantity") and ("amount" not in cols or e.get("blank")) and (at := next((c for c, x in enumerate(e["row"]) if _LEFT_OUT.fullmatch(x)), None)) is not None:
            warnings.append(f"{e['said']} says “{e['row'][at]}” in column {_letter_list([at], names)}. If it isn't in the contract, take the line off.")
    if blank := [e["n"] for e in events if e.get("line") and e.get("blank")]:
        notes.append(f"{_rows(blank)}: nothing is under {_column(cols['amount'][0], names)}, so {'it' if len(blank) == 1 else 'each'} was read as its quantity times its unit price.")
    warnings += _price_words(table, spans, cols, billing, made)
    if "quantity" in cols and "rate" not in cols and "amount" not in cols and made["lines"] and not over_used:
        notes.insert(0, "This looks like a takeoff: it has quantities and no prices. Enter a price for each line, or load the priced schedule.")
    if any(e.get("line") and not e["unit"] and e["line"]["quantity"] != "1" for e in events):
        notes.append("Lines with a quantity and no unit on the sheet say ea. Change any that is something else.")
    if again:
        notes.append(f"{_rows(again)}: the title above the headings again, skipped.")
    kept = [row for (_, _, row), marks in zip(table["body"], _marks(table)) if not marks]
    bare = [c for c in range(len(names)) if not names[c] and any(_nonzero(row, range(c, c + 1)) for row in kept)
            and not any(c in spans[k] for held in cols.values() for k in held)]
    out = {"lines": made["lines"], "warnings": _every_row(table, events, warnings, notes, passed),
           "op_pct": made["op_pct"], "header": table["header"], "notes": notes, "check": check, "columns": [x if cols.get(x["field"], [x["n"]])[0] == x["n"] else {**x, "field": ""} for x in table["columns"]],
           "total_cents": made["cents"], "used": ""}
    over_said = (f" A figure in {_column(override, names)} is the line's amount." if over_used else "")
    money = sorted({*unread, *bare, *(c for c in cols.get("change", []) if any(_nonzero(row, spans[c]) for _, _, row in table["body"]))})
    if table["given"]:
        # A column marked Not used stops the billed figures when nothing says what it is, or its heading says
        # it is one of them. Known for something else, it doesn't once the balance bears every line billed out.
        proven = all("balance" in e["agree"] for e in events if e["kind"] == "line" and any(e["bill"].get(f) for f in BILLING))
        money = [c for c, f in enumerate(table["fields"]) if not f and any(_nonzero(row, spans[c]) for row in kept) and not (proven and table["raw"][c] in ("amount", "item", "pct"))]
    # Work put in, told in dollars beside the billed columns: it may be what is billed.
    done = [c for c in cols.get("progress", []) if any(_nonzero(row, spans[c]) for row in kept) and not re.search(r"\b(?:remaining|balance)\b", _words(names[c]))]
    money = sorted({*money, *(c for c in done if "rate" not in cols and not _QUANTITY_LIKE.search(_words(names[c])))})
    billed = _billed(events, made, cols, check, sheet_total, names, billed_problem, money, _unknown(table, spans, cols), table, spans) if billing else None
    if not billed and _started(table, spans, cols, events, [*money, *done]):
        billed = {"problem": _net_said(list(range(len(names))), names) or "No column says plainly how much."}
    held_at = billed.pop("retainage_at", None) if billed else None
    out["used"] = _used(cols, names, _left(table, spans, cols, kept, over_used, bool(billed), bool(billed) and not billed.get("problem"), held_at)) + over_said
    if billed:
        out["billed"] = billed
        if not billed.get("problem"):
            out["used"] += f" Billed to date from {_column(cols['to_date'][0], names)}." if "to_date" in cols else " Billed to date from " + " + ".join(_column(cols[f][0], names) for f in ("previous", "this", "stored") if f in cols) + "."
            if "work" in cols and "to_date" in cols:
                out["used"] = f"{out['used'][:-1]}, checked against {_column(cols['work'][0], names)}."
            if billed["retainage_cents"] is not None:
                out["used"] += f" Retainage from {_column(held_at, names)}."
    return out


def _headings_again(row: list[str], table: dict[str, Any], least: int) -> bool:
    """Whether a row with no figures is the headings once more: some of their words, each over its own
    column (page 2 may say MATERIALS for MATERIAL), or in the same order with a cell or two left out."""
    cells = [(c, _words(x)) for c, x in enumerate(row) if x and _words(x)]
    if len(cells) < least:
        return False
    heads = [_words(h) for h in table["names"]]
    raw = table["raw"]
    if all(c < len(heads) and heads[c] and (f" {w} " in f" {heads[c]} " or _field(w) == raw[c] not in ("", "other")) for c, w in cells):
        return True
    at = -1
    for _, w in cells:
        at = next((k for k in range(at + 1, len(heads)) if heads[k] == w), -2)
        if at == -2:
            return False
    return True


def _empty_row(row: list[str], items: list[int], plainly: set[int]) -> bool:
    """A numbered row of the form nobody filled in: no words, and nothing but zeros, blanks and the #DIV/0!
    of its own percent. An error where the words, the quantity, the price or the value goes is a line lost."""
    return not any(UNSAVED in x or (re.search(r"[A-Za-z]", x) and not (_EMPTY_ERROR.fullmatch(x) and c not in plainly) and not _NONE.fullmatch(_plain(x)) if not _numeric(x) else re.search(r"[1-9]", x) and c not in items)
                   for c, x in enumerate(row) if x and x != "$")


def _sectioned(events: list[dict[str, Any]], notes: list[str]) -> None:
    """MATERIAL and LABOR under DEMO: say nothing on their own, nor does an item priced again under each
    unit, so those lines carry the heading they are under."""
    lines = [e for e in events if e["kind"] == "line" and not e["error"]]
    under: dict[str, set[str]] = {}
    for e in lines:
        under.setdefault(e["desc"].casefold(), set()).add(e["section"])
    done = [e for e in lines if e["section"] and (_GENERIC.match(e["desc"]) or len(under[e["desc"].casefold()]) > 1)]
    for e in done:
        e["desc"] = f"{e['section']}: {e['desc']}"
    if done:
        notes.append(f"{len(done)} line{' says' if len(done) == 1 else 's say'} too little on {'its' if len(done) == 1 else 'their'} own, so {'it carries' if len(done) == 1 else 'they carry'} the heading above, like “{done[0]['desc'][:80]}”.")


def _price_words(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]], billing: list[str], made: dict[str, Any]) -> list[str]:
    """What to say of a price that may be the wrong one: headed as a cost, or with change orders in it."""
    names, said = table["names"], []
    words = {c: _bare_letter(_opened(h, True)) for c, h in enumerate(names)}
    costs = [c for f in ("rate", "amount") if f in cols for c in cols[f][:1] if re.search(r"\bcosts?\b", re.sub(r"\b(?:incl|excl).*", "", words[c]))]
    if costs and not billing and made["lines"]:
        sheet = any(re.search(r"\b(?:budget|builder|mark ?up)\b", w) and "code" not in w for w in words.values())
        said.append(f"{'This looks like a cost sheet: column' if sheet else 'Column'} {_letter_list(costs, names)} {'are' if len(costs) > 1 else 'is'} headed as {'costs' if len(costs) > 1 else 'a cost'}. If your price has markup on top, these lines are too low.")
    if "amount" not in cols:
        said += [f"Column {_letter_list([c], names)} may already have change orders in it. Don't enter those on the job as well, or they count twice." for c in cols.get("rate", [])[:1] if _WITH_COS.search(words[c]) and made["lines"]]
        return said
    value = cols["amount"][0]
    changes = [c for c in cols.get("change", []) if any(_nonzero(row, spans[c]) for _, _, row in table["body"])]
    # Some column before the changes and the changes come to the value on every row: they are in it.
    inside = any(_every(table, spans, [value, c, *changes], lambda v, o, *more: abs(v - o - sum(more)) <= 1)
                 for c in range(changes[0] if changes else 0) if c != value and table["raw"][c] not in ("item", "description", "unit", "pct"))
    if changes and _every(table, spans, [value, changes[0]], lambda v, x: v == x):
        return said                # a first load, where the change is the whole value
    if changes and (inside or value > changes[-1] and re.search(r"\b(?:revised|current|adjusted|new|to date)\b", words[value])):
        said.append(f"Column {_letter_list([value], names)} already has the changes in column {_letter_list(changes, names)} in it. Entered as change orders too, they would count twice: "
                    "leave them off the job, or pick the column without them under Change what each column is.")
    elif changes:
        said.append(f"Column {_letter_list(changes, names)} {'have' if len(changes) > 1 else 'has'} changes to the contract. They weren't added: enter them as change orders on the job.")
    elif (_WITH_COS.search(words[value]) or re.search(r"[+&]\s*(?:approved\s+)?(?:c\.?o\.?'?s?|change\s+orders?|changes)(?!\w)", names[value], re.I) or re.search(r"\b(?:revised|adjusted|amended)\b|\bcontract \w+ to date\b", words[value])
          or re.search(r"\b(?:current|new)\b", words[value]) and "change" not in cols):   # a column of changes with none in it: there are none yet
        said.append(f"Column {_letter_list([value], names)} may already have change orders in it. Don't enter those on the job as well, or they count twice.")
    return said


def _column(c: int, names: list[str]) -> str:
    name = names[c]
    if len(name) > 40:   # without "(D+E+F)", and cut between words
        name = re.sub(r"\s*\((?:[A-L]\d?|[\s+\-/%$\u00f7]|or|and|not in)+\)", "", name) or name
        name = name if len(name) <= 80 else name[:80].rsplit(" ", 1)[0] + "..."
    return f"{name}, column {column_letter(c)}" if name else f"column {column_letter(c)}"


def _used(cols: dict[str, list[int]], names: list[str], left: list[int]) -> str:
    """What each thing was read from, in the sheet's own words, and the columns that weren't read."""
    label = {"amount": "Amount", "quantity": "Quantity", "rate": "Unit price", "unit": "Unit", "description": "Description", "item": "Item"}
    said = [f"{words} from {_column(cols[f][0], names)}." for f, words in label.items() if f in cols]
    if left:
        said.append(f"Not read: {'; '.join(_column(c, names) for c in left)}.")
    return " ".join(said)


def _left(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]], kept: list[list[str]], over_used: bool, billed: bool, carried: bool, held_at: int | None) -> list[int]:
    """Every column that holds figures or codes and that nothing was read from, whatever its heading says it is."""
    read = {c for f in (*FIGURES, "balance", "item", "description", "unit", *((*BILLING, "pct", "retainage") if billed else ()), *(("work",) if carried else ())) for c in cols.get(f, [])[:1]}
    read |= set(cols.get("made", []))
    read |= {c for c in cols.get("override", [])[:1] if over_used} | ({held_at} if held_at is not None else set())
    within = {k: c for c in read for k in spans[c] if k != c}
    code = lambda x: x[-1:].isdigit() and re.search(r"[1-9]", x) or UNSAVED in x or re.search(r"[1-9]", x) or re.fullmatch(r"[A-Z]{1,4}", x)
    out = []
    for c, name in enumerate(table["names"]):
        if c in read:
            continue
        if c in within:               # under no heading of its own, beside one that is read: read only where that one is empty
            if any(c < len(r) and _nonzero(r, range(c, c + 1)) and any(r[k] not in ("", "$") for k in range(within[c], c)) for r in kept):
                out.append(c)
        elif any(c < len(r) and r[c] and code(r[c]) for r in kept) or c in cols.get("description", []) and any(c < len(r) and re.search(r"[A-Za-z]", r[c]) for r in kept):
            out.append(c)
    return out


def _in_order(events: list[dict[str, Any]], warnings: list[str]) -> list[str]:
    """The warnings with what is said of the whole sheet first. What is said of more than a dozen rows is put
    together, and of fewer when there would still be too many: every row's number is there, and nothing
    about the money is lost in a long list."""
    rows = {e["n"]: e["said"] for e in events if "n" in e}
    general, held = [], []
    for w in warnings:
        m = re.match(r"Row (\d+)\b", w)
        if not m:
            general.append(w)
            continue
        name = rows.get(int(m[1]), "")
        name = name if name and w.startswith(name) else name[:80]
        text = w[len(name):] if name and w.startswith(name) else ""
        # Alike but for the figures and the sheet's own words in it.
        kind = re.sub(r"“[^”]*”|'[^']*'|\(-?\$[^)]*\)|[-$]*\d[\d,.]*%?", "#", text) or w
        held.append((int(m[1]), kind, text, w, bool(re.search(r"left out|n['’]t (?:read|loaded)|add it|\bskipped\b", text))))
    kinds: dict[str, list[tuple[int, str, str, str, bool]]] = {}
    for x in held:
        kinds.setdefault(x[1], []).append(x)
    out: list[str] = []
    for lost, kept in ((MAX_WARNINGS, 12), (12, 3), (3, 1), (1, 1)):   # a row left out keeps its name as long as there is room
        said, out = set(), list(general)
        for n, kind, text, whole, left in held:
            same = kinds[kind]
            if len(same) <= (lost if left else kept):
                out.append(whole)
            elif kind not in said:
                said.add(kind)
                numbers = _rows([x[0] for x in same])
                out.append(f"{numbers}{'' if text.startswith(':') else ': each'}{text}" if len({x[2] for x in same}) == 1 else f"{numbers} have the same problem, each with its own figures. {whole}")
        if len(out) <= MAX_WARNINGS:
            return out
    return [*out[:MAX_WARNINGS], f"And {len(out) - MAX_WARNINGS} more."]


def _every_row(table: dict[str, Any], events: list[dict[str, Any]], warnings: list[str], notes: list[str], passed: set[int]) -> list[str]:
    """The warnings as they are sent, with every row that has something on it and didn't become a line named
    in them or in the notes: the ones nothing above spoke of, and the ones past the most that are said."""
    def spoken(said: list[str]) -> set[int]:
        found: set[int] = set()
        for s in said:
            if m := re.match(r"Rows? (\d+(?:(?:, | and | to )\d+)*)(?! more)", s):
                for a, b in re.findall(r"(\d+)(?: to (\d+))?", m[1]):
                    found.update(range(int(a), int(b or a) + 1))
        return found

    sent = _in_order(events, warnings)
    told = spoken([*sent, *notes])
    fate: dict[int, list[dict[str, Any]]] = {}
    for e in events:
        if "n" in e:
            fate.setdefault(e["n"], []).append(e)
    stopped = next((k for k, e in enumerate(events) if e["kind"] == "stop"), None)
    last = events[stopped - 1]["n"] if stopped else 0 if stopped is not None else None
    silent, figures = [], False
    for (n, _, row), marks in zip(table["body"], _marks(table)):
        if marks or n in told or n in passed or last is not None and n > last or not any(x and _plain(x) not in ("-", "$", "$ -", "$-") for x in row):
            continue
        held = fate.get(n, [])
        if not any(_ERROR.fullmatch(x) for x in row) and any(e.get("line") or e["kind"] in ("title", "op") and not e["figures"] or e["kind"] in ("total", "total?") and not e["amount"] and not e["error"] and not e["figures"] for e in held):
            continue
        silent.append(n)
        figures = figures or any(e["figures"] or e["error"] for e in held) or any(_numeric(x) and re.search(r"[1-9]", x) for x in row)
    if silent:
        (sent if figures else notes).append(f"{_rows(silent)} {'has' if len(silent) == 1 else 'have'} something written on {'it' if len(silent) == 1 else 'them'} and {'wasn’t' if len(silent) == 1 else 'weren’t'} loaded as {'a line' if len(silent) == 1 else 'lines'}. "
                                            f"Check {'it' if len(silent) == 1 else 'them'} against the sheet.")
    return sent


def _net_said(money: list[int], names: list[str]) -> str:
    """Why a sheet of net billings isn't carried, or ""."""
    net = [c for c in money if _net_billed(_opened(names[c], True)) or _net_of(names[c]) and _STARTED.search(_words(names[c]))]
    return f"Column {_letter_list(net[:1], names)} is net of retainage, so it isn't the work billed." if net else ""


def _started(table: dict[str, Any], spans: list[range], cols: dict[str, list[int]], events: list[dict[str, Any]], money: list[int]) -> bool:
    """Whether the sheet shows work billed in any way: a line's balance is under its value, a percent
    complete is over zero, or a column headed as billed that isn't read has figures."""
    if any(e["kind"] == "line" and e["amount"] and e["bill"].get("balance") is not None and e["bill"]["balance"] < e["amount"] for e in events):
        return True
    names = table["names"]
    if any(_STARTED.search(_opened(names[c], True)) for c in money):
        return True
    done = [c for c in cols.get("pct", []) if "pct" in table["picked"]]   # picked by the person; "%" alone may be a share of the contract
    done += [c for c in range(len(names)) if re.search(r"%|\b(?:percent|percentage|pct)\b", names[c], re.I) and re.search(r"\b(?:completed?|billed|done)\b", _opened(names[c], True))]
    return any(re.search(r"[1-9]", x) and _numeric(x) for c in done for _, _, r in table["body"] if not _marker_row(r) for x in _held(r, spans[c]))


def _nonzero(row: list[str], cols: range) -> bool:
    return any(_numeric(c) and re.search(r"[1-9]", c) for c in _held(row, cols))


def _rows(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"Row {numbers[0]}"
    if len(numbers) <= 12:
        said = [str(n) for n in numbers]
        return f"Rows {', '.join(said[:-1])} and {said[-1]}"
    said, first = [], numbers[0]
    for n, after in zip(numbers, [*numbers[1:], None]):   # "4 to 40, 42 and 44": each of them is named, however many
        if after != n + 1:
            said += [str(first)] if first == n else [str(first), str(n)] if n == first + 1 else [f"{first} to {n}"]
            first = after
    return f"Rows {', '.join(said[:-1])} and {said[-1]}" if len(said) > 1 else f"Rows {said[0]}"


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
        fields = [_head(h) for h in _joined(rows)]
        if _usable(fields) and len(set(fields) - {"", "other", "pct", "billed", *KNOWN}) >= 3:
            mine = {(c, f) for c, f in enumerate(table["fields"]) if f in FIELDS}
            return not {(c, f) for c, f in enumerate(fields) if f in FIELDS} <= mine
    return False


def _read_billing(entry: dict[str, Any], row: list[str], cols: dict[str, list[int]], spans: list[range], billing: list[str],
                  comma: bool, dotted: dict[int, bool]) -> None:
    """The row's billed columns, whether they contradict each other or the scheduled value (bill_error,
    off), and which other columns bear the total to date out (agree: "parts", "balance", "pct")."""
    entry["agree"] = agree = set()
    if not billing:
        if "balance" in cols:
            entry["bill"]["balance"] = _cents(row, spans[cols["balance"][0]]) if _held(row, spans[cols["balance"][0]]) else None
        return
    bill, problem = entry["bill"], ""
    for f in (*billing, *(x for x in ("balance", "retainage") if x in cols)):
        try:
            if comma and any(_split_billed(row, spans[c].start) for c in cols[f]):
                raise SovError(f"{FIELDS[f]} may be split in two by a comma inside the number")
            cells = [_undotted(x, dotted[c]) for c in cols[f] if (x := _figure(row, spans[c]))]
            if cells and cells[0].endswith("%") and f == "retainage":
                bill["retainage_pct"] = True
                continue
            bill[f], _ = _money(cells[0] if cells else "", FIELDS[f])
            if bill[f] is None and cells and f in BILLING:   # a dash says none was: an empty cell is worked out from the others
                bill[f] = 0
        except SovError as exc:
            if f == "retainage":
                bill["retainage_bad"] = True
            else:
                problem = problem or f"{exc}"
    parts = [bill.get(f) for f in ("previous", "this", "stored")]
    added = sum(p or 0 for p in parts)
    bill["added"] = bill.get("to_date") is None   # its total to date is worked out here, not the sheet's
    if bill["added"] and any(p is not None for p in parts) and "this" in billing:
        bill["to_date"] = added
    elif not bill["added"] and "previous" in billing and "this" in billing:
        if abs(added - bill["to_date"]) > 1:
            problem = problem or f"billed before, this period and stored add up to {_dollars(added)}, but its total to date is {_dollars(bill['to_date'])}"
        else:
            agree.add("parts")
    if "work" in cols and not bill["added"]:   # the work to date, then with what is stored
        work = _cents(row, spans[cols["work"][0]])
        if work is None or abs(work + (bill.get("stored") or 0) - bill["to_date"]) > 1:
            problem = problem or f"its work to date and what is stored don't add up to its total of {_dollars(bill['to_date'])}"
        else:
            agree.add("parts")
    entry["bill_error"] = problem
    value, done = entry["amount"] if entry["amount"] is not None else _worth(entry), bill.get("to_date")
    if problem or not value or done is None:
        return
    if "balance" in cols:
        left = bill.get("balance")
        if left is None and done == value or left is not None and abs(value - done - left) <= 1:
            agree.add("balance")
        elif left is not None:
            entry["off"] = f"the scheduled value less the total to date is {_dollars(value - done)}, but its balance to finish is {_dollars(left)}"
    if "pct" in cols:
        try:
            cell = _figure(row, spans[cols["pct"][0]][:1])
            said = _number(cell.rstrip("%"), "") if cell else None
        except SovError:
            said = None
        if said is not None:
            true = Decimal(done * 100) / value
            if abs(true - said) <= 1 or not cell.endswith("%") and abs(said) <= 2 and abs(true - said * 100) <= 1:
                agree.add("pct")
            else:
                entry.setdefault("off", f"{_dollars(done)} billed to date is {true:.0f}% of its scheduled value, but the sheet says {cell[:12]}{'' if cell.endswith('%') else '%' if said > 2 else ''}")


def _split_billed(row: list[str], c: int) -> bool:
    """"9,000" with no quotes is 9 and 000 in a comma file. A figure never starts with a zero, so the
    second cell gives it away; a previous 0 beside this period's 500 is two figures."""
    return c + 1 < len(row) and bool(re.fullmatch(r"-?\(?\$?\s?[1-9]\d{0,2}", row[c])) and bool(re.fullmatch(r"0\d\d(?:\.\d{1,2})?\)?", row[c + 1]))


def _lines_from(events: list[dict[str, Any]], warnings: list[str], notes: list[str], unsaved: list[int]) -> dict[str, Any]:
    """The schedule's lines, from the rows that are lines; what was left out is said."""
    markups = [e for e in events if e["kind"] == "markup"]
    after = events[events.index(markups[0]) + 1:] if markups else []
    above = [e for e in events if e["kind"] == "line"]
    base = sum(_worth(e) or 0 for e in above)
    # A credit, or a row that can't be read, is in the sheet's own percent and won't be in the lines'.
    missing = [e for e in above if _worth(e) and _line({**e, "amount": _worth(e)})[0] is None] if markups else []
    real = base - sum(_worth(e) or 0 for e in missing)
    op_pct = ""
    if markups:
        first = markups[0]
        bp = int(Decimal(first["pct"]) * 100) if first["pct"] else 0
        alone = len(markups) == 1 and not any(e["kind"] == "line" for e in after)
        alone = alone and not first.get("marked")
        if first["pct"] and bp <= sov.MAX_OP_BP and alone and first["amount"] is None and missing and sov.markup(base, bp) > 0:
            first["amount"] = sov.markup(base, bp)
            first["worked"] = f", {first['pct']}% of the rows above it with {_rows([e['n'] for e in missing])[0].lower() + _rows([e['n'] for e in missing])[1:]} in them"
        if first["pct"] and bp <= sov.MAX_OP_BP and alone and not first.get("worked") and (first["amount"] is None or sov.markup(real, bp) == first["amount"]):
            op_pct = first["pct"]
            first["kind"] = "op"
            first["amount"] = sov.markup(real, bp)
            warnings.append(f"{first['said']} read as overhead and profit of {op_pct}%; check it below.")
        for e in markups:
            if e["kind"] == "op":
                continue
            if e["amount"] is None:
                e["kind"] = "title"
                warnings.append(f"{e['said']} says “{e['marked'][:30]}” and no figure, so nothing was added for it." if e.get("marked") else f"{e['said']} looks like a total or markup row and was skipped.")
            else:   # its own dollars, which a percent on the lines wouldn't come to
                e["kind"] = "line"
                warnings.append(f"{e['said']} was read as a line of its own, at {_dollars(e['amount'])}{e['worked']}." if e.get("worked") else f"{e['said']} was read as a line of its own, at the sheet's {_dollars(e['amount'])}.")
    lines: list[dict[str, Any]] = []
    titles: list[str] = []
    if unsaved:
        many = len(unsaved) > 1
        warnings.append(f"{_rows(unsaved)}: {'the figures are formulas' if many else 'the figure is a formula'} with no saved value, so {'they weren’t' if many else 'it wasn’t'} read. "
                        "Open the file in Excel, save it, and choose it again.")
    for e in events:
        said = e.get("said", "")
        if e["kind"] == "title":
            if e["desc"] and not MARKUP.match(e["desc"]) and not e.get("beside"):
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
        cut = [f"the {name} is longer than {size} characters" for name, held, size in (("item number", e["item"], 12), ("description", e["desc"], 200)) if len(held) > size]
        if cut:
            warnings.append(f"{said[:80]}: {' and '.join(cut)}, so the end was cut off.")
        if len(lines) >= sov.MAX_LINES:
            warnings.append(f"Stopped at {sov.MAX_LINES} lines.")
            e["dropped"] = True
            for later in events[events.index(e):]:
                if later["kind"] == "line":
                    later["line"] = None
            break
        e["line"] = line
        lines.append(line)
    cos = [e for e in events if e["kind"] == "co" and not e["error"] and e["amount"]]
    if cos:
        waiting = [e for e in cos if e["pending"]]
        warnings.append(f"{len(cos)} change order row{'s' if len(cos) != 1 else ''}, {_dollars(sum(e['amount'] for e in cos))}, left out: "
                        "enter each under Change orders on the job, and it adds its own line when it is signed."
                        + (f" The sheet says {_dollars(sum(e['amount'] for e in waiting))} of that is still pending." if waiting else ""))
        notes.append(f"{_rows([e['n'] for e in cos])} {'is the change order' if len(cos) == 1 else 'are the change orders'} left out.")
    if titles:
        notes.append(f"Rows with no figure, not loaded as lines: {', '.join(titles[:12])}{f' and {len(titles) - 12} more' if len(titles) > 12 else ''}.")
    made = {"lines": lines, "cents": 0, "op_pct": op_pct}
    made["cents"] = _comes_to(made)
    return made


def _comes_to(made: dict[str, Any]) -> int:
    """What the lines loaded come to on the job, their overhead and profit with them."""
    cents = sum(sov.extend(sov.to_milli(x["quantity"]), sov.to_cents(x["rate"])) for x in made["lines"] if not x.get("needs_price"))
    return cents + (sov.markup(cents, int(Decimal(made["op_pct"]) * 100)) if made["op_pct"] else 0)


def _own_names(events: list[dict[str, Any]]) -> None:
    """A row with its heading's name and the heading's sum was taken as a subtotal. When the sheet's total
    is only right with it, it is a line that happens to say so."""
    own = [e for e in events if e.get("own")]
    if not own:
        return
    priced = [e for e in events if e["kind"] == "markup" and e["amount"]]
    for e in priced:
        e["kind"] = "line"
    grand = _totals(events)["grand"]
    for rows in ([own, *([e] for e in own[:12])] if grand and not grand["whole"] else []):
        for e in rows:
            e["kind"] = "line"
        again = _totals(events)["grand"]
        if again and again["whole"]:
            break
        for e in rows:
            e["kind"] = "total"
    for e in priced:
        e["kind"] = "markup"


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
    if e.get("marked"):
        return None, f" says “{e['marked'][:30]}” where its price goes, so it was left out. If it is in the contract, add it with its price."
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


def _check(events: list[dict[str, Any]], made: dict[str, Any], warnings: list[str], notes: list[str], work: list[int]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """({status: "match", "differs" or "none", message, sheet_cents}, the grand total's row)."""
    found = _totals(events)
    parents = _rolled_up(events, work)

    def leave_out(rows: list[dict[str, Any]], kind: str, words: str, first: bool = False) -> None:
        for e in rows:
            line = e.pop("line", None)
            if line is not None:
                made["lines"][:] = [x for x in made["lines"] if x is not line]
                made["cents"] = _comes_to(made)
            e["kind"] = kind
            warnings.insert(0 if first else len(warnings), f"{e['said']} {words}")

    if parents and found["status"] != "match":
        trial = _totals(events, parents)
        if trial["status"] == "match" or found["status"] == "none":
            # "1 General conditions 30,000" over 1.1 and 1.2, which add up to it: the heading's own sum.
            leave_out(parents, "parent", "is the sum of the rows numbered under it, so it was read as their heading.")
            found = trial
    if found["status"] != "match" and not made["op_pct"] and (again := _repeats(events)):
        trial = _totals(events, again)
        if trial["status"] == "match" and trial["grand"]:   # without them the sheet comes to its own total
            leave_out(again, "parent", "repeats the total of the rows above it, so it was left out.")
            found = trial
    if found["status"] != "match" and not made["op_pct"] and (last := _last_total(events, found["agreed"])):
        last["kind"] = "total"
        trial = _totals(events)
        last["kind"] = "line"
        if trial["status"] == "match":
            leave_out([last], "total", "is the sum of all the rows above it, so it was read as the sheet's total, not as a line. If it is a line of its own, add it.", first=True)
            found = trial
            found["agreed"] = [e for e in found["agreed"] if e is not last]
    agreed = found["agreed"]
    if len(agreed) > 3:
        warnings.append(f"{_rows([e['n'] for e in agreed])} are totals of the rows above them and were skipped.")
    else:
        warnings += [f"{e['said']} looks like a total or markup row and was skipped." for e in agreed]
    for e, words in found["said"]:
        warnings.append(f"{e['said']} {words}")
    left = [e for e in events if e["kind"] in ("line", "co") and not e["error"] and e["amount"] and not e.get("line")]
    grand_at = found["grand"]["n"] if found["grand"] else 0
    cos = sum(e["amount"] for e in left if e["kind"] == "co" and (not grand_at or e["n"] < grand_at))   # not the ones listed after the total
    others = sum(e["amount"] for e in left if e["kind"] == "line")
    read = f"{len(made['lines'])} line{'' if len(made['lines']) == 1 else 's'}, {_dollars(made['cents'])}"
    grand, sheet_cents = found["grand"], found["cents"]
    made["cents"] = _comes_to(made)
    parts = ([f"change orders of {_dollars(cos)}"] if cos else []) + ([f"other rows of {_dollars(others)}"] if others else [])
    if found["status"] == "match" and made["cents"] not in (sheet_cents, sheet_cents - cos - others):
        # Whatever the rows say of each other: it agrees only when what is loaded, and what is said to be left out, come to it.
        found["status"] = "differs"
        gap = made["cents"] + cos + others - sheet_cents
        message = (f"The sheet's total is {_dollars(sheet_cents)}, but the lines loaded{f', and the {chr(32).join(parts[:1])} left out' if len(parts) == 1 else f', and the {parts[0]} and {parts[1]} left out' if parts else ''} "
                   f"come to {_dollars(made['cents'] + cos + others)}: {_dollars(abs(gap))} {'more' if gap > 0 else 'less'}. Check the rows below against the sheet before you save.")
    elif found["status"] == "match":
        if (cos or others) and made["cents"] != sheet_cents:
            message = f"With the {' and '.join(parts)} left out, that agrees with the sheet's total of {_dollars(sheet_cents)}."
        else:
            message = f"That agrees with the sheet's total of {_dollars(sheet_cents)}."
    elif found["status"] == "differs":
        gap = found["sum"] - sheet_cents
        message = (f"The sheet's total is {_dollars(sheet_cents)}, but the rows read add up to {_dollars(found['sum'])}: {_dollars(abs(gap))} {'more' if gap > 0 else 'less'}. "
                   "Check the rows below against the sheet before you save.")
    else:
        message = found["why"] or "The sheet has no total to check them against. Compare them with the contract."
    if found["status"] != "match":
        _same_as_others(events, notes)
        rows = [e for e in events if e["kind"] == "line" and (e["error"] or e["amount"])]
        if len(rows) > 3 and (any(e["error"] for e in rows) or any(e["item"] for e in rows[:-1])) and rows[-1].get("line") and not rows[-1]["item"] and rows[-1]["amount"] > sum(e["amount"] or 0 for e in rows[:-1]):
            warnings.append(f"{rows[-1]['said']} may be the sheet's total: it is more than all the rows above it that could be read. If so, take the line off.")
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
        if e["kind"] == "skip":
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
            elif e["kind"] == "total?" and e["figures"]:
                said.append((e, "has figures and no description, and wasn't read."))
            elif e["kind"] == "total" and e["figures"]:
                said.append((e, "looks like a total, but it has no figure under the scheduled value, so nothing was checked against it."))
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


def _rolled_up(events: list[dict[str, Any]], work: list[int]) -> list[dict[str, Any]]:
    """Rows whose value is the sum of the rows numbered under them (1 over 1.1 and 1.2)."""
    rows = [e for e in events if e["kind"] == "line" and not e["error"] and e["amount"]]
    found: list[int] = []
    sums = set()
    for i in range(len(rows) - 1, -1, -1):
        stem = re.sub(r"[.\-]0*$", "", rows[i]["item"])
        if not stem:
            continue
        under, at, size = 0, i + 1, len(stem)
        while at < len(rows) and (item := rows[at]["item"]).startswith(stem) and item[size:size + 1] in (".", "-") and item[size + 1:size + 2].isdigit():
            under += 0 if at in sums else rows[at]["amount"]
            at += 1
        _spend(work, (at - i) // 2)
        if at > i + 1 and under == rows[i]["amount"]:
            found.append(i)
            sums.add(i)
    return [rows[i] for i in found]


def _repeats(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows that say again what the rows above come to: under a total, the same figure ("check"), or the
    sum of the lines since the last heading or total with a name that doesn't say so."""
    out: list[dict[str, Any]] = []
    since = count = 0
    total = None
    for e in events:
        if e["kind"] == "title":
            since, count, total = 0, 0, None
        elif e["kind"] in ("total", "total?") and e["amount"]:
            since, count, total = 0, 0, e["amount"]
        elif e["kind"] == "line" and not e["error"] and e["amount"]:
            if e["amount"] == total and not count or count > 1 and e["amount"] == since:
                out.append(e)
                since, count, total = 0, 0, e["amount"]
            else:
                since, count = since + e["amount"], count + 1
    return out


def _last_total(events: list[dict[str, Any]], agreed: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last row with money on it when it is everything above it and has no number while others do, or
    comes after totals that agree: the sheet's total, by whatever name ("Labor & Equipment")."""
    rows = [e for e in events if e["kind"] in ("line", "co") and not e["error"] and e["amount"]]
    if len(rows) < 4 or rows[-1]["kind"] != "line" or any(e["kind"] in ("total", "total?") and e["amount"] for e in events[events.index(rows[-1]):]):
        return None
    last, before = rows[-1], rows[:-1]
    if sum(e["amount"] for e in before) != last["amount"] or last["item"]:
        return None
    return last if agreed or any(e["item"] for e in before) or len(before) > 3 else None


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
            grand: dict[str, Any] | None, names: list[str], problem: str, money: list[int], unknown: list[int], table: dict[str, Any], spans: list[range]) -> dict[str, Any] | None:
    """What the sheet shows as billed, for the Earlier pay apps card: {to_date_cents, previous_cents,
    previous_problem, stored_cents, retainage_cents, retainage_note}, with each line's own figures on it
    (billed: {to_date_cents, previous_cents}); {problem} when it can't be carried to the cent; None when
    nothing is billed."""
    rows = [e for e in events if e["kind"] in ("line", "co")]
    if not any(e["bill"].get(f) for e in events if "bill" in e for f in BILLING) and not any(e["bill_error"] for e in rows):
        return None
    loaded = [e for e in rows if e.get("line")]
    sums = {f: sum(e["bill"].get(f) or 0 for e in loaded) for f in (*BILLING, "retainage")}
    # An allowlist: every one of these has to hold, and the first that doesn't is the reason said.
    problem = problem or next((why for e in rows if (why := _not_proven(e, cols))), "")
    if not problem:            # picked by the person, and headed as net all the same
        problem = _net_said([c for f in BILLING for c in cols.get(f, [])[:1]], names)
    if not problem and money:
        problem = _net_said(money, names) or f"Column {_letter_list(money, names, 4)} {'have' if len(money) > 1 else 'has'} figures that aren't read."
    if not problem and any(e["kind"] == "stop" for e in events):
        problem = "The sheet has a second table that wasn't read."
    if not problem and any(e["kind"] == "total?" and e["figures"] for e in events if "figures" in e and e["amount"] is None):
        problem = "A row with no description has figures billed."
    if not problem and made["op_pct"]:
        problem = "Overhead and profit is a percent on top of the lines, so what was billed on it can't be told."
    if not problem and (check["status"] != "match" or not grand):
        problem = "The rows don't add up to the sheet's total." if check["status"] == "differs" else "There is no total row that all the lines agree with."
    nonzero = [abs(e["bill"].get(f) or 0) for e in loaded for f in BILLING if e["bill"].get(f)]
    if not problem and nonzero and max(nonzero) <= 10_000 and max((e["amount"] or 0) for e in loaded) > 10_000 and not any("balance" in e["agree"] for e in loaded if e["bill"].get("to_date")):
        problem = "The billed columns look like percents, not dollars."
    if not problem:
        for f in BILLING:
            said = grand["bill"].get(f)
            if f in cols and (said or 0) != sums[f]:
                problem = f"The sheet's total for “{FIELDS[f]}” is {_dollars(said or 0)}, but its lines add up to {_dollars(sums[f])}."
                break
        problem = problem or _not_proven(grand, cols)
    if problem:
        return {"problem": problem}
    if not sums["to_date"] and not sums["previous"]:
        return None
    out: dict[str, Any] = {"to_date_cents": sums["to_date"] or None, "previous_cents": None, "previous_problem": "", "stored_cents": sums["stored"],
                           **_kept_back(_retainage(loaded, grand, cols, sums), loaded, grand, cols, names, spans, table)}
    if "previous" in cols and sums["previous"] and sums["previous"] != sums["to_date"]:
        if "stored" in cols or any("stored" in _words(h) for h in names):
            # G703 column D leaves stored materials out: what was stored and billed last time is in F still, or in
            # E once it is installed, and the sheet doesn't say which. Carried short, it would be billed twice.
            out["previous_problem"] = ("What was billed before this period leaves out materials stored on the last pay app, so they could be billed twice. "
                                       "To start from the last pay app, open it and enter each line's total completed and stored to date under Earlier pay apps.")
        elif unknown:   # it could be the stored materials
            out["previous_problem"] = (f"Column{'s' if len(unknown) > 1 else ''} {_letter_list(unknown, names, 4)} {'weren’t' if len(unknown) > 1 else 'wasn’t'} read, so what was billed before this period can't be told for sure. "
                                       "To start from the last pay app, open it and enter its totals to date under Earlier pay apps.")
        elif any(e["bill"].get("previous") and not ("parts" in e["agree"] or e["bill"]["added"] and e["agree"]) for e in loaded):
            out["previous_problem"] = "Nothing else on the sheet bears out what was billed before this period."
        else:
            out["previous_cents"] = sums["previous"]
    if not out["to_date_cents"] and not out["previous_cents"]:
        return {"problem": out["previous_problem"] or "The sheet has no total to date."}
    for e in loaded:
        e["line"]["billed"] = {"to_date_cents": e["bill"].get("to_date") or 0, "previous_cents": e["bill"].get("previous") or 0}
    return out


def _not_proven(e: dict[str, Any], cols: dict[str, list[int]]) -> str:
    """Why this row's billed figures aren't plainly right, or "". A row with work billed is proven when
    before + this period + stored come to its total to date, and its value less that is its balance,
    whichever of them the sheet has, and at least one of them."""
    bill, said = e["bill"], e["said"]
    done = bill.get("to_date")
    any_billed = any(bill.get(f) for f in BILLING)
    if e["bill_error"]:
        return f"{said}: {e['bill_error']}."
    if e.get("off"):
        return f"{said}: {e['off']}."
    if not any_billed:
        return ""
    if e["kind"] == "co":
        return f"{said} is a change order with work billed on it. Change orders come in after the schedule."
    if e["kind"] == "line" and not e.get("line"):
        return f"{said} has work billed on it and wasn't loaded as a line."
    if e.get("loose"):
        return f"{said} may be a change order."
    if any((bill.get(f) or 0) < 0 for f in BILLING):
        return f"{said} has a negative figure billed."
    if done is None:
        return f"{said} has no total to date."
    if done > (e["amount"] or 0):
        return f"{said} is billed {_dollars(done)} to date, more than its scheduled value."
    if bill.get("stored") and "to_date" in cols and "parts" not in e["agree"]:
        return f"{said}: its total to date may leave out the {_dollars(bill['stored'])} of materials stored."
    if "balance" in cols and "balance" not in e["agree"] or not e["agree"] & {"parts", "balance"}:
        return f"{said}: nothing else on the sheet bears out its {_dollars(done)} billed, like a balance to finish or what was billed before."
    return ""


def _retainage(loaded: list[dict[str, Any]], grand: dict[str, Any] | None, cols: dict[str, list[int]], sums: dict[str, int]) -> dict[str, Any]:
    """{retainage_cents: held to date, or None when the sheet doesn't plainly say; retainage_note: why}."""
    none = lambda why: {"retainage_cents": None, "retainage_note": why}
    if "retainage" not in cols:
        return none("The sheet doesn't plainly give the retainage held to date. Enter it from the last pay app." if "held" in cols else "The sheet has no retainage column.")
    if any(e["bill"].get("retainage_pct") for e in loaded) or (grand and grand["bill"].get("retainage_pct")):
        return none("The sheet shows retainage as a percent.")
    if any(e["bill"].get("retainage_bad") for e in loaded):
        return none("The sheet's retainage column has something that isn't a figure.")
    held = [e["bill"]["retainage"] for e in loaded if e["bill"].get("retainage") is not None]
    bottom = grand["bill"].get("retainage") if grand else None
    if held and bottom is None and any(e["bill"].get("to_date") and e["bill"].get("retainage") is None for e in loaded):
        return none("The sheet's retainage is blank on some of the lines billed.")
    if not held:
        if bottom is None:
            return none("The sheet's retainage column is empty.")
        held = [bottom]
    total = sum(held)
    if bottom is not None and bottom != total:
        return none(f"The sheet's retainage total is {_dollars(bottom)}, but its lines add up to {_dollars(total)}.")
    if total < 0 or total > (sums["to_date"] or 0) or any((e["bill"].get("retainage") or 0) > (e["bill"].get("to_date") or 0) for e in loaded):
        return none("The sheet's retainage is more than what is billed.")
    # 10 on every line, or next to nothing of what is billed: percents typed as numbers ("Retainage (if variable rate)").
    done = sums["to_date"] or 0
    same = len(set(held)) == 1 and held[0] % 100 == 0 and held[0] <= 2_000
    billed = [e["bill"].get("to_date") or 0 for e in loaded if e["bill"].get("retainage")]
    # The same 10 on lines billed differently, or a 10 that isn't a plain percent of its line, isn't dollars.
    odd = same and total and (len(set(billed)) > 1 or total * 20 < done or total * 200 % done > 200)
    if total and max(held) <= 10_000 and (total * 100 < done or odd):
        return none("The sheet's retainage column looks like a percent.")
    return {"retainage_cents": total, "retainage_note": ""}


def _kept_back(found: dict[str, Any], loaded: list[dict[str, Any]], grand: dict[str, Any] | None, cols: dict[str, list[int]], names: list[str],
               spans: list[range], table: dict[str, Any]) -> dict[str, Any]:
    """What _retainage found, unless another column says some of it was released: then what is left, when the
    sheet has a column of it that comes to the one less the other on every row, or None and why."""
    if found["retainage_cents"] is None:
        return found
    found["retainage_at"] = at = cols["retainage"][0]
    beside = {c: _kept(names[c]) for c in cols.get("held", []) if any(_nonzero(row, spans[c]) for _, _, row in table["body"])}
    if _kept(names[at]):       # picked by the person, and headed as one period's or as what was released
        beside[at] = _kept(names[at])
    out, net, part = ([c for c, k in beside.items() if k == kind] for kind in ("out", "net", "part"))
    rows = [e["row"] for e in [*loaded, *([grand] if grand else [])]]
    figure = lambda row, c: _cents(row, spans[c])
    comes = lambda c, parts: all(None not in (held := [figure(row, k) for k in (c, at, *parts)]) and held[0] == held[1] - sum(held[2:]) for row in rows)
    if len(net) == 1 and comes(net[0], out):
        return {"retainage_cents": sum(figure(e["row"], net[0]) for e in loaded) or (figure(grand["row"], net[0]) if grand else 0), "retainage_note": "", "retainage_at": net[0]}
    if len(part) == 2 and not out and not net and all(None not in (held := [figure(row, k) for k in (at, *part)]) and held[0] == held[1] + held[2] for row in rows):
        return found               # before, and this period: they come to what is held
    if why := [*out, *net, *part]:
        return {"retainage_cents": None, "retainage_note": (f"Column{'s' if len(why) > 1 else ''} {_letter_list(why, names, 4)} {'have' if len(why) > 1 else 'has'} "
                                                           f"{'retainage released or paid' if out else 'another figure for the retainage'}, so what is still held can't be told for sure. Enter it from the last pay app.")}
    return found


# ---------- pasted rows ----------

def _records(text: str, delimiter: str) -> tuple[list[tuple[int, str, list[str]]], set[str]]:
    """A file's or a paste's rows as (line number, how it was split, cells), blank ones left out, and
    what there was more of than is read: "rows", "columns" with something in them. A quoted cell may run over lines; a quote left open is read
    as that line alone, so it can't swallow the rows after it."""
    lines = [line + "\n" for line in text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    how = {"\t": "tab", ",": "comma", ";": "semi"}[delimiter]
    out: list[tuple[int, str, list[str]]] = []
    at, more = 0, set()
    while at < len(lines):
        used, row = 1, None
        if '"' in lines[at]:
            # The row runs to the line where its quotes come out even: a G703's headings, broken over lines in
            # their cells, take 20 or 30. One left open is read as this line alone.
            end, quotes = at, 0
            for k in range(at, min(len(lines), at + 100)):
                quotes += lines[k].count('"')
                if quotes % 2 == 0:
                    end = k
                    break
            window = lines[at:end + 1]
            reader = csv.reader(window + ["\n"], delimiter=delimiter, strict=True)
            try:
                row = next(reader, [])
                used = reader.line_num
            except csv.Error:
                row = None
            if used > len(window) or row and any(_swallowed(c, delimiter) for c in row if "\n" in c):
                row, used = None, 1
        if row is None:
            row, used = lines[at].rstrip("\n").split(delimiter), 1
        cells = [" ".join(c.split())[:MAX_CELL] for c in row[:MAX_COLS]]
        if any(c.strip() for c in row[MAX_COLS:]):
            more.add("columns")
        if any(cells):
            if len(out) >= MAX_ROWS:
                return out, {*more, "rows"}
            out.append((at + 1, how, cells))
        at += max(used, 1)
    return out, more


def _swallowed(cell: str, delimiter: str) -> bool:
    """Whether a quoted cell is really a stray quote and the rows after it: more lines than a heading
    has, or lines that are cells and figures themselves."""
    lines = cell.split("\n")
    return len(lines) > 12 or sum(1 for x in lines if delimiter in x and re.search(r"\d", x)) > (1 if delimiter != "," else 2)


def _text_rows(text: str) -> tuple[list[tuple[int, str, list[str]]], set[str]]:
    if "\t" in text:
        return _records(text, "\t")
    more = {"rows"} if text.count("\n") > MAX_ROWS else set()
    if any(any(c.strip() for c in re.split(r" {2,}" if re.search(r"\S {2,}\S", x) else ",", x)[sov.MAX_CELLS:]) for x in text.split("\n") if len(x) > sov.MAX_CELLS):
        more.add("cells")
    return sov._split_lines(text), more


def _more(out: dict[str, Any], more: set[str]) -> dict[str, Any]:
    """The answer, saying what of the sheet is past the most that is read."""
    if more & {"columns", "cells"}:
        most = MAX_COLS if "columns" in more else sov.MAX_CELLS
        said = f"Only the first {most} columns were read, to column {column_letter(most - 1)}. There is something in the ones after it, so check that none of it is part of a line."
        if out.get("ask"):
            out["ask"] += " " + said
        else:
            out["warnings"].insert(0, said)
        if out.get("billed"):
            out["billed"] = {"problem": f"Only the first {most} columns were read."}
            for line in out["lines"]:
                line.pop("billed", None)
    if "rows" in more:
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
    if report := _estimate_report(rows):
        return {"lines": [], "warnings": [], "error": report}
    table = _table(rows, columns, anywhere=False)
    if table:
        return _more(_read_table(table, file=False), more)
    why = _doubt(rows)
    out = None if why else _plain_answer(rows, [r for _, _, r in rows] if "\t" not in text else sov._split_rows(text))
    if out and out["lines"]:
        first = rows[0][2]
        if all(_UNIT_WORD.fullmatch(line["description"]) for line in out["lines"]):
            why = "nothing says what each line is"
        elif len([x for x in first if x]) > 1 and not any(_numeric(x) for x in first) and any(_field(_words(x)) == "description" for x in first):
            why = "the first row looks like headings, but none it knows is for the figures"   # "Description | Contract Number"
    if why:
        return _more(_ask(f"The rows have no headings Duracash knows, and {why}.", _table(rows, [], anywhere=False)), more)
    return _more(out, more)


def _plain_answer(rows: list[tuple[int, str, list[str]]], cells: list[list[str]]) -> dict[str, Any]:
    out = sov.read_plain(cells)
    titles = [w for _, _, r in rows if not any(_numeric(x) for x in r) and (w := " ".join(x for x in r if x)) and _co_title(w)]
    if titles and out["lines"]:
        out["warnings"].append(f"The rows under “{titles[0][:60]}” may be change orders. If they are, take them off and enter each under Change orders on the job: it adds its own line when it is signed.")
    out["notes"] = _plain_notes(rows)
    cents = sum(sov.extend(sov.to_milli(line["quantity"]), sov.to_cents(line["rate"])) for line in out["lines"] if not line.get("needs_price"))
    if out["op_pct"]:
        cents += sov.markup(cents, sov.to_bp(out["op_pct"]))
    n = len(out["lines"])
    out["total_cents"] = cents
    out["used"] = "No headings: the words on each row are its description, and its figures the quantity, the unit price or the amount." if n else ""
    asked = _table(rows, [], anywhere=False) if n else None
    out["columns"] = asked["columns"] if asked and len(asked["columns"]) > 1 else []   # to say what each is, if that is wrong
    out["check"] = {"status": "none", "message": "There is no heading row, so check each line." if n else "", "sheet_cents": None, "read": f"{n} line{'' if n == 1 else 's'}, {_dollars(cents)}"}
    return out


def _estimate_report(rows: list[tuple[int, str, list[str]]]) -> str:
    """Why Georgia DOT's Estimate Summary can't be read, whatever columns are picked."""
    if any("auth qty" in _words(c) for _, _, r in rows[:HEADING_ROWS] for c in r) and any(re.search(r"\bqty to date\b", _words(c)) for _, _, r in rows[:HEADING_ROWS] for c in r):
        return ("This looks like a Georgia DOT Estimate Summary. It puts each item over several rows, with the quantity and the unit price in one column, so it can't be read. "
                "Type each item with its authorized quantity and unit price, or load the bid schedule.")
    return ""


def _plain_figures(row: list[str]) -> list[tuple[int, str]]:
    held = [(c, x) for c, x in enumerate(row) if _numeric(x)]
    if held and held[0][0] == 0 and len(held) > 1 and sov.ITEM_RE.match(row[0]):
        held = held[1:]
    return held


def _doubt(rows: list[tuple[int, str, list[str]]]) -> str:
    """Why rows with no headings can't be read one by one, or "": figures that aren't plainly quantity,
    unit price and amount, as a G703's are when its heading row wasn't copied."""
    places: set[int] = set()
    for k, ((_, _, row), (_, _, under)) in enumerate(zip(rows[:20], rows[1:21])):
        if sum(1 for c in row if c) >= 3 and not any(_numeric(c) for c in row) and _plain_figures(under):
            return f"{'the first row' if k == 0 else f'row {k + 1}'} looks like headings"
    for n, (_, how, row) in enumerate(rows, start=1):
        got = _plain_figures(row)
        if not got or not any(re.search(r"[A-Za-z]", c) for c in row):
            continue
        places.add(got[0][0])
        if _THREE.fullmatch(_plain(got[-1][1])) and got[-1][1].rstrip(") ").endswith("0"):
            return f"{got[-1][1][:20]} on row {n} could be {got[-1][1].split('.')[0].strip('$ (-')} or {got[-1][1].strip('$ ()-').replace('.', ',')}"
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
    work = [MAX_WORK]

    def headed(rows: list[Any]) -> bool:
        try:
            return _find_headings(rows, True, work) is not None
        except _TooMuch:          # the sheets after it aren't looked at: the person says which
            return False

    grids = []
    for g in book["sheets"]:
        rows, cut = _grid_rows(g)
        grids.append(({**g, "more": cut | ({"rows"} if g["more"] else set())}, rows))
    if sheet is None:
        fits = [(g, rows) for g, rows in grids if rows and len(book["names"]) > 1 and headed(rows)]
        filled = [(g, rows) for g, rows in grids if rows]
        if len(book["names"]) == 1 or work[0] > 0 and len(fits) == 1 and len(grids) == len(names) or len(filled) == 1 and len(grids) == len(names):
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
    out = _file_answer(rows, grid["more"], grid["hidden"], columns, work)
    _others(out, grid, grids, names)
    return {**out, "sheets": names, "sheet": grid["at"]}


def _others(out: dict[str, Any], grid: dict[str, Any], grids: list[tuple[dict[str, Any], list[Any]]], names: list[str]) -> None:
    """The workbook's other sheets: named, and one whose rows go on in the same columns (a second page
    with no headings of its own) takes the agreement with the total away."""
    if out.get("ask") or out.get("error"):
        return
    at = {x["field"]: x["n"] for x in out["columns"]}
    figures = [at[f] for f in FIGURES if f in at]
    goes_on = []
    for g, rows in grids:
        # A G702 summary is part of the same pay app: its figures are the schedule's own totals.
        summary = any(re.search(r"original contract sum|contract sum to date|certificate for payment", c, re.I) for _, _, r in rows for c in r)
        if g["at"] != grid["at"] and not summary and any(
                at["description"] < len(r) and re.search(r"[A-Za-z]{3}", r[at["description"]]) and any(c < len(r) and re.search(r"[1-9]", r[c]) for c in figures) for _, _, r in rows if "description" in at):
            goes_on.append(names[g["at"]][:40])
    if goes_on:
        said = " and ".join(f"“{n}”" for n in goes_on[:3])
        out["warnings"].insert(0, f"The sheet{'s' if len(goes_on) > 1 else ''} {said} also {'have' if len(goes_on) > 1 else 'has'} rows with figures, and {'weren’t' if len(goes_on) > 1 else 'wasn’t'} read. If the schedule goes on there, add those lines.")
        out["check"].update(status="none", message=f"Rows on {said} weren't read, so the total can't be relied on.")
        if out.get("billed"):
            out["billed"] = {"problem": f"Rows on {said} weren't read."}
            for line in out["lines"]:
                line.pop("billed", None)
    elif len(names) > 1:
        out["notes"].append(f"Only the sheet “{names[grid['at']][:40]}” was read.")


def _grid_rows(grid: dict[str, Any]) -> tuple[list[tuple[int, str, list[str]]], set[str]]:
    """The sheet's rows that aren't blank, and what there was more of than is read (_records)."""
    out, more = [], {"columns"} if grid.get("wide") else set()
    for n, cells in grid["rows"]:
        if len(cells) > MAX_COLS and any(c.strip() for c in cells[MAX_COLS:]):
            more.add("columns")
        row = [UNSAVED if (n, c) in grid["unsaved"] else " ".join(x.split())[:MAX_CELL] for c, x in enumerate(cells[:MAX_COLS])]
        if any(row):
            out.append((n, "cell", row))
    return out[:MAX_ROWS], more | ({"rows"} if len(out) > MAX_ROWS else set())


def _file_answer(rows: list[tuple[int, str, list[str]]], more: set[str], hidden: set[int], columns: list[str] | None, work: list[int] | None = None) -> dict[str, Any]:
    if not rows:
        return {"error": NOT_READ["empty"]}
    if report := _estimate_report(rows):
        return {"error": report}
    table = _table(rows, columns, anywhere=True, work=work)
    if table is None:
        return _more(_ask("Duracash found no headings it knows, like Description of Work and Scheduled Value.", _table(rows, [], anywhere=True)), more)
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
    if "rate" in used and "amount" not in used and "quantity" not in used:
        raise SovError("A unit price needs its quantity. Pick the quantity column too, or pick Scheduled value if it is the whole line's price.")
    return chosen
