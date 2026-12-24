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
        self.assertEqual(out["billed"]["previous_cents"], 900_000)

    def test_a_whole_g703_file(self):
        out = sov_sheet.read_file("g703.xlsx", xlsx(g703(ROWS), merges=("D6:E6", "A6:A7", "B6:B7")))
        self.assertEqual(got(out), [("1", "Mobilization", "1", "LS", "30000.00"), ("2", "Rough-in wiring", "1", "LS", "60000.00"), ("3", "Trim out", "1", "LS", "10000.00")])
        self.assertEqual(out["check"]["status"], "match")
        self.assertEqual(out["check"]["read"], "3 lines, $100,000.00")
        self.assertIn("agrees with the sheet's total of $100,000.00", out["check"]["message"])
        self.assertEqual({k: out["billed"][k] for k in ("to_date_cents", "stored_cents", "retainage_cents", "previous_cents")},
                         {"to_date_cents": 3_000_000, "stored_cents": 300_000, "retainage_cents": 300_000, "previous_cents": None})
        self.assertIn("materials stored", out["billed"]["previous_problem"])
        self.assertEqual([l["billed"]["to_date_cents"] for l in out["lines"]], [1_500_000, 1_500_000, 0])

    def test_headings_over_three_rows_a_letter_in_the_cell_and_a_dollar_column(self):
        rows = [["A", "B", "C", "D", "E"], ["ITEM", "DESCRIPTION", "SCHEDULED", "WORK COMPLETED", ""], ["NO.", "OF", "VALUE", "FROM PREVIOUS", "THIS"], ["", "WORK", "", "APPLICATION", "PERIOD"],
                ["1", "Demo", "$1,500.00", "$500.00", "$ -"], ["", "TOTAL", "$1,500.00", "$500.00", "-"]]
        self.assertEqual(got(sov_sheet.read_text(tabs(rows))), [("1", "Demo", "1", "LS", "1500.00")])
        out = sov_sheet.read_text("A Item No.\tB Description of Work\tScheduled Value C\n1\tDemo\t1500")
        self.assertEqual(got(out), [("1", "Demo", "1", "LS", "1500.00")])
        # The $ in a cell of its own, under a heading merged over both.
        out = sov_sheet.read_text("Item\tDescription of Work\tScheduled Value\t\tThis Period\t\n1\tDemo\t$\t1,500.00\t$\t200.00")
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
        extra = []
        if rng.random() < 0.3:
            f = figures(rng.choice([-1, 1]) * rng.randint(100, 500_000)) if rng.random() < 0.5 else {**figures(0), "amount": 125_000, "balance": 125_000}
            f = {**dict.fromkeys(f, 0), "amount": f["amount"], "balance": f["amount"]}
            extra.append(f)
            put("co", rng.choice(["CO-1", "", "PCO 4"]), rng.choice(["Change Order 1", "CO #1 added outlets", "Change order #3"]), f)
        everything = [f for _, f in truth] + extra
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
        for seed in range(int(os.environ.get("SEEDS", 600))):
            rng = random.Random(seed)
            grid, truth, extra, _ = self.sheet(rng)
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
            names = {name: f for name, f in truth}
            # Words in a column with no heading may follow the description; a figure there never does.
            worth = {re.sub(r"( see plans)+$", "", l["description"]): sov.extend(sov.to_milli(l["quantity"]), sov.to_cents(l["rate"])) for l in out["lines"]}
            self.assertEqual(len(worth), len(out["lines"]), where)
            for name, cents in worth.items():
                self.assertIn(name, names, where)   # no subtotal, title or change order comes in as a line
                self.assertEqual(cents, names[name]["amount"], where)
            self.assertEqual(out["total_cents"], sum(worth.values()), where)
            for name in set(names) - set(worth):
                self.assertTrue(any(f"({name})" in w for w in out["warnings"]), where)
            if out["check"]["status"] == "match":
                lines = sum(f["amount"] for f in names.values())   # its total is of the lines, or of the lines and the change orders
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
        self.assertGreater(read, 400)
        self.assertGreater(asked, 10)
        self.assertGreater(carried, 150)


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
        status, out = self.post("/api/sov/parse", {"text": "Demo\t5000\t400", "columns": "description,amount,previous"})
        self.assertEqual((status, out["total_cents"], out["billed"]["previous_cents"]), (200, 500_000, 40_000))
        self.assertEqual(self.post("/api/sov/parse", {"text": "Demo\t5000", "columns": "amount,amount"})[0], 409)

    def test_the_read_only_demo_may_read_one(self):
        self.assertIn("_p_sov_file", server.DEMO_READ_ONLY_OK)


if __name__ == "__main__":
    unittest.main()
