"""Real schedule layouts, from public bodies' posted pay applications and software makers' own pages
(research of Dec 24): the headings and the structure as they were recorded, with made-up names and
figures, and the truth written by hand. Each one loads right, asks, or refuses with the right reason."""

import json
import os
import random
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sov
import sov_sheet
from test_schedule_files import got, made_worse, nothing_unsaid, tabs, xlsx

LS = lambda item, desc, value: (item, desc, "1", "LS", f"{value:.2f}")
WORK = ["FROM PREVIOUS APPLICATION (D+E)", "THIS PERIOD"]


def loads(total, lines, billed=None, says=(), silent=(), check="match", retainage=None):
    return {"does": "loads", "total": total, "lines": lines, "billed": billed, "says": says, "silent": silent, "check": check, "retainage": retainage}


def asks(why, best=None, columns="", total=None, says=()):
    """best: the column put forward as the scheduled value; columns: the person's picks, which come to total."""
    return {"does": "asks", "why": why, "best": best, "columns": columns, "total": total, "says": says}


def refuses(why):
    return {"does": "refuses", "why": why}


# Eight columns of an engineer's unit price sheet, after the bid's own.
EJCDC_UNIT = ["Bid Item No.", "Description", "Item Quantity", "Units", "Unit Price ($)"]

