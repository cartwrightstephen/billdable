"""The pay app as a PDF: an application-for-payment summary and a continuation sheet.

The layout follows the familiar G702/G703 pattern (summary lines 1-9, then a
line-by-line sheet), but it is Duracash's own document, not an AIA form, and
it says so on every page. Lien waiver forms are set by state law: the contractor
supplies their own, or prints a state's form filled in by waiver_form.py.

Written with the standard library only: a small PDF writer using the built-in
Helvetica and Courier fonts (no embedding), portrait US Letter (Nov 26 walkthrough: "it should be
vertical"). The continuation sheet fits the 540 pt between the margins in 7 pt Courier, its
descriptions wrapped onto as many lines as they need.
"""

from __future__ import annotations

import re
import textwrap
from datetime import date, datetime, timezone
from typing import Any

import sov

PAGE_W, PAGE_H = 612, 792
MARGIN = 36
SHEET_SIZE = 7      # the continuation sheet's Courier size
SHEET_LEAD = 9      # the gap between a wrapped description's lines
LIVE = sov.LIVE_STATUSES



def _long_day(iso: Any) -> str:
    """"January 25, 2027" (as domain._long_day; this module can't import domain)."""
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or "")
    return f"{d.strftime('%B')} {d.day}, {d.year}"

def _money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def _pdf_text(text: str) -> bytes:
    raw = str(text).encode("cp1252", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b" ").replace(b"\n", b" ")


def _fit(text: str, width: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 1] + "\u2026"


class _Page:
    def __init__(self) -> None:
        self.ops: list[bytes] = []

    def text(self, x: float, y: float, s: str, font: str = "F1", size: float = 10) -> None:
        self.ops.append(b"BT /%s %g Tf %g %g Td (%s) Tj ET" % (font.encode(), size, x, y, _pdf_text(s)))

    def right(self, x_right: float, y: float, s: str, size: float = 10) -> None:
        # Courier is 0.6 em per character, so right-aligning is exact.
        self.text(x_right - len(s) * 0.6 * size, y, s, "F3", size)

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.5) -> None:
        self.ops.append(b"%g w %g %g m %g %g l S" % (width, x1, y1, x2, y2))

    def stream(self) -> bytes:
        return b"\n".join(self.ops)


def _build(pages: list[_Page]) -> bytes:
    objects: list[bytes] = []
    fonts = [b"Helvetica", b"Helvetica-Bold", b"Courier"]
    font_ids = []
    for name in fonts:
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /" + name + b" /Encoding /WinAnsiEncoding >>")
        font_ids.append(len(objects))
    page_ids = []
    content_objects = []
    for page in pages:
        data = page.stream()
        content_objects.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
    # Layout: fonts, contents, pages (kids), pages tree, catalog.
    first_content = len(objects) + 1
    objects.extend(content_objects)
    first_page = len(objects) + 1
    pages_id = first_page + len(pages)
    resources = b"<< /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R >> >>" % tuple(font_ids)
    for n in range(len(pages)):
        objects.append(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Resources %s /Contents %d 0 R >>"
            % (pages_id, PAGE_W, PAGE_H, resources, first_content + n)
        )
        page_ids.append(first_page + n)
    objects.append(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % i for i in page_ids), len(pages)))
    objects.append(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    catalog_id = len(objects)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog_id, xref)
    return bytes(out)


