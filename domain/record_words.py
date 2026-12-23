"""Reads what someone said or wrote about a day on site into a draft of the New job record form.

read_day(text, context) is a pure function: plain text and what the job already knows go in, a
draft comes out. Nothing is saved, nothing leaves the server, and there is no model behind it, only
the rules and word lists below. The text can be dictated, typed, or read off a photo of a diary:
nothing here depends on which. context_for(state, job, members, me_id, today) builds the context
from a company's state.

What the draft holds is listed on read_day. Every value carries "from" (the words it came from, as
written) and "confidence": "sure", or "check" with "why" when a person has to look. What isn't
understood goes into the diary notes as it was said, so no words are dropped. An ambiguous match
never comes back sure: it carries its candidates.

How it reads: the text is cut into sentences, and each sentence into clauses at the words that
start a new thought ("installed", "Ben 6 hours", "the owner asked"), since dictation has no
punctuation. Each clause is then one kind of thing: a conversation, an inspection, weather, a
delivery, materials, change order work, a punchlist item, photos, or work done.
"""

from __future__ import annotations

import bisect
import difflib
import functools
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Iterable, Optional

__all__ = ["MAX_WORDS_TEXT", "context_for", "read_day"]

MAX_WORDS_TEXT = 5_000   # characters, the Diary's own limit
SURE, CHECK = "sure", "check"

# ---------- word lists ----------

_words = lambda s: frozenset(s.split())

STOP = _words("""a an the and or but so of to in on at for from with by as it its it's was were is are be been being this that these
    those there here i we he she they them him her us me my our his their you your then also plus just some any all both each about around
    approximately roughly maybe like um uh well okay ok yeah yes today did do does done had has have got get went came out up down off over
    back still again more another very really pretty now after before until till when while too total worked working work day job site
    everything everyone everybody nothing new same""")
