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

STYLES = ('<numFmts><numFmt numFmtId="170" formatCode="[h]:mm"/><numFmt numFmtId="171" formatCode="0 &quot;yd&quot;"/></numFmts>'
          '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="20"/><xf numFmtId="170"/><xf numFmtId="22"/><xf numFmtId="9"/><xf numFmtId="171"/></cellXfs>')


def book(sheets, styles="", workbook="", rels=True):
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
                out += f'<row r="{y}">{cells}</row>'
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
        self.assertEqual(qbo_csv.xlsx_to_csv(data, digits=3, times=True).splitlines()[1], "11/30/2026,Al,8:30,11/30/2026 7:00,15:30,25%,30")
        self.assertEqual(qbo_csv.xlsx_to_csv(data).splitlines()[1], "11/30/2026,Al,0.354166666666667,11/30/2026,0.645833333333333,0.25,30", "a payments file: days only")

    def test_the_other_day_count_of_an_old_mac_file(self):
        data = book([("Sheet1", "", [["Date"], [(46356 - 1462, 1)]])], STYLES, workbook='<workbookPr date1904="1"/>')
        self.assertEqual(qbo_csv.xlsx_to_csv(data), "Date\n11/30/2026\n")

    def test_the_first_sheet_shown_is_read(self):
        data = book([("Old", "hidden", [["hidden"]]), ("Now", "", [["shown"]])], STYLES)
        self.assertEqual((qbo_csv.xlsx_to_csv(data), qbo_csv.shown_sheets(data)), ("shown\n", ["Now"]))
        self.assertEqual(qbo_csv.shown_sheets(b"PK nope"), [])


class QuantityTests(unittest.TestCase):
    def test_the_quantity_file_import_reads_a_comma_the_same_way(self):
        line = {"id": "x", "item": "1", "description": "Rough-in", "unit": "ea", "qty_milli": 400_000}
        self.assertEqual(qty_import._amount(line, "1,250 ea")[0], 1_250_000)
        for raw in ("30,5", "1,50 ea", "10 20", "3 100 LF"):
            self.assertEqual(qty_import._amount(line, raw)[0], 0, raw)


if __name__ == "__main__":
    unittest.main()