LAYOUTS = {
    # ---------- public bodies ----------
    "G1 Georgia city, engineer's 14 columns, misspelled": ([
        ["A ITEM NO.", "B DESCRIPTION OF WORK", "C ESTIMATED QUNATITY", "D UNITS", "E UNIT PRICE", "F SCHEULED VALUE (C*E)", "G CURRENT QUANTITY", "H CURRENT VALUE (E*G)", "I PREVIOUS QUANTITY", "J PREVIOUS VALUE (E*I)",
         "K MATERIALS PRESENTLY STORED (NOT IN H OR J)", "L TOTAL COMPLETED AND STORED TO DATE (H+J+K)", "M PERCENT COMPLETE % (L/F)", "N BALANCE TO FINISH (F-L)"],
        ["1", "Mobilization", 1, "LS", "$9,000.00", "$9,000.00", 0, "$ -", 1, "$9,000.00", "$ -", "$9,000.00", "", "$ -"],
        ["2", "12\" pipe, 6' deep", 200, "LF", "$40.00", "$8,000.00", 50, "$2,000.00", 100, "$4,000.00", "$ -", "$6,000.00", "", "$2,000.00"],
        ["3", "Striping", 0.11, "MI", "$10,000.00", "$1,100.00", 0, "$ -", 0, "$ -", "$ -", "$ -", "", "$1,100.00"],
        ["CO # 2", "Extra inlet", 1, "EA", "$2,500.00", "$2,500.00", 1, "$2,500.00", 0, "$ -", "$ -", "$2,500.00", "", "$ -"],
        ["", "TOTAL", "", "", "", "$20,600.00", "", "$4,500.00", "", "$13,000.00", "$ -", "$17,500.00", "", "$3,100.00"]],
        loads(18100, [("1", "Mobilization", "1", "LS", "9000.00"), ("2", "12\" pipe, 6' deep", "200", "LF", "40.00"), ("3", "Striping", "0.11", "MI", "10000.00")],
              billed="change order", says=["1 change order row, $2,500.00, left out"])),
    "G2 Georgia city, change orders after the original total": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "ESTIMATED QUANTITY", "UNITS", "UNIT PRICE", "SCHEDULED VALUE", "BALANCE TO FINISH"],
        ["1", "Clearing", 2, "AC", "$ 5,500.00", "$11,000.00", "$11,000.00"], ["2", "Base", 100, "TN", "$ 30.50", "$3,050.00", "$3,050.00"],
        ["", "ORIGINAL TOTAL", "", "", "", "$14,050.00", "$14,050.00"], ["", "Change Order 2", "", "", "", "", ""],
        ["31", "Added culvert", 1, "EA", "$2,000.00", "$2,000.00", "$2,000.00"], ["", "", "", "", "", "$16,050.00", "$16,050.00"]],
        loads(14050, [("1", "Clearing", "2", "AC", "5500.00"), ("2", "Base", "100", "TN", "30.50")], says=["1 change order row, $2,000.00, left out"])),
    "G3 Georgia city, price at the end, headed Total Cost": ([
        ["Item No.", "Description", "Qty", "Unit", "Total Cost"], ["00-A", "Fee", 1, "LS", 4000], ["1", "Owner allowance", 1, "LS", 6000], ["2", "Pump", 2, "EA", 9000], ["", "Base Bid Total - $", "", "", 19000]],
        loads(19000, [("00-A", "Fee", "1", "LS", "4000.00"), ("1", "Owner allowance", "1", "LS", "6000.00"), ("2", "Pump", "2", "EA", "4500.00")], says=["headed as a cost"])),
    "G4 Georgia DOT estimate, three rows an item": ([
        ["LIN", "Item Code", "Item Description 1", "Units", "Auth Qty / Unit Price", "Prev Qty / Qty This Period / Qty To Date", "Amount This Period", "Cumulative Amount"],
        ["0010", "100-0000", "SILT FENCE, TF", "LF", "800.000", "300.000", "", ""], ["", "", "", "", "3.00000", "100.000", "300.00", ""], ["", "", "", "", "", "400.000", "", "1,200.00"]],
        refuses("Type each item with its authorized quantity and unit price")),
    "6 EJCDC 2013 unit price, a dash for a quantity": ([
        ["A Item: Bid Item No.", "Description", "Contract Information: Item Quantity", "Units", "Unit Price", "B Total Value of Item ($)", "Estimated Quantity Installed This Period", "C Total Quantity Installed to Date", "D Value of Work Installed to Date",
         "E Materials Presently Stored (not in C)", "F Total Completed and Stored to Date (D + E)", "% (F / B)", "G Balance to Finish (B - F)"],
        ["", "Unit 4", "", "", "", "", "", "", "", "", "", "", ""],
        ["1", "Patching", 100, "SY", 50, 5000, 20, 60, 3000, "", 3000, "60%", 2000], ["2", "Curb", 40, "LF", 25, 1000, 0, 0, 0, "", 0, "0%", 1000], ["3", "Unused item", "-", "EA", 500, "-", "", "", "", "", "", "N/A", ""],
        ["", "Unit 4 Total", "", "", "", 6000, "", "", 3000, "", 3000, "50%", 3000],
        ["", "Unit 5", "", "", "", "", "", "", "", "", "", "", ""],
        ["1", "Patching", 10, "SY", 60, 600, 10, 10, 600, "", 600, "100%", 0],
        ["", "Unit 5 Total", "", "", "", 600, "", "", 600, "", 600, "100%", 0], ["", "Units 4 - 5 Total", "", "", "", 6600, "", "", 3600, "", 3600, "54.5%", 3000]],
        loads(6600, [("1", "Unit 4: Patching", "100", "SY", "50.00"), ("2", "Curb", "40", "LF", "25.00"), ("1", "Unit 5: Patching", "10", "SY", "60.00")],
              billed=(3600, None), says=["Unused item", "carry the heading above"])),
    "7a EJCDC 2018 lump sum": ([
        ["A Item No.", "B Description", "C Scheduled Value ($)", "Work Completed", "", "F Materials Currently Stored (not in D or E) ($)", "G Work Completed and Materials Stored to Date (D + E + F) ($)", "H % of Scheduled Value (G / C) (%)", "I Balance to Finish (C - G) ($)"],
        ["", "", "", "D (D + E) From Previous Application ($)", "E This Period ($)", "", "", "", ""],
        ["1", "Tanks", 40000, 10000, 5000, 2000, 17000, "42.5%", 23000], ["2", "Reeds", 10000, 0, 1000, 0, 1000, "10%", 9000], ["", "Project Totals", 50000, 10000, 6000, 2000, 18000, "36%", 32000]],
        loads(50000, [LS("1", "Tanks", 40000), LS("2", "Reeds", 10000)], billed=(18000, None))),
    "7b EJCDC 2018 unit price": ([
        [*EJCDC_UNIT, "Value of Bid Item (C X E) ($)", "Estimated Quantity Incorporated in the Work", "Value of Work Completed to Date (E X G) ($)", "Materials Currently Stored (not in G) ($)", "Work Completed and Materials Stored to Date (H + I) ($)", "% of Value of Item (J / F) (%)", "Balance to Finish (F - J) ($)"],
        ["1", "Pipe", 100, "LF", 30, 3000, 50, 1500, 200, 1700, "56.7%", 1300], ["2", "Valve", 4, "EA", 500, 2000, 1, 500, 0, 500, "25%", 1500], ["", "Project Totals", "", "", "", 5000, "", 2000, 200, 2200, "44%", 2800]],
        loads(5000, [("1", "Pipe", "100", "LF", "30.00"), ("2", "Valve", "4", "EA", "500.00")], billed=(2200, None))),
    "8 EJCDC unit price with two columns for this pay application": ([
        [*EJCDC_UNIT, "Value of Bid Item (C X E) ($)", "Quantities Incorporated this Pay Application", "Value of Work Incorporated this Pay Application ($)", "Estimated Quantity Incorporated in the Work", "Value of Work Completed to Date (E X G) ($)", "Materials Currently Stored (not in G) ($)",
         "Work Completed and Materials Stored to Date (H + I) ($)", "% of Value of Item (J / F) (%)", "Balance to Finish (F - J) ($)"],
        ["02500 A", "Gravel", 100, "CY", 20, 2000, 10, 200, 30, 600, 0, 600, "30%", 1400], ["02500 B", "Asphalt", 50, "TN", 90, 4500, 0, 0, 10, 900, 0, 900, "20%", 3600], ["", "Project Totals", "", "", "", 6500, "", 200, "", 1500, 0, 1500, "23%", 5000]],
        loads(6500, [("02500 A", "Gravel", "100", "CY", "20.00"), ("02500 B", "Asphalt", "50", "TN", "90.00")], billed=(1500, None))),
    "9 EJCDC unit price with a previous estimate": ([
        [*EJCDC_UNIT, "Bid Item Value ($)", "Quantity Previous Estimate", "Value Previous Estimate", "Estimated Quantity Incorporated in the Work", "Value of Work Completed to Date ($)", "Materials Currently Stored ($)", "Work Completed and Materials Stored to Date ($)", "% of Value of Item", "Balance to Finish ($)"],
        ["", "BASE BID", *[""] * 12], ["", "PART 1 - STREETS", *[""] * 12],
        ["1", "Mill", 200, "SY", 5, 1000, 100, 500, 150, 750, 0, 750, "75%", 250], ["", "TOTAL PART 1", "", "", "", 1000, "", 500, "", 750, 0, 750, "75%", 250],
        ["", "PART 2 - STORM", *[""] * 12], ["2", "Inlet", 3, "EA", 800, 2400, 0, 0, 1, 800, 0, 800, "33%", 1600], ["", "TOTAL PART 2", "", "", "", 2400, "", 0, "", 800, 0, 800, "33%", 1600],
        ["", "TOTAL BASE BID", "", "", "", 3400, "", 500, "", 1550, 0, 1550, "46%", 1850]],
        loads(3400, [("1", "Mill", "200", "SY", "5.00"), ("2", "Inlet", "3", "EA", "800.00")], billed=(1550, None))),
    "10 EJCDC unit price, three quantities done": ([
        [*EJCDC_UNIT, "Value of bid Item (CxE) ($)", "Estimated Quantity Incorporated Previously", "Estimated Quantity Incorporated This Period", "Estimated Quantity Incorporated To Date", "Value of Work Completed to Date (E*I) ($)", "Materials Currently Stored (not in G or H) ($)",
         "Work Completed and Materials Stored to Date (J+K) ($)", "% of Value of Item (L/F)", "Balance to Finish (F - L) ($)"],
        ["1", "Tower", 1, "LS", 90000, 90000, 0.5, 0.1, 0.6, 54000, 3000, 57000, "63%", 33000], ["2", "Allowance", 5000, "UNIT", 1, 5000, 0, 0, 0, 0, 0, 0, "0%", 5000], ["", "Change Order #1", *[""] * 12],
        ["", "Project Totals", "", "", "", 95000, "", "", "", 54000, 3000, 57000, "60%", 38000]],
        loads(95000, [("1", "Tower", "1", "LS", "90000.00"), ("2", "Allowance", "5000", "UNIT", "1.00")], billed=(57000, None))),
    "11 G703 with numbered rows left empty at zero": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", "WORK COMPLETED", "", "MATERIALS PRESENTLY STORED (NOT IN D OR E)", "TOTAL COMPLETED AND STORED TO DATE (D+E+F)", "(G/C)", "BALANCE TO FINISH (C-G)", "RETAINAGE"], ["", "", "", *WORK, "", "", "", "", ""],
        ["1", "Demolition", 8000, 0, 4000, 0, 4000, "50%", 4000, 200], ["2", "Drywall", 12000, 0, 0, 0, 0, "$0.00", 12000, 0], ["", "SUB TOTAL", 20000, 0, 4000, 0, 4000, "20%", 16000, 200],
        ["31", "", "$0.00", "$0.00", "$0.00", "$0.00", "$0.00", "", "$0.00", "$0.00"], ["32", "", "$0.00", "$0.00", "$0.00", "$0.00", "$0.00", "#DIV/0!", "$0.00", "$0.00"],
        ["", "SUB TOTALS", 0, 0, 0, 0, 0, "", 0, 0], ["", "GRAND TOTAL", 20000, 0, 4000, 0, 4000, "20%", 16000, 200]],
        loads(20000, [LS("1", "Demolition", 8000), LS("2", "Drywall", 12000)], billed=(4000, None), retainage=200)),
    "12 Electrical trade, labor and material pairs, change orders numbered on": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", "WORK COMPLETED", "", "MATERIALS PRESENTLY STORED", "TOTAL COMPLETED AND STORED", "%", "BALANCE TO FINISH", "RETAINAGE"], ["", "", "", "FROM PREVIOUS APPLICATION", "THIS PERIOD", "", "", "", "", ""],
        ["005", "Rough-in - L", 9000, 3000, 1500, "", 4500, "50%", 4500, 225], ["010", "Rough-in - M", 6000, 3000, "", "", 3000, "50%", 3000, 150],
        ["085", "CO #1 - Add outlets", 1000, "", 1000, "", 1000, "100%", "", 50], ["090", "CO #4 - Credit", "(325.00)", "", "(325.00)", "", "(325.00)", "100%", "", "(16.25)"],
        ["", "GRAND TOTALS", "15,675.00", 6000, "2,175.00", "", "8,175.00", "52%", 7500, "408.75"]],
        loads(15000, [LS("005", "Rough-in - L", 9000), LS("010", "Rough-in - M", 6000)], billed="change order", says=["2 change order rows, $675.00, left out"])),
    "13 Storm crews, the grand total called Labor & Equipment": ([
        ["B DESCRIPTION OF WORK", "C SCHEDULED VALUE", "D FROM PREVIOUS APPLICATION (D + E)", "E THIS PERIOD", "F MATERIALS PRESENTLY STORED (NOT IN D OR E)", "G TOTAL COMPLETED AND STORED TO DATE (D + E + F)", "% (G / C)", "H BALANCE TO FINISH (C - G)"],
        ["Crew 1", *[""] * 7], ["LABOR", 5000, 0, 5000, 0, 5000, "100%", 0], ["EQUIPMENT", 3000, 0, 3000, 0, 3000, "100%", 0], ["Subtotal", 8000, 0, 8000, 0, 8000, "100%", 0],
        ["Crew 2", *[""] * 7], ["LABOR", 4000, 0, 4000, 0, 4000, "100%", 0], ["Hotels", 1000, 0, 1000, 0, 1000, "100%", 0], ["Subtotal", 5000, 0, 5000, 0, 5000, "100%", 0],
        ["Labor & Equipment", 13000, 0, 13000, 0, 13000, "100%", 0]],
        loads(13000, [LS("", "Crew 1: LABOR", 5000), LS("", "Crew 1: EQUIPMENT", 3000), LS("", "Crew 2: LABOR", 4000), LS("", "Crew 2: Hotels", 1000)], billed=(13000, None), says=["read as the sheet's total"])),
    "14 Change orders in the middle, payments under the total": ([
        ["Item #", "Description of Work", "Scheduled Value", "Previous Application", "This Period", "Stored Materials (not in D or E)", "Total Completed & Stored to Date", "% Complete", "Balance to Finish", "Retainage* 10%"],
        ["9", "Doors", 7000, 7000, 0, 0, 7000, "100%", 0, 700], ["10", "Hardware", *[""] * 8], ["CO1", "Added door", 900, 900, 0, 0, 900, "100%", 0, 90], ["CO2", "Paint", 100, 100, 0, 0, 100, "100%", 0, 10],
        ["11", "Glazing", 3000, 1000, 2000, 0, 3000, "100%", 0, 300], ["", "Profit and Overhead", 1000, 500, 500, 0, 1000, "100%", 0, 100],
        ["", "Totals", 12000, 9500, 2500, 0, 12000, "100%", 0, 1200], ["", "Total pymts to date", "", 8550, "", "", "", "", "", ""]],
        loads(11000, [LS("9", "Doors", 7000), LS("11", "Glazing", 3000), LS("", "Profit and Overhead", 1000)], billed="change order", says=["2 change order rows, $1,000.00, left out"])),
    "15 Seven value columns": ([
        ["A ITEM NO.", "B DESCRIPTION", "C EXHIBIT B VALUE", "C CHANGE AMOUNT", "C EXHIBIT C VALUE", "C CHANGE AMOUNT", "C EXHIBIT E SCHEDULED VALUE", "C CHANGE AMOUNT", "C EXHIBIT F SCHEDULED VALUE", "D FROM PREV APPLICATIONS (D+E)", "E THIS PERIOD",
         "F MATERIALS PRESENTLY STORED (NOT IN D OR E)", "G TOTAL COMPLETED AND STORED TO DATE (D+E+F)", "% (G/C)", "H BALANCE TO FINISH (C-G)", "I RETAINAGE"],
        ["23.1A", "Ductwork", 10000, 500, 10500, 0, 10500, 1500, 12000, 6000, 0, 0, 6000, "50%", 6000, 300], ["23.10", "Controls", 8000, 0, 8000, 0, 8000, 0, 8000, 0, 2000, 0, 2000, "25%", 6000, 0],
        ["", "Contract Total", 18000, 500, 18500, 0, 18500, 1500, 20000, 6000, 2000, 0, 8000, "40%", 12000, 300]],
        asks("could each be the scheduled value", best="I", columns="item,description,,,,,,,amount,previous,this,stored,to_date,,balance,retainage", total=20000, says=["already has the changes"])),
    "16 Cost beside each quantity, installed columns": ([
        ["Item No.", "", "Units", "Unit Cost", "Total Quantity", "Total Cost", "Previous Install", "Previous Cost", "This Period", "Period Cost", "Total Installed", "Total Installed Cost", "%"],
        ["1", "Sewer pipe", "LF", 50, 100, 5000, 20, 1000, 10, 500, 30, 1500, "30%"], ["2", "Manhole", "EA", 2000, 3, 6000, 1, 2000, 1, 2000, 2, 4000, "67%"], ["", "TOTAL", "", "", "", 11000, "", 3000, "", 2500, "", 5500, "50%"]],
        loads(11000, [("1", "Sewer pipe", "100", "LF", "50.00"), ("2", "Manhole", "3", "EA", "2000.00")], billed="any")),
    "17 EJCDC lump sum, section codes for numbers": ([
        ["A: Specification Section No.", "Description", "B Scheduled Value ($)", "C From Previous Application (C+D)", "D This Period", "E Materials Presently Stored (not in C or D)", "F Total Completed and Stored to Date (C+D+E)", "% (F/B)", "G Balance to Finish (B-F)"],
        ["31 00 00", "Earthwork", *[""] * 7], ["31 00 00", "Strip topsoil", 4000, 4000, 0, 0, 4000, "100%", 0], ["31 00 00", "Trench", 6000, 2000, 1000, 0, 3000, "50%", 3000], ["", "Totals", 10000, 6000, 1000, 0, 7000, "70%", 3000]],
        loads(10000, [LS("31 00 00", "Strip topsoil", 4000), LS("31 00 00", "Trench", 6000)], billed=(7000, None))),
    "18 A split subtotal label and check rows": ([
        ["A Item No.", "B Description of Work", "C Scheduled Value", "D-E Work Completed", "", "", "F Material Presently Stored (Not in D or E)", "G Total Completed and Stored To Date (D+E+F)", "H Percent Completed (G/C)", "I Balance To Finish (C-G)"],
        ["", "", "", "From Previous Application", "This Period: Percent", "This Period: Amount", "", "", "", ""],
        ["", "Division 15", *[""] * 8], ["15.1", "Piping", 60000, 10000, "10%", 6000, 0, 16000, "26.67%", 44000], ["15.2", "Pumps", 40000, 0, "0%", 0, 10000, 10000, "25%", 30000],
        ["Subtotal for", "Division 15", 100000, 10000, "", 6000, 10000, 26000, "26%", 74000], ["", "check", 100000, "", "", "", "", "", "", ""],
        ["", "Division 16", *[""] * 8], ["16.1", "Wiring", 90000, 0, "0%", 0, 0, 0, "0%", 90000], ["Subtotal for", "Division 16", 90000, 0, "", 0, 0, 0, "0%", 90000], ["", "check", 90000, "", "", "", "", "", "", ""],
        ["", "Grand Total", 190000, 10000, "", 6000, 10000, 26000, "13.68%", 164000]],
        loads(190000, [LS("15.1", "Piping", 60000), LS("15.2", "Pumps", 40000), LS("16.1", "Wiring", 90000)], billed=(26000, None), says=["repeats the total above it"])),
    "19 Bid packages, a heading with a number and no money": ([
        ["A: Bid Package", "Description", "B Scheduled Value ($)", "C From Previous Application", "D This Period", "E Materials Presently Stored (not in C or D)", "F Total Completed and Stored to Date (C + D + E)", "% (F / B)", "G Balance to Finish (B - F)"],
        ["", "General Conditions", 5000, 5000, 0, 0, 5000, "100%", 0], ["02", "Concrete", *[""] * 7], ["02.A", "Labor", 7000, 7000, 0, 0, 7000, "100%", 0], ["02.B", "Material", 3000, 2000, 1000, 0, 3000, "100%", 0], ["", "Totals", 15000, 14000, 1000, 0, 15000, "100%", 0]],
        loads(15000, [LS("", "General Conditions", 5000), LS("02.A", "Concrete: Labor", 7000), LS("02.B", "Concrete: Material", 3000)], billed=(15000, None))),
    "20 A manager's summary of contracts": ([
        ["DESCRIPTION OF WORK", "CONTRACTOR'S NAME", "ORIGINAL CONTRACT SUM", "NET CHANGES IN THE WORK", "CONTRACT SUM TO DATE", "WORK IN PLACE TO DATE", "STORED MATERIALS (Not in D or I)", "TOTAL COMPLETED AND STORED TO DATE (D+E)", "RETAINAGE (%)", "RETAINAGE AMOUNT", "PREVIOUS PAYMENTS",
         "CURRENT PAYMENT (F-H-I)", "BALANCE FINISH (C-F)", "COMPL. (F/C)"],
        ["Building", "Acme Frames", 40000, 1000, 41000, 20000, 1000, 21000, "5%", 1050, 10000, 9950, 20000, "51%"], ["Site", "Beta Dirt", 30000, 0, 30000, 0, 0, 0, "5%", 0, 0, 0, 30000, "0%"], ["", "", 0, 0, 0, 0, 0, 0, "", 0, 0, 0, 0, "#DIV/0!"]],
        asks("could each be the scheduled value", best="E", columns="description,,,,amount,,,,,,,,,", total=71000, says=["already has the changes"])),
    "21 Heading rows with numbers, #DIV/0! cells": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", *WORK, "MATERIALS PRESENTLY STORED (NOT IN D OR E)", "TOTAL COMPLETED AND STORED TO DATE (D+E+F)", "% (G / C)", "BALANCE TO FINISH (C - G)", "RETAINAGE 5%"],
        ["1", "HVAC and Plumbing", "", "", "", "", "", "#DIV/0!", "", ""], ["2", "Units", 20000, 5000, 5000, 0, 10000, "50%", 10000, 500], ["7", "Misc/overhead/profit", 780, 0, 0, 0, 0, "0%", 780, 0],
        ["10", "Subcontractors", *[""] * 8], ["11", "Balancing", 3000, 0, 0, 0, 0, "0%", 3000, 0], ["15", "Misc/overhead/profit", 780, 0, 0, 0, 0, "0%", 780, 0],
        ["", "CHANGE ORDER TOTALS", 0, 0, 0, 0, 0, "#DIV/0!", 0, 0], ["", "GRAND TOTALS", 24560, 5000, 5000, 0, 10000, "40.7%", 14560, 500]],
        loads(24560, [LS("2", "Units", 20000), LS("7", "HVAC and Plumbing: Misc/overhead/profit", 780), LS("11", "Balancing", 3000), LS("15", "Subcontractors: Misc/overhead/profit", 780)], billed=(10000, None), retainage=500)),
    "22 Tank builder, the value over four columns": ([
        ["A ITEM NO.", "B DESCRIPTION OF WORK", "C SCHEDULED VALUE", "", "", "", "WORK COMPLETED", "", "G TOTAL COMPLETE", "% COMPLETE", "H BALANCE TO FINISH (C - G)", "I RETAINAGE"],
        ["", "", "UNIT", "QTY", "UNIT PRICE", "VALUE", "D PRIOR APPLICATION", "E THIS PERIOD", "", "", "", ""],
        ["1", "Foundation", "LS", 1, 50000, 50000, 50000, 0, 50000, "100%", 0, 2500], ["2", "Steel", "TN", 10, 3000, 30000, 6000, 9000, 15000, "50%", 15000, 750], ["", "Total", "", "", "", 80000, 56000, 9000, 65000, "81%", 15000, 3250]],
        loads(80000, [("1", "Foundation", "1", "LS", "50000.00"), ("2", "Steel", "10", "TN", "3000.00")], billed=(65000, 56000), retainage=3250)),
    "23 A budget code between the number and the words": ([
        ["ITEM NO.", "BUDGET CODE", "DESCRIPTION OF WORK", "SCHEDULED VALUE", *WORK, "MATERIALS PRESENTLY STORED", "TOTAL COMPLETED AND STORED TO DATE", "%", "BALANCE TO FINISH", "RETAINAGE"],
        ["1", "01-100 GC", "Supervision", 9000, 3000, 0, 0, 3000, "33%", 6000, 300], ["22", "02-200 ALT", "Alt-1 Paving", 6000, 0, 0, 0, 0, "0%", 6000, 0], ["", "", "GRAND TOTALS", 15000, 3000, 0, 0, 3000, "20%", 12000, 300]],
        loads(15000, [LS("1", "Supervision", 9000), LS("22", "Alt-1 Paving", 6000)], billed=(3000, None), retainage=300)),
    "24 Section code inside the words, no numbers": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", *WORK, "MATERIALS PRESENTLY STORED", "TOTAL COMPLETED AND STORED TO DATE", "%", "BALANCE (C - G)", "RETAINAGE (IF VARIABLE RATE)"],
        ["", "02 40 00 Demo", 6000, 0, 3000, 0, 3000, "50%", 3000, 150], ["", "08 50 00 Windows", 60000, 0, 0, 6000, 6000, "10%", 54000, 300], ["", "GRAND TOTALS", 66000, 0, 3000, 6000, 9000, "14%", 57000, 450]],
        loads(66000, [LS("", "02 40 00 Demo", 6000), LS("", "08 50 00 Windows", 60000)], billed=(9000, None), retainage=450)),
    "25 Headed Schedule of Values, material credits after": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULE OF VALUES", *WORK, "MATERIAL PRESENTLY STORED (NOT IN D OR E)", "TOTAL COMPLETED AND STORED TO DATE (D + E + F)", "% (G / C4)", "BALANCE TO FINISH (C4 - G)", "RETAINAGE 2%"],
        ["", "Garage", *[""] * 8], ["1", "Concrete", 30000, 10000, 5000, 0, 15000, "50%", 15000, 300], ["", "Podium", *[""] * 8], ["2", "Concrete", 20000, 0, 0, 0, 0, "0%", 20000, 0], ["", "Project Sub Total", 50000, 10000, 5000, 0, 15000, "30%", 35000, 300]],
        loads(50000, [LS("1", "Garage: Concrete", 30000), LS("2", "Podium: Concrete", 20000)], billed=(15000, None), retainage=300)),
    "26 G703 1992, page 2's headings with one letter more": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", *WORK, "MATERIAL PRESENTLY STORED", "TOTAL COMPLETED AND STORED TO DATE", "%", "BALANCE TO FINISH", "RETAINAGE"],
        ["", "LOBBY", *[""] * 8], ["", "Flooring", 15000, 0, 0, 0, 0, "0%", 15000, 0], ["", "Lighting", 9000, 0, 0, 0, 0, "0%", 9000, 0],
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE", *WORK, "MATERIALS PRESENTLY STORED", "TOTAL COMPLETED AND STORED TO DATE", "%", "BALANCE TO FINISH", "RETAINAGE"],
        ["", "Paint", 6000, 0, 0, 0, 0, "0%", 6000, 0], ["", "GRAND TOTALS", 30000, 0, 0, 0, 0, "0%", 30000, 0]],
        loads(30000, [LS("", "Flooring", 15000), LS("", "Lighting", 9000), LS("", "Paint", 6000)])),
    "27a A revised value beside the scheduled one": ([
        ["A ITEM NO.", "B NAME", "C SCHEDULED VALUE", "D CHANGE ORDERS", "E REVISED VALUE", "F PREVIOUS", "G CURRENT PERIOD", "H MATERIALS STORED (Not in F or G)", "I TOTAL COMPLETED (F+G+H)", "% (I / E)", "J REMAINING (E - I)", "K RETENTION"],
        ["1", "Sitework", 30000, 2000, 32000, 0, 8000, 0, 8000, "25.00", 24000, 400], ["2", "Masonry", 10000, 0, 10000, 0, 0, 0, 0, "0.00", 10000, 0], ["", "TOTAL", 40000, 2000, 42000, 0, 8000, 0, 8000, "19.05", 34000, 400]],
        asks("could each be the scheduled value", best="E", columns="item,description,,,amount,previous,this,stored,to_date,,balance,retainage", total=42000, says=["count twice"])),
    "27b Earthwork, the application's columns under two headings": ([
        ["A CODE", "B DESCRIPTION OF WORK", "C SCHEDULED VALUE", "WORK COMPLETED", "", "", "G TOTAL COMP. & STORED TO DATE (D+E+F)", "H % (G/C)", "I BALANCE TO COMPLETE (C-G)", "J RETAINAGE"],
        ["", "", "", "D Previous Applications", "This Application: E Work in Place", "F Stored Matls.", "", "", "", ""],
        ["1", "Excavate", 20000, 5000, 5000, 0, 10000, "50%", 10000, 1000], ["2", "Haul", 10000, 0, 1000, 0, 1000, "10%", 9000, 100], *[[str(n), "", 0, 0, 0, 0, 0, "#DIV/0!", 0, 0] for n in range(8, 12)], ["", "TOTALS", 30000, 5000, 6000, 0, 11000, "37%", 19000, 1100]],
        loads(30000, [LS("1", "Excavate", 20000), LS("2", "Haul", 10000)], billed=(11000, None), retainage=1100)),
    "27c Utilities, material and labor under numbered headings, pending changes after": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULED VALUE"],
        ["1", "Mobilize", 1000], ["3", "DEMO:", "$ -"], ["4", "MATERIAL", 500], ["5", "LABOR", 1500], ["6", "SANITARY:", "$ -"], ["7", "MATERIAL", 1200], ["8", "LABOR", 800],
        ["", "Changes to Contract", ""], ["1", "Reroute", 4000], ["", "Total", 9000], ["", "PENDING CHANGE ORDERS", ""], ["1", "Extra vault", 9000]],
        loads(5000, [LS("1", "Mobilize", 1000), LS("4", "DEMO: MATERIAL", 500), LS("5", "DEMO: LABOR", 1500), LS("7", "SANITARY: MATERIAL", 1200), LS("8", "SANITARY: LABOR", 800)],
              says=["carry the heading above", "$9,000.00 of that is still pending", "With the change orders of $4,000.00 left out, that agrees with the sheet's total of $9,000.00"])),
    # ---------- software ----------
    "s1 G703S for a subcontractor": ([
        ["A Item No.", "B Description of Work", "C Scheduled Value", "D Work Completed From Previous Application (D+E)", "E Work Completed This Period", "F Materials Presently Stored (Not in D or E)", "G Total Completed and Stored to Date (D+E+F)", "% (G/C)", "H Balance to Finish (C-G)", "I Retainage"],
        ["1", "Rough-in", 10000, 2000, 3000, 500, 5500, "55%", 4500, 550], ["2", "Trim", 5000, 0, 0, 0, 0, "0%", 5000, 0], ["", "GRAND TOTAL", 15000, 2000, 3000, 500, 5500, "37%", 9500, 550]],
        loads(15000, [LS("1", "Rough-in", 10000), LS("2", "Trim", 5000)], billed=(5500, None), retainage=550)),
    "s3 G703CW, the contract's changes in columns": ([
        ["A Item No.", "B Portion of the Work", "C1 Original Scheduled Value", "C2 Change from Previous Applications", "C3 Change This Period", "C4 Current Scheduled Value", "D Previous Applications", "E This Period", "F Stored Materials", "G Total Completed and Stored", "H Balance to Finish"],
        ["1", "Steel", 40000, 1000, 500, 41500, 10000, 5000, 0, 15000, 26500], ["2", "Deck", 9000, 0, 0, 9000, 0, 0, 0, 0, 9000], ["", "Total", 49000, 1000, 500, 50500, 10000, 5000, 0, 15000, 35500]],
        asks("could each be the scheduled value", best="F", columns="item,description,,,,amount,previous,this,stored,to_date,balance", total=50500, says=["already has the changes"])),
    "s3b G703CW, headings over two rows": ([
        ["Item No.", "Description of Work", "Scheduled Value", "", "", "", "Previous Applications", "This Period", "Total Completed and Stored", "Balance to Finish"], ["", "", "Original", "Change Previous", "Change This Period", "Current", "", "", "", ""],
        ["1", "Steel", 40000, 1000, 500, 41500, 10000, 5000, 15000, 26500], ["2", "Deck", 9000, 0, 0, 9000, 0, 0, 0, 9000], ["", "Total", 49000, 1000, 500, 50500, 10000, 5000, 15000, 35500]],
        asks("could each be the scheduled value", best="F", columns="item,description,,,,amount,previous,this,to_date,balance", total=50500, says=["already has the changes"])),
    "s5 Procore subcontractor invoice, retainage told over four columns": ([
        ["Item No", "Sub Job", "Cost Code", "Cost Type", "Description Of Work", "Scheduled Value", "Work Completed: From Previous Application", "Work Completed: This Period", "Materials Presently Stored", "Total Completed and Stored To Date", "%", "Balance To Finish",
         "From Previous Application", "Retained This Period: Work", "Retained This Period: Rate"],
        ["1", "", "02-220", "S", "Trench", 50000, 10000, 5000, 0, 15000, "30.00%", 35000, 1000, 500, "10.00%"], ["2", "", "02-230", "S", "Backfill", 30000, 0, 0, 0, 0, "0.00%", 30000, 0, 0, "10.00%"], ["", "", "", "", "TOTALS", 80000, 10000, 5000, 0, 15000, "18.75%", 65000, 1000, 500, ""]],
        loads(80000, [LS("1", "Trench", 50000), LS("2", "Backfill", 30000)], billed=(15000, None))),
    "s6 Procore invoice, a Grand Totals block with its own headings": ([
        ["Item No.", "Cost Code", "Description of Work", "Scheduled Value", "From Previous Application", "This Period", "Materials Presently Stored", "Total Completed and Stored to Date", "%", "Balance to Finish", "Retainage"], ["Contract Lines", *[""] * 10],
        ["1", "02-220", "Trench", 50000, 10000, 5000, 0, 15000, "30%", 35000, 1500], ["2", "02-230", "Backfill", 30000, 0, 0, 0, 0, "0%", 30000, 0], ["", "", "TOTALS:", 80000, 10000, 5000, 0, 15000, "18.75%", 65000, 1500],
        ["Grand Totals", *[""] * 10], ["", "", "Description of Work", "Scheduled Value", "From Previous Application", "This Period", "Materials Presently Stored", "Total Completed and Stored to Date", "%", "Balance to Finish", "Retainage"],
        ["", "", "GRAND TOTALS:", 80000, 10000, 5000, 0, 15000, "18.75%", 65000, 1500]],
        loads(80000, [LS("1", "Trench", 50000), LS("2", "Backfill", 30000)], billed=(15000, None), retainage=1500)),
    "s7 Procore schedule import by amount": ([
        ["Sub Job", "Cost Code", "Cost Type", "Description", "Tax Code", "Amount"], ["", "02-220", "S", "Trench", "", "5000.00"], ["", "02-230", "S", "Backfill", "", "3000.00"]],
        loads(8000, [LS("02-220", "Trench", 5000), LS("02-230", "Backfill", 3000)], check="none")),
    "s8 Procore schedule import by unit, priced by override": ([
        ["Cost Code", "Cost Type", "Description", "Quantity", "UOM", "Unit Price", "Subtotal", "Override", "Tax Code"],
        ["01-500", "S", "Mobilization", "", "", "", "", "10000.00", ""], ["22-100", "S", "Copper pipe", 400, "lf", "25.00", "10000.00", "", ""], ["22-400", "S", "Fixtures", 10, "ea", "300.00", "3000.00", "2800.00", ""]],
        loads(22800, [LS("01-500", "Mobilization", 10000), ("22-100", "Copper pipe", "400", "lf", "25.00"), LS("22-400", "Fixtures", 2800)], check="none", says=["not the quantity times the unit price"])),
    "s9 Procore subcontractor schedule, two amounts a row": ([
        ["SOV Position Number", "Budget Code", "SOV Description", "SOV Amount", "Subcontractor SOV Description", "Subcontractor SOV Amount"],
        ["1", "01-100 - Summary", "Electrical", 9000, "Rough-in", 6000], ["1", "01-100 - Summary", "Electrical", 9000, "Trim", 3000]],
        asks("could each be the scheduled value")),
    "s10 Procore budget import, a cost file": ([
        ["Sub Job", "Cost Code", "Cost Type", "Description", "Manual Calculation", "Unit Qty", "UOM", "Unit Cost", "Budget Amount"], ["", "02-220", "S", "Trench", "", 100, "LF", 120, 12000], ["", "02-230", "S", "Backfill", "", 80, "CY", 100, 8000]],
        loads(20000, [("02-220", "Trench", "100", "LF", "120.00"), ("02-230", "Backfill", "80", "CY", "100.00")], check="none", says=["This looks like a cost sheet", "markup"])),
    "s14 GCPay unit price upload": ([
        ["Item Number", "Description", "Units", "Unit Description", "Unit Value"], ["1", "Copper pipe", 400, "LF", 25], ["2", "Fixtures", 10, "EA", 300]],
        loads(13000, [("1", "Copper pipe", "400", "LF", "25.00"), ("2", "Fixtures", "10", "EA", "300.00")], check="none")),
    "s16 CMiC upload, the long description blank": ([
        ["Task Code", "Task Name", "Units", "Weight/Measure", "Rate", "Amount", "Job Code", "Phase Code", "Category Code", "Bill Code", "Retainage %", "Expense Code", "Long Description"],
        ["01", "Copper pipe", 400, "LF", 25, 10000, "J1", "22100", "S", "B1", 10, "", ""], ["02", "Fixtures", 10, "EA", 300, 3000, "J1", "22400", "S", "B1", 10, "", ""]],
        loads(13000, [("01", "Copper pipe", "400", "LF", "25.00"), ("02", "Fixtures", "10", "EA", "300.00")], check="none")),
    "s17 Sage 300 paste": ([
        ["Contract Item", "Description", "Status", "Contract Amount"], ["100", "Framing", "Proposed", 5000], ["200", "Drywall", "Proposed", 7000]],
        loads(12000, [LS("100", "Framing", 5000), LS("200", "Drywall", 7000)], check="none")),
    "s19 Sage Intacct set up, seven cost budgets before the price": ([
        ["Order", "CostCode", "CostCodeDescription", "ItemCode", "Quantity", "Units", "MatlBudget", "LbrBaseBudget", "SubBudget", "RevenueBudget"], ["1", "22100", "Copper pipe", "A", 400, "LF", 4000, 3000, 0, 10000], ["2", "22400", "Fixtures", "B", 10, "EA", 2000, 500, 0, 3000]],
        loads(13000, [("A", "Copper pipe", "400", "LF", "25.00"), ("B", "Fixtures", "10", "EA", "300.00")], check="none")),
    "s20 Buildertrend estimate, cost and price": ([
        ["Item Title", "Cost Code", "Description", "Quantity", "Unit", "Unit Cost", "Builder Total Cost", "Markup", "Markup Amount", "Unit Price", "Total Price"],
        ["Framing", "06100", "Frame walls", 100, "LF", 20, 2000, "25%", 500, 25, 2500], ["Paint", "09900", "Two coats", 10, "EA", 40, 400, "25%", 100, 50, 500]],
        loads(3000, [("06100", "Frame walls", "100", "LF", "25.00"), ("09900", "Two coats", "10", "EA", "50.00")], check="none")),
    "s22 FOUNDATION billing": ([
        ["Item", "Description", "Schedule of Values", "Completed This Period", "Stored Material", "Completed and Stored to Date", "Percent Completed", "Balance to Finish", "Retainage"],
        ["1", "Rough-in", 10000, 4000, 0, 4000, "40%", 6000, 400], ["2", "Trim", 5000, 0, 0, 0, "0%", 5000, 0], ["", "Totals", 15000, 4000, 0, 4000, "26.7%", 11000, 400]],
        loads(15000, [LS("1", "Rough-in", 10000), LS("2", "Trim", 5000)], billed=(4000, None), retainage=400)),
    "s23 QuickBooks progress invoice": ([
        ["Item", "Description", "Est Amt", "Prior Amt", "Curr %", "Total %", "Amount"], ["01", "Rough-in", 10000, 2000, "30.0%", "50.0%", 3000], ["02", "Trim", 5000, 0, "0.0%", "0.0%", 0]],
        asks("could each be the scheduled value", best="C", columns="item,description,amount,previous,,,this", total=15000)),
    "s27 Autodesk Build": ([
        ["SOV number", "Name", "Quantity", "Unit cost", "Amount"], ["1", "Copper pipe", 400, 25, 10000], ["2", "Fixtures", 10, 300, 3000]],
        loads(13000, [("1", "Copper pipe", "400", "ea", "25.00"), ("2", "Fixtures", "10", "ea", "300.00")], check="none", says=["no unit on the sheet say ea", "headed as a cost"])),
    "s29 Constructable, share of the contract": ([
        ["Item No.", "Description of Work", "CSI Division or Cost Code", "Scheduled Value", "% of Contract", "Notes"], ["1", "Rough-in", "26 05 00", 10000, "66.7%", ""], ["2", "Trim", "26 27 00", 5000, "33.3%", "last"], ["", "Total", "", 15000, "100%", ""]],
        loads(15000, [LS("1", "Rough-in", 10000), LS("2", "Trim", 5000)])),
    "s30 PlanSwift takeoff": ([
        ["Page", "Digitizer Item", "Item Number", "Unit value", "Units", "Color"], ["A1", "Copper pipe", "1", 400, "FT", "red"], ["A2", "Fixtures", "2", 10, "EA", "blue"]],
        loads(0, [("1", "Copper pipe", "400", "FT", ""), ("2", "Fixtures", "10", "EA", "")], check="none", says=["takeoff"])),
    "s31 STACK takeoff, three quantities": ([
        ["Accounting Code", "Name", "Unit", "Quantity", "Wastage Qty", "Adjusted Quantity", "Unit Cost", "Measured Quantity", "Selling Price"], ["1", "Pipe", "LF", 100, 10, 110, 5, 100, 700], ["2", "Wire", "LF", 200, 20, 220, 2, 200, 600]],
        asks("could each be")),
    "s32 HeavyBid pricing": ([
        ["Biditem", "Description", "Quantity", "Unit", "Balanced Price", "Bid Price", "Bid Total", "Status"], ["10", "Clearing", 5, "AC", 900, 1000, 5000, "U"], ["20", "Pipe", 100, "LF", 38, 35, 3500, ""]],
        loads(8500, [("10", "Clearing", "5", "AC", "1000.00"), ("20", "Pipe", "100", "LF", "35.00")], check="none")),
    "s33 A bid form with a Schedule column": ([
        ["A Item No.", "B Description", "C Quantity", "D Unit", "Unit Price", "Extended Price", "Schedule", "Check", "Check Note"], ["10", "Clearing", 5, "AC", 1000, 5000, "A", "OK", ""], ["20", "Pipe", 100, "LF", 35, 3500, "A", "OK", ""]],
        loads(8500, [("10", "Clearing", "5", "AC", "1000.00"), ("20", "Pipe", "100", "LF", "35.00")], check="none")),
    "s35 e-Builder first load": ([
        ["Account Code", "Description", "Current SOV", "Change Amount", "New SOV", "Actuals Approved", "Balance to Finish", "Retainage"], ["100", "Framing", 0, 5000, 5000, 0, 5000, 0], ["200", "Drywall", 0, 7000, 7000, 0, 7000, 0]],
        loads(12000, [LS("100", "Framing", 5000), LS("200", "Drywall", 7000)], check="none")),
    "s36 Wisconsin schedule, a contract number on every row": ([
        ["Item #", "Contract Number", "Item Description", "Cost"], ["1", 2209, "Framing", 5000], ["2", 2209, "Drywall", 7000]],
        loads(12000, [LS("1", "Framing", 5000), LS("2", "Drywall", 7000)], check="none")),
    "s37 BuildWorkPro, percent before the balance": ([
        ["Item", "Description", "Scheduled Value", "Previous Applications", "This Period", "Materials Stored", "Total Completed & Stored", "% Complete", "Balance to Finish", "Retainage"],
        ["1", "Rough-in", 10000, 2000, 3000, 0, 5000, 0.5, 5000, 500], ["2", "Trim", 5000, 0, 0, 0, 0, 0, 5000, 0], ["", "Total", 15000, 2000, 3000, 0, 5000, 0.3333, 10000, 500]],
        loads(15000, [LS("1", "Rough-in", 10000), LS("2", "Trim", 5000)], billed=(5000, None), retainage=500)),
    "s39 Sheet-craft, a check flag and no stored column": ([
        ["Item", "Description", "Scheduled Value", "Previous", "This Period", "Total to Date", "Balance to Finish", "% Complete", "Check"], ["1", "Rough-in", 10000, 2000, 3000, 5000, 5000, "50%", "OK"], ["2", "Trim", 5000, 0, 0, 0, 5000, "0%", "OK"], ["", "Total", 15000, 2000, 3000, 5000, 10000, "33%", "OK"]],
        loads(15000, [LS("1", "Rough-in", 10000), LS("2", "Trim", 5000)], billed=(5000, 2000))),
    # ---------- recorded and not tried until the fourth look ----------
    "10b Georgia subcontractor form, Compl. for completed, a change order block": ([
        ["Item No.", "Description", "Scheduled Value", "Work Completed Previous", "Work Completed Current", "Stored Materials", "Total Compl. & Stored", "% Compl.", "Balance To Finish", "Retainage"],
        ["1", "Demo", 8000, 4000, 1500, 500, 6000, "75%", 2000, 600],
        ["2", "Paint", 2000, 0, 500, 0, 500, "25%", 1500, 50],
        ["", "Subtotal", 10000, 4000, 2000, 500, 6500, "65%", 3500, 650],
        ["", "Change Orders", "", "", "", "", "", "", "", ""],
        ["CO-1", "Added door", 1000, 0, 0, 0, 0, "0%", 1000, 0],
        ["", "Subtotal", 1000, 0, 0, 0, 0, "0%", 1000, 0],
        ["", "Total", 11000, 4000, 2000, 500, 6500, "59%", 4500, 650]],
        loads(10000, [LS("1", "Demo", 8000), LS("2", "Paint", 2000)], billed=(6500, None), retainage=650, says=["1 change order row, $1,000.00, left out"])),
    "s1b Textura upload, lump sums": ([
        ["Phase Code", "Phase Code Description", "Budget Amount", "Billing Adjustment", "Retention Adjustment", "Special Budget Amount", "Special Budget Changes"],
        ["01-100", "Mobilize", 5000, "", "", "", ""],
        ["09-250", "Drywall", 20000, "", "", "", ""]],
        asks("no headings", columns="item,description,amount,,,,", total=25000)),
    "s1c Textura upload, unit prices": ([
        ["Phase Code", "Phase Code Description", "Budget Amount", "Billing Adjustment", "Retention Adjustment", "Special Budget Amount", "Special Budget Changes", "Unit of Measure", "Unit Price", "Unit Quantity"],
        ["02-500", "Pipe", "", "", "", "", "", "LF", 25, 400],
        ["02-600", "Valves", "", "", "", "", "", "EA", 300, 4]],
        loads(11200, [("02-500", "Pipe", "400", "LF", "25.00"), ("02-600", "Valves", "4", "EA", "300.00")], check="none")),
    "s14b GCPay lump sum upload": ([
        ["Item Number", "Description", "Value"],
        ["1", "Mobilize", 5000],
        ["2", "Drywall", 20000]],
        loads(25000, [LS("1", "Mobilize", 5000), LS("2", "Drywall", 20000)], check="none")),
    "s37b BuildWorkPro, change orders as their own rows": ([
        ["A Item number", "B Description", "C Scheduled value", "D Previous applications", "E This period", "F Materials presently stored", "G Total completed and stored", "H Percent complete", "I Balance to finish", "Retainage"],
        ["1", "Rough", 30000, 10000, 5000, 0, 15000, "50%", 15000, 1500],
        ["2", "Trim", 10000, 0, 0, 0, 0, "0%", 10000, 0],
        ["CO-01", "Added outlets", 2500, 0, 0, 0, 0, "0%", 2500, 0],
        ["", "Total", 42500, 10000, 5000, 0, 15000, "35%", 27500, 1500]],
        loads(40000, [LS("1", "Rough", 30000), LS("2", "Trim", 10000)], billed=(15000, None), retainage=1500, says=["1 change order row, $2,500.00, left out"])),
    "s38 Consight, the number and the words in one column": ([
        ["Item and description of work", "Scheduled value", "Work completed, previous applications", "Work completed, this period", "Materials stored, not yet installed", "Total completed and stored to date", "Percent complete", "Balance to finish", "Retainage"],
        ["1 Rough-in", 30000, 10000, 5000, 0, 15000, "50%", 15000, 1500],
        ["2 Trim", 10000, 0, 2000, 1000, 3000, "30%", 7000, 300],
        ["Total", 40000, 10000, 7000, 1000, 18000, "45%", 22000, 1800]],
        loads(40000, [LS("", "1 Rough-in", 30000), LS("", "2 Trim", 10000)], billed=(18000, None), retainage=1800)),
    "s29b Constructable, cost code, share of the contract and notes": ([
        ["Item No.", "Description of Work", "CSI Division or Cost Code", "Scheduled Value", "% of Contract", "Notes"],
        ["1", "Rough", "26 05 00", 30000, "75%", "by phase"],
        ["2", "Trim", "26 27 00", 10000, "25%", ""],
        ["", "Total", "", 40000, "100%", ""]],
        loads(40000, [LS("1", "Rough", 30000), LS("2", "Trim", 10000)], says=["Not read: CSI Division or Cost Code, column C; % of Contract, column E."])),
    "21b Two lines alike, empty rows, a change order block": ([
        ["A ITEM NO.", "B DESCRIPTION OF WORK", "C SCHEDULED VALUE", "WORK COMPLETED: D FROM PREVIOUS APPLICATION (D+E)", "E THIS PERIOD", "F MATERIALS PRESENTLY STORED (NOT IN D OR E)", "G TOTAL COMPLETED AND STORED TO DATE (D+E+F)", "% (G/C)", "H BALANCE TO FINISH (C-G)", "I RETAINAGE 5%"],
        ["1", "Ductwork", 12000, 6000, 3000, 0, 9000, "75%", 3000, 450],
        ["7", "Controls", 3000, 0, 1000, 0, 1000, "33%", 2000, 50],
        ["15", "Controls", 3000, 0, 0, 0, 0, "0%", 3000, 0],
        ["16", "", "", "", "", "", "", "#DIV/0!", "", ""],
        ["17", "", 0, 0, 0, 0, 0, "#DIV/0!", 0, 0],
        ["", "SUB TOTALS", 18000, 6000, 4000, 0, 10000, "56%", 8000, 500],
        ["", "Change Orders", "", "", "", "", "", "", "", ""],
        ["1", "Extra damper", 800, 0, 0, 0, 0, "0%", 800, 0],
        ["", "CHANGE ORDER TOTALS", 800, 0, 0, 0, 0, "0%", 800, 0],
        ["", "GRAND TOTALS", 18800, 6000, 4000, 0, 10000, "53%", 8800, 500]],
        loads(18000, [LS("1", "Ductwork", 12000), LS("7", "Controls", 3000), LS("15", "Controls", 3000)], billed=(10000, None), retainage=500, says=["1 change order row, $800.00, left out"])),
    "22b Tank builder, prior application and total complete": ([
        ["A ITEM NO.", "B DESCRIPTION OF WORK", "C SCHEDULED VALUE: UNIT", "QTY", "UNIT PRICE", "VALUE", "WORK COMPLETED: D PRIOR APPLICATION", "E THIS PERIOD", "G TOTAL COMPLETE", "% COMPLETE", "H BALANCE TO FINISH (C - G)", "I RETAINAGE"],
        ["1", "Foundation", "LS", 1, 50000, 50000, 50000, 0, 50000, "100%", 0, 2500],
        ["2", "Coating", "SF", 200, 30, 6000, 0, 1500, 1500, "25%", 4500, 75],
        ["", "TOTALS:", "", "", "", 56000, 50000, 1500, 51500, "92%", 4500, 2575]],
        loads(56000, [LS("1", "Foundation", 50000), ("2", "Coating", "200", "SF", "30.00")], billed=(51500, 50000), retainage=2575)),
    "25b Garage and podium, a material credit under the subtotal": ([
        ["ITEM NO.", "DESCRIPTION OF WORK", "SCHEDULE OF VALUES", "WORK COMPLETED: FROM PREVIOUS APPLICATION (D + E)", "THIS PERIOD", "MATERIAL PRESENTLY STORED (NOT IN D OR E)", "TOTAL COMPLETED AND STORED TO DATE (D + E + F)", "% (G / C4)", "BALANCE TO FINISH (C4 - G)", "RETAINAGE 2%"],
        ["", "Garage", "", "", "", "", "", "", "", ""],
        ["1", "Concrete", 40000, 20000, 5000, 0, 25000, "63%", 15000, 500],
        ["", "Podium", "", "", "", "", "", "", "", ""],
        ["2", "Concrete", 10000, 0, 0, 0, 0, "0%", 10000, 0],
        ["", "Project Sub Total", 50000, 20000, 5000, 0, 25000, "50%", 25000, 500],
        ["", "Material Permanent", "", -3000, "", "", -3000, "", "", ""],
        ["", "Tax Savings", "", "", "", "", "", "", "", ""]],
        loads(50000, [LS("1", "Garage: Concrete", 40000), LS("2", "Podium: Concrete", 10000)], billed="Material Permanent", check="none", says=["Row 7 (Material Permanent)"])),
    "27d Change orders between the scheduled value and the revised one": ([
        ["A ITEM NO.", "B NAME", "C SCHEDULED VALUE", "D CHANGE ORDERS", "E REVISED VALUE", "COMPLETED: F PREVIOUS", "G CURRENT PERIOD", "H MATERIALS STORED (Not in F or G)", "I TOTAL COMPLETED (F+G+H)", "% (I / E)", "J REMAINING (E - I)", "K RETENTION"],
        ["1", "Earthwork", 20000, 1500, 21500, 10000, 2000, 0, 12000, "56", 9500, 1200],
        ["2", "Fence", 5000, 0, 5000, 0, 0, 0, 0, "0", 5000, 0],
        ["", "Total", 25000, 1500, 26500, 10000, 2000, 0, 12000, "45", 14500, 1200]],
        asks("could each be the scheduled value", best="E", columns="item,description,amount,,,previous,this,stored,to_date,pct,balance,retainage", total=25000)),
    "27e Stored materials under This Application": ([
        ["CODE", "DESCRIPTION OF WORK", "SCHEDULED VALUE", "Previous Applications", "This Application: Work in Place", "This Application: Stored Matls.", "TOTAL COMP. & STORED TO DATE (D+E+F)", "% (G/C)", "BALANCE TO COMPLETE (C-G)", "RETAINAGE"],
        ["1", "Strip topsoil", 9000, 4000, 1000, 0, 5000, "56%", 4000, 500],
        ["2", "Storm pipe", 6000, 0, 2000, 500, 2500, "42%", 3500, 250],
        ["", "Total", 15000, 4000, 3000, 500, 7500, "50%", 7500, 750]],
        loads(15000, [LS("1", "Strip topsoil", 9000), LS("2", "Storm pipe", 6000)], billed="add up to $2,000.00", says=["Not read: This Application: Stored Matls., column F"])),
}


