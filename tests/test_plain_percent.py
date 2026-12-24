"""Rows pasted with no headings: a figure written with % is never a price or a quantity."""

from __future__ import annotations

import unittest

import sov
import sov_sheet

BASE = "Framing\t10000\nPaint\t5000\n"


def read(row: str) -> dict:
    return sov_sheet.read_text(BASE + row)


class PlainPercent(unittest.TestCase):
    def test_overhead_worded_other_ways_is_still_a_percent(self):
        for words in ("Overhead", "Overhead and profit", "Overhead plus profit", "Overhead with profit", "Overhead w/ profit", "Overhead rate",
                      "Overhead percent", "Overhead percentage", "Overhead expense", "Overhead on labor", "Overhead total"):
            with self.subTest(words):
                out = read(f"{words}\t10%")
                self.assertEqual((len(out["lines"]), out["op_pct"]), (2, "10"))
                self.assertTrue(any(words in w and "10%" in w for w in out["warnings"]), out["warnings"])

    def test_any_other_percent_alone_is_left_out_and_named(self):
        for words in ("Contractor fee", "Contingency", "Bond", "General overhead", "Sales tax", "Overhead doors"):
            for pct in ("10%", "8.25 %"):
                with self.subTest(words, pct=pct):
                    out = read(f"{words}\t{pct}")
                    self.assertEqual(len(out["lines"]), 2, out["lines"])
                    self.assertEqual(out["op_pct"], "")
                    self.assertTrue(any(words in w and pct in w for w in out["warnings"]), out["warnings"])

    def test_a_percent_beside_figures_is_not_one_of_them(self):
        for row, rate, qty in (("Tile\t5000\t50%", "5000.00", "1"), ("Bond\t10%\t1500", "1500.00", "1"),
                               ("Tile\t100\tSF\t50\t5000\t40%", "50.00", "100"), ("Mobilize\t1\tLS\t5000\t100%", "5000.00", "1")):
            with self.subTest(row):
                out = sov.parse_rows(BASE + row)
                line = out["lines"][-1]
                self.assertEqual((len(out["lines"]), line["rate"], line["quantity"]), (3, rate, qty))
                self.assertTrue(any("%" in w for w in out["warnings"]), out["warnings"])

    def test_overhead_doors_stay_a_line(self):
        out = read("Overhead doors\t8000")
        self.assertEqual([x["description"] for x in out["lines"]], ["Framing", "Paint", "Overhead doors"])


if __name__ == "__main__":
    unittest.main()
