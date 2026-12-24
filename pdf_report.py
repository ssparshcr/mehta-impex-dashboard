from __future__ import annotations

import datetime
import html
import io
import math
import os
import sys
from pathlib import Path

PYTHON_PACKAGES = "/Users/sparshmehta/.gemini/antigravity/scratch/python_packages"
if os.path.isdir(PYTHON_PACKAGES) and PYTHON_PACKAGES not in sys.path:
    sys.path.insert(0, PYTHON_PACKAGES)

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_order_pdf(analysis: dict) -> bytes:
    """
    Generate a concise 1-to-2 page Purchase Order & Priority Refill PDF:
      - Section 1: Critical (<15D), Out of Stock, and Reorder (<45D) items urgently needed.
      - Section 2: Watchlist (45-65D) & Top Fast-Moving Class-A items to top up a purchase order.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Mehta Impex Purchase Order & Refill Report ({analysis.get('stock_as_of', '')})",
    )

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TitleMI", parent=styles["Heading1"], fontSize=15, leading=18, textColor=colors.HexColor("#0f172a"), spaceAfter=2)
    sub_st = ParagraphStyle("SubMI", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#475569"), spaceAfter=8)
    sec_st = ParagraphStyle("SecMI", parent=styles["Heading2"], fontSize=11, leading=14, textColor=colors.HexColor("#1e293b"), spaceBefore=8, spaceAfter=4)
    cell_st = ParagraphStyle("CellMI", parent=styles["Normal"], fontSize=7.8, leading=9.5, textColor=colors.HexColor("#0f172a"))
    cell_bold = ParagraphStyle("CellBoldMI", parent=cell_st, fontName="Helvetica-Bold")
    hdr_st = ParagraphStyle("HdrMI", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white)

    items = analysis.get("items", [])
    k = analysis.get("kpis", {})
    stock_as_of = analysis.get("stock_as_of") or "Latest"
    periods = analysis.get("periods", [])
    outward_till = analysis.get("outward_updated_till") or (periods[-1]["label"] if periods else "Latest")
    now_str = datetime.datetime.now().strftime("%d-%b-%Y %H:%M")

    story = []
    story.append(Paragraph("MEHTA IMPEX — PURCHASE ORDER &amp; REFILL REPORT", title_st))
    story.append(
        Paragraph(
            f"Current Stock: <b>{stock_as_of}</b> &nbsp;|&nbsp; "
            f"Inward / Outward updated till: <b>{outward_till}</b> ({len(periods)} periods, {analysis.get('total_equiv_months', 0)} equiv. mo) &nbsp;|&nbsp; "
            f"Mode: <b>{analysis.get('mode', 'smart').upper()}</b> &nbsp;|&nbsp; Generated: {now_str}",
            sub_st,
        )
    )

    # KPI Summary Strip
    kpi_data = [[
        Paragraph("<b>Out of Stock / Critical (&lt;15D)</b><br/>"
                  f"<font size='11' color='#dc2626'>{k.get('critical_count', 0) + k.get('out_of_stock_count', 0)} items</font> "
                  f"({k.get('total_refill_units_15d', 0)} urgent sheets)", cell_st),
        Paragraph("<b>Total Need Refill (&lt;45D)</b><br/>"
                  f"<font size='11' color='#1d4ed8'>{k.get('critical_count', 0) + k.get('reorder_count', 0) + k.get('out_of_stock_count', 0)} items</font> "
                  f"({k.get('total_refill_units_1_5m', 0)} sheets for 1.5M)", cell_st),
        Paragraph(f"<b>Current Stock ({stock_as_of})</b><br/>"
                  f"<font size='11' color='#0f172a'>{int(k.get('total_current_stock', 0)):,} sheets</font> "
                  f"({k.get('active_skus', 0)} active SKUs)", cell_st),
        Paragraph("<b>Dead &amp; Stagnant Capital</b><br/>"
                  f"<font size='11' color='#7c3aed'>{k.get('dead_count', 0) + k.get('stagnant_count', 0)} items</font> "
                  f"({int(k.get('dead_stagnant_stock_units', 0)):,} sheets idle)", cell_st),
    ]]
    kpi_tbl = Table(kpi_data, colWidths=[46 * mm, 48 * mm, 46 * mm, 46 * mm])
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_tbl)

    # --- SECTION 1: URGENT & PRIORITY REFILL ITEMS ---
    urgent_list = sorted(
        [x for x in items if x["status"] in ("OUT_OF_STOCK", "CRITICAL_LOW", "REORDER_SOON")],
        key=lambda x: (x["days_cover"], -x["refill_1_5m"]),
    )

    story.append(Paragraph(f"1. Urgent &amp; Priority Refill Required ({len(urgent_list)} Items — Order for 1.5 Months)", sec_st))

    if urgent_list:
        s1_rows = [[
            Paragraph("SR", hdr_st),
            Paragraph("Particulars", hdr_st),
            Paragraph("Cat.", hdr_st),
            Paragraph("Stock", hdr_st),
            Paragraph("1M Avg", hdr_st),
            Paragraph("1.5M Avg", hdr_st),
            Paragraph("Cover", hdr_st),
            Paragraph("Urgent 15D", hdr_st),
            Paragraph("Order 1.5M", hdr_st),
            Paragraph("Priority", hdr_st),
            Paragraph("Final PO", hdr_st),
        ]]
        row_styles = []
        for idx, x in enumerate(urgent_list, 1):
            is_crit = x["status"] in ("OUT_OF_STOCK", "CRITICAL_LOW")
            bg = colors.HexColor("#fee2e2") if is_crit else colors.HexColor("#fef3c7")
            row_styles.append(("BACKGROUND", (0, idx), (-1, idx), bg))
            prio = "CRITICAL" if x["status"] == "CRITICAL_LOW" else ("OUT OF STK" if x["status"] == "OUT_OF_STOCK" else "REORDER")
            s1_rows.append([
                Paragraph(str(x["sr"]), cell_st),
                Paragraph(html.escape(str(x["name"])), cell_bold),
                Paragraph(html.escape(str(x["category"])), cell_st),
                Paragraph(f"{int(x['current_stock']):,}", cell_st),
                Paragraph(f"{x['avg_1m']:.1f}", cell_st),
                Paragraph(f"{x['avg_1_5m']:.1f}", cell_st),
                Paragraph(f"{x['days_cover']:.1f}d", cell_bold),
                Paragraph(f"<b>{x['refill_15d']}</b>" if x["refill_15d"] else "0", cell_st),
                Paragraph(f"<b>{x['refill_1_5m']}</b>", cell_bold),
                Paragraph(prio, cell_bold),
                Paragraph("", cell_st),
            ])

        col_w1 = [8 * mm, 58 * mm, 16 * mm, 12 * mm, 13 * mm, 14 * mm, 12 * mm, 14 * mm, 15 * mm, 15 * mm, 11 * mm]
        t1 = Table(s1_rows, colWidths=col_w1, repeatRows=1)
        t1.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
            *row_styles,
        ]))
        story.append(t1)
    else:
        story.append(Paragraph("No urgent or low-stock refill items currently.", sub_st))

    # --- SECTION 2: WATCHLIST (45-65D) + TOP FAST-MOVING ITEMS TO FILL PURCHASE ORDER ---
    urgent_srs = {x["sr"] for x in urgent_list}
    watchlist = sorted(
        [x for x in items if x["sr"] not in urgent_srs and not x["discontinued"] and x["avg_1m"] > 0 and 45 <= x["days_cover"] <= 68],
        key=lambda x: x["days_cover"],
    )
    watch_srs = {x["sr"] for x in watchlist}
    top_fast = sorted(
        [x for x in items if x["sr"] not in urgent_srs and x["sr"] not in watch_srs and not x["discontinued"] and x["total_outward"] > 0],
        key=lambda x: -x["total_outward"],
    )[:12]

    # Keep total lines concise so report fits cleanly into 1-2 pages
    fill_candidates = watchlist[:8] + top_fast[:max(6, 16 - len(watchlist[:8]))]

    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            "2. Watchlist (45–65 Days Cover) &amp; Top Fast-Moving SKUs (Optional Add-Ons to Fill Purchase Order / Truck)",
            sec_st,
        )
    )
    story.append(
        Paragraph(
            "Suggested Top-Up shows sheets needed to reach a comfortable <b>2-Month (60-Day)</b> stock buffer for fast movers.",
            sub_st,
        )
    )

    if fill_candidates:
        s2_rows = [[
            Paragraph("SR", hdr_st),
            Paragraph("Particulars", hdr_st),
            Paragraph("Cat.", hdr_st),
            Paragraph("ABC", hdr_st),
            Paragraph("Stock", hdr_st),
            Paragraph("Total Out", hdr_st),
            Paragraph("1M Avg", hdr_st),
            Paragraph("Cover", hdr_st),
            Paragraph("2M Top-Up", hdr_st),
            Paragraph("Reason", hdr_st),
            Paragraph("Add PO", hdr_st),
        ]]
        row_styles2 = []
        for idx, x in enumerate(fill_candidates, 1):
            is_watch = x["sr"] in watch_srs
            bg = colors.HexColor("#fffbeb") if is_watch else (colors.HexColor("#f8fafc") if idx % 2 == 0 else colors.white)
            row_styles2.append(("BACKGROUND", (0, idx), (-1, idx), bg))
            top_up_2m = max(0, math.ceil((x["avg_1m"] * 2.0) - x["current_stock"]))
            reason = "Watch (45-65d)" if is_watch else "Fast Mover (A)"
            s2_rows.append([
                Paragraph(str(x["sr"]), cell_st),
                Paragraph(html.escape(str(x["name"])), cell_bold),
                Paragraph(html.escape(str(x["category"])), cell_st),
                Paragraph(x["abc_class"], cell_bold),
                Paragraph(f"{int(x['current_stock']):,}", cell_st),
                Paragraph(f"{int(x['total_outward']):,}", cell_st),
                Paragraph(f"{x['avg_1m']:.1f}", cell_st),
                Paragraph(f"{x['days_cover']:.1f}d", cell_st),
                Paragraph(f"<b>+{top_up_2m}</b>" if top_up_2m > 0 else "0", cell_st),
                Paragraph(reason, cell_st),
                Paragraph("", cell_st),
            ])

        col_w2 = [8 * mm, 58 * mm, 16 * mm, 9 * mm, 12 * mm, 14 * mm, 13 * mm, 12 * mm, 15 * mm, 18 * mm, 11 * mm]
        t2 = Table(s2_rows, colWidths=col_w2, repeatRows=1)
        t2.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
            *row_styles2,
        ]))
        story.append(t2)

    doc.build(story)
    return buf.getvalue()


def _format_stock_as_on(stock_as_of: str) -> str:
    """Format '10-Dec-26' -> '10 Dec 26' cleanly for the 1-page report header."""
    s = (stock_as_of or "").strip()
    if not s:
        return "latest"
    for fmt in ("%d-%b-%y", "%d-%b-%Y", "%d-%m-%y", "%d-%m-%Y", "%d/%m/%y", "%d/%m/%Y"):
        try:
            dt = datetime.datetime.strptime(s, fmt)
            return f"{dt.day} {dt.strftime('%b %y')}"
        except ValueError:
            pass
    return s.replace("-", " ")


def _qty_green_color(qty: float, max_qty: float) -> colors.Color:
    """
    Replicate Excel 2-color scale (white -> green #57bb8a) per category.
    0 / lowest = white (#ffffff), highest in category = #57bb8a (RGB 87, 187, 138).
    """
    if max_qty <= 0 or qty <= 0:
        return colors.white
    t = max(0.0, min(1.0, qty / max_qty))
    r = round(255 + (87 - 255) * t) / 255.0
    g = round(255 + (187 - 255) * t) / 255.0
    b = round(255 + (138 - 255) * t) / 255.0
    return colors.Color(r, g, b)


def _fmt_qty(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.1f}"


def generate_current_stock_pdf(analysis: dict) -> bytes:
    """
    Generate a clean 1-page Current Stock Report PDF matching the user's template:
      - Title: 'stock as on <date>' (dynamically from latest stock_as_of)
      - 2-column layout: Left = clear, tinted, figured | Right = mirror, reflective, deco
      - Independent white-to-green Excel color scale on each category's Qty column
      - Automatically excludes discontinued (X) & dormant/empty items, plus respects manual overrides
      - Auto-scales row height/font slightly if items grow so output stays strictly 1 page.
    """
    from reportlab.pdfgen import canvas as pdf_canvas

    stock_as_of = analysis.get("stock_as_of") or "Latest"
    date_label = _format_stock_as_on(stock_as_of)

    left_cats = ["Clear", "Tinted", "Figured"]
    right_cats = ["Mirror", "Reflective", "Deco"]

    by_cat: dict[str, list[dict]] = {c: [] for c in left_cats + right_cats}
    for x in analysis.get("items", []):
        if not x.get("in_stock_report", False):
            continue
        cat = x.get("category", "Deco")
        by_cat.setdefault(cat, []).append(x)

    # Sort each category alphabetically by Particulars (matches Excel template)
    for cat in by_cat:
        by_cat[cat].sort(key=lambda r: (r["name"].upper(), r["sr"]))

    # Handle any unexpected custom category gracefully by putting it in the shorter column
    extra_cats = [c for c in sorted(by_cat) if c not in left_cats and c not in right_cats and by_cat[c]]
    for ec in extra_cats:
        l_rows = sum(len(by_cat.get(c, [])) + 2 for c in left_cats)
        r_rows = sum(len(by_cat.get(c, [])) + 2 for c in right_cats)
        if l_rows <= r_rows:
            left_cats.append(ec)
        else:
            right_cats.append(ec)

    # Page geometry (A4 portrait: 210mm x 297mm)
    page_w, page_h = A4
    margin_x = 14 * mm
    margin_top = 15 * mm
    margin_bottom = 11 * mm
    footer_h = 8 * mm
    title_block_h = 10 * mm
    col_gap = 12 * mm
    col_w = (page_w - 2 * margin_x - col_gap) / 2.0
    qty_w = 16.5 * mm
    name_w = col_w - qty_w
    avail_h = page_h - margin_top - margin_bottom - footer_h - title_block_h

    # Auto-calculate row height so BOTH columns strictly fit on 1 single A4 page
    def column_units(cats: list[str]) -> float:
        total = 0.0
        non_empty = [c for c in cats if by_cat.get(c)]
        for idx, c in enumerate(non_empty):
            total += 1.65  # prominent bold category topic header row
            total += len(by_cat[c])
            if idx < len(non_empty) - 1:
                total += 1.75  # clean breathing gap between category sections
        return total

    max_units = max(column_units(left_cats), column_units(right_cats), 1.0)
    row_h = min(4.35 * mm, max(3.0 * mm, avail_h / max_units))
    font_sz = min(6.95, max(5.2, row_h / mm * 1.58))
    hdr_sz = min(10.5, max(8.6, font_sz + 3.2))
    cat_gap = row_h * 1.75
    hdr_h = row_h * 1.65

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Current Stock Report — {date_label}")

    # Title: 'stock as on <date>'
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont("Helvetica-Bold", 10.0)
    c.drawString(margin_x, page_h - margin_top - 4 * mm, f"Stock as on {date_label}")

    grid_line = colors.HexColor("#e5e7eb")
    text_dark = colors.HexColor("#111827")
    cat_hdr_color = colors.HexColor("#0f172a")

    def draw_column(cats: list[str], x_start: float) -> None:
        y = page_h - margin_top - title_block_h
        non_empty = [cat for cat in cats if by_cat.get(cat)]
        for s_idx, cat in enumerate(non_empty):
            rows = by_cat[cat]
            max_qty = max((float(r.get("current_stock", 0) or 0) for r in rows), default=0.0)

            # Prominent bold category topic title ('Clear', 'Tinted', 'Figured', 'Mirror', 'Reflective', 'Deco')
            c.setFillColor(cat_hdr_color)
            c.setFont("Helvetica-Bold", hdr_sz)
            c.drawString(x_start + 1.0, y - hdr_h + 2.8, cat)
            # Crisp dark accent underline under category topic header
            c.setStrokeColor(colors.HexColor("#475569"))
            c.setLineWidth(0.75)
            c.line(x_start, y - hdr_h, x_start + col_w, y - hdr_h)
            y -= hdr_h

            for r_item in rows:
                qty = float(r_item.get("current_stock", 0) or 0)
                cell_bg = _qty_green_color(qty, max_qty)

                # Qty cell green scale background
                c.setFillColor(cell_bg)
                c.rect(x_start + name_w, y - row_h, qty_w, row_h, stroke=0, fill=1)

                # Particulars text (clean truncation if extraordinarily long)
                c.setFillColor(text_dark)
                c.setFont("Helvetica", font_sz)
                nm = r_item["name"]
                max_txt_w = name_w - 3.0
                while len(nm) > 10 and c.stringWidth(nm, "Helvetica", font_sz) > max_txt_w:
                    nm = nm[:-2].rstrip() + "…"
                text_y = y - row_h + (row_h - font_sz * 0.72) / 2.0 + 0.3
                c.drawString(x_start + 1.0, text_y, nm)

                # Qty right-aligned inside color-scaled cell
                qty_str = _fmt_qty(qty)
                c.drawRightString(x_start + col_w - 2.2, text_y, qty_str)

                # Clean subtle horizontal divider
                c.setStrokeColor(grid_line)
                c.setLineWidth(0.25)
                c.line(x_start, y - row_h, x_start + col_w, y - row_h)

                y -= row_h

            if s_idx < len(non_empty) - 1:
                y -= cat_gap

    draw_column(left_cats, margin_x)
    draw_column(right_cats, margin_x + col_w + col_gap)

    # Clean, minimal footer strip: Mehta Impex line + Total Sheets on Hand
    shown_items = [r for rows in by_cat.values() for r in rows]
    total_sheets = sum(float(r.get("current_stock", 0) or 0) for r in shown_items)
    total_sheets_str = f"{int(round(total_sheets)):,}" if abs(total_sheets - round(total_sheets)) < 1e-6 else f"{total_sheets:,.1f}"

    footer_line_y = margin_bottom + 4.8 * mm
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.setLineWidth(0.45)
    c.line(margin_x, footer_line_y, page_w - margin_x, footer_line_y)

    footer_text_y = margin_bottom + 0.8 * mm
    company_name = (analysis.get("company") or "MEHTA IMPEX").upper()
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica-Bold", 7.6)
    c.drawString(margin_x, footer_text_y, company_name)
    comp_w = c.stringWidth(company_name, "Helvetica-Bold", 7.6)
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont("Helvetica", 7.2)
    c.drawString(margin_x + comp_w, footer_text_y, "  —  Current Stock Report (Sheets)")

    right_summary = f"Total Sheets on Hand: {total_sheets_str}  |  {len(shown_items)} Items"
    c.setFillColor(colors.HexColor("#1e293b"))
    c.setFont("Helvetica-Bold", 7.6)
    c.drawRightString(page_w - margin_x, footer_text_y, right_summary)

    c.showPage()
    c.save()
    return buf.getvalue()
