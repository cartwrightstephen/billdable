"""The text a scanner's reader (ocr.py) got from a photo of a diary page, made ready for the reader
of the day (domain/record_words.py).

tidy(text) puts the words back in order: words cut by a hyphen at the end of a line are joined, a
sentence broken over lines runs on, and marks that are only a ruled line or a speck are left out. A
figure is changed only where one reading makes sense ("Ben B hrs" can only be 8), every such change is
listed in "fixes" for the page to show. mark() has all of a page's draft say Check, repaired or not. What could be
two figures ("Ben S hrs": 5 or 8) is left as it was read, and listed as unclear. Pure: nothing is saved, and there is no model behind it.
"""

from __future__ import annotations

import re
from typing import Any

from domain import record_words as rw

__all__ = ["mark", "tidy"]

MAX_READ = 40_000     # characters of the reader's text looked at; the box takes record_words.MAX_WORDS_TEXT
MAX_FIXES = 40

_LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\u00ad": "", "\u00a0": " ", "\u2010": "-", "\u2011": "-"}
# "rough-in" and "clean-up" keep their hyphen when a line ends on it.
_KEEP_HYPHEN = {"in", "out", "up", "off", "on", "down", "over", "through"}
_JOINERS = {"a", "an", "the", "and", "or", "of", "to", "with", "at", "in", "on", "for", "from", "by", "about", "until", "till", "is", "was", "were", "are", "us", "we", "i"} - {"on", "in"}

# Letters a reader takes for figures, where they can be only one: O is 0, l and I are 1, B is 8.
# S (5 or 8), Z (2 or 7), G (6 or 0) and | (1, or a ruled line) can be two, so a figure with one is
# left as it was read and said to be unclear. A letter counts as a figure only beside a real one, or
# alone before hours. Every run is bounded, so a page of junk costs no time.
_AS_FIGURE = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "B": "8"})
_TWO_WAYS = re.compile(r"[SsZzG|]")
_HOURS = r"(?i:hours|hour|hrs|hr)"
_UNIT = r"(?i:hours|hour|hrs|hr|sq\.?\s?ft|sqft|sf|lf|sy|cy|ea|pcs|sheets|bags|boxes|rolls|gallons|gal|feet|ft|yards|yds|tons|percent|%)"
_FRONT = r"(?<![\w.,/:#-])"
_FIGURE = re.compile(rf"{_FRONT}(?=[\w|.,]{{0,12}}\d)([\dOolI|SsBZzG]{{1,12}}(?:[.,][\dOolI|SsBZzG]{{1,12}}){{0,3}})(?=\s?{_UNIT}(?![A-Za-z]))")
_ZEROS = re.compile(rf"{_FRONT}([1-9][\dO]{{0,8}}O)(?![\w.,:/-]{{0,12}}\w)")          # "2O TOILETS": no unit, and still only 20
_MIXED = re.compile(rf"{_FRONT}(\d[\dO]{{0,8}}[lI|SZG][\dOlI|SZG]{{0,8}})(?!\w)")    # "1l toilets": 11, or 1 and a mark
_POINT = re.compile(rf"{_FRONT}(\d{{1,3}}) \. ?(\d{{1,2}})(?=\s?{_UNIT}(?![A-Za-z]))")   # "8 . 5 hrs"
# Hours whose point was lost or read as something else: "85 hrs", "8,5 hrs", "8. 5 hrs".
_NO_POINT = re.compile(rf"{_FRONT}([3-9]5|\d{{1,2}},\d{{1,2}}|\d{{1,2}}\. \d{{1,2}})(?=\s?{_HOURS}(?![A-Za-z]))")
_LONE = re.compile(rf"{_FRONT}([BSZG])(?=\s{_HOURS}(?![A-Za-z]))(?!\s\w+\.?\s*[:=]?\s*\d)")
_CLOCK = re.compile(rf"{_FRONT}(?=[\dOlI]*\d)([\dOlI]{{1,2}}):(?=[\dOlI]*\d)([\dOlI]{{2}})(?!\w)")
# A letter after one of these is a name ("crew B", "phase S", "unit 1B").
_NAMED = re.compile(r"\b(?:crew|crews|team|group|shift|gang|phase|unit|building|bldg|block|area|level|floor|room|suite|apt|lot|zone|section|type|grade|line|model|no|and|or)\.?\s*$", re.I)
_UNITS_READ = (
    (re.compile(r"(?<!\w)(\d[\dOolI.,]{0,11}\s?)(?:°\s?/\s?[o0]|o/o|0/0|%[o0])(?!\w)"), "%"),
    (re.compile(r"(?<!\w)(\d[\dOolI.,]{0,11}\s?)(?i:brs|nrs|hr5|hrz)(?!\w)"), "hrs"),
    (re.compile(r"(?<!\w)(\d[\dOolI.,]{0,11}\s)(?:5F|5f)(?!\w)"), "SF"),
    (re.compile(r"(?<!\w)(\d[\dOolI.,]{0,11}\s)(?:1F|lF|IF)(?!\w)"), "LF"),
)


