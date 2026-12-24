"""A schedule of values from a client's G703 or an Excel schedule (sov_sheet.py): many layouts, hostile
files, and a few hundred generated G703s on which no figure may be wrong without being flagged."""

import io
import json
import os
import random
import re
import sys
import time
import unittest
import zipfile
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import contract_import
import domain
import qbo_csv
import server
import sov
import sov_sheet
from test_money import new_job, new_state

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def F(value=None):
    """A formula cell: its saved value, or None for one Excel never worked out."""
    return ("f", value)


def cell_xml(ref, v, style=""):
    if v is None or v == "":
        return ""
    if isinstance(v, tuple):
        saved = "" if v[1] is None else f"<v>{v[1]}</v>"
        return f'<c r="{ref}"{style}><f>SUM(A1:A2)</f>{saved}</c>'
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{style}><v>{v}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>'


def sheet_xml(rows, merges=(), hidden=(), first=1):
    body = "".join(f'<row r="{n}"{" hidden=" + chr(34) + "1" + chr(34) if n in hidden else ""}>'
                   + "".join(cell_xml(f"{qbo_csv._letters(c)}{n}", v) for c, v in enumerate(row)) + "</row>"
                   for n, row in enumerate(rows, start=first) if any(v not in (None, "") for v in row))
    merged = f'<mergeCells count="{len(merges)}">{"".join(f"<mergeCell ref={chr(34)}{m}{chr(34)}/>" for m in merges)}</mergeCells>' if merges else ""
    return f"<worksheet {NS}><sheetData>{body}</sheetData>{merged}</worksheet>"


def xlsx(*sheets, states=None, **kw):
    """(name, rows) for each sheet, or rows alone for one."""
    if sheets and not isinstance(sheets[0], tuple):
        sheets = (("G703", sheets[0]),)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<workbook {NS} xmlns:r="{REL}"><sheets>' + "".join(
            f'<sheet name="{escape(name)}" sheetId="{k}" r:id="rId{k}"{(states or {}).get(name, "")}/>' for k, (name, _) in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
            f'<Relationship Id="rId{k}" Type="{REL}/worksheet" Target="worksheets/sheet{k}.xml"/>' for k in range(1, len(sheets) + 1)) + "</Relationships>")
        for k, (_, rows) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{k}.xml", rows if isinstance(rows, str) else sheet_xml(rows, **kw))
    return out.getvalue()


HEAD = [
    ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", "WORK COMPLETED", "", "MATERIALS PRESENTLY STORED (NOT IN D OR E)", "TOTAL COMPLETED AND STORED TO DATE (D+E+F)", "% (G ÷ C)", "BALANCE TO FINISH (C - G)", "RETAINAGE (IF VARIABLE RATE)"],
    ["", "", "", "FROM PREVIOUS APPLICATION (D + E)", "THIS PERIOD", "", "", "", "", ""],
]
LETTERS = ["A", "B", "C", "D", "E", "F", "G", "", "H", "I"]
TITLE = [["CONTINUATION SHEET", "", "", "", "AIA DOCUMENT G703"], ["AIA Document G702, APPLICATION AND CERTIFICATE FOR PAYMENT, containing Contractor's signed certification is attached."],
         ["", "", "", "", "", "", "", "APPLICATION NO:", "", 3], ["", "", "", "", "", "", "", "PERIOD TO:", "", "10/31/2026"], ["Use Column I on Contracts where variable retainage for line items may apply."]]


def billed_row(item, desc, value, previous=0, this=0, stored=0, pct=10):
    g = previous + this + stored
    return [item, desc, value, previous, this, stored, g, g / value if value else 0, value - g, round(g * pct / 100, 2)]


def g703(rows, title=True, letters=True, total=True):
    out = ([list(r) for r in TITLE] if title else []) + [list(r) for r in HEAD] + ([LETTERS] if letters else []) + [list(r) for r in rows]
    if total:
        figures = [r for r in rows if len(r) > 2]
        out.append(["", "GRAND TOTAL"] + [round(sum(r[c] or 0 for r in figures), 2) if c != 7 else "" for c in range(2, 10)])
    return out


ROWS = [billed_row("1", "Mobilization", 30000, 9000, 6000), billed_row("2", "Rough-in wiring", 60000, 12000, 0, 3000), billed_row("3", "Trim out", 10000)]


def got(out):
    return [(l["item"], l["description"], l["quantity"], l["unit"], l["rate"]) for l in out["lines"]]


def tabs(rows):
    return "\n".join("\t".join("" if v is None else str(v) for v in r) for r in rows)


class G703Tests(unittest.TestCase):
    def test_the_case_that_loaded_wrong(self):
        """"Description of Work" wasn't known as a heading: $30,000 came in as 30,000 ea at $9,000.00."""
        for text in ("Item No\tDescription of Work\tScheduled Value\tFrom Previous Application\tThis Period\n1\tMobilization\t30,000\t9,000\t6,000",
                     "Description of Work,Scheduled Value,Work Completed From Previous Application\nMobilization,30000,9000"):
            for out in (sov.parse_rows(text), sov_sheet.read_text(text)):
                self.assertEqual([(l["description"], l["quantity"], l["unit"], l["rate"]) for l in out["lines"]], [("Mobilization", "1", "LS", "30000.00")])
                self.assertEqual(out["total_cents"], 3_000_000)
                self.assertTrue(out["header"])

    def test_the_same_rows_with_no_headings_are_asked_about(self):
        for text in ("1\tMobilization\t30,000\t9,000\t6,000\t0\t15,000\t50%\t15,000\t1,500", "Mobilization\t30,000\t9,000", "Mobilization\t$30,000\t$9,000",
                     "Mobilization\t30,000\t50%", "Mobilization\t30,000\t9,000\t39,000", "Mobilization\t500.00\t100.00", "Demo\t500\t\nTile\t\t700",
                     "Work\tBudget\tSpent\nDemo\t500\t400"):
            out = sov_sheet.read_text(text)
            self.assertEqual(out["lines"], [], text)
            self.assertIn("no headings Duracash knows", out["ask"])
            self.assertTrue(out["columns"])
        # The person says which is which.
        out = sov_sheet.read_text("1\tMobilization\t30,000\t9,000", sov_sheet.columns_from("item,description,amount,previous"))
        self.assertEqual(got(out), [("1", "Mobilization", "1", "LS", "30000.00")])
        self.assertIn("no total to date", out["billed"]["problem"])   # nothing to check it with
        out = sov_sheet.read_text("1\tMobilization\t30,000\t9,000\t6,000\t15,000\n\tTotal\t30,000\t9,000\t6,000\t15,000", sov_sheet.columns_from("item,description,amount,previous,this,to_date"))
        self.assertEqual((out["billed"]["previous_cents"], out["billed"]["to_date_cents"]), (900_000, 1_500_000))

    def test_a_whole_g703_file(self):
        out = sov_sheet.read_file("g703.xlsx", xlsx(g703(ROWS), merges=("D6:E6", "A6:A7", "B6:B7")))
        self.assertEqual(got(out), [("1", "Mobilization", "1", "LS", "30000.00"), ("2", "Rough-in wiring", "1", "LS", "60000.00"), ("3", "Trim out", "1", "LS", "10000.00")])
        self.assertEqual(out["check"]["status"], "match")
        self.assertEqual(out["check"]["read"], "3 lines, $100,000.00")
        self.assertIn("agrees with the sheet's total of $100,000.00", out["check"]["message"])
        self.assertEqual({k: out["billed"][k] for k in ("to_date_cents", "stored_cents", "retainage_cents", "previous_cents")},
                         {"to_date_cents": 3_000_000, "stored_cents": 300_000, "retainage_cents": 300_000, "previous_cents": None})
        self.assertIn("leaves out materials stored", out["billed"]["previous_problem"])
        self.assertEqual([l["billed"]["to_date_cents"] for l in out["lines"]], [1_500_000, 1_500_000, 0])

    def test_headings_over_three_rows_a_letter_in_the_cell_and_a_dollar_column(self):
        rows = [["A", "B", "C", "D", "E"], ["ITEM", "DESCRIPTION", "SCHEDULED", "WORK COMPLETED", ""], ["NO.", "OF", "VALUE", "FROM PREVIOUS", "THIS"], ["", "WORK", "", "APPLICATION", "PERIOD"],
                ["1", "Demo", "$1,500.00", "$500.00", "$ -"], ["", "TOTAL", "$1,500.00", "$500.00", "-"]]
        self.assertEqual(got(sov_sheet.read_text(tabs(rows))), [("1", "Demo", "1", "LS", "1500.00")])
        out = sov_sheet.read_text("A Item No.\tB Description of Work\tScheduled Value C\n1\tDemo\t1500")
        self.assertEqual(got(out), [("1", "Demo", "1", "LS", "1500.00")])
        # The $ in a cell of its own, under a heading merged over both.
        out = sov_sheet.read_text("Item\tDescription of Work\tScheduled Value\t\tThis Period\t\tBalance to Finish\n1\tDemo\t$\t1,500.00\t$\t200.00\t1,300.00\n\tTotal\t$\t1,500.00\t$\t200.00\t1,300.00")
        self.assertEqual(got(out), [("1", "Demo", "1", "LS", "1500.00")])
        self.assertEqual(out["billed"]["to_date_cents"], 20_000)

    def test_headings_with_line_breaks_in_a_pasted_cell(self):
        out = sov_sheet.read_text('"ITEM\nNO."\t"DESCRIPTION\nOF WORK"\t"SCHEDULED\nVALUE"\n1\t"Rough-in,\nlevel 2"\t12,000\n2\t1/2" conduit\t800\n')
        self.assertEqual(got(out), [("1", "Rough-in, level 2", "1", "LS", "12000.00"), ("2", '1/2" conduit', "1", "LS", "800.00")])

    def test_sections_subtotals_and_page_headings_repeated(self):
        rows = [*HEAD, LETTERS, ["", "DIVISION 26"], billed_row("1", "Panels", 5000), billed_row("2", "Feeders", 7000), ["", "Subtotal Division 26", 12000],
                ["", "", "", "", "", "", "", "APPLICATION NO:", "", 3], *HEAD, LETTERS, ["", ""], ["", "DIVISION 27"], billed_row("3", "Data", 3000), ["", "Division 27 total", 3000],
                ["GRAND TOTAL", "", 15000]]
        out = sov_sheet.read_file("a.xlsx", xlsx(rows))
        self.assertEqual([l["description"] for l in out["lines"]], ["Panels", "Feeders", "Data"])
        self.assertEqual((out["check"]["status"], out["total_cents"]), ("match", 1_500_000))
        self.assertTrue(any("DIVISION 26, DIVISION 27" in n for n in out["notes"]))

    def test_a_total_that_disagrees_is_said(self):
        rows = g703(ROWS)
        rows[-1][2] = 110000
        out = sov_sheet.read_file("a.xlsx", xlsx(rows))
        self.assertEqual(out["check"]["status"], "differs")
        self.assertIn("The sheet's total is $110,000.00, but the rows read add up to $100,000.00: $10,000.00 less.", out["check"]["message"])
        self.assertIn("don't add up", out["billed"]["problem"])

    def test_change_orders_are_left_out_and_said(self):
        co = billed_row("CO-1", "Added outlets", 2500)
        out = sov_sheet.read_file("a.xlsx", xlsx(g703([*ROWS, ["", "CHANGE ORDERS"], co])))
        self.assertEqual(len(out["lines"]), 3)
        self.assertEqual(out["total_cents"], 10_000_000)
        self.assertEqual(out["check"]["status"], "match")
        self.assertIn("change orders of $2,500.00 left out", out["check"]["message"])
        self.assertTrue(any(w.startswith("1 change order row, $2,500.00, left out") for w in out["warnings"]))
        self.assertEqual(out["billed"]["to_date_cents"], 3_000_000)
        billed = sov_sheet.read_file("a.xlsx", xlsx(g703([*ROWS, billed_row("CO-1", "Added outlets", 2500, 1000)])))
        self.assertIn("change order with work billed", billed["billed"]["problem"])
        # Words that only look like one stay lines.
        self.assertEqual(len(sov_sheet.read_text("Description\tAmount\nCO2 sensors\t900\nCoring\t800")["lines"]), 2)

    def test_negatives_are_refused_by_name(self):
        for written in ("(2,500.00)", "-2,500.00", "2,500.00-", "$(2,500.00)", "-$2,500", "\u22122,500"):
            out = sov_sheet.read_text(f"Item\tDescription of Work\tScheduled Value\n1\tDemo\t10,000\n2\tDeduct\t{written}\n\tTotal\t7,500")
            self.assertEqual([l["description"] for l in out["lines"]], ["Demo"], written)
            self.assertTrue(any("Row 3 (Deduct) has a negative number (-$2,500.00)" in w for w in out["warnings"]), out["warnings"])
            self.assertIn("other rows of -$2,500.00 left out", out["check"]["message"])
        for written in ("(2,500.00", "2,500.00)", "-2,500-", "2.500,00", "30 000", "1,50", "TBD", "10/14/2026", "1e4"):
            out = sov_sheet.read_text(f"Item\tDescription of Work\tScheduled Value\n1\tDemo\t{written}\n2\tTile\t500")
            self.assertEqual([l["description"] for l in out["lines"]], ["Tile"], written)
            self.assertTrue(any("Row 2 (Demo)" in w and "wasn't read" in w for w in out["warnings"]), out["warnings"])

    def test_two_columns_that_could_be_the_value_are_asked_about(self):
        rows = [["Item", "Description of Work", "Original Scheduled Value", "Approved Changes", "Revised Scheduled Value"], ["1", "Demo", 1000, 200, 1200], ["2", "Tile", 500, 0, 500]]
        out = sov_sheet.read_file("a.xlsx", xlsx(rows))
        self.assertEqual(out["lines"], [])
        self.assertIn("C (“Original Scheduled Value”) and E (“Revised Scheduled Value”)", out["ask"])
        out = sov_sheet.read_file("a.xlsx", xlsx(rows), None, sov_sheet.columns_from("item,description,amount,,"))
        self.assertEqual(out["total_cents"], 150_000)
        rows[1][3:] = [0, 1000]   # the same on every row: either will do
        self.assertEqual(sov_sheet.read_file("a.xlsx", xlsx(rows))["total_cents"], 150_000)
        self.assertTrue(sov_sheet.read_text("Description\tValue\tContract\n\t\tValue\nTile\t1,200.26\t6,001.32").get("ask"))
        out = sov_sheet.read_text("Item\tDescription of Work\tScheduled Value\tTotal\n\tDIVISION 1\t\t400\n1\tDemo\t500\t500")
        self.assertEqual([l["description"] for l in out["lines"]], ["Demo"])
        self.assertTrue(any("DIVISION 1" in w and "in another column" in w for w in out["warnings"]))
        # Two columns of words: the one with words on every row is the description.
        out = sov_sheet.read_text("Work\tItem No\tScope of Work\tScheduled Value\nsee plans\t1\tDemo\t500\n12\t2\tTile\t700")
        self.assertEqual([l["description"] for l in out["lines"]], ["Demo", "Tile"])
        # Cost beside price, and "Total" beside what is billed.
        self.assertTrue(sov_sheet.read_text("Description\tQty\tUnit cost\tTotal cost\tUnit price\tTotal price\nTile\t10\t5\t50\t8\t80").get("ask"))
        self.assertTrue(sov_sheet.read_text("Description of Work\tPrevious\tThis Period\tTotal\nTile\t10\t5\t15").get("ask"))

    def test_rows_that_are_sums_of_the_rows_under_them(self):
        body = "1\tGeneral conditions\t30,000\n1.1\tSupervision\t20,000\n1.2\tCleanup\t10,000\n2\tTile\t5,000\n"
        head = "Item\tDescription of Work\tScheduled Value\n"
        for text in (head + body, head + body + "\tTotal\t35,000"):
            out = sov_sheet.read_text(text)
            self.assertEqual(out["total_cents"], 3_500_000)
            self.assertTrue(any("(General conditions) is the sum of the rows numbered under it" in w for w in out["warnings"]))
        self.assertEqual(sov_sheet.read_text(head + body + "\tTotal\t65,000")["total_cents"], 6_500_000, "the sheet's own total counts it as a line")
        out = sov_sheet.read_text(head + "\tSitework\t300\n\tA\t100\n\tB\t200\n")
        self.assertTrue(any("also the sum of rows next to it" in n for n in out["notes"]))

    def test_figures_beside_a_heading_in_a_column_of_their_own(self):
        out = sov_sheet.read_text("Item\tDescription of Work\tScheduled Value\t\n1\tDemo\t1,000\t12\n\tDIVISION 2\t\t12\n2\tTile\t500\t")
        self.assertEqual([l["description"] for l in out["lines"]], ["Tile"])
        self.assertTrue(any("DIVISION 2" in w and "column with no heading" in w for w in out["warnings"]))

    def test_figures_in_thousands_are_said(self):
        for heading in ("Scheduled Value ($000)", "Scheduled Value (in thousands)", "Scheduled Value (000s)", "Scheduled Value $K"):
            out = sov_sheet.read_text(f"Item\tDescription of Work\t{heading}\n1\tDemo\t30")
            self.assertTrue(out.get("ask") or "in thousands" in out["warnings"][0], (heading, out))

    def test_a_second_table_with_other_headings_is_not_read(self):
        out = sov_sheet.read_text("Item\tDescription of Work\tScheduled Value\tPrevious\tThis Period\n1\tDemo\t500\t0\t0\n\nDescription\tQty\tUnit price\tAmount\nTile\t10\t5\t50")
        self.assertEqual([l["description"] for l in out["lines"]], ["Demo"])
        self.assertTrue(any("second table" in w for w in out["warnings"]))
        out = sov_sheet.read_text("Description\tAmount\nOriginal contract\t5,000.00\n\nItem\tDescription of Work\tScheduled Value\tThis Period\n1\tDemo\t500\t0")
        self.assertEqual([l["description"] for l in out["lines"]], ["Demo"])
        self.assertIn("The rows above them have figures too, and weren't read", out["warnings"][0])

    def test_a_pdf_copy_with_an_empty_cell_is_not_shifted(self):
        out = sov_sheet.read_text("Item  Description of Work  Scheduled Value  Previous  This Period\n1  Demo  5,000  1,000  500\n2  Tile  7,000  300\nTotal  12,000  1,000  800")
        self.assertEqual([l["description"] for l in out["lines"]], ["Demo"])
        self.assertTrue(any("Row 3 (Tile): has fewer columns" in w for w in out["warnings"]))

    def test_a_contract_with_a_g703_table(self):
        found = contract_import.suggest("Schedule of Values\nItem No\tDescription of Work\tScheduled Value\n1\tDemo\t5,000\n2\tTile\t7,000\n")["sov"]
        self.assertEqual((len(found["lines"]), found["total_cents"]), (2, 1_200_000))