MONTHS = {m: n for n, names in enumerate((("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
          ("july", "jul"), ("august", "aug"), ("september", "sept", "sep"), ("october", "oct"), ("november", "nov"), ("december", "dec")), 1) for m in names}
WEEKDAYS = {d: n for n, names in enumerate((("monday", "mon"), ("tuesday", "tues", "tue"), ("wednesday", "wed"), ("thursday", "thurs", "thur"),
            ("friday", "fri"), ("saturday",), ("sunday",))) for d in names}
ONES = {w: n for n, w in enumerate("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
    seventeen eighteen nineteen""".split())}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_PARTS = (("and a half", "0.5"), ("and half", "0.5"), ("and a quarter", "0.25"), ("and one quarter", "0.25"), ("and three quarter", "0.75"), ("and three quarters", "0.75"))
_PARTS = tuple((words.split(), Decimal(part)) for words, part in _PARTS)
# Shares said in words, as a percent.
SHARES = {("three", "quarters"): 75, ("three", "quarter"): 75, ("a", "quarter"): 25, ("one", "quarter"): 25, ("a", "third"): 33, ("one", "third"): 33, ("two", "thirds"): 67}
ORDINALS = {w: n for n, w in enumerate("""first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth
    fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth""".split(), 1)}
ORDINALS.update({"thirtieth": 30})

# What a schedule line or a sentence can count in -> one name for it.
UNITS = {"sf": "SF", "sqft": "SF", "sqf": "SF", "sfs": "SF", "lf": "LF", "lft": "LF", "ft²": "SF", "ft": "FT", "feet": "FT", "foot": "FT", "sy": "SY", "sqyd": "SY",
         "cy": "CY", "cuyd": "CY", "yards": "YD", "yard": "YD", "yds": "YD", "yd": "YD", "ea": "EA", "each": "EA", "pc": "EA", "pcs": "EA",
         "piece": "EA", "pieces": "EA", "unit": "EA", "units": "EA", "sheet": "SHEET", "sheets": "SHEET", "sht": "SHEET", "box": "BOX", "boxes": "BOX",
         "bag": "BAG", "bags": "BAG", "roll": "ROLL", "rolls": "ROLL", "gallon": "GAL", "gallons": "GAL", "gal": "GAL", "ton": "TON", "tons": "TON",
         "square": "SQ", "squares": "SQ", "sq": "SQ", "bundle": "BUNDLE", "bundles": "BUNDLE", "hr": "HR", "hrs": "HR", "hour": "HR", "hours": "HR",
         "pallet": "PALLET", "pallets": "PALLET", "inch": "IN", "inches": "IN", "stick": "STICK", "sticks": "STICK", "load": "LOAD", "loads": "LOAD",
         "truckload": "LOAD", "set": "SET", "sets": "SET", "ls": "LS", "days": "DAY", "weeks": "WEEK", "minutes": "MIN", "dollars": "USD", "bucks": "USD"}
UNIT_WORDS = {"SF": "square feet", "LF": "linear feet", "FT": "feet", "SY": "square yards", "CY": "cubic yards", "YD": "yards", "SHEET": "sheets",
              "BOX": "boxes", "BAG": "bags", "ROLL": "rolls", "GAL": "gallons", "TON": "tons", "SQ": "squares", "BUNDLE": "bundles", "PALLET": "pallets",
              "STICK": "sticks", "LOAD": "loads", "SET": "sets", "HR": "hours"}
# A unit said loosely that a line's unit may mean.
LOOSE_UNITS = {("FT", "LF"): True, ("FT", "SF"): False, ("YD", "CY"): True, ("YD", "SY"): False, ("SQ", "SF"): False}   # True: sure

# Different words for one thing on a schedule. The first is the name the rest are read as.
_SYNONYMS = """toilet commode wc | sink lavatory lav basin | outlet receptacle recep recept plug | drywall sheetrock gypsum gyp gwb wallboard drywalled
 | tile tiling tiled | floor flooring lvp hardwood | paint painting painted primed primer | demolition demo demoed demolished demolishing gutted
 | frame framing framed stud | wire wiring wired cable romex conductor | conduit emt | panel panelboard loadcenter | trim baseboard casing molding moulding
 | door | window | cabinet cabinetry casework | countertop counter | insulation insulated insulate batt | concrete slab | roof roofing roofed shingle
 | tub bathtub | shower | faucet | light lighting downlight luminaire can | switch | duct ductwork | diffuser register grille | pipe piping piped
 | roughin roughed | vanity | mirror | fan | heater hwh | siding | gutter | deck decking | stair | rail railing handrail | fence fencing
 | plumbing plumbed | electric electrical | fixture | feeder | breaker | footing | foundation | excavation excavated excavate dug digging | grading graded
 | backfill backfilled | grout grouted grouting | caulk caulking caulked | ceiling | wall | cleanup cleaning cleaned | thermostat | condenser | furnace
 | sprinkler | hardware | appliance | stucco | brick masonry block | mud mudded mudding tape taped taping"""
SYNONYM = {w: group.split()[0] for group in _SYNONYMS.split("|") for w in group.split()}
_PLACE_GROUPS = """bathroom bath restroom washroom | kitchen | bedroom | basement cellar | hall hallway corridor | garage | attic | living | dining | laundry
 | office | upstairs | downstairs | lobby | master primary | powder | guest | exterior outside outdoor | interior inside | closet | porch | patio
 | north | south | east | west | front | rear"""
PLACE = {w: group.split()[0] for group in _PLACE_GROUPS.split("|") for w in group.split()}
# On a schedule line these say what is done to the thing, not what the thing is.
GENERIC = _words("""install installation installed furnish supply provide finish finishes labor material materials misc miscellaneous complete allowance
    set hang hung replace replacement repair new existing include including per plan plans spec owner standard base contract amount item system
    work scope phase general house area room old big small large little entire whole rest last final final. first second third main""")

# Past-tense words for work: they start a clause on their own in run-on speech.
WORK_VERBS = _words("""installed hung laid ran pulled framed painted primed tiled finished completed demoed demolished demo'd poured mounted wired placed
    roughed connected hooked patched sanded taped mudded insulated roofed sided excavated dug backfilled graded grouted caulked sealed replaced removed
    tore built cleaned cleared swept fixed repaired moved relocated started continued wrapped trimmed drywalled plumbed soldered glued bolted anchored
    leveled measured prepped tested energized loaded unloaded hauled assembled fastened nailed screwed welded cored drilled trenched compacted formed
    stripped insulating installing hanging framing painting tiling pulling running laying setting wiring plumbing pouring demoing finishing sanding
    taping mudding grouting caulking roofing working knocked put worked got did set cut ripped sheeted sheathed corrected adjusted stocked staged
    set-up punched terminated landed bent strapped flashed""")
# Too ordinary to start a clause without a subject or an object right after.
SOFT_VERBS = _words("""set cut put got did ran put moved started working worked framing painting tiling wiring plumbing roofing finishing insulating laying
    installing hanging pulling running setting pouring demoing sanding taping mudding grouting caulking placed loaded cleared bent formed""")
DONE_VERBS = _words("finished completed complete done finished")
NO_COUNT_VERBS = _words("""removed tore demoed demolished cleared cleaned swept hauled moved relocated unloaded loaded fixed repaired measured prepped
    patched started stocked staged tested corrected adjusted ripped""")
SUBJECTS = _words("i we he she they")
CLIENTS = _words("""owner owners client clients homeowner homeowners gc super superintendent architect landlord tenant customer pm designer engineer""")
SAID_VERBS = _words("""asked said says wants wanted told called mentioned approved okayed ok'd confirmed agreed decided requested texted emailed
    complained likes liked needs signed asks tells changed picked chose came stopped walked promised will is was would does doesn't didn't hasn't has""")
TALK_VERBS = _words("talked spoke met called texted emailed told asked walked")
ARRIVED = _words("delivered arrived")
BROUGHT = _words("received delivered")
NOT_DONE = _words("""not never no waiting tomorrow will won't can't couldn't didn't hasn't haven't wasn't weren't isn't aren't cannot need needs should
    supposed scheduled gonna late delayed backordered without unable missing wrong pending expecting plan planning don't doesn't cant couldnt didnt
    hasnt havent wasnt wont dont ready requested waited booked coming due ordered""")
NOT_DONE_PAIRS = (("going", "to"), ("have", "to"), ("has", "to"), ("still", "have"), ("next", "week"), ("left", "to"), ("want", "to"), ("wants", "to"), ("trying", "to"))
HOURS_UNITS = _words("hours hour hrs hr h horas hora")

# ----- words that put a figure in doubt -----
# Bought, moved, counted or lost isn't put in place: with one of these over it, a figure is no quantity of work.
NOT_PLACED = _words("""paid pay pays paying ordered order quoted quote billed bill invoiced invoice priced bid sold sell returned bought owes owed deposit discount
    carried stored unboxed short broke broken dropped lost stolen capped sent shipped counted upfront refund refunded wants asked approved charged charge""")
# These do one part of the job on a thing, or the job over again: "primed 400 sf" isn't 400 sf painted. Sure only on a line that says the word.
PART_VERBS = _words("""painted primed stained sanded taped mudded formed framed cut cored drilled prepped wrapped caulked grouted insulated tiled roughed replaced reset
    stripped sealed textured patched repaired fixed trenched dug excavated graded backfilled roofed sided cleaned tested energized landed terminated leveled""")
AGAIN_OR_BAD = _words("""cracked broke broken leak leaks leaked leaking wrong bad damaged chipped scratched defective rejected missing except besides minus less
    crooked short not redo redone remove removed failed backordered instead wasn't weren't isn't aren't didn't doesn't""")
SO_FAR = (("so", "far"), ("to", "date"), ("last", "week"), ("this", "week"), ("all", "week"), ("in", "total"), ("that", "makes"), ("last", "month"), ("this", "month"), ("since", "monday"),
          ("brings", "us"), ("total", "now"), ("not", "sure"), ("out", "of"), ("or", "so"), ("less", "than"), ("more", "than"))
UNSURE = _words("maybe probably possibly think guess guessing believe figure ? something over under nearly almost least most says said told claims claimed according per helped helping watched")
ABOUT = _words("about around approximately approx roughly like ish circa")   # right before a number, or after it: "about 400", "60ish"
CORRECTING = (("no", "wait"), ("wait", "no"), ("i", "mean"), ("i", "meant"), ("scratch", "that"), ("strike", "that"), ("make", "that"), ("make", "it"), ("or", "rather"),
              ("sorry",), ("correction",), ("actually",), ("wait",), ("nope",), ("no",))
# After a person's hours: time that wasn't worked on the job, and time that is told apart from the rest.
NOT_WORKED = _words("late away early behind ahead ago pto vacation sick holiday off")
TOLD_APART = _words("reg regular straight ot overtime double doubletime minus less plus except unpaid travel lunch")
CHANGED_IT = _words("instead them those they replace replaced swap swapped different change changed")   # what a client says of work just named
OLD_OR_OUT = _words("old existing back temp temporary spare")   # "pulled 400 feet of old wire"
KIN = _words("brother son daughter wife husband cousin nephew uncle dad father buddy friend partner")
AHEAD = _words("tomorrow tomorrow's forecast supposed scheduled calling might chance if hopefully forgot")   # not yet, or not known
# A number after one of these is a name or a place: "room 204", "at 7", "step 3".
NUMBERS_A_THING = _words("""line item number # $ until till at by before after room rooms unit units suite apt apartment floor lot phase building bldg code ext phone page
    level gauge type grade step stage no line step from to through psi address section zone area order co""")
MEASURES = _words("psi inch inches in amp amps gauge volt volts degrees am pm \" ' ” ″ ’ x by ga awg coats coat stories story lbs pounds")

STRONG_WEATHER = {"rain": "Rain", "rained": "Rain", "raining": "Rain", "rainy": "Rain", "drizzle": "Rain", "drizzled": "Rain", "drizzling": "Rain",
                  "thunderstorm": "Rain", "thunderstorms": "Rain", "storming": "Rain", "stormed": "Rain", "stormy": "Rain", "sleet": "Snow", "sleeting": "Snow",
                  "snow": "Snow", "snowed": "Snow", "snowing": "Snow", "snowy": "Snow", "flurries": "Snow", "windy": "Wind", "gusty": "Wind", "gusts": "Wind",
                  "sunny": "Clear", "cloudy": "Cloudy", "overcast": "Cloudy", "foggy": "Cloudy", "humid": "Heat", "scorching": "Heat"}
WEAK_WEATHER = {"clear": "Clear", "sun": "Clear", "dry": "Clear", "nice": "Clear", "beautiful": "Clear", "wind": "Wind", "winds": "Wind", "hot": "Heat",
                "heat": "Heat", "warm": "Clear", "cold": "Cold", "freezing": "Cold", "frost": "Cold", "chilly": "Cold", "frigid": "Cold", "icy": "Cold",
                "clouds": "Cloudy", "fog": "Cloudy", "poured": "Rain", "pouring": "Rain", "storm": "Rain", "storms": "Rain", "wet": "Rain", "muggy": "Heat"}
NOT_WEATHER_NEXT = _words("""gutter gutters head heads screen screens barrier drain drains door doors window windows pipe pipes guard guards clip clips water
    line lines mop side tap coat glass anodized jacket leader leaders collar shower valve bus leg wire work pump trace pumps weather-resistant stop stops
    out concrete footings footing slab air up the date dates blower plow plows shovel gear suit suits coats boots boot fence delay's tarp tarps barrel barrels
    joint joints saw patch mix welder hoist chime load loads rating""")
WEATHER_ORDER = ("Rain", "Snow", "Wind", "Heat", "Cold", "Cloudy", "Clear")   # with several named, the one that mattered most to the work
WEATHER_FILL = _words("""weather it it's was is the a an and or but with day morning afternoon evening night noon midnight lunch all most of some for till
    until around about in out outside bit light heavy hard really very pretty little mostly partly on off then again stopped started starting by after
    before am pm hours hour today this kind so too sky skies degrees temperature high low temps then turned got at from to later early half first
    warmed cooled dried up down few minutes couple bad steady steadily o'clock whole time minute scattered shower showers""")

INSPECTED = _words("inspection inspections inspector inspectors inspected")
TRADES = _words("""electrical electric plumbing mechanical framing building footing footings foundation slab underground rough rough-in roughin in gas fire hvac
    insulation drywall roof roofing final city county state temporary power service meter elevator health sewer water tpo cover-up above ceiling wall
    rough-ins top-out topout ground low voltage""")
PASSED = _words("passed pass failed fail flunked")
RETAILERS = _words("depot lowe's lowes ferguson supply lumber menards ace graybar rexel grainger floor decor")
DETERMINERS = _words("the a an some our their his her another more this that those these my all")

# Read as names only when nothing here says otherwise.
_COMMON = _words("""took take takes spent lost waited wait waiting break lunch cleanup clean cleaning extra change order work labor drive travel time overtime
    hour hours guys guy men man people crew helper helpers laborer laborers worker workers someone somebody nobody everybody team sub subs us ours other others
    about another next last week month year minute minutes only least most many much few couple owner said foreman super who what where why how which because
    if than into through during between against under above morning afternoon evening night noon midnight early late yesterday tomorrow today first second
    third left right good bad great nice fine big small long short high low full half quarter total combined altogether apiece additional delivered delivery
    arrived received picked bought used ordered passed failed inspection inspector photos pictures photo picture punch list punchlist phone call called
    asked wants needs truck trailer lift ladder saw tools tool material materials stuff thing things area room house building percent complete started
    stopped finish start end plus minus day days shift rework repair repairs setup demo mobilization supervision site onsite there water power permit
    meeting inspection waited hammer job note notes weather line gas reg ot pto vacation holiday crew: date hrs. foreman's onsite regular double straight""")
NICKNAMES = {"steve": "stephen steven", "ben": "benjamin bennett", "mike": "michael", "bob": "robert", "rob": "robert", "bobby": "robert", "bill": "william",
             "will": "william", "billy": "william", "jim": "james", "jimmy": "james", "joe": "joseph", "tom": "thomas", "tommy": "thomas", "dave": "david",
             "dan": "daniel", "danny": "daniel", "matt": "matthew", "chris": "christopher christian christina", "tony": "anthony", "nick": "nicholas",
             "jack": "john jackson", "alex": "alexander alejandro", "andy": "andrew", "ed": "edward", "eddie": "edward", "greg": "gregory", "jeff": "jeffrey",
             "ken": "kenneth", "kenny": "kenneth", "larry": "lawrence", "rick": "richard", "rich": "richard", "ron": "ronald", "sam": "samuel samantha",
             "tim": "timothy", "charlie": "charles", "chuck": "charles", "pat": "patrick patricia", "ray": "raymond", "zach": "zachary", "zack": "zachary",
             "liz": "elizabeth", "beth": "elizabeth", "kate": "katherine kathryn", "sue": "susan", "jen": "jennifer", "manny": "manuel", "frank": "francisco francis",
             "pete": "peter", "phil": "philip phillip", "don": "donald", "doug": "douglas", "josh": "joshua", "jon": "jonathan", "fred": "frederick"}
PEOPLE_WORDS = _words("guys guy men man people helpers helper laborers laborer workers worker carpenters electricians plumbers painters techs apprentices hands of")
TRADESMEN = _words("""plumber electrician carpenter painter helper laborer apprentice foreman roofer tiler mason welder operator framer drywaller driver
    journeyman tech installer temp""")

# Words that can follow a figure in its own clause and leave it as it was: where, when, what of, and more work.
FITS_AFTER = (STOP | set(PLACE) | set(SYNONYM) | GENERIC | WORK_VERBS | set(UNITS) | set(ONES) | set(TENS) | set(ORDINALS) | set(WEEKDAYS) | set(MONTHS) | DONE_VERBS | TRADES | CLIENTS | set(STRONG_WEATHER) | set(WEAK_WEATHER)
              | _words("""percent pct co order change extra owner's client's noon midnight lunch morning afternoon evening am pm am. pm. o'clock story upper lower level levels left right side sides wall
                       floors rooms unit units suite apt lot phase building bldg bay wing stairwell upstairs downstairs roof ceiling ceilings walls bedrooms bathrooms bathroom's good ok fine yesterday
                       starting early hour half quarter dozen hundred thousand couple""")
              ) - _words("have had has too off still back like more another same") - (NOT_PLACED - {"order"}) - AGAIN_OR_BAD - UNSURE - NOT_DONE

# Headings on a written diary page.
LABELS = {"date": "", "crew": "", "labor": "", "weather": "", "work": "", "notes": "", "note": "", "job": "", "hours": "", "diary": "", "inspection": "", "inspections": "",
          "material": "materials", "materials": "materials", "delivery": "deliveries", "deliveries": "deliveries", "delivered": "deliveries", "punchlist": "punch"}

_VULGAR = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}
_LETTER = rf"(?:(?![{''.join(_VULGAR)}])[^\W\d_])"   # any alphabet's: José, Peña
_TOKEN = re.compile(rf"{_LETTER}+(?:['’&]{_LETTER}+)*(?:-{_LETTER}+)*|[0-9]+(?:[.,:/][0-9]+)*|\S")
_ABBREV = _words("mr mrs ms dr st ave rd blvd no approx hrs hr ft sq lf sf ea in yds pcs jan feb mar apr jun jul aug sep sept oct nov dec mon tue tues wed thu thur thurs fri inc co")


def _plain_letters(text: str) -> str:
    """José as Jose: a phone's keyboard, a company's list and a page don't agree on accents."""
    return text if text.isascii() else "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)) or text


class _Tok:
    __slots__ = ("raw", "low", "start", "end", "quoted", "fixed")

    def __init__(self, raw: str, start: int, end: int = 0, fixed: str = ""):
        self.start, self.end = start, end or start + len(raw)
        self.quoted = self.end   # where it ends when quoted: after the words that corrected it, if any did
        self.raw = _VULGAR.get(raw, raw)
        self.low = _plain_letters(self.raw).lower().replace("’", "'")
        self.fixed = fixed   # a number the person corrected as they spoke: why it is to be checked

    @property
    def word(self) -> bool:
        return self.raw[0].isalpha()

    @property
    def digit(self) -> bool:
        return self.raw[0] in "0123456789"   # not isdigit(): "²" and "①" are digits to it, and no number


def _tokens(text: str) -> list[_Tok]:
    return [_Tok(m.group(0), m.start()) for m in _TOKEN.finditer(text)]


@functools.lru_cache(maxsize=4096)
def _stem(word: str) -> str:
    """The word as schedules and speech are compared: lower case, one of its thing's names, singular."""
    w = _plain_letters(word).lower().replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    w = w.replace("-", "")
    if w in PLACE:
        return PLACE[w]
    if w in SYNONYM:
        return SYNONYM[w]
    if len(w) > 3 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith(("ches", "shes", "sses", "xes")):
        w = w[:-2]
    elif (len(w) > 3 or w[:-1] in SYNONYM) and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return PLACE.get(w) or SYNONYM.get(w, w)


# Two words that are one thing, joined before the stems are compared.
_PAIRS = (("water closet", "toilet"), ("rough in", "roughin"), ("rough-in", "roughin"), ("hot water heater", "heater"), ("water heater", "heater"),
          ("light fixture", "light"), ("recessed can", "light"), ("load center", "panel"), ("tear out", "demolition"), ("tear-out", "demolition"),
          ("wall board", "drywall"), ("sheet rock", "drywall"), ("counter top", "countertop"), ("bath room", "bathroom"), ("base board", "trim"))


_PAIR_STEM = {pair: SYNONYM.get(one, one) for pair, one in _PAIRS if " " in pair}


def _joined_pairs(text: str) -> str:
    low = re.sub(r"\s+", " ", text.lower().replace("’", "'"))
    for pair, one in _PAIRS:
        low = re.sub(rf"\b{re.escape(pair)}(e?s)?\b", one, low)
    return low


def _stems(text: str) -> list[str]:
    return [_stem(t.raw) for t in _tokens(_joined_pairs(text)) if t.word]


# ---------- numbers ----------

def _digits(raw: str) -> Optional[Decimal]:
    if len(raw) > 12:
        return None
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?|\d+(\.\d+)?", raw):
        return Decimal(raw.replace(",", ""))
    hit = re.fullmatch(r"(\d+)/(\d+)", raw)
    if hit and 0 < int(hit.group(1)) < int(hit.group(2)) <= 64:
        return Decimal(hit.group(1)) / Decimal(hit.group(2))
    return None


def _number(toks: list[_Tok], i: int, end: int) -> Optional[tuple[Decimal, int, bool]]:
    """The number at token i: (value, the token after it, whether it is exact). "a couple" isn't."""
    if i >= end:
        return None
    t = toks[i]
    if t.digit:
        value = _digits(t.raw)
        if value is None or i > 1 and toks[i - 1].low in ("x", "by") and toks[i - 2].digit:
            return None
        # 2x4, 5/8": a size, not a count.
        nxt = toks[i + 1] if i + 1 < end else None
        if nxt and nxt.start == t.end and (nxt.raw in "\"”″" or re.match(r"x\b|x$", nxt.low)):
            return None
        if nxt and nxt.low in ("by", "x") and i + 2 < end and toks[i + 2].digit:
            return None
        if nxt and value == int(value) and "/" not in t.raw and nxt.digit and "/" in nxt.raw and _digits(nxt.raw) is not None:
            return value + _digits(nxt.raw), i + 2, True
        part, j = _and_part(toks, i + 1, end)
        return (value + part, j, True) if j else (value, i + 1, True)
    if t.low in ("a", "an") and i + 1 < end:
        nxt = toks[i + 1].low
        if nxt == "couple":
            return Decimal(2), i + (3 if i + 2 < end and toks[i + 2].low == "of" else 2), False
        if nxt == "dozen":
            return Decimal(12), i + 2, True
        if nxt == "hundred":
            return _spoken(toks, i + 1, end)
        return None
    if t.low == "couple":
        return Decimal(2), i + (2 if i + 1 < end and toks[i + 1].low == "of" else 1), False
    if t.low == "half" and i + 1 < end and toks[i + 1].low == "a" and i + 2 < end and toks[i + 2].low == "dozen":
        return Decimal(6), i + 3, True
    return _spoken(toks, i, end)


def _and_part(toks: list[_Tok], i: int, end: int) -> tuple[Decimal, int]:
    """"and a half", "and a quarter", "and three quarters" at token i: (the part, the token after it), else (0, 0)."""
    low = [t.low for t in toks[i:min(end, i + 3)]]
    for words, part in _PARTS:
        if low[:len(words)] == words:
            return part, i + len(words)
    return Decimal(0), 0


def _spoken(toks: list[_Tok], i: int, end: int) -> Optional[tuple[Decimal, int, bool]]:
    """"two", "twenty five", "twenty-five", "four hundred and fifty", "twelve hundred", "a hundred"."""
    total, current, j, seen = 0, 0, i, False
    last = ""
    while j < end:
        w = toks[j].low
        parts = w.split("-")
        if len(parts) == 2 and parts[0] in TENS and parts[1] in ONES:
            if last in ("tens", "ones"):
                break
            current += TENS[parts[0]] + ONES[parts[1]]
            last = "ones"
        elif w in TENS:
            if last in ("tens", "ones"):
                break
            current += TENS[w]
            last = "tens"
        elif w in ONES:
            if last == "ones" or (last == "tens" and not 0 < ONES[w] < 10):
                break
            current += ONES[w]
            last = "ones"
        elif w == "hundred":
            current = (current or 1) * 100
            last = "hundred"
        elif w == "thousand" and (seen or i == j):
            total, current, last = (current or 1) * 1000, 0, "hundred"
        elif w == "and" and last == "hundred" and j + 1 < end and (toks[j + 1].low.split("-")[0] in TENS or toks[j + 1].low in ONES):
            pass
        else:
            break
        seen = True
        j += 1
    if not seen:
        return None
    value = Decimal(total + current)
    part, k = _and_part(toks, j, end)
    return (value + part, k, True) if k else (value, j, True)


def _plain(value: Decimal) -> str:
    """12, 8.5: as it goes in the form's box."""
    text = format(value.quantize(Decimal("0.001")).normalize(), "f")
    return text


def _corrected(toks: list[_Tok]) -> list[_Tok]:
    """"8 hours, no wait, 7": the last figure said takes the place of the first, marked as corrected.
    The words that said so belong to it from then on, so they are quoted with it."""
    i = 1
    while i < len(toks):
        j = i
        while j < len(toks):   # "no wait, make that"
            said = next((c for c in CORRECTING if tuple(t.low for t in toks[j:j + len(c)]) == c), None)
            if not said and not (j > i and toks[j].raw in ",.-–—"):
                break
            j += len(said) if said else 1
        new = _number(toks, j, len(toks)) if j > i else None
        old, k = None, max(0, i - 9)
        while new and k < i:
            got = _number(toks, k, i)
            old, k = ((k, got[1]), got[1]) if got else (old, k + 1)
        if old:
            a, b, stop = old[1], new[1], i
            while stop > a and toks[stop - 1].raw in ",.-–—":
                stop -= 1
            while a < stop and b < len(toks) and _stem(toks[a].raw) == _stem(toks[b].raw):   # the same thing named again
                a, b = a + 1, b + 1
            after = toks[b].low if b < len(toks) else ""
            alone = not after or not (toks[b].word or toks[b].digit) or after in ("and", "then", "also", "today", "we", "i") or after in WORK_VERBS or (after in HOURS_UNITS and old[1] == stop)
            if alone and toks[old[0]].low != toks[j].low:
                why = f"Corrected as it was said: “{toks[old[0]].raw}”, then “{toks[j].raw}”"
                put = [_Tok(t.raw, toks[old[0]].start, toks[old[1] - 1].end, why) for t in toks[j:new[1]]]
                keep = toks[:old[0]] + put + toks[old[1]:stop]
                keep[-1].quoted = toks[b - 1].quoted
                toks = keep + toks[b:]
                i = len(keep)
                continue
        i = max(i + 1, j)
    return toks


# ---------- the context ----------

def context_for(state: dict[str, Any], job: Optional[dict[str, Any]], members: Iterable[dict[str, Any]] = (), me_id: str = "",
                today: str = "") -> dict[str, Any]:
    """What read_day needs, from a company's state. members: the team, as auth.team lists them.
    job is None when none is picked: the schedule and change orders are then left out."""
    import sov
    payers = {p["id"]: p for p in state.get("payers", [])}
    client = lambda j: payers.get(j.get("payer_id")) or {}
    out: dict[str, Any] = {
        "today": today,
        "me": me_id,
        "members": [{"id": u.get("id") or "", "name": u.get("name") or u.get("email") or ""} for u in members],
        "jobs": [{"id": j["id"], "name": j.get("name", ""), "address": j.get("address", ""), "code": j.get("code", ""), "client": client(j).get("name", "")}
                 for j in state.get("jobs", []) if not j.get("closed")],
        "job_id": job["id"] if job else "",
        "clients": [], "lines": [], "change_orders": [],
    }
    if job:
        payer = client(job)
        out["clients"] = [n for n in (payer.get("approver"), payer.get("name")) if n]
        from domain.daily import _field_floor
        for line in sov.lines(job):
            lump = line["unit"].upper() == "LS" and line["qty_milli"] == 1000
            done = _field_floor(job, line) if lump else sov.field_total(line)
            out["lines"].append({"id": line["id"], "item": line.get("item", ""), "description": line["description"], "unit": line["unit"], "lump_sum": lump,
                                 "qty_milli": line["qty_milli"], "done_milli": done, "left_milli": max(0, line["qty_milli"] - done)})
        out["change_orders"] = [{"id": co["id"], "number": str(co.get("number", "")), "title": co.get("title", "")}
                                for co in job.get("change_orders", []) if co.get("status") != "withdrawn"]
    return out


# ---------- reading ----------

class _Clause:
    __slots__ = ("start", "end", "crew")

    def __init__(self, start: int, end: int):
        self.start, self.end = start, end
        self.crew: list[dict[str, Any]] = []


class _Reader:
    def __init__(self, text: str, context: dict[str, Any]):
        self.text = text
        self.toks = _corrected(_tokens(text))
        self.ctx = context
        try:
            self.today = date.fromisoformat(str(context.get("today") or "")[:10])
        except ValueError:
            self.today = date.today()
        self.members = [m for m in context.get("members") or [] if str(m.get("name") or "").strip()]
        self.lines = [dict(line, stems=_stems(line["description"]), heads=_line_heads(line["description"])) for line in context.get("lines") or []]
        self.cos = [dict(co, stems=[s for s in _stems(co.get("title") or "") if s not in STOP and s not in GENERIC and s not in _COMMON]) for co in context.get("change_orders") or []]
        self.names = [(m, _plain_letters(str(m["name"])).lower().split()) for m in self.members]
        self.known = {w for _, parts in self.names for w in parts}
        self._persons: dict[tuple[int, int], Any] = {}
        # A client's own names ("Dana Ellison"), not the words of a company's ("Northline Homes").
        self.client_names = {w for w in _plain_letters(str((context.get("clients") or [""])[0])).lower().split() if len(w) > 2 and w not in _COMMON | GENERIC} - self.known
        self.many_days = False
        self.last_crew: Optional[tuple[list[dict[str, Any]], int]] = None
        self.last_thing: Optional[tuple[int, int]] = None   # what the last % was of
        self.edges: list[tuple[int, int]] = []   # every clause, for what is said right after a figure
        self.dates: list[dict[str, Any]] = []
        self.date_toks: set[int] = set()
        self.out: dict[str, Any] = {"said": text, "day": None, "weather": None, "weather_note": None, "crew": [], "quantities": [], "materials": [],
                                    "deliveries": [], "co_work": [], "conversations": [], "inspections": [], "photos": None, "punch": [], "notes": None, "jobs": []}
        self.notes: list[tuple[int, int]] = []

    # ----- pieces of the text -----

    def words(self, start: int, end: int) -> str:
        """Tokens start..end as written, without the joining words and marks at either edge."""
        while start < end and (self.toks[start].raw in ",.;:-–—•*!?)" or self.toks[start].low in ("and", "then", "also", "but", "so", "plus", "um", "uh")):
            start += 1
        while end > start and (self.toks[end - 1].raw in ",.;:-–—•*!?(" or self.toks[end - 1].low in ("and", "then", "also", "but", "so", "plus", "um", "uh")):
            end -= 1
        return self.text[self.toks[start].start:self.toks[end - 1].quoted] if start < end else ""

    def plain(self, start: int, end: int) -> str:
        """The same words for the word lists: a thing said twice while correcting a figure is there once."""
        return " ".join(t.raw for t in self.toks[start:end])

    def low(self, i: int) -> str:
        return self.toks[i].low if 0 <= i < len(self.toks) else ""

    def stem(self, i: int) -> str:
        """The thing token i names; both words of "water closets" are the toilet."""
        for a, b in ((i, i + 1), (i - 1, i)):
            one = _PAIR_STEM.get(f"{self.low(a)} {self.low(b).rstrip('s')}")
            if one:
                return one
        return _stem(self.low(i))

    def sentences(self) -> list[tuple[int, int]]:
        out, start = [], 0
        for i, t in enumerate(self.toks):
            gap = self.text[self.toks[i - 1].end:t.start] if i else ""
            # A line break ends a thought unless the next line carries on in small letters (a page read
            # from a photo breaks its lines mid-sentence).
            if "\n" in gap and start < i and not (t.raw[0].islower() and gap.count("\n") == 1 and self.toks[i - 1].raw not in ":"):
                out.append((start, i))
                start = i
            stop = t.raw in "!?;•" or (t.raw == "." and not (i and self.low(i - 1) in _ABBREV and i + 1 < len(self.toks) and (not self._capital(i + 1) or self.low(i - 1) in ("mr", "mrs", "ms", "dr"))))
            if stop:
                if start < i:
                    out.append((start, i))
                start = i + 1
        if start < len(self.toks):
            out.append((start, len(self.toks)))
        return out

    def _capital(self, i: int) -> bool:
        return self.toks[i].raw[0].isupper()

    # ----- dates -----

    def find_dates(self) -> None:
        i, n = 0, len(self.toks)
        while i < n:
            hit = self._date_at(i)
            if not hit:
                i += 1
                continue
            day, end, sure, why = hit
            start = i
            if self.low(i - 1) in ("on", "for", "this", "last") and i:
                start = i - 1
            before = self.low(start - 1) if start else ""
            word = self.low(start)
            sentence_start = next((s for s, e in self.sents if s <= i < e), 0)
            ahead = before in ("by", "until", "till", "before", "next", "after", "due", "since", "from", "through", "to") or (word == "for" and start > sentence_start and self.low(i) != "yesterday")
            future = day > self.today
            lead = start <= sentence_start + 1
            around = {t.low for t in self.toks[max(sentence_start, start - 6):start]}
            if not ahead and not future and not {"rain", "date"} <= around and (lead or word in ("today", "yesterday") or not (around & (NOT_DONE | AHEAD | {"goes", "back"}))) and \
                    (lead or not any(self._client_at(k) for k in range(max(sentence_start, start - 12), start))):
                # The day it is all about opens the telling; one named later may only be mentioned.
                # "... on the 30th of November" at the end of the only sentence is said of all of it.
                opens = not self._content(0, start) or self.low(start - 1) == ":" or (len(self.sents) == 1 and self.low(start) == "on" and
                                                                                      self.low(i) not in WEEKDAYS and not self._content(end, len(self.toks)))
                if sure and day != self.today and not opens:
                    sure, why = False, "Is the whole record for this day?"
                elif sure and self.low(i) in WEEKDAYS and end <= i + 2 and not self._told_of(end):
                    sure, why = False, "Read as the last one gone by"
                self.dates.append({"value": day.isoformat(), "from": self.words(start, end), "confidence": SURE if sure else CHECK, **({"why": why} if why else {})})
                self.date_toks.update(range(start, end))
            i = end

    def _told_of(self, end: int) -> bool:
        """After a weekday at token end: what was done then, not what is planned, nor "Sunday crew"."""
        stop = next((e for s, e in self.sents if s <= end < e), len(self.toks))
        if end < len(self.toks) and not self.toks[end].word and not self.toks[end].digit and end + 1 in self.sent_starts | {s for s, _ in self.sents}:   # "Tuesday. Ben 8."
            return True
        nxt = self.toks[end] if end < stop else None
        follows = nxt and (not nxt.word or nxt.low in STOP | WORK_VERBS | SUBJECTS | set(STRONG_WEATHER) | set(ONES) or self._person(end, stop) or self._others(end, stop))
        told = (WORK_VERBS | HOURS_UNITS | SAID_VERBS | set(STRONG_WEATHER) | {"was", "were"}) - {"is", "will", "would"}
        return bool(follows) and not self._put_off(end, min(stop, end + 6)) and not self._has(end, stop, AHEAD) and self._has(end, min(stop, end + 14), told)

    def _date_at(self, i: int) -> Optional[tuple[date, int, bool, str]]:
        toks, today, w = self.toks, self.today, self.toks[i].low
        if w == "today" or (w == "this" and self.low(i + 1) in ("morning", "afternoon")):
            return today, i + (1 if w == "today" else 2), True, ""
        if w == "yesterday":
            if self.low(i - 1) == "before" and self.low(i - 2) == "day":
                return today - timedelta(days=2), i + 1, True, ""
            return today - timedelta(days=1), i + 1 + (self.low(i + 1) in ("morning", "afternoon")), True, ""
        if w == "tomorrow":
            return today + timedelta(days=1), i + 1, True, ""
        if w == "day" and self.low(i + 1) == "before" and self.low(i + 2) == "yesterday":
            return today - timedelta(days=2), i + 3, True, ""
        if w in WEEKDAYS and not (w in ("wed", "sun", "mon", "sat", "fri") and not self._capital(i)):
            back = (today.weekday() - WEEKDAYS[w]) % 7
            j = i + 1 + (self.low(i + 1) == ".")
            k = j + (self.low(j) == ",")
            full = self._date_at(k) if k < len(toks) and (self.low(k) in MONTHS or re.fullmatch(r"\d+/\d+(/\d+)?|\d{4}", toks[k].raw)) else None
            if full:   # Tuesday, November 3
                return full
            if back == 0 and self.low(i - 1) == "last":
                back = 7
            return today - timedelta(days=back), j, True, ""
        if w in MONTHS and i + 1 < len(toks):
            j = i + 1 + (self.low(i + 1) == ".")
            j += self.low(j) == "the"
            day, k = self._day_number(j)
            if day and not (w in ("may", "march", "mar") and not self._capital(i) and self.low(i - 1) not in ("on", "", "of")):
                return self._month_day(MONTHS[w], day, k)
        if w == "the" or self.toks[i].digit or w in ORDINALS or w in TENS:
            j = i + (w == "the")
            day, k = self._day_number(j)
            ordinal = day and not (toks[j].raw.isdigit() and self.low(j + 1) not in ("st", "nd", "rd", "th"))
            if day and self.low(k) in MONTHS or (day and self.low(k) == "of" and self.low(k + 1) in MONTHS):
                k += self.low(k) == "of"
                if ordinal or toks[j].raw.isdigit():
                    return self._month_day(MONTHS[self.low(k)], day, k + 1)
            # "the 30th" alone: the last one gone by. "the 2nd floor", "the second sink" aren't days.
            if ordinal and w == "the" and (toks[j].digit or day >= 10 or self.low(i - 1) == "on") and (k >= len(toks) or not toks[k].word or self.low(k) in STOP | WORK_VERBS or self._starts(k, len(toks))):
                for back in range(0, 62):
                    if (today - timedelta(days=back)).day == day:
                        return today - timedelta(days=back), k, True, ""
        raw = toks[i].raw
        if re.fullmatch(r"\d{4}", raw) and self.low(i + 1) == "-" and self.low(i + 3) == "-" and i + 4 < len(toks):
            return self._made(int(raw), self.toks[i + 2].raw, self.toks[i + 4].raw, i + 5, True)
        hit = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?", raw)
        if hit:
            month, day, year = hit.groups()
            on = self.low(i - 1) in ("on", "date", ":") or self.low(i - 1) in WEEKDAYS
            fraction = int(month) < int(day) and int(day) in (2, 4, 8, 16, 32)
            nxt = self.low(i + 1)
            if year:
                return self._made(int(year) + (2000 if len(year) == 2 else 0), month, day, i + 1, True)
            if on or (i in self.sent_starts and not fraction and nxt not in ("inch", "inches", "in", '"', "”", "of")):
                got = self._month_day(int(month), int(day), i + 1)
                return got and (got[0], got[1], got[2] and on, got[3] or ("" if on else "Read as a date"))
        return None

    def _made(self, year: Any, month: Any, day: Any, end: int, sure: bool, why: str = "") -> Optional[tuple[date, int, bool, str]]:
        try:
            return date(int(year), int(month), int(day)), end, sure, why
        except ValueError:
            return None

    def _month_day(self, month: int, day: int, end: int) -> Optional[tuple[date, int, bool, str]]:
        j = end + (self.low(end) == ",")
        year = self.toks[j].raw if j < len(self.toks) else ""
        if re.fullmatch(r"20\d\d", year):
            return self._made(year, month, day, j + 1, True)
        this = self._made(self.today.year, month, day, end, True)
        if this and this[0] > self.today:
            # Within a month ahead it is a plan; further off, it was last year's.
            if (this[0] - self.today).days <= 45:
                return this
            return self._made(self.today.year - 1, month, day, end, False, "No year said: read as the last one gone by")
        return this

    def _day_number(self, j: int) -> tuple[int, int]:
        """(day of the month at token j, the token after it), or (0, j)."""
        if j >= len(self.toks):
            return 0, j
        raw, w = self.toks[j].raw, self.toks[j].low
        if self.toks[j].digit and raw.isdigit() and 1 <= int(raw) <= 31:
            suffix = self.low(j + 1) in ("st", "nd", "rd", "th") and self.toks[j + 1].start == self.toks[j].end
            return int(raw), j + 1 + suffix
        if w in ORDINALS:
            return ORDINALS[w], j + 1
        parts = w.split("-") if "-" in w else [w, self.low(j + 1)]
        if parts[0] in ("twenty", "thirty") and parts[1] in ORDINALS and ORDINALS[parts[1]] < 10:
            day = TENS[parts[0]] + ORDINALS[parts[1]]
            return (day, j + (1 if "-" in w else 2)) if day <= 31 else (0, j)
        return 0, j

    # ----- people and hours -----

    def _person(self, i: int, end: int) -> Optional[tuple[dict[str, Any], int]]:
        """The person named at token i, and the token after the name."""
        if i >= end or not self.toks[i].word:
            return None
        if (i, end) not in self._persons:
            self._persons[i, end] = self._who(i, end)
        return self._persons[i, end]

    def _who(self, i: int, end: int) -> Optional[tuple[dict[str, Any], int]]:
        w = self.toks[i].low
        if w.endswith("'s") and self.low(i + 1) in ("hours", "time"):   # Luis's hours were 8
            got = self._called(w[:-2], i, i + 1)
            return got and (got[0], i + 2)
        return self._called(w, i, end)

    def _called(self, w: str, i: int, end: int) -> Optional[tuple[dict[str, Any], int]]:
        name_at = lambda n: " ".join(t.low for t in self.toks[i:i + n])
        if w in ("me", "myself", "i"):
            me = next((m for m in self.members if m.get("id") and m["id"] == self.ctx.get("me")), None)
            return ({"name": me["name"], "member_id": me["id"], "sure": True}, i + 1) if me else \
                   ({"name": "", "member_id": "", "sure": False, "why": "Who said this isn't on the team"}, i + 1)
        if w in ("we", "us"):
            me = next((m for m in self.members if m.get("id") and m["id"] == self.ctx.get("me")), None)
            return {"name": me["name"] if me else "", "member_id": me["id"] if me else "", "sure": False, "why": "\"We\": add who else was there"}, i + 1
        for m, parts in self.names:
            for n in range(min(len(parts), 4), 1, -1):
                if i + n <= end and name_at(n) == " ".join(parts[:n]):
                    return {"name": m["name"], "member_id": m["id"], "sure": True}, i + n
        possible = [m for m, parts in self.names if w in (parts[0], parts[-1])]
        near = False
        if not possible and w in NICKNAMES:
            possible = [m for m, parts in self.names if parts[0] in NICKNAMES[w].split()]
        if not possible and len(w) >= 4 and not self._ordinary(w):
            possible = [m for m, parts in self.names if w[0] == parts[0][0] and difflib.SequenceMatcher(None, w, parts[0]).ratio() >= 0.75]
            near = True
        if not possible:
            return None
        j = i + 1
        # A last name after a first name that isn't the member's: someone else with that first name.
        surname = self.toks[j] if j < end else None
        parts = [p for m, p in self.names if m in possible]
        if surname and surname.word and self._capital(j) and surname.start == self.toks[i].end + 1 and not self._ordinary(surname.low) and surname.low not in self.known \
                and self.low(j) not in WEEKDAYS and self.low(j) not in MONTHS:
            close = [m for m, p in zip(possible, parts) if len(p) > 1 and difflib.SequenceMatcher(None, surname.low, p[-1]).ratio() >= 0.75]
            if len(close) == 1:
                return {"name": close[0]["name"], "member_id": close[0]["id"], "sure": False, "why": f"Heard as \"{self.words(i, j + 1)}\""}, j + 1
            if len(possible) == 1 and len(parts[0]) == 1:
                return {"name": possible[0]["name"], "member_id": possible[0]["id"], "sure": False, "why": f"Heard as \"{self.words(i, j + 1)}\""}, j + 1
            return {"name": self.words(i, j + 1), "member_id": "", "sure": False, "why": f"Not the {possible[0]['name']} on your team? Added as an outside worker"}, j + 1
        if len(possible) > 1:
            names = [m["name"] for m in possible]
            return {"name": self.toks[i].raw, "member_id": "", "sure": False, "why": "Which one: " + " or ".join(names) + "?", "candidates": names}, j
        m = possible[0]
        return {"name": m["name"], "member_id": m["id"], "sure": not near, **({"why": f"Heard as \"{self.toks[i].raw}\""} if near else {})}, j

    def _ordinary(self, w: str) -> bool:
        """A word the reader knows as something other than a name."""
        return (w in STOP or w in _COMMON or w in WORK_VERBS or w in SOFT_VERBS or w in CLIENTS or w in SAID_VERBS or w in NOT_DONE or w in UNITS or w in ONES
                or w in TENS or w in SYNONYM or w in PLACE or w in GENERIC or w in STRONG_WEATHER or w in WEAK_WEATHER or w in WEATHER_FILL or w in TRADES
                or w in MONTHS or w in WEEKDAYS or w in ORDINALS or w in INSPECTED or w in PASSED or w in ARRIVED or _stem(w) in SYNONYM or w in TRADESMEN
                or w in PEOPLE_WORDS or w.endswith(("ing", "ed", "tion", "'s")) or any(w in l["stems"] or _stem(w) in l["stems"] for l in self.lines))

    def _people(self, i: int, end: int) -> Optional[tuple[list[dict[str, Any]], int, bool]]:
        """"Ben and Jack", "me", "two guys", "the plumber", "Jose": (people, the token after,
        whether every one needs the word hours after them to be read as crew)."""
        people: list[dict[str, Any]] = []
        needs_hours = False
        j = i
        while j < end and len(people) < 20:
            got = self._person(j, end)
            if got:
                people.append(got[0])
                j = got[1]
            else:
                more = self._others(j, end)
                if not more:
                    break
                people += more[0]
                needs_hours = True
                j = more[1]
            k = j
            while k < end and (self.toks[k].raw in ",&/" or self.low(k) in ("and", "plus")):
                k += 1
            if k < end and (self._person(k, end) or (k > j and self._others(k, end))):
                j = k
                continue
            break
        return (people, j, needs_hours) if people else None

    def _others(self, i: int, end: int) -> Optional[tuple[list[dict[str, Any]], int]]:
        w = self.low(i)
        num = _number(self.toks, i + 2, end) if w in ("crew", "team") and self.low(i + 1) == "of" else _number(self.toks, i, end)
        if num and (w in ("crew", "team") or self.low(num[1]) == "of" and self.low(num[1] + 1) in ("us", "them")) and 0 < num[0] <= 20:
            return [{"name": f"Worker {n}", "member_id": "", "sure": False, "why": "Who was it? No name was said"} for n in range(1, int(num[0]) + 1)], \
                num[1] + (0 if w in ("crew", "team") else 2)
        if num and num[1] < end and self.low(num[1]) in PEOPLE_WORDS and self.low(num[1]) != "of":
            count = int(num[0])
            if 0 < count <= 20:
                j = num[1] + 1
                if self.low(j) == "of" and self.low(j + 1) == "us":
                    j += 2
                return [{"name": f"Worker {n}", "member_id": "", "sure": False, "why": "Who was it? No name was said"} for n in range(1, count + 1)], j
        if w in ("a", "the", "one", "our", "his", "her", "my", "their") and self.low(i + 1) in TRADESMEN | KIN and i + 1 < end:
            return [{"name": self.toks[i + 1].raw.capitalize(), "member_id": "", "sure": False, "why": "No name was said"}], i + 2
        # In small letters an unknown word is a name only where one would start: "tony 8 hours", not "gas line 4 hours".
        opens = self._capital(i) or i in self.sent_starts or (i - 1) in self.date_toks or not self.toks[i - 1].word or \
            self.low(i - 1) in HOURS_UNITS | {"and", "then", "also", "with", "each", "had"} if i < end else False
        if opens and self.toks[i].word and len(w) > 1 and not self._ordinary(w) and i not in self.date_toks:
            j = i + 1
            if j < end and self.toks[j].word and self._capital(i) and self._capital(j) and not self._ordinary(self.low(j)) and not self._person(j, end):
                j += 1
            return [{"name": self.words(i, j) if self._capital(i) else self.words(i, j).capitalize(), "member_id": "", "sure": False,
                     "why": "Not on your team: added as an outside worker"}], j
        return None

    def _hours(self, i: int, end: int) -> Optional[tuple[Decimal, int, bool, bool, str]]:
        """A length of time worked at token i: (hours, the token after, exact, whether "hours" was said, why)."""
        low = [self.low(k) for k in range(i, min(end, i + 5))]
        if low[:3] in (["half", "a", "day"], ["a", "half", "day"]):
            return Decimal(4), i + 3, False, True, "Half a day read as 4 hours"
        if low[:2] == ["half", "day"]:
            return Decimal(4), i + 2, False, True, "Half a day read as 4 hours"
        for phrase in (["a", "full", "day"], ["the", "full", "day"], ["the", "whole", "day"], ["full", "day"], ["all", "day"]):
            if low[:len(phrase)] == phrase:
                return Decimal(8), i + len(phrase), False, True, "A full day read as 8 hours"
        j = i + (low[:1] == ["from"])
        first = self._clock(j, end)
        joint = next((n for n, words in ((1, ("to", "until", "till", "-", "–")), (3, ("and left at", "and quit at", "and finished at")), (2, ("left at",)))
                      if first and " ".join(self.low(first[1] + m) for m in range(n)) in words), 0)
        if first and joint:
            second = self._clock(first[1] + joint, end)
            if second and self.low(second[1]) not in HOURS_UNITS:   # "7-8 hours" is a guess, not a start and a stop
                start, stop = first[0], second[0]
                if stop <= start:
                    stop += 12
                if 0 < stop - start <= 16:
                    return stop - start, second[1], False, True, "From the start and stop times: take off lunch if there was one"
        num = _number(self.toks, i, end)
        if not num:
            return None
        value, j, exact = num
        if self.low(j) in ("-", "–", "to", "or") and _number(self.toks, j + 1, end):
            return None   # "8 or 9 hours"
        said = j < end and self.low(j) in HOURS_UNITS
        if said:
            j += 1 + (self.low(j + 1) == "." and j + 1 < end)
            part, k = _and_part(self.toks, j, end)   # eight hours and a half
            if k:
                value, j = value + part, k
            k = j + (self.low(j) == "and")           # 8 hours 30 minutes
            extra = _number(self.toks, k, end)
            if extra and extra[0] < 60 and extra[1] < end and self.low(extra[1]) in ("minutes", "min", "mins"):
                value, j = value + extra[0] / 60, extra[1] + 1
        if value <= 0 or value > 24:
            return None
        return value, j, exact, said, "" if exact else "Not an exact number"

    def _clock(self, i: int, end: int) -> Optional[tuple[Decimal, int]]:
        if i >= end:
            return None
        raw = self.toks[i].raw
        hit = re.fullmatch(r"(\d{1,2})(?::(\d\d))?", raw)
        if hit:
            hour, minute = int(hit.group(1)), int(hit.group(2) or 0)
        elif self.low(i) in ONES:
            hour, minute = ONES[self.low(i)], 0
            if self.low(i + 1) in ("thirty", "fifteen"):
                minute, i = (30 if self.low(i + 1) == "thirty" else 15), i + 1
        elif self.low(i) == "noon":
            return Decimal(12), i + 1
        else:
            return None
        if not 1 <= hour <= 23 or minute > 59:
            return None
        j = i + 1
        if self.low(j) in ("am", "pm"):
            if self.low(j) == "pm" and hour < 12:
                hour += 12
            j += 1
        return Decimal(hour) + Decimal(minute) / 60, j

    def crew_at(self, i: int, end: int) -> Optional[tuple[list[dict[str, Any]], int]]:
        """Crew rows starting at token i ("Ben and Jack worked 8 each"), and the token after them."""
        same = self._same_hours(i, end)
        if same:
            return same
        # 8 hours for Ben, 8 hrs Stephen
        lead = self._hours(i, end)
        if lead and lead[3] and self.low(i) not in ("from",):
            j = lead[1]
            each = self.low(j) in ("each", "apiece")
            j += each
            j += self.low(j) in ("for", "by", "from")
            named = self._people(j, end)
            if named and not named[2] and (j > lead[1] or self._shut(named[1], end)) and self._hours_after(named[1], end) is None:
                return self._crew_rows(named[0], lead, i, named[1], each), named[1]
        named = self._people(i, end)
        if not named:
            return None
        people, j, needs_hours = named
        verb, each, total, did, k = False, False, False, False, j
        while k < end and k < j + 6:
            w = self.low(k)
            if w in ("worked", "did", "put", "spent", "logged", "had", "got", "in", "for", "about", "around", "on", "site", "here", "there", "was", "were", "is",
                     "each", "both", "all", "a", "total", "just", "only", "also", "started", "at") or w == "," and needs_hours and self.low(i) in ("crew", "team") or self.toks[k].raw in ":-–—(=":
                if self._hours(k, end) and w in ("a", "all"):
                    break
                verb = verb or w in ("worked", "did", "put", "spent", "logged")
                each = each or w in ("each", "both")
                total = total or w == "total"
                k += 1
                continue
            # "Maria painted 4 hours": the work between the name and the time.
            if k == j and w in WORK_VERBS - _words("started finished completed cut moved") and (self._hours(k + 1, end) or (0, 0, 0, False))[3]:
                k += 1
                did = True
            break
        time = self._hours(k, end)
        turns = self._in_turn(people, k, end)
        if turns and not (needs_hours and not turns[2]):
            rows = [r for p, t in zip(people, turns[0]) for r in self._crew_rows([p], t, i, turns[1], False)]
            return rows, turns[1]
        if time and self.low(time[1] + (self.low(time[1]) in ("of", "paid", "personal"))) in NOT_WORKED:
            return None   # "Ben 2 hours late", "Ben 8 hours PTO"
        if time:
            value, after, exact, said, why = time
            if not said and any(self.low(n) in ("at", "on", "in", "started", "site") for n in range(j, k)):
                return None   # "call Ben at 8", "Ben is on 3": a time or a place
            after_hours = self.last_crew and i - self.last_crew[1] <= 2   # "Stephen did 8 hours, Ben did 6"
            if not said and self.low(k - 1) == "did" and self.low(after) not in ("each", "apiece") and not after_hours:
                time = (value, after, False, said, why or f"{_plain(value)} read as hours")
            if after < end and self.low(after) in ("each", "apiece", "both"):
                each, after = True, after + 1
            elif self.low(after) == "a" and self.low(after + 1) == "piece" and after + 1 < end:
                each, after = True, after + 2
            elif after < end and self.low(after) in ("total", "combined", "altogether"):
                total, after = True, after + 1
            if after < end and self.toks[after].raw == ")":
                after += 1
            bare_ok = not needs_hours and not (len(people) > 1 and self._more_hours(after, end)) and (each or self._shut(after, end)) and "." not in self.words(j, k)
            if said or bare_ok:
                if people[0].get("name") == "" and not said:
                    return None
                rows = self._crew_rows(people, time, i, after, each, total)
                if did:
                    rows[0]["did"] = True   # what was done is said too: it belongs in the Diary
                return rows, after
        # "Stephen and Ben were here": who, but not how long.
        if not needs_hours and self.low(j) in ("was", "were", "worked") and " ".join(self.low(n) for n in (j + 1, j + 2)).startswith(("here", "there", "on site", "onsite", "on the", "today")) \
                and people[0].get("why", "").find("We") < 0:
            after = j + 2 + (self.low(j + 1) == "on") + (self.low(j + 1) == "on" and self.low(j + 2) == "the")
            return self._crew_rows(people, (None, after, False, False, "No hours were said"), i, min(after, end), False), min(after, end)
        return None

    def _more_hours(self, i: int, end: int) -> Optional[tuple]:
        """Another length of time right after one, joined by "and" or a comma: "8 and 6"."""
        k = i
        while k < end and (self.toks[k].raw in ",&/" or self.low(k) == "and"):
            k += 1
        return self._hours(k, end) if k > i else None

    def _in_turn(self, people: list[dict[str, Any]], i: int, end: int) -> Optional[tuple[list[tuple], int, bool]]:
        """"me and Ben 8 and 6": as many figures as people, taken in turn, to check: (each one's time, the token after, "hours" said)."""
        times = [self._hours(i, end)] if len(people) > 1 else []
        while times and times[-1] and len(times) < len(people):
            times.append(self._more_hours(times[-1][1], end))
        if not times or not times[-1]:
            return None
        after, said = times[-1][1], times[-1][3]
        after += self.low(after) == "respectively"
        if not said and not self._shut(after, end):
            return None
        return [(t[0], t[1], False, t[3], "Hours taken in the order the names were said") for t in times], after, said

    def _same_hours(self, i: int, end: int) -> Optional[tuple[list[dict[str, Any]], int]]:
        """"jack same", "same for me": the hours of the people named just before."""
        if not self.last_crew:
            return None
        rows, at = self.last_crew
        same = lambda n: self.low(n) in ("same", "ditto") and n < end
        if same(i):
            j = i + 1 + (self.low(i + 1) == "hours")
            j += self.low(j) == "goes"
            named = self._people(j + 1, end) if self.low(j) in ("for", "with") else None
            after = named[1] if named else 0
        else:
            named = self._people(i, end)
            if not named:
                return None
            j = named[1]
            while j < end and self.low(j) in ("the", "also", "was", "were", ",", ":", "-"):
                j += 1
            after = j + 1 + (self.low(j + 1) == "hours") if same(j) else 0
        if not named or not after or not self._shut(after, end):
            return None
        hours = {r["hours"] for r in rows}
        sure = len(hours) == 1 and i - at <= 6 and all(r["confidence"] == SURE for r in rows)
        value = Decimal(rows[-1]["hours"]) if rows[-1]["hours"] else None
        why = "" if sure else "The same as whose? Read as the hours said just before"
        return self._crew_rows(named[0], (value, after, sure, True, why), i, after, False), after

    def _hours_after(self, i: int, end: int) -> Optional[Decimal]:
        """The hours that follow a name, so "8 hours Ben 6 hours" gives Ben his own 6."""
        while i < end and (self.toks[i].raw in ":-(" or self.low(i) in ("worked", "did", "for", "about")):
            i += 1
        got = self._hours(i, end)
        return got[0] if got and (got[3] or self._shut(got[1], end)) else None

    def _shut(self, i: int, end: int) -> bool:
        """Nothing after token i belongs to the number before it: "me 6" but not "Ben did 2 sinks"."""
        if i >= end or not self.toks[i].word and self.toks[i].raw not in "%\"'":
            return True
        if self.toks[i].digit or self.low(i) == "and" and _number(self.toks, i + 1, end):
            return False   # "me and Ben 8 and 6": whose is which isn't said plainly enough
        return self.low(i) in ("and", "then", "also", "on", "today", "yesterday", "but", "we", "i", "it", "plus", "at", "with", "the") or bool(self._person(i, end)) or self._starts(i, end)

    def _crew_rows(self, people: list[dict[str, Any]], time: tuple, start: int, end: int, each: bool, total: bool = False) -> list[dict[str, Any]]:
        value, _, exact, _, why_hours = time
        rows = []
        shared = total and len(people) > 1 and value
        for p in people:
            hours = (value / len(people)).quantize(Decimal("0.01")) if shared else value
            why = [p.get("why", ""), why_hours, f"{_plain(value)} hours in all, split evenly" if shared else ""]
            sure = p["sure"] and exact and not shared and not why_hours
            row = {"name": p["name"], "member_id": p["member_id"], "hours": _plain(hours) if hours else "", "from": self.words(start, end), "confidence": SURE if sure else CHECK, "span": (start, end)}
            why = "; ".join(w for w in why if w)
            if why:
                row["why"] = why
            if p.get("candidates"):
                row["candidates"] = p["candidates"]
            rows.append(row)
        return rows

    # ----- where a new thought starts -----

    def _client_at(self, i: int) -> bool:
        return self.low(i) in CLIENTS or (self.low(i)[-2:] == "'s" and self.low(i)[:-2] in CLIENTS and self.low(i + 1) in ("rep", "wife", "husband", "guy", "assistant", "son", "daughter")) \
            or self.low(i) in ("mr", "mrs", "ms") or self.low(i) in self.client_names

    def _starts(self, i: int, end: int) -> bool:
        """Whether a new thought starts at token i, without looking back."""
        if i >= end:
            return True
        w, nxt = self.low(i), self.low(i + 1)
        j = i + (w in ("the", "our"))
        if self._client_at(j):
            k = j + 1
            while k < min(end, j + 4) and (self.toks[k].raw == "." or self.low(k) in ("rep", "wife", "husband", "guy", "assistant", "son", "daughter") or self.toks[k].word and self._capital(k) and self.low(k) not in SAID_VERBS):
                k += 1
            if self.low(k) in SAID_VERBS or self.low(k) in ("also", "just") and self.low(k + 1) in SAID_VERBS:
                return True
        if w in WORK_VERBS and w not in SOFT_VERBS:
            return True
        if w in SOFT_VERBS and (nxt in DETERMINERS or _number(self.toks, i + 1, end) or nxt in ("up", "in") or _stem(nxt) in SYNONYM.values()):
            return True
        if w in SUBJECTS | {"it", "there's"} or w in ("there",) and nxt in ("was", "were", "is"):
            return nxt in WORK_VERBS | SAID_VERBS | TALK_VERBS | {"was", "were", "rained", "snowed", "used", "took", "bought", "also", "poured", "got", "had", "need", "still", "are", "have", "could", "couldn't"}
        if w in ("rained", "snowed", "drizzled", "sunny", "cloudy", "overcast", "raining", "snowing", "weather"):
            return True
        if w in ("received", "bought", "used", "delivery") or (w == "picked" and nxt == "up") or (w == "took" and nxt in ("some", "photos", "pictures", "a", "progress", "pics")):
            return True
        if w in TALK_VERBS and nxt in ("to", "with", "the"):
            return True
        if w in ("waiting", "still", "need") and nxt in ("on", "for", "waiting", "need", "to", "have"):
            return True
        if w == "the" and nxt in ("weather",):
            return True
        if w in ("change", "punch", "extra") and nxt in ("order", "list", "work"):
            return True
        return False

    def _two_things(self, k: int) -> bool:
        """Token k and the thing after it are billed apart on the schedule, run together in speech:
        "drywall tile", "drywall bathroom tile"."""
        a, b = self.stem(k), self.stem(k + 1)
        if b in PLACE.values():
            b = self.stem(k + 2)
        return a != b and any(a in l["heads"] and b not in l["stems"] for l in self.lines) and any(b in l["heads"] and a not in l["stems"] for l in self.lines)

    def _noun_start(self, i: int, floor: int, places: bool = False) -> int:
        """Where the thing named before token i starts: "the toilet arrived". places: "tile in the
        bathroom is 40 percent" goes back past the place."""
        j = i
        if places:
            k = i - 1
            if k - 2 >= floor and _stem(self.low(k)) in PLACE.values():
                k -= 1
                k -= self.low(k) in ("the", "our")
                if k > floor and self.low(k) in ("in", "on"):
                    j = k
        while j - 1 >= floor and i - j < 6:
            w = self.low(j - 1)
            if not self.toks[j - 1].word and not self.toks[j - 1].digit:
                break
            if w in DETERMINERS or _number(self.toks, j - 1, i) and w not in ("a", "an"):
                j -= 1
                while j - 1 >= floor and _number(self.toks, j - 1, i) and self.low(j - 1) not in ("a", "an"):
                    j -= 1
                break
            if j < i and self._two_things(j - 1):
                break
            if (w in STOP and w not in ("of", "in", "from")) or w in ("percent", "complete") or w in WORK_VERBS or w in HOURS_UNITS or w in SAID_VERBS or w in STRONG_WEATHER:
                break
            j -= 1
        return j

    def clauses(self, start: int, end: int) -> list[_Clause]:
        cuts, crews = {start}, {}
        i = start
        while i < end:
            got = self.crew_at(i, end) if i not in self.date_toks else None
            if got and not self._quoted(i, start):
                cuts.add(i)
                crews[i] = got
                i = got[1]
                self.last_crew = got
                if i < end and self._starts(i, end):
                    cuts.add(i)
                continue
            w = self.low(i)
            if w in PASSED or w in INSPECTED:
                back = i
                while back > max(cuts) and (self.low(back - 1) in TRADES | INSPECTED and not (self.low(back - 1) == "in" and self.low(back - 2) != "rough") or self.toks[back - 1].raw == "-"):
                    back -= 1
                back -= back > max(cuts) and self.low(back - 1) in ("the", "our", "a")
                if (back < i or w in INSPECTED and self.low(i - 1) not in PASSED | {"called", "fire"}) and back > max(cuts) and not self._quoted(back, max(cuts)) and not self._joined(back, max(cuts)):
                    cuts.add(back)
            elif w in ARRIVED or (w in ("came", "showed") and self.low(i + 1) in ("in", "up")):
                back = i
                while back > max(cuts) and self.low(back - 1) in ("got", "was", "were", "just", "finally", "been", "has", "have", "had", "all", "also"):
                    back -= 1
                back = self._noun_start(back, max(cuts))
                if back < i and not any(self.low(k) in ("got", "had", "received", "the inspector") for k in range(max(max(cuts), back - 1), back)):
                    if not self._quoted(back, max(cuts)):
                        cuts.add(back)
            elif w in ("is", "are") and (self.low(i + 1) in DONE_VERBS | {"about", "half", "almost", "nearly", "all", "at"} or _number(self.toks, i + 1, end)):
                back = self._noun_start(i, max(cuts), places=True)
                if back < i and self.low(back - 1) not in ("of", "percent", "%") and not self._quoted(back, max(cuts)):
                    cuts.add(back)
            elif i > max(cuts) and self._starts(i, end) and not self._joined(i, max(cuts)) and not self._quoted(i, max(cuts)):
                cuts.add(i)
            i += 1
        edges = sorted(cuts) + [end]
        out = []
        for a, b in zip(edges, edges[1:]):
            clause = _Clause(a, b)
            if a in crews:
                clause.crew, after = crews[a]
                clause.start = after
                clause = self._with_crew(clause, a)
            out.append(clause)
        return self._merged(out)

    def _with_crew(self, clause: _Clause, start: int) -> _Clause:
        for row in clause.crew:
            row["at"] = start
        return clause

    def _joined(self, i: int, cut: int) -> bool:
        """The word at i belongs to what is before it: "we installed", "was finished", "to be painted"."""
        before = self.low(i - 1)
        if before in ("also", "just", "finally", "already") and i - 1 > cut:
            before = self.low(i - 2)   # "we also installed", but not "also the super said"
        if before == "." and self.low(i - 2) in ("mr", "mrs", "ms", "dr") or before in ("mr", "mrs", "ms"):
            return True
        if before in SUBJECTS | {"it"} and self.low(i) not in SUBJECTS:
            return True
        w, nxt = self.low(i), self.low(i + 1)
        if w in WORK_VERBS and (i + 1 >= len(self.toks) or not (self.toks[i + 1].word or self.toks[i + 1].digit) or nxt in ("and", "then", "today", "yesterday", "in", "on", "at")) and w not in ("started", "worked"):
            return True   # "2 doors hung", "water heater installed": the thing comes first
        if before in ("was", "were", "is", "are", "be", "been", "got", "get", "to", "had", "has", "have", "all", "the", "a", "of", "on", "not", "fully",
                      "never", "being", "almost", "still", "didn't", "couldn't", "about", "half", "percent", "%", "for", "an", "our", "by", "with", "from", "their"):
            return True
        if self._person(i - 1, i) and i - 1 >= cut:
            return True
        return i - 1 == cut and before in ("yesterday", "today", "then", "and", ",")

    def _quoted(self, i: int, cut: int) -> bool:
        """The word at i is part of what a client said: right after the word that reports it."""
        k = i
        while k > cut and (self.low(k - 1) in ("that", "if", "us", "me", "him", "we", "and", "to", "about", "when", "why", "for", "the", "he", "she", "they", "it", "i", "how")):
            k -= 1
        if k <= cut or not any(self._client_at(n) for n in range(cut, k)):
            return False
        return self.low(k - 1) in SAID_VERBS or self.low(k - 1) in TALK_VERBS

    def _merged(self, clauses: list[_Clause]) -> list[_Clause]:
        """A scrap of a clause joins the next one: "On the change order | Ben worked 3 hours"."""
        out: list[_Clause] = []
        for c in clauses:
            if out and not out[-1].crew and out[-1].end - out[-1].start <= 5 and self.low(out[-1].start) in ("on", "for") and c.crew and self._is_co(out[-1].start, out[-1].end):
                prev = out.pop()
                for row in c.crew:
                    row["at"] = prev.start
                c.start = prev.start
            # "Tomorrow | we set 3 toilets": the day is said of what follows.
            if out and not out[-1].crew and out[-1].end == c.start and self._only_ahead(out[-1].start, out[-1].end):
                c.start, c.crew = out.pop().start, []
            # "Spoke with Dana, she wants white grout": what the client said goes on.
            if out and not c.crew and self.low(c.start) in ("he", "she", "they") and self.low(c.start + 1) in SAID_VERBS | {"also", "just"} and out[-1].end == c.start \
                    and any(self._client_at(k) for k in range(out[-1].start, out[-1].end)) and self._has(out[-1].start, out[-1].end, TALK_VERBS | SAID_VERBS):
                out[-1].end = c.end
                continue
            out.append(c)
        return out

    def _only_ahead(self, a: int, b: int) -> bool:
        lows = [self.low(i) for i in range(a, b) if self.toks[i].word]
        return bool(lows) and (lows[-1] in ("tomorrow", "forecast") or lows[-2:] == ["next", "week"]) and all(w in STOP | {"tomorrow", "next", "week", "morning"} for w in lows)

    # ----- what a clause is -----

    def _has(self, a: int, b: int, words: Iterable[str]) -> bool:
        return any(self.low(i) in words for i in range(a, b))

    def _put_off(self, a: int, b: int) -> bool:
        """Not done, or not yet: "couldn't hang the drywall", "waiting on tile", "tomorrow"."""
        lows = [self.low(i) for i in range(a, b)]
        return any(w in NOT_DONE or w in ("if", "forgot") or w.endswith("'ll") for w in lows) or any(pair in NOT_DONE_PAIRS for pair in zip(lows, lows[1:]))

    def _is_co(self, a: int, b: int) -> bool:
        lows = [self.low(i) for i in range(a, b)]
        for n, w in enumerate(lows):
            nxt = lows[n + 1] if n + 1 < len(lows) else ""
            if (w, nxt) in (("change", "order"), ("change", "orders"), ("extra", "work")) or w == "extras" or (w == "co" and (nxt.lstrip("#").isdigit() or nxt in ONES)) or (w == "co" and nxt == "#"):
                return True
            if w == "extra" and n and (lows[n - 1] in ("the", "an") and set(lows[:n]) & {"for", "on"} or lows[n - 1].endswith("'s") or lows[n - 1] in CLIENTS):
                return True
        said = set(_stems(self.words(a, b))) if lows[:1] == ["extra"] else set()
        return any(said & set(c["stems"]) for c in self.cos)

    def note(self, a: int, b: int) -> None:
        if self.words(a, b):
            self.notes.append((a, b))

    def _content(self, a: int, b: int) -> list[int]:
        """The tokens of a clause that say something."""
        return [i for i in range(a, b) if i not in self.date_toks and not (self.low(i) in LABELS and i + 1 < len(self.toks) and self.toks[i + 1].raw == ":") and (self.toks[i].digit or self.toks[i].word and self.low(i) not in STOP)]

    def read_clause(self, c: _Clause) -> None:
        a, b = c.start, c.end
        while a < b and (a in self.date_toks or self.toks[a].raw in ",:-–—•*" or self.low(a) in ("and", "then", "also", "but", "so", "plus", "um", "uh")):
            a += 1
        while b > a and ((b - 1) in self.date_toks or self.toks[b - 1].raw in ",:-–—" or self.low(b - 1) in ("and", "then", "also", "but", "so", "plus", "um", "uh")):
            b -= 1
        first = c.crew[0].pop("at") if c.crew else a
        for row in c.crew[1:]:
            row.pop("at", None)
        did = bool(c.crew) and c.crew[0].pop("did", False)
        self.out["crew"] += c.crew
        if did:
            self.note(first, c.start)
        if not self._content(a, b):
            if not c.crew and self.words(a, b) and self._has(a, b, ("everyone", "everybody", "we", "nothing", "everything")):
                self.note(a, b)
            return
        whole = first if c.crew and not did else a
        if self.low(a) in LABELS and self.toks[a + 1].raw == ":" if a + 1 < b else False:   # a diary page's own headings: "Work: hung drywall"
            kind = LABELS[self.low(a)]
            text = self.words(a + 2, b)
            if kind == "materials":
                self.out["materials"].append({"text": text, "from": text, "confidence": SURE})
                return
            if kind == "deliveries" and not self._delivery(a + 2, b):
                source = next((k for k in range(a + 3, b) if self.low(k) == "from"), b)
                self.out["deliveries"].append({"supplier": self.words(source + 1, b) if source < b else "", "number": "", "what": self.words(a + 2, source),
                                               "from": text, "confidence": SURE})
                return
            if kind == "deliveries":
                return
            if kind != "punch":
                a = whole = a + 2
        off = self._put_off(a, b)
        if self._conversation(a, b):
            return
        if self._inspection(a, b):
            return
        if self._has(a, b, ("punch", "punchlist")):
            return self._punch(a, b)
        if not c.crew and self._weather(a, b):
            return
        if self._is_co(a, b):
            if off:
                return self.note(whole, b)
            return self._co_work(a, b, whole, c.crew)
        if off:
            # "2 toilets today, 3 more tomorrow": what is put off has a number of its own, and the first part stands.
            cut = next((k for k in range(a + 1, b - 1) if self.low(k) in (",", "and", "then", "but") and _number(self.toks, k + 1, b) and self.low(k + 1) not in ("a", "an") and not self._put_off(a, k) and self._put_off(k + 1, b)), None)
            if cut is not None:
                self.edges[-1] = (self.edges[-1][0], cut)
                self.edges.append((cut, b))
                self._quantities(a, cut)
            return self.note(whole, b)
        if self._photos(a, b) or self._materials(a, b) or self._delivery(a, b):
            return
        self._quantities(a, b)
        self.note(whole, b)

    # ----- each kind -----

    def _conversation(self, a: int, b: int) -> bool:
        who = next((i for i in range(a, b) if self._client_at(i)), None)
        if who is None:
            return False
        lows = [self.low(i) for i in range(a, b)]
        n = who - a
        # The client does the talking, or someone talks to them. "for the owner's extra outlet" is neither.
        talks = any(w in SAID_VERBS for w in lows[n + 1:n + 6]) and n <= 6 and self.low(who - 1) not in ("for", "to", "with", "from", "of")
        talked = any(w in TALK_VERBS for w in lows[max(0, n - 6):n])
        if not (talks or talked):
            return False
        sure = self.low(who) not in ("architect", "tenant", "pm", "designer", "engineer")
        row = {"text": self.words(a, b), "from": self.words(a, b), "confidence": SURE if sure else CHECK}
        if not sure:
            row["why"] = "Was this a conversation with the client?"
        self.out["conversations"].append(row)
        return True

    def _inspection(self, a: int, b: int) -> bool:
        lows = [self.low(i) for i in range(a, b)]
        named = [w for w in lows if w in INSPECTED]
        result = next((n for n, w in enumerate(lows) if w in PASSED), None)
        refused = any(w in ("didn't", "not", "didnt") for w in lows) and any(w == "pass" for w in lows)
        trade = result is not None and any(w in TRADES for w in lows[max(0, result - 5):result + 5] if w != "in")
        if result is None and not refused or not (named or trade):
            return False
        if self._has(a, b, ("tomorrow", "will", "scheduled", "need", "needs", "should", "until")) or lows[result if result is not None else 0] in ("pass", "fail") and not refused:
            return False
        who, at = "", next((i for i in range(a, b) if self.low(i) in ("inspector", "inspectors")), None)
        if at is not None:
            start = at
            while start > a and self.low(start - 1) in TRADES and self.low(start - 1) != "in":
                start -= 1
            who = self.words(start, at + 1)
        text = self.words(a, b)
        row = {"who": who[:1].upper() + who[1:], "outcome": text, "from": text, "confidence": SURE}
        if self._put_off(a, b) and not refused:
            row.update(confidence=CHECK, why="Check the result")
        self.out["inspections"].append(row)
        return True

    def _weather(self, a: int, b: int) -> bool:
        lows = [self.low(i) for i in range(a, b)]
        spoken = "weather" in lows or lows[:1] == ["it"] and lows[1:2] in (["was"], ["is"], ["got"]) or lows[:1] == ["it's"]
        found: list[tuple[str, int]] = []
        # A forecast, or another day's weather, isn't the day's.
        if set(lows) & (AHEAD | {"yesterday's"}) or ("last", "night") in zip(lows, lows[1:]) or self.low(b) == "tomorrow":
            return False
        doubt = "looked" in lows or "held" in lows or self.low(b) in WORK_VERBS and lows[-1] in ("wind", "winds", "storm", "rain", "snow")   # "the wind | knocked down the fence"
        for n, w in enumerate(lows):
            nxt = lows[n + 1] if n + 1 < len(lows) else ""
            if n and lows[n - 1] in ("no", "not", "didn't", "never", "without"):
                continue   # "no rain today"
            after = self.toks[a + n + 1:a + n + 3]
            if after and after[0].raw[0].isupper() and self.toks[a + n].raw[0].isupper() and not self.toks[a + n].raw.isupper() and after[0].low not in STRONG_WEATHER and after[0].start == self.toks[a + n].end + 1:
                continue   # Sunny Hill Supply
            doubt = doubt or len(after) == 2 and after[0].low == "in" and after[1].raw[0].isupper() and after[1].low not in PLACE   # snowed in Boston
            if nxt in NOT_WEATHER_NEXT and not (nxt in ("out", "the") and w in ("rained", "raining")) and not (nxt == "up" and w in ("cloudy",)):
                continue
            if w in STRONG_WEATHER:
                found.append((STRONG_WEATHER[w], n))
            elif w in ("poured", "pouring") and not (n and lows[n - 1] in ("it", "rain", "was", "started")):
                continue   # "poured 16": concrete
            elif w in WEAK_WEATHER and (spoken or lows[max(0, n - 1)] in ("it", "pretty", "really", "very", "sunny", "cloudy", "windy", "too") or
                                        all(x in WEATHER_FILL or x in WEAK_WEATHER or x in STRONG_WEATHER or x[0].isdigit() or x in ONES or x in TENS or not x[0].isalpha() for x in lows)):
                found.append((WEAK_WEATHER[w], n))
        if not found:
            if "degrees" in lows or "weather" in lows:
                text = self.words(a, b)
                self._weather_note(text)
                return not [w for w in lows if w[0].isalpha() and w not in WEATHER_FILL]
            return False
        kinds = list(dict.fromkeys(k for k, _ in found))
        kind = min(kinds, key=WEATHER_ORDER.index)
        text = self.words(a, b)
        was = self.out["weather"]
        if was and was["value"] != kind:
            kinds = [was["value"], kind]
            kind = min(kinds, key=WEATHER_ORDER.index)
        mixed = len(kinds) > 1
        noun = all(lows[n] in ("rain", "snow", "wind", "winds", "storm", "storms") for _, n in found) and [w for w in lows if w[0].isalpha() and w not in WEATHER_FILL | set(STRONG_WEATHER) | set(WEAK_WEATHER)]
        unsure = f"{' and '.join(kinds)} were both said" if mixed else "Was this the day's weather?" if doubt or noun else ""
        if not was or was["value"] != kind or mixed:
            self.out["weather"] = {"value": kind, "from": text if not was else f"{was['from']} … {text}", "confidence": CHECK if unsure else SURE,
                                   **({"why": unsure} if unsure else {})}
        elif text not in was["from"]:
            was["from"] += f" … {text}"
        others = [w for w in lows if w[0].isalpha() and w not in WEATHER_FILL and w not in ONES and w not in TENS and w not in STRONG_WEATHER and w not in WEAK_WEATHER]
        if len(lows) > 1 and [w for w in lows if w not in ("it", "was", "is", "it's", "the", "weather", "a", "day", "today") and w not in STRONG_WEATHER and w not in WEAK_WEATHER] or mixed:
            self._weather_note(text)
        if others:   # "rained so we finished the framing inside": the rest is work
            self._quantities(a, b)
            self.note(a, b)
        return True

    def _weather_note(self, text: str) -> None:
        was = self.out["weather_note"]
        value = f"{was['value']}; {text}" if was else text
        if len(value) > 200:
            value = value[:199].rsplit(" ", 1)[0] + "…"
        self.out["weather_note"] = {"value": value, "from": text if not was else f"{was['from']} … {text}", "confidence": SURE}

    def _photos(self, a: int, b: int) -> bool:
        if not self._has(a, b, ("photo", "photos", "picture", "pictures", "pics")):
            return False
        at = next(i for i in range(a, b) if self.low(i) in ("photo", "photos", "picture", "pictures", "pics"))
        what = self.words(at + 1 + (self.low(at + 1) == "of"), b) or self.words(a, b)
        was = self.out["photos"]
        self.out["photos"] = {"value": (f"{was['value']}; {what}" if was else what)[:200], "from": self.words(a, b) if not was else f"{was['from']} … {self.words(a, b)}",
                              "confidence": CHECK, "why": "Add the photos themselves"}
        self.note(a, b)
        return True

    def _punch(self, a: int, b: int) -> None:
        text = self.words(a, b)
        at = next(i for i in range(a, b) if self.low(i) in ("punch", "punchlist"))
        j = at + 1
        while j < b and (self.low(j) in ("list", "item", "items", "is", "are", "to", "for", "the") or self.toks[j].raw in ":-,"):
            j += 1
        item = self.words(j, b)
        if not item:   # "touch up paint goes on the punch list"
            j = at
            while j > a and self.low(j - 1) in ("the", "on", "to", "goes", "add", "added", "for", "a", "new", "put"):
                j -= 1
            item = self.words(a, j)
        if not item or not [i for i in range(a, b) if self.low(i) not in STOP | {"punch", "list", "punchlist", "item", "items", "add"}]:
            return self.note(a, b)
        self.out["punch"].append({"text": item[:200], "from": text, "confidence": CHECK, "why": "Is this one item?"})

    def _materials(self, a: int, b: int) -> bool:
        """Bought or used: "picked up 12 sheets of plywood from Home Depot"."""
        i = a
        while i < b and (self.low(i) in SUBJECTS | {"also", "had", "to"} or self._person(i, b)):
            i += 1
        w = self.low(i)
        if w == "picked" and self.low(i + 1) == "up":
            j = i + 2
        elif w in ("bought", "used", "purchased", "grabbed"):
            j = i + 1 + (self.low(i + 1) == "up")
        else:
            return False
        text = self.words(j, b)
        if not self._content(j, b):
            return False
        self.out["materials"].append({"text": text, "from": self.words(a, b), "confidence": SURE})
        return True

    def _delivery(self, a: int, b: int) -> bool:
        lows = [self.low(i) for i in range(a, b)]
        at = next((n for n, w in enumerate(lows) if w in ARRIVED or w in BROUGHT or w in ("delivery", "deliveries")
                   or (w == "dropped" and lows[n + 1:n + 2] == ["off"] and n and lows[0] not in SUBJECTS)
                   or (w == "came" and lows[n + 1:n + 2] == ["in"]) or (w == "showed" and lows[n + 1:n + 2] == ["up"])), None)
        if at is None:
            return False
        w = lows[at]
        i = a + at
        what, supplier, sure = "", "", True
        source = next((k for k in range(i + 1, b) if self.low(k) == "from"), None)
        before = self.words(a, i)
        if w in ("delivery", "deliveries"):
            j = i + 1
            if source is not None:
                stop = next((k for k in range(source + 1, b) if self.toks[k].raw in ",:-" or self.low(k) in ("of", "with")), b)
                supplier = self.words(source + 1, stop)
                what = self.words(stop + (stop < b and self.low(stop) in ("of", "with")), b) or self.words(j, source)
            else:
                what = self.words(j, b)
            what = re.sub(r"^(?:of|:|was|with)\s+", "", what)
            sure = bool(what)
        elif w == "dropped":
            supplier, what = before, self.words(i + 2, b)
        elif w in ("delivered",) and not re.match(r"(?i)(we |i )?(got|had|have)\b", before) and self._content(i + 1, b) and self.low(i + 1) not in ("to", "at", "by", "from", "on", "in", "today", "this"):
            supplier, what = before, self.words(i + 1, b)         # ABC Supply delivered 12 sheets
        else:
            subject = re.sub(r"(?i)^(?:we |i )?(?:got |had |have |also |finally )*", "", before).strip()
            subject = re.sub(r"(?i)\s+(?:was|were|got|finally|just|has|have|been|also)$", "", re.sub(r"(?i)\s+(?:was|were|got|finally|just|has|have|been|also)$", "", subject))
            by = source if source is not None else next((k for k in range(i + 1, b) if self.low(k) == "by"), None)
            if by is not None:
                supplier = self.words(by + 1, b)
            what = subject if subject and w != "received" else self.words(i + 1, by if by is not None else b)
            if not what or what.lower() in ("we", "i"):
                what = self.words(i + 1, by if by is not None else b)
        if not what:
            return False
        if re.match(r"(?i)(he|she|they)\b", what) or re.search(r"(?i)\b(guys?|man|men|crew|subs?|team|people|inspector|" + "|".join(TRADESMEN) + r")s?$", what) or any(self._person(k, b) for k in range(a, i) if self.low(k) not in ("we", "i", "us", "me")):
            return False   # Ben showed up late
        row = {"supplier": supplier[:200], "number": "", "what": what, "from": self.words(a, b), "confidence": SURE if sure and w not in ("came", "showed") else CHECK}
        ticket = re.search(r"(?i)\b(?:ticket|slip)\s*(?:number|no\.?|#)?\s*#?\s*([A-Za-z]*-?\d[\w-]*)", row["from"])
        if ticket:
            row["number"] = ticket.group(1)
            row["what"] = what.replace(ticket.group(0), "").strip(" ,-(") or what
            row["supplier"] = row["supplier"].replace(ticket.group(0), "").strip(" ,-(")
        if row["confidence"] == CHECK:
            row["why"] = "Was this a delivery?" if what else "What arrived?"
        self.out["deliveries"].append(row)
        return True

    def _co_work(self, a: int, b: int, whole: int, crew: list[dict[str, Any]]) -> None:
        text = self.words(a if not crew else a, b)
        text = re.sub(r"(?i)^(?:on|for|of|doing)\s+(?:the\s+)?", "", text) if crew else text
        lows = [self.low(i) for i in range(a, b)]
        hours, span = "", None
        if crew:
            values = [Decimal(r["hours"]) for r in crew if r["hours"]]
            hours = _plain(sum(values)) if values else ""
        else:
            for i in range(a, b):
                got = self._hours(i, b)
                if got and got[3]:
                    hours, span = _plain(got[0]), (i, got[1])
                    break
        co, why, candidates = None, "", []
        number = next((lows[n + 1 + (lows[n + 1] == "#")] for n, w in enumerate(lows[:-1]) if w in ("order", "co") and n + 1 + (lows[n + 1] == "#") < len(lows)
                       and (lows[n + 1 + (lows[n + 1] == "#")].isdigit() or lows[n + 1] in ONES)), "")
        said_at = next((n for n, w in enumerate(lows) if w == number and lows[n - 1] in ("order", "co", "#")), 0) if number else 0
        if lows[said_at + 1:said_at + 2] and lows[said_at + 1] in HOURS_UNITS and number:
            number = ""   # "on the change order two hours"
        number = str(ONES.get(number, number))
        if number:
            co = next((c for c in self.cos if c["number"].lstrip("0") == number.lstrip("0") or c["number"].lower().endswith(f"-{number}")), None)
            why = "" if co else f"There is no change order {number} on this job"
        else:
            said = set(_stems(self.words(a, b)))
            scored = sorted(((len(said & set(c["stems"])), n) for n, c in enumerate(self.cos) if said & set(c["stems"])), reverse=True)
            if scored:
                top = [self.cos[n] for score, n in scored if score == scored[0][0]]
                co = top[0] if len(top) == 1 else None
                candidates = [] if co else top
                why = "Which change order?"
                if co and (said & set(co["stems"])) - set(PLACE.values()):
                    why = ""
                elif co:
                    why = f"Is this change order {co['number']}?"
            else:
                candidates = self.cos
                why = "Which change order? Left as new work, not priced yet" if self.cos else "Left as new work, not priced yet: there is no change order on this job"
        self.out["co_work"].append({"co_id": co["id"] if co else "", "description": text[:500], "hours": hours, "from": self.words(whole, b),
                                    "confidence": CHECK if why else SURE, "span": span, "crew": crew, **({"why": why} if why else {}),
                                    **({"candidates": [{"co_id": c["id"], "label": f"CO {c['number']} {c['title']}".strip()} for c in candidates[:6]]} if candidates else {})})

    # ----- quantities -----

    def _quantities(self, a: int, b: int) -> None:
        """The quantities put in place in a clause of work, each matched to a schedule line."""
        if not self.lines:
            return
        i, found = a, False
        verbs = [k for k in range(a, b) if self.low(k) in WORK_VERBS]
        real = [k for k in verbs if self.low(k) not in ("got", "did", "worked", "moved") and not (self.low(k) == "put" and self.low(k + 1) not in ("in", "up", "on", "down"))]
        demo = self._demo_line(a, b)
        while i < b:
            pct = self._percent(i, a, b)
            if pct:
                value, start, end, said_a, said_b, today, why = pct
                if self._has(a, b, NOT_PLACED - {"short"}):   # "paid 50% on the framing", "a 10 percent discount"
                    i = end
                    continue
                over = self._over(a, start, start, start)   # "grouted 60 percent of the tile"
                if over in PART_VERBS and not _says({"description": self.plain(said_a, said_b), "stems": _stems(self.plain(said_a, said_b))}, over):
                    why = why or f"{over.capitalize()}: is that all of the work on this line?"
                self._place(self.plain(said_a, said_b), said_a, said_b, start, end, a, percent=value, today=today, why=why)
                found, i = True, max(end, said_b)
                continue
            item = self._counted(i, b) if i not in self.date_toks else None
            if item and item[5] and not verbs:
                item = None
            if item:
                value, unit, n_a, n_b, exact, article, stop = item
                over = self._over(a, b, i, max(stop, n_b))
                if over in NOT_PLACED or over in NO_COUNT_VERBS and not demo:
                    found = True   # a figure, but not of work in place: the words stay in the Diary
                else:
                    # "covers on 14 receptacles", but "put in 14 receptacles"
                    on = self.low(i - 1) in ("on", "for", "to", "in", "from", "with", "into", "through") and i > a and self.low(i - 2) not in WORK_VERBS and n_a > i
                    had = self.low(i - 1) in ("have", "has", "had", "got") and i > a and self.low(i - 1) != "got"
                    why = "" if real and not on and not had else "Was this put in place today?"
                    found = self._place(self.plain(n_a, n_b), n_a, n_b, i, stop, a, count=value, unit=unit, exact=exact, article=article, why=why, over=over) or found
                i = max(i + 1, stop)
                continue
            i += 1
        if not found:
            self._all_done(a, b, verbs)

    def _over(self, a: int, b: int, start: int, end: int) -> str:
        """The word that says what was done with the figure at start..end: the nearest before it, else after it."""
        says = WORK_VERBS | NOT_PLACED | AGAIN_OR_BAD & {"broke", "removed"}
        before = [self.low(k) for k in range(a, start) if self.low(k) in says and self.low(k) not in ("got", "did", "put", "worked")]
        # "2 toilets short", "the 2 tubs we paid for"
        return before[-1] if before else next((self.low(k) for k in range(start + 1, min(b, end + 4)) if self.low(k) in says and (k >= end or self.low(k) in NOT_PLACED)), "")

    def _demo_line(self, a: int, b: int) -> bool:
        return any("demolition" in line["stems"] for line in self.lines) and "demolition" in _stems(self.words(a, b))

    def _noun_end(self, i: int, b: int, many: bool = False) -> int:
        """Where the thing named from token i ends: before the next number, verb, "and" or comma."""
        j, prep = i, False
        while j < b and j - i < 9:
            t = self.toks[j]
            w = t.low
            if j in self.date_toks or (not t.word and not t.digit and t.raw not in "'\"/”″"):
                break
            if w in ("and", "then", "plus", "with", "but", "so", "while", "is", "was", "were", "are", "about", "today", "took", "until", "before", "after", "because", "that", "which"):
                break
            if j > i and (w in WORK_VERBS and w not in ("set", "wiring", "framing", "painting", "roofing", "plumbing", "flooring", "tiling", "finishing", "cut") or w in SUBJECTS):
                break
            if j > i and self._two_things(j - 1) and (not many or self.low(j - 1).endswith("s")):   # "2 door frames" are frames
                break
            if w in ("in", "on", "at", "for", "to", "from"):
                prep = True
            elif j > i and not prep and (_number(self.toks, j, b) or w in ("a", "an", "the")):
                break
            j += 1
        return j

    def _counted(self, i: int, b: int) -> Optional[tuple[Decimal, str, int, int, bool, bool, int]]:
        """"400 square feet of drywall", "2 sinks", "a toilet": (how many, unit, the thing's tokens, exact, from "a"/"the", the token after all of it)."""
        num = _number(self.toks, i, b)
        article = False
        if num and self.low(i - 1) == "(" and self.low(num[1]) == ")" and i - 1 > 0:   # Set toilets (2)
            start = i - 1
            while start > 0 and i - start < 5 and self.toks[start - 1].word and start not in self.sent_starts and self.low(start - 1) not in STOP | WORK_VERBS:
                start -= 1
            return (num[0], "", start, i - 1, num[2], False, num[1] + 1) if start < i - 1 else None
        if num:
            value, j, exact = num
            if value < 1 and self.toks[i].digit:
                return None   # 5/8 drywall: a size
            exact = exact and not (self.low(i - 1) in ("-", "–", "to", "or", "+") and i > 1 and _number(self.toks, i - 2, i - 1))   # 20-25
        elif self.low(i) in ("a", "an", "the", "another") and _number(self.toks, i + 1, b):
            return None
        elif self.low(i) in ("a", "an", "the", "another") and i + 1 < b and not (self.low(i) == "the" and self._has(max(0, i - 2), i, DONE_VERBS)):
            value, j, exact, article = Decimal(1), i + 1, self.low(i) != "the", True
            if self.low(j) in ("rest", "last", "remaining", "whole", "entire"):
                return None
        else:
            return None
        glued = i and self.toks[i].digit and self.toks[i - 1].word and self.toks[i - 1].end == self.toks[i].start   # R13
        if value <= 0 or i and (self.low(i - 1) in NUMBERS_A_THING - {"to", "no", "through", "in", "before", "after"} or glued or (self.low(i - 2), self.low(i - 1)) in (("all", "but"), ("r", "-"))):
            return None
        j += self.low(j) == "more"
        unit = ""
        two = f"{self.low(j)} {self.low(j + 1)}" if j + 1 < b else ""
        if re.fullmatch(r"(square|sq) (feet|foot|ft)", two):
            unit, j = "SF", j + 2
        elif re.fullmatch(r"(linear|lineal|running|lin) (feet|foot|ft)", two):
            unit, j = "LF", j + 2
        elif re.fullmatch(r"(square|sq) (yards?|yds?)", two):
            unit, j = "SY", j + 2
        elif re.fullmatch(r"(cubic|cu) (yards?|yds?)", two):
            unit, j = "CY", j + 2
        elif self.low(j) in ("'", "’") and not article and j < b:
            unit, j = "FT", j + 1
        elif self.low(j) in UNITS and not article and j < b:
            unit, j = UNITS[self.low(j)], j + 1
            if self.low(j) == ".":
                j += 1
        if unit == "FT" and self.low(j) in ("2", "²") and self.toks[j].start == self.toks[j - 1].end:   # ft2
            unit, j = "SF", j + 1
        if unit in ("HR", "DAY", "WEEK", "MIN", "USD", "IN"):
            return None
        j += self.low(j) == "of" and j < b
        j += self.low(j) in ("the", "new", "our") and j < b
        end = self._noun_end(j, b, many=value > 1 and not unit)
        if unit and (end == j or not [k for k in range(j, end) if self.toks[k].word and self.low(k) not in STOP and self.low(k) not in WORK_VERBS and _stem(self.low(k)) not in PLACE.values()]):
            # "Drywall - 400 SF": the thing comes before the figure.
            back = i
            while back > 0 and self.toks[back - 1].raw in ":-–—,":
                back -= 1
            start = back
            while start > 0 and back - start < 5 and self.toks[start - 1].word and start not in self.sent_starts and self.low(start - 1) not in STOP - {"of", "in"} \
                    and (self.low(start - 1) not in WORK_VERBS or _stem(self.low(start - 1)) in SYNONYM.values()) and start - 1 not in self.date_toks:
                start -= 1
            return (value, unit, start, back, exact, False, j) if start < back else None
        if end == j or not [k for k in range(j, end) if self.toks[k].word and self.low(k) not in STOP]:
            return None
        last = next((self.low(k) for k in range(end - 1, j - 1, -1) if self.toks[k].word), "")
        if self.low(i) == "the" and last.endswith("s") and not last.endswith("ss"):
            return None   # "hung the doors": how many isn't said
        return value, unit, j, end, exact, article, end

    def _percent(self, i: int, a: int, b: int) -> Optional[tuple]:
        """"tile about 60 percent done", "60% of the tile", "the tile is half done": (percent, the figure's
        tokens, the thing's tokens, whether it is today's own share, why it needs a look)."""
        why = ""
        num = _number(self.toks, i, b)
        if num and num[1] < b and self.low(num[1]) in ("percent", "%", "pct"):
            value, end = num[0], num[1] + 1
        elif self.low(i) in ("half", "halfway", "half-way") and (self.low(i + 1) in ("done", "finished", "complete", "of", "way", "through", "the", "painted", "installed", "up", "tiled", "framed", "hung") or i + 1 >= b):
            value, end, why = Decimal(50), i + 1, "\"Half\" read as 50%"
            end += self.low(end) in ("way",)
        else:
            share = SHARES.get((self.low(i), self.low(i + 1)))
            value, end = (Decimal(share), i + 2) if share else (num[0] * 100, num[1]) if num and num[0] < 1 else (Decimal(0), 0)
            if not value or end >= b or self.low(end) not in ("done", "finished", "complete", "of"):
                return None
            why = f"\"{self.words(i, end)}\" read as {_plain(value.quantize(Decimal(1)))}%"
            value = value.quantize(Decimal(1))
        if value > 100:
            return None
        if self.low(end) in ("left", "remaining") or (self.low(end), self.low(end + 1)) == ("to", "go"):
            why, value = f"{_plain(value)}% left read as {_plain(100 - value)}% done", 100 - value
            end += 1 + (self.low(end) == "to")
        elif self.low(end) in ("to", "-", "–") and _number(self.toks, end + 1, b):
            why = "Two figures were said: which is it at now?"
        while end < b and self.low(end) in ("done", "complete", "completed", "finished", "through", "installed", "in"):
            end += 1
        today = self._has(a, b, ("today", "another", "more")) and not self._has(a, b, ("done", "complete", "at", "now", "finished", "is"))
        after = end + (self.low(end) == "of")
        after += self.low(after) in ("the", "our")
        if (self.low(end) in ("of", "on") or self.low(end) == "the") and after < b:
            if self.low(end) == "on":
                after = end + 1 + (self.low(end + 1) in ("the", "our"))
            n_a, n_b = after, self._noun_end(after, b)
        else:
            n_b = i
            while n_b > a and self.low(n_b - 1) in ("about", "around", "is", "at", "are", "was", "now", "roughly", "maybe", "like", "approximately", "up", "to", "almost", "over", "nearly", "-", ":", "just", "the", "we're", "probably"):
                if self.low(n_b - 1) in ("almost", "nearly", "over"):
                    why = why or f"\"{self.toks[n_b - 1].raw}\" said with the figure"
                n_b -= 1
            n_a = n_b
            while n_a > a and n_b - n_a < 7 and (self.toks[n_a - 1].word or self.toks[n_a - 1].raw in "-/") and self.low(n_a - 1) not in ("and", "percent", "done", "complete", "so", "then", "we", "it", "with", "got") \
                    and not (n_a < n_b and self._two_things(n_a - 1)):
                n_a -= 1
        if n_b <= n_a and self.low(end) in WORK_VERBS and self.last_thing:   # "drywall 60% hung and 30% taped"
            n_a, n_b = self.last_thing
        if n_b <= n_a:
            return None
        # "framing 80%", "tile is 60 percent done". Said of something else about it, a person looks.
        if self._has(n_a, n_b, PASSED | {"came", "went", "test", "tests", "tested", "not", "under", "than"}):
            why = why or "Is this how much of the work is done?"
        after = self.low(end) if end < b else ""
        if after in WORK_VERBS | {"there"} and self.stem(end) not in _stems(self.words(n_a, n_b)):
            why = why or f"{_plain(value)}% {after}: is that all of the work on the line?"
        self.last_thing = (n_a, n_b)
        return value, i, end, n_a, n_b, today, why

    def _all_done(self, a: int, b: int, verbs: list[int]) -> None:
        """"Finished the bathroom tile", "the framing is done": everything left on the line, to check."""
        done = next((k for k in range(a, b) if self.low(k) in ("finished", "completed", "done", "complete")), None)
        if done is None or done and (_number(self.toks, done - 1, done) or self.low(done - 1).startswith(("quarter", "third"))) or self._has(a, b, ("almost", "nearly", "mostly", "part", "some", "partly", "half", "for")):
            return
        after = done + 1
        while after < b and self.low(after) in ("the", "all", "of", "up", "with", "our", "rest", "installing", "hanging", "painting", "last"):
            after += 1
        if after < b and [k for k in range(after, b) if self.low(k) not in STOP]:
            n_a, n_b = after, self._noun_end(after, b)
        elif self.low(done - 1) in ("is", "are", "was", "were", "all", "got", "fully", "now", "100") and done > a:
            n_a, n_b = a, done - 1
            while n_b > n_a and self.low(n_b - 1) in ("is", "are", "was", "were", "all", "got", "fully", "now"):
                n_b -= 1
        else:
            return
        if n_b > n_a:
            self._place(self.plain(n_a, n_b), n_a, n_b, a, b, a, percent=Decimal(100), today=False, why="Said to be finished: read as all of the line")

    def _match(self, thing: str, clause: str, over: str = "") -> tuple[Optional[dict[str, Any]], bool, list[dict[str, Any]], str]:
        """The schedule line a thing is on: (line, sure, candidates, why)."""
        # The head noun is the last word before "in", "for" and the like: "exhaust fan in the bathroom".
        parts = re.split(r"\b(?:in|on|at|for|of|from|to)\b", _joined_pairs(thing))
        front = [s for s in _stems(parts[0]) if s not in STOP and s not in GENERIC and len(s) > 1]
        said = [s for s in _stems(thing) if s not in STOP and s not in GENERIC and len(s) > 1]
        heads = [s for s in front if s not in PLACE.values()]
        places = {s for s in said if s in PLACE.values()}
        head = heads[-1] if heads else ""
        around = {s for s in _stems(clause) if s in PLACE.values() or s in SYNONYM.values()} | set(said)
        if head:
            hits = [l for l in self.lines if head in l["stems"]]
        else:
            hits = []
        if not hits:
            loose = [l for l in self.lines if set(said) & (set(l["stems"]) - GENERIC - STOP)]
            return None, False, loose[:6], "Which line is this?" if loose else ""
        def fit(line: dict[str, Any]) -> tuple:
            stems = set(line["stems"])
            line_places = stems & set(PLACE.values())
            return (len(set(said) & stems), _says(line, over), head in line["heads"], -len(line_places - around), len(around & stems))
        ranked = sorted(hits, key=fit, reverse=True)
        best = [l for l in ranked if fit(l) == fit(ranked[0])]
        if len(best) > 1:
            return None, False, best[:6], "More than one line fits"
        line = best[0]
        stems = set(line["stems"])
        # Told apart from the others only by where the count of words fell isn't enough to be sure.
        rivals = [l for l in ranked[1:] if head in l["heads"] and len(set(said) & set(l["stems"])) >= len(set(said) & stems)]
        clash = places - stems and stems & set(PLACE.values())
        extra = [s for s in heads[:-1] if s not in stems] + [s for s in said if s not in stems and any(s in l["heads"] for l in self.lines)]   # concrete in the footings
        if rivals and _says(line, over) and not any(_says(l, over) for l in rivals):
            rivals = []
        if rivals:
            return line, False, [line] + rivals[:5], "More than one line fits"
        if head not in line["heads"]:
            return line, False, [line], f"Is this {line['description']}?"
        kind = [s for s in stems - set(said) - set(PLACE.values()) - GENERIC - STOP - {"roughin"} if s not in line["heads"] and len(s) > 2]
        if kind and not extra and not clash:
            return line, False, [line], f"Is this {line['description']}?"   # "a light" on a line for recessed lights
        if clash or extra:
            return line, False, [line], f"Said as \"{thing}\""
        return line, True, [], ""

    def _place(self, thing: str, n_a: int, n_b: int, f_a: int, f_b: int, clause_a: int, count: Optional[Decimal] = None, unit: str = "", exact: bool = True,
               article: bool = False, percent: Optional[Decimal] = None, today: bool = False, why: str = "", over: str = "") -> bool:
        """Match one figure and add its row. False when it is nothing on the schedule."""
        clause_end = max(n_b, f_b)
        over = over or (self.low(f_b) if percent is not None and self.low(f_b) in WORK_VERBS else "")
        line, sure, candidates, unsure = self._match(thing, self.words(max(clause_a, clause_end - 60), clause_end), over)
        verb = next((k for k in range(clause_a, min(n_a, f_a)) if self.low(k) in WORK_VERBS and self.low(k) not in ("got", "did", "put")), None)
        if line is None and not candidates and verb is not None and percent is None and count is not None and unit not in ("", "EA", "SHEET"):
            line, sure, candidates, unsure = self._match(self.words(verb, verb + 1), "")   # painted 300 sf of ceiling, on a line called Painting
            sure, unsure = False, unsure or (f"Is this {line['description']}?" if line else "")
        if line is None and not candidates:
            return False   # nothing on the schedule like it: the words stay in the notes
        if article and (line["lump_sum"] or _unit_of(line["unit"]) != "EA" if line else unsure == "Which line is this?"):
            return False   # "cleaned the kitchen", "worked on the panel": no figure was given
        if verb is None and self.low(clause_end) in ("was", "were", "got", "is", "are") and self.low(clause_end + 1) in WORK_VERBS:
            clause_end += 2   # "a toilet was installed"
        source = self.words(min(n_a, f_a) if percent is not None or n_a < f_a else (verb if verb is not None and f_a - verb <= 2 and all(self.toks[k].word for k in range(verb, f_a)) else f_a), clause_end)
        whys = [w for w in (why, unsure) if w]
        if line and percent is None and _part_of(line, over):
            whys.append(_part_of(line, over))
        row: dict[str, Any] = {"line_id": line["id"] if line and not (len(candidates) > 1) else "", "qty": "", "to_date": False, "from": source, "span": (min(n_a, f_a), clause_end)}
        if line is None or len(candidates) > 1:
            # Several fit: no line is filled in. The figure is kept for whichever is picked.
            row["said"] = f"{_plain(percent)}%" if percent is not None else f"{_plain(count)} {UNIT_WORDS.get(unit, '')}".strip()
            row["candidates"] = []
            for l in candidates:   # what is in doubt about the figure is in doubt on whichever line is picked
                figure = self._figure(l, count, unit, exact, percent, today)
                open_ = [w for w in (why, "" if exact else "Not an exact number", _part_of(l, over) if percent is None else "", figure.pop("why", "")) if w]
                row["candidates"].append({"line_id": l["id"], "label": l["description"], **figure, **({"why": "; ".join(open_)} if open_ else {})})
            row.update(confidence=CHECK, why="; ".join(whys))
            self.out["quantities"].append(row)
            return True
        figure = self._figure(line, count, unit, exact, percent, today)
        if figure.get("why"):
            whys.append(figure["why"])
        row.update(qty=figure["qty"], to_date=figure["to_date"])
        if article and not exact:
            whys.append("One, going by \"the\"")
        if not exact and not whys:
            whys.append("Not an exact number")
        sure = sure and not whys
        row.update(confidence=SURE if sure else CHECK, **({"why": "; ".join(whys)} if whys else {}))
        self._add_quantity(row)
        return True

    def _figure(self, line: dict[str, Any], count: Optional[Decimal], unit: str, exact: bool, percent: Optional[Decimal], today: bool) -> dict[str, Any]:
        """What goes in a line's box: a lump sum's % done to date, or today's quantity."""
        done, total, left = Decimal(line["done_milli"]), Decimal(line["qty_milli"]), Decimal(line["left_milli"])
        name = line["unit"]
        if line["lump_sum"]:
            if percent is None:
                return {"qty": "", "to_date": True, "why": "This line is billed by % done: enter the % done to date"}
            at = done / 10
            if today:
                return {"qty": _plain(min(Decimal(100), at + percent)), "to_date": True, "why": f"{_plain(percent)}% today, on top of the {_plain(at)}% before"}
            if percent < at:
                return {"qty": "", "to_date": True, "why": f"{_plain(percent)}% was said, but it is at {_plain(at)}% already"}
            return {"qty": _plain(percent.quantize(Decimal("0.1"))), "to_date": True}
        if percent is not None:
            amount = total * percent / 100 - (Decimal(0) if today else done)
            if amount <= 0:
                return {"qty": "", "to_date": False, "why": f"{_plain(percent)}% was said, but {_plain(done / 1000)} of {_plain(total / 1000)} {name} is recorded already"}
            amount = min(amount, left)
            return {"qty": _plain(amount / 1000), "to_date": False, "why": f"{_plain(percent)}% of {_plain(total / 1000)} {name}" + (f", less the {_plain(done / 1000)} before" if done and not today else "")}
        mine = _unit_of(name)
        why = ""
        if unit and unit != mine:
            if (unit, mine) not in LOOSE_UNITS:
                return {"qty": "", "to_date": False, "why": f"{_plain(count)} {UNIT_WORDS.get(unit, 'each')} was said; this line counts {name}"}
            why = "" if LOOSE_UNITS[(unit, mine)] else f"{UNIT_WORDS[unit].capitalize()} read as {name}"
            if (unit, mine) == ("SQ", "SF"):
                count = count * 100
        elif not unit and mine != "EA":
            why = f"No unit was said; this line counts {name}"
        if count * 1000 > left:
            why = "; ".join(w for w in (why, f"More than the {_plain(left / 1000)} {name} left on this line") if w)
        return {"qty": _plain(count), "to_date": False, **({"why": why} if why else {})}

    def _add_quantity(self, row: dict[str, Any]) -> None:
        was = next((q for q in self.out["quantities"] if q["line_id"] and q["line_id"] == row["line_id"]), None)
        if not was:
            self.out["quantities"].append(row)
            return
        # The same line twice: today's quantities add up, a % done to date is the last one said.
        line = next(l for l in self.lines if l["id"] == row["line_id"])
        if row["qty"]:
            both = was["qty"] and not line["lump_sum"]
            total = Decimal(was["qty"]) + Decimal(row["qty"]) if both else Decimal(row["qty"])
            was["qty"] = _plain(total)
            why = "Said twice: added together" if both else "Said twice: the last one is used"
            if both and total * 1000 > line["left_milli"]:
                why += f"; more than the {_plain(Decimal(line['left_milli']) / 1000)} {line['unit']} left on this line"
        else:
            why = row.get("why", "")
        was.update({"from": f"{was['from']} … {row['from']}", "confidence": CHECK, "why": "; ".join(dict.fromkeys(w for w in (was.get("why"), why) if w))})

    # ----- which job -----

    def jobs_named(self) -> list[dict[str, Any]]:
        """The open jobs the text names, by name, address, client or a word only one of them has."""
        low = " " + " ".join(t.low for t in self.toks if t.word or t.digit) + " "
        jobs = self.ctx.get("jobs") or []
        out: dict[str, dict[str, Any]] = {}
        norm = lambda s: " ".join(t.low for t in _tokens(str(s or "")) if t.word or t.digit)
        def add(job: dict[str, Any], words: str, by: str) -> None:
            out.setdefault(job["id"], {"job_id": job["id"], "name": job["name"], "from": self._as_written(words), "by": by})
        owners: dict[str, set[str]] = {}
        for j in jobs:
            for w in set(norm(j["name"]).split()):
                owners.setdefault(w, set()).add(j["id"])
        for j in jobs:
            name = norm(j["name"])
            if len(name) > 3 and f" {name} " in low and not (" " not in name and self._ordinary(name)):
                add(j, name, "name")
                continue
            code = norm(j.get("code"))
            if len(code) > 3 and any(ch.isdigit() for ch in code) and f" {code} " in low:
                add(j, code, "code")
                continue
            street = norm(str(j.get("address") or "").split(",")[0]).split()
            if len(street) >= 2 and street[0][0].isdigit() and f" {' '.join(street[:2])} " in low:
                add(j, " ".join(street[:2]), "address")
                continue
            if len(street) >= 3 and f" {' '.join(street[1:3])} " in low and not self._ordinary(street[1]):
                add(j, " ".join(street[1:3]), "address")
                continue
            client = re.sub(r"\s+(inc|llc|co|corp|company|ltd)$", "", norm(j.get("client")))
            if len(client) > 3 and f" {client} " in low and not (" " not in client and self._ordinary(client)):
                add(j, client, "client")
                continue
            words = [w for w in name.split() if len(w) > 2 and w not in STOP] + [w for w in client.split() if len(w) > 3]
            for w in words:
                if not self._ordinary(w) or w in (name.split() or [""])[:1] and w not in STOP and w not in SYNONYM and w not in PLACE and w not in _COMMON:
                    mine = owners.get(w, {j["id"]}) == {j["id"]}
                    if mine and re.search(rf" (?:at|to|from) (?:the )?{re.escape(w)}(?:'s)? | {re.escape(w)}(?:'s)? (?:job|house|project|site|place) ", low):
                        add(j, w, "name")
                        break
        # Two jobs for one client: the client's name points at the picked one, or at all of them.
        return list(out.values())

    def _as_written(self, words: str) -> str:
        want = words.split()
        keep = [t for t in self.toks if t.word or t.digit]
        for n in range(len(keep) - len(want) + 1):
            if all(keep[n + k].low in (w, w + "'s") for k, w in enumerate(want)):
                return self.text[keep[n].start:keep[n + len(want) - 1].end]
        return words

    # ----- the whole -----

    def read(self) -> dict[str, Any]:
        self.sents: list[tuple[int, int]] = self.sentences()
        self.sent_starts = {s for s, _ in self.sents}
        self.find_dates()
        under = False   # a "Tomorrow:" heading is over all that follows, to a blank line, another heading or a day
        for a, b in self.sents:
            plan = self._plan(a, b)
            if under and not plan and ("\n\n" in self.text[self.toks[a - 1].end:self.toks[a].start] or self.low(a) in LABELS or a in self.date_toks):
                under = False
            if plan or under:
                self.edges.append((a, b))
                self.note(a, b)
                under = under or any(self.low(k) in (":", "-", "–") for k in range(a, min(b, a + 6)))
                continue
            for clause in self.clauses(a, b):
                self.edges.append((clause.crew[0]["span"][0] if clause.crew else clause.start, clause.end))
                self.read_clause(clause)
        out = self.out
        out["jobs"] = self.jobs_named()
        self._one_day()
        self._second_look()
        self._same_people()
        out["notes"] = self._notes()
        return out

    def _plan(self, a: int, b: int) -> bool:
        """A sentence that opens as a plan: nothing in it has happened."""
        k = next((k for k in range(a, b) if self.toks[k].word), a)
        return self.low(k) in ("tomorrow", "plan", "plans", "todo", "upcoming") or (self.low(k), self.low(k + 1)) in (("to", "do"), ("next", "week"), ("for", "tomorrow"))

    def _one_day(self) -> None:
        if not self.dates:
            return
        days = list(dict.fromkeys(d["value"] for d in self.dates))
        given = [d for d in self.dates if d["from"].lower() not in ("today", "this morning", "this afternoon")] or self.dates
        self.out["day"] = dict(given[0])
        if len(days) > 1:
            self.out["day"].update(confidence=CHECK, why="More than one day was said", candidates=days)
            self.many_days = True

    def _second_look(self) -> None:
        """What is said around a figure can undo it: "2 toilets, one is cracked", "8 hours but only
        6 here". A figure stays sure only when nothing near it, and nothing about the whole telling
        (two days, two jobs), leaves it open."""
        out = self.out
        # Two jobs for one client: the client's name is the picked one's too.
        mine = {j["from"] for j in out["jobs"] if j["job_id"] == self.ctx.get("job_id", "")}
        named = {j["job_id"] for j in out["jobs"] if j["from"] not in mine}
        everything = "More than one day was said" if self.many_days else "Another job was named: is this for this one?" if named else ""
        spans = [r["span"] for r in out["crew"] + [q for q in out["quantities"] if q["line_id"]]]
        starts, ends = sorted({s for s, _ in spans}), sorted({e for _, e in spans})
        for key in ("crew", "quantities", "co_work"):
            for row in out[key]:
                span = row.pop("span", None)
                fixed = next((self.toks[k].fixed for k in range(*span) if self.toks[k].fixed), "") if span else ""
                if fixed and row.get("why"):
                    row["why"] = f"{fixed}; {row['why']}"
                why = everything or fixed or (self._undone(span, key == "crew", starts, ends) if span else "")
                if key == "co_work" and not why:   # its hours are its crew's
                    why = next((r["why"] for r in row.pop("crew", []) if r["confidence"] == CHECK and r.get("why") and r["hours"]), "")
                row.pop("crew", None)
                if why and row["confidence"] == SURE:
                    row.update(confidence=CHECK, why=why)
                for c in row.get("candidates") or [] if why and key == "quantities" else []:
                    c["why"] = "; ".join(w for w in (c.get("why"), why) if w)
        if out["day"] and out["day"]["confidence"] == CHECK and out["weather"] and out["weather"]["confidence"] == SURE:
            out["weather"].update(confidence=CHECK, why="Was this the weather on that day?")

    def _undone(self, span: tuple[int, int], hours: bool, starts: list[int], ends: list[int]) -> str:
        """Why the figure at span needs a look, going by the words around it; "" when nothing does."""
        a, b = span
        after = bisect.bisect_left(starts, b)
        figures = set(starts[after:after + 9])                      # the next ones on, near enough to matter
        ended = bisect.bisect_right(ends, a)
        here = bisect.bisect_right([s for s, _ in self.edges], a) - 1
        start, stop = self.edges[here]
        # "Client wants dimmers instead", "Dana had us take them out": the client's next words are about the figure.
        for s, e in self.edges[here + 1:here + 2] if not hours else []:
            if any(self._client_at(k) for k in range(s, min(e, s + 3))):
                word = next((self.low(k) for k in range(s, min(e, s + 16)) if self.low(k) in AGAIN_OR_BAD | CHANGED_IT), "")
                if word:
                    return f"\"{word}\" was said after it"
        # "Maria painted 4 hours then framed 4 hours": more time, and nobody else named for it.
        for s, e in self.edges[here + 1:here + 2] if hours else []:
            first = next((k for k in range(s, e) if self.toks[k].word and self.low(k) not in ("and", "then")), s)
            if s not in figures and self.low(first) in WORK_VERBS and any((self._hours(k, e) or (0, 0, 0, False))[3] for k in range(first, min(e, first + 10))):
                return "More hours were said after it"
        # A clause that only hangs on this one is still about it: "but only 6 here", "One is cracked."
        for s, e in self.edges[here + 1:here + 2]:
            first = next((k for k in range(s, e) if self.toks[k].word or self.toks[k].digit), s)
            if first not in figures and not self._client_at(first) and not hours and self._loose_number(s, e, hours):
                stop = e   # "ran out and got 100 ft more"
            if s <= stop + 2 and (self.low(first) in ("but", "except", "only", "one", "both", "all", "they", "it", "minus", "less", "plus", "actually") or
                                  self.low(first) in AGAIN_OR_BAD or self.toks[first].digit) and first not in figures:
                stop = e
        stop = min([stop, b + 16] + [f for f in figures if f >= b] + ([k for k in range(b, stop) if self._person(k, stop)] if hours else []))
        opens = max(next(s for s, e in self.sents if s <= a < e), ends[ended - 1] if ended else 0, a - 8)
        before = [self.low(k) for k in range(opens, a)]
        tail = [self.low(k) for k in range(b, stop)]
        around = before + [self.low(k) for k in range(a, stop)]
        if "tomorrow" in tail[:3] or "tomorrow" in before[-2:] or self.low(a - 1) == "tomorrow":
            return "Tomorrow was said with this"
        near = next((self.low(k) for k in range(max(a - 1 - (self.low(a - 1) == "."), 0), b) if self.low(k) in ABOUT and (_number(self.toks, k + 1 + (self.low(k + 1) == "."), len(self.toks)) or self.low(k + 1) in ("only", "just", "like", "half"))), "") \
            or next((self.low(k) for k in range(a, min(b + 2, stop)) if self.low(k) in ABOUT - {"about", "around", "like"}), "")
        if near:
            return f"\"{near}\" was said with this"
        period = next((" ".join(p) for p in SO_FAR if p in zip(around, around[1:])), "")
        if period or (not hours and "total" in around):
            return f"\"{period or 'total'}\": is this all from this day?"
        doubt = next((w for w in around if w in UNSURE), "") or next((w for w in before if w == "if" or w.endswith("'ll")), "")
        if doubt or self.text[self.toks[b - 1].end:self.toks[b - 1].end + 1] == "?":
            return f"\"{doubt or '?'}\" was said with this"
        if "but" in tail[:4] and tail[tail.index("but") + 1:][:1] != ["it"]:
            return "\"but\" was said after it"
        if hours:
            soon = [self.low(k) for k in range(b, min([b + 10, len(self.toks)] + [f for f in figures if f >= b]))]
            gone = next((w for w in soon if w in ("left", "early", "late")), "")   # "Ben and Jack 8 hours, Jack left early"
            if gone:
                return f"\"{gone}\" was said after it"
            bad = next((w for w in before if w in NOT_PLACED or w == "between"), "") or (before[-1] if before[-1:] in (["for"], ["by"]) else "")   # "charged the client 8 hours for Ben"
        else:
            within = [self.low(k) for k in range(a, b)]
            rate = next((f"{x} {y}" for x, y in zip(around, around[1:]) if x in ("a", "an", "every") and y in ("room", "unit", "floor", "day", "house", "bathroom", "wall")), "")
            bad = rate or next((w for w in within if w in OLD_OR_OUT), "") or ("each" if "each" in within + tail else "")
        if bad:
            return f"\"{bad}\" was said with this"
        bad = next((w for w in tail if w in AGAIN_OR_BAD or hours and w in TOLD_APART), "")
        if bad:
            return f"\"{bad}\" was said with this"
        loose = self._loose_number(b, stop, hours) or self._not_followed(next((k for k in range(a, b) if self.low(k) in ("in", "on", "at", "for", "to", "from")), b), min(stop, self.edges[here][1]))
        return f"\"{loose}\" was said after it" if loose else ""

    def _not_followed(self, a: int, b: int) -> str:
        """The first word right after a figure, in its own clause, that this reader can't place: what it
        does to the figure isn't known ("3 doors for the owner to look at"), so a person looks."""
        for k in range(a, b):
            if self.toks[k].raw in ".;" or k in self.date_toks:
                break
            w = self.low(k)
            if self.toks[k].word and w not in FITS_AFTER and self.stem(k) not in SYNONYM.values() and not any(self.stem(k) in l["stems"] for l in self.lines) \
                    and not any(self.stem(k) in c["stems"] for c in self.cos) and not self._person(k, b) and w not in MEASURES:
                return self.words(a, k + 1)
        return ""

    def _loose_number(self, a: int, b: int, hours: bool) -> str:
        """A number after a figure that counts nothing named: "one is cracked", "but only 6 here"."""
        k = a
        while k < b:
            got = _number(self.toks, k, b) if k not in self.date_toks else None
            if not got:
                k += 1
                continue
            j, before, after = got[1], self.low(k - 1), self.low(got[1]) if got[1] < b else ""
            if after in ("percent", "%"):
                return self.words(k, j + 1)
            if after == "more" and self._has(j, min(b, j + 5), ("go", "left", "tomorrow")):   # "4 doors, 2 more to go"
                k = j
                continue
            glued = self.toks[k - 1].end == self.toks[k].start and self.toks[k].digit and before not in ("(", ",")
            if not (before in NUMBERS_A_THING - {"no", "no."} or before in ORDINALS or before in ("no", "every", "each", "this", "that", "of") or glued or after in MEASURES and not (after == "in" and self.low(j + 1) in DETERMINERS) or after == "(" or
                    after == ":" or self.toks[k].low == "zero"):
                words = [self.low(n) for n in range(j, min(b, j + 3))]
                if after in UNITS and UNITS[after] not in ("EA", "HR", "IN"):   # "40 feet short", "100 ft more"
                    after = self.low(j + 1) if j + 1 < b else ""
                elif got[0] > 1 and after not in MEASURES and not any(w.endswith("s") or w in ("feet", "men", "people") for w in words):
                    after = ""   # "2 dead": nothing is counted
                own = after in ("overtime", "ot", "extra") or after in HOURS_UNITS | {"minutes", "min", "mins"}
                if hours and own or not after or not own and (after in STOP | WORK_VERBS | NOT_DONE | AGAIN_OR_BAD | set(PLACE) - {"master"} | {"of"} or not self.toks[j].word and not self.toks[j].digit):
                    return self.words(k, min(j + 2, b))
            k = j
        return ""

    def _same_people(self) -> None:
        """Someone named twice keeps one row, the hours added up, to check."""
        rows: list[dict[str, Any]] = []
        for row in self.out["crew"]:
            same = next((r for r in rows if row["name"] and r["name"] == row["name"] and r["member_id"] == row["member_id"] and not row["name"].startswith("Worker ")), None)
            if not same:
                rows.append(row)
                continue
            if row["hours"] and same["hours"]:
                same["hours"] = _plain(Decimal(same["hours"]) + Decimal(row["hours"]))
                same["why"] = "Named twice: the hours are added together"
            else:
                same["hours"] = same["hours"] or row["hours"]
            same.update({"from": f"{same['from']} … {row['from']}", "confidence": CHECK})
        for n, row in enumerate([r for r in rows if r["name"].startswith("Worker ") and not r["member_id"]], 1):
            row["name"] = f"Worker {n}"
        self.out["crew"] = rows

    def _notes(self) -> Optional[dict[str, Any]]:
        """The Diary: the work, and everything not placed, in the words and order they were said. With
        everything placed it is the whole text, since a record's details need a Diary entry."""
        if not self.toks:
            return None
        if not self.notes or self.many_days:   # with several days said, which work was which day is in the words
            return {"value": self.text.strip(), "from": self.text.strip(), "confidence": SURE, "whole": True}
        parts: list[str] = []
        spans: list[tuple[int, int]] = []
        for a, b in self.notes:   # side by side in one sentence, they read as they were said
            if spans and 0 <= a - spans[-1][1] <= 2 and a not in self.sent_starts and all(self.low(k) in ("and", "then", ",", "also") for k in range(spans[-1][1], a)) \
                    and not any(spans[-1][1] < s <= a for s in self.sent_starts):
                spans[-1] = (spans[-1][0], b)
            else:
                spans.append((a, b))
        for a, b in spans:
            words = self.words(a, b)
            if words and words not in parts:
                parts.append(words)
        value = ". ".join(parts)
        return {"value": value, "from": value, "confidence": SURE}


def _root(verb: str) -> str:
    return {"hung": "hang", "dug": "excavat", "taped": "tap", "ran": "run", "laid": "lay"}.get(verb) or re.sub(r"(?:ing|ed|e)$", "", verb)


def _says(line: dict[str, Any], verb: str) -> bool:
    """Whether a schedule line names the doing itself: "hung" on Drywall hang, "taped" on Tape and finish."""
    return bool(verb) and any(w.startswith(_root(verb)) for w in re.findall(r"[a-z]+", line["description"].lower())) or verb in SYNONYM and SYNONYM[verb] in line["stems"] and verb != "primed"


def _only_says(line: dict[str, Any], verb: str) -> bool:
    """Whether that doing is all the line is for: taping isn't all of Tape and finish."""
    return _says(line, verb) and not (verb in ("taped", "mudded", "sanded", "roughed") and re.search(r"(?i)finish|trim", line["description"]))


def _part_of(line: dict[str, Any], verb: str) -> str:
    """Why a figure said with this verb may not be all of the line's work, or ""."""
    if verb in PART_VERBS and not _only_says(line, verb):
        return f"{verb.capitalize()}: is that all of the work on this line?"
    return "Pulled out, or put in?" if verb == "pulled" and _unit_of(line["unit"]) == "EA" else ""


def _unit_of(unit: str) -> str:
    return UNITS.get(re.sub(r"[\s.]", "", unit.lower()), unit.upper())


def _line_heads(description: str) -> set[str]:
    """What a schedule line is of: the last telling word of each part. "Drywall hang and finish" is drywall."""
    heads = set()
    for part in re.split(r"[,/&+():;]|\s-\s|\band\b|\s–\s", _joined_pairs(description)):
        front = re.split(r"\b(?:in|at|for|per|to|from|with)\b", part)[0]
        stems = [s for s in _stems(front) if s not in STOP and s not in GENERIC and s not in PLACE.values() and len(s) > 1]
        if stems:
            heads.add(stems[-1])
            if re.search(r"\b(?:of)\b", front):
                heads.add(stems[0])
    return heads


def read_day(text: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """A draft of the New job record form from free text. Pure: saves nothing, asks nothing.

    context (every key optional): today "YYYY-MM-DD", the person's own day; members [{id, name}];
    me, the id of the member speaking; lines [{id, description, unit, lump_sum, qty_milli, done_milli,
    left_milli}]; change_orders [{id, number, title}]; clients [names]; jobs [{id, name, address,
    code, client}]; job_id, the job picked. context_for builds it.

    The draft: day, weather, weather_note, photos and notes are {value, from, confidence, why?} or
    None. Lists, each row with from, confidence and why?: crew {name, member_id, hours, candidates?},
    quantities {line_id, qty, to_date, candidates?} (line_id "" when several lines fit: said is the
    figure and each candidate says what it would put in its box), materials {text}, deliveries
    {supplier, number, what}, co_work {co_id, description, hours, candidates?}, conversations {text},
    inspections {who, outcome}, punch {text}. jobs is the open jobs the text names, {job_id, name,
    from, by}, and other_job says they don't include the one picked. said is the text itself."""
    context = context or {}
    text = unicodedata.normalize("NFC", str(text or "")[:MAX_WORDS_TEXT])   # "é" as one letter, however it was typed
    out = _Reader(text, context).read()
    out["other_job"] = bool(out["jobs"]) and context.get("job_id", "") not in {j["job_id"] for j in out["jobs"]}
    return out
