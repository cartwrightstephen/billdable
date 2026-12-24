"""Every way one payment is recorded, by every way the next one comes in (Dec 24): how the first was
recorded x how the second arrives x the reference on each x where x how many days apart. Each cell is
judged twice. When the two are one payment, it is never recorded twice without a question, a line that
names the first, or a reason in CANT_TELL. When they are two, both can always be recorded.
GRID_OUT=file writes what a person sees in every cell where nothing recorded tells them apart."""

import os
import pickle
import sys
import unittest
from collections import Counter
from datetime import date, timedelta
from itertools import product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import server
import sov
from domain import samepay
from test_money import new_job, send_open
from test_payment_ledger import FULL, Ledger

HALF = 180_000
FIRST = ("typed", "file", "read", "sync", "again", "retainage", "earlier dated", "earlier undated", "totals dated", "totals undated")
SECOND = ("typed", "file", "file, memo", "read", "sync", "again", "retainage", *(TIGHT := ("file, too much", "read, too much", "file, two named")))   # TIGHT: rows that name a pay app and are not ticked for it
PLACES = ("same pay app", "other pay app", "other job")
DAYS = (0, 3, 7, 10, 20, 40)
REFS = {"same number": ("2207", "2207"), "one-digit slip": ("2207", "2270"), "next number": ("2207", "2208"), "different number": ("2207", "8834"),
        "number, then a word": ("2207", "ACH"), "number, then blank": ("2207", ""), "a word, then a number": ("ACH", "2207"), "the same word": ("ACH", "ACH"),
        "another word": ("ACH", "wire"), "a word, then blank": ("ACH", ""), "blank, then a number": ("", "2207"), "blank, then a word": ("", "ACH"), "blank": ("", "")}
DAY = date(2026, 10, 5)

# Where the two can be one payment and nothing says so: why, and what the person sees is a plain "recorded".
CANT_TELL = {
    "a month": "The same amount more than 20 days apart, with no number the same, is what equal monthly draws look like.",
    "two numbers": "Two whole check numbers on two pay apps are what two checks look like, the next one in the book too.",
    "QuickBooks' id": "QuickBooks has them as two payments, each with its own id.",
    "after": "Totals to date say nothing of a payment dated after they were paid, or, with no date paid, after the pay app it is for went out.",
    "a month after": "More than 45 days after the period of an earlier pay app entered with no date paid, it is what the next draw looks like.",
}