class ExcelScheduleTests(unittest.TestCase):
    def test_quantity_unit_and_price(self):
        rows = [["Oak Street schedule"], [], ["#", "Scope of Work", "Est. Qty", "U/M", "Unit Price", "Extended Price"], [1, "Tile", 1200, "sf", 8.5, F(10200)], [2, "Doors", 4, "ea", 450, F(1800)],
                [3, "Permits", "", "", "", 600], ["", "Total", "", "", "", F(12600)]]
        out = sov_sheet.read_file("schedule.xlsx", xlsx(rows))
        self.assertEqual(got(out), [("1", "Tile", "1200", "sf", "8.50"), ("2", "Doors", "4", "ea", "450.00"), ("3", "Permits", "1", "LS", "600.00")])
        self.assertEqual(out["check"]["status"], "match")

    def test_quantity_times_price_that_is_not_the_value(self):
        out = sov_sheet.read_text("Description\tQty\tUnit\tUnit price\tTotal\nTile\t120\tsf\t30\t3700")
        self.assertEqual(got(out), [("", "Tile", "1", "LS", "3700.00")])
        self.assertIn("quantity × rate is $3,600.00, but the row says $3,700.00", out["warnings"][0])
        out = sov_sheet.read_text("Description\tQty\tUnit\tUnit price\tTotal\nPaint\t1000\tsf\t0.125\t125")   # half a cent a foot
        self.assertEqual((out["total_cents"], got(out)[0][2:]), (12_500, ("1", "LS", "125.00")))

    def test_overhead_and_profit(self):
        head = "Description\tQty\tUnit\tUnit price\tTotal\nTile\t10\tsf\t100\t1,000\n"
        out = sov_sheet.read_text(head + "Overhead and profit 10%\t\t\t\t100\nTotal\t\t\t\t1,100")
        self.assertEqual((out["op_pct"], out["total_cents"], out["check"]["status"]), ("10", 110_000, "match"))
        out = sov_sheet.read_text(head + "Overhead 10%\t\t\t\t100\nProfit 5%\t\t\t\t55\nTotal\t\t\t\t1,155")   # one on the other: two lines
        self.assertEqual((out["op_pct"], out["total_cents"], len(out["lines"]), out["check"]["status"]), ("", 115_500, 3, "match"))
        self.assertEqual(len(sov_sheet.read_text(head + "Overhead doors\t2\tea\t300\t600")["lines"]), 2)

    def test_figures_from_excel(self):
        out = sov_sheet.read_file("a.xlsx", xlsx([["Description", "Amount"], ["A", 0.1 + 0.2], ["B", 10000 / 3], ["C", True], ["D", "#REF!"], ["E", 5]]))
        self.assertEqual([(l["description"], l["rate"]) for l in out["lines"]], [("A", "0.30"), ("B", "3333.33"), ("E", "5.00")])
        self.assertTrue(any("Row 3: the scheduled value had more than two decimals" in w for w in out["warnings"]))
        self.assertEqual(sum("wasn't read" in w for w in out["warnings"]), 2)

    def test_a_formula_with_no_saved_value(self):
        rows = g703(ROWS)
        rows[8][2] = F(None)
        out = sov_sheet.read_file("a.xlsx", xlsx(rows))
        self.assertEqual(len(out["lines"]), 2)
        self.assertTrue(any("formula with no saved value" in w and "Open the file in Excel, save it" in w for w in out["warnings"]), out["warnings"])
        self.assertEqual(out["check"]["status"], "differs")
        rows = g703(ROWS)
        rows[-1][2] = F(None)
        out = sov_sheet.read_file("a.xlsx", xlsx(rows))
        self.assertEqual((len(out["lines"]), out["check"]["status"]), (3, "none"))

    def test_hidden_rows_are_said(self):
        out = sov_sheet.read_file("a.xlsx", xlsx([["Description", "Amount"], ["A", 5], ["B", 6]], hidden=(3,)))
        self.assertEqual(len(out["lines"]), 2)
        self.assertIn("Row 3 is hidden in Excel", out["warnings"][0])

    def test_which_sheet(self):
        cover = [["APPLICATION AND CERTIFICATE FOR PAYMENT"], ["Original contract sum", 100000]]
        book = xlsx(("G702", cover), ("G703", g703(ROWS)))
        out = sov_sheet.read_file("a.xlsx", book)
        self.assertEqual((out["sheets"], out["sheet"], len(out["lines"])), (["G702", "G703"], 1, 3))
        two = xlsx(("Sep", g703(ROWS[:2])), ("Oct", g703(ROWS)))
        out = sov_sheet.read_file("a.xlsx", two)
        self.assertEqual((out["lines"], out["likely"]), ([], [0, 1]))
        self.assertIn("Which sheet has the schedule?", out["pick_sheet"])
        self.assertEqual(len(sov_sheet.read_file("a.xlsx", two, 0)["lines"]), 2)
        self.assertEqual(len(sov_sheet.read_file("a.xlsx", two, 1)["lines"]), 3)
        self.assertTrue(sov_sheet.read_file("a.xlsx", two, 9)["error"])
        hidden = xlsx(("Old", g703(ROWS[:2])), ("Now", g703(ROWS)), states={"Old": ' state="hidden"'})
        self.assertEqual((sov_sheet.read_file("a.xlsx", hidden)["sheets"], len(sov_sheet.read_file("a.xlsx", hidden)["lines"])), (["Now"], 3))

    def test_no_headings_in_a_file_is_a_question(self):
        out = sov_sheet.read_file("a.xlsx", xlsx([["Demo", 5000], ["Tile", 7000]]))
        self.assertEqual(out["lines"], [])
        self.assertIn("found no headings it knows", out["ask"])
        out = sov_sheet.read_file("a.xlsx", xlsx([["Demo", 5000], ["Tile", 7000]]), 0, sov_sheet.columns_from("description,amount"))
        self.assertEqual(out["total_cents"], 1_200_000)

    def test_columns_from_the_person(self):
        self.assertIsNone(sov_sheet.columns_from(""))
        for bad in ("description,amount,amount", "description,nonsense", "item,amount", "item,description"):
            with self.assertRaises(sov.SovError):
                sov_sheet.columns_from(bad)


