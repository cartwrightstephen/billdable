"""Schedule of values: quantity x unit rate lines, plus overhead and profit.

This is the way a trade sub bills (Stephen, Oct 12 call): each line is a
quantity at a unit rate, overhead and profit goes on top, and each pay app
bills the quantity completed since the last one, line by line, like an AIA
G703 continuation sheet.

Storage on the job:

    job["sov"] = {
        "op_bp": 1500,              # overhead and profit, basis points (15%)
        "lines": [{
            "id": "sov-1a2b3c", "item": "1", "description": "Rough-in",
            "unit": "ea", "qty_milli": 400000, "rate_cents": 4500,
            "scheduled_cents": 1800000, "done_milli": 120000,
            "stored_cents": 0,      # materials presently stored, not yet installed (G703 column F)
            "co_id": None,          # set on lines added by an approved CO
        }],
    }

Like a G703, the total to date on a line (column G) is work completed plus
materials stored, never more than the line's scheduled value. Each pay app
bills the change in that total, so stored materials are billed when they
arrive and not again when they are installed.

Quantities are stored in thousandths so 12.5 units is exact. Lump-sum lines
are unit "LS" with quantity 1; their progress is a fraction of 1 (0.35 = 35%).
Overhead and profit applies to the base contract lines only. Change-order
lines are added when a CO is approved, at the CO amount, which already
carries its markup.

Quantities from the field are kept apart from what is on a pay app: field_milli on a line is
what job records and imported files added up to, and done_milli is the quantity to date the pay
apps are drafted from. A job record moves only field_milli; Progress Pay App brings done_milli up
to it, or to the figure the person typed. A line with no field_milli (nothing recorded in the
field yet, and every line from before) has its field total at done_milli.

A new job with no schedule of its own gets one lump-sum line for the contract
amount, marked "auto" (auto_line). It stays in step with the contract amount until
a pay app has been sent, and the person can replace it with real lines.

A figure typed on the progress form is on the open draft only. When that pay app is deleted or pulled
back, done_milli comes back to the suggestion (domain._back_to_suggested), so the card and a blank box
bill the same thing.

A pay app's amount per line starts as the suggested amount (work to date less what
is billed). The person can change it on the draft, and the final figure goes on the
pay app: with_amounts writes it onto the line and its continuation-sheet entry, with
suggested_cents beside it. A line billed short is suggested again on the next pay app.

Every amount is whole cents and every rounding is half-up on integers, so the
browser can repeat the arithmetic exactly.
"""

from __future__ import annotations

import csv
import io
import re
import secrets
from decimal import Decimal, DecimalException
from typing import Any

MAX_LINES = 300
MAX_OP_BP = 5000  # 50%
MAX_QTY_MILLI = 1_000_000_000_000  # one billion units
MAX_RATE_CENTS = 10_000_000_000  # $100,000,000
MAX_CELL = 60  # characters read from one pasted cell
MAX_CELLS = 30  # cells read from one pasted row
THOUSANDS_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})+(?:\.\d*)?$")   # 1,200 and 12,000.5; never 30,5, which is thirty and a half
PLAIN_NUMBER_RE = re.compile(r"^-?(?:\d{1,15}(?:\.\d{0,6})?|\.\d{1,6})$")
LIVE_STATUSES = {"draft", "awaiting_approval", "sent", "approved", "partial", "paid"}


class SovError(ValueError):
    pass


# ---------- numbers ----------

