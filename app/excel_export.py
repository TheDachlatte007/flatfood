"""Aggregated multi-month Excel (.xlsx) backup export with live OOXML formulas."""
from __future__ import annotations

import datetime as dt
import io
import sqlite3
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .services import current_month, month_summary

GERMAN_MONTHS_SHORT = {
    1: "Jan",
    2: "Feb",
    3: "Mär",
    4: "Apr",
    5: "Mai",
    6: "Jun",
    7: "Jul",
    8: "Aug",
    9: "Sep",
    10: "Okt",
    11: "Nov",
    12: "Dez",
}

GERMAN_MONTHS_LONG = {
    1: "Januar",
    2: "Februar",
    3: "März",
    4: "April",
    5: "Mai",
    6: "Juni",
    7: "Juli",
    8: "August",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Dezember",
}

EUR_FORMAT = '#,##0.00 "€"'
INT_FORMAT = "0"

FONT_TITLE = Font(name="Calibri", size=14, bold=True, color="0F172A")
FONT_SECTION = Font(name="Calibri", size=11, bold=True, color="1E293B")
FONT_HEADER = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
FONT_HEADER_DARK = Font(name="Calibri", size=10, bold=True, color="0F172A")
FONT_DATA = Font(name="Calibri", size=10, bold=False, color="0F172A")
FONT_BOLD = Font(name="Calibri", size=10, bold=True, color="0F172A")
FONT_MUTED = Font(name="Calibri", size=9, italic=True, color="475569")

FILL_HEADER = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
FILL_HEADER_VEGAN = PatternFill(start_color="166534", end_color="166534", fill_type="solid")
FILL_HEADER_TIERISCH = PatternFill(start_color="991B1B", end_color="991B1B", fill_type="solid")
FILL_HEADER_ZEITLOS = PatternFill(start_color="075985", end_color="075985", fill_type="solid")
FILL_TOTAL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
FILL_KPI = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

THIN_SIDE = Side(style="thin", color="CBD5E1")
MED_TOP = Side(style="thin", color="475569")
DOUBLE_BOTTOM = Side(style="double", color="0F172A")

BORDER_CELL = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
BORDER_TOTAL = Border(top=MED_TOP, bottom=DOUBLE_BOTTOM, left=THIN_SIDE, right=THIN_SIDE)


def month_tab_name(month_id: str) -> str:
    year, month = map(int, month_id.split("-"))
    return f"{GERMAN_MONTHS_SHORT[month]}{year % 100:02d}"


def month_short_label(month_id: str) -> str:
    year, month = map(int, month_id.split("-"))
    return f"{month:02d}/{year % 100:02d}"


def _collect_months(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT id FROM month "
        "UNION SELECT DISTINCT month_id AS id FROM receipt WHERE status='confirmed' "
        "UNION SELECT DISTINCT month_id AS id FROM presence"
    ).fetchall()
    months = sorted({r["id"] for r in rows if r["id"]}, reverse=True)
    return months or [current_month()]


