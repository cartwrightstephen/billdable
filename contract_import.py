"""Read a contract into the New job and Add client forms (Stephen's Oct 29 review, G4 and S12).

A contract comes as a Word file (.docx), a PDF with text in it, a .txt, or pasted text. The text
is read with the standard library only: zipfile and expat for .docx; zlib to inflate a PDF's
compressed streams, then the strings its text operators (Tj, TJ, ' and ") draw. Plain rules, like
the rest of importer.py, then look for the contract sum, retainage, the contract or PO number,
the project's name and address, the client, the start and completion dates, the day pay apps
are due, the payment terms and a schedule of values (through sov.parse_rows).

Nothing is saved here: the answer is what the form fills in, for the person to check before
Save. A scanned PDF has no text to read, so it says so, unless the caller hands in the text the
background reader (ocr.py) stored for the same file; a broken file never raises.
"""

from __future__ import annotations

import io
import re
import zipfile
import time
import zlib
from datetime import date, datetime
from typing import Any
from xml.parsers import expat

import sov
from domain.validate import check_field, normalize_phone, split_address

NO_TEXT = "Couldn't read text from this file; fill the fields in by hand."
NOT_OPENED = "Couldn't open this file. Save it again as a Word file or a PDF, or paste the text."
WRONG_TYPE = "Choose a Word file (.docx), a PDF or a .txt file, or paste the text."
MAX_TEXT = 400_000          # characters kept of a contract's text
MAX_PART = 12 * 1024 * 1024  # the most a .docx's document may inflate to: a 300-page contract is about 5 MB
MAX_ELEMENTS = 600_000      # the most elements a .docx's document may have, so empty ones can't keep the server busy
MAX_DEPTH = 200             # and how deep they may go
MAX_ZIP_DIRECTORY = 1024 * 1024  # how big a .docx's list of parts may be; a real one is a few KB
MIN_LETTERS = 40            # fewer letters than this is no text (a scan's stray marks)


def read(name: str, data: bytes, company_name: str = "", ocr_text: Any = None) -> dict[str, Any]:
    """{ok, fields, found, sov, notes} from a contract file, or {ok: False, error}. ocr_text()
    gives the text stored for a scan of the same PDF, if any; it is asked only when no text is
    found in the PDF itself."""
    ext = ("." + str(name or "").rsplit(".", 1)[-1].lower()) if "." in str(name or "") else ".txt"
    error = ""
    try:
        if ext == ".docx":
            text = docx_text(data)
        elif ext == ".pdf":
            text = pdf_text(data)
        elif ext in {".txt", ".text", ".md"}:
            text = plain_text(data)
        else:
            return {"ok": False, "error": WRONG_TYPE}
    except (zipfile.BadZipFile, KeyError, ValueError):
        text, error = "", NOT_OPENED if ext == ".docx" else NO_TEXT
    except Exception:  # a file this reader doesn't understand is never a crash
        text, error = "", NO_TEXT
    text = (text or "")[:MAX_TEXT]
    if _too_few_letters(text) and ext == ".pdf" and ocr_text is not None:
        try:
            text = str(ocr_text() or "")[:MAX_TEXT]
        except Exception:
            text = ""
    if _too_few_letters(text):
        return {"ok": False, "error": error or NO_TEXT}
    return {"ok": True, **suggest(text, company_name)}


def _too_few_letters(text: str) -> bool:
    return len(re.findall(r"[A-Za-z]", text)) < MIN_LETTERS


# ---------- Word ----------

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main}"   # as expat names a tag


class _Enough(Exception):
    """MAX_TEXT characters have been read: the rest is left."""


