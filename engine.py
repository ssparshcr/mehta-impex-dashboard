from __future__ import annotations

import calendar
import csv
import datetime
import io
import json
import math
import os
import re
import sys
from pathlib import Path

PYTHON_PACKAGES = "/Users/sparshmehta/.gemini/antigravity/scratch/python_packages"
if os.path.isdir(PYTHON_PACKAGES) and PYTHON_PACKAGES not in sys.path:
    sys.path.insert(0, PYTHON_PACKAGES)

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import auth

DATA_DIR = auth.DATA_DIR
STORE_PATH = auth.STORE_PATH
DEFAULT_UPLOADED_XLS = Path(
    "/Users/sparshmehta/.gemini/antigravity/brain/7fa0e374-c449-44ab-ab54-8c02a69c3029/.user_uploaded/media_1796721933713_bb957a39.xls"
)


def safe_num(val, min_val: float = 0.0) -> float | int:
    """Parse finite number clamped to min_val (prevents NaN/Inf/negative corruption)."""
    try:
        v = float(val if val not in (None, "") else 0.0)
    except (TypeError, ValueError):
        v = 0.0
    if not math.isfinite(v) or v < min_val:
        v = min_val
    return int(v) if v == int(v) else round(v, 2)


def _safe_excel_text(val) -> str:
    """Prevent spreadsheet formula injection in user-supplied text cells."""
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s

PYTHON_PACKAGES = "/Users/sparshmehta/.gemini/antigravity/scratch/python_packages"
if os.path.isdir(PYTHON_PACKAGES) and PYTHON_PACKAGES not in sys.path:
    sys.path.insert(0, PYTHON_PACKAGES)

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_period_header(raw_label: str, prev_year: int | None = None, prev_month: int | None = None) -> dict:
    """Parse column headers like 'Nov-25', '31-Jan-26', '31-OCT', '21-NOV' into metadata."""
    label = (raw_label or "").strip()
    clean = re.sub(r"\s+", " ", label)
    lower = clean.lower()

    # Match DD-MMM-YY or DD-MMM
    m_dmy = re.match(r"^(\d{1,2})[-/\s]+([a-z]{3,9})(?:[-/\s]+(\d{2,4}))?$", lower)
    # Match MMM-YY
    m_my = re.match(r"^([a-z]{3,9})[-/\s]+(\d{2,4})$", lower)

    day = None
    month = None
    year = None

    if m_dmy:
        day = int(m_dmy.group(1))
        month = MONTH_MAP.get(m_dmy.group(2)[:3])
        if m_dmy.group(3):
            y = int(m_dmy.group(3))
            year = 2000 + y if y < 100 else y
    elif m_my:
        month = MONTH_MAP.get(m_my.group(1)[:3])
        y = int(m_my.group(2))
        year = 2000 + y if y < 100 else y
    else:
        # Fallback: search for month name
        for abbr, mnum in MONTH_MAP.items():
            if abbr in lower:
                month = mnum
                break

    if year is None and month is not None:
        if prev_year is not None and prev_month is not None:
            year = prev_year + (1 if month < prev_month else 0)
        else:
            year = datetime.date.today().year

    if month is not None and year is not None:
        max_days = calendar.monthrange(year, month)[1]
        active_days = min(day, max_days) if day is not None else max_days
        is_partial = active_days < max_days
        month_fraction = round(active_days / max_days, 4)
        period_id = f"{year:04d}-{month:02d}" + (f"-{active_days:02d}" if is_partial else "")
        return {
            "id": period_id,
            "label": clean,
            "year": year,
            "month": month,
            "days": active_days,
            "full_month_days": max_days,
            "month_fraction": month_fraction,
            "is_partial": is_partial,
        }

    # Unknown header fallback
    slug = re.sub(r"[^a-z0-9]+", "_", lower).strip("_") or "period"
    return {
        "id": slug,
        "label": clean or "Period",
        "year": prev_year or 2026,
        "month": prev_month or 1,
        "days": 30,
        "full_month_days": 30,
        "month_fraction": 1.0,
        "is_partial": False,
    }


def classify_item(name: str) -> dict:
    """Auto-classify glass & mirror stock items into user's 6 core categories plus thickness, size, family, and brand."""
    raw = (name or "").strip()
    upper = raw.upper()

    is_discontinued = bool(re.search(r"(?:^|\s)X$", upper)) or upper.startswith("XYZ")

    # Extract thickness
    m_thick = re.search(r"(\d+(?:\.\d+)?)\s*MM", upper)
    thickness = f"{m_thick.group(1)}MM" if m_thick else "Other"

    # Extract sheet dimension (e.g., 1830X2440)
    m_size = re.search(r"(\d{3,4}\s*[X*]\s*\d{3,4})", upper)
    size = re.sub(r"\s+", "", m_size.group(1)).replace("*", "X") if m_size else "Standard"

    # Base family without size & trailing X (helps detect when a new upload adds a new size of an existing product)
    family = re.sub(r"\(?\d{3,4}\s*[X*]\s*\d{3,4}\)?", "", upper)
    family = re.sub(r"\s+X$", "", family).strip()
    family = re.sub(r"\s+", " ", family)

    # Extract brand/origin tag if present
    brand = ""
    for b in ["(GGL)", "(SIS)", "(GP)", "(SGG)", "(MODI)", "SISECAM"]:
        if b in upper:
            brand = b.strip("()")
            break

    # User's 6 exact categories: Clear, Mirror, Figured, Reflective, Tinted, Deco
    if any(k in upper for k in ["PLAIN MIRROR", "ALUM MIRROR", "ALM MIRROR", "ALUMINUM MIRROR", "ALUMINIUM MIRROR"]):
        category = "Mirror"
    elif "REF" in upper or "LIGHT GOLD" in upper:
        category = "Reflective"
    elif any(k in upper for k in ["REEDED", "BAJRI", "PINHEAD", "KARAKACHI", "VICTORY", "KASUMI"]):
        category = "Figured"
    elif "TINTED" in upper and "MORU" not in upper:
        category = "Tinted"
    elif any(k in upper for k in ["CLEAR GLASS", "CLEAR LINING", "CLEAR FROSTED"]):
        category = "Clear"
    else:
        category = "Deco"

    return {
        "category": category,
        "thickness": thickness,
        "size": size,
        "family": family,
        "brand": brand,
        "discontinued": is_discontinued,
    }


def load_excel_workbook(file_bytes: bytes) -> dict:
    """Parse Mehta Impex GLASS workbook (xlsx/xls-zip) into normalized store dict."""
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = wb["GLASS"] if "GLASS" in wb.sheetnames else wb[wb.sheetnames[0]]

    # Find header row (looking for 'Particulars')
    header_row = 2
    for r in range(1, min(10, ws.max_row + 1)):
        for c in range(1, min(10, ws.max_column + 1)):
            val = ws.cell(r, c).value
            if isinstance(val, str) and "particular" in val.lower():
                header_row = r
                break

    # Locate Particulars, month columns, and CURRENT STOCK column
    particulars_col = 2
    stock_col = None
    period_cols = []
    for c in range(1, ws.max_column + 1):
        val = ws.cell(header_row, c).value
        if not isinstance(val, str):
            continue
        low = val.strip().lower()
        if "particular" in low:
            particulars_col = c
        elif "current stock" in low:
            stock_col = c
            break
        elif c > particulars_col and val.strip():
            period_cols.append((c, val.strip()))

    if stock_col is None:
        stock_col = (period_cols[-1][0] + 1) if period_cols else 16

    periods = []
    prev_y, prev_m = None, None
    for col_idx, raw_lbl in period_cols:
        p = parse_period_header(raw_lbl, prev_y, prev_m)
        # Ensure unique id if duplicate month labels exist
        existing_ids = {x["id"] for x in periods}
        if p["id"] in existing_ids:
            p["id"] = f"{p['id']}_{col_idx}"
        periods.append(p)
        prev_y, prev_m = p["year"], p["month"]

    # Determine data start row (first row after header with numeric SR or Particulars text)
    start_row = header_row + 1
    for r in range(header_row + 1, min(header_row + 6, ws.max_row + 1)):
        sr_val = ws.cell(r, 1).value
        name_val = ws.cell(r, particulars_col).value
        if isinstance(sr_val, (int, float)) and name_val:
            start_row = r
            break

    items = []
    for r in range(start_row, ws.max_row + 1):
        sr = ws.cell(r, 1).value
        name = ws.cell(r, particulars_col).value
        if name is None or str(name).strip() == "":
            continue
        name_str = re.sub(r"\s+", " ", str(name)).strip()
        meta = classify_item(name_str)

        outward = {}
        for (col_idx, _), p in zip(period_cols, periods):
            v = ws.cell(r, col_idx).value
            try:
                num = float(v) if v is not None and str(v).strip() != "" else 0.0
            except (TypeError, ValueError):
                num = 0.0
            outward[p["id"]] = int(num) if num == int(num) else round(num, 2)

        stk_val = ws.cell(r, stock_col).value
        try:
            stk = float(stk_val) if stk_val is not None and str(stk_val).strip() != "" else 0.0
        except (TypeError, ValueError):
            stk = 0.0
        stk = int(stk) if stk == int(stk) else round(stk, 2)

        items.append({
            "sr": int(sr) if isinstance(sr, (int, float)) else len(items) + 1,
            "name": name_str,
            "category": meta["category"],
            "thickness": meta["thickness"],
            "size": meta["size"],
            "family": meta["family"],
            "brand": meta["brand"],
            "discontinued": meta["discontinued"],
            "outward": outward,
            "current_stock": stk,
            "notes": "",
        })

    stock_as_of = periods[-1]["label"] if periods else datetime.date.today().strftime("%d-%b-%Y")
    return {
        "company": "MEHTA IMPEX",
        "stock_as_of": stock_as_of,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "periods": periods,
        "items": items,
    }