class RealLayoutTests(unittest.TestCase):
    maxDiff = None

    def truth(self, name, out, want):
        said = " ".join([*out.get("warnings", []), *out.get("notes", []), (out.get("check") or {}).get("message", ""), out.get("used", "")])
        if want["does"] == "refuses":
            self.assertIn(want["why"], out.get("error") or "", name)
            self.assertFalse(out.get("lines"), name)
            return
        if want["does"] == "asks":
            self.assertIn(want["why"], out.get("ask") or f"no question: {said}", name)
            self.assertEqual(out["lines"], [], name)
            if want["best"]:
                self.assertEqual([c["letter"] for c in out["columns"] if c["field"] == "amount"], [want["best"]], name)
            return
        self.assertFalse(out.get("ask") or out.get("error"), (name, out.get("ask"), out.get("error")))
        self.assertEqual(got(out), want["lines"], (name, said))
        self.assertEqual(out["total_cents"], round(want["total"] * 100), name)
        self.assertEqual(out["check"]["status"], want["check"], (name, said))
        for words in want["says"]:
            self.assertIn(words, said, name)
        billed = out.get("billed")
        if want["billed"] is None:
            self.assertFalse(billed, (name, billed))
        elif want["billed"] == "any":
            self.assertTrue(billed, name)
        elif isinstance(want["billed"], str):
            self.assertIn(want["billed"], billed.get("problem") or "", (name, billed))
        else:
            self.assertEqual((billed.get("to_date_cents"), billed.get("previous_cents")), tuple(None if x is None else x * 100 for x in want["billed"]), (name, billed))
            self.assertEqual(billed["retainage_cents"], None if want["retainage"] is None else want["retainage"] * 100, (name, billed))

    def test_each_as_a_file_and_as_pasted_rows(self):
        for name, (rows, want) in LAYOUTS.items():
            with self.subTest(name):
                self.truth(name, sov_sheet.read_file("a.xlsx", xlsx(rows)), want)
                self.truth(name + ", pasted", out := sov_sheet.read_text(tabs(rows)), want)
                if want["does"] == "loads":
                    nothing_unsaid(self, rows, out, name)

    def test_the_ones_asked_about_load_with_the_columns_picked(self):
        for name, (rows, want) in LAYOUTS.items():
            if want.get("columns"):
                with self.subTest(name):
                    out = sov_sheet.read_file("a.xlsx", xlsx(rows), 0, sov_sheet.columns_from(want["columns"]))
                    self.assertFalse(out.get("ask"), out.get("ask"))
                    self.assertEqual(out["total_cents"], want["total"] * 100, out["warnings"])
                    for words in want["says"]:
                        self.assertIn(words, " ".join(out["warnings"]))