def _decimal(value: Any, what: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise SovError(f"{what} is missing.")
    text = str(value)[:40].strip().replace("$", "")
    if re.search(r"\d\s+[\d.,]", text):
        raise SovError(f"{what} has a space inside the number. Write it like 1,200 or 30.5.")
    text = text.replace(" ", "")
    if text.endswith("%"):
        text = text[:-1]
    if "," in text and re.fullmatch(r"-?[\d.,]+", text):
        if not THOUSANDS_RE.match(text):
            raise SovError(f"{what} has a comma that isn't between thousands. Write it like 1,200 or 30.5.")
        text = text.replace(",", "")
    if not text:
        raise SovError(f"{what} is missing.")
    # Plain decimals only: no exponents ("1e9999"), no infinities, nothing long.
    # Anything else is refused before Decimal sees it, so no input costs real CPU.
    if len(str(value)) > 40 or not PLAIN_NUMBER_RE.match(text):
        raise SovError(f"{what} must be a plain number, not {str(value)[:30]!r}.")
    try:
        return Decimal(text)
    except DecimalException:
        raise SovError(f"{what} must be a number.")


def to_milli(value: Any, what: str = "Quantity") -> int:
    """'12.5' -> 12500. Up to three decimals."""
    number = _decimal(value, what) * 1000
    if number != number.to_integral_value():
        raise SovError(f"{what} can have at most three decimals.")
    if abs(number) > MAX_QTY_MILLI:
        raise SovError(f"{what} is too large.")
    return int(number)


def to_cents(value: Any, what: str = "Rate") -> int:
    """'$1,234.50' -> 123450. Up to two decimals."""
    number = _decimal(value, what) * 100
    if number != number.to_integral_value():
        raise SovError(f"{what} can have at most two decimals (cents).")
    if abs(number) > MAX_RATE_CENTS:
        raise SovError(f"{what} is too large.")
    return int(number)


def to_bp(value: Any) -> int:
    """'15' or '15%' -> 1500 basis points. Up to two decimals."""
    if value in (None, ""):
        return 0
    number = _decimal(value, "Overhead and profit") * 100
    if number != number.to_integral_value():
        raise SovError("Overhead and profit can have at most two decimals.")
    bp = int(number)
    if bp < 0 or bp > MAX_OP_BP:
        raise SovError("Overhead and profit must be between 0% and 50%.")
    return bp


def extend(qty_milli: int, rate_cents: int) -> int:
    """Quantity x rate in cents, rounded half-up."""
    return (qty_milli * rate_cents + 500) // 1000


def markup(base_cents: int, op_bp: int) -> int:
    return (base_cents * op_bp + 5000) // 10000


def fmt_qty(milli: int) -> str:
    whole, frac = divmod(int(milli), 1000)
    return f"{whole:,}" if not frac else f"{whole:,}.{frac:03d}".rstrip("0")


# ---------- reading the schedule ----------

def lines(job: dict[str, Any]) -> list[dict[str, Any]]:
    return (job.get("sov") or {}).get("lines") or []


def has_sov(job: dict[str, Any]) -> bool:
    return any(not line.get("co_id") for line in lines(job))


def is_auto(job: dict[str, Any]) -> bool:
    """The job's base schedule is only the one lump-sum line made when no schedule was given."""
    base = [line for line in lines(job) if not line.get("co_id")]
    return len(base) == 1 and bool(base[0].get("auto"))


def auto_line(contract_cents: int, line_id: str) -> dict[str, Any]:
    """One lump-sum line for the contract amount."""
    return {
        "id": line_id, "item": "1", "description": "Contract amount", "unit": "LS", "qty_milli": 1000,
        "rate_cents": contract_cents, "scheduled_cents": contract_cents, "done_milli": 0, "stored_cents": 0,
        "co_id": None, "auto": True,
    }


def follow_contract(job: dict[str, Any], contract_cents: int) -> None:
    """The auto line takes the job's new contract amount."""
    line = next(l for l in lines(job) if not l.get("co_id"))
    line["rate_cents"] = line["scheduled_cents"] = contract_cents


def op_bp(job: dict[str, Any]) -> int:
    return int((job.get("sov") or {}).get("op_bp") or 0)


def line_completed(line: dict[str, Any]) -> int:
    """Value of the work completed on a line (G703 D + E)."""
    if line["done_milli"] >= line["qty_milli"]:
        return line["scheduled_cents"]
    return extend(line["done_milli"], line["rate_cents"])


def line_stored(line: dict[str, Any]) -> int:
    """Materials presently stored on a line (G703 F), within what the line has left."""
    return max(0, min(int(line.get("stored_cents") or 0), line["scheduled_cents"] - line_completed(line)))


def line_to_date(line: dict[str, Any]) -> int:
    """Total completed and stored to date (G703 G)."""
    return line_completed(line) + line_stored(line)


def field_total(line: dict[str, Any]) -> int:
    """The quantity the field has recorded on the line (see the top of this file)."""
    return int(line.get("field_milli", line["done_milli"]))


def anticipated(job: dict[str, Any], line: dict[str, Any]) -> dict[str, Any]:
    """The line as the anticipated figures read it: at its field total, unless the job is marked
    done, when every line is drafted whole."""
    return {**line, "done_milli": line["qty_milli"] if job.get("work_status") == "complete" else field_total(line)}


def suggested_done(line: dict[str, Any], billed_qty: int) -> int:
    """The quantity to date a line bills with no figure typed: its field total, or what is already
    billed when that is more (the sheet's total to date never goes back down)."""
    return max(field_total(line), billed_qty)


def co_rows(job: dict[str, Any], invoice: dict[str, Any]) -> list[dict[str, Any]]:
    """Change orders billed as their own pay-app line while unsigned, with no line on this pay app's
    continuation sheet: its sheet was made before they were schedule lines. Each gets a row of its
    own, so the sheet adds up to the pay app: {co_id, number, scheduled_cents, previous_cents,
    this_cents, to_date_cents}. Billed up to and including this pay app, in the order they were made."""
    order = job.get("invoices", [])
    position = next((i for i, inv in enumerate(order) if inv is invoice or inv.get("id") == invoice.get("id")), len(order))
    earlier = [inv for inv in order[:position] if inv.get("status") in LIVE_STATUSES]
    on_sheet = {entry.get("line_id") for entry in invoice.get("sov_sheet") or invoice.get("sov_lines") or []}
    rows = []
    for co in job.get("change_orders", []):
        co_line = next((l["id"] for l in lines(job) if l.get("co_id") == co["id"]), None)
        previous = sum(l["amount_cents"] for inv in earlier for l in inv.get("lines", []) if l.get("co_id") == co["id"])
        this = sum(l["amount_cents"] for l in invoice.get("lines", []) if l.get("co_id") == co["id"])
        if (previous or this) and (co_line is None or co_line not in on_sheet):
            rows.append({"co_id": co["id"], "number": co.get("number", ""), "scheduled_cents": co["amount_cents"], "previous_cents": previous,
                         "this_cents": this, "to_date_cents": previous + this})
    return rows


NOTE_ITEM_RE = re.compile(r"\bnotes?\b", re.I)


def name_only(job: dict[str, Any], item: dict[str, Any]) -> bool:
    """An item from before files were required (Nov 3), in only on names: nothing it has attached
    has a file behind it. A note item can be filled by a note. An item marked as in hand, overridden
    or made here has no attachments, or stands on its own mark."""
    attached = item.get("attachments") or []
    if not attached or item.get("override") or item.get("marked_in_hand"):
        return False
    records = {r["id"]: r for r in job.get("records", [])}
    def real(a: dict[str, Any]) -> bool:
        rec = records.get(a.get("record_id"))
        return bool(rec and (rec.get("file_ids") or NOTE_ITEM_RE.search(str(item.get("label") or ""))))
    return not any(real(a) for a in attached)


def name_only_open(job: dict[str, Any], invoice: dict[str, Any], item: dict[str, Any]) -> bool:
    """name_only on a pay app not sent yet: what went out stays as it was sent."""
    return invoice.get("status") in {"draft", "awaiting_approval"} and name_only(job, item)


def retainage_on(cents: int, pct: int) -> int:
    """Retainage at a whole percent, half-up, for display beside a line."""
    return (cents * pct + 50) // 100


def sheet_columns(entry: dict[str, Any], retainage_pct: int = 0) -> dict[str, int]:
    """The G703 columns for one continuation-sheet entry. Entries from before stored
    materials have no work/stored split: all of their billing is work. An entry held at its own
    percent (retainage by line, Nov 27) carries retainage_pct, which the retainage column reads."""
    retainage_pct = int(entry.get("retainage_pct", retainage_pct) or 0)
    to_date = entry["to_date_cents"]
    stored = int(entry.get("stored_cents") or 0)
    work_this = entry.get("work_this_cents", entry["amount_cents"])
    previous = entry.get("prev_work_cents", to_date - entry["amount_cents"] - stored)
    return {
        "scheduled": entry["scheduled_cents"],
        "previous": previous,
        "this_period": work_this,
        "stored": stored,
        "to_date": to_date,
        "pct": (100 * to_date) // entry["scheduled_cents"] if entry["scheduled_cents"] else 0,
        "balance": entry["scheduled_cents"] - to_date,
        "retainage": retainage_on(to_date, retainage_pct),
    }


def qty_to_date(entry: dict[str, Any]) -> str:
    """The quantity completed to date on a sheet entry, with its unit (Stephen's Oct 29 review,
    M2), or "" for a lump sum and for entries from before quantities were kept."""
    if str(entry.get("unit", "")).upper() == "LS" or entry.get("qty_milli_to_date") is None:
        return ""
    return f"{fmt_qty(entry['qty_milli_to_date'])} {entry.get('unit', '')}".strip()


def totals(job: dict[str, Any]) -> dict[str, int]:
    base = [l for l in lines(job) if not l.get("co_id")]
    cos = [l for l in lines(job) if l.get("co_id")]
    bp = op_bp(job)
    base_scheduled = sum(l["scheduled_cents"] for l in base)
    base_to_date = sum(line_to_date(l) for l in base)
    co_scheduled = sum(l["scheduled_cents"] for l in cos)
    co_to_date = sum(line_to_date(l) for l in cos)
    op_scheduled = markup(base_scheduled, bp)
    op_to_date = markup(base_to_date, bp)
    return {
        "base_scheduled_cents": base_scheduled,
        "op_scheduled_cents": op_scheduled,
        "contract_cents": base_scheduled + op_scheduled,
        "co_scheduled_cents": co_scheduled,
        "scheduled_cents": base_scheduled + op_scheduled + co_scheduled,
        "base_to_date_cents": base_to_date,
        "op_to_date_cents": op_to_date,
        "co_to_date_cents": co_to_date,
        "to_date_cents": base_to_date + op_to_date + co_to_date,
    }


def live_invoices(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [inv for inv in job.get("invoices", []) if inv.get("status") in LIVE_STATUSES]


def billed(job: dict[str, Any], skip: dict[str, Any] | None = None) -> dict[str, Any]:
    """What earlier pay apps (sent or drafted, not void) already billed, per line. skip leaves
    one pay app out: the open draft, to ask what the period comes to without it."""
    by_line: dict[str, int] = {}
    qty_by_line: dict[str, int] = {}
    work_by_line: dict[str, int] = {}
    adjusted: set[str] = set()
    op = 0
    co_line = {l["co_id"]: l["id"] for l in lines(job) if l.get("co_id")}
    for inv in live_invoices(job):
        if inv is skip:
            continue
        adjusted.update(e["line_id"] for e in inv.get("sov_sheet") or [] if e.get("suggested_cents") is not None)
        for entry in inv.get("sov_lines", []):
            by_line[entry["line_id"]] = by_line.get(entry["line_id"], 0) + entry["amount_cents"]
        # Quantities come from the whole continuation sheet: a line can move on a $0 period
        # (stored materials installed) and still be on the pay app at its new quantity.
        for entry in inv.get("sov_sheet") or inv.get("sov_lines", []):
            qty_by_line[entry["line_id"]] = max(qty_by_line.get(entry["line_id"], 0), entry.get("qty_milli_to_date", 0))
            work = entry.get("work_to_date_cents", entry["to_date_cents"])
            work_by_line[entry["line_id"]] = max(work_by_line.get(entry["line_id"], 0), work)
        op += inv.get("op_cents", 0)
        # An unsigned CO billed before it was approved counts against its line.
        for entry in inv.get("lines", []):
            line_id = co_line.get(entry.get("co_id"))
            if line_id:
                by_line[line_id] = by_line.get(line_id, 0) + entry["amount_cents"]
                # Billed whole: on the sheet it is previous work, like anything else billed before.
                work_by_line[line_id] = max(work_by_line.get(line_id, 0), entry["amount_cents"])
                qty_by_line[line_id] = max(qty_by_line.get(line_id, 0), next(l["qty_milli"] for l in lines(job) if l["id"] == line_id))
    return {"by_line": by_line, "qty_by_line": qty_by_line, "work_by_line": work_by_line, "adjusted": adjusted, "op_cents": op}


def this_period(job: dict[str, Any], skip: dict[str, Any] | None = None, field: bool = False) -> dict[str, Any]:
    """The pay-app lines for work completed since the last pay app, as suggested amounts. skip
    (the open draft) reads the period as if that draft weren't there. field reads every line at
    its field total: everything recorded and not yet billed, whatever day it was for."""
    already = billed(job, skip)
    out, sheet = [], []
    for line in lines(job):
        if field:
            # As a blank box bills it: never below the quantity already billed.
            line = anticipated(job, line)
            line = {**line, "done_milli": max(line["done_milli"], already["qty_by_line"].get(line["id"], 0))}
        to_date = line_to_date(line)
        before = already["by_line"].get(line["id"], 0)
        amount = to_date - before
        credit = line["scheduled_cents"] < 0 and amount < 0
        previous_qty = already["qty_by_line"].get(line["id"], 0)
        # A line an earlier pay app billed past the work recorded (an amount changed by hand) stands
        # at what was billed: the sheet's total to date never goes back down.
        ahead = max(0, before - to_date) if line["scheduled_cents"] >= 0 else 0
        to_date += ahead
        completed = line_completed(line) + ahead
        # A credit's line comes off all at once, or the rest of one an earlier pay app (from before
        # Duracash) took part of: previous is what was taken.
        prev_work = before if line["scheduled_cents"] < 0 else min(already["work_by_line"].get(line["id"], 0), completed)
        entry = {
            "line_id": line["id"],
            "item": line.get("item", ""),
            "description": line["description"],
            "unit": line["unit"],
            "rate_cents": line["rate_cents"],
            "scheduled_cents": line["scheduled_cents"],
            "qty_milli_this": max(0, line["done_milli"] - previous_qty),
            "qty_milli_to_date": line["done_milli"],
            "qty_milli": line["qty_milli"],
            # A credit change order's line (R3-06) bills negative, coming off this pay app.
            "amount_cents": amount if credit else max(0, amount),
            "to_date_cents": to_date,
            "work_to_date_cents": completed,
            "prev_work_cents": prev_work,
            "work_this_cents": completed - prev_work,
            "stored_cents": line_stored(line),
        }
        if line["id"] in already["adjusted"]:
            entry["carried"] = True
        # The continuation sheet lists every line, like a G703; only lines with new work are billed.
        sheet.append(entry)
        if amount > 0 or credit:
            out.append(entry)
    # On the base lines as they stand on the sheet, a line billed ahead of the work at what was billed.
    co_ids = {l["id"] for l in lines(job) if l.get("co_id")}
    op_this = max(0, markup(sum(e["to_date_cents"] for e in sheet if e["line_id"] not in co_ids), op_bp(job)) - already["op_cents"])
    return {"lines": out, "sheet": sheet, "op_cents": op_this, "total_cents": sum(l["amount_cents"] for l in out) + op_this}


def unbilled(job: dict[str, Any]) -> int:
    """What is recorded and not on a pay app yet."""
    return this_period(job, field=True)["total_cents"]


def line_room(line: dict[str, Any], before: int) -> int:
    """The most a pay app can bill on a line: what is left of its scheduled value."""
    return max(0, line["scheduled_cents"] - before)


def with_amounts(job: dict[str, Any], period: dict[str, Any], amounts: dict[str, int],
                 skip: dict[str, Any] | None = None) -> dict[str, Any]:
    """The period with the amounts the person chose per line in place of the suggested ones.
    Each changed entry keeps suggested_cents, and its sheet columns follow the final amount:
    previous + this period + stored = total to date = what is billed on the line through this
    pay app. Overhead and profit follows the base lines as billed. An amount for a line that is
    gone, or for a credit line, is dropped; one past the line's balance is cut to it. Adds `kept`
    (the amounts that differ from the suggested ones) and `cut` (the entries cut down)."""
    already = billed(job, skip)
    by_id = {line["id"]: line for line in lines(job)}
    sheet, kept, cut = period["sheet"], {}, []
    for entry in sheet:
        line, want = by_id[entry["line_id"]], amounts.get(entry["line_id"])
        if want is None or line["scheduled_cents"] < 0:
            continue
        before = already["by_line"].get(line["id"], 0)
        final = min(want, line_room(line, before))
        if final != want:
            cut.append(entry)
        if final == entry["amount_cents"]:
            continue
        kept[line["id"]] = final
        to_date = before + final
        # Previous is the work the last sheet showed, as this_period reads it: a typed amount that ran
        # past the quantities on the line doesn't come back as this period's work.
        prev_work = min(max(entry["prev_work_cents"], already["work_by_line"].get(line["id"], 0)), to_date)
        stored = min(entry["stored_cents"], to_date - prev_work)
        entry.update({
            "suggested_cents": entry["amount_cents"], "amount_cents": final, "to_date_cents": to_date,
            "prev_work_cents": prev_work, "stored_cents": stored, "work_this_cents": to_date - stored - prev_work,
            "work_to_date_cents": to_date - stored,
        })
        # The quantity this amount stands for, so the next pay app suggests the rest in quantities too.
        work_milli = line["qty_milli"] if to_date - stored >= line["scheduled_cents"] else (to_date - stored) * 1000 // line["rate_cents"]
        entry["qty_milli_this"] = max(0, work_milli - already["qty_by_line"].get(line["id"], 0))
        entry["qty_milli_to_date"] = work_milli
    op_cents = period["op_cents"]
    if kept:
        base = sum(already["by_line"].get(e["line_id"], 0) + e["amount_cents"] for e in sheet if not by_id[e["line_id"]].get("co_id"))
        op_cents = max(0, markup(base, op_bp(job)) - already["op_cents"])
    out = [e for e in sheet if e["amount_cents"] > 0 or (e["scheduled_cents"] < 0 and e["amount_cents"] < 0)]
    return {"lines": out, "sheet": sheet, "op_cents": op_cents, "total_cents": sum(e["amount_cents"] for e in out) + op_cents,
            "kept": kept, "cut": cut}


def line_label(entry: dict[str, Any]) -> str:
    item = f"{entry['item']}. " if entry.get("item") else ""
    pct = (100 * entry["qty_milli_to_date"]) // entry["qty_milli"] if entry["qty_milli"] else 0
    # The amount isn't quantity x rate when it was changed by hand, now or on an earlier pay app.
    note = " (amount adjusted)" if entry.get("suggested_cents") is not None else " (includes an earlier adjustment)" if entry.get("carried") else ""
    # Materials stored and not yet installed, billed this period: said, so a line at 0% complete
    # that bills $1,500 doesn't read as a mistake on the pay app and its email.
    stored_new = entry.get("amount_cents", 0) - entry.get("work_this_cents", entry.get("amount_cents", 0)) if entry.get("stored_cents") else 0
    if stored_new > 0:
        note += f", materials stored ${stored_new / 100:,.2f}"
    if entry["unit"].upper() == "LS" and entry["qty_milli"] == 1000:
        return f"{item}{entry['description']} ({pct}% complete to date){note}"
    return (
        f"{item}{entry['description']}: {fmt_qty(entry['qty_milli_this'])} {entry['unit']} this period"
        f" × ${entry['rate_cents'] / 100:,.2f} ({fmt_qty(entry['qty_milli_to_date'])} of {fmt_qty(entry['qty_milli'])}, {pct}% to date){note}"
    )


def continuation_sheet(job: dict[str, Any], invoice: dict[str, Any]) -> str:
    """A plain-text G703-style table of an invoice's schedule-of-values lines."""
    entries = invoice.get("sov_sheet") or invoice.get("sov_lines") or []
    if not entries:
        return ""
    pct_ret = int(invoice.get("retainage_pct", job.get("retainage_pct")) or 0)  # as held on this pay app (R4-07)
    rows = [("Item", "Description", "Scheduled", "Previous", "This period", "Stored", "Qty to date", "To date", "%", "Balance", "Retainage")]
    for e in entries:
        c = sheet_columns(e, pct_ret)
        rows.append((
            e.get("item", ""),
            e["description"][:40],
            *(f"{c[k] / 100:,.2f}" for k in ("scheduled", "previous", "this_period", "stored")),
            qty_to_date(e),
            f"{c['to_date'] / 100:,.2f}",
            f"{c['pct']}%",
            f"{c['balance'] / 100:,.2f}",
            f"{c['retainage'] / 100:,.2f}",
        ))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    text = []
    for n, r in enumerate(rows):
        text.append("  ".join(c.ljust(widths[i]) if i < 2 else c.rjust(widths[i]) for i, c in enumerate(r)).rstrip())
        if n == 0:
            text.append("-" * len(text[0]))
    for row in co_rows(job, invoice):
        text.append(f"CO {row['number']}: scheduled {row['scheduled_cents'] / 100:,.2f}, previous {row['previous_cents'] / 100:,.2f}, "
                    f"this period {row['this_cents'] / 100:,.2f}, to date {row['to_date_cents'] / 100:,.2f}")
    if invoice.get("op_cents"):
        text.append(f"Overhead and profit {op_bp(job) / 100:g}% on this period's base work: {invoice['op_cents'] / 100:,.2f}")
    return "\n".join(text)


# ---------- building lines from input ----------

def clean_lines(raw_lines: Any, existing: list[dict[str, Any]], new_id) -> list[dict[str, Any]]:
    """Validate lines sent by the editor. Keeps ids and progress of lines that already exist."""
    if not isinstance(raw_lines, list):
        raise SovError("Lines must be a list.")
    if len(raw_lines) > MAX_LINES:
        raise SovError(f"A schedule can have at most {MAX_LINES} lines.")
    old = {l["id"]: l for l in existing if not l.get("co_id")}
    # Ids must be unique: a repeated id would merge two lines' billing and under-bill the job.
    used = {l["id"] for l in existing if l.get("co_id")}
    out, errors = [], []
    for n, raw in enumerate(raw_lines, start=1):
        if not isinstance(raw, dict):
            errors.append(f"Line {n} is not a line.")
            continue
        try:
            description = str(raw.get("description") or "").strip()[:200]
            if not description:
                raise SovError("needs a description")
            unit = str(raw.get("unit") or "").strip()[:12]
            # A blank quantity (spaces too, as the editor reads it) is one: a lump sum.
            quantity = raw.get("quantity")
            qty = to_milli(1 if quantity is None or str(quantity).strip() == "" else quantity, "quantity")
            if str(raw.get("rate") if raw.get("rate") is not None else "").strip() == "":
                raise SovError("needs a price (unit rate)")
            rate = to_cents(raw.get("rate"), "rate")
            if qty <= 0:
                raise SovError("quantity must be more than zero")
            if rate <= 0:
                raise SovError("rate must be more than zero")
            if not unit:
                unit = "LS" if qty == 1000 else "ea"
            scheduled = extend(qty, rate)
            if scheduled > 10_000_000_000:
                raise SovError("is more than $100,000,000")
        except SovError as exc:
            errors.append(f"Line {n} ({str(raw.get('description') or '').strip()[:40] or 'no description'}): {str(exc).rstrip('.')}.")
            continue
        prior = old.get(raw.get("id")) if isinstance(raw.get("id"), str) else None
        if prior and prior["id"] in used:
            prior = None  # the same id sent twice: the second copy is a new line
        line_id = prior["id"] if prior else new_id()
        while line_id in used or (not prior and line_id in old):
            line_id = new_id()
        used.add(line_id)
        entry = {
            "id": line_id,
            "item": str(raw.get("item") or "").strip()[:12] or str(n),
            "description": description,
            "unit": unit,
            "qty_milli": qty,
            "rate_cents": rate,
            "scheduled_cents": scheduled,
            "done_milli": min(prior["done_milli"], qty) if prior else 0,
            "stored_cents": 0,
            "co_id": None,
        }
        if prior and "field_milli" in prior:
            entry["field_milli"] = min(prior["field_milli"], qty)
        if prior:  # materials stored on the line stay, within what the edited line has left
            entry["stored_cents"] = max(0, min(int(prior.get("stored_cents") or 0), scheduled - line_completed(entry)))
        out.append(entry)
    if errors:
        raise SovError(" ".join(errors[:10]) + (f" And {len(errors) - 10} more." if len(errors) > 10 else ""))
    return out


# ---------- pasting from a spreadsheet ----------

# A trailing minus ("500.00-") is still a number cell, so it is refused by name, not passed over for another cell.
NUMBER_RE = re.compile(r"^\(?-?\$?(?:\d[\d,]{0,20})?(?:\.\d{1,6})?-?\)?%?$")
QTY_UNIT_RE = re.compile(r"^(\d[\d,]*(?:\.\d+)?)\s+([A-Za-z]{1,6}\.?)$")
# "Tile 1200 SF @ 8.50", "1,200 sf at $8.50/sf" or "300 LF x 4.25" in one cell: a description (optional),
# a quantity, a unit (optional) and a rate.
AT_RATE_RE = re.compile(
    r"^(?:(?P<desc>[^@]*?[A-Za-z][^@]*?)\s+)?(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z]{1,6}\.?)?"
    r"\s*(?P<sep>@|\bat\b|\bx\b)\s*(?P<dollar>\$)?(?P<rate>\d[\d,]*(?:\.\d{1,2})?)\s*(?:/\s*[A-Za-z]{1,6}\.?|\bper\s+[A-Za-z]{1,6}\.?)?$",
    re.I,
)
# The one-cell patterns (AT_RATE_RE, DESC_QTY_UNIT_RE, DESC_AMOUNT_RE) slow down with the square of
# a line's length when run whole. `_tail_match` reads them the same way in linear time: the part after
# the description (quantity, unit, rate, amount) is matched where it can start, a whitespace run
# within the last TAIL characters, and the description before it is checked once.
TAIL = 80
# What follows the description in each pattern, anchored at the end as in the whole pattern.
AT_RATE_TAIL_RE = re.compile(AT_RATE_RE.pattern.split(r"\s+)?", 1)[1], re.I)
_LETTER_I_RE = re.compile(r"[A-Za-z]", re.I)
_LETTER_RE = re.compile(r"[A-Za-z]")
_SPACE_THEN_TEXT_RE = re.compile(r"\s(?=\S)")


def _tail_match(text: str, tail_re: "re.Pattern[str]", desc_ok, desc_optional: bool = False) -> "dict[str, Any] | None":
    """A description, a space and `tail_re`, read as the whole one-cell pattern reads it (the
    shortest description that fits), with `desc_ok` saying whether a description fits, as
    {group: text}. With `desc_optional`, a line that is the tail alone matches too, desc None."""
    start = max(0, len(text) - TAIL)
    for m in _SPACE_THEN_TEXT_RE.finditer(text, max(0, start - 1)):
        q = m.end()
        t = tail_re.match(text, q)
        if t:
            desc = text[:q].rstrip()
            if desc and desc_ok(desc):
                return {**t.groupdict(), "desc": desc}
    if desc_optional and len(text) <= TAIL and (t := tail_re.match(text)):
        return {**t.groupdict(), "desc": None}
    return None


def _desc_amount(line: str) -> "dict[str, Any] | None":
    """DESC_AMOUNT_RE.match(line.strip())."""
    return _tail_match(line.strip(), DESC_AMOUNT_TAIL_RE,
                       lambda d: "," not in d and '"' not in d and _LETTER_RE.search(d) is not None)


def _at_rate(cell: str) -> "dict[str, Any] | None":
    """AT_RATE_RE, except that "x" between two plain numbers is a size ("Ceiling grid 2 x 2", "Tile
    12 x 24"), not a rate: "x" counts only with a unit word before it or a $ on the rate."""
    m = _tail_match(cell.strip(), AT_RATE_TAIL_RE, lambda d: "@" not in d and _LETTER_I_RE.search(d) is not None, True)
    if m and m["sep"].lower() == "x" and not m["dollar"] and (m["unit"] or "").lower().rstrip(".") not in UNIT_WORDS:
        return None
    return m


ITEM_RE = re.compile(r"^[A-Za-z]?\d+(\.\d+)*[A-Za-z]?$")
# Words that say "how many", not "how much": a lone number followed by one of these is a quantity
# with no price ("Site cleanup, 3 loads"), never a lump sum of $3. LS and "lot" are left out on purpose.
UNIT_WORDS = frozenset("""
    ea each pc pcs piece pieces unit units set sets
    load loads trip trips truck trucks
    hr hrs hour hours day days wk wks week weeks mo mos month months
    lf ft feet foot sf sqft sy cy cf yd yds m m2 m3 lm
    ton tons lb lbs gal gals bag bags roll rolls sheet sheets box boxes pallet pallets
    crew crews man men visit visits
""".split())
# "Concrete 2,400 SF" or "Haul 3 loads" in one cell: a description, a quantity and a unit word.
DESC_QTY_UNIT_RE = re.compile(r"^(?P<desc>.*?[A-Za-z].*?)\s+(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z]{1,6}\.?)$")
DESC_QTY_UNIT_TAIL_RE = re.compile(DESC_QTY_UNIT_RE.pattern.split(r"\s+", 1)[1])


def _desc_qty_unit(cell: str) -> "dict[str, Any] | None":
    m = _tail_match(cell.strip(), DESC_QTY_UNIT_TAIL_RE, lambda d: "\n" not in d and _LETTER_RE.search(d) is not None)
    return m if m and m["unit"].lower().rstrip(".") in UNIT_WORDS else None


# "Mobilization 12,500" or "Demo $3,500" on its own line: a description and a lump sum.
DESC_AMOUNT_RE = re.compile(r"^(?P<desc>[^,\"]*?[A-Za-z][^,\"]*?)\s+(?P<amount>\$?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?)$")
DESC_AMOUNT_TAIL_RE = re.compile(DESC_AMOUNT_RE.pattern.split(r"\s+", 1)[1])
TOTAL_RE = re.compile(r"^(sub\s*-?\s*total|grand\s+total|total|totals|overhead(?!\s+(?!and\b|at\b|plus\b|with\b|w/|on\b|rate\b|percent|expense|totals?\b|profit|fee|costs?\b|mark|allowance|charge)[a-z])|o\s*&\s*p|profit|markup|retainage)\b", re.I)   # never "Overhead doors"


def _split_lines(text: str) -> list[tuple[int, str, list[str]]]:
    """The pasted rows that hold anything: (line number, how its cells were told apart: "tab", "space",
    "comma" or "one", for a line read as one description and its figure; cells)."""
    # Bounded before any pattern runs: 2,000 lines of 2,000 characters, 30 cells of 200.
    # A NUL byte (pasted from a binary file) would stop csv on older Pythons; it never means anything here.
    lines_in = [line[:2000].replace("\x00", "") for line in text.splitlines()[:2000]]
    rows: list[tuple[int, str, list[str]]] = []
    if any("\t" in line for line in lines_in):
        # Copied from Excel or Google Sheets.
        reader = csv.reader(lines_in, delimiter="\t")
        at = 0
        for row in reader:
            rows.append((at + 1, "tab", row))
            at = reader.line_num
    else:
        # A saved CSV file: some other line (a header, say) splits its cells with a comma and no space.
        # Then "Building 2,750" is two cells too, "Building 2" and 750, not a lump sum of 2,750.
        saved_csv = any(_saved_csv_row(line) for line in lines_in)
        for n, line in enumerate(lines_in, start=1):
            if re.search(r"\S {2,}\S", line.strip()):
                # Columns separated by runs of spaces (copied from a PDF); commas are thousands separators.
                rows.append((n, "space", re.split(r" {2,}", line.strip())))
            elif ((r := _at_rate(line) or _desc_qty_unit(line)) and "," in line
                  and "," not in (r["desc"] or "")):
                # "Floor tile 1,200 sf at $8.50/sf" or "Concrete 2,400 SF": the comma is a thousands
                # separator, not a column.
                rows.append((n, "one", [line.strip()]))
            elif not saved_csv and (d := _desc_amount(line)):
                # "Mobilization 12,500": the comma is a thousands separator, not a column.
                rows.append((n, "one", [d["desc"], d["amount"]]))
            else:
                # Typed when a cell starts with a space (", " between cells); a ", " inside a quoted
                # cell ("Doors, solid") doesn't count.
                rows.extend((n, "comma", _join_thousands(row, any(c[:1].isspace() for c in row[1:]))) for row in csv.reader([line]))
    out = [(n, how, [c.strip()[:200] for c in row[:MAX_CELLS]]) for n, how, row in rows]
    return [(n, how, row) for n, how, row in out if any(row)]


def _split_rows(text: str) -> list[list[str]]:
    return [row for _n, _how, row in _split_lines(text)]


def _saved_csv_row(line: str) -> bool:
    """A line with cells split by a comma and no space ("Description,Amount"), and none of the shapes
    where that comma is a thousands separator ("Mobilization 12,500", "Concrete 2,400 SF")."""
    line = line.strip()
    if "," not in line or re.search(r"\S {2,}\S", line) or _desc_amount(line):
        return False
    if (r := _at_rate(line) or _desc_qty_unit(line)) and "," not in (r["desc"] or ""):
        return False
    cells = next(csv.reader([line]), [])
    return len(cells) > 1 and not any(c[:1].isspace() for c in cells[1:])


def _join_thousands(row: list[str], spaced: bool) -> list[str]:
    """In a typed comma row, "$12,500.00" splits into "$12" and "500.00"; put it back together.
    Without a $ sign, "Demo, 3,500" is joined too when the row puts a space after its other commas
    (`spaced`): the comma with no space is then a thousands separator. A row with no ", " at all is
    a saved CSV file, where "Demo,3,500" means quantity 3 at $500, so it stays split. The joined part may
    run on into a unit and a rate ("Tile, 1,200 SF @ 8.50", "6 mo at 2,500/mo"). The number may also end
    a text cell ("6 mo at 2" then "500/mo"); a description that then ends in a plain amount
    ("Mobilization 12" then "500") gives the amount its own cell, so the row keeps its cell count."""
    groups = r"\$\d{1,3}(,\d{3})*" if not spaced else r"\$?\d{1,3}(,\d{3})*"
    out: list[str] = []
    for cell in row:
        m = out and re.match(r"^(?P<head>(?:.*\s)?)(?P<num>" + groups + r")$", out[-1])
        if m and re.match(r"^\d{3}(\.\d{1,2})?(?=$|\s+\D|\s*/)", cell):
            joined = out[-1] + "," + cell
            if (re.search(r"[A-Za-z]", m["head"]) and re.match(r"^\d{3}(\.\d{1,2})?$", cell)
                    and not (_at_rate(joined) or _desc_qty_unit(joined))):
                out[-1:] = [m["head"].rstrip(), m["num"] + "," + cell]
            else:
                out[-1] = joined
        else:
            out.append(cell)
    return out


def _counts_units(row: list[str], at: int, description_at: int) -> str:
    """The unit word next to the number at row[at] ("3 loads", "12 hrs", or "loads, 3" from a sheet with
    Unit before Qty), so it counts things rather than dollars; "" when there is none. The description
    cell is never the unit. A number with a $ sign is always money."""
    if "$" in row[at]:
        return ""
    for i in (at + 1, at - 1):
        if 0 <= i < len(row) and i != description_at and row[i].lower().rstrip(".") in UNIT_WORDS:
            return row[i]
    return ""


def _is_number(cell: str) -> bool:
    cell = cell.replace(" ", "")
    return 0 < len(cell) <= MAX_CELL and any(c.isdigit() for c in cell) and bool(NUMBER_RE.match(cell))


def parse_rows(text: str) -> dict[str, Any]:
    """Read schedule-of-values rows pasted from Excel, Google Sheets, a CSV or a PDF.

    With a heading row, columns are taken by name (sov_sheet.py, which reads a G703 or an Excel
    schedule: headings over two or three rows, letter rows, subtotals, a total to check against).
    Headings it can't be sure of give no lines and `ask`, never a guess. Without one: the first text
    cell is the description, a short text cell is the unit, and the numbers are
    quantity and rate (two numbers), quantity, rate and amount (three), or a
    lump-sum amount (one). One number next to a unit word ("3 loads", or
    "loads, 3" when Unit comes before Qty) is a quantity with no price: the line
    comes back with a blank rate and needs_price set, and a warning says to enter
    the rate. Under a header, a quantity with the rate and amount blank comes back
    the same way. Total and markup rows are skipped and reported.
    """
    import sov_sheet   # reads with this module's own numbers, so it is imported when it is needed
    headed = sov_sheet.read_headed(text or "")
    return headed if headed is not None else read_plain(_split_rows(text or ""))


# A word or a mark where a figure goes: a dash, or "NIC". It says there is none, which an empty cell doesn't.
NO_FIGURE_RE = re.compile(r"\$?\s*-+\s*\$?|n/?a|nil|none|included|incl\.?|n\.?i\.?c\.?", re.I)


def read_plain(rows: list[list[str]]) -> dict[str, Any]:
    """parse_rows for rows with no heading row: each row is read on its own."""
    lines_out: list[dict[str, str]] = []
    warnings: list[str] = []
    op_hint = ""
    summed = whole = 0   # the lines since the last total, and all of them, in cents
    import sov_sheet
    for n, row in enumerate(rows, start=1):
        # "1,200 lf" in one cell is a quantity and a unit; "Tile 1200 SF @ 8.50" is a description,
        # a quantity, a unit and a rate; "Haul 3 loads" a description, a quantity and a unit.
        # A description is split only when it is the only cell on the row: next to other cells,
        # "General conditions 16 wks" or "Ceiling grid 2 x 2" is a name, and its numbers stay in it.
        alone = sum(1 for c in row if c) == 1
        split_row: list[str] = []
        for c in row:
            m = QTY_UNIT_RE.match(c)
            r = None if m else _at_rate(c)
            if r and r["desc"] and not alone:
                r = None
            d = None if m or r or not alone else _desc_qty_unit(c)
            if m:
                split_row.extend([m.group(1), m.group(2)])
            elif r:
                split_row.extend(x for x in (r["desc"], r["qty"], r["unit"], r["rate"]) if x)
            elif d:
                split_row.extend([d["desc"], d["qty"], d["unit"]])
            else:
                split_row.append(c)
        row = split_row
        texts = [(i, c) for i, c in enumerate(row) if c and not _is_number(c)]
        at_numbers = [i for i, c in enumerate(row) if _is_number(c)]
        item = ""
        if row and ITEM_RE.match(row[0]) and len(texts) >= 1 and texts[0][0] > 0:
            item = row[0]
            at_numbers = [i for i in at_numbers if i > 0]
        shares = [row[i] for i in at_numbers if "%" in row[i]]   # a share of something, never a price or how many
        at_numbers = [i for i in at_numbers if "%" not in row[i]]
        numbers = [row[i] for i in at_numbers]
        description = texts[0][1] if texts else ""
        unit = next((c for _, c in texts[1:] if len(c) <= 8), "")
        qty = rate = amount = ""
        count_unit = _counts_units(row, at_numbers[0], texts[0][0] if texts else -1) if len(numbers) == 1 else ""
        if count_unit:
            # "Site cleanup, 3 loads": how many, not how much. No price is made up.
            qty, unit = numbers[0], count_unit
        elif len(numbers) == 1:
            amount = numbers[0]
        elif len(numbers) == 2:
            qty, rate = numbers
        elif len(numbers) >= 3:
            qty, rate, amount = numbers[0], numbers[1], numbers[2]
        if not description:
            if any(row):
                warnings.append(f"Row {n} skipped: no description.")
            continue
        if TOTAL_RE.match(description):
            pct = re.search(r"(?<![\d.,])(\d{1,3}(?:\.\d{1,2})?)\s*%", " ".join(row))
            if pct and re.match(r"^(overhead|o\s*&\s*p|profit|markup)", description, re.I):
                op_hint = pct.group(1)
                warnings.append(f"Row {n} ({description}) read as overhead and profit of {op_hint}%; check it below.")
            else:
                warnings.append(f"Row {n} ({description}) looks like a total or markup row and was skipped.")
                summed = 0
            continue
        if shares and not numbers:
            warnings.append(f"Row {n} ({description}) has only {', '.join(shares)} and no amount, so it was left out. If it is in the contract, add it with its price.")
            continue
        if shares:
            warnings.append(f"Row {n} ({description}): {', '.join(shares)} wasn't used. Check the line's figures.")
        says_total = bool(numbers and sov_sheet.TOTAL_WORD.search(description))   # "Division 1 Total": only its figure tells
        if says_total and whole:
            try:
                same = to_cents(numbers[-1], "amount") in (summed, whole)
            except SovError:
                same = False
            if same:
                warnings.append(f"Row {n} ({description}) looks like a total or markup row and was skipped.")
                summed = 0
                continue
        mark = next((c for c in row[at_numbers[-1] + 1:] if NO_FIGURE_RE.fullmatch(c)), "") if numbers else ""
        if mark and (len(numbers) == 2 or re.search(r"[A-Za-z]", mark)):   # "20 CY, 45, NIC": priced, and not in the contract
            warnings.append(f"Row {n} ({description}) says “{mark}” where its amount goes, so it was left out. If it is in the contract, add it with its price.")
            continue
        try:
            if qty and rate:
                q, r = to_milli(qty, "quantity"), to_cents(rate, "rate")
                if amount:
                    a = to_cents(amount, "amount")
                    if abs(extend(q, r) - a) > 100:
                        warnings.append(
                            f"Row {n} ({description}): quantity × rate is ${extend(q, r) / 100:,.2f}, "
                            f"but the row says ${a / 100:,.2f}. Kept quantity and rate; check it."
                        )
            elif qty and amount and to_milli(qty, "quantity") > 0 and (
                to_cents(amount, "amount") * 1000 % to_milli(qty, "quantity") == 0
            ):
                # Quantity and amount but no rate: the rate is amount / quantity when that is whole cents.
                q = to_milli(qty, "quantity")
                r = to_cents(amount, "amount") * 1000 // q
            elif amount or rate:
                q, r = 1000, to_cents(amount or rate, "amount")
                unit = unit or "LS"
                if qty:
                    warnings.append(f"Row {n} ({description}): amount doesn't divide evenly by the quantity, so it was read as a lump sum.")
            elif qty:
                # A quantity with no rate or amount, as "3 loads": the line comes in
                # with the rate blank and needs_price, never skipped and never priced.
                q, r = to_milli(qty, "quantity"), 0
                if q <= 0:
                    warnings.append(f"Row {n} ({description}) has a zero or negative number; skipped.")
                    continue
                warnings.append(f"Row {n} ({description}): {(fmt_qty(q) + ' ' + unit).strip()} has no price. Enter the unit rate before you save.")
                lines_out.append({
                    "item": item[:12],
                    "description": description[:200],
                    "unit": unit[:12],
                    "quantity": fmt_qty(q).replace(",", ""),
                    "rate": "",
                    "needs_price": True,
                })
                if len(lines_out) >= MAX_LINES:
                    warnings.append(f"Stopped at {MAX_LINES} lines.")
                    break
                continue
            else:
                warnings.append(f"Row {n} ({description}) has no numbers; skipped.")
                continue
        except SovError as exc:
            warnings.append(f"Row {n} ({description}): {exc}")
            continue
        if q <= 0 or r <= 0:
            warnings.append(f"Row {n} ({description}) has a zero or negative number; skipped.")
            continue
        if says_total:
            warnings.append(f"Row {n} ({description}) may be a total. If it is, take it out, or its rows count twice.")
            summed = whole = 0
        else:
            summed, whole = summed + extend(q, r), whole + extend(q, r)
        lines_out.append({
            "item": item[:12],
            "description": description[:200],
            "unit": unit[:12] or ("LS" if q == 1000 else "ea"),
            "quantity": fmt_qty(q).replace(",", ""),
            "rate": f"{r / 100:.2f}",
        })
        if len(lines_out) >= MAX_LINES:
            warnings.append(f"Stopped at {MAX_LINES} lines.")
            break
    return {"lines": lines_out, "warnings": warnings, "op_pct": op_hint, "header": False}