def _around(text: str, start: int, end: int, new: str, unit: bool = False) -> dict[str, str]:
    """A repair with the word before it and the unit after (unless the unit is in it), so it is found
    again on the page: {"was": "Ben B hrs", "now": "Ben 8 hrs"}."""
    before = re.search(r"[^\s,.;:]+[ \t]+$", text[max(0, start - 40):start])
    after = re.match(r"[ \t]?[A-Za-z%]+", text[end:]) if not unit else None
    lead, tail = before.group(0) if before else "", after.group(0) if after else ""
    return {"was": f"{lead}{text[start:end]}{tail}".strip(), "now": f"{lead}{new}{tail}".strip()}


def _swap(text: str, pattern: re.Pattern[str], new: Any, fixes: list[dict[str, str]], unit: bool = False) -> str:
    out, at = [], 0
    for m in pattern.finditer(text):
        put = new(m)
        if put is None or put == m.group(0) or len(fixes) >= MAX_FIXES:
            continue
        fixes.append(_around(text, m.start(), m.end(), put, unit))
        out += [text[at:m.start()], put]
        at = m.end()
    return "".join(out) + text[at:]


def _repair(text: str) -> tuple[str, list[dict[str, str]]]:
    """The figures and units with one possible reading put right, and each one said. One that could be
    two figures stays as it was read, and is said too, with "was" and "now" the same."""
    fixes: list[dict[str, str]] = []
    unclear: list[dict[str, str]] = []
    named = lambda m: bool(_NAMED.search(m.string[max(0, m.start() - 20):m.start()]))

    def figure(m: re.Match[str]) -> str | None:
        raw = m.group(1)
        if named(m) or raw.isdigit():
            return None
        if _TWO_WAYS.search(raw):
            fix = _around(m.string, m.start(), m.end(), raw)
            if fix not in unclear:
                unclear.append(fix)
            return None
        return raw.translate(_AS_FIGURE)

    def mixed(m: re.Match[str]) -> None:
        fix = _around(m.string, m.start(), m.end(), m.group(1))
        if not named(m) and fix not in unclear:
            unclear.append(fix)

    # The units first, each remembered by the figure before it, so "4OO 5F" is one repair, not two.
    for pattern, unit in _UNITS_READ:
        text = _swap(text, pattern, lambda m, unit=unit: m.group(1).translate(_AS_FIGURE) + (unit.upper() if m.group(0).isupper() else unit), fixes, unit=True)
    for pattern, put in ((_POINT, lambda m: f"{m.group(1)}.{m.group(2)}"), (_FIGURE, figure), (_LONE, figure), (_ZEROS, figure), (_CLOCK, lambda m: m.group(0).translate(_AS_FIGURE)), (_MIXED, mixed), (_NO_POINT, mixed)):
        text = _swap(text, pattern, put, fixes)
    return text, (fixes + unclear)[:MAX_FIXES]


def _lines(text: str) -> list[str]:
    """The page's lines without what is only a rule, a margin or a speck; one blank line between parts."""
    out: list[str] = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        line = re.sub(r"^(?:[|_~=*•·«»¢©®°><\\]+\s)+|(?:\s[|_~=•·«»¢©®°><\\]+)+$", "", line).strip()
        if not re.search(r"[A-Za-z0-9]", line) or re.fullmatch(r"[A-Za-z]|[Il1|]{2,}", line):
            line = ""
        if line or (out and out[-1]):
            out.append(line)
    while out and not out[-1]:
        out.pop()
    return out