def ensure_store() -> dict:
    """Load store JSON or bootstrap from uploaded Excel file (thread-safe)."""
    with auth.DATA_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if STORE_PATH.exists():
            with open(STORE_PATH, "r", encoding="utf-8") as f:
                store = json.load(f)
            # Apply updated v2 category rules once when upgrading from v1
            if store.get("category_rules_version", 1) < 2:
                for it in store.get("items", []):
                    meta = classify_item(it.get("name", ""))
                    it["category"] = meta["category"]
                    it["family"] = meta["family"]
                    it["size"] = meta["size"]
                store["category_rules_version"] = 2
                save_store(store)
            return store
        if DEFAULT_UPLOADED_XLS.exists():
            with open(DEFAULT_UPLOADED_XLS, "rb") as f:
                store = load_excel_workbook(f.read())
            store["category_rules_version"] = 2
            save_store(store)
            return store
        return {
            "company": "MEHTA IMPEX",
            "stock_as_of": "",
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "category_rules_version": 2,
            "periods": [],
            "items": [],
        }


def save_store(store: dict) -> None:
    with auth.DATA_LOCK:
        store["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        auth.atomic_write_json(STORE_PATH, store)


def analyze_store(store: dict, mode: str = "smart", lookback_months: int = 3) -> dict:
    """
    Compute corrected stock averages, refill quantities, stagnant/dead flags, and rankings.

    mode:
      - 'smart': Uses max(overall_1m_avg, recent_avg) for recently active items (or active-span avg for
                 newly introduced items), and 0 demand for dead/stagnant items (>5 equivalent months idle)
                 so we don't reorder dead stock.
      - 'overall': Pure calendar-normalized full-period average = Total Outward / Sum(month_fractions).
                   (Fixes the Excel /13 bug where 21-NOV partial month was counted as 1.0 month!)
      - 'recent': Uses recent `lookback_months` period average = Sum(last N periods) / Sum(month_fractions of last N).
    """
    periods = store.get("periods", [])
    items = store.get("items", [])

    total_equiv_months = sum(p.get("month_fraction", 1.0) for p in periods) or 1.0
    total_days = sum(p.get("days", 30) for p in periods) or 1

    recent_periods = periods[-lookback_months:] if len(periods) >= lookback_months else periods
    recent_equiv_months = sum(p.get("month_fraction", 1.0) for p in recent_periods) or 1.0
    recent_ids = [p["id"] for p in recent_periods]

    # Also compute 6-month recent window for stagnant detection
    recent6_periods = periods[-6:] if len(periods) >= 6 else periods
    recent6_ids = [p["id"] for p in recent6_periods]

    analyzed_items = []
    category_stats = {}

    for item in items:
        outward_map = item.get("outward", {})
        series = [float(outward_map.get(p["id"], 0) or 0) for p in periods]
        total_outward = sum(series)
        stock = float(item.get("current_stock", 0) or 0)

        # Last active period & months since last sale
        active_indices = [idx for idx, val in enumerate(series) if val > 0]
        if active_indices:
            first_idx = active_indices[0]
            last_idx = active_indices[-1]
            last_sale_label = periods[last_idx]["label"]
            months_since_last_sale = round(
                sum(p.get("month_fraction", 1.0) for p in periods[last_idx + 1:]), 2
            )
            active_span_months = round(
                sum(p.get("month_fraction", 1.0) for p in periods[first_idx:]), 2
            ) or 1.0
            active_months_count = len(active_indices)
        else:
            first_idx = None
            last_idx = None
            last_sale_label = "Never"
            months_since_last_sale = round(total_equiv_months, 2)
            active_span_months = total_equiv_months
            active_months_count = 0

        recent_outward = sum(float(outward_map.get(pid, 0) or 0) for pid in recent_ids)
        recent6_outward = sum(float(outward_map.get(pid, 0) or 0) for pid in recent6_ids)

        # Old (flawed) Excel values for transparent comparison
        num_cols = len(periods) or 1
        old_1m_avg = total_outward / num_cols
        old_15m_avg = old_1m_avg * 1.5
        old_15d_avg = old_1m_avg / 2.0
        old_req_15m = stock - old_15m_avg
        old_req_15d = stock - old_15d_avg

        # Corrected averages
        overall_1m_avg = total_outward / total_equiv_months
        recent_1m_avg = recent_outward / recent_equiv_months
        active_1m_avg = (total_outward / active_span_months) if active_indices else 0.0

        # Select demand basis
        is_discontinued = bool(item.get("discontinued"))
        is_newly_active = (first_idx is not None) and (first_idx >= max(0, len(periods) - 4))

        if mode == "overall":
            base_1m_avg = overall_1m_avg
        elif mode == "recent":
            base_1m_avg = recent_1m_avg
        else:  # 'smart'
            if is_discontinued or total_outward == 0:
                base_1m_avg = 0.0
            elif recent6_outward == 0:
                # Idle for 6+ months -> do not trigger active restock demand
                base_1m_avg = 0.0
            elif is_newly_active:
                base_1m_avg = max(active_1m_avg, recent_1m_avg)
            else:
                base_1m_avg = max(overall_1m_avg, recent_1m_avg)

        avg_1_5m = base_1m_avg * 1.5
        avg_15d = base_1m_avg * 0.5
        daily_rate = base_1m_avg / 30.0

        # TRUE Refill / Restock Formulas (positive = Qty to Order!)
        shortfall_15d = avg_15d - stock
        shortfall_1_5m = avg_1_5m - stock
        refill_15d = max(0, math.ceil(shortfall_15d)) if base_1m_avg > 0 and shortfall_15d > 0.01 else 0
        refill_1_5m = max(0, math.ceil(shortfall_1_5m)) if base_1m_avg > 0 and shortfall_1_5m > 0.01 else 0
        projected_balance_1_5m = stock - avg_1_5m
        projected_balance_15d = stock - avg_15d

        if daily_rate > 0:
            days_cover = round(stock / daily_rate, 1)
        elif stock > 0:
            days_cover = 9999.0
        else:
            days_cover = 0.0

        # Trend indicator (Recent vs Overall)
        if is_newly_active and recent_1m_avg > 0:
            trend = "NEW_TRENDING"
        elif overall_1m_avg > 0 and recent_1m_avg >= overall_1m_avg * 1.25 and recent_outward > 0:
            trend = "ACCELERATING"
        elif overall_1m_avg > 0 and recent_1m_avg <= overall_1m_avg * 0.5:
            trend = "SLOWING"
        else:
            trend = "STEADY"

        # Status classification
        if is_discontinued:
            status = "DISCONTINUED"
            status_label = "Discontinued (X)"
        elif stock == 0 and total_outward == 0:
            status = "EMPTY_INACTIVE"
            status_label = "Inactive / Empty"
        elif stock > 0 and (total_outward == 0 or months_since_last_sale >= 5.5):
            status = "DEAD_STOCK"
            status_label = "Dead Stock (6M+ Idle)"
        elif stock > 0 and months_since_last_sale >= 2.5:
            status = "STAGNANT"
            status_label = "Stagnant (3-5M Idle)"
        elif stock == 0 and recent6_outward > 0:
            status = "OUT_OF_STOCK"
            status_label = "Out of Stock (Reorder)"
        elif stock == 0 and recent6_outward == 0:
            status = "DORMANT_ZERO"
            status_label = "Dormant (0 Stock)"
        elif refill_15d > 0:
            status = "CRITICAL_LOW"
            status_label = "Critical (<15D Cover)"
        elif refill_1_5m > 0:
            status = "REORDER_SOON"
            status_label = "Reorder (<45D Cover)"
        elif days_cover > 180 and base_1m_avg > 0:
            status = "OVERSTOCKED"
            status_label = "Overstocked (6M+)"
        else:
            status = "HEALTHY"
            status_label = "Healthy Stock"

        # Current Stock Report inclusion rule (matches user's 1-page template)
        explicit_report_flag = item.get("show_in_stock_report", None)
        if is_discontinued:
            in_stock_report = False
        elif explicit_report_flag is True:
            in_stock_report = True
        elif explicit_report_flag is False:
            in_stock_report = False
        elif stock > 0:
            in_stock_report = True
        elif status in ("EMPTY_INACTIVE", "DORMANT_ZERO"):
            in_stock_report = False
        else:
            in_stock_report = True

        # ABC Velocity Tier (computed later after sorting, placeholder here)
        row_out = {
            "sr": item["sr"],
            "name": item["name"],
            "category": item.get("category", "Deco"),
            "thickness": item.get("thickness", "Other"),
            "size": item.get("size", "Standard"),
            "family": item.get("family", ""),
            "brand": item.get("brand", ""),
            "discontinued": is_discontinued,
            "show_in_stock_report": explicit_report_flag,
            "in_stock_report": in_stock_report,
            "notes": item.get("notes", ""),
            "outward": outward_map,
            "series": series,
            "total_outward": round(total_outward, 2),
            "recent_outward": round(recent_outward, 2),
            "current_stock": round(stock, 2),
            "active_months_count": active_months_count,
            "last_sale_label": last_sale_label,
            "months_since_last_sale": months_since_last_sale,
            "is_newly_active": is_newly_active,
            # Averages
            "overall_1m_avg": round(overall_1m_avg, 2),
            "recent_1m_avg": round(recent_1m_avg, 2),
            "active_1m_avg": round(active_1m_avg, 2),
            "avg_1m": round(base_1m_avg, 2),
            "avg_1_5m": round(avg_1_5m, 2),
            "avg_15d": round(avg_15d, 2),
            "daily_rate": round(daily_rate, 3),
            # Refill metrics (corrected)
            "refill_15d": refill_15d,
            "refill_1_5m": refill_1_5m,
            "projected_balance_1_5m": round(projected_balance_1_5m, 2),
            "projected_balance_15d": round(projected_balance_15d, 2),
            "days_cover": days_cover,
            "trend": trend,
            "status": status,
            "status_label": status_label,
            # Old flawed Excel metrics for audit comparison
            "old_1m_avg": round(old_1m_avg, 2),
            "old_req_1_5m": round(old_req_15m, 2),
            "old_req_15d": round(old_req_15d, 2),
        }
        analyzed_items.append(row_out)

        cat = row_out["category"]
        if cat not in category_stats:
            category_stats[cat] = {
                "category": cat,
                "item_count": 0,
                "total_stock": 0,
                "total_outward": 0,
                "recent_outward": 0,
                "refill_1_5m_units": 0,
                "refill_items": 0,
                "dead_stagnant_units": 0,
                "dead_stagnant_items": 0,
            }
        cs = category_stats[cat]
        cs["item_count"] += 1
        cs["total_stock"] += stock
        cs["total_outward"] += total_outward
        cs["recent_outward"] += recent_outward
        cs["refill_1_5m_units"] += refill_1_5m
        if status in ("CRITICAL_LOW", "REORDER_SOON", "OUT_OF_STOCK"):
            cs["refill_items"] += 1
        if status in ("DEAD_STOCK", "STAGNANT"):
            cs["dead_stagnant_units"] += stock
            cs["dead_stagnant_items"] += 1

    # ABC classification by total_outward
    grand_outward = sum(x["total_outward"] for x in analyzed_items) or 1.0
    sorted_by_out = sorted(analyzed_items, key=lambda x: x["total_outward"], reverse=True)
    cum = 0.0
    for idx, x in enumerate(sorted_by_out, 1):
        x["velocity_rank"] = idx if x["total_outward"] > 0 else None
        cum += x["total_outward"]
        share = cum / grand_outward
        if x["total_outward"] == 0:
            x["abc_class"] = "-"
        elif share <= 0.70:
            x["abc_class"] = "A"
        elif share <= 0.90:
            x["abc_class"] = "B"
        else:
            x["abc_class"] = "C"

    # Compute KPIs
    critical_items = [x for x in analyzed_items if x["status"] == "CRITICAL_LOW"]
    reorder_items = [x for x in analyzed_items if x["status"] == "REORDER_SOON"]
    oos_items = [x for x in analyzed_items if x["status"] == "OUT_OF_STOCK"]
    dead_items = [x for x in analyzed_items if x["status"] == "DEAD_STOCK"]
    stagnant_items = [x for x in analyzed_items if x["status"] == "STAGNANT"]
    overstocked_items = [x for x in analyzed_items if x["status"] == "OVERSTOCKED"]
    healthy_items = [x for x in analyzed_items if x["status"] == "HEALTHY"]

    monthly_totals = []
    for p in periods:
        tot = sum(float(it["outward"].get(p["id"], 0) or 0) for it in analyzed_items)
        monthly_totals.append({
            "id": p["id"],
            "label": p["label"],
            "days": p["days"],
            "month_fraction": p["month_fraction"],
            "is_partial": p["is_partial"],
            "total_outward": round(tot, 2),
            "daily_pace": round(tot / (p["days"] or 30), 2),
        })

    # Multi-size family roll-up (computed dynamically from active items)
    fam_groups = {}
    for x in analyzed_items:
        if x["discontinued"]:
            continue
        fam_name = (x.get("family") or classify_item(x["name"])["family"] or x["name"]).strip()
        if fam_name not in fam_groups:
            fam_groups[fam_name] = {
                "family": fam_name,
                "category": x["category"],
                "thickness": x["thickness"],
                "size_count": 0,
                "total_stock": 0.0,
                "total_outward": 0.0,
                "recent_outward": 0.0,
                "avg_1m": 0.0,
                "avg_1_5m": 0.0,
                "refill_1_5m": 0,
                "refill_15d": 0,
                "sizes": [],
            }
        fg = fam_groups[fam_name]
        fg["size_count"] += 1
        fg["total_stock"] += x["current_stock"]
        fg["total_outward"] += x["total_outward"]
        fg["recent_outward"] += x["recent_outward"]
        fg["avg_1m"] += x["avg_1m"]
        fg["avg_1_5m"] += x["avg_1_5m"]
        fg["refill_1_5m"] += x["refill_1_5m"]
        fg["refill_15d"] += x["refill_15d"]
        fg["sizes"].append({
            "sr": x["sr"],
            "name": x["name"],
            "size": x["size"],
            "category": x["category"],
            "current_stock": x["current_stock"],
            "total_outward": x["total_outward"],
            "recent_outward": x["recent_outward"],
            "avg_1m": x["avg_1m"],
            "avg_1_5m": x["avg_1_5m"],
            "projected_balance_1_5m": x["projected_balance_1_5m"],
            "refill_1_5m": x["refill_1_5m"],
            "refill_15d": x["refill_15d"],
            "days_cover": x["days_cover"],
            "status": x["status"],
            "status_label": x["status_label"],
        })

    families_list = []
    for fg in fam_groups.values():
        fg["sizes"].sort(key=lambda s: (-s["total_outward"], -s["current_stock"]))
        fg["total_stock"] = round(fg["total_stock"], 2)
        fg["total_outward"] = round(fg["total_outward"], 2)
        fg["recent_outward"] = round(fg["recent_outward"], 2)
        fg["avg_1m"] = round(fg["avg_1m"], 2)
        fg["avg_1_5m"] = round(fg["avg_1_5m"], 2)
        top_sz = fg["sizes"][0] if fg["sizes"] else None
        fg["fastest_size"] = top_sz["size"] if top_sz and top_sz["total_outward"] > 0 else "-"
        fg["fastest_size_outward"] = top_sz["total_outward"] if top_sz else 0
        fg["fastest_size_stock"] = top_sz["current_stock"] if top_sz else 0
        families_list.append(fg)
    families_list.sort(key=lambda f: (-f["total_outward"], -f["total_stock"]))

    outward_till = periods[-1]["label"] if periods else ""

    return {
        "company": store.get("company", "MEHTA IMPEX"),
        "stock_as_of": store.get("stock_as_of", ""),
        "outward_updated_till": outward_till,
        "updated_at": store.get("updated_at", ""),
        "mode": mode,
        "lookback_months": lookback_months,
        "total_equiv_months": round(total_equiv_months, 2),
        "recent_equiv_months": round(recent_equiv_months, 2),
        "total_days": total_days,
        "periods": periods,
        "monthly_totals": monthly_totals,
        "kpis": {
            "total_skus": len(analyzed_items),
            "active_skus": sum(1 for x in analyzed_items if not x["discontinued"] and (x["total_outward"] > 0 or x["current_stock"] > 0)),
            "total_current_stock": round(sum(x["current_stock"] for x in analyzed_items), 2),
            "total_outward": round(grand_outward, 2),
            "recent_outward": round(sum(x["recent_outward"] for x in analyzed_items), 2),
            "critical_count": len(critical_items),
            "reorder_count": len(reorder_items),
            "out_of_stock_count": len(oos_items),
            "total_refill_units_15d": sum(x["refill_15d"] for x in analyzed_items),
            "total_refill_units_1_5m": sum(x["refill_1_5m"] for x in analyzed_items),
            "dead_count": len(dead_items),
            "stagnant_count": len(stagnant_items),
            "dead_stagnant_stock_units": round(sum(x["current_stock"] for x in dead_items + stagnant_items), 2),
            "overstocked_count": len(overstocked_items),
            "healthy_count": len(healthy_items),
            "family_count": len(families_list),
            "multi_size_family_count": sum(1 for f in families_list if f["size_count"] > 1),
        },
        "categories": sorted(category_stats.values(), key=lambda c: c["total_outward"], reverse=True),
        "families": families_list,
        "items": analyzed_items,
    }


def _normalize_item_key(name: str) -> str:
    """Normalize item name while strictly preserving thickness, brand, and exact dimensions."""
    s = re.sub(r"\s+", " ", (name or "").upper()).strip()
    s = s.replace("*", "X")
    # Normalize spaces inside dimensions like '1830 X 2440' -> '1830X2440'
    s = re.sub(r"(\d)\s*X\s*(\d)", r"\1X\2", s)
    return re.sub(r"[^A-Z0-9]+", "", s)


def _match_item_index(items: list, query_name: str, query_sr=None) -> int | None:
    """Match an item strictly by normalized Particulars (preserving sizes); use SR only if name is empty."""
    qn = _normalize_item_key(query_name)
    if qn:
        for idx, it in enumerate(items):
            if _normalize_item_key(it["name"]) == qn:
                return idx
        return None
    if query_sr is not None:
        try:
            qsr = int(float(query_sr))
            for idx, it in enumerate(items):
                if int(it["sr"]) == qsr:
                    return idx
        except (TypeError, ValueError):
            pass
    return None


def _classify_new_addition(items: list, meta: dict) -> str:
    """Return 'new_size' if another size of the same product family already exists, else 'brand_new'."""
    fam = meta.get("family", "")
    if fam and any((it.get("family") or classify_item(it["name"])["family"]) == fam for it in items):
        return "new_size"
    return "brand_new"


def _parse_tally_number(val) -> float | None:
    """Parse numbers like 150, '1,234.50', or Tally unit strings like '150 NOS', '42 PCS', '12 SHT'."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").strip()
    if not s:
        return None
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:[a-zA-Z.%()/\s-]+)?$", s)
    if m:
        return float(m.group(1))
    return None


def _extract_html_table_rows(text: str) -> list[list[str]]:
    """Extract table rows from Tally HTML-exported .xls files using stdlib html.parser."""
    from html.parser import HTMLParser

    class _TblParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.rows = []
            self._cur_row = None
            self._cur_cell = None

        def handle_starttag(self, tag, attrs):
            t = tag.lower()
            if t == "tr":
                self._cur_row = []
            elif t in ("td", "th") and self._cur_row is not None:
                self._cur_cell = []

        def handle_data(self, data):
            if self._cur_cell is not None:
                self._cur_cell.append(data)

        def handle_endtag(self, tag):
            t = tag.lower()
            if t in ("td", "th") and self._cur_cell is not None and self._cur_row is not None:
                self._cur_row.append("".join(self._cur_cell).strip())
                self._cur_cell = None
            elif t == "tr" and self._cur_row is not None:
                if any(c for c in self._cur_row):
                    self.rows.append(self._cur_row)
                self._cur_row = None

    p = _TblParser()
    p.feed(text)
    return p.rows


def _extract_xml_ss_rows(text: str) -> list[list[str]]:
    """Extract rows from Tally SpreadsheetML (.xml / XML-.xls) exports."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    rows = []
    for elem in root.iter():
        if elem.tag.lower().endswith("}row") or elem.tag.lower() == "row":
            r = []
            for cell in elem:
                if cell.tag.lower().endswith("}cell") or cell.tag.lower() == "cell":
                    txt = "".join(cell.itertext()).strip()
                    r.append(txt)
            if any(r):
                rows.append(r)
    return rows


def _extract_pdf_rows(content_bytes: bytes) -> list[list]:
    """
    Extract structured 2D table rows from Tally Godown/Stock Summary PDFs (1 or multi-page)
    as well as 2-column Stock Report PDFs ('stock as on 19 dec') using exact pypdf coordinates.
    """
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content_bytes))
    pages_lines: list[tuple[float, list[dict]]] = []

    for page in reader.pages:
        pw = float(page.mediabox.width or 600.0)
        frags = []

        def visitor(txt, cm, tm, font_dict, font_size):
            if not txt or not txt.strip():
                return
            t = re.sub(r"\s+", " ", txt).strip()
            # Apply 2D CTM to text matrix origin
            px = float(cm[0] * tm[4] + cm[2] * tm[5] + cm[4])
            py = float(cm[1] * tm[4] + cm[3] * tm[5] + cm[5])
            scale_x = abs(float(cm[0] * tm[0] + cm[2] * tm[1])) or 1.0
            eff_fsz = min(28.0, max(4.5, scale_x * float(font_size or 8.0)))
            w = max(len(t) * eff_fsz * 0.46, 4.0)
            frags.append({
                "x": px,
                "y": py,
                "w": w,
                "x_end": px + w,
                "x_mid": px + w * 0.5,
                "fsz": eff_fsz,
                "txt": t,
            })

        page.extract_text(visitor_text=visitor)
        if not frags:
            continue

        # Sort top-to-bottom (descending Y), then left-to-right
        frags.sort(key=lambda f: (-f["y"], f["x"]))
        y_lines: list[dict] = []
        for f in frags:
            tol = max(2.8, f["fsz"] * 0.35)
            if y_lines and abs(f["y"] - y_lines[-1]["y"]) <= tol:
                y_lines[-1]["frags"].append(f)
            else:
                y_lines.append({"y": f["y"], "frags": [f]})

        # Merge horizontally adjacent fragments belonging to the same table cell
        merged_lines: list[dict] = []
        for ln in y_lines:
            ln["frags"].sort(key=lambda f: f["x"])
            cells = []
            for f in ln["frags"]:
                if cells:
                    prev = cells[-1]
                    gap = f["x"] - prev["x_end"]
                    gap_thresh = max(5.5, min(prev["fsz"], f["fsz"]) * 0.72)
                    # Don't merge two independent pure numbers unless unit label
                    both_nums = (_parse_tally_number(prev["txt"]) is not None) and (_parse_tally_number(f["txt"]) is not None)
                    if gap <= gap_thresh and not both_nums:
                        prev["txt"] = f"{prev['txt']} {f['txt']}".strip()
                        prev["x_end"] = max(prev["x_end"], f["x_end"])
                        prev["w"] = prev["x_end"] - prev["x"]
                        prev["x_mid"] = prev["x"] + prev["w"] * 0.5
                        continue
                cells.append(dict(f))
            merged_lines.append({"y": ln["y"], "cells": cells})

        pages_lines.append((pw, merged_lines))

    if not pages_lines:
        return []

    # Check Mode 1: 2-column parallel Stock Report PDF (left item+qty AND right item+qty on same Y)
    p0_w, p0_lines = pages_lines[0]
    max_x_seen = max((c["x_end"] for _, lines in pages_lines for ln in lines for c in ln["cells"]), default=p0_w)
    eff_w = max(p0_w, max_x_seen)
    mid_x = eff_w * 0.48

    two_col_hits = 0
    for ln in p0_lines:
        left_c = [c for c in ln["cells"] if c["x_mid"] < mid_x]
        right_c = [c for c in ln["cells"] if c["x_mid"] >= mid_x]
        has_left = len(left_c) >= 2 and _parse_tally_number(left_c[-1]["txt"]) is not None and _parse_tally_number(left_c[0]["txt"]) is None
        has_right = len(right_c) >= 2 and _parse_tally_number(right_c[-1]["txt"]) is not None and _parse_tally_number(right_c[0]["txt"]) is None
        if has_left and has_right:
            two_col_hits += 1

    if two_col_hits >= 4:
        out_rows: list[list] = []
        # Preserve top title/date rows before first data item
        for ln in p0_lines[:6]:
            txt_join = " ".join(c["txt"] for c in ln["cells"])
            if re.search(r"(stock\s+as\s+o[nf]|as\s+o[nf]|\d{1,2}[-/\s]+[a-zA-Z]{3})", txt_join, re.I) and _parse_tally_number(ln["cells"][-1]["txt"]) is None:
                out_rows.append([txt_join])
                break
        out_rows.append(["Particulars", "Closing Stock"])
        left_rows, right_rows = [], []
        for pw_i, lines in pages_lines:
            split_x = max(pw_i, eff_w) * 0.48
            for ln in lines:
                lc = [c for c in ln["cells"] if c["x_mid"] < split_x]
                rc = [c for c in ln["cells"] if c["x_mid"] >= split_x]
                if len(lc) >= 2 and _parse_tally_number(lc[-1]["txt"]) is not None and _parse_tally_number(lc[0]["txt"]) is None:
                    left_rows.append([" ".join(c["txt"] for c in lc[:-1]), lc[-1]["txt"]])
                if len(rc) >= 2 and _parse_tally_number(rc[-1]["txt"]) is not None and _parse_tally_number(rc[0]["txt"]) is None:
                    right_rows.append([" ".join(c["txt"] for c in rc[:-1]), rc[-1]["txt"]])
        out_rows.extend(left_rows)
        out_rows.extend(right_rows)
        return out_rows

    # Mode 2: Multi-column Tally Godown Summary / Stock Summary / General PDF table
    # Find header anchor row on page 1
    leaf_kw = ("quantity", "qty", "alt. units", "(alt", "rate", "value")
    grp_kw = ("inwards", "outwards", "closing", "opening")
    part_line_idx = None
    leaf_line_idx = None

    for idx, ln in enumerate(p0_lines[:30]):
        row_txt = " ".join(c["txt"].lower() for c in ln["cells"])
        if part_line_idx is None and any(k in row_txt for k in ("particular", "stock item", "item name", "description")):
            part_line_idx = idx
        if any(k in row_txt for k in leaf_kw) and len(ln["cells"]) >= 2:
            leaf_line_idx = idx
            if part_line_idx is not None and idx >= part_line_idx:
                break

    if leaf_line_idx is not None:
        anchor_cells = p0_lines[leaf_line_idx]["cells"]
        # Ensure column 0 covers Particulars on the left
        anchors: list[float] = []
        first_c_txt = anchor_cells[0]["txt"].lower()
        if any(k in first_c_txt for k in ("particular", "item", "product", "description")):
            anchors = [c["x_mid"] for c in anchor_cells]
        else:
            anchors = [min((c["x"] for ln in p0_lines[max(0, (part_line_idx or 0)):leaf_line_idx + 1] for c in ln["cells"]), default=30.0) + 40.0]
            anchors.extend(c["x_mid"] for c in anchor_cells)

        # Dedupe strictly increasing anchors
        clean_anchors = []
        for ax in sorted(anchors):
            if not clean_anchors or ax - clean_anchors[-1] > 8.0:
                clean_anchors.append(ax)
        anchors = clean_anchors
        # Col 0 split boundary sits right before col 1's left space
        col0_end = (anchors[0] + anchors[1]) * 0.5 if len(anchors) >= 2 else eff_w * 0.4
        num_anchors = anchors[1:] if len(anchors) >= 2 else []

        def assign_col(cell: dict) -> int:
            if not num_anchors:
                return 0
            # Particulars/group text on far left -> col 0
            if cell["x"] < col0_end - 18.0 and _parse_tally_number(cell["txt"]) is None:
                return 0
            if cell["x_mid"] < col0_end and _parse_tally_number(cell["txt"]) is None:
                return 0
            # Pick numeric column anchor closest to cell center / right edge
            ref_x = cell["x_mid"] if len(cell["txt"]) > 4 else cell["x_end"]
            best_i = 0
            best_d = abs(ref_x - anchors[0])
            for idx_a, ax in enumerate(anchors):
                d = min(abs(cell["x_mid"] - ax), abs(cell["x_end"] - ax))
                if idx_a == 0 and _parse_tally_number(cell["txt"]) is not None and len(anchors) > 1:
                    continue
                if d < best_d:
                    best_d = d
                    best_i = idx_a
            return best_i

        rows_matrix: list[list] = []
        n_cols = len(anchors)
        for p_idx, (_, lines) in enumerate(pages_lines):
            start_ln = 0
            if p_idx > 0:
                # Skip repeated page-top banners & header rows on pages 2..N
                for idx, ln in enumerate(lines[:25]):
                    rtxt = " ".join(c["txt"].lower() for c in ln["cells"])
                    if any(k in rtxt for k in leaf_kw) or "particular" in rtxt or "continued" in rtxt:
                        start_ln = idx + 1
            for ln in lines[start_ln:]:
                rtxt_low = " ".join(c["txt"].lower() for c in ln["cells"]).strip()
                if p_idx > 0 and ("brought forward" in rtxt_low or "carried over" in rtxt_low or rtxt_low.startswith("page ")):
                    continue
                row_arr = [None] * n_cols
                for c in ln["cells"]:
                    ci = assign_col(c)
                    row_arr[ci] = f"{row_arr[ci]} {c['txt']}".strip() if row_arr[ci] else c["txt"]
                if any(v is not None for v in row_arr):
                    rows_matrix.append(row_arr)
        return rows_matrix

    # Generic fallback for simple PDFs without Tally multi-col leaf headers
    return [[c["txt"] for c in ln["cells"]] for _, lines in pages_lines for ln in lines if ln["cells"]]


