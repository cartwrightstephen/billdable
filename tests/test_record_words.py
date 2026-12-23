"""Tell us about the day (domain/record_words.py): free text into a draft of the New job record form.

SAYINGS is the table of example sentences: what someone says, and what each part of the draft must
be. A part that isn't named must be empty, so a sentence can't fill in something it never said."""

import json
import re
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import domain
import server
import sov
from domain import record_words
from domain.record_words import context_for, read_day
from test_accounts import PASSWORD, ServerCase
from test_money import new_job, new_state
from test_sov import sov_job


def line(key, description, unit, qty, done=0):
    """A schedule line; done is a lump sum's %, else the quantity recorded before."""
    lump = unit == "LS"
    total, before = (1000, done * 10) if lump else (qty * 1000, done * 1000)
    return {"id": key, "description": description, "unit": unit, "lump_sum": lump, "qty_milli": total, "done_milli": before, "left_milli": total - before}


# Tuesday, December 22, 2026.
CONTEXT = {
    "today": "2026-12-22", "me": "u1",
    "members": [{"id": "u1", "name": "Yusuf Erkli"}, {"id": "u2", "name": "Stephen Cartwright"}, {"id": "u3", "name": "Ben Ross"}, {"id": "u4", "name": "Jack Hill"}],
    "lines": [line("demo", "Demolition", "LS", 1, 50), line("wc", "Water closets", "EA", 2), line("ksink", "Kitchen sink", "EA", 1), line("bsink", "Bathroom sinks", "EA", 3),
              line("dw", "Drywall hang and finish", "SF", 1200, 200), line("tile", "Bathroom tile", "LS", 1, 20), line("wire", "Rough-in wiring", "LF", 900),
              line("paint", "Interior painting", "SF", 3000), line("door", "Interior doors", "EA", 6), line("light", "Recessed lights", "EA", 12), line("frame", "Framing", "LS", 1)],
    "change_orders": [{"id": "co1", "number": "1", "title": "Extra outlet in garage"}, {"id": "co2", "number": "2", "title": "Move vanity plumbing"}],
    "clients": ["Dana Ellison", "Ellison Residential"],
    "jobs": [{"id": "j1", "name": "Oak Street kitchen", "address": "410 Oak St, Atlanta", "client": "Ellison Residential"},
             {"id": "j2", "name": "Ponce bath", "address": "88 Ponce De Leon Ave", "client": "Ponce Property Co."},
             {"id": "j3", "name": "Decatur addition", "address": "12 Church St", "client": "Northline GC"}],
    "job_id": "j1",
}

