from __future__ import annotations

import datetime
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
                Paragraph(x["name"], cell_bold),
                Paragraph(x["category"], cell_st),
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
                Paragraph(x["name"], cell_bold),
                Paragraph(x["category"], cell_st),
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