class _WordReader:
    """A document's lines, as the parser goes by: no tree is built, so what it holds at any moment
    is the text kept so far and one row's cells, however big the file inflates."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.runs: list[str] = []    # the paragraph being read
        self.cells: list[list[str]] = []   # a table cell's paragraphs, innermost last
        self.rows: list[list[str]] = []    # a table row's cells, innermost last
        self.in_text = self.depth = self.elements = self.kept = 0

    def start(self, tag: str, attrs: Any) -> None:
        self.elements += 1
        self.depth += 1
        if self.elements > MAX_ELEMENTS or self.depth > MAX_DEPTH:
            raise ValueError("too big")
        if tag == W + "t":
            self.in_text += 1
        elif tag == W + "tab":
            self.runs.append("\t")
        elif tag in (W + "br", W + "cr"):
            self.runs.append("\n")
        elif tag == W + "tr":
            self.rows.append([])
        elif tag == W + "tc":
            self.cells.append([])

    def end(self, tag: str) -> None:
        self.depth -= 1
        if tag == W + "t":
            self.in_text -= 1
        elif tag == W + "p":
            (self.cells[-1] if self.cells else self.lines).append("".join(self.runs))
            self.runs.clear()
        elif tag == W + "tc" and self.cells:
            cell = " ".join(self.cells.pop()).strip()
            if self.rows:
                self.rows[-1].append(cell)
        elif tag == W + "tr" and self.rows:
            self.lines.append("\t".join(self.rows.pop()))

    def chars(self, text: str) -> None:
        if self.in_text:
            self.runs.append(text)
            self.kept += len(text)
            if self.kept >= MAX_TEXT:
                raise _Enough()


def _refuse_doctype(*_: Any) -> None:
    raise ValueError("entities")  # a Word file never has them; refusing them keeps the parser safe


def _zip_directory_size(data: bytes) -> int:
    """What the zip's end record says its list of parts takes up (zipfile reads that much, and
    builds an object per part). 0 when there's no end record: zipfile then says it's no zip."""
    at = data.rfind(b"PK\x05\x06", max(0, len(data) - 66_000))
    return int.from_bytes(data[at + 12:at + 16], "little") if at >= 0 else 0


def docx_text(data: bytes) -> str:
    """The document's paragraphs, one per line; a table's rows as tab-separated cells. Stops at
    MAX_TEXT characters; a file past the size, element or depth limits raises ValueError."""
    if _zip_directory_size(data) > MAX_ZIP_DIRECTORY:
        raise ValueError("too big")
    reader = _WordReader()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    parser.StartElementHandler, parser.EndElementHandler = reader.start, reader.end
    parser.CharacterDataHandler = reader.chars
    parser.StartDoctypeDeclHandler = _refuse_doctype
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_PART:
            raise ValueError("too big")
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
    return "\n".join(reader.lines + ["".join(reader.runs)] if reader.runs else reader.lines)


def plain_text(data: bytes) -> str:
    """A text file's first MAX_TEXT characters (at most four bytes each), without decoding the rest."""
    return data[:MAX_TEXT * 4].decode("utf-8", "replace")[:MAX_TEXT]


# ---------- PDF ----------

_STREAM = re.compile(rb"stream\r?\n")
_SKIP = re.compile(rb"/Subtype\s*/Image|/Type\s*/(ObjStm|XRef|XObject)|/Length1")
MAX_INFLATED = 30 * 1024 * 1024  # the most all of a PDF's streams may inflate to, together
MAX_HEAD = 4096                  # how far back a stream's dictionary is looked for
READ_SECONDS = 1.5               # a PDF is read for this long at most; what was read by then is kept