# Short forms of what the draft must hold. A trailing "?" is confidence "check".
#   crew "Name hours", * for a team member; qty "line figure" (% for done to date) or "?a|b figure" for candidates.
ME, STE, BEN, JACK = "Yusuf Erkli*", "Stephen Cartwright*", "Ben Ross*", "Jack Hill*"
SAYINGS = [
    # people and hours
    ("Stephen 8 hours", {"crew": [f"{STE} 8"]}),
    ("Ben and Jack worked 8 each", {"crew": [f"{BEN} 8", f"{JACK} 8"]}),
    ("me 6", {"crew": [f"{ME} 6"]}),
    ("I worked 8", {"crew": [f"{ME} 8"]}),
    ("two guys for four hours", {"crew": ["Worker 1 4?", "Worker 2 4?"]}),
    ("crew of 3, 8 hours", {"crew": ["Worker 1 8?", "Worker 2 8?", "Worker 3 8?"]}),
    ("Steven worked eight and a half hours", {"crew": [f"{STE} 8.5?"]}),
    ("Stephen Cartwright 7.5 hrs", {"crew": [f"{STE} 7.5"]}),
    ("Jose 4 hours", {"crew": ["Jose 4?"]}),
    ("Mike 8 hrs, Tony 8 hrs, Jose Martinez 4 hrs", {"crew": ["Mike 8?", "Tony 8?", "Jose Martinez 4?"]}),
    ("the plumber was here 3 hours", {"crew": ["Plumber 3?"]}),
    ("Ben from 7 to 3:30", {"crew": [f"{BEN} 8.5?"]}),
    ("stephen started at 7 and left at 3:30", {"crew": [f"{STE} 8.5?"]}),
    ("half day for me", {"crew": [f"{ME} 4?"]}),
    ("8 hours each for Ben and Jack", {"crew": [f"{BEN} 8", f"{JACK} 8"]}),
    ("Ben and Jack 16 hours total", {"crew": [f"{BEN} 8?", f"{JACK} 8?"]}),
    ("Stephen/Ben/Jack 8 hrs", {"crew": [f"{STE} 8", f"{BEN} 8", f"{JACK} 8"]}),
    ("Stephen and Ben were here", {"crew": [f"{STE} ?", f"{BEN} ?"]}),
    ("we worked 8 hours", {"crew": [f"{ME} 8?"]}),
    ("Ben left at noon", {}),
    ("Ben showed up late", {}),
    ("jack didn't show up", {}),
    ("drywall 8 hours", {}),
    ("cleanup took 3 hours", {}),
    ("me and ben 8 and 6", {"crew": [f"{ME} 8?", f"{BEN} 6?"]}),
    ("Stephen and his brother worked 8 hours", {"crew": [f"{STE} 8", "Brother 8?"]}),
    # days
    ("yesterday Ben 8 hours", {"day": "2026-12-21", "crew": [f"{BEN} 8"]}),
    ("Monday 8 hrs me, 8 hrs Stephen, 6 hrs Ben", {"day": "2026-12-21", "crew": [f"{ME} 8", f"{STE} 8", f"{BEN} 6"]}),
    ("Nov 3 hung drywall", {"day": "2026-11-03"}),
    ("on the 30th we set two toilets", {"day": "2026-11-30", "qty": ["wc 2"]}),
    ("last friday we set two toilets", {"day": "2026-12-18", "qty": ["wc 2"]}),
    ("On the 2nd floor we hung 3 doors", {"qty": ["door 3"]}),
    ("inspector booked for Thursday", {}),
    ("12/15 Stephen 8hrs", {"day": "2026-12-15?", "crew": [f"{STE} 8"]}),
    ("11/3 hung drywall and on 11/4 Ben 8 hours", {"day": "2026-11-03?", "crew": [f"{BEN} 8?"]}),
    # weather
    ("it rained until 10", {"weather": "Rain"}),
    ("yesterday it was cold and windy", {"day": "2026-12-21", "weather": "Wind?"}),
    ("weather was nice", {"weather": "Clear"}),
    ("it poured all day", {"weather": "Rain"}),
    ("no rain today", {"day": "2026-12-22"}),
    ("poured 12 yards of concrete", {}),
    ("installed rain gutters", {}),
    ("hot water heater installed", {}),
    ("clear coat on the floors", {}),
    ("storm drain installed", {}),
    # work and quantities
    ("installed 2 sinks", {"qty": ["?ksink|bsink 2"]}),
    ("installed two bathroom sinks", {"qty": ["bsink 2"]}),
    ("installed 2 kitchen sinks", {"qty": ["ksink 2?"]}),
    ("hung 400 sf of drywall", {"qty": ["dw 400"]}),
    ("hung four hundred and fifty square feet of sheetrock", {"qty": ["dw 450"]}),
    ("hung 200 feet of drywall", {"qty": ["dw 200?"]}),
    ("hung 12 sheets of drywall", {"qty": ["dw ?"]}),
    ("installed 5/8 drywall 300 sf in the hall", {"qty": ["dw 300"]}),
    ("bathroom tile about 60 percent done", {"qty": ["tile 60%?"]}),
    ("60% of the tile is done", {"qty": ["tile 60%"]}),
    ("tile is 10 percent done", {"qty": ["tile %?"]}),
    ("demo is finished", {"qty": ["demo 100%?"]}),
    ("a toilet was installed", {"qty": ["wc 1"]}),
    ("set the toilet", {"qty": ["wc 1?"]}),
    ("Set toilets (2)", {"qty": ["wc 2"]}),
    ("three commodes set", {"qty": ["wc 3?"]}),
    ("ran 120 feet of wire and hung 3 doors", {"qty": ["wire 120", "door 3"]}),
    ("pulled 300' of romex", {"qty": ["wire 300"]}),
    ("wiring is half done", {"qty": ["wire 450?"]}),
    ("painted 300 square feet of ceiling", {"qty": ["paint 300?"]}),
    ("installed a light in the kitchen", {"qty": ["light 1?"]}),
    ("installed four can lights and two switches", {"qty": ["light 4?"]}),
    ("installed 7 doors", {"qty": ["door 7?"]}),
    ("hung 100 sf of drywall then hung 200 sf of drywall", {"qty": ["dw 300?"]}),
    ("got the drywall up in the bathroom", {}),
    ("removed 2 toilets", {}),
    ("we couldn't install the toilet, waiting on parts", {}),
    ("need 3 more doors", {}),
    ("installed 6 thermostats", {}),
    # deliveries and materials
    ("got the toilet delivered", {"deliveries": ["||the toilet"]}),
    ("ABC Supply delivered 30 sheets of drywall ticket 1042", {"deliveries": ["ABC Supply|1042|30 sheets of drywall"]}),
    ("delivery from Ferguson, two toilets", {"deliveries": ["Ferguson||two toilets"]}),
    ("2 pallets of tile delivered by Floor and Decor", {"deliveries": ["Floor and Decor||2 pallets of tile"]}),
    ("the toilets didn't arrive", {}),
    ("toilets will be delivered tomorrow", {}),
    ("picked up 12 sheets of plywood from Home Depot", {"materials": ["12 sheets of plywood from Home Depot"]}),
    ("used 3 tubes of caulk", {"materials": ["3 tubes of caulk"]}),
    # change orders
    ("Ben 3 hours for the owner's extra outlet", {"crew": [f"{BEN} 3"], "co": ["co1 3"]}),
    ("Ben 3 hours on change order 2", {"crew": [f"{BEN} 3"], "co": ["co2 3"]}),
    ("worked on change order 5", {"co": [" ?"]}),
    ("extra work for the owner adding a gas line 4 hours", {"co": [" 4?"]}),
    ("got 3 extra sheets of plywood", {}),
    # the client
    ("the owner asked me to move the vanity", {"talk": ["the owner asked me to move the vanity"]}),
    ("Dana wants the vanity moved", {"talk": ["Dana wants the vanity moved"]}),
    ("Mrs. Ellison asked about the schedule", {"talk": ["Mrs. Ellison asked about the schedule"]}),
    ("spoke with Dana, she wants white grout", {"talk": ["spoke with Dana, she wants white grout"]}),
    ("the owner said we installed 2 toilets wrong", {"talk": ["the owner said we installed 2 toilets wrong"]}),
    ("architect wants the outlet moved", {"talk": ["architect wants the outlet moved?"]}),
    # inspections
    ("electrical rough-in passed", {"insp": ["|electrical rough-in passed"]}),
    ("city inspector failed us on the nail plates", {"insp": ["City inspector|city inspector failed us on the nail plates"]}),
    ("rough in inspection didn't pass", {"insp": ["|rough in inspection didn't pass"]}),
    ("framing inspection passed and plumbing inspection failed", {"insp": ["|framing inspection passed", "|plumbing inspection failed"]}),
    ("the plumbing needs to pass inspection before we close the walls", {}),
    # photos and punchlist
    ("took photos of the plumbing", {"photos": "the plumbing?"}),
    ("add to the punch list touch up paint in hall", {"punch": ["touch up paint in hall?"]}),
    # run-on dictation, no punctuation
    ("stephen 8 hours ben 6 hours rained till ten installed two bathroom sinks got the toilet delivered owner asked me to move the vanity and wants a second outlet electrical rough in passed",
     {"crew": [f"{STE} 8", f"{BEN} 6"], "weather": "Rain", "qty": ["bsink 2"], "deliveries": ["||the toilet"],
      "talk": ["owner asked me to move the vanity and wants a second outlet"], "insp": ["|electrical rough in passed"]}),
    ("alright so stephen eight hours me nine hours jack four hours we hung like three hundred fifty square feet of drywall tile in the bathroom is about forty percent done "
     "picked up grout from home depot the owner came by and asked if we can add an outlet in the garage told her thats a change order weather was nice",
     {"crew": [f"{STE} 8", f"{ME} 9", f"{JACK} 4"], "weather": "Clear", "qty": ["dw 350?", "tile 40%?"], "materials": ["grout from home depot"],
      "talk": ["the owner came by and asked if we can add an outlet in the garage told her thats a change order"]}),
    ("so today me and ben and jack were on site from seven to three thirty we hung about four hundred square feet of drywall in the kitchen and set the two toilets um the tile guy showed up at noon",
     {"day": "2026-12-22", "crew": [f"{ME} 8.5?", f"{BEN} 8.5?", f"{JACK} 8.5?"], "qty": ["dw 400?", "wc 2"]}),
    ("okay so monday it was raining all morning stephen did eight hours ben did six installed three interior doors and the lumber got delivered from abc supply also the super said we need to be out by friday",
     {"day": "2026-12-21", "weather": "Rain", "crew": [f"{STE} 8", f"{BEN} 6"], "qty": ["door 3"], "deliveries": ["abc supply||the lumber"], "talk": ["the super said we need to be out by friday"]}),
    # the founders' own example (the walkthrough)
    ("a toilet was installed, a sink was installed, and we cleared up all of the tiles on the bathroom on the 30th of November",
     {"day": "2026-11-30", "qty": ["wc 1", "?ksink|bsink 1"]}),
    # a page of a diary, as read off a photo
    ("Date: 11/3/26\nCrew: Stephen 8, Ben 8, Jack 4\nWeather: clear\nMaterials: 12 sheets plywood, screws\nDeliveries: 2 toilets from Ferguson\nWork: Hung 400 SF\ndrywall. Set 2 WCs",
     {"day": "2026-11-03", "crew": [f"{STE} 8", f"{BEN} 8", f"{JACK} 4"], "weather": "Clear", "materials": ["12 sheets plywood, screws"], "deliveries": ["Ferguson||2 toilets"], "qty": ["dw 400", "wc 2"]}),
]