class ThirdLookTests(unittest.TestCase):
    """The third look at the reader, and what the real layouts showed beside loading."""

    def read(self, *rows, columns=None):
        return sov_sheet.read_text(tabs(rows), sov_sheet.columns_from(columns) if columns else None)

    def said(self, out):
        return " ".join([out.get("ask", ""), *out.get("warnings", []), *out.get("notes", [])])

    def test_payments_and_costs_are_not_work_billed(self):
        for before, now in (("Previous Payments", "This Payment"), ("Prior Payments", "Current Payment"), ("Previously Paid", "Paid This Period"), ("Prior Costs", "Current Costs"), ("Previous Net Billed", "This Period Net"), ("Previously Received", "Received This Period")):
            out = self.read(["Description", "Contract Amount", before, now, "Balance"], ["Rough", 30000, 13500, 8100, 8400], ["Finish", 20000, 0, 4500, 15500], ["Total", 50000, 13500, 12600, 23900])
            self.assertEqual(out["total_cents"], 5_000_000, before)
            self.assertIn("problem", out["billed"], before)
            out = self.read(["Description", "Contract Amount", before, now], ["Rough", 30000, 13500, 8100], ["Total", 30000, 13500, 8100])
            self.assertIn("problem", out["billed"], (before, "work was billed, and it says so"))

    def test_a_balance_with_retainage_in_it_is_not_the_retainage(self):
        for name in ("Balance to Finish, Including Retainage", "Balance + Retainage", "Balance to Finish plus Retainage", "Retainage Paid", "Amount Subject to Retainage", "Total Less Retainage", "Balance Incl. Retainage"):
            out = self.read(["Description", "Scheduled Value", "Previous", "This Period", "Total Completed", name], ["Rough", 30000, 15000, 12000, 27000, 5700], ["Finish", 20000, 0, 15000, 15000, 6500], ["Total", 50000, 15000, 27000, 42000, 12200])
            self.assertIsNone(out["billed"].get("retainage_cents"), (name, out["billed"]))
        out = self.read(["Description", "Scheduled Value", "Previous", "This Period", "Total Completed", "Retainage Held"], ["Rough", 30000, 15000, 12000, 27000, 2700], ["Total", 30000, 15000, 12000, 27000, 2700])
        self.assertEqual(out["billed"]["retainage_cents"], 270_000)
        self.assertIn("Retainage from Retainage Held, column F.", out["used"])

    def test_other_names_for_a_change_order_are_said(self):
        for desc in ("Amendment No. 1", "Supplemental Agreement 2", "Change Request 3", "CR-4 outlets", "RCO 2", "FCO #1", "CHG 5", "Change Ord. 1", "Chg Order 2", "CO One", "Extra: outlets", "Additional work - trench"):
            out = self.read(["Description", "Scheduled Value"], ["Rough", 30000], [desc, 2000], ["Total", 32000])
            self.assertEqual(len(out["lines"]), 2, desc)
            self.assertIn("change order", self.said(out), desc)
        for title in ("AMENDMENTS", "CONTRACT AMENDMENTS", "ADDITIONS", "ADDED WORK", "ADDS / DEDUCTS", "CHANGE REQUESTS", "CO LOG"):
            out = self.read(["Description", "Scheduled Value"], ["Rough", 30000], [title, ""], ["Outlets", 2000], ["Total", 32000])
            self.assertIn("change order", self.said(out), title)
        for desc in ("Extra heavy pipe", "Soil amendment", "Additional work platforms", "CRAC unit 2", "Change room lockers"):
            self.assertNotIn("change order", self.said(self.read(["Description", "Scheduled Value"], ["Rough", 30000], [desc, 2000], ["Total", 32000])), desc)

    def test_a_contract_price_beside_how_many(self):
        for name in ("LF", "SF", "Hours", "Pieces", "Takeoff"):
            for price in ("Contract Price", "Scheduled Price"):
                self.assertTrue(self.read(["Description", name, price], ["Pipe", 400, 25], ["Wire", 200, 3]).get("ask"), (name, price))
        self.assertEqual(self.read(["Description", "LF", "Contract Price"], ["Pipe", 400, 10000], ["Wire", 200, 600], ["Total", "", 10600])["total_cents"], 1_060_000)
        self.assertEqual(self.read(["Description", "LF", "Scheduled Value"], ["Pipe", 400, 10000], ["Wire", 200, 600])["total_cents"], 1_060_000)

    def test_a_price_beside_units_and_no_quantity(self):
        self.assertTrue(self.read(["Description", "Unit", "Bid Price"], ["Clearing", "AC", 1000], ["Pipe", "LF", 35]).get("ask"))
        self.assertEqual(self.read(["Description", "Unit", "Bid Price"], ["Clearing", "AC", 1000], ["Pipe", "LF", 3500], ["Total", "", 4500])["total_cents"], 450_000)
        self.assertEqual(self.read(["Description", "Unit", "Bid Price"], ["Clearing", "LS", 1000], ["Pipe", "LS", 3500])["total_cents"], 450_000)

    def test_original_and_revised_contract_rows(self):
        for first, last in (("Original Contract", "Revised Contract"), ("Base Contract Sum", "Adjusted Contract Sum"), ("Original Subcontract", "Revised Subcontract Amount")):
            out = self.read(["Description", "Scheduled Value"], ["Rough", 30000], ["Trim", 20000], [first, 50000], ["Change Order 1", 2000], [last, 52000])
            self.assertEqual((out["total_cents"], out["check"]["status"], len(out["lines"])), (5_000_000, "match", 2), (first, out))
            self.assertIn("1 change order row, $2,000.00", self.said(out))

    def test_quantity_times_price_settles_it(self):
        for head, rows in ((["Description", "Est. Qty", "Unit", "Unit Bid Price", "Extension"], (["Pipe", 400, "LF", 25, 10000], ["Wire", 200, "LF", 3, 600])),
                           (["Description", "SQ", "Price/SQ", "Total"], (["Shingles", 40, 250, 10000], ["Felt", 40, 15, 600])),
                           (["Description", "Hours", "Rate", "Total"], (["Foreman", 100, 100, 10000], ["Helper", 10, 60, 600])),
                           (["Description", "Qty", "Unit Cost", "Unit Price", "Total Price"], (["Pipe", 400, 20, 25, 10000], ["Wire", 200, 2, 3, 600])),
                           (["Description", "Value of Work"], (["Pipe", 10000], ["Wire", 600]))):
            out = self.read(head, *rows)
            self.assertEqual((out.get("ask"), out.get("total_cents")), (None, 1_060_000), head)
        # A cost that multiplies, beside a price that doesn't, is still a question; so is a client's price.
        self.assertTrue(self.read(["Description", "Qty", "Unit Cost", "Unit Price", "Total"], ["Pipe", 400, 20, 25, 8000], ["Wire", 200, 2, 3, 400]).get("ask"))
        self.assertTrue(self.read(["Description", "Hours", "Rate", "Total", "Sell Price"], ["Foreman", 100, 100, 10000, 13000], ["Helper", 10, 60, 600, 800]).get("ask"))

    def test_a_lump_sum_word_for_the_quantity(self):
        out = self.read(["Description", "Quantity", "Unit Price", "Amount"], ["Mob", "LS", "", 5000], ["Pipe", 400, 25, 10000], ["Total", "", "", 15000])
        self.assertEqual((got(out), out["check"]["status"]), ([LS("", "Mob", 5000), ("", "Pipe", "400", "ea", "25.00")], "match"))

    def test_picking_columns_under_headings_nobody_knows(self):
        out = self.read(["Ref", "What", "Dollars agreed"], ["1", "Mob", 5000], ["2", "Rough", 7000], ["", "Total", 12000], columns="item,description,amount")
        self.assertEqual((got(out), out["check"]["status"]), ([LS("1", "Mob", 5000), LS("2", "Rough", 7000)], "match"))
        self.assertEqual(self.said(out).count("must be a plain number"), 0)

    # ---- what the real layouts showed
    def test_a_line_priced_where_nothing_is_read_is_named(self):
        out = self.read(["Description", "Scheduled Value", "Escrow"], ["Rough", 30000, ""], ["Mobilization", "", 10000], ["Trim", 5000, ""])
        self.assertEqual(len(out["lines"]), 2)
        self.assertIn("Mobilization", " ".join(out["warnings"]))
        self.assertIn("column C", " ".join(out["warnings"]))

    def test_the_last_row_that_is_everything_above_it(self):
        rows = [["Item", "Description", "Scheduled Value"], ["1", "Rough", 30000], ["2", "Trim", 20000], ["3", "Test", 5000]]
        out = self.read(*rows, ["", "Labor & Equipment", 55000])
        self.assertEqual((out["total_cents"], out["check"]["status"]), (5_500_000, "match"))
        self.assertIn("If it is a line of its own, add it", out["warnings"][0])
        # With a number of its own it is a line, and the sum is still pointed out.
        self.assertEqual(self.read(*rows, ["4", "Everything else", 55000])["total_cents"], 11_000_000)

    def test_a_check_row_is_only_skipped_when_it_repeats_the_total(self):
        rows = [["Description", "Scheduled Value"], ["Piping", 60000], ["Pumps", 40000], ["Subtotal", 100000]]
        self.assertEqual(self.read(*rows, ["check", 100000], ["Grand Total", 100000])["check"]["status"], "match")
        out = self.read(*rows, ["Check valves", 9000], ["Grand Total", 109000])
        self.assertEqual((out["total_cents"], out["check"]["status"]), (10_900_000, "match"))

    def test_the_picker_knows_percents_changes_and_quantities_done(self):
        rows, _ = LAYOUTS["7b EJCDC 2018 unit price"]
        out = self.read(*rows, columns="item,description,quantity,unit,rate,amount,,,stored,to_date,,balance")
        self.assertEqual((out["total_cents"], out["billed"].get("to_date_cents")), (500_000, 220_000), out["billed"])
        out = self.read(*rows, columns="item,description,quantity,unit,rate,amount,,,stored,to_date,pct,balance")
        self.assertEqual(out["billed"].get("to_date_cents"), 220_000, out["billed"])
        rows, want = LAYOUTS["27a A revised value beside the scheduled one"]
        self.assertEqual(self.read(*rows, columns=want["columns"])["billed"].get("to_date_cents"), 800_000)
        # A column of money whose heading says it was billed still stops it.
        rows = [["Description", "Scheduled Value", "Previous", "This Period", "Total to Date", "Gross Billed"], ["Rough", 30000, 1000, 2000, 3000, 4000], ["Total", 30000, 1000, 2000, 3000, 4000]]
        self.assertIn("problem", self.read(*rows, columns="description,amount,previous,this,to_date,")["billed"])

    def test_rows_with_no_headings_and_a_change_order_title(self):
        out = self.read(["Mobilize", 1000], ["PENDING CHANGE ORDERS", ""], ["Extra vault", 9000])
        self.assertIn("may be change orders", " ".join(out["warnings"]))
        self.assertTrue(self.read(["Unit", "Dollars"], ["LF", 25], ["EA", 300]).get("ask"), "nothing says what they are")

    def test_a_subtotal_by_the_headings_own_name(self):
        out = self.read(["Description", "Scheduled Value"], ["Division 15", ""], ["Piping", 60000], ["Pumps", 40000], ["Division 15", 100000], ["Division 16", ""], ["Wiring", 90000], ["Division 16", 90000])
        self.assertEqual((len(out["lines"]), out["total_cents"]), (3, 19_000_000))
        self.assertIn("(Division 15) looks like a total", " ".join(out["warnings"]))

    def test_headings_half_known_and_a_change_order_code_under_a_strange_one(self):
        self.assertTrue(self.read(["Description", "Contract Number"], ["Framing", 2209], ["Drywall", 2209]).get("ask"), "a contract number isn't a price")
        out = self.read(["Ref.", "Description", "Scheduled Value"], ["1", "Pipe", 8000], ["CO # 2", "Extra inlet", 2500], ["", "Total", 10500])
        self.assertEqual(out["total_cents"], 800_000)
        self.assertIn("1 change order row, $2,500.00", self.said(out))
        self.assertEqual(sov_sheet._field(sov_sheet._words("G CURERNT QUANTITY")), "progress")

    def test_a_misspelled_heading_only_when_no_other_word_fits(self):
        for word, field in (("Qunatity", "quantity"), ("Scheuled Value", "amount"), ("Descripton", "description"), ("Retanage", "retainage"), ("Balanced Price", "rate"), ("Pervious Concrete", "other")):
            found = sov_sheet._field(sov_sheet._words(word))
            self.assertTrue(found == field or field == "rate" and found not in ("balance", "to_date"), (word, found))