def _read_raw_rows(filename: str, content_bytes: bytes) -> list[list]:
    """Read raw tabular rows from .xlsx, zip-.xls, HTML-.xls, XML-.xls, BIFF-.xls, .pdf, or .csv/.tsv."""
    lower = (filename or "").lower()
    if lower.endswith(".pdf") or content_bytes[:5] == b"%PDF-":
        return _extract_pdf_rows(content_bytes)

    if lower.endswith(".csv") or lower.endswith(".tsv"):
        text = content_bytes.decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",\t;") if text.strip() else csv.excel
        return list(csv.reader(io.StringIO(text), dialect))

    # 1. OpenXML (.xlsx or zip-based .xls)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content_bytes), data_only=True)
        ws = wb[wb.sheetnames[0]]
        return [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)] for r in range(1, ws.max_row + 1)]
    except Exception:
        pass

    # 2. HTML / SpreadsheetML XML (common Tally .xls export formats)
    head_txt = content_bytes[:4096].decode("utf-8-sig", errors="ignore").lower()
    if "<table" in head_txt or "<html" in head_txt:
        return _extract_html_table_rows(content_bytes.decode("utf-8-sig", errors="replace"))
    if "<?xml" in head_txt or "<workbook" in head_txt:
        return _extract_xml_ss_rows(content_bytes.decode("utf-8-sig", errors="replace"))

    # 3. Legacy binary BIFF .xls via xlrd
    import xlrd
    book = xlrd.open_workbook(file_contents=content_bytes)
    sheet = book.sheet_by_index(0)
    return [[sheet.cell_value(r, c) for c in range(sheet.ncols)] for r in range(sheet.nrows)]