def pdf_text(data: bytes, seconds: float = READ_SECONDS) -> str:
    """The text a PDF draws, from its content streams (inflated when FlateDecode). Fonts with
    their own encodings come out as nonsense, which then reads as no text. Every step moves
    forward through the file, and the reading stops at MAX_TEXT characters, MAX_INFLATED bytes
    inflated or `seconds`, so a small crafted file can't keep the server busy."""
    if not data.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    deadline = time.monotonic() + seconds
    parts: list[str] = []
    kept = 0
    budget = MAX_INFLATED
    pos = 0
    last_obj, obj_from = -1, 0
    while kept < MAX_TEXT and budget > 0 and time.monotonic() < deadline:
        m = _STREAM.search(data, pos)
        if not m:
            break
        end = data.find(b"endstream", m.end())
        if end < 0:
            break
        pos = end + 9
        while True:  # the last "obj" before this stream, found moving forward only
            k = data.find(b"obj", obj_from, m.start())
            if k < 0:
                break
            last_obj, obj_from = k, k + 3
        obj_from = max(obj_from, m.start())
        head = data[max(0, last_obj, m.start() - MAX_HEAD):m.start()]
        if _SKIP.search(head):
            continue  # pictures, packed objects and embedded fonts hold no page text
        raw = data[m.end():end].rstrip(b"\r\n")
        if b"/FlateDecode" in head or b"/Fl " in head or b"/Fl]" in head:
            raw = _inflate(raw, min(MAX_PART, budget))
            if raw is None:
                continue
            budget -= len(raw)
        elif b"/Filter" in head:
            continue  # other filters (pictures, mostly) are not read
        if b"T" in raw:
            text = _content_text(raw, deadline, MAX_TEXT - kept)
            if text.strip():
                parts.append(text)
                kept += len(text)
    return "\n".join(parts)


def _inflate(raw: bytes, limit: int = MAX_PART) -> bytes | None:
    try:
        d = zlib.decompressobj()
        out = d.decompress(raw, max(1, limit))
        return out
    except zlib.error:
        return None


_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}


_OCTAL = re.compile(rb"[0-7]{1,3}")
_NAME = re.compile(rb"/[^\s/\[\]()<>{}%]*")
_NUMBER = re.compile(rb"[+-]?(\d+\.?\d*|\.\d+)")
_WORD = re.compile(rb"[^\s/\[\]()<>{}%]+")
_NOT_HEX = re.compile(rb"[^0-9A-Fa-f]")
_PLAIN = re.compile(rb"[^()\\]+")
_LINE_END = re.compile(rb"[\r\n]")


def _tokens(src: bytes, deadline: float | None = None):
    """The tokens of a content stream: ("s", bytes) strings, ("n", float) numbers, "[" and "]",
    and ("o", operator). Each pattern is matched in place (pattern.match(src, i)), never on a
    copy of the rest of the stream, so reading is linear in the stream's length; past
    `deadline` the tokens simply end."""
    i, n, steps = 0, len(src), 0
    while i < n:
        steps += 1
        if deadline is not None and not steps % 1024 and time.monotonic() >= deadline:
            return
        c = src[i:i + 1]
        if c in b" \t\r\n\f\x00":
            i += 1
        elif c == b"%":
            m = _LINE_END.search(src, i)
            i = m.start() if m else n
        elif c == b"(":
            depth, i, buf = 1, i + 1, bytearray()
            while i < n and depth:
                steps += 1
                if deadline is not None and not steps % 1024 and time.monotonic() >= deadline:
                    return
                run = _PLAIN.match(src, i)
                if run:  # letters with no brackets or escapes, taken in one step
                    if len(buf) < MAX_TEXT:
                        buf += run.group(0)
                    i = run.end()
                    continue
                ch = src[i:i + 1]
                if ch == b"\\":
                    nxt = src[i + 1:i + 2]
                    if nxt in _ESCAPES:
                        buf += _ESCAPES[nxt]
                        i += 2
                    elif nxt and nxt in b"01234567":
                        octal = _OCTAL.match(src, i + 1, i + 4).group(0)
                        buf.append(int(octal, 8) & 0xFF)
                        i += 1 + len(octal)
                    else:
                        i += 2  # a line continuation, or an escape that means the character
                    continue
                if ch == b"(":
                    depth += 1
                elif ch == b")":
                    depth -= 1
                    if not depth:
                        i += 1
                        break
                buf += ch
                i += 1
            yield ("s", bytes(buf))
        elif c == b"<" and src[i + 1:i + 2] != b"<":
            end = src.find(b">", i)
            end = n if end < 0 else end
            hexed = _NOT_HEX.sub(b"", src[i + 1:end])
            yield ("s", bytes.fromhex((hexed + b"0" * (len(hexed) % 2)).decode()))
            i = end + 1
        elif c in b"[]":
            yield (c.decode(), None)
            i += 1
        elif c == b"/":
            m = _NAME.match(src, i)
            yield ("name", m.group(0))
            i += len(m.group(0))
        elif c in b"<>{}":
            i += 2 if src[i:i + 2] in (b"<<", b">>") else 1
        else:
            m = _NUMBER.match(src, i)
            if m:
                yield ("n", float(m.group(0)))
                i += len(m.group(0))
                continue
            m = _WORD.match(src, i)
            word = m.group(0) if m else src[i:i + 1]
            yield ("o", word)
            i += len(word)