class FourthLookTests(unittest.TestCase):
    """The fourth look at the reader: each sheet that came in wrong, or lost a word it should have said."""

    read, said = ThirdLookTests.read, ThirdLookTests.said
    HEAD = ["Item", "Description", "Scheduled Value"]

    # ---- the total, by arithmetic on what really loaded
    def test_a_percent_on_a_sum_with_a_credit_in_it(self):
        for rows, dollars, total in (([["1", "Framing", 10000], ["", "Deduct VE roof", -2000], ["", "Subtotal", 8000], ["", "Overhead and Profit 15%", 1200], ["", "TOTAL", 9200]], "1200.00", 1_120_000),
                                     ([["1", "Framing", 10000], ["2", "Drywall", 20000], ["3", "Credit", -1000], ["", "Overhead & Profit 10%", 2900], ["", "Total", 31900]], "2900.00", 3_290_000),
                                     ([["1", "Framing", 10000], ["", "Deduct VE roof", -2000], ["", "Overhead and Profit 15%", ""], ["", "TOTAL", 9200]], "1200.00", 1_120_000)):
            out = self.read(self.HEAD, *rows)
            self.assertEqual((out["op_pct"], out["total_cents"], out["lines"][-1]["rate"], out["check"]["status"]), ("", total, dollars, "match"), out)
            self.assertRegex(self.said(out), "read as a line of its own")
            self.assertIn("left out", out["check"]["message"])
        self.assertIn("15% of the rows above it", self.said(out), "a percent with no dollars says what it was worked out on")
        out = self.read(self.HEAD, ["1", "Framing", 10000], ["", "Overhead and Profit 15%", 1500], ["", "TOTAL", 11500])
        self.assertEqual((out["op_pct"], out["total_cents"], out["check"]["status"]), ("15", 1_150_000, "match"))

    # ---- retainage
    BILLED = ["Description", "Scheduled Value", "Previous", "This Period", "Total to Date", "Balance to Finish"]

    def billed(self, heads, *cells, columns=None):
        rows = [["Demo", 8000, 4000, 2000, 6000, 2000], ["Paint", 2000, 0, 1000, 1000, 1000], ["Total", 10000, 4000, 3000, 7000, 3000]]
        return self.read([*self.BILLED, *heads], *([*r, *c] for r, c in zip(rows, cells)), columns=columns)

    def test_retainage_released_paid_or_net_is_not_held(self):
        for heads in (["Retainage Held", "Retainage Released"], ["Retainage", "Less Retainage Released"], ["Retainage Withheld", "Retainage Paid"], ["Retainage", "Retainage Billed"], ["Retainage", "Retainage Received"]):
            out = self.billed(heads, [600, 300], [100, 0], [700, 300])
            self.assertEqual((out["billed"]["to_date_cents"], out["billed"]["retainage_cents"]), (700_000, None), heads)
            self.assertIn("Column H", out["billed"]["retainage_note"], heads)
            self.assertIn(f"{heads[1]}, column H", out["used"], heads)
            out = self.billed(heads, [600, 0], [100, 0], [700, 0])
            self.assertEqual(out["billed"]["retainage_cents"], 70_000, "nothing was released yet")
        for net in ("Net Retainage", "Retainage Balance", "Retainage Remaining"):
            out = self.billed(["Retainage", "Retainage Released", net], [600, 300, 300], [100, 0, 100], [700, 300, 400])
            self.assertEqual((out["billed"]["retainage_cents"], out["check"]["status"]), (40_000, "match"), net)
            self.assertIn(f"Retainage from {net}, column I", out["used"])
            out = self.billed(["Retainage", "Retainage Released", net], [600, 300, 300], [100, 0, 90], [700, 300, 390])
            self.assertIsNone(out["billed"]["retainage_cents"], "it isn't what the others come to")
            self.assertIsNone(self.billed(["Retainage", net], [600, 300], [100, 100], [700, 400])["billed"]["retainage_cents"], net)
        out = self.billed(["Retainage", "Retainage Released"], [600, 300], [100, 0], [700, 300], columns="description,amount,previous,this,to_date,balance,retainage,")
        self.assertIsNone(out["billed"]["retainage_cents"], "picked by hand")
        self.assertIn("Retainage Released, column H", out["used"])

    def test_ordinary_headings_beside_the_retainage_leave_it(self):
        for name, cells in (("Balance to Finish, Including Retainage", (2600, 1100, 3700)), ("Total Earned Less Retainage", (5400, 900, 6300)), ("Total Less Retainage", (5400, 900, 6300)), ("Retainage %", ("10%", "10%", "10%"))):
            out = self.billed(["Retainage", name], *([kept, x] for kept, x in zip((600, 100, 700), cells)))
            self.assertEqual(out["billed"].get("retainage_cents"), 70_000, (name, out["billed"]))
            self.assertIn(f"{name}, column H", out["used"])

    def test_billed_net_of_retainage_is_not_the_work_billed(self):
        for name in ("Net Billed to Date", "Total Net Earned to Date", "Net Total Billed", "Total Billed to Date (net of retainage)"):
            for head, rows in ((["Item", "Description", "Contract Value", "Retainage", name, "Balance"], (["1", "Demo", 8000, 600, 5400, 2600], ["2", "Paint", 2000, 100, 900, 1100], ["", "Total", 10000, 700, 6300, 3700])),
                               (["Item", "Description", "Contract Value", name, "Balance"], (["1", "Demo", 8000, 5400, 2600], ["2", "Paint", 2000, 900, 1100], ["", "Total", 10000, 6300, 3700]))):
                out = self.read(head, *rows)
                self.assertEqual(out["total_cents"], 1_000_000)
                self.assertIn("net of retainage", (out["billed"] or {}).get("problem", ""), (name, out["billed"]))

    # ---- rows
    def test_a_row_whose_lookup_failed_is_named(self):
        for row in (["2", "#N/A", "#N/A"], ["2", "", "#N/A"], ["2", "", "#DIV/0!"], ["2", "#N/A", ""], ["", "#N/A", "#N/A"], ["", "", "#N/A"]):
            for total in ([], [["", "Total", 5800]], [["", "Total", "#N/A"]]):
                rows = [self.HEAD, ["1", "Doors", 5000], row, ["3", "Windows", 800], *total]
                for out in (self.read(*rows), sov_sheet.read_file("a.xlsx", xlsx(rows))):
                    self.assertEqual(out["total_cents"], 580_000)
                    self.assertRegex(self.said(out), r"Rows? 3\b", (row, total))
        # A form's empty rows, where only the percent and the balance are worked out, are still only empty.
        out = self.read([*self.HEAD, "% Complete", "Balance to Finish"], ["1", "Doors", 5000, "0%", 5000], ["2", "", 0, "#DIV/0!", 0], ["3", "", "", "#DIV/0!", "#DIV/0!"], ["", "Total", 5000, "0%", 5000])
        self.assertEqual((out["check"]["status"], [w for w in [*out["warnings"], *out["notes"]] if "Row 3" in w or "Rows 3" in w]), ("match", []))

    def test_every_row_that_is_not_a_line_is_named(self):
        head = [*self.HEAD, "Quantity Installed", "Remarks"]
        out = self.read(head, ["1", "Doors", 5000, "", ""], ["2", "Frames", "", 40, ""], ["", "", "", "", "see addendum"], ["3", "", "", "", ""], ["4", "Included", "", "", ""], ["5", "", "Included", "", ""], ["", "", "", 12, ""])
        for n in (3, 4, 6, 7, 8):
            self.assertRegex(self.said(out), rf"Rows?[^.:]*\b{n}\b|{'Included' if n == 6 else 'zzz'}", n)
        # A change order at no cost, and more rows left out than are said one by one.
        self.assertRegex(self.said(self.read(self.HEAD, ["1", "Doors", 5000], ["2", "Change Order 1", 0], ["", "Total", 5000])), r"Row 3\b")
        out = self.read(self.HEAD, ["1", "Doors", 5000], *[["", f"Row of {k}", "TBD"] for k in range(90)])
        self.assertIn("92", self.said(out))

    def test_a_line_with_its_headings_name_when_the_total_has_it(self):
        head, rows = ["Description", "Scheduled Value"], [["Plumbing", ""], ["Rough-in", 5000], ["Fixtures", 5000], ["Electrical", ""], ["Service", 3000], ["Electrical", 3000]]
        out = self.read(head, *rows, ["Total", 16000])
        self.assertEqual((len(out["lines"]), out["total_cents"], out["check"]["status"]), (4, 1_600_000, "match"))
        out = self.read(head, *rows, ["Total", 13000])
        self.assertEqual((len(out["lines"]), out["total_cents"], out["check"]["status"]), (3, 1_300_000, "match"))
        self.assertEqual(len(self.read(head, *rows)["lines"]), 3)

    def test_change_orders_marked_in_a_column_of_their_own(self):
        rows = [["1", "Framing", 10000], ["2", "Drywall", 20000], ["3", "Add closet", 1500], ["", "Total", 31500]]
        put = lambda heading, *cells: self.read(["Item No", heading, "Description", "Scheduled Value"], *([r[0], c, *r[1:]] for r, c in zip(rows, [*cells, ""])))
        for heading, *cells in (("Type", "Base", "Base", "Change Order"), ("Phase", "", "", "CO1"), ("CO #", "", "", "CO 1"), ("Category", "Contract", "Contract", "CO"), ("Type", "", "", "Approved Change Order")):
            out = put(heading, *cells)
            self.assertEqual((out["total_cents"], out["check"]["status"]), (3_000_000, "match"), (heading, out))
            self.assertIn("1 change order row, $1,500.00, left out", self.said(out), heading)
        for heading, *cells in (("CO #", "", "", "1"), ("CO #", "0", "-", "1"), ("C.O. No.", "N/A", "Base", "2"), ("Notes", "", "", "Change order 1"), ("Remarks", "", "by others", "added by CO #1"), ("CO", "", "", "3")):
            out = put(heading, *cells)
            self.assertEqual((out["total_cents"], len(out["lines"])), (3_150_000, 3), (heading, out))
            self.assertIn("Row 4 (Add closet) may be a change order", self.said(out), heading)
        for heading, *cells in (("CO #", "", "", ""), ("CO #", "0", "0", "0"), ("CO #", "N/A", "Base", "-"), ("Notes", "CO2 sensors", "", "by others"), ("Type", "Base", "Base", "Labor"), ("State", "CO", "CO", "CO"), ("Change Orders", 0, 0, 0)):
            out = put(heading, *cells)
            self.assertEqual((out["total_cents"], len(out["lines"])), (3_150_000, 3), (heading, out))
            self.assertNotIn("may be", self.said(out), heading)
        out = put("Change Orders", "", 500, "")
        self.assertEqual(len(out["lines"]), 3, "a column of dollars doesn't mark its row")

    # ---- columns
    def test_an_override_on_some_lines_is_not_the_value(self):
        # The value stands under a heading with no words; the override is only on one line.
        out = self.read(["Item", "Description", "", "Previous", "Override"], ["1", "Doors", 5000, 1000, ""], ["2", "Windows", 800, 0, 900])
        self.assertIn("no column is headed as the scheduled value", out.get("ask") or "")
        out = self.read(["Item", "Description", "Previous", "Override"], ["1", "Doors", 1000, 5000], ["2", "Windows", 0, 900])
        self.assertEqual(out.get("total_cents"), 590_000)

    def test_a_last_row_that_may_be_the_total_when_some_rows_could_not_be_read(self):
        out = self.read(["Description", "Scheduled Value"], ["Rough", 5000], ["Doors", 3000], ["Trim", "TBD"], ["Paint", 1000], ["Labor & Equipment", 13000])
        self.assertIn("Row 6 (Labor & Equipment) may be the sheet's total", self.said(out))
        out = self.read(["Item", "Description", "Scheduled Value"], ["1", "Rough", 5000], ["2", "Doors", 3000], ["3", "Paint", 1000], ["", "see plans", 9500])
        self.assertIn("Row 5 (see plans) may be the sheet's total", self.said(out))
        self.assertNotIn("may be the sheet's total", self.said(self.read(["Description", "Scheduled Value"], ["Rough", 5000], ["Doors", 3000], ["Paint", 1000], ["Steel", 13000])))

    def test_a_page_total_with_dots_is_not_a_heading(self):
        rows = [["Item", "Description", "Count", "Unit", "Bid Price", "Current Contract"], ["1", "Rough", 1200, "EA", "70.790", "84.948.000"], ["", "PAGE TOTAL", "", "", "", "84.948.000"],
                ["Item", "Description", "Count", "Unit", "Bid Price", "Current Contract"], ["2", "Trim", 1, "EA", 126, 126]]
        out = self.read(*rows)
        self.assertEqual([c["heading"] for c in out["columns"]], rows[0])

    def test_a_credit_of_minus_one(self):
        out = self.read(["Item", "Description", "Qty", "Unit", "Unit Price", "Amount"], ["1", "Pipe", 100, "LF", 10, 1000], ["2", "Delete valve", -1, "EA", 200, -200], ["3", "Hydrant", 1, "EA", 3000, 3000], ["", "Total", "", "", "", 3800])
        self.assertEqual((len(out.get("lines")), out.get("total_cents"), out["check"]["status"], out["check"]["sheet_cents"]), (2, 400_000, "match", 380_000), out)
        self.assertIn("(Delete valve) has a negative number", self.said(out))

    def test_completed_cut_short(self):
        for name in ("Total Compl. & Stored", "Total Comp & Stored", "Total Comp. and Stored to Date"):
            self.assertEqual(sov_sheet._field(sov_sheet._words(name)), "to_date", name)
        self.assertNotIn(sov_sheet._field(sov_sheet._words("Workers Comp")), ("to_date", "billed", "pct"))

    def test_a_value_with_change_orders_in_it_says_so(self):
        for name in ("Scheduled Value w/ COs", "Scheduled Value incl. Change Orders", "Scheduled Value with Approved Changes", "Contract Value plus CO", "Current Contract Value", "Current Contract", "New Contract Value", "Revised Contract Value"):
            out = self.read(["Item", "Description", name], ["1", "Demo", 8500], ["2", "Paint", 2000], ["", "Total", 10500])
            self.assertEqual(out.get("total_cents"), 1_050_000, (name, out.get("ask")))
            self.assertIn("may already have change orders in it", self.said(out), name)
        self.assertNotIn("change orders in it", self.said(self.read(["Item", "Description", "Scheduled Value Acme Co"], ["1", "Demo", 8500], ["", "Total", 8500])))
        out = self.read(["Item", "Description", "Change Orders", "Current Contract Value"], ["1", "Demo", 0, 8500], ["2", "Paint", 0, 2000], ["", "Total", 0, 10500])
        self.assertNotIn("change orders in it", self.said(out), "there are none yet")

    def test_columns_known_and_not_used_are_named(self):
        out = self.read(["Item", "Description", "Qty", "Unit", "Unit Price", "Amount", "Quantity Installed to Date"], ["1", "Pipe", 100, "LF", 10, 1000, 60], ["", "Total", "", "", "", 1000, ""])
        self.assertIn("Quantity Installed to Date, column G", out["used"])
        self.assertIn("problem", out["billed"])
        out = self.read([*self.HEAD, "Total Installed"], ["1", "Pipe", 5000, 3000], ["", "Total", 5000, 3000])
        self.assertIn("Total Installed, column D", out["used"])
        self.assertIn("problem", out["billed"])
        out = self.read(["Item", "Description", "Qty", "Unit Price", "Amount", "Quantity Remaining"], ["1", "Pipe", 100, 10, 1000, 100])
        self.assertIn("Quantity Remaining, column F", out["used"])
        self.assertIsNone(out.get("billed"), "nothing was put in yet")
        out = self.read([*self.HEAD, "Override"], ["1", "Doors", 5000, ""], ["2", "Windows", 800, 900], ["", "Total", 5800, ""])
        self.assertIn("Override, column D", out["used"])
        self.assertRegex(" ".join(out["warnings"]), r"Row 3: the figure in Override, column D")
        # A second code, and a percent under a heading that says no more than that.
        out = self.read(["Item", "Cost Code", "Description", "Scheduled Value", "%"], ["1", "09-100", "Doors", 5000, "80%"], ["2", "09-200", "Windows", 800, "20%"])
        self.assertIn("Cost Code, column B", out["used"])
        self.assertIn("%, column E", out["used"])

    def test_a_price_for_an_item(self):
        for name in ("$/Item", "Cost/Item", "Price per Item"):
            out = self.read(["Item", "Description", "Qty", name], ["1", "Doors", 10, 500], ["2", "Windows", 4, 200])
            self.assertEqual((out.get("total_cents"), [l["rate"] for l in out["lines"]]), (580_000, ["500.00", "200.00"]), (name, out))

    def test_a_percent_complete_picked_by_hand_says_work_was_billed(self):
        out = self.read(["1", "Mobilization", 30000, "50%"], ["2", "Rough", 60000, "20%"], ["", "Total", 90000, "30%"], columns="item,description,amount,pct")
        self.assertIn("problem", out["billed"] or {})
        self.assertIsNone(self.read([*self.HEAD, "%"], ["1", "Doors", 5000, "80%"], ["2", "Windows", 1250, "20%"]).get("billed"), "each line's share, for all it says")

    def test_a_total_of_the_units_done_is_asked_about(self):
        head = ["Description", "Units", "Unit Price", "Units Complete", "Total"]
        for curb in ([4, 50, 0, 0], [4, 50, 4, 200]):
            for total in ([], [["Total", "", "", "", 500 + curb[3]]]):
                out = self.read(head, ["Pipe", 10, 100, 5, 500], ["Curb", *curb], *total)
                self.assertIn("Units Complete", out.get("ask") or "", (curb, total))
        out = self.read(head, ["Pipe", 10, 100, 5, 1000], ["Curb", 4, 50, 0, 200])
        self.assertEqual(out.get("total_cents"), 120_000, out.get("ask"))

    # ---- the work a sheet can ask for
    def test_a_crafted_file_is_only_so_much_work(self):
        def sheet(heads, row, last=None):
            return "\n".join(",".join(r) for r in [heads, *[row] * 1998, last or row]).encode()
        ones = lambda n: ["Pipe", *["1"] * n]
        files = {f"{n} of each": sheet(["Description", *["Qty"] * n, *["Unit Price"] * n, *["Schedule"] * n], ones(3 * n)) for n in (3, 5, 8, 19)}
        files["prices"] = sheet(["Description", "Qty", "Total", *["Unit Price"] * 50], ones(52))
        files["counts"] = sheet(["Description", "Unit Price", *["Qty"] * 28, *["Amount"] * 28], ones(57))
        files["billing"] = sheet(["Description", "Unit Price", *["This Period", "Amt X"] * 28], ones(57))
        files["markups"] = sheet(["Description", "Contract Price", *["Labor Cost"] * 12, *["Markup"] * 12], ["Pipe", "5", *["2"] * 12, *["3"] * 12], ["Pipe", "5", *["2"] * 12, *["9"] * 12])
        files["changes"] = sheet(["Description", *["Original Budget"] * 25, *["Change Orders"] * 25, "Contract Value"], ["Pipe", *["1"] * 50, "26"], ["Pipe", *["2"] * 25, *["1"] * 25, "26"])
        files["work done"] = sheet(["Description", "Qty", "Unit Price", "Amount", *["Units Complete"] * 50], ones(53))
        count = [0]
        kept = {name: getattr(sov_sheet, name) for name in ("_number", "_held", "_numeric", "_plain")}

        def counted(call):
            def run(*args):
                count[0] += 1
                return call(*args)
            return run

        try:
            for name, call in kept.items():
                setattr(sov_sheet, name, counted(call))
            for name, data in files.items():
                count[0] = 0
                out = sov_sheet.read_file("a.csv", data)
                self.assertTrue(out.get("ask") or out["lines"], name)
                self.assertLess(count[0], 2_500_000, name)   # cells looked at: about a second
        finally:
            for name, call in kept.items():
                setattr(sov_sheet, name, call)