def _collect_month_receipt_rows(conn: sqlite3.Connection, month_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            r.id AS receipt_id,
            r.date AS date,
            r.month_id AS month_id,
            r.store AS store,
            r.note AS note,
            COALESCE(p.name, '') AS buyer_name,
            COALESCE(i.split_mode, 'tmm') AS split_mode,
            IFNULL(SUM(CASE WHEN c.mode='shared' AND c.required_tag IS NULL THEN i.price_cents ELSE 0 END), 0) AS vegan_cents,
            IFNULL(SUM(CASE WHEN c.mode='shared' AND c.required_tag IS NOT NULL THEN i.price_cents ELSE 0 END), 0) AS non_vegan_cents
        FROM receipt r
        JOIN item i ON i.receipt_id = r.id
        JOIN category c ON c.id = i.category_id
        LEFT JOIN person p ON p.id = r.buyer_id
        WHERE r.month_id = ? AND r.status = 'confirmed' AND c.mode = 'shared'
        GROUP BY r.id, COALESCE(i.split_mode, 'tmm')
        HAVING vegan_cents != 0 OR non_vegan_cents != 0
        ORDER BY IFNULL(r.date, r.month_id), r.id, split_mode
        """,
        (month_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _style_cell(cell, *, font=FONT_DATA, fill=None, border=None, num_format=None, align=None):
    cell.font = font
    if fill is not None:
        cell.fill = fill
    if border is not None:
        cell.border = border
    if num_format is not None:
        cell.number_format = num_format
    if align is not None:
        cell.alignment = align


def _write_month_sheet(ws, conn: sqlite3.Connection, month_id: str) -> dict[str, Any]:
    summary = month_summary(conn, month_id)
    receipt_rows = _collect_month_receipt_rows(conn, month_id)
    persons = summary["persons"]
    payments = summary["payments"]
    pmap = {p["id"]: p["name"] for p in persons}

    year, month_num = map(int, month_id.split("-"))
    month_title = f"{GERMAN_MONTHS_LONG[month_num]} {year}"

    # Row layout calculations so every formula points to exact static ranges
    p_header_row = 5
    p1 = 6
    pn = p1 + max(len(persons), 1) - 1
    tot_row = pn + 1

    pay_title_row = tot_row + 2
    pay_header_row = pay_title_row + 1
    ps = pay_header_row + 1
    pay_row_count = max(len(payments), 0) + 5
    pe = ps + pay_row_count - 1

    rec_title_row = pe + 2
    rec_header_row = rec_title_row + 1
    rs = rec_header_row + 1
    rec_row_count = max(len(receipt_rows), 0) + 50
    re = rs + rec_row_count - 1

    # --- Header & KPI Block (Rows 1..3) ---
    ws["A1"] = f"Flatfood Abrechnung — {month_title} ({month_id})"
    ws["A1"].font = FONT_TITLE

    ws["A2"] = "Status"
    ws["B2"] = "Abgeschlossen" if summary["status"] == "closed" else "Offen"
    ws["D2"] = "€ / Tag (In-Town)"
    ws["E2"] = f"=IF(D{tot_row}>0,G{tot_row}/D{tot_row},0)"
    ws["G2"] = "€ / Tag (Vegan)"
    ws["H2"] = f"=IF(D{tot_row}>0,E{tot_row}/D{tot_row},0)"

    ws["A3"] = "Tage im Monat"
    ws["B3"] = int(summary["days_in_month"])
    ws["D3"] = "€ / Tag (Tierisch)"
    ws["E3"] = f'=IF(SUMIF(B{p1}:B{pn},"Ja",D{p1}:D{pn})>0,F{tot_row}/SUMIF(B{p1}:B{pn},"Ja",D{p1}:D{pn}),0)'

    for ref in ("A2", "A3", "D2", "D3", "G2"):
        _style_cell(ws[ref], font=FONT_HEADER_DARK, fill=FILL_KPI, border=BORDER_CELL)
    _style_cell(ws["B2"], font=FONT_BOLD, fill=FILL_KPI, border=BORDER_CELL, align=Alignment(horizontal="center"))
    _style_cell(ws["B3"], font=FONT_BOLD, fill=FILL_KPI, border=BORDER_CELL, num_format=INT_FORMAT, align=Alignment(horizontal="right"))
    for ref in ("E2", "E3", "H2"):
        _style_cell(ws[ref], font=FONT_BOLD, fill=FILL_KPI, border=BORDER_CELL, num_format=EUR_FORMAT, align=Alignment(horizontal="right"))

    # --- Settlement Table (Row 5..tot_row) ---
    settlement_headers = [
        ("Person", FILL_HEADER),
        ("Tierisch?", FILL_HEADER),
        ("Tage NA", FILL_HEADER),
        ("Tage da", FILL_HEADER),
        ("Ausgelegt Vegan", FILL_HEADER_VEGAN),
        ("Ausgelegt Tierisch", FILL_HEADER_TIERISCH),
        ("Ausgelegt In-Town", FILL_HEADER),
        ("Anteil Vegan", FILL_HEADER_VEGAN),
        ("Anteil Tierisch", FILL_HEADER_TIERISCH),
        ("Anteil In-Town", FILL_HEADER),
        ("Ausgelegt Zeitlos", FILL_HEADER_ZEITLOS),
        ("Zeitlos (+/-)", FILL_HEADER_ZEITLOS),
        ("Saldo (Vor Zahl.)", FILL_HEADER),
        ("Zahlungen (+/-)", FILL_HEADER),
        ("Rest-Saldo", FILL_HEADER),
    ]
    for col_idx, (label, fill) in enumerate(settlement_headers, start=1):
        c = ws.cell(row=p_header_row, column=col_idx, value=label)
        _style_cell(
            c,
            font=FONT_HEADER,
            fill=fill,
            border=BORDER_CELL,
            align=Alignment(horizontal="left" if col_idx == 1 else "center" if col_idx == 2 else "right", wrap_text=True),
        )

    tierisch_days_range = f'SUMIF($B${p1}:$B${pn},"Ja",$D${p1}:$D${pn})'
    all_persons_count = f"COUNTA($A${p1}:$A${pn})"
    tierisch_count = f'COUNTIF($B${p1}:$B${pn},"Ja")'

    if persons:
        for idx, p in enumerate(persons):
            r = p1 + idx
            is_tierisch = "Ja" if "tierisch" in (p.get("tags") or []) else "Nein"
            ws.cell(row=r, column=1, value=p["name"])
            ws.cell(row=r, column=2, value=is_tierisch)
            ws.cell(row=r, column=3, value=int(p.get("days_na", 0)))
            ws.cell(row=r, column=4, value=f"=MAX(0,$B$3-C{r})")
            ws.cell(row=r, column=5, value=f'=SUMIFS($D${rs}:$D${re},$B${rs}:$B${re},A{r},$C${rs}:$C${re},"In-Town")')
            ws.cell(row=r, column=6, value=f'=SUMIFS($E${rs}:$E${re},$B${rs}:$B${re},A{r},$C${rs}:$C${re},"In-Town")')
            ws.cell(row=r, column=7, value=f"=E{r}+F{r}")
            ws.cell(row=r, column=8, value=f"=IF($D${tot_row}>0,$E${tot_row}*(D{r}/$D${tot_row}),0)")
            ws.cell(row=r, column=9, value=f'=IF(AND(B{r}="Ja",{tierisch_days_range}>0),$F${tot_row}*(D{r}/{tierisch_days_range}),0)')
            ws.cell(row=r, column=10, value=f"=H{r}+I{r}")
            ws.cell(row=r, column=11, value=f'=SUMIFS($F${rs}:$F${re},$B${rs}:$B${re},A{r},$C${rs}:$C${re},"Zeitlos")')
            ws.cell(
                row=r,
                column=12,
                value=(
                    f"=K{r}-("
                    f'IF({all_persons_count}>0,SUMIFS($D${rs}:$D${re},$C${rs}:$C${re},"Zeitlos")/{all_persons_count},0)+'
                    f'IF(AND(B{r}="Ja",{tierisch_count}>0),SUMIFS($E${rs}:$E${re},$C${rs}:$C${re},"Zeitlos")/{tierisch_count},0)'
                    f")"
                ),
            )
            ws.cell(row=r, column=13, value=f"=G{r}-J{r}+L{r}")
            ws.cell(row=r, column=14, value=f"=SUMIF($B${ps}:$B${pe},A{r},$D${ps}:$D${pe})-SUMIF($C${ps}:$C${pe},A{r},$D${ps}:$D${pe})")
            ws.cell(row=r, column=15, value=f"=M{r}+N{r}")

            _style_cell(ws.cell(row=r, column=1), font=FONT_BOLD, border=BORDER_CELL)
            _style_cell(ws.cell(row=r, column=2), font=FONT_DATA, border=BORDER_CELL, align=Alignment(horizontal="center"))
            _style_cell(ws.cell(row=r, column=3), font=FONT_DATA, border=BORDER_CELL, num_format=INT_FORMAT, align=Alignment(horizontal="right"))
            _style_cell(ws.cell(row=r, column=4), font=FONT_BOLD, border=BORDER_CELL, num_format=INT_FORMAT, align=Alignment(horizontal="right"))
            for col_idx in range(5, 16):
                font = FONT_BOLD if col_idx in (7, 10, 13, 15) else FONT_DATA
                _style_cell(
                    ws.cell(row=r, column=col_idx),
                    font=font,
                    border=BORDER_CELL,
                    num_format=EUR_FORMAT,
                    align=Alignment(horizontal="right"),
                )
    else:
        _style_cell(ws.cell(row=p1, column=1, value=""), font=FONT_DATA, border=BORDER_CELL)
        _style_cell(ws.cell(row=p1, column=2, value="Nein"), font=FONT_DATA, border=BORDER_CELL, align=Alignment(horizontal="center"))
        for col_idx in range(3, 16):
            fmt = INT_FORMAT if col_idx in (3, 4) else EUR_FORMAT
            _style_cell(ws.cell(row=p1, column=col_idx, value=0), font=FONT_DATA, border=BORDER_CELL, num_format=fmt)

    # Kontrollsumme Row
    _style_cell(ws.cell(row=tot_row, column=1, value="Kontrollsumme"), font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL)
    _style_cell(ws.cell(row=tot_row, column=2, value=""), font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL)
    for col_idx in range(3, 16):
        col_letter = get_column_letter(col_idx)
        fmt = INT_FORMAT if col_idx in (3, 4) else EUR_FORMAT
        c = ws.cell(row=tot_row, column=col_idx, value=f"=SUM({col_letter}{p1}:{col_letter}{pn})")
        _style_cell(c, font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL, num_format=fmt, align=Alignment(horizontal="right"))

    # --- Payments Section ---
    ws.cell(row=pay_title_row, column=1, value="Verbuchte Ausgleichszahlungen").font = FONT_SECTION
    pay_headers = ["Datum", "Von", "An", "Betrag (€)", "Notiz"]
    for col_idx, label in enumerate(pay_headers, start=1):
        c = ws.cell(row=pay_header_row, column=col_idx, value=label)
        _style_cell(
            c,
            font=FONT_HEADER,
            fill=FILL_HEADER,
            border=BORDER_CELL,
            align=Alignment(horizontal="right" if col_idx == 4 else "left"),
        )

    for offset in range(pay_row_count):
        r = ps + offset
        if offset < len(payments):
            pay = payments[offset]
            ws.cell(row=r, column=1, value=pay.get("date") or month_short_label(month_id))
            ws.cell(row=r, column=2, value=pmap.get(pay["from_id"], f"#{pay['from_id']}"))
            ws.cell(row=r, column=3, value=pmap.get(pay["to_id"], f"#{pay['to_id']}"))
            ws.cell(row=r, column=4, value=round(pay["cents"] / 100.0, 2))
            ws.cell(row=r, column=5, value=pay.get("note") or "")
        for col_idx in range(1, 6):
            _style_cell(
                ws.cell(row=r, column=col_idx),
                font=FONT_DATA,
                border=BORDER_CELL,
                num_format=EUR_FORMAT if col_idx == 4 else None,
                align=Alignment(horizontal="right" if col_idx == 4 else "left"),
            )

    # --- Receipts Section ---
    ws.cell(row=rec_title_row, column=1, value="Belege / Kassenzettel (In-Town & Zeitlos — direkt erweiterbar)").font = FONT_SECTION
    rec_headers = [
        ("Datum / Monat", FILL_HEADER),
        ("Käufer", FILL_HEADER),
        ("Modus", FILL_HEADER),
        ("Vegangeld (€)", FILL_HEADER_VEGAN),
        ("Tierisch (€)", FILL_HEADER_TIERISCH),
        ("Gesamt (€)", FILL_HEADER),
        ("Laden / Bezeichnung", FILL_HEADER),
        ("Notiz", FILL_HEADER),
    ]
    for col_idx, (label, fill) in enumerate(rec_headers, start=1):
        c = ws.cell(row=rec_header_row, column=col_idx, value=label)
        _style_cell(
            c,
            font=FONT_HEADER,
            fill=fill,
            border=BORDER_CELL,
            align=Alignment(horizontal="right" if col_idx in (4, 5, 6) else "left"),
        )

    for offset in range(rec_row_count):
        r = rs + offset
        if offset < len(receipt_rows):
            rec = receipt_rows[offset]
            mode_label = "Zeitlos" if rec["split_mode"] == "equal" else "In-Town"
            ws.cell(row=r, column=1, value=rec.get("date") or month_short_label(month_id))
            ws.cell(row=r, column=2, value=rec.get("buyer_name") or "")
            ws.cell(row=r, column=3, value=mode_label)
            ws.cell(row=r, column=4, value=round(rec["vegan_cents"] / 100.0, 2))
            ws.cell(row=r, column=5, value=round(rec["non_vegan_cents"] / 100.0, 2))
            ws.cell(row=r, column=7, value=rec.get("store") or "")
            ws.cell(row=r, column=8, value=rec.get("note") or "")
        ws.cell(row=r, column=6, value=f'=IF(COUNTA(D{r}:E{r})>0,D{r}+E{r},"")')

        for col_idx in range(1, 9):
            _style_cell(
                ws.cell(row=r, column=col_idx),
                font=FONT_BOLD if col_idx == 6 else FONT_DATA,
                border=BORDER_CELL,
                num_format=EUR_FORMAT if col_idx in (4, 5, 6) else None,
                align=Alignment(horizontal="right" if col_idx in (4, 5, 6) else "left"),
            )

    col_widths = {
        1: 18, 2: 12, 3: 11, 4: 15, 5: 16, 6: 16, 7: 18, 8: 16,
        9: 16, 10: 16, 11: 17, 12: 15, 13: 17, 14: 16, 15: 15,
    }
    for col_idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws.freeze_panes = f"A{p1}"
    return {"month_id": month_id, "tab": ws.title, "tot_row": tot_row}


def build_aggregated_excel(conn: sqlite3.Connection) -> bytes:
    """Build one aggregated .xlsx workbook across all Flatfood months."""
    wb = Workbook()
    overview = wb.active
    overview.title = "Übersicht"

    months = _collect_months(conn)
    month_metas: list[dict[str, Any]] = []
    used_titles = {"Übersicht"}

    for mid in months:
        title = month_tab_name(mid)
        if title in used_titles:
            title = mid
        used_titles.add(title)
        ws = wb.create_sheet(title=title)
        month_metas.append(_write_month_sheet(ws, conn, mid))

    # Populate Übersicht sheet referencing every month tab via live Excel formulas
    overview["A1"] = "Flatfood — Aggregierte WG-Abrechnung (Alle Monate)"
    overview["A1"].font = FONT_TITLE
    overview["A2"] = f"Exportiert am {dt.datetime.now().strftime('%d.%m.%Y %H:%M')}"
    overview["A2"].font = FONT_MUTED

    headers = [
        ("Monat", FILL_HEADER),
        ("Tab", FILL_HEADER),
        ("Status", FILL_HEADER),
        ("Tage/Monat", FILL_HEADER),
        ("TmM", FILL_HEADER),
        ("Vegan (In-Town)", FILL_HEADER_VEGAN),
        ("Tierisch (In-Town)", FILL_HEADER_TIERISCH),
        ("In-Town Gesamt", FILL_HEADER),
        ("Zeitlos Gesamt", FILL_HEADER_ZEITLOS),
        ("Pool Gesamt", FILL_HEADER),
        ("€ / Tag (TmM)", FILL_HEADER),
        ("Kontrollsumme", FILL_HEADER),
    ]
    header_row = 4
    for col_idx, (label, fill) in enumerate(headers, start=1):
        c = overview.cell(row=header_row, column=col_idx, value=label)
        _style_cell(
            c,
            font=FONT_HEADER,
            fill=fill,
            border=BORDER_CELL,
            align=Alignment(horizontal="left" if col_idx <= 3 else "right"),
        )

    first_row = 5
    for idx, meta in enumerate(month_metas):
        r = first_row + idx
        tab = meta["tab"]
        tot = meta["tot_row"]
        overview.cell(row=r, column=1, value=meta["month_id"])
        overview.cell(row=r, column=2, value=tab)
        overview.cell(row=r, column=3, value=f"='{tab}'!B2")
        overview.cell(row=r, column=4, value=f"='{tab}'!B3")
        overview.cell(row=r, column=5, value=f"='{tab}'!D{tot}")
        overview.cell(row=r, column=6, value=f"='{tab}'!E{tot}")
        overview.cell(row=r, column=7, value=f"='{tab}'!F{tot}")
        overview.cell(row=r, column=8, value=f"='{tab}'!G{tot}")
        overview.cell(row=r, column=9, value=f"='{tab}'!K{tot}")
        overview.cell(row=r, column=10, value=f"=H{r}+I{r}")
        overview.cell(row=r, column=11, value=f"=IF(E{r}>0,H{r}/E{r},0)")
        overview.cell(row=r, column=12, value=f"='{tab}'!M{tot}")

        _style_cell(overview.cell(row=r, column=1), font=FONT_BOLD, border=BORDER_CELL)
        _style_cell(overview.cell(row=r, column=2), font=FONT_DATA, border=BORDER_CELL)
        _style_cell(overview.cell(row=r, column=3), font=FONT_DATA, border=BORDER_CELL, align=Alignment(horizontal="center"))
        _style_cell(overview.cell(row=r, column=4), font=FONT_DATA, border=BORDER_CELL, num_format=INT_FORMAT, align=Alignment(horizontal="right"))
        _style_cell(overview.cell(row=r, column=5), font=FONT_DATA, border=BORDER_CELL, num_format=INT_FORMAT, align=Alignment(horizontal="right"))
        for col_idx in range(6, 13):
            _style_cell(
                overview.cell(row=r, column=col_idx),
                font=FONT_BOLD if col_idx == 10 else FONT_DATA,
                border=BORDER_CELL,
                num_format=EUR_FORMAT,
                align=Alignment(horizontal="right"),
            )

    last_row = first_row + len(month_metas) - 1
    total_row = last_row + 1
    _style_cell(overview.cell(row=total_row, column=1, value="GESAMT"), font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL)
    for col_idx in range(2, 5):
        _style_cell(overview.cell(row=total_row, column=col_idx, value=""), font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL)

    for col_idx in (5, 6, 7, 8, 9, 10, 12):
        col_letter = get_column_letter(col_idx)
        c = overview.cell(row=total_row, column=col_idx, value=f"=SUM({col_letter}{first_row}:{col_letter}{last_row})")
        _style_cell(
            c,
            font=FONT_BOLD,
            fill=FILL_TOTAL,
            border=BORDER_TOTAL,
            num_format=INT_FORMAT if col_idx == 5 else EUR_FORMAT,
            align=Alignment(horizontal="right"),
        )
    c_avg = overview.cell(row=total_row, column=11, value=f"=IF(E{total_row}>0,H{total_row}/E{total_row},0)")
    _style_cell(c_avg, font=FONT_BOLD, fill=FILL_TOTAL, border=BORDER_TOTAL, num_format=EUR_FORMAT, align=Alignment(horizontal="right"))

    overview_widths = {
        1: 12, 2: 10, 3: 15, 4: 13, 5: 10, 6: 18,
        7: 18, 8: 16, 9: 16, 10: 16, 11: 15, 12: 15,
    }
    for col_idx, width in overview_widths.items():
        overview.column_dimensions[get_column_letter(col_idx)].width = width
    overview.freeze_panes = "A5"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