def _decode(b: bytes) -> str:
    if len(b) >= 2 and b.count(0) * 3 >= len(b):
        try:
            return b.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def _content_text(src: bytes, deadline: float | None = None, limit: int = MAX_TEXT) -> str:
    out: list[str] = []
    size = 0  # characters in out so far: reading stops at `limit`
    operands: list[Any] = []
    array: list[Any] | None = None
    for kind, value in _tokens(src, deadline):
        if size >= limit:
            break
        before = len(out)
        if kind == "[":
            array = []
        elif kind == "]":
            operands.append(("a", array or []))
            array = None
        elif kind in ("s", "n", "name"):
            (array if array is not None else operands).append((kind, value))
        else:
            op = value
            if op == b"Tj" and operands and operands[-1][0] == "s":
                out.append(_decode(operands[-1][1]))
            elif op in (b"'", b'"') and operands and operands[-1][0] == "s":
                out.append("\n" + _decode(operands[-1][1]))
            elif op == b"TJ" and operands and operands[-1][0] == "a":
                for k, v in operands[-1][1]:
                    if size >= limit:
                        break
                    if k == "s":
                        out.append(_decode(v))
                        size += len(out[-1])
                    elif k == "n" and v < -180:
                        out.append(" ")  # a wide gap between letters is a space
                        size += 1
            elif op in (b"Td", b"TD"):
                ty = operands[-1][1] if operands and operands[-1][0] == "n" else 0
                out.append("\n" if ty else " ")
            elif op in (b"T*", b"Tm", b"ET"):
                out.append("\n")
            operands = []
            if op != b"TJ":
                size += sum(len(piece) for piece in out[before:])
    # Blank lines are at most one, then spaces and tabs before a line end go: each one pass over
    # the text (the regex [ \t]+\n was quadratic on a long run of spaces, review C1).
    lines = re.sub(r"\n{3,}", "\n\n", "".join(out)[:limit]).split("\n")
    return "\n".join([line.rstrip(" \t") for line in lines[:-1]] + lines[-1:])


# ---------- what the contract says ----------

MONTHS = {m: n for n, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], start=1)}
_DATE = (r"(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
         r"|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})")
_MONEY = r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+(?:\.\d{2})?)"