class FifthLookTests(unittest.TestCase):
    """The fifth look: a word where a figure goes, words dropped from a heading, and what was cut for length."""

    read, said = ThirdLookTests.read, ThirdLookTests.said
    PRICED = ["Item", "Description", "Qty", "Unit", "Unit Price", "Amount"]
    BILLED = ["Item", "Description", "Contract Value", "Retainage"]

    # ---- a cell that holds a word or a mark is not an empty cell
    def test_a_word_or_a_mark_for_the_amount_is_not_priced_from_the_unit_price(self):
        for mark in ("NIC", "N.I.C.", "Included", "incl.", "N/A", "none", "-", "--", "$ -", "$-", "\u2013", "0", "0.00", "$0.00"):
            for total in ([], [["", "Total", "", "", "", 5800]]):
                rows = [self.PRICED, ["1", "Pipe", 100, "LF", 50, 5000], ["2", "Rock removal", 20, "CY", 45, mark], ["3", "Fence", 1, "LS", 800, 800], *total]
                for out in (self.read(*rows), sov_sheet.read_file("a.xlsx", xlsx(rows)), self.read(*rows, columns="item,description,quantity,unit,rate,amount")):
                    self.assertEqual((len(out["lines"]), out["total_cents"]), (2, 580_000), (mark, out["warnings"]))
                    self.assertIn("Row 3 (Rock removal)", self.said(out), mark)
                    if re.search("[A-Za-z]", mark):
                        self.assertIn(f"\u201c{mark}\u201d", self.said(out))
                    self.assertEqual(out["check"]["status"], "match" if total else "none", mark)
        # An empty amount is still worked out, and says so. A heading with a dash under Amount is a heading.
        out = self.read(self.PRICED, ["", "SITEWORK", "", "", "", "-"], ["1", "Pipe", 100, "LF", 50, 5000], ["2", "Rock removal", 20, "CY", 45, ""], ["3", "Fence", 1, "LS", 800, "$"])
        self.assertEqual((len(out["lines"]), out["total_cents"]), (3, 670_000))
        self.assertRegex(self.said(out), r"Rows 4 and 5: .*quantity times its unit price")
        self.assertIn("SITEWORK", self.said(out))

    def test_a_word_for_the_quantity_or_the_price_or_the_override(self):
        out = self.read(self.PRICED, ["1", "Pipe", 100, "LF", 50, 5000], ["2", "Rock removal", 20, "CY", "NIC", ""], ["3", "Fence", "N/A", "LS", 800, ""])
        self.assertEqual((len(out["lines"]), out["total_cents"]), (1, 500_000), out["lines"])
        self.assertIn("Rock removal", self.said(out))
        self.assertIn("Fence", self.said(out))
        head = ["Item", "Description", "Qty", "Unit", "Unit Price", "Override"]
        out = self.read(head, ["1", "Pipe", 100, "LF", 50, 4800], ["2", "Rock removal", 20, "CY", 45, "NIC"], ["3", "Fence", 1, "LS", 800, ""])
        self.assertEqual((len(out["lines"]), out["total_cents"]), (2, 560_000), out)
        self.assertRegex(self.said(out), r"Row 3 \(Rock removal\).*\u201cNIC\u201d")
        out = self.read(head, ["1", "Pipe", 100, "LF", 50, 4800], ["2", "Rock removal", 20, "CY", 45, "-"], ["3", "Fence", 1, "LS", 800, "0.00"])
        self.assertEqual(out["total_cents"], 650_000)
        self.assertRegex(self.said(out), r"Rows 3 and 4: .*Override")

    def test_a_word_in_a_column_that_is_not_read(self):
        out = self.read([*self.PRICED[:5], "Notes"], ["1", "Pipe", 100, "LF", 50, "see plans"], ["2", "Rock removal", 20, "CY", 45, "NIC"])
        self.assertRegex(self.said(out), r"Row 3 \(Rock removal\) says “NIC” in column F")
        self.assertNotIn("Row 2", self.said(out))

    def test_a_word_for_the_amount_with_no_headings(self):
        for mark in ("NIC", "Included", "N/A", "-", "$ -"):
            out = self.read(["Pipe", 100, "LF", 50], ["Rock removal", 20, "CY", 45, mark], ["Fence", 1, "LS", 800])
            self.assertEqual([l["description"] for l in out["lines"]], [] if out.get("ask") else ["Pipe", "Fence"], (mark, out))
            self.assertRegex(f"{self.said(out)} {out.get('ask')}", "Rock removal|row 2")

    def test_a_dash_for_the_total_to_date_is_a_zero(self):
        head = ["Item", "Description", "Scheduled Value", "Previous", "This Period", "Total to Date", "Balance"]
        for mark in ("-", "$ -", "N/A", "0"):
            out = self.read(head, ["1", "Demo", 8000, 1000, 500, mark, 6500], ["2", "Paint", 2000, 0, 0, 0, 2000], ["", "Total", 10000, 1000, 500, 1500, 8500])
            self.assertIn("problem", out["billed"], mark)
        out = self.read(head, ["1", "Demo", 8000, 1000, 500, 1500, 6500], ["2", "Paint", 2000, "-", "$ -", "-", 2000], ["", "Total", 10000, 1000, 500, 1500, 8500])
        self.assertEqual(out["billed"].get("to_date_cents"), 150_000, out["billed"])

    # ---- words in brackets, and on a second line, are the heading's too
    def test_billed_net_of_retainage_in_brackets(self):
        for name in ("Billed to Date (Net)", "Billed to Date, Net", "Total Billed (Net)", "Total Earned (Net)", "Billed to Date (after retainage)", "Billed to Date (excl. retainage)", "Billed to Date (less 10%)",
                     "Billed to Date (less retainage)", "Total Billed (without retention)"):
            out = self.read([*self.BILLED, name, "Balance"], ["1", "Demo", 8000, 600, 5400, 2600], ["2", "Paint", 2000, 100, 900, 1100], ["", "Total", 10000, 700, 6300, 3700])
            self.assertEqual(out["total_cents"], 1_000_000, name)
            self.assertIn("net of retainage", (out["billed"] or {}).get("problem", ""), (name, out["billed"]))
            self.assertIn("column E", out["used"], name)
        for name in ("Completed to Date (incl. previous)", "Total Completed (Previous + This Period)", "Total Completed and Stored to Date (D+E+F)", "Billed to Date (before retainage)", "Billed to Date (gross)", "Billed to Date (incl. retainage)"):
            out = self.read([*self.BILLED, name, "Balance"], ["1", "Demo", 8000, 600, 6000, 2000], ["2", "Paint", 2000, 100, 1000, 1000], ["", "Total", 10000, 700, 7000, 3000])
            self.assertEqual((out["billed"] or {}).get("to_date_cents"), 700_000, (name, out["billed"]))

    def test_one_periods_retainage_or_what_was_released_in_brackets(self):
        head = ["Item", "Description", "Scheduled Value", "Previous", "This Period", "Stored", "Total Completed", "%", "Balance"]
        rows = [["1", "Demo", 8000, 2000, 4000, 0, 6000, "75%", 2000], ["2", "Paint", 2000, 500, 500, 0, 1000, "50%", 1000], ["", "Total", 10000, 2500, 4500, 0, 7000, "70%", 3000]]
        put = lambda names, *cells: self.read([*head, *names], *([*r, *c] for r, c in zip(rows, cells)))
        for name in ("Retainage (This Period)", "Retainage This Period", "Retainage (Released)", "Retainage (paid)", "Retainage (Previous)", "Retainage (Current)", "Retainage for Period", "Retainage Period", "Retainage (10% this period)", "Retainage (this month)"):
            billed = put([name], [200], [50], [250])["billed"]
            self.assertEqual((billed["to_date_cents"], billed["retainage_cents"]), (700_000, None), name)
            self.assertTrue(billed["retainage_note"], name)
        for name in ("Retainage", "Retainage (if variable rate)", "Retainage (10%)", "Retainage (to date)", "Retainage (held)", "Retainage (5% of G)", "Retainage (through this period)"):
            self.assertEqual(put([name], [600], [100], [700])["billed"]["retainage_cents"], 70_000, name)
        for name in ("Retainage (Released)", "Retainage 10% Released"):
            self.assertIsNone(put(["Retainage", name], [600, 300], [100, 0], [700, 300])["billed"]["retainage_cents"], name)

    def test_change_orders_in_the_value_said_in_brackets(self):
        for name in ("Scheduled Value (incl. COs)", "Scheduled Value (with change orders)", "Contract Value (Revised)", "Contract Value (Current)", "Contract Amount (as amended)", "Scheduled Value (Base + COs)"):
            out = self.read(["Item", "Description", name], ["1", "Demo", 8000], ["2", "Paint", 2000])
            self.assertEqual(out.get("total_cents"), 1_000_000, (name, out.get("ask")))
            self.assertIn("may already have change orders in it", self.said(out), name)
        for name in ("Scheduled Value (excl. COs)", "Contract Value (Original)", "Amount (incl. tax)", "Total (excl. tax)", "Contract Amount (per Agreement)", "Scheduled Value (C)"):
            out = self.read(["Item", "Description", name], ["1", "Demo", 8000], ["2", "Paint", 2000])
            self.assertEqual((out.get("total_cents"), "change orders in it" in self.said(out)), (1_000_000, False), (name, out.get("ask")))

    def test_brackets_that_make_it_another_figure(self):
        for name in ("Amount (this period)", "Amount (billed)", "Scheduled Value (remaining)", "Amount (change orders)", "Total (to date)"):
            out = self.read(["Item", "Description", name], ["1", "Demo", 8000], ["2", "Paint", 2000], ["", "Total", 10000])
            self.assertTrue(out.get("ask"), (name, out.get("used")))
        for name in ("Amount (current)", "Total Cost (Unit Cost x Qty)", "Amount (USD)", "Contract Amount (Base Bid)", "Bid Price (Lump Sum)"):
            self.assertEqual(self.read(["Item", "Description", "Qty", name], ["1", "Demo", 1, 8000], ["2", "Paint", 10, 2000], ["", "Total", "", 10000]).get("total_cents"), 1_000_000, name)
        out = self.read(["Item", "Description", "Qty (installed)", "Unit", "Unit Price", "Amount"], ["1", "Pipe", 60, "LF", 50, 3000], ["", "Total", "", "", "", 3000])
        self.assertTrue(out.get("ask") or "Qty (installed), column C" in out["used"].split("Not read:")[-1], out)

    def test_a_line_total_headed_for_one_and_an_override_this_period(self):
        for name in ("Extended Price (per unit)", "Total Price Each"):
            self.assertIn("whole line's price", self.said(self.read(["Item", "Description", "Qty", "Unit", name], ["1", "Pipe", 100, "LF", 3500], ["2", "Curb", 5, "LF", 5000])), name)
        out = self.read(["Description", "Quantity", "UOM", "Unit Price", "Override (This Period)"], ["Pipe", 400, "lf", 25, ""], ["Fixtures", 10, "ea", 300, 2800], ["Mobilization", "", "", "", 1000])
        self.assertEqual(out.get("total_cents"), 1_380_000)
        self.assertIn("was used, not the quantity times the unit price", " ".join(out["notes"]))

    def test_a_divisions_total_with_no_headings(self):
        rows = [["Doors", 3000], ["Paint", 2000], ["Division 1 Total", 5000], ["Pipe", 700], ["Division 2 Total", 700]]
        out = self.read(*rows)
        self.assertEqual((len(out["lines"]), out["total_cents"]), (3, 570_000))
        self.assertIn("Row 3 (Division 1 Total) looks like a total", self.said(out))
        rows[2][1] = 5100
        out = self.read(*rows)
        self.assertEqual(len(out["lines"]), 4)
        self.assertIn("Row 3 (Division 1 Total) may be a total", self.said(out))
        out = self.read(["Overhead doors", 3000], ["Overhead coiling door", 2000], ["Overhead", 500], ["Overhead and Profit 10%", 500], ["Overhead & fee", 90])
        self.assertEqual([l["description"] for l in out["lines"]], ["Overhead doors", "Overhead coiling door"])

    def test_what_is_payable_or_due_to_date_is_after_retainage(self):
        for name in ("Total Payable to Date", "Total Due to Date"):
            out = self.read(["Item", "Description", "Contract Value", "Retainage", name, "Balance"], ["1", "Demo", 8000, 600, 5400, 2600], ["2", "Paint", 2000, 100, 900, 1100], ["", "Total", 10000, 700, 6300, 3700])
            self.assertEqual(out["total_cents"], 1_000_000, name)
            self.assertNotIn("to_date_cents", out.get("billed") or {}, name)

    def test_how_many_this_period_beside_a_price(self):
        for name in ("Qty (This Period)", "Quantity This Period", "Qty Installed"):
            rows = [["Item", "Description", name, "Price"], ["1", "Pipe", 100, 85], ["2", "Curb", 30, 20]]
            self.assertIn("price of one", self.read(*rows).get("ask") or "", name)
            self.assertIn("price of one", self.read(*rows, ["", "Total", "", 9100]).get("ask") or "", name)

    def test_a_long_heading_keeps_what_its_brackets_say(self):
        name = "Scheduled Value of the Work under this Subcontract (labor only)"
        self.assertIn("(labor only)", self.read(["Item", "Description", name], ["1", "Demo", 8000])["used"])
        self.assertNotIn("(D+E", self.read(["Item", "Description", "Scheduled Value", "Total Completed and Stored to Date and Billed (D+E+F)", "Balance"], ["1", "Demo", 8000, 6000, 2000], ["", "Total", 8000, 6000, 2000])["used"])

    def test_a_price_for_each_is_not_the_lines_value(self):
        for name in ("Contract Price Each", "Amount (per unit)", "Scheduled Value (each)", "Contract Amount (Unit)", "Bid Amount (each)", "Scheduled Value per LF", "Contract Price (per unit)", "Amount per SF", "Contract Amount (per ton)", "Scheduled Value /hour"):
            rows = [["Item", "Description", "Qty", "Unit", name], ["1", "Pipe", 100, "LF", 85], ["2", "Curb", 30, "LF", 20]]
            out = self.read(*rows)
            self.assertTrue(out.get("ask") or out["total_cents"] == 910_000 and "price of one" in self.said(out), (name, out))
            self.assertTrue(self.read(*([r[0], r[1], r[4]] for r in rows)).get("ask"), (name, "with no quantity it can't be told"))
            self.assertTrue(self.read(*rows, ["", "Total", "", "", 105]).get("ask"), (name, "a total of the prices alone"))
        for name in ("Contract Amount (per Agreement)", "Scheduled Value"):
            out = self.read(["Item", "Description", "Qty", "Unit", name], ["1", "Pipe", 100, "LF", 8500], ["2", "Curb", 30, "LF", 600])
            self.assertEqual(out["total_cents"], 910_000, name)

    def test_a_second_line_of_the_heading(self):
        billed = [["1", "Demo", 8000, 600, 5400, 2600], ["2", "Paint", 2000, 100, 900, 1100], ["", "Total", 10000, 700, 6300, 3700]]
        for second in ("(Net)", "Net of retainage", "after retainage"):
            for rows in ([[*self.BILLED, "Billed to Date", "Balance"], ["", "", "", "", second, ""]], [["", "", "", "", second, ""], [*self.BILLED, "Billed to Date", "Balance"]]):
                out = self.read(*rows, *billed)
                self.assertIn("problem", out["billed"], (second, rows))
        for second in ("Each", "(per unit)", "per LF"):
            out = self.read(["Item", "Description", "Qty", "Unit", "Contract Price"], ["", "", "", "", second], ["1", "Pipe", 100, "LF", 85], ["2", "Curb", 30, "LF", 20])
            self.assertTrue(out.get("ask") or out["total_cents"] == 910_000, (second, out))
            out = self.read(["Item", "Description", "Qty", "Unit", "Scheduled Value"], ["", "", "", "", second], ["1", "Pipe", 100, "LF", 85], ["2", "Curb", 30, "LF", 20])
            self.assertTrue(out.get("ask") or out["total_cents"] == 910_000, (second, out))

    # ---- what is cut for length
    def test_what_is_said_of_the_whole_sheet_is_never_cut(self):
        head = ["Item", "Description", "Qty", "Unit", "Revised Amount"]
        for count in (9, 89, 280):
            rows = [[str(k), f"Work {k}", 3, "EA", 100] for k in range(1, count + 1)]
            out = self.read(head, *rows, [str(count + 1), "Credit", 1, "LS", -500], ["CO1", "Extra", 1, "LS", 1500], ["", "Total", "", "", count * 100 + 1000])
            said = " ".join(out["warnings"])
            for words in ("may already have change orders in it", "1 change order row, $1,500.00, left out", "(Credit) has a negative number", "divide evenly"):
                self.assertIn(words, said, (count, out["warnings"][-3:]))
            self.assertIn(f"Rows 2 to {count + 1}", said) if count > 9 else None
            self.assertLess(len(out["warnings"]), 30)
            self.assertNotIn("more.", said)
        # The same kind of thing with other figures on each row is put together too, and names every row.
        rows = [[str(k), f"Work {k}", 3, "EA", 10 + k, 100 + 7 * k] for k in range(1, 91)]
        out = self.read(self.PRICED[:5] + ["Revised Contract Amount"], *rows, ["91", "Credit", 1, "LS", -500, -500])
        self.assertIn("change orders in it", " ".join(out["warnings"]))
        self.assertIn("(Credit)", " ".join(out["warnings"]))
        self.assertRegex(" ".join(out["warnings"]), r"Rows 2 to 91")

    def test_columns_past_the_last_one_read_are_said(self):
        wide = lambda k, x: [x] * k
        for after in (58, 60, 300):
            head, row = ["Item", "Description", "Scheduled Value", *(f"Area {k}" for k in range(after))], ["1", "Demo", 8000, *wide(after - 1, 0), 7]
            for out in (self.read(head, row), sov_sheet.read_file("a.xlsx", xlsx([head, row])), sov_sheet.read_file("a.csv", "\n".join(",".join(map(str, r)) for r in (head, row)).encode())):
                self.assertEqual(out["total_cents"], 800_000)
                self.assertIn("first 60 columns", self.said(out))
        self.assertNotIn("first 60 columns", self.said(self.read(["Item", "Description", "Scheduled Value", *wide(70, "")], ["1", "Demo", 8000, *wide(70, "")])))
        head, row = ["Item", "Description", *(f"Area {k}" for k in range(60)), "Scheduled Value"], ["1", "Demo", *wide(60, 5), 8000]
        self.assertIn("first 60 columns", self.read(head, row)["ask"])
        self.assertIn("first 60 columns", sov_sheet.read_file("a.xlsx", xlsx([[f"Plot {k}" for k in range(63)], wide(63, 5)]))["ask"])
        head, row = [*self.BILLED[:3], "Total Completed", "Balance", *(f"Area {k}" for k in range(60))], ["1", "Demo", 8000, 6000, 2000, *wide(60, "")]
        out = self.read(head, row, ["", "Total", 8000, 6000, 2000])
        self.assertIn("first 60 columns", self.said(out), "a heading out there may be the retainage")
        self.assertIn("problem", out["billed"])

    def test_a_list_cut_short_says_how_many_more(self):
        out = self.read(["Item", "Description", "Scheduled Value", "Total Completed", "Balance", *(f"Area {k}" for k in range(7))], ["1", "Demo", 8000, 6000, 2000, *[5] * 7], ["", "Total", 8000, 6000, 2000, *[5] * 7])
        self.assertIn("and 3 more", out["billed"]["problem"])

    def test_deeply_numbered_items_are_only_so_much_work(self):
        rows, code = [["Item", "Description", "Scheduled Value"]], "1"
        for k in range(148):
            rows.append([code, f"W{k}", 100])
            code += ".1"
        rows += [[f"{code[:-2]}.{k + 2}", f"X{k}", 100] for k in range(1840)]
        data = "\n".join(",".join(map(str, r)) for r in rows).encode()
        began = time.process_time()
        out = sov_sheet.read_file("a.csv", data)
        self.assertLess(time.process_time() - began, 2)
        self.assertTrue(out.get("ask") or out["lines"])
        # 1 over 1.1, and never over 10 or 1.x.
        out = self.read(["Item", "Description", "Scheduled Value"], ["1", "Site", 300], ["1.1", "Demo", 100], ["1-2", "Haul", 200], ["10", "Paint", 50], ["", "Total", 350])
        self.assertEqual((out["total_cents"], out["check"]["status"]), (35_000, "match"))