class FileTests(unittest.TestCase):
    def test_csv_files(self):
        text = 'Item No,Description of Work,Scheduled Value,This Period\n1,"Doors, solid","30,000.00",0\n2,Tile,500.00,0\n,Total,"30,500.00",0\n'
        for data in (text.encode(), b"\xef\xbb\xbf" + text.encode(), text.replace("\n", "\r\n").encode(), text.encode("utf-16"), text.replace(",", ";").replace("30;", "30,").replace("Doors;", "Doors,").encode()):
            out = sov_sheet.read_file("a.csv", data)
            self.assertEqual((out["total_cents"], out["check"]["status"]), (3_050_000, "match"), data[:20])
        # A number whose comma wasn't quoted is two cells: refused, not $30.
        out = sov_sheet.read_file("a.csv", b"Item,Description of Work,Scheduled Value,This Period\n1,Doors,30,000,0\n2,Tile,30,000\n3,Paint,500,0\n")
        self.assertEqual([l["description"] for l in out["lines"]], ["Paint"])
        self.assertEqual(sum("comma inside a number" in w for w in out["warnings"]), 2)

    def test_the_wrong_file_says_what_to_do(self):
        for name, data, says in (("a.xls", b"\xd0\xcf\x11\xe0" + b"x" * 600, "Save As"), ("a.xlsx", b"\xd0\xcf\x11\xe0" + b"x" * 600, "password"), ("a.pdf", b"%PDF-1.7", "Import contract"),
                                 ("a.xlsx", b"%PDF-1.7", "Import contract"), ("a.docx", b"PK\x03\x04", "Excel file (.xlsx) or a CSV"), ("a.csv", b"PK\x03\x04", "Excel file (.xlsx) or a CSV"),
                                 ("a.csv", b"<html><table>", "Excel file (.xlsx) or a CSV"), ("a.csv", b"\x00\x01\x02", "Excel file (.xlsx) or a CSV"), ("a.csv", b"", "no rows"), ("a.csv", b"\n\n", "no rows"),
                                 ("a.xlsx", b"PK\x03\x04 broken", "couldn't be read"), ("a.xlsx", b"hello", "couldn't be read")):
            self.assertIn(says, sov_sheet.read_file(name, data).get("error", ""), (name, data[:8]))

    def test_hostile_files(self):
        good = xlsx([["Description", "Amount"], ["A", 5]])
        bomb = xlsx(f'<worksheet {NS}><sheetData>' + "<row>" + "<c><v>1</v></c>" * 700_000 + "</row></sheetData></worksheet>")
        doctype = xlsx('<!DOCTYPE x [<!ENTITY a "aaaa">]>' + f"<worksheet {NS}><sheetData><row><c><v>1</v></c></row></sheetData></worksheet>")
        far = xlsx(f'<worksheet {NS}><sheetData><row r="99999999999"><c r="XFD1"><v>1</v></c><c r="ZZZZZZ1"><v>1</v></c></row></sheetData></worksheet>')
        for data in (good[:len(good) // 2], bomb, doctype, xlsx("not xml"), far, xlsx(f"<worksheet {NS}/>")):
            start = time.process_time()
            out = sov_sheet.read_file("a.xlsx", data)
            self.assertTrue(out.get("error") or out.get("ask") and not out["lines"], str(out)[:200])
            self.assertLess(time.process_time() - start, 8)
        # Cells that leave their address out are read side by side, not on top of each other.
        out = sov_sheet.read_file("a.xlsx", xlsx(f'<worksheet {NS}><sheetData><row><c t="inlineStr"><is><t>Description</t></is></c><c t="inlineStr"><is><t>Amount</t></is></c></row>'
                                                 '<row><c t="inlineStr"><is><t>Demo</t></is></c><c><v>5</v></c></row></sheetData></worksheet>'))
        self.assertEqual(got(out), [("", "Demo", "1", "LS", "5.00")])
        long = xlsx([["Description", "Amount"], *[[f"Line {n}", 1] for n in range(2500)]])
        out = sov_sheet.read_file("a.xlsx", long)
        self.assertEqual(len(out["lines"]), sov.MAX_LINES)
        self.assertIn("Only the first 2,000 rows", out["warnings"][0])

    def test_long_and_odd_text_reads_quickly(self):
        for text in ("Description\tAmount\n" + "\t".join(["description of scope item"] * 60 + ["\n"]) * 1500, "Item\tDescription of Work\tScheduled Value\n" + "1.\tx\t5\n" * 2000,
                     "Description\tAmount\n" + ("(" * 190 + "\t" + "1," * 90 + "\n") * 1500, "Description,Amount\n" + "\"" * 100_000, "Description\tAmount\n" + "total\t5\n" * 2000):
            start = time.process_time()
            sov_sheet.read_text(text[:200_000])
            self.assertLess(time.process_time() - start, 6, text[:40])


def money_text(rng, cents):
    """A figure as sheets write it, "" or a dash for zero."""
    if cents == 0:
        return rng.choice(["", "-", "$ -", "0.00", "0", "$0.00"])
    whole = f"{abs(cents) / 100:,.2f}"
    if cents < 0:
        return rng.choice([f"({whole})", f"-{whole}", f"{whole}-", f"$({whole})", f"-${whole}"])
    return rng.choice([whole, f"${whole}", f"$ {whole}", whole.replace(",", "")])


HEADINGS = {
    "item": ["Item No", "ITEM\u00a0NO.", "Item", "No.", "Line No.", "Cost Code"],
    "description": ["Description of Work", "DESCRIPTION OF WORK", "Description", "Scope of Work", "Work Description"],
    "amount": ["Scheduled Value", "SCHEDULED VALUE", "Schedule Value", "Contract Value", "Scheduled Amount"],
    "previous": ["Work Completed From Previous Application (D+E)", "From Previous Application", "Previous", "Previously Billed", "Prior Applications"],
    "this": ["Work Completed This Period", "This Period", "This Application", "Current Period"],
    "stored": ["Materials Presently Stored", "Materials Presently Stored (Not in D or E)", "Stored Materials"],
    "to_date": ["Total Completed and Stored to Date (D+E+F)", "Total Completed & Stored to Date", "Completed To Date", "Total To Date"],
    "pct": ["% (G/C)", "%", "% Complete", "Percent"],
    "balance": ["Balance to Finish (C-G)", "Balance To Finish", "Balance"],
    "retainage": ["Retainage", "Retainage (If Variable Rate)", "Retention"],
    # Headings nobody here has seen: the reader has to ask, or say it left them out.
    "odd": ["Budget", "Labor", "Notes", "Vendor", "Gross", "Net", "Billing", "Column1", "Value Engineering", "Unit"],
}


class ReviewDec24Tests(unittest.TestCase):
    """The review of Dec 24: each of these gave a wrong figure with nothing said, or lost one."""

    HEADS = ["Item No.", "Description of Work", "Scheduled Value", "From Previous Application", "This Period", "Materials Presently Stored", "Total Completed and Stored to Date", "%", "Balance to Finish", "Retainage"]

    def read(self, *rows, **kw):
        return sov_sheet.read_file("a.xlsx", xlsx(list(rows)), **kw)

    def totalled(self, *rows):
        """G703 rows with the grand total that their billed figures need to be carried."""
        return (self.HEADS, *rows, ["", "GRAND TOTAL", *[round(sum(r[c] for r in rows), 2) for c in range(2, 7)], "", sum(r[8] for r in rows), round(sum(r[9] for r in rows), 2)])

    def rates(self, out):
        return [(l["description"], l["quantity"], l["rate"]) for l in out["lines"]]

    def test_a_quantity_heading_nobody_listed(self):
        for name in ("Plan Quantity", "Approx. Qty", "Est. Quantity", "Contract Quantity (LF)"):
            out = self.read(["Item", "Description", name, "Unit", "Unit Price"], [1, "Curb", 1200, "LF", 32.5], [2, "Walk", 800, "SY", 61])
            self.assertEqual(self.rates(out), [("Curb", "1200", "32.50"), ("Walk", "800", "61.00")], name)
        for name in ("Takeoff", "No. Req'd", "Amt of Work"):   # not known: asked, and never the price of one as the line's
            out = self.read(["Item", "Description", name, "Unit", "Unit Price"], [1, "Curb", 1200, "LF", 32.5], [2, "Walk", 800, "SY", 61])
            self.assertEqual((out["lines"], bool(out["ask"])), ([], True), name)
        self.assertTrue(self.read(["Description", "Unit Price"], ["Curb", 32.5]).get("ask"))
        with self.assertRaises(sov.SovError):
            sov_sheet.columns_from("description,rate")

    def test_an_unread_column_beside_a_bare_price_is_asked_about(self):
        out = self.read(["Description", "Cost", "Customer Pays"], ["Mob", 20000, 30000], ["Rough", 40000, 60000])
        self.assertIn("Customer Pays", out["ask"])
        self.assertEqual(self.rates(self.read(["Description", "Cost", "Sell Price"], ["Mob", 20000, 30000], ["Rough", 40000, 60000])), [("Mob", "1", "30000.00"), ("Rough", "1", "60000.00")])
        out = self.read(["Description", "Qty", "Bid Price", "Price"], ["Doors", 10, 500, 5000], ["Windows", 4, 200, 800])
        self.assertTrue(out["ask"])
        self.assertEqual(self.rates(self.read(["Description", "Price"], ["Doors", 5000])), [("Doors", "1", "5000.00")])

    def test_a_bare_price_beside_a_quantity(self):
        for word in ("Price", "Cost"):
            rows = [["Qty", "Description", word], [10, "Doors", 5000], [4, "Windows", 2000]]
            out = self.read(*rows, ["", "TOTAL", 7000])      # the lines' own prices
            self.assertEqual((self.rates(out), out["total_cents"], out["check"]["status"]), ([("Doors", "10", "500.00"), ("Windows", "4", "500.00")], 700_000, "match"))
            self.assertIn("as each whole line's price", out["used"])
            out = self.read(*rows, ["", "TOTAL", 58000])     # the price of one
            self.assertEqual((out["total_cents"], out["check"]["status"]), (5_800_000, "match"))
            out = self.read(*rows, ["", "TOTAL", 9000])      # neither
            self.assertEqual((out["lines"], bool(out["ask"])), ([], True))
            out = self.read(*rows)                           # nothing to tell it by
            self.assertIn("If it is the whole line's price", " ".join(out["warnings"]))
        out = self.read(["Qty", "Description", "Unit Price"], [10, "Doors", 5000], ["", "TOTAL", 51000])
        self.assertIn("nothing was checked against it", " ".join(out["warnings"]))
        self.assertNotIn("no total", out["check"]["message"])

    def test_a_billed_column_that_was_not_understood(self):
        top = ["Item", "Description", "Contract Amount", "Prev. Billed", "This Period", "Total Billed", "Balance"]
        out = self.read(top, [1, "Mob", 30000, 9000, 6000, 15000, 15000], [2, "Rough", 60000, 12000, 0, 12000, 48000], ["", "Total", 90000, 21000, 6000, 27000, 63000])
        self.assertEqual((out["billed"]["to_date_cents"], out["billed"]["previous_cents"]), (2_700_000, 2_100_000))
        # Not known, so $6,000 was all it had: nothing bears that out.
        for name in ("Applied For", "Oct", "Draws 1-3"):
            out = self.read(["Item", "Description", "Contract Amount", name, "This Period"], [1, "Mob", 30000, 9000, 6000], [2, "Rough", 60000, 12000, 0])
            self.assertTrue(out["billed"]["problem"], name)
            out = self.read(["Item", "Description", "Contract Amount", name, "This Period", "Balance"], [1, "Mob", 30000, 9000, 6000, 15000], [2, "Rough", 60000, 12000, 0, 48000])
            self.assertIn("balance to finish", out["billed"]["problem"], name)
        out = self.read(["Description", "Contract Amount", "Change Orders", "Current Contract", "Total Billed"], ["Mob", 30000, 0, 30000, 3000], ["Rough", 60000, 0, 60000, 0])
        self.assertNotEqual(out.get("billed", {}).get("to_date_cents"), 9_000_000)

    def test_billed_columns_that_are_percents(self):
        for part in (1, 100):
            rows = [[1, "Mob", 30000, .3 * part, .2 * part, .5 * part], [2, "Rough", 60000, 0, .1 * part, .1 * part]]
            out = self.read(["Item", "Description", "Scheduled Value", "Completed Previous", "This Period", "Completed to Date"], *rows, ["", "Total", 90000])
            self.assertIn("percent", out["billed"]["problem"])
            out = self.read(["Item", "Description", "Scheduled Value", "This Period", "Completed to Date", "% Complete"], *[[*r[:3], r[4], r[5], f"{r[5] * 100 / part:.0f}%"] for r in rows])
            self.assertTrue(out["billed"]["problem"])

    def test_a_retainage_percent_typed_as_a_number(self):
        for pct in (5, 10):
            rows = [billed_row(1, "Mob", 30000, 9000, 6000)[:9] + [pct], billed_row(2, "Rough", 60000, 12000)[:9] + [pct]]
            out = self.read(*self.totalled(*rows))
            self.assertEqual((out["billed"]["to_date_cents"], out["billed"]["retainage_cents"]), (2_700_000, None))
            self.assertIn("percent", out["billed"]["retainage_note"])
        out = self.read(*self.totalled(billed_row(1, "Permit", 1000, 0, 500), billed_row(2, "Fee", 900, 0, 300)))   # $50 and $30: real ones
        self.assertEqual(out["billed"]["retainage_cents"], 8_000)

    def test_dots_between_thousands(self):
        text = "Item;Description;Scheduled Value\n1;Mobilization;30.000\n2;Rough-in;60.000\n;Total;90.000\n"
        for data, name in ((text.encode(), "a.csv"), (text.replace(";", ",").encode(), "a.csv"),
                           (xlsx([["Item", "Description", "Scheduled Value"], ["1", "Mobilization", "30.000"], ["2", "Rough-in", "60.000"]]), "a.xlsx"),
                           (text.replace("30.000", "30.125").replace("60.000", "60.375").encode(), "a.csv")):
            out = sov_sheet.read_file(name, data)
            self.assertEqual(out["lines"], [])
            self.assertIn("could be 30 or 30,", " ".join(out["warnings"]))
        self.assertEqual(sov_sheet.read_text(text.replace(";", "\t"))["lines"], [])
        out = sov_sheet.read_text("Mobilization\t30.000")
        self.assertEqual(out["lines"], [], out)
        # A unit price of 1.375 is one, beside figures that say so; so is a worked-out 512.125 in Excel.
        out = self.read(["Description", "Qty", "Unit", "Unit Price", "Amount"], ["Wire", 1000, "LF", 1.375, 1375], ["Pipe", 100, "LF", 2.5, 250])
        self.assertEqual(out["total_cents"], 162_500)
        out = self.read(["Description", "Scheduled Value"], ["Wire", 512.125], ["Pipe", 2500.5])
        self.assertEqual(out["total_cents"], 51_213 + 250_050)

    def test_change_orders_stay_change_orders(self):
        top = self.HEADS[:3]
        base = [[1, "Mob", 30000], [2, "Rough-in", 60000]]
        for middle in ([["", "CHANGE ORDERS"], ["", "Approved"], [3, "Receptacles", 5000], ["", "Pending"], [4, "Panel", 8000]],
                       [["", "Subtotal", 90000], ["", "CHANGE ORDERS"], [3, "Receptacles", 5000], ["", "Page total", 95000], top, [4, "Panel", 8000]],
                       [["", "Approved Changes"], [3, "Receptacles", 5000], [4, "Panel", 8000], ["", "Total Change Orders", 13000]]):
            out = self.read(top, *base, *middle, ["", "GRAND TOTAL", 103000])
            self.assertEqual([l["description"] for l in out["lines"]], ["Mob", "Rough-in"], middle)
            self.assertIn("2 change order rows, $13,000.00", " ".join(out["warnings"]))
            self.assertEqual(out["check"]["status"], "match")
        out = self.read(top, *base, ["", "CHANGE ORDERS"], ["", "Electrical"], [3, "Receptacles", 5000])
        self.assertIn("(Electrical): the rows under it come after the change orders", " ".join(out["warnings"]))
        out = self.read(top, base[0], ["", "CHANGE ORDERS"], [3, "Receptacles", 5000], ["", "Total Change Orders", 5000], base[1])
        self.assertEqual([l["description"] for l in out["lines"]], ["Mob", "Rough-in"])
        self.assertIn("after the change orders", " ".join(out["warnings"]))

    def test_a_schedule_that_goes_on_to_a_second_sheet(self):
        page = [self.HEADS, billed_row(1, "Mob", 30000, 9000), ["", "Total", 30000, 9000, 0, 0, 9000, "", 21000, 900]]
        out = sov_sheet.read_file("a.xlsx", xlsx(("Page 1", page), ("Page 2", [billed_row(2, "Trim", 10000), billed_row(3, "Fixtures", 20000)])))
        self.assertIn("“Page 2” also has rows with figures", out["warnings"][0])
        self.assertNotEqual(out["check"]["status"], "match")
        self.assertIn("“Page 2”", out["billed"]["problem"])
        for name, rows in (("G702", [["", "ORIGINAL CONTRACT SUM", 30000], ["", "CONTRACT SUM TO DATE", 30000]]), ("Notes", [["", "See the plans"]])):
            out = sov_sheet.read_file("a.xlsx", xlsx((name, rows), ("G703", page)))
            self.assertEqual((out["check"]["status"], out["billed"]["to_date_cents"]), ("match", 900_000), name)

    def test_paid_and_cost_are_not_billed(self):
        for name in ("Paid to Date", "Cost to Date", "Received to Date", "Payments to Date", "Hours to Date"):
            out = self.read(["Description", "Contract Amount", name, "Balance"], ["Mob", 30000, 13500, 16500], ["Rough", 60000, 0, 60000])
            self.assertNotIn("to_date_cents", out.get("billed") or {}, name)
            self.assertIn(f"Not read: {name}, column C.", out["used"])

    def test_a_comma_that_split_a_billed_figure(self):
        head = "Description,Scheduled Value,Previous Application,This Period,Total to Date\n"
        out = sov_sheet.read_file("a.csv", (head.replace(",Total to Date", "") + "Mob,30000,9,000\nRough,60000,12,000\n").encode())
        self.assertIn("split in two by a comma", out["billed"]["problem"])
        out = sov_sheet.read_file("a.csv", (head + "Mob,30000,0,500,500\nRough,60000,9,500,9500\n").encode())
        self.assertTrue(out["billed"]["problem"])
        out = sov_sheet.read_file("a.csv", (head + "Mob,30000,0,500,500\nRough,60000,100,500,600\nTotal,90000,100,1000,1100\n").encode())
        self.assertEqual((out["billed"]["to_date_cents"], out["billed"]["previous_cents"]), (110_000, 10_000))

    def test_rows_past_the_most_that_are_read(self):
        rows = [["Item", "Description", "Scheduled Value"]] + [["", f"Note {i}"] for i in range(1990)] + [[1, "Demo", 10]] * 9 + [[99, "Last", 5000], ["", "Total", 5090]]
        out = self.read(*rows)
        self.assertGreater(len(rows), sov_sheet.MAX_ROWS)
        self.assertIn("Only the first 2,000 rows were read", " ".join(out["warnings"]))

    def test_a_cell_inside_a_cell(self):
        bad = f'<worksheet {NS}><sheetData><row r="1"><c r="A1"><v>1<c r="B1">x</c>2</v></c></row></sheetData></worksheet>'
        self.assertIsInstance(sov_sheet.read_file("a.xlsx", xlsx(bad)), dict)
        self.assertIsInstance(qbo_csv.read_xlsx(xlsx(bad)), dict)

    def test_no_file_holds_the_server(self):
        empty = f'<worksheet {NS}><sheetData><row>{"<c/>" * 599_000}</row></sheetData></worksheet>'
        wide = [["Item", "Description of Work", "Quantity", "Unit Price", "Scheduled Value"] + [f"Alt {i}" for i in range(55)]] + [[i, f"Line {i}", 2, 5, 10, *range(i, i + 55)] for i in range(1990)]
        for name, data in (("a.xlsx", xlsx(empty)), ("a.xlsx", xlsx(*[(f"S{i}", empty) for i in range(12)])), ("a.csv", "\n".join(",".join(map(str, r)) for r in wide).encode())):
            before = time.process_time()
            sov_sheet.read_file(name, data)
            self.assertLess(time.process_time() - before, 3)   # about 1 second; 28 for the twelve sheets before
        # A sheet that would take too long is left out, and the person picks one.
        out = sov_sheet.read_file("a.xlsx", xlsx(("Costs", empty), ("G703", g703(ROWS))))
        self.assertTrue(out["pick_sheet"])
        self.assertEqual(len(sov_sheet.read_file("a.xlsx", xlsx(("Costs", empty), ("G703", g703(ROWS))), sheet=1)["lines"]), 3)

    def test_materials_stored_last_month_and_installed_this_month(self):
        # Last month: $9,000 done, $4,000 stored, $13,000 billed. Now they are in E, F is 0, and D says $9,000.
        for stored in (0, 500):
            out = self.read(*self.totalled(billed_row(1, "Mob", 30000, 9000, 4000, stored), billed_row(2, "Rough", 60000, 12000)))
            self.assertIsNone(out["billed"]["previous_cents"])
            self.assertIn("billed twice", out["billed"]["previous_problem"])
            self.assertIn("total completed and stored to date", out["billed"]["previous_problem"])
            self.assertEqual(out["billed"]["to_date_cents"], 2_500_000 + stored * 100)
        # The same when the column's heading isn't one Duracash knows.
        out = self.read(["Description", "Scheduled Value", "Previous", "This Period", "Yard", "Total to Date"], ["Mob", 30000, 9000, 4000, 0, 13000], ["Total", 30000, 9000, 4000, 0, 13000])
        self.assertIsNone(out["billed"]["previous_cents"])
        self.assertIn("Yard", out["billed"]["previous_problem"])

    def test_what_was_cut_or_left_out_is_said(self):
        out = self.read(["Item", "Description", "Scheduled Value", "This Period", "Balance"], ["01-5000-100-200", "Mob " + "x" * 210, 20000, 0, 20000], ["", "", "", 12000, ""])
        said = " ".join(out["warnings"])
        self.assertIn("the item number is longer than 12 characters and the description is longer than 200", said)
        self.assertIn("Row 3 has figures and no description", said)
        out = self.read(self.HEADS[:3], [1, "Mob", 30000], ["", "From page 1", 30000], [2, "Rough", 60000])
        self.assertEqual([l["description"] for l in out["lines"]], ["Mob", "Rough"])


# SEEDS=5000 SEED_FROM=20000 runs that many sheets from there on: a long run goes in chunks.
SEEDS = range(int(os.environ.get("SEED_FROM", 0)), int(os.environ.get("SEED_FROM", 0)) + int(os.environ.get("SEEDS", 600)))


class OrdinarySheetsTests(unittest.TestCase):
    """The sheets people really have simply load. What is true of each is written here by hand."""

    # The G703 as Excel has it, its headings broken over lines in their cells, one to eight lines each.
    G703 = [
        ["CONTINUATION SHEET", "", "", "", "", "", "AIA DOCUMENT G703", "", "", "PAGE 2 OF 2 PAGES"],
        ["AIA Document G702, APPLICATION AND CERTIFICATION FOR PAYMENT, containing\nContractor's signed certification is attached.", "", "", "", "", "", "APPLICATION NO:", "", "", "3"],
        ["In tabulations below, amounts are stated to the nearest dollar.", "", "", "", "", "", "APPLICATION DATE:", "", "", "10/31/2026"],
        ["A", "B", "C", "D", "E", "F", "G", "", "H", "I"],
        ["ITEM\nNO.", "DESCRIPTION OF WORK", "SCHEDULED\nVALUE", "WORK COMPLETED", "", "MATERIALS\nPRESENTLY\nSTORED\n(NOT IN\nD OR E)", "TOTAL\nCOMPLETED\nAND STORED\nTO DATE\n(D+E+F)", "%\n(G ÷ C)", "BALANCE\nTO FINISH\n(C - G)", "RETAINAGE\n(IF VARIABLE\nRATE)"],
        ["", "", "", "FROM PREVIOUS\nAPPLICATION\n(D + E)", "THIS PERIOD", "", "", "", "", ""],
        ["1", "General Conditions", "18500.00", "9250.00", "3700.00", "0.00", "12950.00", "70%", "5550.00", "1295.00"],
        ["2", "Rough-in, Level 1", "62400.00", "31200.00", "15600.00", "2000.00", "48800.00", "78%", "13600.00", "4880.00"],
        ["3", "Trim & Finish", "27350.50", "0.00", "0.00", "0.00", "0.00", "0%", "27350.50", "0.00"],
        ["4", "Fire Alarm", "10000.00", "0.00", "2500.00", "0.00", "2500.00", "25%", "7500.00", "250.00"],
        ["", "GRAND TOTALS", "118250.50", "40450.00", "21800.00", "2000.00", "64250.00", "54%", "54000.50", "6425.00"],
    ]
    LINES = [("1", "General Conditions", "1", "LS", "18500.00"), ("2", "Rough-in, Level 1", "1", "LS", "62400.00"), ("3", "Trim & Finish", "1", "LS", "27350.50"), ("4", "Fire Alarm", "1", "LS", "10000.00")]

    def quoted(self, rows, between):
        cell = lambda c: '"' + c.replace('"', '""') + '"' if any(x in c for x in ("\n", '"', between)) else c
        return "\n".join(between.join(cell(c) for c in r) for r in rows)

    def test_a_standard_g703_as_a_file_pasted_and_as_csv(self):
        number = lambda c: float(c) if re.fullmatch(r"\d+\.\d\d", c) else float(c[:-1]) / 100 if re.fullmatch(r"\d+%", c) else c
        for how, out in (("xlsx", sov_sheet.read_file("g.xlsx", xlsx([[number(c) for c in r] for r in self.G703]))),
                         ("pasted", sov_sheet.read_text(self.quoted(self.G703, "\t"))),
                         ("csv", sov_sheet.read_file("g.csv", self.quoted(self.G703, ",").encode())),
                         ("csv crlf", sov_sheet.read_file("g.csv", self.quoted(self.G703, ",").replace("\n", "\r\n").encode("utf-8-sig")))):
            with self.subTest(how):
                self.assertEqual(got(out), self.LINES, out.get("ask"))
                self.assertEqual((out["total_cents"], out["check"]["status"], out["check"]["sheet_cents"]), (11_825_050, "match", 11_825_050))
                self.assertTrue(out["used"].startswith("Amount from SCHEDULED VALUE, column C. Description from DESCRIPTION OF WORK, column B."), out["used"])
                self.assertNotIn("Not read", out["used"])
                self.assertIn("Billed to date from TOTAL COMPLETED AND STORED TO DATE, column G.", out["used"])
                self.assertEqual({k: out["billed"].get(k) for k in ("to_date_cents", "stored_cents", "retainage_cents", "previous_cents")},
                                 {"to_date_cents": 6_425_000, "stored_cents": 200_000, "retainage_cents": 642_500, "previous_cents": None})

    ITEMS = [["1", "Mobilization", "5000"], ["2", "Demolition", "12500"], ["3", "Framing", "48000"], ["", "Total", "65500"]]

    def test_item_description_amount_as_people_head_them(self):
        want = [("1", "Mobilization", "1", "LS", "5000.00"), ("2", "Demolition", "1", "LS", "12500.00"), ("3", "Framing", "1", "LS", "48000.00")]
        for amount in ("Amount", "Amt", "Amt.", "Contract Amt", "Contract Amt.", "Sch. Value", "Sched. Value", "Sched Value", "Scheduled Values", "Schedule of Values", "Dollar Amount",
                       "Item Amount", "Line Item Total", "Value", "Total", "Price", "Cost", "Bid", "Base Bid", "Lump Sum", "Client Price"):
            out = sov_sheet.read_text(tabs([["Item", "Description", amount], *self.ITEMS]))
            self.assertEqual((got(out), out["check"]["status"]), (want, "match"), amount)
            self.assertTrue(out["used"].startswith(f"Amount from {amount}, column C. Description from Description, column B."), out["used"])
        for work in ("Desc.", "Trade", "Work Performed", "Scope Item", "Scope of Work", "Category", "Title", "Division"):
            out = sov_sheet.read_text(tabs([["Item", work, "Amount"], *self.ITEMS]))
            self.assertEqual((got(out), out["check"]["status"]), (want, "match"), work)
        for item in ("Div", "Div.", "Division", "CSI", "CSI Code", "Spec Section", "Cost Code"):   # whole numbers there are codes, not money
            out = sov_sheet.read_text(tabs([[item, "Description", "Total"], ["1000", "Mobilization", "5000"], ["2050", "Demolition", "12500"], ["6100", "Framing", "48000"], ["", "Total", "65500"]]))
            self.assertEqual([(l["item"], l["rate"]) for l in out["lines"]], [("1000", "5000.00"), ("2050", "12500.00"), ("6100", "48000.00")], item)

    def test_the_bid_beside_other_money_is_still_asked_about(self):
        out = sov_sheet.read_text("Description\tBudget\tBid\nDemo\t400\t500\nTile\t600\t900")
        self.assertEqual((out["lines"], "Budget" in out["ask"]), ([], True))

    def test_quantity_units_unit_price_total(self):
        rows = [["Description", "Quantity", "Units", "Unit Price", "Total"], ["Curb & gutter", "1200", "LF", "32.50", "39000.00"], ["Sidewalk", "4250", "SF", "6.60", "28050.00"], ["Mobilization", "1", "LS", "7500.00", "7500.00"], ["", "", "", "Total", "74550.00"]]
        out = sov_sheet.read_text(tabs(rows))
        self.assertEqual([x[1:] for x in got(out)], [("Curb & gutter", "1200", "LF", "32.50"), ("Sidewalk", "4250", "SF", "6.60"), ("Mobilization", "1", "LS", "7500.00")])
        self.assertEqual(out["check"]["status"], "match")
        self.assertIn("Unit from Units, column C", out["used"])
        rows[1][2] = "12"      # Units with a number in it is a count, so the two are asked about
        self.assertEqual(sov_sheet.read_text(tabs(rows))["lines"], [])
        # Units alone is how many.
        out = sov_sheet.read_text("Description\tUnits\tUnit Price\tTotal\nDoors\t10\t500\t5000")
        self.assertEqual([x[1:] for x in got(out)], [("Doors", "10", "ea", "500.00")])

    def test_a_procore_style_export(self):
        for first in ("Budget Code Description,Description", "Cost Code Description,Description of Work"):
            out = sov_sheet.read_file("sov.csv", (f"#,Budget Code,{first},Scheduled Value\n1,03-300.S,Concrete.Subcontract,Curb and gutter,\"$39,000.00\"\n"
                                                  "2,03-300.S,Concrete.Subcontract,Sidewalk 4 in.,\"$28,050.00\"\n3,01-500.O,General.Other,Mobilization,\"$7,500.00\"\n,,,Total,\"$74,550.00\"\n").encode())
            self.assertEqual([(l["description"], l["rate"]) for l in out["lines"]], [("Curb and gutter", "39000.00"), ("Sidewalk 4 in.", "28050.00"), ("Mobilization", "7500.00")])
            self.assertIn(f"Not read: Budget Code, column B; {first.split(',')[0]}, column C.", out["used"])
            self.assertEqual(out["check"]["status"], "match")

    def test_a_buildertrend_style_export(self):
        """What the client pays, not what the builder does. A Unit Cost and a Builder Cost stand beside it."""
        head = "Cost Code,Title,Quantity,Unit,Unit Cost,Builder Cost,Markup,Client Price\n"
        body = '0100 - Site,Curb and gutter,1200,LF,32.50,"$39,000.00","$7,800.00","$46,800.00"\n0100 - Site,Sidewalk,4250,SF,6.60,"$28,050.00","$5,610.00","$33,660.00"\n0200 - General,Mobilization,1,LS,7500.00,"$7,500.00","$1,500.00","$9,000.00"\n'
        for total in ("", ',Total,,,,"$74,550.00","$14,910.00","$89,460.00"\n'):
            out = sov_sheet.read_file("estimate.csv", (head + body + total).encode())
            self.assertEqual(out["total_cents"], 8_946_000, out.get("ask"))
            self.assertEqual([l["description"] for l in out["lines"]], ["Curb and gutter", "Sidewalk", "Mobilization"])
            self.assertIn("Amount from Client Price, column H.", out["used"])
            self.assertIn("Builder Cost, column F", out["used"])


class SecondReviewDec24Tests(unittest.TestCase):
    """The second review of Dec 24, finding by finding."""

    def read(self, *rows):
        return sov_sheet.read_text(tabs(rows))

    # ---- work billed is carried only when every line and the total row prove it
    def test_stored_materials_the_total_to_date_leaves_out(self):
        for name in ("Work Completed to Date", "Completed to Date", "Total Completed to Date"):
            for more, cells in ((["% Complete"], (["30%"], ["20%"], ["25%"])), (["Balance to Finish"], (["21000"], ["40000"], ["61000"])), (["% Complete", "Balance to Finish"], (["30%", "21000"], ["20%", "40000"], ["25%", "61000"]))):
                out = self.read(["Description", "Scheduled Value", name, "Stored Materials", *more], ["Mob", 30000, 9000, 0, *cells[0]], ["Rough", 50000, 10000, 8000, *cells[1]], ["Total", 80000, 19000, 8000, *cells[2]])
                self.assertEqual(len(out["lines"]), 2)
                self.assertIn("problem", out["billed"], (name, more))
        out = self.read(["Description", "Scheduled Value", "Previous", "This Period", "Stored Materials", "Total to Date"], ["Mob", 30000, 9000, 0, 0, 9000], ["Rough", 50000, 6000, 4000, 8000, 18000], ["Total", 80000, 15000, 4000, 8000, 27000])
        self.assertEqual((out["billed"]["to_date_cents"], out["billed"]["stored_cents"]), (2_700_000, 800_000))

    GOOD = [["Description", "Scheduled Value", "Previous Application", "This Period", "Materials Stored", "Total to Date", "Balance to Finish"],
            ["Mob", 30000, 9000, 1000, 0, 10000, 20000], ["Rough", 50000, 6000, 4000, 8000, 18000, 32000], ["Trim", 20000, 0, 0, 0, 0, 20000], ["Total", 100000, 15000, 5000, 8000, 28000, 72000]]

    def test_any_figure_that_does_not_fit_takes_the_offer_away(self):
        self.assertEqual(self.read(*self.GOOD)["billed"]["to_date_cents"], 2_800_000)
        for r in range(1, 5):
            for c in range(2, 7):
                rows = [list(x) for x in self.GOOD]
                rows[r][c] += 100
                billed = self.read(*rows).get("billed")
                self.assertTrue(billed and billed.get("problem"), (r, c, billed))
        for name, column in (("Gross Billed", (10000, 18000, 0, 28000)), ("", (0, 250, 0, 250)), ("Paid to Date", (9000, 6000, 0, 15000)), ("Change Orders", (0, 700, 0, 700))):   # money nobody read
            rows = [[*x, y] for x, y in zip(self.GOOD, (name, *column))]
            out = self.read(*rows)
            self.assertTrue(out.get("ask") or out["billed"].get("problem"), name)
        self.assertIn("problem", self.read(*self.GOOD[:4])["billed"], "no total row")
        # A percent alone doesn't prove what was billed.
        out = self.read(["Description", "Scheduled Value", "Total to Date", "% Complete"], ["Mob", 30000, 15000, "50%"], ["Total", 30000, 15000, "50%"])
        self.assertIn("problem", out["billed"])

    def test_a_bare_total_beside_the_scheduled_value(self):
        for name in ("Total", "Total Amount"):
            rows = [["Description", "Scheduled Value", "Previous Application", "This Period", "Materials Stored", name, "Balance to Finish"], *self.GOOD[1:]]
            out = self.read(*rows)
            self.assertEqual((out["total_cents"], out["billed"].get("to_date_cents")), (10_000_000, 2_800_000), out)
            self.assertEqual(self.read(*rows[:2], ["Rough", 50000, 6000, 4000, 8000, 18500, 32000], *rows[3:])["lines"], [], "one row that doesn't add up, and it is asked")
        self.assertTrue(self.read(["Description", "Scheduled Value", "Total"], ["Mob", 30000, 9000])["ask"])

    def test_work_billed_is_said_even_when_it_cannot_be_carried(self):
        for name, left in (("Billed", "Balance"), ("Invoiced", "Remaining"), ("Work Completed", "Balance to Finish")):
            rows = [["Description", "Scheduled Value", name, left], ["Mob", 30000, 9000, 21000], ["Rough", 50000, 0, 50000], ["Total", 80000, 9000, 71000]]
            self.assertEqual(self.read(*rows)["billed"].get("to_date_cents"), 900_000, name)
            rows[1][3] = 20000
            self.assertIn("problem", self.read(*rows)["billed"], name)
        for rows in ([["Description", "Scheduled Value", "Balance to Finish"], ["Mob", 30000, 21000], ["Total", 30000, 21000]],
                     [["Description", "Scheduled Value", "% Complete"], ["Mob", 30000, "30%"], ["Total", 30000, "30%"]],
                     [["Description", "Scheduled Value", "Billed"], ["Mob", 30000, 9000], ["Total", 30000, 9000]]):
            self.assertIn("problem", self.read(*rows)["billed"], rows[0])
        for rows in ([["Description", "Scheduled Value", "% of Total"], ["Mob", 30000, "60%"], ["Rough", 20000, "40%"]], [["Description", "Scheduled Value", "%"], ["Mob", 30000, "60%"]],
                     [["Description", "Scheduled Value", "Balance to Finish"], ["Mob", 30000, 30000]], [["Description", "Scheduled Value", "% Complete"], ["Mob", 30000, "0%"]]):
            self.assertFalse(self.read(*rows).get("billed"), rows[0])

    # ---- change orders
    LEFT_OUT = ("Change Order 1 - outlets", "C.O. #1 outlets", "Owner Change Order #1", "Change Directive 1", "CCD #1 outlets", "PCO 4", "Contract Modification No. 1", "Approved CO #1 outlets",
                "OCO #1 outlets", "SCO #1 outlets", "Subcontract Change Order 1")
    MAY_BE = ("C/O 1 outlets", "CO1 outlets", "CO-01 outlets", "COR 3 outlets", "Mod 1 - outlets", "Extra Work Order 1", "Bulletin 2 outlets", "Change #1 outlets", "Add: CO 1 outlets", "ASI #4 outlets", "T&M Ticket 14",
              "CO 2 outlets", "PCO 2 outlets", "CO 12 detectors")
    ITEMS_OUT = ("CO-1", "CO 001", "PCO#2", "OCO-1", "SCO 1", "C.O.1", "CCO 1")
    TITLES = ("CHANGE ORDERS", "APPROVED CHANGE ORDERS", "CHANGE ORDERS TO DATE", "CO's", "C.O.s", "COs", "Approved COs", "Changes", "CONTRACT CHANGES", "CHANGE ORDER SUMMARY", "OWNER CHANGE ORDERS",
              "SUBCONTRACT CHANGE ORDERS", "EXECUTED CHANGE ORDERS", "SIGNED CHANGE ORDERS", "Contract Modifications", "Additional Work / Change Orders", "PENDING COs", "List of Change Orders", "DIVISION 99 - CHANGE ORDERS")
    WORK = ("CO2 sensors", "CO 2 sensors", "CO-2 sensors", "CO detectors, 12", 'C.O. 4" cleanout', "C.O. 4 inch cleanout", "Wire per CO 2 layout", "Mobilize, Denver CO 80202", "Modular casework 2", "Model 12 pump",
            "Change filters 3 units", "Bulletin board 4x6", "Install 4 cleanouts C.O.", "Changeout 2 pumps", "SCOPE 2 lighting")
    WORK_TITLES = ("Base contract (change orders listed below)", "Contract work, no change orders", "Work excluding change orders", "Original contract, not including change orders", "CO2 systems", "Division 26")

    def kind(self, *extra):
        """How the added rows came in: "out" (left out and named), "warned" (a line that may be a change order) or "line"."""
        out = self.read(["Item", "Description", "Scheduled Value"], [1, "Mobilization", 5000], [2, "Demo", 12500], [3, "Framing", 48000], *extra, ["", "GRAND TOTAL", 69000])
        said = " ".join(out["warnings"])
        if len(out["lines"]) == 3:
            self.assertEqual(out["total_cents"], 6_550_000)
            self.assertIn("1 change order row, $3,500.00, left out", said)
            return "out"
        self.assertEqual((len(out["lines"]), out["total_cents"]), (4, 6_900_000))
        return "warned" if "Row 5 (" in said and "may be a change order" in said or "Row 6 (" in said and "may be a change order" in said else "line"

    def test_the_ways_a_change_order_is_written(self):
        self.assertEqual({w: self.kind([4, w, 3500]) for w in self.LEFT_OUT}, dict.fromkeys(self.LEFT_OUT, "out"))
        self.assertEqual({w: self.kind([4, w, 3500]) for w in self.MAY_BE}, dict.fromkeys(self.MAY_BE, "warned"))
        self.assertEqual({w: self.kind([w, "Added outlets", 3500]) for w in self.ITEMS_OUT}, dict.fromkeys(self.ITEMS_OUT, "out"))
        self.assertEqual(self.kind(["CE-01", "Added outlets", 3500]), "warned")
        self.assertEqual({w: self.kind(["", w, ""], [4, "Added outlets", 3500]) for w in self.TITLES}, dict.fromkeys(self.TITLES, "out"))
        self.assertEqual(self.kind(["", "Extra Work", ""], [4, "Added outlets", 3500]), "warned")

    def test_work_that_only_looks_like_a_change_order_stays(self):
        self.assertEqual({w: self.kind([4, w, 3500]) for w in self.WORK}, dict.fromkeys(self.WORK, "line"))
        self.assertEqual({w: self.kind(["", w, ""], [4, "Added outlets", 3500]) for w in self.WORK_TITLES}, dict.fromkeys(self.WORK_TITLES, "line"))

    # ---- what the client pays
    def test_a_cost_is_never_taken_for_the_price(self):
        for sell in ("Client Price", "Owner Price", "Sell Price", "Bid Amount", "Total Price", "Price"):
            for middle in (["Unit Cost", "Builder Cost", "Markup $"], ["Unit Cost", "Total Cost", "Markup"], ["Unit Cost", "Cost", "Profit"]):
                for total in ([], [["Total", "", "", 47000, 9400, 56400]]):
                    out = self.read(["Description", "Qty", *middle, sell], ["Curb", 1200, 32.5, 39000, 7800, 46800], ["Walk", 10, 800, 8000, 1600, 9600], *total)
                    self.assertIn(out.get("total_cents") if out["lines"] else None, (None, 5_640_000), (sell, middle, total))
        out = self.read(["Description", "Qty", "Unit Cost", "Builder Cost", "Markup"], ["Curb", 1200, 32.5, 39000, 7800], ["Walk", 10, 800, 8000, 1600])
        self.assertEqual(out["lines"], [])
        out = self.read(["Description", "Labor", "Material", "Markup", "Total"], ["Curb", 400, 500, 100, 1000], ["Walk", 40, 50, 10, 100])
        self.assertEqual(out["total_cents"], 110_000)

    # ---- the file itself
    def test_a_stray_quote_does_not_swallow_the_rows_after_it(self):
        for between in ("\t", ","):
            rows = [f"{k}{between}Room {k}{between}{k}000" for k in range(1, 12)]
            rows[1], rows[9] = f'2{between}"North wing{between}2000', f'10{between}x"{between}10000'
            out = sov_sheet.read_file("a.csv", ("\n".join([f"Item{between}Description{between}Amount", *rows])).encode())
            self.assertEqual((len(out["lines"]), out["total_cents"]), (11, 6_600_000), out["lines"])

    def test_notes_beside_the_amounts(self):
        out = self.read(["Item", "Description", "Amount", ""], [1, "Mob", 5000, "ask Joe"], [2, "Demo", 12500, ""], ["", "Total", 17500, "checked"])
        self.assertEqual((out["total_cents"], out["check"]["status"]), (1_750_000, "match"))
        out = self.read(["Item", "Description", "Amount", ""], [1, "Mob", 5000, "plus 500 tax"], [2, "Demo", 12500, ""])
        self.assertTrue(out.get("ask") or any("Row 2 (Mob)" in w for w in out["warnings"]))

    def test_the_title_block_again_on_page_two_and_a_signature(self):
        block = [["CONTINUATION SHEET", "", "", "", "PAGE 1 OF 2"], ["", "APPLICATION NO:", "", "", 4]]
        head = ["Item", "Description of Work", "Scheduled Value", "Total to Date", "Balance to Finish"]
        out = self.read(*block, head, [1, "Mob", 30000, 9000, 21000], ["CONTINUATION SHEET", "", "", "", "PAGE 2 OF 2"], block[1], head, [2, "Rough", 50000, 10000, 40000], ["", "GRAND TOTAL", 80000, 19000, 61000],
                        ["", "Signature:", "", "Date:", "10/05/2026"])
        self.assertEqual([l["description"] for l in out["lines"]], ["Mob", "Rough"])
        self.assertEqual((out["check"]["status"], out["billed"].get("to_date_cents")), ("match", 1_900_000), out["billed"])
        self.assertIn("Rows 5 and 6: the title above the headings again, skipped.", out["notes"])
        self.assertIn("Signature:", " ".join(out["notes"]))
        out = self.read(*block, head, [1, "Mob", 30000, 9000, 21000], ["", "Permit", "", "TBD", 500])
        self.assertIn("Permit", " ".join(out["warnings"]), "money on the row, so it isn't a signature")

    # ---- what was used is always said
    def test_every_read_says_what_it_used(self):
        for out, words in ((self.read(["Work", "Sch. Value"], ["Mob", 5000]), "Amount from Sch. Value, column B. Description from Work, column A."),
                           (self.read(["Work", "Qty", "Unit Price"], ["Doors", 10, 500]), "Quantity from Qty, column B. Unit price from Unit Price, column C. Description from Work, column A."),
                           (self.read(["Qty", "Work", "Bid. Price"], [10, "Doors", 5000], [4, "Windows", 2000], ["", "TOTAL", 7000]), "column C, as each whole line's price"),
                           (sov_sheet.read_text("Mob\t5000\nRough\t900", ["description", "amount"]), "Amount from column B. Description from column A."),
                           (sov_sheet.read_text("Mob\t5000\nRough\t900"), "No headings")):
            self.assertIn(words, out["used"])
            self.assertTrue(out["columns"], "with the way to change it")


def nothing_unsaid(test, grid, out, where):
    """What has to hold for any sheet that loads, worked out here from the sheet itself: "agrees" is arithmetic
    on what was loaded, and every column and every row with a figure is a line, read, or named."""
    billed = out.get("billed") or {}
    said = [*out["warnings"], *out["notes"], out["check"]["message"], out["used"], billed.get("problem", ""), billed.get("previous_problem", ""), billed.get("retainage_note", "")]
    whole = " ".join(said)
    dollars = lambda x: round(float(x.replace("$", "").replace(",", "")) * 100)
    cents = sum(sov.extend(sov.to_milli(l["quantity"]), sov.to_cents(l["rate"])) for l in out["lines"] if l["rate"])
    cents += sov.markup(cents, sov.to_bp(out["op_pct"])) if out["op_pct"] else 0
    test.assertEqual(out["total_cents"], cents, where)
    if out["check"]["status"] == "match" and "sheet's total" in out["check"]["message"]:
        left = sum(dollars(x) for x in re.findall(r"(?:change orders|other rows) of (-?\$[\d,.]+\d)", out["check"]["message"]))
        test.assertEqual(cents + left, out["check"]["sheet_cents"], where)
    figure = lambda x: bool(re.fullmatch(r"[-($\s]*[\d,.]*[1-9][\d,.]*[)%\s-]*", str(x)))
    start = next((k for k, r in enumerate(grid) if sum(figure(x) for x in r) > 1 and any(re.search(r"[A-Za-z]{3}", str(x)) for x in r) and not any("PAGE" in str(x) or "APPLICATION" in str(x) for x in r)), len(grid))
    start = max([start, *(int(n) for n in re.findall(r"Row (\d+) \([^)]*\) skipped: text above|headings read are on row (\d+)", whole) for n in n if n)])
    end = next((int(m[1]) - 1 for m in [re.search(r"Row (\d+) starts a second table", whole)] if m), len(grid))
    letters = set(re.findall(r"column ([A-Z]{1,2})\b", whole)) | set(re.findall(r"\b([A-Z]{1,2}) \(“", whole))
    fields = {c["n"]: c["field"] for c in out["columns"]}
    wide = max(map(len, grid))
    if any(str(x).strip() for r in grid for x in r[sov_sheet.MAX_COLS:]):
        test.assertIn(f"first {sov_sheet.MAX_COLS} columns", whole, (where, "columns past the last one read"))
    for c in range(min(wide, sov_sheet.MAX_COLS)):
        field = fields.get(c, "")
        beside = next((k for k in range(c - 1, -1, -1) if any(c["n"] == k and c["heading"] for c in out["columns"])), None)
        if fields.get(beside) and not any(x["n"] == c and x["heading"] for x in out["columns"]) and not any(c < len(r) and figure(r[c]) and r[beside] for r in grid[start:end]):
            continue           # a merged heading, over a figure that stands beside it
        if not out["header"]:
            break              # read with no headings, and it says so
        if (not field or field in ("previous", "this", "stored", "to_date") and not billed) and any(c < len(r) and figure(r[c]) for r in grid[start:end]):
            test.assertIn(sov_sheet.column_letter(c), letters, (where, "a column with figures that nothing speaks of"))
    rows = set()
    for m in re.finditer(r"\bRows? (\d+(?:(?:, | and | to )\d+)*)(?! more)", whole):
        for a, b in re.findall(r"(\d+)(?: to (\d+))?", m[1]):
            rows |= set(range(int(a), int(b or a) + 1))
    lines = [l["description"] for l in out["lines"]]
    items = [c for c, f in fields.items() if f == "item"]
    for k in range(start, end):
        words = [" ".join(str(x).split()) for x in grid[k] if re.search(r"[A-Za-z]{2}", str(x)) and not re.fullmatch(r"#\S+", str(x))]
        lost = any(re.fullmatch(r"#(?!DIV)\S+", str(x)) for x in grid[k])
        if not lost and not any(figure(x) for c, x in enumerate(grid[k]) if c not in items) or k + 1 in rows:
            continue
        if words and not lost and any(w[:200] in d for w in words for d in lines) or not lost and any(re.search(r"total|forward", w, re.I) for w in words):
            continue
        if words and any(w[:40] in n for w in words for n in out["notes"]):
            continue           # a section's title, with something under no heading beside it
        if out["op_pct"] and any("rofit" in w or "verhead" in w for w in words):
            continue
        test.fail((where, f"row {k + 1} isn't a line and nothing speaks of it"))
    # A word or a mark where the value goes is not an empty cell, and a quantity that didn't come in is said.
    at = {f: next((c["n"] for c in out["columns"] if c["field"] == f), None) for f in ("amount", "quantity", "description")}
    cell = lambda r, f: " ".join(str(r[at[f]]).split()) if at[f] is not None and at[f] < len(r) else ""
    loaded = {l["description"]: l for l in out["lines"]}
    for k in range(start, end):
        line = loaded.get(cell(grid[k], "description"))
        if line and k + 1 not in rows:
            test.assertNotRegex(cell(grid[k], "amount"), MARKED, (where, f"row {k + 1} has no value, and one was worked out for it"))
            if at["amount"] is not None and figure(q := cell(grid[k], "quantity")) and len(loaded) == len(out["lines"]):
                test.assertEqual(float(q.replace(",", "")), float(line["quantity"]), (where, f"row {k + 1} came in with another quantity"))
    # What a heading says in brackets, or after its name, is seen.
    top = grid[start - 1] if start else []
    for c in out["columns"]:
        h, field = " ".join(c["heading"].lower().split()), c["field"]
        if re.search(r"\b(?:each|per (?:unit|lf|sf))\b", h) and "rate" not in fields.values() and not (field == "amount" and at["quantity"] is not None and any(l["quantity"] != "1" for l in out["lines"]) and out["check"]["status"] == "match"):   # beside a unit price, or quantity times cost with the total agreeing, the figures settle it
            test.assertNotEqual(field, "amount", (where, h))
        if field == "amount" and re.search(r"\bcos\b|with change orders|\brevised\b", h) and not all(cell(r, "amount") in [" ".join(str(x).split()) for k, x in enumerate(r) if k != at["amount"] and "hange" in str(top[k] if k < len(top) else "")] for r in grid[start:end] if figure(cell(r, "amount"))):   # a first load, where the change is the whole value
            test.assertIn("change order", whole, (where, h))
        if billed and not billed.get("problem") and field in ("previous", "this", "to_date"):
            test.assertNotRegex(h, r"\bnet\b|\b(?:after|excl\w*\.?|less) ret", (where, h))
        if billed.get("retainage_cents") is not None and f"column {c['letter']}" in out["used"].partition("Retainage from ")[2].split(".")[0]:
            test.assertNotRegex(h, r"\bperiod\b|\breleased\b|\bpaid\b|\bprevious\b|\bcurrent\b", (where, h))
    if billed.get("retainage_cents"):
        for c, h in enumerate(grid[next((k for k, r in enumerate(grid) if any("etain" in str(x) for x in r)), 0)]):
            if re.search(r"Retainage (?:Released|Paid|Balance)|Net Retainage", str(h)) and any(c < len(r) and figure(r[c]) for r in grid[start:end]):
                test.assertRegex(out["used"], r"Retainage from (?:Net Retainage|Retainage Balance)", where)


MARKED = r"(?i)^(?:nic|n\.i\.c\.|included|incl\.?|n/a|none|\$?\s*-+)$"
FOR_ONE = re.compile(r"\(each\)|Each$|\(per unit\)|per LF$")
QUALIFIERS = ["(Net)", "(after retainage)", "(excl. retainage)", "(This Period)", "This Period", "(Released)", "(Paid)", "(Previous)", "(Current)", "for Period", "(incl. COs)", "(with change orders)", "(Revised)", "(each)", "Each", "(per unit)", "per LF"]


def made_worse(rng, grid, lines):
    """The sheet with one more column, or a row, of the kinds that were once passed over in silence; lines
    are the names of the rows that are lines."""
    grid, width = [list(r) for r in grid], max(map(len, grid))
    top = next((k for k, r in enumerate(grid) if sum(1 for x in r if x) > 1 and not any(re.search("PAGE|APPLICATION NO", str(x)) for x in r)), 0)
    is_line = lambda r: any(str(x) in lines for x in r)
    what = rng.choice(["Retainage Released", "Net Retainage", "Retainage Paid", "CO #", "Quantity Installed to Date", "Total Installed", "Override", "Cost Code", "Notes", "Net Billed to Date", "lookup", "lookup", "words", "bracket", "bracket", "bracket", "bracket", "wide"])
    if what == "bracket":      # a heading that says more, or something else, in brackets
        c = rng.choice([c for c, x in enumerate(grid[top]) if str(x).strip() and not re.search(r"(?i)item|no\.|#|desc|work|code|unit$|uom|%", str(x))] or [0])
        more, heads = rng.choice(QUALIFIERS), list(grid[top])
        for r in grid:
            if r == heads:     # on every page
                r[c] = f"{r[c]} {more}"
        return grid
    if what == "wide":         # and figures out past the last column that is read
        more = max(0, 60 - width) + rng.randint(1, 5)
        return [[*r, *[""] * (width - len(r)), *((f"Area {n}" if k == top else str(rng.randint(1, 9)) if n == more - 1 and is_line(r) else "") for n in range(more))] for k, r in enumerate(grid)]
    if what in ("lookup", "words"):
        at = next((k for k in range(len(grid) - 1, 0, -1) if is_line(grid[k])), None)
        if at is not None:
            grid.insert(at + 1, [("#N/A" if what == "lookup" else "see addendum" if c == width - 1 else "") for c in range(width)])
        return grid
    cell = {"CO #": lambda: "", "Cost Code": lambda: f"{rng.randint(1, 32):02d}-{rng.randint(100, 900)}", "Notes": lambda: rng.choice(["", "by others", "see plans"])}.get(what, lambda: rng.choice(["", "0.00", f"{rng.randint(1, 900000) / 100:.2f}"]))
    return [[*r, *[""] * (width - len(r)), what if k == top else cell() if is_line(r) else ""] for k, r in enumerate(grid)]


class NeverSilentlyWrongTests(unittest.TestCase):
    """Generated G703s: whatever the layout, each line read is the sheet's own value, and anything that
    isn't loaded or doesn't add up is said."""

    def sheet(self, rng):
        cols = ["item", "description", "amount", "previous", "this", "stored", "to_date", "pct", "balance", "retainage"]
        if rng.random() < 0.3:
            cols = [c for c in cols if c in ("description", "amount") or rng.random() < 0.7]
        if rng.random() < 0.2:
            cols.insert(rng.randrange(len(cols) + 1), "odd")
        if rng.random() < 0.15:
            rng.shuffle(cols)
        heads = {c: rng.choice(HEADINGS[c]) for c in cols}
        if rng.random() < 0.15:   # a heading that says nothing plain
            heads[rng.choice(cols)] = rng.choice(["", "Total", "Amount", "Value", "Work"])
        truth, rows = [], []
        n = 0

        def figures(value):
            previous = rng.choice([0, 0, value // 4, value // 3])
            this = rng.choice([0, value // 5])
            stored = rng.choice([0, 0, 0, value // 10])
            g = previous + this + stored
            return {"amount": value, "previous": previous, "this": this, "stored": stored, "to_date": g, "balance": value - g, "retainage": g // 10}

        def put(kind, item, desc, f):
            row = {"item": item, "description": desc, "odd": rng.choice(["", "see plans", "12", "400.00"])}
            for k, v in f.items():
                row[k] = money_text(rng, v)
            if f and f.get("amount"):
                row["pct"] = f"{100 * f['to_date'] / f['amount']:.0f}%"
            rows.append((kind, row))

        for section in range(rng.randint(1, 4)):
            if rng.random() < 0.5:
                put("title", "", f"DIVISION {section + 1}", {})
            start = len(truth)
            for _ in range(rng.randint(1, 6)):
                n += 1
                f = figures(rng.randint(1, 9_000_000))
                name = rng.choice(["Rough-in", "Panels, 200A", "Level 2 trim", "1/2\" conduit", "Mobilization", "CO2 sensors", "Overhead doors", "Station layout"]) + f" {chr(65 + n % 26)}"
                truth.append((name, f))
                put("line", str(n), name, f)
            if rng.random() < 0.5:
                put("sub", "", rng.choice(["Subtotal", "SUB-TOTAL", f"Division {section + 1} Total"]), {k: sum(f[k] for _, f in truth[start:]) for k in f})
            if rng.random() < 0.2:
                rows.append(("head", None))
            if rng.random() < 0.3:
                rows.append(("blank", {}))
        self.credit = self.markup = None
        if rng.random() < 0.12:   # a deduct above the total, and a percent taken on what is left
            f = {**dict.fromkeys(figures(0), 0), "amount": -min(sum(f["amount"] for _, f in truth) // 2, rng.randint(1, 500_000))}
            self.credit = {**f, "balance": f["amount"]}
            put("line", "", "Deduct per bid", self.credit)
        if rng.random() < 0.15:
            pct = rng.choice([5, 10, 15])
            value = sov.markup(sum(f["amount"] for _, f in truth) + (self.credit or {"amount": 0})["amount"], pct * 100)
            self.markup = {**dict.fromkeys(figures(0), 0), "amount": value, "balance": value}
            shown = rng.random() < 0.8
            put("op", "", f"Overhead and Profit {pct}%", self.markup if shown else {})
        extra = []
        if rng.random() < 0.3:
            f = figures(rng.choice([-1, 1]) * rng.randint(100, 500_000)) if rng.random() < 0.5 else {**figures(0), "amount": 125_000, "balance": 125_000}
            f = {**dict.fromkeys(f, 0), "amount": f["amount"], "balance": f["amount"]}
            extra.append(f)
            put("co", rng.choice(["CO-1", "", "PCO 4"]), rng.choice(["Change Order 1", "CO #1 added outlets", "Change order #3"]), f)
        everything = [f for _, f in truth] + extra + [f for f in (self.credit, self.markup) if f]
        wrong_total = rng.random() < 0.15
        if rng.random() < 0.7:
            total = {k: sum(f[k] for f in everything) for k in everything[0]}
            if wrong_total:
                total["amount"] += rng.choice([-100, 1, 5_000_00])
            put("total", "", rng.choice(["GRAND TOTAL", "Total", "TOTALS", "Contract Total", ""]), total)
        head = [heads[c] for c in cols]
        split = rng.random() < 0.4
        top = [[h.split(" ", 1)[0] for h in head], [h.split(" ", 1)[1] if " " in h else "" for h in head]] if split else [head]
        out = [[f"Project {k}"] + [""] * (len(cols) - 1) for k in range(rng.choice([0, 0, 1, 3]))] + top
        if rng.random() < 0.4:
            out.append([chr(65 + k) for k in range(len(cols))])
        damage = rng.random() < 0.15
        for kind, row in rows:
            if kind == "head":
                out += top
                continue
            cells = [row.get(c, "") for c in cols]
            if damage and kind == "line" and rng.random() < 0.3:   # a cell typed over
                k = rng.randrange(len(cells))
                if cols[k] in ("amount", "to_date", "balance"):
                    cells[k] = rng.choice(["TBD", "(1,000", "1.000,00", "#REF!", "5 000"])
            out.append(cells)
        return out, truth, extra, wrong_total

    def test_a_few_hundred_layouts(self):
        read = asked = carried = 0
        for seed in SEEDS:
            rng = random.Random(seed)
            grid, truth, extra, _ = self.sheet(rng)
            if rng.random() < 0.25:
                grid = made_worse(rng, grid, {name for name, _ in truth})
            how = rng.choice(["tab", "xlsx", "csv"])
            if how == "tab":
                out = sov_sheet.read_text("\n".join("\t".join(r) for r in grid))
            elif how == "xlsx":
                numbers = lambda c: float(c.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})*\.\d\d|\d+\.\d\d", c) else c
                out = sov_sheet.read_file("a.xlsx", xlsx([[numbers(c) for c in r] for r in grid]))
            else:
                body = io.StringIO()
                import csv
                csv.writer(body).writerows(grid)
                out = sov_sheet.read_file("a.csv", body.getvalue().encode())
            where = f"seed {seed} {how}\n" + "\n".join(" | ".join(r) for r in grid) + "\n" + json.dumps(out, ensure_ascii=False)[:3000]
            self.assertNotIn("error", out, where)
            if out.get("ask"):
                self.assertEqual(out["lines"], [], where)
                asked += 1
                continue
            read += 1
            nothing_unsaid(self, grid, out, where)
            if any(FOR_ONE.search(x) for r in grid for x in r):
                continue           # the value's own heading now says it is for one: read as it says
            names = {name: f for name, f in truth}
            # Words in a column with no heading may follow the description; a figure there never does.
            worth = {re.sub(r"( see plans| TBD)+$", "", l["description"]): sov.extend(sov.to_milli(l["quantity"]), sov.to_cents(l["rate"])) for l in out["lines"]}
            self.assertEqual(len(worth), len(out["lines"]), where)
            priced = [worth.pop(name) for name in list(worth) if name.startswith("Overhead and Profit")]   # the percent's own row, at its dollars
            if set(worth) == set(names) and self.markup and (priced or out["op_pct"]) and "(Deduct per bid): Scheduled value must" not in " ".join(out["warnings"]):   # an unread deduction, named, isn't in what the percent is of
                self.assertEqual(out["total_cents"] - sum(worth.values()), self.markup["amount"], where)
            for name, cents in worth.items():
                if f"({name}) may be the sheet's total" in " ".join(out["warnings"]):
                    self.assertNotEqual(out["check"]["status"], "match", where)
                    continue           # a total typed wrong, with only a note for its name
                self.assertIn(name, names, where)   # no subtotal, title or change order comes in as a line
                self.assertEqual(cents, names[name]["amount"], where)
            if not out["op_pct"]:
                self.assertEqual(out["total_cents"], sum(worth.values()) + sum(priced), where)
            if self.credit and not any("load them on their own" in w for w in out["warnings"]):
                self.assertTrue(any("(Deduct per bid)" in w for w in out["warnings"]), where)
            for name in set(names) - set(worth):
                self.assertTrue(any(f"({name})" in w for w in out["warnings"]), where)
            if out["check"]["status"] == "match":
                lines = sum(f["amount"] for f in [*names.values(), *(x for x in (self.credit, self.markup) if x)])   # its total is of the lines, or of the lines and the change orders
                self.assertIn(out["check"]["sheet_cents"], (lines, lines + sum(f["amount"] for f in extra)), where)
                self.assertEqual(set(worth), set(names), where)
            if extra and extra[0]["amount"]:
                self.assertTrue(any("change order row" in w or "(C" in w for w in out["warnings"]), where)
            billed = out.get("billed")
            if billed and not billed.get("problem"):
                carried += 1
                if billed["to_date_cents"] is not None and any("Date" in c or "DATE" in c for r in grid for c in r):
                    self.assertEqual(billed["to_date_cents"], sum(f["to_date"] for f in names.values()), where)
                if billed["previous_cents"]:
                    self.assertEqual(billed["previous_cents"], sum(f["previous"] for f in names.values()), where)
                if billed["retainage_cents"] is not None:
                    self.assertEqual(billed["retainage_cents"], sum(f["retainage"] for f in names.values()), where)
        self.assertGreater(read, len(SEEDS) * .66)
        self.assertGreater(asked, len(SEEDS) * .015)
        self.assertGreater(carried, len(SEEDS) * .15)


    QUANTITY = ["Qty", "Quantity", "Plan Quantity", "Approx. Qty", "Est. Quantity", "Bid Qty", "Takeoff", "Contract Qty", "No. Req'd", "Count"]
    RATE = ["Unit Price", "Unit Cost", "Price", "Cost", "Rate", "$/Unit", "Bid Price", "Price per Unit"]
    VALUE = ["Scheduled Value", "Amount", "Total", "Extension", "Price", "Cost", "Line Total", "Bid", "Contract Amount", "Current Contract", "Sell Price"]
    BILLED = {"previous": ["Previous Application", "Prev. Billed", "Billed to Last", "Prior Billings", "Earned Previously", "Last Month", "Previously Paid"],
              "this": ["This Period", "Current Period", "Billed This Month", "Work This Period", "Current Amount Due"],
              "stored": ["Materials Presently Stored", "Stored", "On Site"],
              "to_date": ["Total Completed and Stored to Date", "Total Billed", "Billed to Date", "Earned", "Total to Date"],
              "balance": ["Balance to Finish", "Remaining", "To Go"], "retainage": ["Retainage", "Retention Held", "Holdback"]}
    OTHER = ["Paid to Date", "Cost to Date", "Change Orders", "Original Budget", "Labor", "Material", "Cost", "Hours", "Received to Date", "Last Year"]

    def hard_sheet(self, rng):
        """(sheets, lines {name: figures}, change orders, what each figure is off by) of a schedule with the
        layouts a reader is most tempted to guess at: headings nobody listed, percents typed as numbers, a dot
        for thousands, change orders over pages and under subheadings, a second sheet, stored materials that
        were installed since."""
        priced = rng.random() < 0.45                      # quantity and price, or a value and what is billed
        cols = ["item", "description", "quantity", "unit", "rate", "amount"] if priced else ["item", "description", "amount", "previous", "this", "stored", "to_date", "pct", "balance", "retainage"]
        if priced:
            cols = [c for c in cols if c == "description" or rng.random() < {"rate": 0.95, "quantity": 0.95, "amount": 0.4}.get(c, 0.7)]
            cols += [] if {"rate", "amount"} & set(cols) else ["rate"]
        else:
            cols = [c for c in cols if c in ("description", "amount") or rng.random() < 0.75]
        long = "amount" in cols and priced and rng.random() < 0.08   # more lines than warnings are said for, and one for each
        clean = not priced and rng.random() < 0.4         # nothing in the way of carrying what is billed, but how it is laid out
        for name in rng.sample(self.OTHER, 0 if clean else rng.choice([0, 0, 1, 2])):
            cols.insert(rng.randrange(1, len(cols) + 1), "other:" + name)
        heads = {"item": "Item", "description": rng.choice(["Description of Work", "Description"]), "unit": "Unit", "pct": rng.choice(["%", "% Complete"]),
                 "quantity": rng.choice(self.QUANTITY), "rate": rng.choice(self.RATE), "amount": rng.choice(self.VALUE if priced else [*self.VALUE[:1] * 6, *self.VALUE]),
                 **{c: rng.choice(self.BILLED[c][:1] * 4 + self.BILLED[c]) for c in self.BILLED}, **{c: c[6:] for c in cols if c.startswith("other:")}}
        whole_price = priced and "amount" not in cols and heads["rate"] in ("Price", "Cost", "Bid Price") and ("quantity" not in cols or rng.random() < 0.6)   # the price is the whole line's
        percents = rng.choice(["", "", "", "part", "whole"]) if not priced and not clean else ""
        flat_retainage = rng.random() < 0.15
        dots = not clean and rng.random() < 0.15
        bare = "stored" in cols and rng.random() < 0.25   # the total to date, and the balance, are of the work alone
        lines, orders = {}, {}

        def figures():
            q = rng.choice([1, 4, 10, 120, 1200])
            value = q * rng.randint(2, 9000) * rng.choice([25, 100, 1000])
            done, was = rng.choice([0, value // 4, value // 3]), rng.choice([0, 0, value // 10])
            moved = rng.choice([0, was, was // 2])
            new, kept = rng.choice([0, value // 5]), was - moved + rng.choice([0, 0, value // 20])
            f = {"quantity": q, "rate": value if whole_price else value // q, "amount": value + 1 if long else value, "previous": done, "this": new + moved, "stored": kept}
            f.update(to_date=done + new + moved + kept, last=done + was)
            return {**f, "balance": value - f["to_date"], "retainage": f["to_date"] // 10}

        def text(cents):
            if dots:   # 1.250 or 1.250,50
                return (f"{cents // 100:,}" if cents % 100 == 0 else f"{cents / 100:,.2f}").translate(str.maketrans(",.", ".,"))
            return f"{cents / 100:.2f}" if rng.random() < 0.5 else f"{cents / 100:,.2f}"

        def cells(item, desc, f, total=False):
            row = []
            if bare and f:
                f = {**f, "to_date": f["to_date"] - f["stored"], "balance": f["balance"] + f["stored"]}
            for c in cols:
                if c in ("item", "description"):
                    row.append(item if c == "item" else desc)
                elif not f or c == "unit":
                    row.append("" if not f or total else rng.choice(["EA", "SF"]))
                elif c == "quantity":
                    row.append("" if total else str(f[c]))
                elif c == "rate":
                    row.append(("" if rng.random() < 0.5 or "amount" in cols else text(f["amount"])) if total else text(f[c]))
                elif c == "pct":
                    row.append(f"{100 * f['to_date'] / f['amount']:.0f}%" if f["amount"] else "")
                elif c.startswith("other:"):
                    row.append("" if total or rng.random() < 0.2 else text(rng.randint(100, 5_000_000)))
                elif percents and c in ("previous", "this", "stored", "to_date"):
                    row.append("" if total else f"{f[c] / f['amount'] * (1 if percents == 'part' else 100):.4g}")
                elif c == "retainage" and flat_retainage:
                    row.append("" if total else rng.choice(["10", "10.00"]))
                else:
                    row.append(text(f[c]))
            return row

        add = lambda held: {k: sum(f[k] for f in held.values()) for k in figures()}
        n = [0]

        def some(into, count):
            out = []
            for _ in range(count):
                n[0] += 1
                if priced and "amount" in cols and rng.random() < 0.06:   # its price is there for the asking, and it isn't in the contract
                    row = cells(str(n[0]), f"Not ours {n[0]}x", figures())
                    row[cols.index("amount")] = rng.choice(["NIC", "Included", "N/A", "-", "$ -", "incl."])
                    out.append(row)
                name = rng.choice(["Rough-in", "Panels", "Doors", "Mobilization", "Curb", "Trim"]) + f" {n[0]}x"
                into[name] = figures()
                out.append(cells(str(n[0]), name, into[name]))
            return out

        top = [heads[c] for c in cols]
        block = [["CONTINUATION SHEET", *[""] * (len(cols) - 2), "PAGE 1 OF 2"], ["", "APPLICATION NO:", *[""] * (len(cols) - 3), "4"]] if len(cols) > 3 and rng.random() < 0.2 else []
        rows = [*block, top, *some(lines, rng.randint(62, 80) if long else rng.randint(1, 6))]
        if rng.random() < 0.3:
            rows += [cells("", "PAGE TOTAL", add(lines), True), *([[*block[0][:-1], "PAGE 2 OF 2"], block[1]] if block else []), top, *some(lines, rng.randint(1, 4))]
        if rng.random() < 0.35:
            if rng.random() < 0.5:
                rows.append(cells("", "Subtotal", add(lines), True))
            rows.append(cells("", rng.choice(["CHANGE ORDERS", "Approved Change Orders", "Change Order Work:", "Approved Changes", "Contract Modifications", "Extras"]), {}))
            for part in rng.choice([[""], ["Approved", "Pending"], ["Approved"], ["Electrical", "Plumbing"]]):
                if part:
                    rows.append(cells("", part, {}))
                rows += some(orders, rng.randint(1, 2))
                if rng.random() < 0.3:
                    rows += [cells("", "PAGE TOTAL", add({**lines, **orders}), True), top]
            if rng.random() < 0.3:
                rows.append(cells("", rng.choice(["Total Change Orders", "Subtotal"]), add(orders), True))
        first_only = 0
        sheets = [rows]
        if rng.random() < 0.15:
            first_only = len(lines)
            sheets.append(some(lines, rng.randint(1, 4)))
        if clean or rng.random() < 0.6:
            sheets[-1].append(cells("", rng.choice(["GRAND TOTAL", "Total", "TOTALS"]), add({**lines, **orders}), True))
        return sheets, lines, orders, first_only

    def test_the_layouts_a_reader_would_guess_at(self):
        read, asked, matched, carried, before = 0, 0, 0, 0, 0
        for seed in SEEDS:
            rng = random.Random(f"hard {seed}")
            sheets, lines, orders, first_only = self.hard_sheet(rng)
            if len(sheets) == 1 and rng.random() < 0.2:
                sheets = [made_worse(rng, sheets[0], {*lines, *orders})]
            how = rng.choice(["tab", "xlsx", "xlsx", "csv", "semi"]) if len(sheets) == 1 else "xlsx"
            if how == "tab":
                out = sov_sheet.read_text(tabs(sheets[0]))
            elif how == "xlsx":
                numbers = lambda c: float(c.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})*\.\d\d|\d+(\.\d\d?)?|0\.\d+", c) else c
                out = sov_sheet.read_file("a.xlsx", xlsx(*((f"Page {k}", [[numbers(c) for c in r] for r in rows]) for k, rows in enumerate(sheets, 1))))
            else:
                import csv
                body = io.StringIO()
                csv.writer(body, delimiter=";" if how == "semi" else ",").writerows(sheets[0])
                out = sov_sheet.read_file("a.csv", body.getvalue().encode())
            where = f"seed {seed} {how}\n" + "\n----\n".join("\n".join(" | ".join(r) for r in rows) for rows in sheets) + "\n" + json.dumps(out, ensure_ascii=False)[:3000]
            self.assertNotIn("error", out, where)
            if out.get("ask") or out.get("pick_sheet"):
                self.assertEqual(out["lines"], [], where)
                asked += 1
                continue
            read += 1
            if len(sheets) == 1:
                nothing_unsaid(self, sheets[0], out, where)
                if any(FOR_ONE.search(x) for r in sheets[0] for x in r):
                    continue
            self.assertTrue(out["used"].startswith(("Amount from ", "Quantity from ", "Unit price from ")), where)
            for heading, letter in re.findall(r"(?:from|\+|read:|;) ([^.;]*?), column ([A-Z])", out["used"]):   # the sheet's own words, over that column
                col = ord(letter) - 65
                self.assertTrue(any(col < len(row) and " ".join(row[col].split())[:20] in heading for row in sheets[0]) and heading.split()[-1] in " ".join(row[col] for row in sheets[0] if col < len(row)), (heading, letter, where))
            said = " ".join(out["warnings"])
            worth = {l["description"]: sov.extend(sov.to_milli(l["quantity"]), sov.to_cents(l["rate"])) for l in out["lines"] if l["rate"]}
            right = True
            for name, cents in worth.items():
                if name in orders:
                    self.assertRegex(said, "after the change orders|may be (?:a )?change order", where)
                    right = right and "may be" in said   # kept as a line, and named
                    continue
                if "Not ours" in name:   # nothing it could be told from but a word in a column that isn't read
                    dash = next((r for r in sheets[0] if name in r and not re.search(r"(?i)nic|incl", " ".join(r[r.index(name) + 1:]))), None)
                    if not dash or out["used"].startswith("Amount from"):   # a dash or N/A under This Period is only nothing billed
                        self.assertRegex(said, rf"\({name}\) says “|\({name}\): \d+ (?:\w+ )?has no price|has figures too|{name}\) isn't", where)
                    right = False
                    continue
                self.assertIn(name, lines, where)
                if abs(cents - lines[name]["amount"]) > 1:   # only a price that is said to be a guess
                    self.assertTrue("If it is the whole line's price" in said or re.search(rf"\({name}\): quantity × rate is \S+, but the row says", said), where)
                    right = False
            self.assertTrue("change order" in said or "load them on their own" in said or "have the same problem" in said or "something written on" in f"{said} {out['notes']}" or all(name in said for name in orders), where)
            for name in set(lines) - set(worth):
                right = False
                self.assertTrue(name in said or "have the same problem" in said or "load them on their own" in said or "The rows above them have figures too" in said or "also has rows" in said or "also have rows" in said, where)
            if out["check"]["status"] == "match":
                matched += 1
                self.assertTrue(right, where)
            billed = out.get("billed")
            if billed and not billed.get("problem"):
                carried += 1
                self.assertTrue(right, where)
                if billed["to_date_cents"] is not None:
                    self.assertEqual(billed["to_date_cents"], sum(f["to_date"] for f in lines.values()), where)
                if billed["previous_cents"]:   # what the last pay app billed, its stored materials with it
                    before += 1
                    if any("stored" in c.lower() or "on site" in c.lower() for r in sheets[0] for c in r):
                        self.assertEqual(billed["previous_cents"], sum(f["last"] for f in lines.values()), where)
                    else:
                        self.assertEqual(billed["previous_cents"], sum(f["previous"] for f in lines.values()), where)
                if billed["retainage_cents"] is not None:
                    self.assertEqual(billed["retainage_cents"], sum(f["retainage"] for f in lines.values()), where)
        each = len(SEEDS)
        for what, count, least in (("read", read, .35), ("asked", asked, .1), ("matched", matched, .1), ("carried", carried, .008)):
            self.assertGreater(count, each * least, (what, read, asked, matched, carried, before))
        if os.environ.get("SEEDS"):
            print(f"{each} sheets from {SEEDS[0]}: {read} read, {asked} asked, {matched} agree, {carried} carried, {before} with what was billed before")


class CarryToEarlierPayAppsTests(unittest.TestCase):
    """The sheet's billed figures on the Earlier pay apps card: only as the sheet has them."""

    def setUp(self):
        self.out = sov_sheet.read_file("g703.xlsx", xlsx(g703(ROWS)))
        self.state = new_state()
        self.job = new_job(self.state, contract=10_000_000, retainage=10)
        domain.save_sov(self.state, self.job["id"], [{k: l[k] for k in ("item", "description", "quantity", "unit", "rate")} for l in self.out["lines"]], "")

    def body(self, **over):
        lines = {saved["id"]: {"to_date": f"{read['billed']['to_date_cents'] / 100:.2f}"} for saved, read in zip(sov.lines(self.job), self.out["lines"]) if read["billed"]["to_date_cents"]}
        return {"summary": {"number": "3", "period_to": "2026-10-31", "lines": lines, "retainage": "3000", "paid": "", "paid_on": "",
                            "sheet": {"to_date_cents": self.out["billed"]["to_date_cents"], "retainage_cents": self.out["billed"]["retainage_cents"]}, **over}}

    def test_what_the_sheet_says_is_what_is_saved(self):
        domain.import_earlier_payapps(self.state, self.job["id"], self.body())
        (inv,) = domain.imported_invoices(self.job)
        self.assertEqual((inv["gross_cents"], inv["retainage_cents"]), (self.out["billed"]["to_date_cents"], self.out["billed"]["retainage_cents"]))
        self.assertEqual([e["to_date_cents"] for e in inv["sov_sheet"]], [1_500_000, 1_500_000, 0])

    def test_a_cent_off_is_refused(self):
        first = sov.lines(self.job)[0]["id"]
        for over, says in (({"lines": {first: {"to_date": "15000.01"}}}, "The sheet says $30,000.00 billed to date"), ({"retainage": "2999.99"}, "The sheet says $3,000.00 of retainage"),
                           ({"retainage": ""}, "Enter the retainage held to date"), ({"sheet": {"to_date_cents": "3000000"}}, "Choose the file again"), ({"sheet": []}, "Choose the file again")):
            with self.assertRaises(domain.GateError) as refused:
                domain.import_earlier_payapps(self.state, self.job["id"], self.body(**over))
            self.assertIn(says, str(refused.exception) + json.dumps(getattr(refused.exception, "fields", {}), ensure_ascii=False))
            self.assertEqual(domain.imported_invoices(self.job), [])

    def test_a_sheet_that_does_not_say_its_retainage(self):
        with self.assertRaises(domain.GateError):
            domain.import_earlier_payapps(self.state, self.job["id"], self.body(retainage="", sheet={"to_date_cents": 3_000_000, "retainage_cents": None}))
        domain.import_earlier_payapps(self.state, self.job["id"], self.body(retainage="0", sheet={"to_date_cents": 3_000_000, "retainage_cents": None}))
        self.assertEqual(domain.imported_invoices(self.job)[0]["retainage_cents"], 0)

    def test_billed_figures_that_do_not_fit_are_not_offered(self):
        head = "Item\tDescription of Work\tScheduled Value\tPrevious\tThis Period\tTotal To Date\tRetainage\n"
        for rows, says in (("1\tDemo\t1,000\t400\t100\t600\t60\n", ""),        # 400 + 100 isn't 600
                           ("1\tDemo\t1,000\t900\t200\t1,100\t110\n", ""),     # past the line
                           ("1\tDemo\t1,000\t400\t100\t500\t50\n\tTotal\t1,000\t400\t100\t550\t50\n", "")):
            billed = sov_sheet.read_text(head + rows).get("billed")
            self.assertTrue(billed and billed.get("problem"), (rows, billed))
        fine = sov_sheet.read_text(head + "1\tDemo\t1,000\t400\t100\t500\t50\n\tTotal\t1,000\t400\t100\t500\t50\n")["billed"]
        self.assertEqual((fine["to_date_cents"], fine["previous_cents"], fine["retainage_cents"]), (50_000, 40_000, 5_000))
        self.assertIsNone(sov_sheet.read_text(head + "1\tDemo\t1,000\t0\t0\t0\t0\n").get("billed"))


from test_hunt_nov5_http import Base as HttpBase  # noqa: E402


class ThroughTheServer(HttpBase):
    def send(self, name, data, cookie=None, query=""):
        res, out = self.request("POST", "/api/sov/file" + query, raw=data, cookie=cookie or self.ann, headers={"X-Filename": quote(name), "Content-Type": "application/octet-stream"})
        return res.status, out

    def test_a_file_is_read_and_nothing_is_saved(self):
        before = self.job()
        status, out = self.send("Client’s G703.xlsx", xlsx(g703(ROWS)))
        self.assertEqual((status, len(out["lines"]), out["check"]["status"]), (200, 3, "match"))
        self.assertEqual(self.job(), before)
        self.assertEqual(self.send("a.xlsx", xlsx(g703(ROWS)), cookie="session=nobody")[0], 401)
        for name, data in (("a.xls", b"\xd0\xcf\x11\xe0" + b"x" * 600), ("a.pdf", b"%PDF-1.7"), ("a.xlsx", b"PK\x03\x04"), ("a.csv", b"")):
            status, out = self.send(name, data)
            self.assertEqual(status, 409 if data else status, name)
            self.assertTrue(out["error"], name)
        self.assertEqual(self.send("big.csv", b"a,b\n" * (sov_sheet.MAX_FILE_BYTES // 4 + 1))[0], 413)

    def test_sheet_and_columns(self):
        two = xlsx(("Sep", g703(ROWS[:2])), ("Oct", g703(ROWS)))
        self.assertTrue(self.send("a.xlsx", two)[1]["pick_sheet"])
        self.assertEqual(len(self.send("a.xlsx", two, query="?sheet=0")[1]["lines"]), 2)
        plain = xlsx([["Demo", 5000], ["Tile", 7000]])
        self.assertTrue(self.send("a.xlsx", plain)[1]["ask"])
        self.assertEqual(self.send("a.xlsx", plain, query="?columns=description,amount")[1]["total_cents"], 1_200_000)
        status, out = self.send("a.xlsx", plain, query="?columns=description,")
        self.assertEqual((status, bool(out["error"])), (409, True))
        status, out = self.post("/api/sov/parse", {"text": "Demo\t5000\t400\t100\t500\nTotal\t5000\t400\t100\t500", "columns": "description,amount,previous,this,to_date"})
        self.assertEqual((status, out["total_cents"], out["billed"]["previous_cents"]), (200, 500_000, 40_000))
        self.assertEqual(self.post("/api/sov/parse", {"text": "Demo\t5000", "columns": "amount,amount"})[0], 409)

    def test_the_read_only_demo_may_read_one(self):
        self.assertIn("_p_sov_file", server.DEMO_READ_ONLY_OK)


if __name__ == "__main__":
    unittest.main()