def _parse_date_token(tok: str) -> datetime.date | None:
    m = re.match(r"^(\d{1,2})[-/\s]+([A-Za-z]{3,9})[-/\s]+(\d{2,4})$", (tok or "").strip())
    if not m:
        return None
    day = int(m.group(1))
    mon = MONTH_MAP.get(m.group(2)[:3].lower())
    yr = int(m.group(3))
    if yr < 100:
        yr += 2000
    if not mon:
        return None
    try:
        return datetime.date(yr, mon, day)
    except ValueError:
        return None


def _ist_today() -> datetime.date:
    """Return current calendar date in IST (UTC+5:30)."""
    return (datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).date()


def _extract_date_from_filename(filename: str) -> datetime.date | None:
    """Extract an explicit date token like '10-12-26', '10_Dec_26', or '30-11-2026' from filename."""
    s = str(filename or "")
    m = re.search(r"(?:^|[^0-9])(\d{1,2})[-_.\s]+([A-Za-z]{3,9}|\d{1,2})[-_.\s]+(\d{2,4})(?:[^0-9]|$)", s)
    if not m:
        return None
    d_tok, m_tok, y_tok = m.group(1), m.group(2), m.group(3)
    if m_tok.isdigit():
        try:
            day = int(d_tok)
            mon = int(m_tok)
            yr = int(y_tok)
            if yr < 100:
                yr += 2000
            return datetime.date(yr, mon, day)
        except ValueError:
            return None
    return _parse_date_token(f"{d_tok}-{m_tok}-{y_tok}")