class PaymentGridTests(Ledger):
    kept = {}   # each starting ledger, built once

    def ledger(self, first, place, ref, cents, came, comes, second):
        """The first payment recorded, and the pay app the second is for."""
        key = (first, place, ref, cents, came, comes if first in FIRST[5:] else "", second == "retainage")
        if key not in self.kept:
            n = self.world(first, place)
            if second == "retainage":
                n = self.with_retainage(place)
            self.put(first, 0, cents, ref, came.isoformat())
            if n is None:
                n = self.next_app(first, place, comes)
            self.kept[key] = pickle.dumps((self.state, self.jobs, self.apps, n, self.client, self.clock.at))
        self.state, self.jobs, self.apps, n, self.client, self.clock.at = pickle.loads(self.kept[key])
        self.job, self.id = self.jobs[0], self.jobs[0]["id"]
        return n

    def world(self, first, place):
        """The pay apps, and which one the second payment is for. The first is on self.apps[0], or is none's."""
        self.start(2, 2) if first not in ("retainage", "earlier dated", "earlier undated", "totals dated", "totals undated") else self.start(1, 1)
        if first == "retainage":
            job = new_job(self.state, contract=9_000_000, retainage=10, name="Oak bath")
            domain.record_progress(self.state, job["id"], 4_000_000)
            big = send_open(self.state, job)
            domain.match_payment(self.state, job["id"], big["amount_cents"], "1001", "Ana", invoice_id=big["id"], received_on="2026-04-01")
            self.source = (job, None)
        elif first.startswith(("earlier", "totals")):
            job = new_job(self.state, contract=4_000_000, retainage=10, name="Oak bath")
            self.source = (job, None)
        else:
            self.source = self.apps[0]
            return {"same pay app": 0, "other pay app": 1, "other job": 2}[place]
        self.jobs.append(job)
        return None

    def put(self, how, _n, cents, ref, day):
        """The first payment, recorded in one of the ways. day: the day it came in."""
        job, inv = self.source
        if how == "typed":
            self.type(0, cents, ref, day)
        elif how == "file":
            domain.match_payment(self.state, job["id"], cents, ref, "Ana", invoice_id=inv["id"], received_on=day, separate=False, path="apply")
        elif how == "read":
            domain.match_payment(self.state, job["id"], cents, ref or "QBO 1", "Ana", invoice_id=inv["id"], received_on=day, qbo_payment_id="1", qbo_total_cents=cents, separate=False, path="apply")
        elif how == "sync":
            self.assertEqual(len(self.sync(self.qb("1", ref, day, (0, cents)))["recorded"]), 1)
        elif how == "again":
            self.type(0, cents, ref, day)
            self.off(0)
            domain.record_payment_again(self.state, job["id"], job["payments_taken_off"][-1]["id"], "Sam")
        elif how == "retainage":
            self.clock.at = self.clock.at.fromisoformat(f"{day}T15:00:00+00:00")
            domain.record_retainage_payment(self.state, job["id"], cents, ref, "Ana", separate=False)
        else:   # days are counted from the day paid, or from the end of the period
            n = 2 if how.startswith("totals") else 1
            body = {"number": str(n), "period_to": day, "paid": str(cents * n // 100), "paid_on": day if how.endswith(" dated") else "",
                    "lines": {(sov.lines(job) or [{"id": "contract"}])[0]["id"]: {"to_date": str(4000 * n)}}}
            domain.import_earlier_payapps(self.state, job["id"], {"summary": body} if n == 2 else {"payapps": [body]}, "Ana")

    def next_app(self, first, place, day):
        """The pay app the second one is for, after what isn't on a pay app of its own: sent before that day's month."""
        job = self.source[0] if place == "other pay app" else self.jobs[0]
        if place == "other job":
            return 0
        domain.record_sov_progress(self.state, job["id"], {sov.lines(job)[0]["id"]: "0.3" if first.startswith("totals") else "0.2"}) if first != "retainage" else domain.record_progress(self.state, job["id"], 4_400_000)
        send_open(self.state, job)
        inv = job["invoices"][-1]
        self.assertEqual(inv["amount_cents"], FULL)
        inv["qbo"], inv["sent_on"] = {"invoice_id": "990"}, "2026-10-01"
        self.apps.append((job, inv))
        return len(self.apps) - 1

    def arrive(self, how, n, cents, ref, day, ids_same):
        """What happens to the second: "asked", "said", "named", "noted", "known" or "recorded", with the words."""
        job, inv = self.apps[n]
        pid = "1" if ids_same else "2"
        before = self.total()
        if how in ("typed", "retainage", "again"):
            try:
                if how == "typed":
                    self.type(n, cents, ref, day)
                elif how == "again":
                    domain.record_payment_again(self.state, job["id"], self.gone, "Sam")
                else:
                    self.clock.at = self.clock.at.fromisoformat(f"{day}T15:00:00+00:00")
                    domain.record_retainage_payment(self.state, job["id"], cents, ref, "Ana", separate=False)
            except domain.GateError as exc:
                self.assertTrue(exc.extra.get("same_payment") or how == "again" and "already recorded" in str(exc), exc)
                return "asked" if exc.extra.get("same_payment") else "known", str(exc)
            return "recorded", ""
        if how == "sync":
            report = self.sync(self.qb(pid, ref, day, (n, cents)))
            return ("said", report["problems"][0]["error"]) if report["problems"] else ("recorded", "") if self.total() > before else ("known", "")
        if how.endswith("too much"):   # a part of it is paid already
            self.type(n, 100_000, "9911", "2026-03-02", separate=True)
            before = self.total()
        memo = "" if how == "file" else inv["number"]
        if how == "file, two named":
            other = next((i for k, (_j, i) in enumerate(self.apps) if k != n and i is not self.source[1]), None)
            if not other:   # a third job of the client's
                third = new_job(self.state, contract=4_000_000, retainage=10, name="Fir deck")
                domain.record_progress(self.state, third["id"], 1_000_000)
                other = send_open(self.state, third)
            memo += f" {other['number']}"
        (self.row,) = self.read(self.qb(pid, ref, day, (n, cents))) if how.startswith("read") else self.rows((day, ref, cents, memo))
        row = self.row
        if row["status"] == "already recorded":
            return "known", row["reason"]
        if how in TIGHT and row["status"] == ("pick one" if how == "file, two named" else "too much"):
            to = row.get("split") or next(c for c in row["candidates"] if c["invoice_id"] == inv["id"])
            self.record({**row, "amount_cents": min(cents, to["owed_cents"])}, to)   # as the page does it, and nothing is asked
            self.assertGreater(self.total(), before)
            return ("noted", row["also"]) if row.get("also") else ("recorded", "")
        if row["status"] != "match":
            return "named" if "already" in row["reason"] or "paid to date" in row["reason"] else "not ticked", row["reason"]
        try:
            self.record(row)
        except domain.GateError as exc:
            self.assertTrue(exc.extra.get("same_payment"), exc)
            return "asked", str(exc)
        return ("noted", row["reason"]) if "Untick this one if it is the same money" in row["reason"] else ("recorded", "")

    def total(self):
        return sum(p["amount_cents"] for j in self.state["jobs"] for key in ("payments", "retainage_payments") for p in j.get(key) or [])

    def as_another(self, how, n, cents, ref, day, got):
        """A person says they are two, the way each question offers. The second is recorded, whatever was asked."""
        job, inv = self.apps[n]
        if how == "typed":
            self.type(n, cents, ref, day, separate=True)
        elif how == "again":
            domain.record_payment_again(self.state, job["id"], self.gone, "Sam", separate=True)
        elif how == "retainage":
            domain.record_retainage_payment(self.state, job["id"], cents, ref, "Ana", separate=True)
        elif how == "sync":
            self.assertIn("record this one with Record a payment", got[1])
            self.type(n, cents, ref, day, separate=True)
            report = self.sync(self.qb("2", ref, day, (n, cents)))
            self.assertEqual((report["problems"], report["recorded"]), ([], []), "the next sync knows it")
        else:
            pick = next(c for c in self.row["candidates"] if c["invoice_id"] == inv["id"])
            self.record({**self.row, "told": True, "amount_cents": min(cents, pick["owed_cents"])}, pick)
            return min(cents, pick["owed_cents"])
        return cents

    def cells(self):
        for first in FIRST:
            own = first in ("retainage", "earlier dated", "earlier undated", "totals dated", "totals undated")
            for second in SECOND:
                if second == "retainage" and own:
                    continue   # no retainage is open there; two of the same are in the tests below
                for place in PLACES[1:] if own or second in ("retainage", *TIGHT) else PLACES:
                    for refs in REFS if not first.startswith(("earlier", "totals")) else ("blank, then a number", "blank, then a word", "blank"):
                        for days in DAYS + ((60,) if first.endswith("undated") else ()):
                            for late_first in (False, True) if days and second in ("sync", "file", "file, memo", "read", *TIGHT) else (False,):
                                yield first, second, place, refs, days, late_first

    def why(self, cell, ids_same):
        """The reason nothing can be said in this cell, or None: it has to be."""
        first, second, place, refs, days, late_first = cell
        books = second in ("read", "sync", "read, too much")
        if first in ("read", "sync") and books and not ids_same:
            return "QuickBooks' id"
        number, word = refs == "same number", refs in ("different number", "next number")
        if first.startswith("totals"):
            return "after" if not late_first and days and not (first.endswith("undated") and days <= 45) or first.endswith("undated") and not late_first else None
        if first == "earlier undated":
            return "a month after" if days > 45 else None
        if days > 20 and not number:
            return "a month"
        if word and place != "same pay app" and second != "file":
            return "two numbers"
        return None

    def test_every_cell(self):
        counts, silent, wrong = Counter(), {}, []
        for cell in self.cells():
            first, second, place, refs, days, late_first = cell
            for ids_same in (True, False) if first in ("read", "sync") and second in ("read", "sync") and place == "same pay app" and refs in ("same number", "the same word", "blank") and not days else (False,):
                one, two = REFS[refs]
                cents = HALF if place == "same pay app" else FULL
                came, comes = (DAY + timedelta(days=days), DAY) if late_first else (DAY, DAY + timedelta(days=days))
                try:
                    n = self.ledger(first, place, one, cents, came, comes, second)
                    if second == "again":   # typed as another payment, and taken off since
                        self.type(n, cents, two, comes.isoformat(), separate=True)
                        self.off(n)
                        self.gone = self.apps[n][0]["payments_taken_off"][-1]["id"]
                    got = self.arrive(second, n, cents, two, comes.isoformat(), ids_same)
                except Exception as exc:
                    raise AssertionError(f"{cell}: {exc!r}") from exc
                counts[second, got[0]] += 1
                if got[0] == "recorded":
                    why = self.why(cell, ids_same)
                    if why:
                        silent.setdefault(why, []).append(cell)
                    else:
                        wrong.append(f"one payment, recorded twice with no word: {cell}")
                elif not ids_same and got[0] != "noted":
                    try:
                        before = self.total()
                        if got[0] == "known" and second in ("file", "file, memo", "read", "sync", "again", *TIGHT):
                            self.surely(cell, got)
                        else:
                            came_in = self.as_another(second, n, cents, two, comes.isoformat(), got)
                            self.assertEqual(self.total(), before + came_in)
                    except Exception as exc:
                        wrong.append(f"two payments, and the second can't be recorded: {cell}: {got} {exc!r}")
        if os.environ.get("GRID_OUT"):
            self.write(os.environ["GRID_OUT"], counts, silent)
        self.assertFalse(wrong, f"{len(wrong)} cells\n" + "\n".join(wrong))
        self.assertEqual(set(silent), set(CANT_TELL))

    def test_one_check_as_two_lines_of_one_request(self):
        """Not asked about only when number and day are equal and each line names its own, different pay app."""
        for place, one, two, days, named, together in product((1, 2), ("5533",), ("5533", "CHK 5533", "8834"), (0, 3), ((True, True), (True, False), (False, True), (False, False)), (True, False)):
            with self.subTest(place=place, two=two, days=days, named=named, together=together):
                self.start(2, 2)
                lines = [(0, one, DAY, FULL, named[0]), (place, two, DAY + timedelta(days=days), HALF, named[1])]
                picks = [{"key": k, "job_id": self.apps[n][0]["id"], "invoice_id": self.apps[n][1]["id"], "amount_cents": cents, "reference": ref, "date": day.isoformat(), "named": own}
                         for k, (n, ref, day, cents, own) in enumerate(lines)]
                results = [r for some in ([picks] if together else [[p] for p in picks]) for r in self.apply(some)]
                self.assertTrue(results[0]["ok"])
                quiet = two == "8834" or together and all(named) and not days
                self.assertEqual(results[1]["ok"], quiet, results[1])
                if not quiet:
                    self.assertIn("Record this one too if it is another payment or another part of the same check.", results[1]["error"])
                    self.assertTrue(self.apply([{**picks[1], "separate": True}])[0]["ok"])
                self.assertEqual(self.total(), FULL + HALF)

    def test_two_lines_of_one_request_on_one_pay_app_are_asked_about(self):
        self.start(1)
        job, inv = self.apps[0]
        pick = {"job_id": job["id"], "invoice_id": inv["id"], "reference": "5533", "date": DAY.isoformat(), "named": True}
        self.assertEqual([r["ok"] for r in self.apply([{**pick, "amount_cents": 100_000}, {**pick, "amount_cents": 50_000}])], [True, False])

    def apply(self, picks):
        ctx = SimpleNamespace(body={"payments": picks}, actor="Ana", reply={})
        server.Handler._m_payments_apply(None, self.state, None, ctx)
        return ctx.reply["import_results"]

    def with_retainage(self, place):
        """The job whose retainage the second one is: the first one's, or another."""
        job = self.jobs[0] if place == "other pay app" else self.jobs[1]
        inv = next(i for j, i in self.apps if j is job)
        inv["retainage_cents"] += FULL
        return next(k for k, (j, _i) in enumerate(self.apps) if j is job)

    def surely(self, cell, got):
        """Taken for the one recorded, with no question: only where the facts are the same check, or its very words and day."""
        first, second, place, refs, days, _late = cell
        self.assertTrue(refs == "same number" or days == 0 or second == "sync" and place == "same pay app" and days <= 7, cell)

    def write(self, name, counts, silent):
        lines = [f"{second:12} " + ", ".join(f"{got} {n}" for (s, got), n in sorted(counts.items()) if s == second) for second in SECOND]
        for why, cells in silent.items():
            lines += ["", f"{len(cells)} cells. {CANT_TELL[why]}"]
            groups = {}
            for first, second, place, refs, days, late in cells:
                groups.setdefault((second, place), [set(), set(), set()])
                for box, x in zip(groups[second, place], (first, refs, -days if late else days)):
                    box.add(x)
            lines += [f"  {second}, {place}: first {', '.join(sorted(a))}; {', '.join(sorted(b))}; days {sorted(c)}" for (second, place), (a, b, c) in sorted(groups.items())]
        Path(name).write_text("\n".join(lines) + "\n")

    def test_the_table_says_something_of_every_likeness_on_every_path(self):
        for how, (words, does, why) in samepay.LIKE.items():
            self.assertEqual(tuple(does), samepay.PATHS, how)
            self.assertTrue(words)
            if any("quiet" in x for x in does.values()):
                self.assertTrue(why, f"{how} is quiet somewhere, with no reason")

    def test_the_table_is_in_the_document(self):
        text = (Path(__file__).resolve().parents[1] / "docs" / "client-flows.md").read_text()
        for how, (words, does, why) in samepay.LIKE.items():
            self.assertIn(f"| {how} | {words} | " + " | ".join(" / ".join(does[path]) if len(set(does[path])) > 1 else does[path][0] for path in samepay.PATHS) + f" | {why} |", text, how)


if __name__ == "__main__":
    unittest.main()