def short(draft):
    """A draft in the table's short forms, only the parts that hold something."""
    c = lambda r: "" if r["confidence"] == "sure" else "?"
    out = {
        "day": draft["day"] and draft["day"]["value"] + c(draft["day"]), "weather": draft["weather"] and draft["weather"]["value"] + c(draft["weather"]),
        "crew": [f"{r['name']}{'*' if r['member_id'] else ''} {r['hours']}{c(r)}" for r in draft["crew"]],
        "qty": [f"{r['line_id']} {r['qty']}{'%' if r['to_date'] else ''}{c(r)}" if r["line_id"] else f"?{'|'.join(x['line_id'] for x in r['candidates'])} {r['said']}" for r in draft["quantities"]],
        "materials": [r["text"] + c(r) for r in draft["materials"]],
        "deliveries": [f"{r['supplier']}|{r['number']}|{r['what']}{c(r)}" for r in draft["deliveries"]],
        "co": [f"{r['co_id']} {r['hours']}{c(r)}" for r in draft["co_work"]],
        "talk": [r["text"] + c(r) for r in draft["conversations"]],
        "insp": [f"{r['who']}|{r['outcome']}{c(r)}" for r in draft["inspections"]],
        "photos": draft["photos"] and draft["photos"]["value"] + c(draft["photos"]), "punch": [r["text"] + c(r) for r in draft["punch"]],
    }
    return {k: v for k, v in out.items() if v}