def _extract_date_range_meta(raw_rows: list[list], filename: str = "") -> dict:
    """
    Detect Tally date range like '1-Nov-26 to 30-Nov-26' in top header rows.
    If Tally prints a future month-end date (e.g. '1-Dec-26 to 31-Dec-26' exported mid-month),
    prevent auto-filling future '31-Dec-26' as a full 31-day month and attach a warning.
    """
    today_ist = _ist_today()
    file_date = _extract_date_from_filename(filename)

    for row in raw_rows[:16]:
        for cell in row:
            s = str(cell or "").strip()
            m = re.search(r"(\d{1,2}[-/\s]+[A-Za-z]{3,9}[-/\s]+\d{2,4})\s+to\s+(\d{1,2}[-/\s]+[A-Za-z]{3,9}[-/\s]+\d{2,4})", s, re.I)
            if m:
                d1 = _parse_date_token(m.group(1))
                d2 = _parse_date_token(m.group(2))
                end_lbl = m.group(2).strip()
                same_month = bool(d1 and d2 and d2 >= d1 and d1.year == d2.year and d1.month == d2.month)
                raw_days = ((d2 - d1).days + 1) if (d1 and d2 and d2 >= d1) else None
                days = raw_days if (raw_days is not None and raw_days <= 31 and same_month) else None

                future_detected = bool(d2 and d2 > today_ist)
                effective_lbl = end_lbl
                warning = ""
                if future_detected:
                    cap_end = today_ist
                    if file_date and d1 <= file_date <= today_ist and file_date <= d2:
                        cap_end = file_date
                    elif d1 and d1 > today_ist:
                        cap_end = d2
                    effective_lbl = cap_end.strftime("%d-%b-%y")
                    if same_month and cap_end >= d1:
                        days = (cap_end - d1).days + 1
                    else:
                        days = None
                    warning = (
                        f"Tally header says '{s}' ({end_lbl} is in the future vs today {today_ist.strftime('%d-%b-%y')}). "
                        f"Adjusted default to '{effective_lbl}' ({days or 'auto'} days) — please verify the exact cutoff date!"
                    )
                return {
                    "period_label": effective_lbl,
                    "days": days,
                    "stock_as_of": effective_lbl,
                    "future_header_detected": future_detected,
                    "raw_date_range": s,
                    "header_warning": warning,
                }
    # Single date pattern fallback: 'stock as on 19 dec', 'as on 24-Dec-26', 'as of 10/12/2026'
    for row in raw_rows[:16]:
        for cell in row:
            s = str(cell or "").strip()
            m_as = re.search(r"(?:as\s+o[nf]|till|up\s*to)\s*[:\-]?\s*(\d{1,2}[-/\s]+[A-Za-z]{3,9}(?:[-/\s]+\d{2,4})?|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})", s, re.I)
            if m_as:
                tok = m_as.group(1).strip()
                dt = _parse_date_token(tok)
                if dt is None:
                    # Handle '19 dec' without year -> default to current IST year
                    m_ny = re.match(r"^(\d{1,2})[-/\s]+([A-Za-z]{3,9})$", tok)
                    if m_ny:
                        mon = MONTH_MAP.get(m_ny.group(2)[:3].lower())
                        if mon:
                            try:
                                dt = datetime.date(today_ist.year, mon, int(m_ny.group(1)))
                            except ValueError:
                                dt = None
                    elif re.match(r"^\d{1,2}[-/]\d{1,2}[-/]\d{2,4}$", tok):
                        dt = _extract_date_from_filename(tok)
                if dt:
                    fut = dt > today_ist
                    cap = today_ist if fut else dt
                    lbl = cap.strftime("%d-%b-%y")
                    return {
                        "period_label": lbl,
                        "days": cap.day if fut else None,
                        "stock_as_of": lbl,
                        "future_header_detected": fut,
                        "raw_date_range": s,
                        "header_warning": f"Header date '{s}' is in the future vs today {today_ist.strftime('%d-%b-%y')}." if fut else "",
                    }

    if file_date and file_date <= today_ist:
        lbl = file_date.strftime("%d-%b-%y")
        return {
            "period_label": lbl,
            "days": file_date.day,
            "stock_as_of": lbl,
            "future_header_detected": False,
            "raw_date_range": "",
            "header_warning": "",
        }
    return {
        "period_label": "",
        "days": None,
        "stock_as_of": "",
        "future_header_detected": False,
        "raw_date_range": "",
        "header_warning": "",
    }