def contract_terms(job: dict[str, Any], at: str | None = None) -> dict[str, Any]:
    """The contract a pay app is figured against: lines 1 and 2, the change orders still unsigned,
    retainage released and the overhead-and-profit row. Kept on a pay app when it is sent
    (invoice["contract_at_send"]), so a change order approved or retainage released later goes
    on the next pay app and never changes one already sent. `at` (a sent_at) works it out from
    the dates for a pay app sent before that was kept; without it, as things stand now."""
    def by_then(when: Any) -> bool:
        return at is None or not when or str(when) <= at

    approved, pending, signed = 0, [], []
    for co in job.get("change_orders", []):
        status = co.get("status")
        if status == "approved" and by_then(co.get("approved_at")):
            approved += co["amount_cents"]
            signed.append({"id": co["id"], "amount_cents": co["amount_cents"]})
        elif status in {"pending", "approved"} or (status == "withdrawn" and not by_then(co.get("withdrawn_at"))):
            pending.append({"id": co["id"], "number": co.get("number", ""), "amount_cents": co["amount_cents"]})
    payments = job.get("retainage_payments") or []
    released = (sum(int(p.get("amount_cents") or 0) for p in payments if by_then(p.get("at")))
                if at is not None and payments else int(job.get("retainage_released_cents") or 0))
    bp = sov.op_bp(job)
    return {
        "original_cents": job["contract_cents"],
        "approved_co_cents": approved,
        "approved_cos": signed,   # each one in line 2, for a form that lists additions and deductions (gcforms)
        "pending_cos": pending,
        "released_cents": released,
        "op_bp": bp,
        "op_scheduled_cents": sov.markup(sum(l["scheduled_cents"] for l in sov.lines(job) if not l.get("co_id")), bp) if bp else 0,
    }


def terms_for(job: dict[str, Any], invoice: dict[str, Any]) -> dict[str, Any]:
    """As it was sent; a deleted draft, as things stood when it was deleted; an open draft, as
    things stand now."""
    at = invoice.get("sent_at") or (invoice.get("voided_at") if invoice.get("status") == "void" else None)
    return invoice.get("contract_at_send") or contract_terms(job, at)


def summary(job: dict[str, Any], invoice: dict[str, Any]) -> dict[str, int]:
    """Lines 1-9 of the application, from the pay apps up to and including this one, in the order
    they were made. A voided pay app keeps its own position, so its figures read as they were.
    The contract is the one it was sent against (terms_for)."""
    order = job.get("invoices", [])
    position = next((i for i, inv in enumerate(order) if inv is invoice or inv.get("id") == invoice.get("id")), len(order))
    up_to = [inv for inv in order[:position] if inv.get("status") in LIVE] + [invoice]
    earlier = up_to[:-1]
    terms = terms_for(job, invoice)
    original = terms["original_cents"]
    net_co = terms["approved_co_cents"]
    # Change orders billed while still unsigned are in the work completed, so they are shown in the
    # contract sum too, as their own line, rather than leaving the balance short.
    pending_ids = {co["id"] for co in terms["pending_cos"]}
    unsigned = {}
    for inv in up_to:
        for line in inv.get("lines", []):
            if line.get("co_id") in pending_ids:
                unsigned[line["co_id"]] = line["amount_cents"]
    unsigned_total = sum(unsigned.values())
    gross = lambda inv: inv.get("gross_cents", inv["amount_cents"] + inv.get("retainage_cents", 0))
    # Older records hold retainage on the job rather than on each pay app.
    legacy = int(job.get("retainage_held_cents") or 0)
    completed = sum(gross(inv) for inv in up_to) + legacy
    retained = sum(inv.get("retainage_cents", 0) for inv in up_to) + legacy
    earned = completed - retained
    previous = sum(inv["amount_cents"] for inv in earlier)
    contract_to_date = original + net_co + unsigned_total
    # G702 lines 5a and 5b: of the retainage held to date, what is on materials stored (column F
    # of this pay app's sheet, at each line's percent), and the rest, on work completed.
    own_pct = int(invoice.get("retainage_pct", job.get("retainage_pct")) or 0)
    stored = stored_ret = 0
    for e in invoice.get("sov_sheet") or []:
        cents = int(e.get("stored_cents") or 0)
        if cents > 0:
            stored += cents
            stored_ret += sov.retainage_on(cents, int(e.get("retainage_pct", own_pct) or 0))
    stored_ret = max(0, min(stored_ret, retained))
    return {
        "original": original,
        "net_co": net_co,
        "unsigned_co": unsigned_total,
        "contract_to_date": contract_to_date,
        "completed": completed,
        "retainage": retained,
        "retainage_work": retained - stored_ret,
        "retainage_stored": stored_ret,
        "stored": stored,
        "released": terms["released_cents"],
        "earned": earned,
        "previous": previous,
        "due": invoice["amount_cents"],
        "balance": contract_to_date - earned,
    }