def _to_date(text: str) -> str:
    t = text.strip().lower().replace(",", " ")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            return date.fromisoformat(t).isoformat()
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", t)
        if m:
            year = int(m.group(3))
            return date(year + 2000 if year < 100 else year, int(m.group(1)), int(m.group(2))).isoformat()
        m = re.fullmatch(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s+(\d{4})", re.sub(r"\s+", " ", t))
        if m:
            month = next((n for name, n in MONTHS.items() if name.startswith(m.group(1)[:3])), 0)
            return date(int(m.group(3)), month, int(m.group(2))).isoformat()
    except ValueError:
        return ""
    return ""


def _cents(text: str) -> int:
    return int(round(float(text.replace(",", "")) * 100))


def _first(pattern: str, text: str, flags: int = re.I) -> re.Match | None:
    return re.search(pattern, text, flags)


def _clean_name(name: str) -> str:
    name = re.sub(r"\s+", " ", name).strip(" ,.;:\"'“”()")
    # "This Agreement is made between ABC Builders, LLC" is ABC Builders, LLC; "and XYZ" is XYZ.
    name = re.split(r"(?i)\bbetween\s+", name)[-1]
    name = re.sub(r"(?i)^(?:and|by)\s+", "", name).strip(" ,.;:")
    name = re.sub(r"(?i)^(the|a|an)\s+", "", name) if re.match(r"(?i)^the\s+(contractor|owner|subcontractor)\b", name) else name
    return name[:120]


def _same_company(a: str, b: str) -> bool:
    from domain import customer_key
    return bool(a and b) and customer_key(a) == customer_key(b)


# A party's role word as contracts write it -> the client type it means (J2).
ROLE_TYPES = [("general contractor", "gc"), ("contractor", "gc"), ("subcontractor", "sub"), ("owner", "owner"),
              ("developer", "owner"), ("homeowner", "homeowner"), ("county", "public"), ("city of", "public"),
              ("authority", "public"), ("department", "public"), ("school district", "public")]


def _parties(text: str) -> list[tuple[str, str]]:
    """(name, role word) for each party the contract names: "Contractor: ABC Builders",
    "ABC Builders (the "Contractor")", "between ABC Builders ... and Hartline Tile"."""
    found: list[tuple[str, str]] = []
    for m in re.finditer(r"(?im)^[ \t]*(?:the\s+)?(general contractor|contractor|subcontractor|owner|developer|client|customer)\s*(?:name\s*)?[:\-]\s{0,10}(?:the\s+)?([^\n\t]{2,120})$", text):
        found.append((_clean_name(m.group(2)), m.group(1).lower()))
    after = 0  # a name never reaches back past an earlier bracket
    for m in _ROLE_IN_BRACKETS.finditer(text):
        name = _name_before(text, m.start(), after)
        after = m.end()
        if name:
            found.append((_clean_name(name), m.group(1).lower()))
    return [(n, r) for n, r in found if n and re.search(r"[A-Za-z]", n)]


_ROLE_IN_BRACKETS = re.compile(r"\(\s*(?:hereinafter\s+(?:called\s+|referred to as\s+)?)?(?:the\s+)?[\"“']?(General Contractor|Contractor|Subcontractor|Owner|Developer)[\"”']?\s*\)")
_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789&.,' -")


def _name_before(text: str, at: int, start: int) -> str:
    """The name just before "(the Owner)" at `at`: what the pattern
    ([A-Z][A-Za-z0-9&.,' -]{2,80}?)\\s*,?\\s*\\( would take, found by walking back a bounded
    distance (that pattern, searched over the whole text, was quadratic on a long run of spaces)."""
    end = at  # the name ends where only spaces and one comma are left before the bracket
    while end > start and text[end - 1].isspace():
        end -= 1
    if end > start and text[end - 1] == ",":
        end -= 1
        while end > start and text[end - 1].isspace():
            end -= 1
    first = max(start, end - 81)
    run = end  # the name's letters run back from its end, no further than 81 characters
    while run > first and text[run - 1] in _NAME_CHARS:
        run -= 1
    for s in range(run, end):
        stop = max(s + 3, end)  # at least three characters, taking spaces or a comma from the gap
        if "A" <= text[s] <= "Z" and stop <= at and all(c in _NAME_CHARS for c in text[end:stop]):
            return text[s:stop]
    return ""


def _client(text: str, company_name: str) -> tuple[str, str]:
    """The client's name and type: the party opposite the user's own company."""
    parties = [(n, r) for n, r in _parties(text) if not _same_company(n, company_name)]
    # The user is the subcontractor on most of these: the client is the contractor, else the owner.
    order = ["general contractor", "contractor", "owner", "developer", "client", "customer", "subcontractor"]
    parties.sort(key=lambda p: order.index(p[1]) if p[1] in order else len(order))
    if not parties:
        return "", ""
    name, role = parties[0]
    lower = (role + " " + name).lower()
    kind = next((t for word, t in ROLE_TYPES if word in lower), "")
    if role in ("owner", "client", "customer") and re.search(r"(?i)\b(county|city of|state of|authority|department|district)\b", name):
        kind = "public"
    return name, kind


def _address(text: str) -> dict[str, str] | None:
    m = _first(r"(?im)^[ \t]*(?:(?:project|job|site|property|work)\s*)?(?:address|location)\s*[:\-]\s*(.+)$", text)
    if m:
        line = m.group(1).strip()[:200]
        tail = text[m.end():m.end() + 120].strip().split("\n")[0].strip()
        for candidate in (line, f"{line}, {tail}" if tail else ""):
            parts = split_address(candidate) if candidate else None
            if parts and parts.get("zip"):
                return parts
    m = _first(r"\b\d{1,6}\s{1,3}[A-Za-z0-9 .'#-]{2,60},\s{0,3}[A-Za-z .'-]{2,40},?\s{1,3}[A-Z]{2}\.?\s{1,3}\d{5}(?:-\d{4})?\b", text, 0)
    return split_address(m.group(0)) if m else None


def _sov(text: str) -> dict[str, Any] | None:
    """A schedule of values under its heading, read with the SOV paste reader."""
    m = _first(r"(?im)^.*schedule of values.*$", text)
    if not m:
        return None
    block = []
    for line in text[m.end():].split("\n")[:80]:
        if block and not line.strip():
            break
        if line.strip():
            block.append(line[:500])  # a schedule's row is never this long; the row reader stays quick
    if not block:
        return None
    parsed = sov.parse_rows("\n".join(block))
    lines = [l for l in parsed.get("lines", []) if not l.get("needs_price")]
    if not lines:
        return None
    total = sum(int(round(float(l["quantity"]) * float(l["rate"]) * 100)) for l in lines)
    return {"lines": lines, "total_cents": total}


def suggest(text: str, company_name: str = "") -> dict[str, Any]:
    """What the contract says, as the forms' fields: {fields, found, sov, notes}."""
    flat = re.sub(r"[ \t]+", " ", text)
    fields: dict[str, Any] = {}

    m = _first(r"(?:contract\s+sum|contract\s+price|contract\s+amount|subcontract\s+(?:sum|amount|price)|total\s+contract(?:\s+amount|\s+price)?)[^$\n]{0,160}?" + _MONEY, flat)
    if m:
        fields["contract_cents"] = _cents(m.group(1))

    m = _first(r"\b(?:retainage|retention|retained)\b[^%\n]{0,120}?(\d{1,2}(?:\.\d+)?)\s*(?:%|percent)", flat)
    if m and float(m.group(1)).is_integer() and 0 <= float(m.group(1)) <= 20:
        fields["retainage_pct"] = int(float(m.group(1)))

    m = _first(r"\b(?:sub)?(?:contract|agreement|purchase\s+order|P\.?O\.?)\s*(?:no\.?|number|#)\s*(?:[:#]\s*)?([A-Za-z0-9][A-Za-z0-9./_-]{1,39})", flat)
    if m and re.search(r"\d", m.group(1)) and not check_field("contract_number", m.group(1).rstrip(".")):
        fields["contract_number"] = m.group(1).rstrip(".")

    m = _first(r"(?im)^[ \t]*(?:project|job)(?:\s+name)?\s*[:\-]\s*(.+)$", text)
    if m:
        name = re.split(r"\s{2,}|\t", m.group(1).strip()[:400])[0].strip(" .,;")
        if name and not split_address(name) and not check_field("name", name):
            fields["name"] = name[:120]

    parts = _address(text)
    if parts:
        fields.update({k: parts[k] for k in ("street", "city", "state", "zip")})

    client, kind = _client(text, company_name)
    if client:
        fields["customer"] = client
        if kind:
            fields["client_type"] = kind

    m = _first(r"(?:commencement|start(?:ing)?|begin(?:ning)?)(?:\s+of\s+(?:the\s+)?work)?(?:\s+date)?[^.\n]{0,60}?(" + _DATE + ")", flat)
    if m and _to_date(m.group(1)):
        fields["started_on"] = _to_date(m.group(1))
    m = _first(r"(?:substantial\s+completion|completion\s+date|complete(?:d)?\s+(?:the\s+work\s+)?(?:by|no later than|on or before))[^.\n]{0,60}?(" + _DATE + ")", flat)
    if m and _to_date(m.group(1)):
        fields["completion_on"] = _to_date(m.group(1))

    m = (_first(r"(?:applications?\s+for\s+payment|pay(?:ment)?\s+app(?:lication)?s?|invoices?|requisitions?)[^.\n]{0,120}?(?:by|before|on or before|no later than|on)\s+the\s+(\d{1,2})(?:st|nd|rd|th)", flat)
         or _first(r"(?:applications?\s+for\s+payment|pay(?:ment)?\s+app(?:lication)?s?|invoices?|requisitions?)[^.\n]{0,120}?(\d{1,2})(?:st|nd|rd|th)\s+(?:day\s+)?of\s+(?:each|the|every)\s+month", flat))
    if m and 1 <= int(m.group(1)) <= 31:
        fields["payapp_due_day"] = int(m.group(1))

    terms, after_paid, unclear = _payment_days(flat)
    if terms and not unclear:
        fields["payment_terms_days"] = terms

    m = _first(r"(?:invoices?|pay(?:ment)?\s+app(?:lication)?s?|billing|accounts\s+payable|a/?p)[^@\n]{0,80}?(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", flat)
    if m:
        fields["ap_email"] = m.group(1)
    m = _first(r"(?:phone|tel(?:ephone)?)\s*(?:[:.]\s*)?(\(?\d{3}\)?[\s.-]*\d{3}[\s.-]*\d{4})", flat)
    if m and normalize_phone(m.group(1)):
        fields["phone"] = normalize_phone(m.group(1))

    schedule = _sov(text)
    notes = []
    if fields.get("completion_on"):
        notes.append(f"Completion date in the contract: {_words_date(fields['completion_on'])}.")
    if after_paid:
        notes.append(f"The contract says you are paid within {after_paid} day{'s' if after_paid != 1 else ''} after your client is paid. "
                     "Payment terms count from the day you send a pay app, so they weren't filled from that.")
    if unclear:
        notes.append(f"The contract counts {unclear} day{'s' if unclear != 1 else ''} from something about your client's money, in words Duracash can't read for sure. "
                     "Payment terms were left blank: read that part, and fill them in if the days count from your pay app.")
    if schedule:
        n = len(schedule["lines"])
        notes.append(f"A schedule of values with {n} line{'s' if n != 1 else ''}, {_dollars(schedule['total_cents'])} in all.")
    # A ZIP from another state in the contract is asked about on the new job form (Nov 27 audit).
    from domain.validate import zip_state_question
    question = zip_state_question(fields.get("zip"), fields.get("state"))
    return {"fields": fields, "found": sorted(fields), "sov": schedule, "notes": notes, **({"after_paid": {"days": after_paid}} if after_paid else {}), **({"warnings": {"zip": question}} if question else {})}


# "within 7 days after the contractor receives payment from the owner": the clock is the client's money
# coming in, not the day the pay app went (Dec 24). A receipt of an invoice or a payment application
# is not that.
_PAID = (r"(?:receipt\s+(?:by\s+(?:the\s+)?\w+\s+)?of\s+(?:such\s+|the\s+|each\s+|progress\s+|corresponding\s+)*payments?(?!\s+(?:app|req))"
         r"|receiv(?:es?|ed|ing)\s+(?:such\s+|the\s+|each\s+|progress\s+|corresponding\s+)*payments?(?!\s+(?:app|req))"
         r"|(?:is|are|was|being|been|gets?)\s+paid(?:\s+by)?|payment\s+(?:to\s+(?:the\s+)?contractor\s+)?(?:by|from)\s+(?:the\s+)?(?:owner|client|customer))")
_CLIENT = r"(?:owner|client|customer)"
# The client named as the one paying: "after Owner pays Contractor", "receipt of the Owner's payment", "payment has
# been received", "receipt of funds from the Owner", "receipt from Owner of payment".
_CLIENT_PAYS = (rf"(?:{_CLIENT}(?:\s+has|\s+have)?\s+(?:pays?|paid|makes?\s+(?:such\s+|the\s+|each\s+)?payments?|made\s+(?:such\s+|the\s+)?payments?)\b|{_CLIENT}['\u2019]?s?['\u2019]?\s+payments?\b(?!\s+(?:app|req))"
                r"|payments?\s+(?:is|are|was|were|has\s+been|have\s+been)\s+(?:actually\s+)?received"
                rf"|receipt\s+of\s+(?:such\s+|the\s+|any\s+)*(?:funds|sums|mon(?:ey|ies))\s+from\s+(?:the\s+)?{_CLIENT}|receipt\s+from\s+(?:the\s+)?{_CLIENT}\s+of\s+(?:such\s+|the\s+)?payments?\b(?!\s+(?:app|req)))")
_PAID_BEFORE = re.compile(r"\b(?:upon|after|following|on|once|when)\b[^.;\n]{0,40}?" + _PAID.replace(r"(?:is|are", r"(?<!sub)(?<!sub-)contractor\s+(?:is|are")
                          + rf"|\b(?:after|once|when)\s+(?:the\s+)?{_CLIENT}\s+(?:has\s+)?(?:pays|paid)\b", re.I)
_PAID_AFTER = re.compile(rf"\s*(?:after|of|from|following)\b[^.;\n]{{0,60}}?(?:{_PAID}|{_CLIENT_PAYS})", re.I)
# Words about the client and money in what the days are counted from, once the papers a bill is made on are
# set aside: not a wording known above, so the days are left for the person to read, never guessed.
_COUNTED_FROM = re.compile(r"\s*(?:after|of|from|following|upon|once|when)\b[^.;\n]{0,160}", re.I)
_BILL_PAPERS = re.compile(r"\b(?:applications?|requests?|requisitions?|invoices?|certificates?)\s+for\s+(?:progress\s+|final\s+)*payments?|\b(?:pay|payment)s?\s+(?:app\w*|req\w*|certificates?)", re.I)
_CLIENT_WORD, _MONEY_WORD = re.compile(rf"\b{_CLIENT}\b", re.I), re.compile(r"\b(?:pays?|paid|paying|payments?|funds?|funding|money|monies|sums?|remit\w*|wires?|checks?|draws?|disburs\w*)\b", re.I)
_DAYS = re.compile(r"\bnet\s*(?P<net>\d{1,3})\b(?:\s+(?:calendar\s+)?days)?|(?:pa(?:y|id)|payment|due)[^.\n]{0,80}?within\s+(?:[a-z-]+\s*\()?(?P<n>\d{1,3})\)?\s+(?:calendar\s+)?days", re.I)


def _payment_days(flat: str) -> tuple[int, int, int]:
    """(days to pay from the bill, days to pay from when the client is paid, days that count from
    something about the client's money we can't read), 0 for one not said."""
    terms = after = unclear = 0
    for m in _DAYS.finditer(flat):
        n = int(m.group("net") or m.group("n"))
        if not 1 <= n <= 365:
            continue
        sentence = flat[max(flat.rfind(".", 0, m.start()), flat.rfind("\n", 0, m.start())) + 1:m.end()]
        if _PAID_AFTER.match(flat, m.end()) or _PAID_BEFORE.search(sentence):
            after = after or n
            continue
        since = _COUNTED_FROM.match(flat, m.end())
        since_words = _BILL_PAPERS.sub(" ", since.group(0)) if since else ""
        if _CLIENT_WORD.search(since_words) and _MONEY_WORD.search(since_words):
            unclear = unclear or n
        else:
            terms = terms or n
    return terms, after, unclear


def _words_date(iso: str) -> str:
    d = datetime.strptime(iso, "%Y-%m-%d")
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def _dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"