def rows(draft):
    for value in draft.values():
        for row in value if isinstance(value, list) else [value]:
            if isinstance(row, dict) and "from" in row and "confidence" in row:
                yield row


class SayingTests(unittest.TestCase):
    maxDiff = None

    def test_every_saying_reads_as_the_table_says(self):
        self.assertGreaterEqual(len(SAYINGS), 60)
        for said, want in SAYINGS:
            with self.subTest(said=said):
                self.assertEqual(short(read_day(said, CONTEXT)), want)

    def test_every_value_says_the_words_it_came_from_and_a_check_says_why(self):
        for said, _ in SAYINGS:
            for row in rows(read_day(said, CONTEXT)):
                with self.subTest(said=said, row=row):
                    self.assertIn(row["confidence"], ("sure", "check"))
                    for words in row["from"].split(" … "):
                        if not re.search(r"\. ", words):   # the Diary joins pieces with a full stop
                            self.assertIn(words, said)
                    if row["confidence"] == "check":
                        self.assertTrue(row.get("why"))

    def test_no_words_are_dropped(self):
        for said, _ in SAYINGS:
            draft = read_day(said, CONTEXT)
            kept = " ".join(r["from"] for r in rows(draft)).lower()
            lost = [w for w in re.findall(r"[a-z]{3,}|\d+", said.lower()) if w not in kept and w not in record_words.STOP and w not in record_words.LABELS]
            self.assertEqual(lost, [], said)
            self.assertTrue(draft["notes"]["value"], "a record's details need a Diary entry")

    def test_what_is_not_understood_goes_to_the_diary_as_said(self):
        draft = read_day("Ben 8 hours. The zoning board kerfuffle dragged on.", CONTEXT)
        self.assertEqual(draft["notes"]["value"], "The zoning board kerfuffle dragged on")

    def test_an_ambiguous_match_is_never_sure_and_names_its_candidates(self):
        q = read_day("installed 2 sinks", CONTEXT)["quantities"][0]
        self.assertEqual((q["line_id"], q["qty"], q["confidence"]), ("", "", "check"))
        self.assertEqual([(c["line_id"], c["qty"], c.get("why", "")) for c in q["candidates"]], [("ksink", "2", "More than the 1 EA left on this line"), ("bsink", "2", "")])
        two_bens = {**CONTEXT, "members": [{"id": "a", "name": "Ben Ross"}, {"id": "b", "name": "Ben Hale"}]}
        row = read_day("Ben 8 hours", two_bens)["crew"][0]
        self.assertEqual((row["member_id"], row["confidence"], row["candidates"]), ("", "check", ["Ben Ross", "Ben Hale"]))
        self.assertEqual(read_day("Ben Hale 8 hours", two_bens)["crew"][0]["member_id"], "b")

    def test_which_job(self):
        for said, named, other in (("at the Ponce job installed 2 toilets", ["j2"], True), ("worked at the Decatur addition today", ["j3"], True),
                                   ("we were at 88 ponce de leon", ["j2"], True), ("Oak Street kitchen Ben 8 hours", ["j1"], False),
                                   ("Ellison Residential called", ["j1"], False), ("moved oak trim to the kitchen", [], False),
                                   ("left Oak Street kitchen for Ponce bath", ["j1", "j2"], False)):
            draft = read_day(said, CONTEXT)
            self.assertEqual(([j["job_id"] for j in draft["jobs"]], draft["other_job"]), (named, other), said)

    def test_empty_odd_and_long_text_never_fails_or_stalls(self):
        for text in ("", "   \n\n", "🙂", "((((", "9" * 4000 + " sinks installed", "tile 1/0 0/5", "Feb 30 ben 8", "a " * 2500, "1 " * 2500, "ben and " * 620,
                     "stephen " * 620, "drywall 300 sf " * 330, "is 50 percent " * 350, "two hundred and " * 300, "\n" * 5000):
            began = time.monotonic()
            read_day(text, CONTEXT)
            read_day(text)
            self.assertLess(time.monotonic() - began, 10, text[:20])