def sheet_rows(job: dict[str, Any], invoice: dict[str, Any]) -> list[dict[str, Any]]:
    """The continuation sheet's rows, the one source of a pay app's figures by line: this PDF, the
    client's own forms (gcforms.py), the client's page and the figures to type into a portal
    (domain/another_way.py) all read them. Each schedule line; then overhead and profit as of this pay
    app, so the totals match line 4; then change orders billed while unsigned, which have no line on
    this sheet and which line 4 counts (one still unsigned as of this pay app says so). Without a
    schedule, the pay app's own lines, with only what they bill."""
    sheet = invoice.get("sov_sheet") or invoice.get("sov_lines") or []
    pct_ret = int(invoice.get("retainage_pct", job.get("retainage_pct")) or 0)   # as held on this pay app (R4-07)
    if not sheet:
        return [{"item": "", "description": line.get("label", ""), "scheduled": None, "previous": None,
                 "this_period": line.get("amount_cents", 0), "stored": None, "qty": "", "to_date": None, "pct": None,
                 "balance": None, "retainage": None} for line in invoice.get("lines", [])]
    rows = [{"item": str(e.get("item", "")), "description": e.get("description", ""), "qty": sov.qty_to_date(e), **sov.sheet_columns(e, pct_ret)}
            for e in sheet]

    def added(description: str, sched: int, prev: int, this: int) -> None:
        to = prev + this
        rows.append({"item": "", "description": description, "scheduled": sched, "previous": prev, "this_period": this, "stored": 0, "qty": "",
                     "to_date": to, "pct": (100 * to) // sched if sched else 0, "balance": sched - to, "retainage": sov.retainage_on(to, pct_ret)})
    terms = terms_for(job, invoice)
    if terms["op_bp"]:
        live = [inv for inv in job.get("invoices", []) if inv.get("status") in LIVE]
        earlier = live[: live.index(invoice)] if invoice in live else live
        added(f"Overhead and profit {terms['op_bp'] / 100:g}%", terms["op_scheduled_cents"], sum(inv.get("op_cents", 0) for inv in earlier), invoice.get("op_cents", 0))
    unsigned = {co["id"] for co in terms["pending_cos"]}
    for row in sov.co_rows(job, invoice):
        added(f"CO {row['number']}" + (" (unsigned)" if row["co_id"] in unsigned else ""), row["scheduled_cents"], row["previous_cents"], row["this_cents"])
    return rows


def render(company: dict[str, Any] | str, job: dict[str, Any], payer: dict[str, Any], invoice: dict[str, Any],
           approvals: list[dict[str, Any]] | None = None, anchors: bool = False, notice: str = "") -> bytes:
    """`company` is the company record (name, address, phone, license) or, for older callers, its name.
    `approvals`: the signatures for the Approved by block (domain.signed_approvals); for_invoice
    passes them. `anchors`: the copy signed in DocuSign, with white anchor words on the contractor's
    signature and date lines (docusign.py puts its tabs there). `notice`: the interest notice this
    pay app carries (prompt_pay.notice_text), above the signature."""
    company = {"name": company} if isinstance(company, str) else (company or {})
    company_name = company.get("name", "")
    figures = summary(job, invoice)
    status = invoice.get("status", "")
    mark = {"void": "VOID", "draft": "DRAFT - not submitted", "awaiting_approval": "DRAFT - awaiting approval"}.get(status, "")
    if status != "void" and mark and invoice.get("pencil_status") == "sent":
        mark = "PENCIL COPY - for review, not for payment"
    # The sender's own day (sent_day); a pay app sent before that was kept prints the day of its UTC time.
    from domain import sent_day   # here: domain imports this module
    date = str(sent_day(invoice) or invoice.get("created_at") or "")[:10]
    pages: list[_Page] = []

    def footer(page: _Page, n: int, total: int) -> None:
        page.line(MARGIN, 40, PAGE_W - MARGIN, 40)
        page.text(MARGIN, 28, "Prepared with Duracash from the contractor's records. This is not an AIA document.", "F1", 7.5)
        page.right(PAGE_W - MARGIN, 28, f"Page {n} of {total}", 7.5)

    # Page 1: the application summary.
    p = _Page()
    y = PAGE_H - MARGIN - 14
    p.text(MARGIN, y, "APPLICATION FOR PAYMENT", "F2", 16)
    p.right(PAGE_W - MARGIN, y, f"Application {invoice['number']}", 11)
    y -= 16
    if mark:
        p.text(MARGIN, y, mark, "F2", 11)
    p.right(PAGE_W - MARGIN, y, f"Date {date}", 10)
    # The period it covers, when payment is due and whether it is the last one (R4-04).
    if invoice.get("final") and status != "void":
        p.text(MARGIN, y - 14, "FINAL APPLICATION", "F2", 11)
    if invoice.get("period_to"):
        y -= 14
        p.right(PAGE_W - MARGIN, y, f"Period to {invoice['period_to']}", 10)
    if invoice.get("due_on"):
        y -= 14
        p.right(PAGE_W - MARGIN, y, f"Payment due {_long_day(invoice['due_on'])}", 10)
    elif invoice.get("final") and status != "void" and not invoice.get("period_to"):
        y -= 14
    y -= 20
    blocks = [
        ("TO", [payer.get("name", ""), payer.get("approver", ""), payer.get("ap_email", "")]),
        ("FROM", [company_name, company.get("address", ""),
                  " · ".join(x for x in [company.get("phone", ""), f"Lic. {company['license']}" if company.get("license") else ""] if x)
                  or (f"{'Submitted' if invoice.get('submitted') else 'Sent'} by {invoice['approved_by']}" if invoice.get("approved_by") else "")]),
        ("PROJECT", [job.get("name", ""), job.get("address", ""), f"Contract {job['contract_number']}" if job.get("contract_number") else ""]),
    ]
    col = (PAGE_W - 2 * MARGIN) / 3
    for i, (label, lines) in enumerate(blocks):
        x = MARGIN + i * col
        p.text(x, y, label, "F2", 8)
        for k, line in enumerate([l for l in lines if l][:3]):
            p.text(x, y - 12 * (k + 1), _fit(line, 34), "F1", 9)
    y -= 70
    p.line(MARGIN, y, PAGE_W - MARGIN, y, 1)
    y -= 22
    rows = [
        ("1. Original contract sum", figures["original"]),
        ("2. Net change by approved change orders", figures["net_co"]),
    ]
    if figures["unsigned_co"]:
        rows.append(("2a. Change orders billed here, not yet signed", figures["unsigned_co"]))
    rows += [
        ("3. Contract sum to date (1 + 2" + (" + 2a)" if figures["unsigned_co"] else ")"), figures["contract_to_date"]),
        ("4. Total completed to date", figures["completed"]),
        ("5. Retainage held to date", figures["retainage"]),
    ]
    if figures["retainage"]:
        rows += [
            ("    a. On completed work", figures["retainage_work"]),
            ("    b. On stored materials" + (f" ({_money(figures['stored'])} stored)" if figures["stored"] else ""), figures["retainage_stored"]),
        ]
    rows += [
        ("6. Total earned less retainage (4 - 5)", figures["earned"]),
        ("7. Less previous pay apps", figures["previous"]),
        ("8. CURRENT PAYMENT DUE (6 - 7)", figures["due"]),
        ("9. Balance to finish, including retainage (3 - 6)", figures["balance"]),
    ]
    for label, value in rows:
        bold = label.startswith("8.")
        p.text(MARGIN + 20, y, label, "F2" if bold else "F1", 11 if bold else 10.5)
        p.right(MARGIN + 520, y, _money(value), 11 if bold else 10.5)
        y -= 20 if not label.startswith(("3.", "6.")) else 26
    y -= 6
    pct = invoice.get("retainage_cents", 0)
    if invoice.get("retainage_release"):
        p.text(MARGIN + 20, y, f"This pay app bills no new work: it releases {_money(invoice['amount_cents'])} of the retainage held.", "F1", 9)
    else:
        p.text(MARGIN + 20, y, f"This pay app: {_money(invoice.get('gross_cents', invoice['amount_cents']))} of work"
               + (f", less {_money(pct)} retainage" if pct else "") + f" = {_money(invoice['amount_cents'])}.", "F1", 9)
    if figures["released"]:
        y -= 14
        p.text(MARGIN + 20, y, f"Retainage released to date, recorded separately: {_money(figures['released'])}.", "F1", 9)
    if notice:
        y -= 8
        for line in textwrap.wrap(notice, 112):
            y -= 11
            p.text(MARGIN + 20, y, line, "F1", 8.5)
    y -= 30
    p.text(MARGIN + 20, y, "Contractor signature: ____________________________________     Date: ______________", "F1", 10)
    if anchors:
        # White, so the printed page looks the same; on the first underline and after "Date:".
        p.ops.append(b"q 1 1 1 rg BT /F1 10 Tf %g %g Td (/ds_sign1/) Tj ET Q" % (MARGIN + 140, y))
        p.ops.append(b"q 1 1 1 rg BT /F1 10 Tf %g %g Td (/ds_date1/) Tj ET Q" % (MARGIN + 360, y))
    # "Approval ... involve[s] application of a signature to a document" (Stephen, 18 Nov): each
    # approver's typed signature, title and date, as kept with the pay app when it went.
    if approvals:
        y -= 30
        p.text(MARGIN + 20, y, "APPROVED BY", "F2", 9)
        for n, sig in enumerate(approvals):
            if y < 70:
                p.text(MARGIN + 20, y - 14, f"and {len(approvals) - n} more, kept with the contractor's records.", "F1", 9)
                break
            y -= 16
            who = ", ".join(x for x in [sig.get("name", ""), sig.get("title", "")] if x)
            p.text(MARGIN + 20, y, _fit(f"/s/ {sig.get('signed_name') or sig.get('name', '')}", 34), "F2", 10)
            p.text(MARGIN + 220, y, _fit(who, 36), "F1", 9.5)
            p.right(MARGIN + 520, y, f"Date {str(sig.get('approved_on') or sig.get('approved_at') or '')[:10]}", 9.5)
    pages.append(p)

    # Continuation sheet: every schedule line, or the pay app's lines when the job has no schedule.
    sheet = invoice.get("sov_sheet") or invoice.get("sov_lines") or []
    header_y = PAGE_H - MARGIN - 14

    def new_sheet_page(title: str) -> tuple[_Page, float]:
        page = _Page()
        page.text(MARGIN, header_y, title, "F2", 13)
        page.right(PAGE_W - MARGIN, header_y, f"{invoice['number']} - {_fit(job.get('name', ''), 30)}", 9)
        return page, header_y - 28

    def notes_on(page: _Page, y: float) -> tuple[_Page, float]:
        """What the contractor wrote with the progress, under the lines (R4-12)."""
        notes = str(invoice.get("progress_notes") or "").strip()
        if not notes:
            return page, y
        wrapped = [w for para in notes.splitlines() for w in (textwrap.wrap(para, 100) or [""])]
        y -= 10
        if y < 90:
            pages.append(page)
            page, y = new_sheet_page("NOTES")
        else:
            page.text(MARGIN, y, "Notes", "F2", 10)
            y -= 15
        for line in wrapped:
            if y < 60:
                pages.append(page)
                page, y = new_sheet_page("NOTES (continued)")
            page.text(MARGIN, y, line, "F1", 9.5)
            y -= 13
        return page, y

    if sheet:
        # G703 columns: C scheduled, D previous work, E work this period, F materials stored,
        # the quantity completed to date (Stephen's Oct 29 review, M2), G completed and stored to
        # date, G/C, H balance, I retainage at the job's percent. 127 Courier characters at 7 pt
        # fit the 540 pt between a portrait page's margins; a description longer than its column
        # goes on to the lines below, so nothing is cut short. Figures of $10 million and more
        # (a totals row, most often) widen the money columns and the type gets smaller to fit, so
        # the columns stay under their headings and inside the margin.
        # The item column is as wide as the longest item code, "31 00 00" or up to 12 characters.
        widths = [5, 15, 12, 12, 12, 11, 11, 12, 4, 12, 11]
        heads = ["Item", "Description", "Scheduled", "Previous", "This period", "Stored", "Qty to date", "To date", "%", "Balance", "Retainage"]
        pct_ret = int(invoice.get("retainage_pct", job.get("retainage_pct")) or 0)   # as held on this pay app (R4-07)
        rows_in = [(int(e.get("scheduled_cents") or 0), int(e.get("to_date_cents") or 0)) for e in sheet]
        rows_in += [(r["scheduled_cents"], r["to_date_cents"]) for r in sov.co_rows(job, invoice)]
        # No figure on the sheet is larger: the scheduled or to-date column's total, with overhead and profit.
        largest = max(sum(abs(a) for a, _b in rows_in), sum(abs(b) for _a, b in rows_in)) + terms_for(job, invoice)["op_scheduled_cents"]
        need = len(f"{'-' if any(a < 0 or b < 0 for a, b in rows_in) else ''}{largest / 100:,.2f}")
        widths = [max(w, need) if i in (2, 3, 4, 5, 7, 9, 10) else w for i, w in enumerate(widths)]
        lines_in = sheet_rows(job, invoice)
        widths[0] = min(12, max([widths[0], *(len(" ".join(str(r["item"]).split())) for r in lines_in)]))
        size = min(SHEET_SIZE, (PAGE_W - 2 * MARGIN) / ((sum(widths) + len(widths) - 1) * 0.6))

        def row_text(cells: list[str]) -> str:
            out = []
            for i, (cell, w) in enumerate(zip(cells, widths)):
                out.append(cell.ljust(w) if i < 2 else cell.rjust(w))
            return " ".join(out).rstrip()

        def wrapped(text: str) -> list[str]:
            return textwrap.wrap(" ".join(str(text).split()), widths[1], break_long_words=True) or [""]

        page, y = new_sheet_page("CONTINUATION SHEET")
        page.text(MARGIN, y, row_text(heads), "F3", size)
        page.line(MARGIN, y - 4, PAGE_W - MARGIN, y - 4)
        y -= 14

        def put(cells: list[str], description: str) -> None:
            """One row of the sheet: the figures beside the description's first line, the rest of
            the description under it. A row never splits across pages."""
            nonlocal page, y
            desc = wrapped(description)
            if y - SHEET_LEAD * (len(desc) - 1) < 70:
                pages.append(page)
                page, y = new_sheet_page("CONTINUATION SHEET (continued)")
                page.text(MARGIN, y, row_text(heads), "F3", size)
                page.line(MARGIN, y - 4, PAGE_W - MARGIN, y - 4)
                y -= 14
            page.text(MARGIN, y, row_text([cells[0], desc[0], *cells[1:]]), "F3", size)
            for more in desc[1:]:
                y -= SHEET_LEAD
                page.text(MARGIN, y, row_text(["", more]), "F3", size)
            y -= 12

        totals = [0, 0, 0, 0, 0, 0]  # scheduled, previous, this period, stored, to date, retainage
        for r in lines_in:
            put([_fit(r["item"], widths[0]),
                 *(f"{r[k] / 100:,.2f}" for k in ("scheduled", "previous", "this_period", "stored")),
                 _fit(r["qty"], widths[6]), f"{r['to_date'] / 100:,.2f}",
                 f"{r['pct']}%", f"{r['balance'] / 100:,.2f}", f"{r['retainage'] / 100:,.2f}"], r["description"])
            for i, k in enumerate(("scheduled", "previous", "this_period", "stored", "to_date", "retainage")):
                totals[i] += r[k]
        page.line(MARGIN, y + 8, PAGE_W - MARGIN, y + 8)
        page.text(MARGIN, y - 4, row_text(["", "Totals", *(f"{t / 100:,.2f}" for t in totals[:4]), "", f"{totals[4] / 100:,.2f}", "",
                                           f"{(totals[0] - totals[4]) / 100:,.2f}", f"{totals[5] / 100:,.2f}"]), "F3", size)
        if any("retainage_pct" in e for e in sheet):
            page.text(MARGIN, y - 18, "Retainage column: each line's percent of its total to date, for reference.", "F1", 8)
            page.text(MARGIN, y - 28, "Line 5 on page 1 is the retainage actually held to date.", "F1", 8)
        elif pct_ret:
            page.text(MARGIN, y - 18, f"Retainage column: {pct_ret}% of the total to date on each line, for reference.", "F1", 8)
            page.text(MARGIN, y - 28, "Line 5 on page 1 is the retainage actually held to date.", "F1", 8)
        page, y = notes_on(page, y - 30)
        pages.append(page)
    else:
        page, y = new_sheet_page("PAY APP LINES")
        for line in invoice.get("lines", []):
            if y < 70:
                pages.append(page)
                page, y = new_sheet_page("PAY APP LINES (continued)")
            page.text(MARGIN, y, _fit(line["label"], 80), "F1", 10)
            page.right(PAGE_W - MARGIN, y, _money(line["amount_cents"]), 10)
            y -= 16
        page.line(MARGIN, y + 8, PAGE_W - MARGIN, y + 8)
        page.text(MARGIN, y - 6, "Amount due this pay app", "F2", 10)
        page.right(PAGE_W - MARGIN, y - 6, _money(invoice["amount_cents"]), 10)
        page, y = notes_on(page, y - 24)
        pages.append(page)

    packet = [item for item in invoice.get("packet") or [] if item.get("required")]
    if packet:
        # Paperwork checklist on its own page so it never collides with the sheet.
        page, y = new_sheet_page("SUPPORTING DOCUMENTS")
        for item in packet:
            mark = "Not attached: " if item.get("override") else "[x] " if item.get("present") and not sov.name_only_open(job, invoice, item) else "[  ] "
            page.text(MARGIN, y, mark + _fit(item["label"], 90), "F1", 10)
            y -= 15
            if y < 60:
                break
        pages.append(page)

    for n, page in enumerate(pages, start=1):
        footer(page, n, len(pages))
    return _build(pages)


def for_invoice(state: dict[str, Any], job_id: str, invoice_id: str, anchors: bool = False) -> tuple:
    """(PDF bytes, file name) of one pay app in a company's state, or (None, None) when it is gone.
    anchors: the copy for DocuSign (render)."""
    job = next((j for j in state.get("jobs", []) if j["id"] == job_id), None)
    invoice = next((i for i in (job or {}).get("invoices", []) if i["id"] == invoice_id), None)
    if not invoice:
        return None, None
    payer = next((p for p in state.get("payers", []) if p["id"] == job["payer_id"]), {})
    name = re.sub(r"[^A-Za-z0-9._-]", "-", invoice["number"]) + ".pdf"
    import domain   # here: domain imports this module
    import prompt_pay
    return render(state.get("company", {}), job, payer, invoice, domain.signed_approvals(state, job, invoice), anchors=anchors,
                  notice=prompt_pay.notice_text(state, job, invoice)), name