def _parse_raw_rows_for_target(raw_rows: list[list], target_type: str = "auto") -> tuple[list[dict], str]:
    """
    Extract {sr, name, qty} rows from raw_rows for target_type ('outward', 'stock', or 'auto').
    Supports 1-row, 2-row, and 3-row Tally headers (e.g. Particulars -> Inwards/Outwards/Closing -> Quantity/(Alt. Units)/Rate/Value).
    Always prefers '(Alt. Units)' (Sheets) over Sq. Meters 'Quantity' when present.
    """
    rows_out = []
    name_col = None
    sr_col = None
    header_row_idx = None

    for r_idx, row in enumerate(raw_rows[:25]):
        for c_idx, cell in enumerate(row):
            s = str(cell or "").strip().lower()
            if any(k in s for k in ["particular", "stock item", "item name", "product", "description", "material"]):
                name_col = c_idx
                header_row_idx = r_idx
                break
        if name_col is not None:
            for c_idx, cell in enumerate(row):
                s = str(cell or "").strip().lower()
                if s in ("sr", "sr.", "sr no", "s.no", "no", "#"):
                    sr_col = c_idx
            break

    qty_col = None
    detected_col_label = ""
    start_idx = 0

    if name_col is not None and header_row_idx is not None:
        # Inspect up to 3 rows (header_row_idx, +1, +2) for Tally 2-row or 3-row multi-level headers
        r0 = raw_rows[header_row_idx]
        r1 = raw_rows[header_row_idx + 1] if (header_row_idx + 1) < len(raw_rows) else []
        r2 = raw_rows[header_row_idx + 2] if (header_row_idx + 2) < len(raw_rows) else []

        r1_txt = " ".join(str(x or "").lower() for x in r1)
        r2_txt = " ".join(str(x or "").lower() for x in r2)
        leaf_kw = ("quantity", "qty", "rate", "value", "amount", "alt. units", "(alt")
        grp_kw = ("inward", "outward", "closing", "opening")

        if any(k in r2_txt for k in leaf_kw) and any(k in r1_txt for k in grp_kw):
            # 3-row Tally Godown Summary header (Particulars -> Inwards/Outwards/Closing -> Quantity/(Alt. Units)/Rate/Value)
            group_row = r1
            leaf_row = r2
            start_idx = header_row_idx + 3
        elif any(k in r1_txt for k in leaf_kw) or any(k in r1_txt for k in grp_kw):
            group_row = r0
            leaf_row = r1
            start_idx = header_row_idx + 2
        else:
            group_row = r0
            leaf_row = r0
            start_idx = header_row_idx + 1

        max_cols = max(len(r0), len(r1), len(r2), 1)
        # Forward-fill group labels across merged/spanned columns
        group_labels = []
        last_grp = ""
        for c in range(max_cols):
            val = str(group_row[c] if c < len(group_row) and group_row[c] is not None else "").strip()
            if val and "particular" not in val.lower() and not re.search(r"\bto\b", val.lower()):
                last_grp = val
            group_labels.append(last_grp)

        # Check if sheet uses (Alt. Units) for sheets
        sheet_has_alt = any(
            "alt" in str((leaf_row[c] if c < len(leaf_row) else "") or "").lower()
            for c in range(max_cols)
        )

        best_score = -1
        for c in range(max_cols):
            if c == name_col or c == sr_col:
                continue
            top_lbl = str(r0[c] if c < len(r0) and r0[c] is not None else "").strip()
            grp_lbl = group_labels[c]
            leaf_lbl = str(leaf_row[c] if c < len(leaf_row) and leaf_row[c] is not None else "").strip()
            combined = f"{grp_lbl} {top_lbl} {leaf_lbl}".strip().lower()
            if not combined:
                continue
            # Never pick Rate / Value / Amount / Opening / Inwards columns
            if any(bad in combined for bad in ["rate", "value", "amount", "val.", "price", "opening"]):
                continue
            if "inward" in combined and "outward" not in combined:
                continue

            is_alt = "alt" in combined or "sheet" in combined
            is_qty = is_alt or any(q in combined for q in ["qty", "quantity", "units", "nos", "pcs"])
            is_outward = any(o in combined for o in ["outward", "issued", "sales", "dispatch"])
            is_closing = any(cl in combined for cl in ["closing", "current stock", "stock on hand", "closing stock", "balance"])

            score = 0
            if target_type == "outward":
                if is_outward and (is_qty or leaf_row is r0):
                    score = 120
                elif is_outward:
                    score = 90
                elif is_qty and not is_closing:
                    score = 60
                elif "total" in combined and "grand" not in combined:
                    score = 40
            elif target_type == "stock":
                if is_closing and (is_qty or leaf_row is r0):
                    score = 120
                elif is_closing:
                    score = 90
                elif "stock" in combined and not is_outward:
                    score = 80
                elif is_qty and not is_outward:
                    score = 60
                elif "balance" in combined:
                    score = 50
            else:
                if (is_outward or is_closing or "stock" in combined) and (is_qty or leaf_row is r0):
                    score = 100
                elif is_qty:
                    score = 70
                elif any(k in combined for k in ["outward", "stock", "closing", "balance", "total"]):
                    score = 50

            if score <= 0:
                continue

            # CRITICAL: Mehta Impex tracks sheets in (Alt. Units), NOT Square Meters in Quantity!
            if sheet_has_alt:
                if is_alt:
                    score += 150
                elif "quantity" in leaf_lbl.lower() or "qty" in leaf_lbl.lower():
                    score -= 40

            if score > best_score:
                best_score = score
                qty_col = c
                if leaf_lbl and grp_lbl and grp_lbl.lower() != leaf_lbl.lower():
                    detected_col_label = f"{grp_lbl} — {leaf_lbl}"
                else:
                    detected_col_label = leaf_lbl or grp_lbl or top_lbl

    # Fallback if simple 2-column (Name, Qty) or 3-column (SR, Name, Qty) when no Tally header row was found
    if name_col is None:
        for r_idx, row in enumerate(raw_rows):
            non_empty = [(c, v) for c, v in enumerate(row) if v is not None and str(v).strip() != ""]
            if len(non_empty) >= 2 and _parse_tally_number(non_empty[-1][1]) is not None:
                qty_col = non_empty[-1][0]
                if len(non_empty) >= 3 and str(non_empty[0][1]).strip().isdigit():
                    sr_col = non_empty[0][0]
                    name_col = non_empty[1][0]
                else:
                    name_col = non_empty[0][0]
                start_idx = r_idx
                detected_col_label = "Auto-detected Qty"
                break

    if name_col is None or qty_col is None:
        return [], ""

    skip_names = {
        "total", "grand total", "particulars", "(alt. units)", "alt. units",
        "closing balance", "outwards", "inwards", "opening balance", "stock summary",
        "godown summary", "primary", "clear", "mirror", "figured", "reflective", "tinted", "deco",
    }
    for row in raw_rows[start_idx:]:
        if name_col >= len(row):
            continue
        raw_name = row[name_col]
        if raw_name is None or str(raw_name).strip() == "":
            continue
        name_str = re.sub(r"\s+", " ", str(raw_name)).strip()
        low_name = name_str.lower()
        if low_name in skip_names or low_name.startswith("grand total"):
            continue
        raw_qty = row[qty_col] if qty_col < len(row) else None
        qty = _parse_tally_number(raw_qty)
        if qty is None:
            # Blank (Alt. Units) for an active/discontinued item row means 0 sheets
            # (even when Sq. Meters has tiny -0.01 / 0.04 residuals or row is empty)
            qty = 0.0
        sr_val = row[sr_col] if (sr_col is not None and sr_col < len(row)) else None
        rows_out.append({
            "sr": sr_val,
            "name": name_str,
            "qty": int(qty) if qty == int(qty) else round(qty, 2),
        })
    return rows_out, detected_col_label


def parse_tabular_upload(filename: str, content_bytes: bytes, target_type: str = "auto", return_meta: bool = False):
    """Parse an uploaded Tally/Excel/CSV file into rows of {sr, name, qty}."""
    raw_rows = _read_raw_rows(filename, content_bytes)
    rows_out, col_lbl = _parse_raw_rows_for_target(raw_rows, target_type=target_type)
    return (rows_out, col_lbl) if return_meta else rows_out


def parse_tally_combined(filename: str, content_bytes: bytes) -> dict:
    """
    Smart all-in-one file parser: automatically detects whether the uploaded file is:
      - 'combined': Tally Godown Summary with BOTH Outwards & Closing Balance (Alt. Units)
      - 'stock_only': Closing Balance / Current Stock file only (no Outwards)
      - 'outward_only': Monthly Outward file only (no Closing Balance)
      - 'ambiguous': Simple 2-column (Item, Qty) sheet where user selects Stock vs Outward
    """
    raw_rows = _read_raw_rows(filename, content_bytes)
    date_meta = _extract_date_range_meta(raw_rows, filename=filename)
    outward_rows, out_col = _parse_raw_rows_for_target(raw_rows, target_type="outward")
    stock_rows, stk_col = _parse_raw_rows_for_target(raw_rows, target_type="stock")

    fallback_rows = []
    fn_low = (filename or "").lower()
    top_txt = " ".join(str(c or "") for row in raw_rows[:12] for c in row).lower()
    out_kw = any(k in fn_low or k in top_txt for k in ("outward", "sales", "dispatch", "issued"))
    stk_kw = any(k in fn_low or k in top_txt for k in ("closing", "current stock", "stock as", "as on", "balance", "stock"))

    is_generic_both = (out_col == "Auto-detected Qty" and stk_col == "Auto-detected Qty")
    if is_generic_both:
        if out_kw and not stk_kw:
            detected_kind = "outward_only"
            stock_rows, stk_col = [], ""
        elif stk_kw:
            detected_kind = "stock_only"
            outward_rows, out_col = [], ""
        else:
            detected_kind = "ambiguous"
            fallback_rows = list(outward_rows)
            outward_rows, out_col = [], ""
            stock_rows, stk_col = [], ""
    elif outward_rows and stock_rows:
        # Check if an unlabeled 1-col header caused both targets to pick the same generic Qty column
        out_explicit = any(k in out_col.lower() for k in ("outward", "sales", "issued", "dispatch"))
        stk_explicit = any(k in stk_col.lower() for k in ("closing", "stock", "balance"))
        if out_col == stk_col and not (out_explicit and stk_explicit):
            if out_explicit or (out_kw and not stk_kw):
                detected_kind = "outward_only"
                stock_rows, stk_col = [], ""
            elif stk_explicit or stk_kw:
                detected_kind = "stock_only"
                outward_rows, out_col = [], ""
            else:
                detected_kind = "ambiguous"
                fallback_rows = list(outward_rows)
                outward_rows, out_col = [], ""
                stock_rows, stk_col = [], ""
        else:
            detected_kind = "combined"
    elif outward_rows:
        detected_kind = "outward_only"
    elif stock_rows:
        detected_kind = "stock_only"
    else:
        detected_kind = "empty"

    return {
        "detected_kind": detected_kind,
        "fallback_rows": fallback_rows,
        "period_label": date_meta["period_label"],
        "days": date_meta["days"],
        "stock_as_of": date_meta["stock_as_of"],
        "future_header_detected": date_meta["future_header_detected"],
        "raw_date_range": date_meta["raw_date_range"],
        "header_warning": date_meta["header_warning"],
        "outward_col": out_col,
        "stock_col": stk_col,
        "outward_rows": outward_rows,
        "stock_rows": stock_rows,
        "total_outward_sheets": round(sum(r["qty"] for r in outward_rows), 2),
        "total_stock_sheets": round(sum(r["qty"] for r in stock_rows), 2),
    }


