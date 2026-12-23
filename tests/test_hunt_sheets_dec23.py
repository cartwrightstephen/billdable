"""The Dec 23 hunt, the sheet readers: what an Excel file means by a number (a time, a percent, a day
counted from 1904, which sheet), and a quantity whose comma isn't between thousands."""

import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import qbo_csv
import qty_import
import sov

STYLES = ('<numFmts><numFmt numFmtId="170" formatCode="[h]:mm"/><numFmt numFmtId="171" formatCode="0 &quot;yd&quot;"/></numFmts>'
          '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="20"/><xf numFmtId="170"/><xf numFmtId="22"/><xf numFmtId="9"/><xf numFmtId="171"/></cellXfs>')


def book(sheets, styles="", workbook="", rels=True, hidden=()):
    """An Excel file: sheets = [(name, state, [[(value, style or type), ...], ...])]."""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        listed = ""
        for n, (name, state, rows) in enumerate(sheets, 1):
            listed += f'<sheet name="{name}" sheetId="{n}"{f" state={chr(34)}{state}{chr(34)}" if state else ""} r:id="rId{n}"/>'
            out = ""
            for y, row in enumerate(rows, 1):
                cells = ""
                for x, value in enumerate(row):
                    value, style = value if isinstance(value, tuple) else (value, 0)
                    ref = f"{chr(65 + x)}{y}"
                    if isinstance(value, str):
                        cells += f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
                    elif value is not None:
                        cells += f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
                out += f'<row r="{y}"{" hidden=" + chr(34) + "1" + chr(34) if y in hidden else ""}>{cells}</row>'
            z.writestr(f"xl/worksheets/sheet{n}.xml", f"<worksheet {ns}><sheetData>{out}</sheetData></worksheet>")
        z.writestr("xl/workbook.xml", f"<workbook {ns} {r}>{workbook}<sheets>{listed}</sheets></workbook>")
        if rels:
            z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       + "".join(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1)) + "</Relationships>")
        z.writestr("xl/styles.xml", f"<styleSheet {ns}>{styles}</styleSheet>")
    return buf.getvalue()


class ExcelNumberTests(unittest.TestCase):
    HEAD = ["Date", "Employee", "Hours", "Start", "End", "Done", "Qty"]
    ROW = [(46356, 1), "Al", (0.354166666666667, 3), (46356.2916666667, 4), (0.645833333333333, 2), (0.25, 5), (30, 6)]

    def test_times_are_times_not_parts_of_a_day_when_asked(self):
        data = book([("Sheet1", "", [self.HEAD, self.ROW])], STYLES)
        self.assertEqual(qbo_csv.xlsx_to_csv(data, digits=3, times=True).splitlines()[1], "2026-11-30,Al,8:30,2026-11-30 7:00,15:30,25%,30")
        self.assertEqual(qbo_csv.xlsx_to_csv(data).splitlines()[1], "11/30/2026,Al,0.354166666666667,11/30/2026,0.645833333333333,0.25,30", "a payments file: days only")

    def test_the_other_day_count_of_an_old_mac_file(self):
        data = book([("Sheet1", "", [["Date"], [(46356 - 1462, 1)]])], STYLES, workbook='<workbookPr date1904="1"/>')
        self.assertEqual(qbo_csv.xlsx_to_csv(data), "Date\n11/30/2026\n")

    def test_the_first_sheet_shown_is_read(self):
        data = book([("Old", "hidden", [["hidden"]]), ("Now", "", [["shown"]])], STYLES)
        self.assertEqual((qbo_csv.xlsx_to_csv(data), qbo_csv.read_xlsx(data)["sheets"]), ("shown\n", ["Now"]))
        self.assertEqual(qbo_csv.read_xlsx(b"PK nope")["text"], "")


class TypedNumberTests(unittest.TestCase):
    """sov.to_milli, to_cents and to_bp read what people type in every box: a comma only between thousands."""

    def test_a_comma_is_read_only_between_thousands(self):
        for text, want in (("1,200", 1_200_000), ("12,000.5", 12_000_500), ("$1,234,567", 1_234_567_000), ("-1,200", -1_200_000), (" 30.5 ", 30_500), ("1200", 1_200_000), ("25 %", 25_000), (12.5, 12_500)):
            self.assertEqual(sov.to_milli(text), want, text)
        for text in ("30,5", "7,50", "1,2345", "12,34", "1234,567", "1,00,000", ",500", "1,", "0,5", "1,200,5", "1.200,5"):
            for read in (sov.to_milli, sov.to_cents, sov.to_bp):
                with self.assertRaisesRegex(sov.SovError, "comma", msg=text):
                    read(text)
        for text in ("30 5", "1 200", "3 .5"):
            with self.assertRaisesRegex(sov.SovError, "space", msg=text):
                sov.to_cents(text)
        self.assertEqual(sov.to_cents("$ 1,200.50"), 120_050)

    def test_a_pasted_schedule_and_a_payments_file(self):
        parsed = sov.parse_rows("Description\tQty\tUnit\tRate\nTile\t30,5\tsf\t8\nDoors\t1,200\tea\t2\nO&P 7,5%\n")
        self.assertEqual([line["description"] for line in parsed["lines"]], ["Doors"])
        self.assertTrue(any("Tile" in w and "comma" in w for w in parsed["warnings"]), parsed["warnings"])
        self.assertEqual(parsed["op_pct"], "", "7,5% is not 5%")
        self.assertEqual([qbo_csv._cents(t) for t in ("1,234.50", "($1,200)", "1234,50", "30,5", "1,2")], [123_450, -120_000, None, None, None])


class QuantityTests(unittest.TestCase):
    def test_the_quantity_file_import_reads_a_comma_the_same_way(self):
        line = {"id": "x", "item": "1", "description": "Rough-in", "unit": "ea", "qty_milli": 400_000}
        self.assertEqual(qty_import._amount(line, "1,250 ea")[0], 1_250_000)
        for raw in ("30,5", "1,50 ea", "10 20", "3 100 LF"):
            self.assertEqual(qty_import._amount(line, raw)[0], 0, raw)


if __name__ == "__main__":
    unittest.main()