def _run_on(lines: list[str]) -> str:
    """The lines as sentences: a word cut by a hyphen joined, and a line that carries on joined to the
    one before it. A list (short lines) stays a list."""
    full = max((len(x) for x in lines), default=0)
    out = ""
    for n, line in enumerate(lines):
        before = lines[n - 1] if n else ""
        if not before or not line:
            out += ("\n" if n else "") + line
            continue
        cut = re.search(r"([A-Za-z]{2,})-$", out[-40:])
        head = re.match(r"[a-z]+", line)
        if cut and head:
            keep = head.group(0) in _KEEP_HYPHEN
            out = (out if keep else out[:-1]) + line
            continue
        last = re.search(r"([A-Za-z]+),?$", before)
        wide = full >= 30 and len(before) >= full * 0.7
        ended = before[-1] in ".!?:;"
        carries = not ended and ((last and last.group(1).lower() in _JOINERS) or (before[-1] == "," and wide)
                                 or (wide and (line[0].islower() or (line[0].isdigit() and not re.search(r"(?:\d|%|\b" + _UNIT + r")$", before)))))
        out += (" " if carries else "\n") + line
    return out


_KNOWN = (rw.STOP | rw.WORK_VERBS | rw.SOFT_VERBS | rw.GENERIC | rw.CLIENTS | rw.SAID_VERBS | rw.TRADES | rw.TRADESMEN | rw.PEOPLE_WORDS | rw.PASSED | rw.INSPECTED
          | rw.ARRIVED | rw.HOURS_UNITS | rw._COMMON | rw.NOT_DONE | set(rw.UNITS) | set(rw.SYNONYM) | set(rw.PLACE) | set(rw.MONTHS) | set(rw.WEEKDAYS)
          | set(rw.STRONG_WEATHER) | set(rw.WEAK_WEATHER) | set(rw.ONES) | set(rw.LABELS))


def _poor(text: str) -> bool:
    """Too little of it is words the reader knows (joined-up handwriting reads as letters at random):
    then a person looks at the words before they fill anything in."""
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", text)]
    if len(words) < 5:
        return not any(len(w) >= 3 for w in words)
    known = sum(1 for w in words if w in _KNOWN and len(w) > 1)
    return known / len(words) < 0.2


def tidy(text: str) -> dict[str, Any]:
    """{text, fixes: [{was, now}] (the same twice: a figure that couldn't be made out), cut (more than the box takes was read), poor (hardly any of it is words)}."""
    text = str(text or "")
    more = len(text) > MAX_READ
    text = text[:MAX_READ].replace("\r", "")
    for was, now in _LIGATURES.items():
        text = text.replace(was, now)
    out, fixes = _repair(_run_on(_lines(text)))
    cut = more or len(out) > rw.MAX_WORDS_TEXT
    out = out[:rw.MAX_WORDS_TEXT].strip()
    return {"text": out, "fixes": fixes, "cut": cut, "poor": bool(out) and _poor(out)}


_flat = lambda s: " ".join(str(s or "").split()).lower()


def mark(draft: dict[str, Any], text: str, fixes: Any, page: bool = False) -> dict[str, Any]:
    """A draft read off a photo of a page (page), or whose figures were repaired: every value in it says Check, since a digit
    can be misread and look right. One a repair is in says what the page read; a repair the person has typed over no longer counts."""
    said = _flat(text)
    there = [f for f in (fixes if isinstance(fixes, list) else [])[:MAX_FIXES] if isinstance(f, dict) and isinstance(f.get("was"), str)
             and isinstance(f.get("now"), str) and 0 < len(f["now"]) <= 120 and len(f["was"]) <= 120 and _flat(f["now"]) in said]
    if not there and not page:
        return draft
    always = "A figure on this page was hard to read" if there else "Read off a photo: check it against your page"
    figure = lambda f: _flat(re.sub(r"^\S+\s(?=\S*\d)", "", f["now"]))
    for value in draft.values():
        for row in value if isinstance(value, list) else [value]:
            if not isinstance(row, dict) or "confidence" not in row:
                continue
            came = _flat(row.get("from"))
            hits = [f for f in there if _flat(f["now"]) in came or re.search(rf"(?<![\w.,]){re.escape(figure(f))}(?!\w)", came)]
            why = "; ".join(f"The page read “{f['was']}”" for f in hits[:3]) or row.get("why") or always
            if hits and row.get("why") and row["why"] not in why:
                why += f"; {row['why']}"
            row["confidence"], row["why"] = rw.CHECK, why
            for c in row.get("candidates") or []:   # a line picked for the figure is to be checked too
                if isinstance(c, dict) and "line_id" in c:
                    c["why"] = "; ".join(w for w in (c.get("why"), why) if w)
    return draft