def build_upload_report(store: dict) -> dict:
    """Compute concise post-upload analysis report (KPIs, top refills, dead/stagnant summary)."""
    analysis = analyze_store(store, mode="smart")
    urgent = sorted(
        [x for x in analysis["items"] if x["status"] in ("OUT_OF_STOCK", "CRITICAL_LOW", "REORDER_SOON")],
        key=lambda x: (x["days_cover"], -x["refill_1_5m"]),
    )[:8]
    return {
        "kpis": analysis["kpis"],
        "stock_as_of": analysis["stock_as_of"],
        "outward_updated_till": analysis.get("outward_updated_till", ""),
        "total_equiv_months": analysis["total_equiv_months"],
        "top_refills": [
            {
                "name": x["name"],
                "category": x["category"],
                "current_stock": x["current_stock"],
                "avg_1m": x["avg_1m"],
                "days_cover": x["days_cover"],
                "refill_1_5m": x["refill_1_5m"],
                "status_label": x["status_label"],
            }
            for x in urgent
        ],
    }


def add_monthly_outward(store: dict, period_label: str, days: int | None, entries: list[dict], replace_existing: bool = True) -> dict:
    """Add or update a monthly outward period in the store."""
    periods = store["periods"]
    prev_y = periods[-1]["year"] if periods else None
    prev_m = periods[-1]["month"] if periods else None
    p_meta = parse_period_header(period_label, prev_y, prev_m)
    if days is not None and days > 0:
        p_meta["days"] = int(days)
        p_meta["is_partial"] = p_meta["days"] < p_meta["full_month_days"]
        p_meta["month_fraction"] = round(p_meta["days"] / p_meta["full_month_days"], 4)

    # Check if period label, id, or same (year, month) already exists (e.g. replacing partial 21-NOV with full 30-Nov-26)
    existing_idx = None
    old_pid = None
    for idx, p in enumerate(periods):
        same_ym = (p.get("year") == p_meta.get("year") and p.get("month") == p_meta.get("month"))
        if p["id"] == p_meta["id"] or p["label"].strip().lower() == p_meta["label"].strip().lower() or (replace_existing and same_ym):
            existing_idx = idx
            old_pid = p["id"]
            if old_pid != p_meta["id"]:
                for it in store.get("items", []):
                    if old_pid in it.get("outward", {}):
                        val = it["outward"].pop(old_pid)
                        it["outward"].setdefault(p_meta["id"], val)
            break

    if existing_idx is not None:
        if replace_existing:
            periods[existing_idx] = p_meta
            periods.sort(key=lambda p: (int(p.get("year", 0)), int(p.get("month", 0)), int(p.get("days", 0))))
    else:
        periods.append(p_meta)
        periods.sort(key=lambda p: (int(p.get("year", 0)), int(p.get("month", 0)), int(p.get("days", 0))))

    pid = p_meta["id"]
    items = store["items"]
    matched = 0
    added_new = 0
    new_items_detail = []

    if replace_existing:
        for it in items:
            it["outward"][pid] = 0

    for entry in entries:
        qty = safe_num(entry.get("qty", 0), min_val=0.0)
        idx = _match_item_index(items, entry.get("name", ""), entry.get("sr"))
        if idx is not None:
            if replace_existing:
                items[idx]["outward"][pid] = qty
            else:
                cur = float(items[idx]["outward"].get(pid, 0) or 0)
                items[idx]["outward"][pid] = safe_num(cur + qty, min_val=0.0)
            matched += 1
        else:
            name_str = re.sub(r"\s+", " ", str(entry.get("name", "")).strip())
            if not name_str:
                continue
            meta = classify_item(name_str)
            kind = _classify_new_addition(items, meta)
            next_sr = max([it["sr"] for it in items], default=0) + 1
            items.append({
                "sr": next_sr,
                "name": name_str,
                "category": meta["category"],
                "thickness": meta["thickness"],
                "size": meta["size"],
                "family": meta["family"],
                "brand": meta["brand"],
                "discontinued": meta["discontinued"],
                "outward": {pid: qty},
                "current_stock": 0,
                "notes": f"Added ({kind}) via monthly outward import",
            })
            added_new += 1
            new_items_detail.append({
                "name": name_str,
                "category": meta["category"],
                "size": meta["size"],
                "kind": kind,
                "qty": qty,
            })

    save_store(store)
    return {
        "period": p_meta,
        "matched": matched,
        "added_new": added_new,
        "new_items_detail": new_items_detail,
        "report": build_upload_report(store),
    }


def is_future_date_label(label: str) -> tuple[bool, datetime.date | None, datetime.date]:
    """Check whether a period/stock date label resolves strictly after today's IST date."""
    today_ist = _ist_today()
    d = _parse_date_token(str(label or "").strip())
    return (bool(d and d > today_ist), d, today_ist)


def relabel_period(
    store: dict,
    old_period_id: str,
    new_label: str,
    new_days: int | None = None,
    new_stock_as_of: str | None = None,
) -> dict:
    """Correct a saved period's label/days (and optionally stock_as_of) while preserving outward data."""
    periods = store.get("periods", [])
    target_idx = next(
        (i for i, p in enumerate(periods) if p.get("id") == old_period_id or p.get("label", "").lower() == old_period_id.lower()),
        None,
    )
    if target_idx is None:
        raise ValueError(f"Period '{old_period_id}' not found")

    old_p = periods[target_idx]
    old_pid = old_p["id"]
    p_meta = parse_period_header(new_label, old_p.get("year"), old_p.get("month"))
    if new_days is not None and int(new_days) > 0:
        p_meta["days"] = int(new_days)
        p_meta["is_partial"] = p_meta["days"] < p_meta["full_month_days"]
        p_meta["month_fraction"] = round(p_meta["days"] / p_meta["full_month_days"], 4)

    new_pid = p_meta["id"]
    if old_pid != new_pid:
        for it in store.get("items", []):
            out = it.get("outward", {})
            if old_pid in out:
                val = out.pop(old_pid)
                out[new_pid] = val

    periods[target_idx] = p_meta
    periods.sort(key=lambda p: (int(p.get("year", 0)), int(p.get("month", 0)), int(p.get("days", 0))))
    if new_stock_as_of:
        store["stock_as_of"] = new_stock_as_of.strip()

    save_store(store)
    return {
        "old_period": old_p,
        "new_period": p_meta,
        "stock_as_of": store.get("stock_as_of", ""),
        "report": build_upload_report(store),
    }


def update_current_stock(store: dict, stock_as_of: str, entries: list[dict], zero_missing: bool = False) -> dict:
    """Update latest current stock snapshot across matching items."""
    items = store["items"]
    matched = 0
    added_new = 0
    new_items_detail = []

    if zero_missing:
        for it in items:
            it["current_stock"] = 0

    for entry in entries:
        qty = safe_num(entry.get("qty", 0), min_val=0.0)
        idx = _match_item_index(items, entry.get("name", ""), entry.get("sr"))
        if idx is not None:
            items[idx]["current_stock"] = qty
            matched += 1
        else:
            name_str = re.sub(r"\s+", " ", str(entry.get("name", "")).strip())
            if not name_str:
                continue
            meta = classify_item(name_str)
            kind = _classify_new_addition(items, meta)
            next_sr = max([it["sr"] for it in items], default=0) + 1
            items.append({
                "sr": next_sr,
                "name": name_str,
                "category": meta["category"],
                "thickness": meta["thickness"],
                "size": meta["size"],
                "family": meta["family"],
                "brand": meta["brand"],
                "discontinued": meta["discontinued"],
                "outward": {},
                "current_stock": qty,
                "notes": f"Added ({kind}) via stock snapshot import",
            })
            added_new += 1
            new_items_detail.append({
                "name": name_str,
                "category": meta["category"],
                "size": meta["size"],
                "kind": kind,
                "qty": qty,
            })

    if stock_as_of:
        store["stock_as_of"] = stock_as_of.strip()

    save_store(store)
    return {
        "stock_as_of": store["stock_as_of"],
        "matched": matched,
        "added_new": added_new,
        "new_items_detail": new_items_detail,
        "report": build_upload_report(store),
    }