class LettersAndDigitsTests(unittest.TestCase):
    def test_a_raised_two_is_no_day_of_the_month(self):
        self.assertEqual(short(read_day("hung 400 ft² of drywall", CONTEXT)), {"qty": ["dw 400"]})
        for text in ("on the ² we set it", "①", "٣ toilets", "½", "Ⅷ hours"):
            read_day(text, CONTEXT)

    def test_a_vulgar_fraction_is_part_of_its_number(self):
        self.assertEqual(short(read_day("Ben 8½ hours", CONTEXT)), {"crew": [f"{BEN} 8.5"]})

    def test_names_with_accents_match_with_and_without(self):
        team = {**CONTEXT, "members": [{"id": "a", "name": "José Ramírez"}]}
        for said in ("José 8 hours", "Jose Ramirez 8 hours", "JOSE\u0301 8 hours"):
            self.assertEqual([(r["member_id"], r["hours"], r["confidence"]) for r in read_day(said, team)["crew"]], [("a", "8", "sure")], said)

    def test_a_verb_before_a_number_starts_its_own_clause(self):
        self.assertEqual(short(read_day("removed 300 sf of drywall and hung 100 sf of drywall", CONTEXT)), {"qty": ["dw 100"]})


class ContextTests(unittest.TestCase):
    def test_the_context_from_a_company_and_the_draft_saves(self):
        state = new_state()
        job = sov_job(state)
        context = context_for(state, job, [{"id": "u-1", "name": "Ana Cruz"}], "u-1", domain.local_today())
        self.assertEqual([l["description"] for l in context["lines"]], ["Rough-in wiring", "Panel and feeders"])
        self.assertEqual((context["lines"][0]["left_milli"], context["lines"][1]["lump_sum"]), (400_000, True))
        said = "me 8 hours ran 40 ea of rough-in wiring panel is 25 percent done"
        draft = read_day(said, context)
        domain.save_job_record(state, job["id"], draft["notes"]["value"], "Ana", {
            "today": domain.local_today(), "said": said,
            "sections": {"quantities": [{k: q[k] for k in ("line_id", "qty", "to_date")} for q in draft["quantities"]]},
            "entries": [{"section": "time_sheets", "row": 0, "crew": draft["crew"]}]}, gate_over=True)
        self.assertEqual([sov.field_total(l) for l in sov.lines(job)], [40_000, 250])
        self.assertEqual(state["daily_records"][-1]["said"], said)

    def test_with_no_job_picked_there_are_no_lines(self):
        state = new_state()
        new_job(state)
        context = context_for(state, None)
        self.assertEqual((context["lines"], context["job_id"], len(context["jobs"])), ([], "", 1))


class SaidTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.job = sov_job(self.state)

    def test_what_was_said_stays_on_the_record_through_an_edit(self):
        domain.save_job_record(self.state, self.job["id"], "Framed", "Ana", {"today": domain.local_today(), "said": "uh we framed"})
        rec = self.state["daily_records"][-1]
        self.assertEqual(rec["said"], "uh we framed")
        domain.update_job_record(self.state, self.job["id"], rec["id"], "Framed the closet", "Ana", {"said": "something else"})
        self.assertEqual((rec["notes"], rec["said"]), ("Framed the closet", "uh we framed"))
        note = next(r for r in self.job["records"] if r.get("daily_record_id") == rec["id"])["note"]
        self.assertNotIn("uh we", note, "the words are for the team, not the note that can go out with a pay app")

    def test_said_needs_a_diary_entry_and_has_a_limit(self):
        for notes, said, field in (("", "uh we framed", "notes"), ("x", "a" * 5001, "said")):
            with self.assertRaises(domain.GateError) as ctx:
                domain.save_job_record(self.state, self.job["id"], notes, "Ana", {"today": domain.local_today(), "said": said})
            self.assertIn(field, ctx.exception.fields)


class RouteTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.email = f"words-{time.monotonic_ns()}@example.com"
        self.cookie, _ = self.signup(self.email)
        res, st = self.request("POST", "/api/jobs", {"name": "Oak job", "address": "1 Oak St", "customer": "Oak Owner", "client_type": "owner", "approver": "Lou Vance",
                                                    "phone": "(404) 555-0100", "ap_email": "lou@example.com", "contract_cents": 100000}, cookie=self.cookie)
        self.assertEqual(res.status, 200, st)
        self.job = st["jobs"][-1]["id"]

    def ask(self, cookie=True, headers=None, **body):
        return self.request("POST", "/api/record-words", {"job_id": self.job, "text": "me 8 hours", **body}, cookie=self.cookie if cookie else None, headers=headers)

    def test_it_answers_with_a_draft_and_saves_nothing(self):
        company = auth.user_by_email(self.email)["company_id"]
        before = json.dumps(server.company_state(company), sort_keys=True, default=str)
        res, data = self.ask()
        self.assertEqual(res.status, 200, data)
        self.assertEqual([(r["name"], r["hours"]) for r in data["draft"]["crew"]], [("Pat Pine", "8")])
        self.assertEqual(json.dumps(server.company_state(company), sort_keys=True, default=str), before)

    def test_who_and_what_is_refused(self):
        self.assertEqual(self.ask(cookie=False)[0].status, 401)
        self.assertEqual(self.ask(headers={"Origin": "https://elsewhere.example"})[0].status, 403)
        self.assertEqual(self.ask(text="a" * 5001)[0].status, 400)
        self.assertEqual(self.ask(text=["me"])[0].status, 400)
        res, data = self.ask(text="  ")
        self.assertEqual((res.status, list(data["fields"])), (409, ["said"]))
        self.assertEqual(self.ask(job_id="not-a-job")[0].status, 409)
        with unittest.mock.patch.dict(domain.profiles.JOB_ACTION_PERMS, {"daily-record": "manage_jobs"}):
            company = auth.user_by_email(self.email)["company_id"]
            field = auth.create_user("field-" + self.email, PASSWORD, "Fay Field", company, role="member")
            state = server.company_state(company)
            may = domain.profiles.may_take(field, "daily-record", state)
            res, _ = self.request("POST", "/api/record-words", {"job_id": self.job, "text": "me 8"}, cookie="duracash_session=" + auth.create_session(field))
            self.assertEqual(res.status, 200 if may else 403)
            self.assertFalse(may, "the job record's own permission decides")


if __name__ == "__main__":
    unittest.main()