class ShakenLayoutTests(unittest.TestCase):
    """The real layouts with columns lost, moved, misspelled or added: whatever is left, no line is
    worth anything but its own figure without a word about it. SEEDS=5000 for more of them."""

    JUNK = ["Notes", "Paid to Date", "Cost to Date", "Hours", "", "Budget", "Change Orders", "Retainage Released", "Prior Payments", "LF"]

    def shaken(self, rng):
        name = rng.choice([n for n, (rows, want) in LAYOUTS.items() if want["does"] == "loads"])
        rows, want = LAYOUTS[name]
        width = max(len(r) for r in rows)
        rows = [[*r, *[""] * (width - len(r))] for r in rows]
        order = list(range(width))
        for _ in range(rng.choice([0, 1, 1, 2, 3])):
            # Not a column that alone says a row is a change order, a subtotal or priced some other way: without it nothing on the sheet does.
            free = [c for c in order if len(order) > 1 and not any(str(r[c]).startswith(("CO", "Subtotal for", "Override")) for r in rows)]
            if free:
                order.remove(rng.choice(free))
        if rng.random() < 0.2:
            rng.shuffle(order)
        rows = [[r[c] for c in order] for r in rows]
        if rng.random() < 0.3:
            at, junk = rng.randrange(len(order) + 1), rng.choice(self.JUNK)
            rows = [[*r[:at], junk if k == 0 else rng.choice(["", rng.randint(1, 90000)]) if any(isinstance(x, (int, float)) for x in r) else "", *r[at:]] for k, r in enumerate(rows)]
        if rng.random() < 0.2:   # two letters the wrong way round in one heading
            at = rng.randrange(len(rows[0]))
            h = rows[0][at]
            if len(h) > 6:
                k = rng.randrange(1, len(h) - 2)
                rows[0][at] = h[:k] + h[k + 1] + h[k] + h[k + 2:]
        if rng.random() < 0.15 and want["check"] == "match":
            rows.pop()
        if rng.random() < 0.15:
            rows = made_worse(rng, rows, {line[1] for line in want["lines"]})
        return name, rows, want

    def test_no_figure_is_wrong_without_a_word(self):
        loaded = asked = 0
        first, count = int(os.environ.get("SEED_FROM", "0")), int(os.environ.get("SEEDS", "400"))
        for seed in range(first, first + count):
            rng = random.Random(f"shaken {seed}")
            name, rows, want = self.shaken(rng)
            out = sov_sheet.read_text(tabs(rows)) if rng.random() < 0.5 else sov_sheet.read_file("a.xlsx", xlsx(rows))
            where = f"seed {seed}: {name}\n" + "\n".join(" | ".join(map(str, r)) for r in rows) + "\n" + json.dumps({k: v for k, v in out.items() if k != "columns"}, ensure_ascii=False)[:2500]
            if out.get("ask") or out.get("error"):
                self.assertFalse(out.get("lines"), where)
                asked += 1
                continue
            loaded += 1
            nothing_unsaid(self, rows, out, where)
            said = " ".join(out["warnings"])
            true = sorted(round(float(q) * float(r or 0) * 100) for _, _, q, _, r in want["lines"])
            for line in out["lines"]:
                cents = sov.extend(sov.to_milli(line["quantity"]), sov.to_cents(line["rate"])) if line["rate"] else None
                if cents is None:
                    self.assertIn("has no price", said, where)
                elif cents in true:
                    true.remove(cents)
                else:
                    self.assertNotEqual(out["check"]["status"], "match", where)
                    self.assertRegex(f"{said} {out['check']['message']} {out['used']}", "A(?: figure in|mount from) Override|There is no heading row|may be the sheet's total|whole line's price|but the row says|Check the line's figures|headed as a cost|headed as costs|may be a change order|was read as one", where)
            if true:
                self.assertTrue(said or out["notes"], where)
        self.assertGreater(loaded, count * .3)
        self.assertGreater(asked, count * .1)


if __name__ == "__main__":
    unittest.main()