def export_corrected_excel(store: dict, mode: str = "smart") -> bytes:
    """Generate a professionally formatted .xlsx report with live corrected Excel formulas."""
    analysis = analyze_store(store, mode=mode)
    periods = analysis["periods"]
    items = analysis["items"]

    wb = openpyxl.Workbook()

    # Palette
    navy_fill = PatternFill("solid", fgColor="1E293B")
    slate_fill = PatternFill("solid", fgColor="334155")
    sub_fill = PatternFill("solid", fgColor="F1F5F9")
    red_fill = PatternFill("solid", fgColor="FEE2E2")
    amber_fill = PatternFill("solid", fgColor="FEF3C7")
    green_fill = PatternFill("solid", fgColor="DCFCE7")
    gray_fill = PatternFill("solid", fgColor="E2E8F0")
    purple_fill = PatternFill("solid", fgColor="EDE9FE")

    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    reg_font = Font(name="Calibri", size=10, color="1E293B")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # --- Sheet 1: GLASS (Live Corrected Formulas) ---
    ws = wb.active
    ws.title = "GLASS_Corrected"
    ws.freeze_panes = "C5"

    num_p = len(periods)
    first_p_col = 4  # D (A=SR, B=Particulars, C=Category)
    last_p_col = first_p_col + num_p - 1
    first_p_ltr = get_column_letter(first_p_col)
    last_p_ltr = get_column_letter(last_p_col)

    stk_col = last_p_col + 1
    tot_col = stk_col + 1
    avg1m_col = tot_col + 1
    rec3m_col = avg1m_col + 1
    avg15m_col = rec3m_col + 1
    avg15d_col = avg15m_col + 1
    req15m_col = avg15d_col + 1
    req15d_col = req15m_col + 1
    bal15m_col = req15d_col + 1
    cover_col = bal15m_col + 1
    status_col = cover_col + 1

    stk_ltr = get_column_letter(stk_col)
    tot_ltr = get_column_letter(tot_col)
    avg1m_ltr = get_column_letter(avg1m_col)
    rec3m_ltr = get_column_letter(rec3m_col)
    avg15m_ltr = get_column_letter(avg15m_col)
    avg15d_ltr = get_column_letter(avg15d_col)
    req15m_ltr = get_column_letter(req15m_col)
    req15d_ltr = get_column_letter(req15d_col)

    outward_till = analysis.get("outward_updated_till") or (periods[-1]["label"] if periods else "Latest")
    ws["B1"] = f"{analysis['company']} — STOCK ANALYSIS (Current Stock: {analysis['stock_as_of']} | Inward/Outward till: {outward_till})"
    ws["B1"].font = title_font
    ws["B2"] = f"Outward Updated Till: {outward_till} | Total Calendar Months: {analysis['total_equiv_months']} ({analysis['total_days']} days) | Partial months weighted accurately"
    ws["B2"].font = Font(name="Calibri", size=10, italic=True, color="475569")

    # Row 3: month weight fractions for transparent Excel formulas!
    ws.cell(3, 2, "Month Weight (1.0 = Full Month)").font = Font(name="Calibri", size=9, italic=True, color="64748B")
    for idx, p in enumerate(periods):
        c = ws.cell(3, first_p_col + idx, p["month_fraction"])
        c.font = Font(name="Calibri", size=9, bold=True, color="1D4ED8")
        c.number_format = "0.00"
        c.alignment = Alignment(horizontal="center")

    # Row 4: Headers
    headers = (
        ["SR.", "Particulars", "Category"]
        + [p["label"] for p in periods]
        + [
            f"Current Stock ({analysis['stock_as_of']})",
            "Total Outward",
            "1M Avg (Exact)",
            "Recent 3M Avg",
            "1.5M Demand",
            "15D Demand",
            "ORDER REQ (1.5M)",
            "URGENT ORDER (15D)",
            "Proj. Bal (1.5M)",
            "Cover (Days)",
            "Status",
        ]
    )
    for c_idx, h in enumerate(headers, 1):
        cell = ws.cell(4, c_idx, h)
        cell.font = hdr_font
        cell.fill = navy_fill if c_idx < req15m_col else slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws.row_dimensions[4].height = 30

    recent_start_col = max(first_p_col, last_p_col - 2)
    recent_start_ltr = get_column_letter(recent_start_col)
    recent6_start_col = max(first_p_col, last_p_col - 5)
    recent6_start_ltr = get_column_letter(recent6_start_col)

    for idx, it in enumerate(items):
        r = 5 + idx
        ws.cell(r, 1, it["sr"]).alignment = Alignment(horizontal="center")
        ws.cell(r, 2, _safe_excel_text(it["name"]))
        ws.cell(r, 3, _safe_excel_text(it["category"]))

        for p_idx, p in enumerate(periods):
            val = it["outward"].get(p["id"], 0)
            c = ws.cell(r, first_p_col + p_idx, val if val else 0)
            c.number_format = "#,##0"
            c.alignment = Alignment(horizontal="right")

        c_stk = ws.cell(r, stk_col, it["current_stock"])
        c_stk.number_format = "#,##0"
        c_stk.font = bold_font

        # Live Excel formulas referencing Row 3 month weights & selected mode!
        if num_p > 0:
            ws.cell(r, tot_col, f"=SUM({first_p_ltr}{r}:{last_p_ltr}{r})").number_format = "#,##0"
            ws.cell(r, avg1m_col, f"={tot_ltr}{r}/SUM(${first_p_ltr}$3:${last_p_ltr}$3)").number_format = "0.00"
            ws.cell(r, rec3m_col, f"=SUM({recent_start_ltr}{r}:{last_p_ltr}{r})/SUM(${recent_start_ltr}$3:${last_p_ltr}$3)").number_format = "0.00"
            if mode == "overall":
                demand_expr = f"{avg1m_ltr}{r}"
            elif mode == "recent":
                demand_expr = f"{rec3m_ltr}{r}"
            else:
                demand_expr = (
                    f"IF(OR(RIGHT(TRIM(B{r}),1)=\"X\",{tot_ltr}{r}=0,"
                    f"SUM({recent6_start_ltr}{r}:{last_p_ltr}{r})=0),0,MAX({avg1m_ltr}{r},{rec3m_ltr}{r}))"
                )
        else:
            ws.cell(r, tot_col, 0)
            ws.cell(r, avg1m_col, 0)
            ws.cell(r, rec3m_col, 0)
            demand_expr = "0"
        ws.cell(r, avg15m_col, f"={demand_expr}*1.5").number_format = "0.0"
        ws.cell(r, avg15d_col, f"={demand_expr}*0.5").number_format = "0.0"
        ws.cell(r, req15m_col, f"=MAX(0,ROUNDUP({avg15m_ltr}{r}-{stk_ltr}{r},0))").number_format = "#,##0"
        ws.cell(r, req15d_col, f"=MAX(0,ROUNDUP({avg15d_ltr}{r}-{stk_ltr}{r},0))").number_format = "#,##0"
        ws.cell(r, bal15m_col, f"={stk_ltr}{r}-{avg15m_ltr}{r}").number_format = "+0.0;-0.0;0.0"
        ws.cell(r, cover_col, f"=IF({demand_expr}>0,ROUND({stk_ltr}{r}/({demand_expr}/30),1),IF({stk_ltr}{r}>0,9999,0))").number_format = "0.0"
        ws.cell(r, status_col, it["status_label"])

        row_fill = None
        if it["status"] in ("CRITICAL_LOW", "OUT_OF_STOCK"):
            row_fill = red_fill
        elif it["status"] == "REORDER_SOON":
            row_fill = amber_fill
        elif it["status"] in ("DEAD_STOCK", "STAGNANT"):
            row_fill = purple_fill
        elif it["status"] == "DISCONTINUED":
            row_fill = gray_fill

        for c_idx in range(1, status_col + 1):
            cell = ws.cell(r, c_idx)
            cell.border = thin_border
            if c_idx != stk_col:
                cell.font = reg_font
            if row_fill:
                cell.fill = row_fill

    # Column widths
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 44
    ws.column_dimensions["C"].width = 24
    for c_idx in range(first_p_col, status_col + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 13
    ws.column_dimensions[get_column_letter(status_col)].width = 22

    # --- Sheet 2: Refill & Reorder Action List ---
    ws_ref = wb.create_sheet("Refill_Action_Plan")
    ws_ref["A1"] = f"MEHTA IMPEX — REFILL & RESTOCK ACTION PLAN (Current Stock: {analysis['stock_as_of']} | Inward/Outward till: {outward_till})"
    ws_ref["A1"].font = title_font
    ref_headers = [
        "Priority", "SR.", "Particulars", "Category", "Current Stock",
        "Overall 1M Avg", "Recent 3M Avg", "1.5M Demand", "Days Cover",
        "URGENT ORDER (15D)", "ORDER QTY (1.5M)", "ABC"
    ]
    for c_idx, h in enumerate(ref_headers, 1):
        c = ws_ref.cell(3, c_idx, h)
        c.font = hdr_font
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", wrap_text=True)
        c.border = thin_border

    refill_list = sorted(
        [x for x in items if x["status"] in ("CRITICAL_LOW", "OUT_OF_STOCK", "REORDER_SOON")],
        key=lambda x: (0 if x["status"] in ("CRITICAL_LOW", "OUT_OF_STOCK") else 1, -x["refill_1_5m"])
    )
    for idx, x in enumerate(refill_list, 4):
        vals = [
            x["status_label"], x["sr"], _safe_excel_text(x["name"]), _safe_excel_text(x["category"]), x["current_stock"],
            x["overall_1m_avg"], x["recent_1m_avg"], x["avg_1_5m"], x["days_cover"],
            x["refill_15d"], x["refill_1_5m"], x["abc_class"]
        ]
        fill = red_fill if x["status"] in ("CRITICAL_LOW", "OUT_OF_STOCK") else amber_fill
        for c_idx, v in enumerate(vals, 1):
            c = ws_ref.cell(idx, c_idx, v)
            c.border = thin_border
            c.fill = fill
            c.font = bold_font if c_idx in (1, 10, 11) else reg_font
    ws_ref.column_dimensions["A"].width = 22
    ws_ref.column_dimensions["C"].width = 44
    ws_ref.column_dimensions["D"].width = 24
    for col_ltr in ["B", "E", "F", "G", "H", "I", "J", "K", "L"]:
        ws_ref.column_dimensions[col_ltr].width = 15

    # --- Sheet 3: Dead & Stagnant Stock ---
    ws_dead = wb.create_sheet("Dead_&_Stagnant_Stock")
    ws_dead["A1"] = f"MEHTA IMPEX — DEAD, STAGNANT & OVERSTOCKED REPORT (Current Stock: {analysis['stock_as_of']} | Inward/Outward till: {outward_till})"
    ws_dead["A1"].font = title_font
    dead_headers = [
        "Status", "SR.", "Particulars", "Category", "Current Stock",
        f"Total Outward ({len(periods)} Periods)", "Last Active Month", "Months Idle", "Days Cover"
    ]
    for c_idx, h in enumerate(dead_headers, 1):
        c = ws_dead.cell(3, c_idx, h)
        c.font = hdr_font
        c.fill = slate_fill
        c.border = thin_border

    dead_list = sorted(
        [x for x in items if x["status"] in ("DEAD_STOCK", "STAGNANT", "OVERSTOCKED")],
        key=lambda x: -x["current_stock"]
    )
    for idx, x in enumerate(dead_list, 4):
        vals = [
            x["status_label"], x["sr"], _safe_excel_text(x["name"]), _safe_excel_text(x["category"]), x["current_stock"],
            x["total_outward"], x["last_sale_label"], x["months_since_last_sale"], x["days_cover"]
        ]
        fill = purple_fill if x["status"] in ("DEAD_STOCK", "STAGNANT") else green_fill
        for c_idx, v in enumerate(vals, 1):
            c = ws_dead.cell(idx, c_idx, v)
            c.border = thin_border
            c.fill = fill
            c.font = reg_font
    ws_dead.column_dimensions["A"].width = 24
    ws_dead.column_dimensions["C"].width = 44
    ws_dead.column_dimensions["D"].width = 24
    for col_ltr in ["B", "E", "F", "G", "H", "I"]:
        ws_dead.column_dimensions[col_ltr].width = 16

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
