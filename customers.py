from __future__ import annotations

import datetime
import io
import json
import os
import re
import sys
import threading
import uuid
from pathlib import Path

PYTHON_PACKAGES = "/Users/sparshmehta/.gemini/antigravity/scratch/python_packages"
if os.path.isdir(PYTHON_PACKAGES) and PYTHON_PACKAGES not in sys.path:
    sys.path.insert(0, PYTHON_PACKAGES)

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import auth

CUSTOMERS_PATH = auth.DATA_DIR / "customers_store.json"
DEFAULT_CUSTOMER_EXCEL = Path(
    "/Users/sparshmehta/.gemini/antigravity/brain/7fa0e374-c449-44ab-ab54-8c02a69c3029/.user_uploaded/media_1798625238709_2d7fea17.xlsx"
)

_SYNC_TIMER: threading.Timer | None = None
_SYNC_TIMER_LOCK = threading.Lock()


def ist_now() -> datetime.datetime:
    return datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)


def ist_today_str() -> str:
    return ist_now().strftime("%Y-%m-%d")


def format_ist_display(dt: datetime.datetime | None = None) -> str:
    dt = dt or ist_now()
    return dt.strftime("%d-%b-%y %I:%M %p")


def clean_str(val) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def clean_phone(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (int, float)):
        if float(val).is_integer():
            return str(int(val))
        return str(val)
    s = str(val).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return re.sub(r"\s+", " ", s)


def _normalize_city(city: str, area: str) -> str:
    c = clean_str(city).upper()
    a = clean_str(area).upper()
    if not c and a:
        c = a
    return c


def parse_customer_workbook(content_bytes: bytes, source_filename: str = "Customer_Master.xlsx") -> dict:
    """Parse Customer Master Excel containing 'Master Database' and optionally 'Non-Customers' sheets."""
    wb = openpyxl.load_workbook(io.BytesIO(content_bytes), data_only=True)
    sheet_names_low = {s.lower().strip(): s for s in wb.sheetnames}

    master_name = None
    for cand in ("master database", "customers", "customer database", "master"):
        if cand in sheet_names_low:
            master_name = sheet_names_low[cand]
            break
    if not master_name and wb.sheetnames:
        master_name = wb.sheetnames[0]

    non_cust_name = None
    for cand in ("non-customers", "non customers", "vendors", "important numbers", "other contacts"):
        if cand in sheet_names_low:
            non_cust_name = sheet_names_low[cand]
            break

    customers = []
    if master_name:
        ws = wb[master_name]
        hdrs = [clean_str(ws.cell(1, c).value).lower() for c in range(1, ws.max_column + 1)]
        col_map = {h: idx + 1 for idx, h in enumerate(hdrs) if h}

        def _val(row_i: int, *names: str, fallback_col: int | None = None) -> str:
            for nm in names:
                ci = col_map.get(nm.lower())
                if ci:
                    return clean_str(ws.cell(row_i, ci).value)
            if fallback_col and fallback_col <= ws.max_column:
                return clean_str(ws.cell(row_i, fallback_col).value)
            return ""

        def _phone(row_i: int, *names: str, fallback_col: int | None = None) -> str:
            for nm in names:
                ci = col_map.get(nm.lower())
                if ci:
                    return clean_phone(ws.cell(row_i, ci).value)
            if fallback_col and fallback_col <= ws.max_column:
                return clean_phone(ws.cell(row_i, fallback_col).value)
            return ""

        seq = 1
        for r in range(2, ws.max_row + 1):
            cust_name = _val(r, "customer name", "contact name", "name", fallback_col=3)
            firm_name = _val(r, "firm name", "company", "business name", fallback_col=4)
            p1 = _phone(r, "phone 1", "phone", "mobile", fallback_col=5)
            p2 = _phone(r, "phone 2", "alt phone", fallback_col=6)
            p3 = _phone(r, "phone 3", fallback_col=7)
            if not (cust_name or firm_name or p1 or p2):
                continue

            area = _val(r, "area", fallback_col=9).upper()
            city = _normalize_city(_val(r, "city", fallback_col=10), area)
            state = _val(r, "state", fallback_col=11).upper()
            pin = _phone(r, "pin code", "pincode", "pin", fallback_col=12)
            gst = _val(r, "gst number", "gst", "gstin", fallback_col=13).upper()
            grade = _val(r, "grade", fallback_col=2).upper()
            credit = _val(r, "credit rating", "credit", fallback_col=14).upper()
            rem1 = _val(r, "remarks", fallback_col=15)
            rem2 = _val(r, "new remarks", "latest remark", "calling remarks", fallback_col=16)

            cid = _val(r, "cust id", "id", fallback_col=1) or f"C{seq:03d}"
            # Keep initial call remark clearly labeled as legacy Excel note if present
            legacy_call_note = " — ".join(x for x in (rem2, rem1) if x)
            customers.append({
                "id": cid,
                "row_no": seq,
                "grade": grade,
                "credit_rating": credit,
                "customer_name": cust_name,
                "firm_name": firm_name,
                "phone_1": p1,
                "phone_2": p2,
                "phone_3": p3,
                "address": _val(r, "address", fallback_col=8),
                "area": area,
                "city": city,
                "state": state or "GUJARAT",
                "pin_code": pin,
                "gst_number": gst,
                "notes": rem1,
                "latest_remark": rem2 or (rem1 if any(k in rem1.lower() for k in ("pick", "call", "ok", "cut", "order", "reply", "will")) else ""),
                "legacy_note": legacy_call_note,
                "call_status": "none",
                "last_called_at": "",
                "last_called_date": "",
                "last_called_display": "",
                "last_called_by": "",
                "last_picked_at": "",
                "last_missed_at": "",
                "missed_today_count": 0,
                "missed_today_date": "",
                "total_calls": 0,
                "follow_up_date": "",
                "call_history": [],
            })
            seq += 1

    non_customers = []
    if non_cust_name:
        ws_n = wb[non_cust_name]
        nhdrs = [clean_str(ws_n.cell(1, c).value).lower() for c in range(1, ws_n.max_column + 1)]
        nmap = {h: idx + 1 for idx, h in enumerate(nhdrs) if h}

        def _nval(row_i: int, *names: str, fallback_col: int | None = None) -> str:
            for nm in names:
                ci = nmap.get(nm.lower())
                if ci:
                    return clean_str(ws_n.cell(row_i, ci).value)
            if fallback_col and fallback_col <= ws_n.max_column:
                return clean_str(ws_n.cell(row_i, fallback_col).value)
            return ""

        def _nphone(row_i: int, *names: str, fallback_col: int | None = None) -> str:
            for nm in names:
                ci = nmap.get(nm.lower())
                if ci:
                    return clean_phone(ws_n.cell(row_i, ci).value)
            if fallback_col and fallback_col <= ws_n.max_column:
                return clean_phone(ws_n.cell(row_i, fallback_col).value)
            return ""

        nseq = 1
        for r in range(2, ws_n.max_row + 1):
            ctype = _nval(r, "type", "category", fallback_col=1)
            pname = _nval(r, "person name", "name", fallback_col=2)
            desc = _nval(r, "description", "firm", "details", fallback_col=3)
            p1 = _nphone(r, "phone 1", "phone", fallback_col=4)
            p2 = _nphone(r, "phone 2", fallback_col=5)
            if not (ctype or pname or desc or p1):
                continue
            non_customers.append({
                "id": f"N{nseq:03d}",
                "row_no": nseq,
                "type": ctype or "Other",
                "person_name": pname,
                "description": desc,
                "phone_1": p1,
                "phone_2": p2,
                "area": _nval(r, "area/location", "area", "location", fallback_col=6),
                "remarks": _nval(r, "remarks", fallback_col=7),
                "latest_remark": _nval(r, "remarks", fallback_col=7),
                "call_status": "none",
                "last_called_at": "",
                "last_called_date": "",
                "last_called_display": "",
                "last_called_by": "",
                "last_picked_at": "",
                "last_missed_at": "",
                "missed_today_count": 0,
                "missed_today_date": "",
                "total_calls": 0,
                "call_history": [],
            })
            nseq += 1

    return {
        "source_file": source_filename,
        "updated_at": ist_now().isoformat(timespec="seconds"),
        "customers": customers,
        "non_customers": non_customers,
    }


def ensure_customers_store() -> dict:
    with auth.DATA_LOCK:
        auth.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if CUSTOMERS_PATH.exists():
            with open(CUSTOMERS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        if DEFAULT_CUSTOMER_EXCEL.is_file():
            data = parse_customer_workbook(DEFAULT_CUSTOMER_EXCEL.read_bytes(), DEFAULT_CUSTOMER_EXCEL.name)
            save_customers_store(data)
            return data
        empty = {"source_file": "", "updated_at": ist_now().isoformat(timespec="seconds"), "customers": [], "non_customers": []}
        save_customers_store(empty)
        return empty


def save_customers_store(store: dict) -> None:
    with auth.DATA_LOCK:
        store["updated_at"] = ist_now().isoformat(timespec="seconds")
        auth.atomic_write_json(CUSTOMERS_PATH, store)


def schedule_cloud_sync(message: str) -> None:
    """Debounced background push so rapid calling clicks feel instant while staying backed up."""
    if not auth.cloud_sync.is_enabled():
        return

    def _run():
        try:
            auth.sync_to_cloud(["customers_store.json", "audit_log.json"], message)
        except Exception:
            pass

    global _SYNC_TIMER
    with _SYNC_TIMER_LOCK:
        if _SYNC_TIMER is not None:
            _SYNC_TIMER.cancel()
        _SYNC_TIMER = threading.Timer(1.5, _run)
        _SYNC_TIMER.daemon = True
        _SYNC_TIMER.start()


def _fmt_short_date(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        dt = datetime.datetime.strptime(iso_date[:10], "%Y-%m-%d")
        return dt.strftime("%d-%b")
    except Exception:
        return iso_date


def _enrich_call_state(rec: dict, today_str: str) -> dict:
    out = dict(rec)
    called_today = (rec.get("last_called_date") == today_str)
    st = rec.get("call_status") or "none"
    missed_today = int(rec.get("missed_today_count", 0) or 0) if rec.get("missed_today_date") == today_str else 0

    next_call = clean_str(rec.get("next_call_date") or rec.get("follow_up_date"))
    is_regular = bool(rec.get("is_regular"))
    let_us_know = bool(rec.get("let_us_know")) or (st == "let_know")
    snoozed = bool(next_call and next_call > today_str)
    due_callback = bool(next_call and next_call <= today_str and not (called_today and st in ("picked", "ordered", "snooze", "let_know")))

    days_until_next = None
    if next_call:
        try:
            d_today = datetime.datetime.strptime(today_str, "%Y-%m-%d").date()
            d_next = datetime.datetime.strptime(next_call[:10], "%Y-%m-%d").date()
            days_until_next = (d_next - d_today).days
        except Exception:
            days_until_next = None

    days_since_last = None
    if rec.get("last_called_date"):
        try:
            d_today = datetime.datetime.strptime(today_str, "%Y-%m-%d").date()
            d_last = datetime.datetime.strptime(rec["last_called_date"][:10], "%Y-%m-%d").date()
            days_since_last = (d_today - d_last).days
        except Exception:
            days_since_last = None

    if called_today and st == "ordered":
        today_badge = "today_picked"
        today_label = f"Ordered Today • Next: {_fmt_short_date(next_call)}" if next_call else f"Ordered Today ({rec.get('last_called_display', '')})"
    elif called_today and st == "let_know":
        today_badge = "today_picked"
        today_label = f"Will Let Us Know • Next: {_fmt_short_date(next_call)}" if next_call else "Will Let Us Know"
    elif called_today and st == "snooze":
        today_badge = "today_picked"
        today_label = f"Call {_fmt_short_date(next_call)} (in {days_until_next}d)" if next_call and days_until_next is not None else "Snoozed Today"
    elif called_today and st == "picked":
        today_badge = "today_picked"
        today_label = f"Picked Up Today ({rec.get('last_called_display', '')})"
    elif called_today and st == "missed":
        today_badge = "today_missed"
        cnt_lbl = f" ({missed_today}x)" if missed_today > 1 else ""
        today_label = f"Didn't Pick Up Today{cnt_lbl} ({rec.get('last_called_display', '')})"
    elif snoozed:
        today_badge = "snoozed"
        rem_days = f"in {days_until_next}d" if days_until_next is not None else ""
        if rec.get("snooze_reason") == "Ordered recently":
            today_label = f"Already Ordered • One More Call {_fmt_short_date(next_call)} ({rem_days})"
        elif rec.get("snooze_reason") == "Will let us know":
            today_label = f"Will Let Us Know • Check {_fmt_short_date(next_call)} ({rem_days})"
        else:
            today_label = f"Scheduled {_fmt_short_date(next_call)} ({rem_days})"
    elif due_callback:
        today_badge = "due_callback"
        if rec.get("snooze_reason") == "Ordered recently":
            today_label = f"One More Call Due ({_fmt_short_date(next_call)})"
        elif days_until_next == 0:
            today_label = f"Callback Due Today ({_fmt_short_date(next_call)})"
        else:
            today_label = f"Callback Overdue ({_fmt_short_date(next_call)})"
    elif rec.get("last_called_at"):
        today_badge = "called_earlier"
        today_label = f"Last Called: {rec.get('last_called_display', rec.get('last_called_date', ''))}"
    else:
        today_badge = "not_called"
        today_label = "Not Called Yet"

    # Priority queue bucket:
    # 0 = Due callback today/overdue, 1 = Missed today (retry), 2 = Uncalled / least-called (or Regular not called in 25+ days),
    # 3 = Recently-called Regular customer, 4 = Snoozed / Ordered recently, 5 = Done today
    total_calls = int(rec.get("total_calls", 0) or 0)
    last_date = rec.get("last_called_date") or ""
    row_no = int(rec.get("row_no", 999999) or 999999)
    regular_monthly_due = is_regular and (days_since_last is None or days_since_last >= 25)

    if due_callback:
        q_bucket, p_rank = "due_callback", 0
        p_sort = (0, next_call, total_calls, row_no)
    elif called_today and st == "missed":
        q_bucket, p_rank = "missed_today", 1
        p_sort = (1, -missed_today, last_date, row_no)
    elif called_today and st in ("picked", "ordered", "snooze", "let_know"):
        q_bucket, p_rank = "done_today", 5
        p_sort = (5, rec.get("last_called_at") or "", row_no)
    elif snoozed:
        q_bucket, p_rank = "snoozed", 4
        p_sort = (4, next_call, row_no)
    elif is_regular and not regular_monthly_due:
        q_bucket, p_rank = "regular_due", 3
        p_sort = (3, total_calls, last_date, row_no)
    else:
        q_bucket, p_rank = "to_call", 2
        p_sort = (2, total_calls, last_date, row_no)

    out["called_today"] = called_today
    out["missed_today_count"] = missed_today
    out["today_status"] = today_badge
    out["today_status_label"] = today_label
    out["next_call_date"] = next_call
    out["next_call_display"] = _fmt_short_date(next_call)
    out["days_until_next"] = days_until_next
    out["is_regular"] = is_regular
    out["let_us_know"] = let_us_know
    out["is_snoozed"] = snoozed
    out["is_due_callback"] = due_callback
    out["queue_bucket"] = q_bucket
    out["priority_rank"] = p_rank
    out["_sort_key"] = p_sort
    return out


def build_customers_payload(store: dict) -> dict:
    today_str = ist_today_str()
    today_disp = ist_now().strftime("%d-%b-%Y")
    custs = [_enrich_call_state(c, today_str) for c in store.get("customers", [])]
    custs.sort(key=lambda x: x.pop("_sort_key", (9, 0)))
    non_custs = [_enrich_call_state(n, today_str) for n in store.get("non_customers", [])]
    for n in non_custs:
        n.pop("_sort_key", None)

    city_counts: dict[str, int] = {}
    area_city_counts: dict[tuple[str, str], int] = {}
    vadodara_count = 0
    outside_count = 0

    called_today_picked = 0
    called_today_missed = 0
    never_called = 0
    grade_a_count = 0
    due_callbacks = 0
    snoozed_count = 0
    regular_count = 0
    let_know_count = 0
    to_call_now = 0

    for c in custs:
        city = (c.get("city") or "OTHER").upper()
        area = (c.get("area") or "UNSPECIFIED").upper()
        city_counts[city] = city_counts.get(city, 0) + 1
        area_city_counts[(city, area)] = area_city_counts.get((city, area), 0) + 1
        if city == "VADODARA":
            vadodara_count += 1
        else:
            outside_count += 1

        if (c.get("grade") or "").upper() == "A" or (c.get("credit_rating") or "").upper() == "A":
            grade_a_count += 1

        if c.get("is_regular"):
            regular_count += 1
        if c.get("let_us_know"):
            let_know_count += 1
        if c.get("is_due_callback"):
            due_callbacks += 1
        if c.get("is_snoozed"):
            snoozed_count += 1
        if c.get("queue_bucket") in ("due_callback", "missed_today", "to_call"):
            to_call_now += 1

        ts = c["today_status"]
        if ts == "today_picked":
            called_today_picked += 1
        elif ts == "today_missed":
            called_today_missed += 1
        elif ts == "not_called":
            never_called += 1

    non_cust_types: dict[str, int] = {}
    for n in non_custs:
        t = n.get("type") or "Other"
        non_cust_types[t] = non_cust_types.get(t, 0) + 1

    # Recent calling activity across both customers and non-customers
    recent_calls = []
    for c in custs:
        for ev in c.get("call_history", []):
            recent_calls.append({
                "kind": "Customer",
                "target_id": c["id"],
                "name": c.get("firm_name") or c.get("customer_name") or c["id"],
                "sub_name": c.get("customer_name") or "",
                "area": c.get("area") or "",
                "city": c.get("city") or "",
                "phone": c.get("phone_1") or c.get("phone_2") or "",
                **ev,
            })
    for n in non_custs:
        for ev in n.get("call_history", []):
            recent_calls.append({
                "kind": n.get("type") or "Contact",
                "target_id": n["id"],
                "name": n.get("person_name") or n.get("description") or n["id"],
                "sub_name": n.get("description") or "",
                "area": n.get("area") or "",
                "city": "",
                "phone": n.get("phone_1") or n.get("phone_2") or "",
                **ev,
            })
    recent_calls.sort(key=lambda x: x.get("timestamp", ""), reverse=True)

    return {
        "today_date": today_str,
        "today_display": today_disp,
        "updated_at": store.get("updated_at", ""),
        "source_file": store.get("source_file", ""),
        "kpis": {
            "total_customers": len(custs),
            "vadodara_count": vadodara_count,
            "outside_vadodara_count": outside_count,
            "called_today_total": called_today_picked + called_today_missed,
            "called_today_picked": called_today_picked,
            "called_today_missed": called_today_missed,
            "pending_today": len(custs) - (called_today_picked + called_today_missed),
            "never_called": never_called,
            "to_call_now": to_call_now,
            "due_callbacks": due_callbacks,
            "snoozed_count": snoozed_count,
            "regular_count": regular_count,
            "let_know_count": let_know_count,
            "grade_a_count": grade_a_count,
            "non_customers_count": len(non_custs),
        },
        "cities": [{"city": k, "count": v} for k, v in sorted(city_counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        "areas": [
            {"city": k[0], "area": k[1], "count": v}
            for k, v in sorted(area_city_counts.items(), key=lambda kv: (kv[0][0], kv[0][1]))
        ],
        "non_customer_types": [{"type": k, "count": v} for k, v in sorted(non_cust_types.items(), key=lambda kv: (-kv[1], kv[0]))],
        "customers": custs,
        "non_customers": non_custs,
        "recent_calls": recent_calls[:100],
    }


def log_contact_call(
    store: dict,
    kind: str,
    contact_id: str,
    status: str,
    remark: str,
    caller_username: str,
    follow_up_date: str = "",
    snooze_days: int | None = None,
    is_regular: bool | None = None,
) -> dict:
    """Record Picked Up / Didn't Pick Up / Snooze / Ordered Recently with IST timestamp and caller username."""
    pool = store.get("customers", []) if kind == "customer" else store.get("non_customers", [])
    target = next((r for r in pool if r.get("id") == contact_id), None)
    if not target:
        raise ValueError(f"{kind} '{contact_id}' not found")

    if status not in ("picked", "missed", "note", "snooze", "ordered", "let_know"):
        raise ValueError("status must be 'picked', 'missed', 'note', 'snooze', 'ordered', or 'let_know'")

    now_dt = ist_now()
    ts_iso = now_dt.isoformat(timespec="seconds")
    date_str = now_dt.strftime("%Y-%m-%d")
    disp = format_ist_display(now_dt)
    clean_rem = clean_str(remark)

    if is_regular is not None and kind == "customer":
        target["is_regular"] = bool(is_regular)

    if status != "note" or clean_rem:
        target["last_called_at"] = ts_iso
        target["last_called_date"] = date_str
        target["last_called_display"] = disp
        target["last_called_by"] = caller_username

    if status in ("picked", "missed", "snooze", "ordered", "let_know"):
        target["call_status"] = status
        target["total_calls"] = int(target.get("total_calls", 0) or 0) + 1

    # Compute next_call_date if snooze_days or ordered or let_know or follow_up_date supplied
    days_n = None
    if snooze_days not in (None, ""):
        try:
            days_n = max(1, min(365, int(snooze_days)))
        except (TypeError, ValueError):
            days_n = None

    if status == "ordered" and days_n is None and not clean_str(follow_up_date):
        days_n = 14
    elif status == "let_know" and days_n is None and not clean_str(follow_up_date):
        days_n = 7

    if days_n is not None and kind == "customer":
        next_dt = (now_dt + datetime.timedelta(days=days_n)).strftime("%Y-%m-%d")
        target["next_call_date"] = next_dt
        target["follow_up_date"] = next_dt
    elif follow_up_date is not None and kind == "customer":
        fu = clean_str(follow_up_date)
        if fu or follow_up_date == "":
            target["follow_up_date"] = fu
            target["next_call_date"] = fu

    if status in ("picked", "ordered", "snooze", "let_know"):
        target["last_picked_at"] = ts_iso
        target["missed_today_count"] = 0
        target["missed_today_date"] = date_str
        target["let_us_know"] = (status == "let_know")
        if status == "ordered":
            target["last_ordered_date"] = date_str
            target["snooze_reason"] = "Ordered recently"
        elif status == "let_know":
            target["snooze_reason"] = "Will let us know"
        elif status == "snooze":
            target["snooze_reason"] = clean_rem or (f"Call after {days_n} days" if days_n else "Scheduled callback")
        elif status == "picked" and days_n is None and not clean_str(follow_up_date):
            # Clear past due callback once picked up without a new future date
            if clean_str(target.get("next_call_date")) <= date_str:
                target["next_call_date"] = ""
                target["follow_up_date"] = ""
                target["snooze_reason"] = ""
    elif status == "missed":
        target["last_missed_at"] = ts_iso
        if target.get("missed_today_date") == date_str:
            target["missed_today_count"] = int(target.get("missed_today_count", 0) or 0) + 1
        else:
            target["missed_today_count"] = 1
            target["missed_today_date"] = date_str

    default_rem = (
        f"Already ordered — one more call on {_fmt_short_date(target.get('next_call_date', ''))}" if status == "ordered"
        else f"Will let us know (check {_fmt_short_date(target.get('next_call_date', ''))})" if status == "let_know"
        else f"Call after {days_n} days ({_fmt_short_date(target.get('next_call_date', ''))})" if status == "snooze" and days_n
        else "Picked up" if status == "picked"
        else "Didn't pick up" if status == "missed"
        else ""
    )
    if clean_rem:
        target["latest_remark"] = clean_rem
    elif default_rem and (status in ("ordered", "snooze", "let_know") or not target.get("latest_remark")):
        target["latest_remark"] = default_rem

    hist = target.setdefault("call_history", [])
    hist.insert(0, {
        "timestamp": ts_iso,
        "display_time": disp,
        "date": date_str,
        "status": status,
        "remark": clean_rem or default_rem,
        "called_by": caller_username,
        "next_call_date": target.get("next_call_date", ""),
    })
    del hist[25:]

    save_customers_store(store)
    return _enrich_call_state(target, date_str)


def toggle_regular_customer(store: dict, contact_id: str, is_regular: bool | None = None) -> dict:
    pool = store.get("customers", [])
    target = next((r for r in pool if r.get("id") == contact_id), None)
    if not target:
        raise ValueError(f"customer '{contact_id}' not found")
    new_val = (not bool(target.get("is_regular"))) if is_regular is None else bool(is_regular)
    target["is_regular"] = new_val
    save_customers_store(store)
    return _enrich_call_state(target, ist_today_str())


def _norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def import_customer_workbook(store: dict, content_bytes: bytes, filename: str, replace_mode: str = "merge") -> dict:
    """
    Import/merge uploaded Customer Master Excel while preserving existing live call logs & timestamps!
    replace_mode='merge' matches existing customers by Firm+Phone or ID and keeps all call_history/timestamps.
    """
    parsed = parse_customer_workbook(content_bytes, filename)
    existing_custs = store.get("customers", [])
    existing_non = store.get("non_customers", [])

    # Build lookup index preserving existing live call logs & edits
    by_id = {c["id"]: c for c in existing_custs if c.get("id")}
    by_firm_key = {}
    by_phone = {}
    for c in existing_custs:
        fk = _norm_key(c.get("firm_name") or "") + "|" + _norm_key(c.get("customer_name") or "")
        if fk != "|":
            by_firm_key[fk] = c
        if _norm_key(c.get("firm_name") or ""):
            by_firm_key.setdefault("F:" + _norm_key(c["firm_name"]), c)
        for pcol in ("phone_1", "phone_2", "phone_3"):
            digs = re.sub(r"\D", "", c.get(pcol) or "")
            if len(digs) >= 8:
                by_phone.setdefault(digs[-10:], c)

    merged_custs = []
    matched_c = 0
    added_c = 0
    seen_ids = set()

    for idx, new_c in enumerate(parsed["customers"], 1):
        old = by_id.get(new_c.get("id") or "")
        if not old:
            fk = _norm_key(new_c.get("firm_name") or "") + "|" + _norm_key(new_c.get("customer_name") or "")
            old = by_firm_key.get(fk)
        if not old and new_c.get("firm_name"):
            old = by_firm_key.get("F:" + _norm_key(new_c["firm_name"]))
        if not old and new_c.get("phone_1"):
            digs = re.sub(r"\D", "", new_c["phone_1"])
            if len(digs) >= 8:
                old = by_phone.get(digs[-10:])

        if old:
            matched_c += 1
            rec = dict(old)
            # Update directory contact fields if non-empty in uploaded sheet
            for f in ("grade", "credit_rating", "customer_name", "firm_name", "phone_1", "phone_2", "phone_3", "address", "area", "city", "state", "pin_code", "gst_number", "notes"):
                if new_c.get(f):
                    rec[f] = new_c[f]
            if new_c.get("latest_remark") and not rec.get("last_called_at"):
                rec["latest_remark"] = new_c["latest_remark"]
            rec["row_no"] = idx
            merged_custs.append(rec)
            seen_ids.add(rec["id"])
        else:
            added_c += 1
            new_c["id"] = f"C{uuid.uuid4().hex[:6].upper()}"
            new_c["row_no"] = idx
            merged_custs.append(new_c)
            seen_ids.add(new_c["id"])

    if replace_mode == "merge":
        for old in existing_custs:
            if old["id"] not in seen_ids:
                merged_custs.append(old)

    # Merge Non-Customers preserving call history too
    by_non_key = {}
    for n in existing_non:
        nk = _norm_key(n.get("type") or "") + "|" + _norm_key(n.get("person_name") or n.get("description") or "")
        by_non_key[nk] = n
        digs = re.sub(r"\D", "", n.get("phone_1") or "")
        if len(digs) >= 8:
            by_non_key["P:" + digs[-10:]] = n

    merged_non = []
    matched_n = 0
    added_n = 0
    seen_nids = set()
    for idx, new_n in enumerate(parsed["non_customers"], 1):
        nk = _norm_key(new_n.get("type") or "") + "|" + _norm_key(new_n.get("person_name") or new_n.get("description") or "")
        old = by_non_key.get(nk)
        if not old and new_n.get("phone_1"):
            digs = re.sub(r"\D", "", new_n["phone_1"])
            if len(digs) >= 8:
                old = by_non_key.get("P:" + digs[-10:])
        if old:
            matched_n += 1
            rec = dict(old)
            for f in ("type", "person_name", "description", "phone_1", "phone_2", "area", "remarks"):
                if new_n.get(f):
                    rec[f] = new_n[f]
            rec["row_no"] = idx
            merged_non.append(rec)
            seen_nids.add(rec["id"])
        else:
            added_n += 1
            new_n["id"] = f"N{uuid.uuid4().hex[:6].upper()}"
            new_n["row_no"] = idx
            merged_non.append(new_n)
            seen_nids.add(new_n["id"])

    if replace_mode == "merge":
        for old in existing_non:
            if old["id"] not in seen_nids:
                merged_non.append(old)

    store["customers"] = merged_custs
    store["non_customers"] = merged_non
    store["source_file"] = filename
    save_customers_store(store)
    return {
        "matched_customers": matched_c,
        "added_customers": added_c,
        "matched_non_customers": matched_n,
        "added_non_customers": added_n,
        "total_customers": len(merged_custs),
        "total_non_customers": len(merged_non),
    }


def upsert_contact(store: dict, kind: str, payload: dict) -> dict:
    """Create or update a Customer or Non-Customer contact safely."""
    pool_key = "customers" if kind == "customer" else "non_customers"
    pool = store.setdefault(pool_key, [])
    cid = clean_str(payload.get("id"))
    existing = next((r for r in pool if r.get("id") == cid), None) if cid else None

    if kind == "customer":
        firm = clean_str(payload.get("firm_name"))
        cname = clean_str(payload.get("customer_name"))
        p1 = clean_phone(payload.get("phone_1"))
        if not (firm or cname or p1):
            raise ValueError("Provide at least Firm Name, Customer Name, or Phone 1")
        area = clean_str(payload.get("area")).upper()
        city = _normalize_city(payload.get("city") or "", area)
        fields = {
            "grade": clean_str(payload.get("grade")).upper(),
            "credit_rating": clean_str(payload.get("credit_rating")).upper(),
            "customer_name": cname,
            "firm_name": firm,
            "phone_1": p1,
            "phone_2": clean_phone(payload.get("phone_2")),
            "phone_3": clean_phone(payload.get("phone_3")),
            "address": clean_str(payload.get("address")),
            "area": area,
            "city": city,
            "state": clean_str(payload.get("state") or "GUJARAT").upper(),
            "pin_code": clean_phone(payload.get("pin_code")),
            "gst_number": clean_str(payload.get("gst_number")).upper(),
            "notes": clean_str(payload.get("notes")),
            "follow_up_date": clean_str(payload.get("follow_up_date")),
            "next_call_date": clean_str(payload.get("follow_up_date")),
            "is_regular": bool(payload.get("is_regular")),
        }
        if existing:
            existing.update(fields)
            if "latest_remark" in payload:
                existing["latest_remark"] = clean_str(payload.get("latest_remark"))
            rec = existing
        else:
            new_id = f"C{uuid.uuid4().hex[:6].upper()}"
            rec = {
                "id": new_id,
                "row_no": len(pool) + 1,
                **fields,
                "latest_remark": clean_str(payload.get("latest_remark")),
                "legacy_note": "",
                "call_status": "none",
                "last_called_at": "",
                "last_called_date": "",
                "last_called_display": "",
                "last_called_by": "",
                "last_picked_at": "",
                "last_missed_at": "",
                "missed_today_count": 0,
                "missed_today_date": "",
                "total_calls": 0,
                "call_history": [],
            }
            pool.insert(0, rec)
    else:
        ctype = clean_str(payload.get("type") or "Other")
        pname = clean_str(payload.get("person_name"))
        desc = clean_str(payload.get("description"))
        p1 = clean_phone(payload.get("phone_1"))
        if not (pname or desc or p1):
            raise ValueError("Provide at least Person Name, Description, or Phone 1")
        fields = {
            "type": ctype,
            "person_name": pname,
            "description": desc,
            "phone_1": p1,
            "phone_2": clean_phone(payload.get("phone_2")),
            "area": clean_str(payload.get("area")),
            "remarks": clean_str(payload.get("remarks")),
        }
        if existing:
            existing.update(fields)
            if "latest_remark" in payload:
                existing["latest_remark"] = clean_str(payload.get("latest_remark"))
            rec = existing
        else:
            new_id = f"N{uuid.uuid4().hex[:6].upper()}"
            rec = {
                "id": new_id,
                "row_no": len(pool) + 1,
                **fields,
                "latest_remark": clean_str(payload.get("latest_remark") or payload.get("remarks")),
                "call_status": "none",
                "last_called_at": "",
                "last_called_date": "",
                "last_called_display": "",
                "last_called_by": "",
                "last_picked_at": "",
                "last_missed_at": "",
                "missed_today_count": 0,
                "missed_today_date": "",
                "total_calls": 0,
                "call_history": [],
            }
            pool.insert(0, rec)

    save_customers_store(store)
    return _enrich_call_state(rec, ist_today_str())


def delete_contact(store: dict, kind: str, contact_id: str) -> dict | None:
    pool_key = "customers" if kind == "customer" else "non_customers"
    pool = store.get(pool_key, [])
    for idx, r in enumerate(pool):
        if r.get("id") == contact_id:
            removed = pool.pop(idx)
            save_customers_store(store)
            return removed
    return None


def _safe_excel_text(val) -> str:
    s = clean_str(val)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


def export_customers_excel(store: dict) -> bytes:
    """Export Customer Master workbook in the exact same 3-sheet format as MehtaImpex_Customer_Master_v7.xlsx."""
    payload = build_customers_payload(store)
    # Sort Master Database by original row order / area so printed Excel matches Master sheet cleanly
    export_custs = sorted(
        payload["customers"],
        key=lambda c: (int(c.get("row_no") or 999999), (c.get("city") or ""), (c.get("area") or ""), (c.get("firm_name") or "")),
    )

    wb = openpyxl.Workbook()
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    navy_fill = PatternFill("solid", fgColor="1F4E79")
    picked_fill = PatternFill("solid", fgColor="DCFCE7")
    missed_fill = PatternFill("solid", fgColor="FEF3C7")

    # Sheet 1: Master Database (Exact 16 columns matching original Master Excel)
    ws = wb.active
    ws.title = "Master Database"
    headers = [
        "Cust ID", "GRADE", "Customer Name", "Firm Name",
        "Phone 1", "Phone 2", "Phone 3", "Address", "Area", "City", "State",
        "PIN Code", "GST Number", "Credit Rating", "Remarks", "NEW REMARKS",
    ]
    for ci, h in enumerate(headers, 1):
        cell = ws.cell(1, ci, h)
        cell.font = hdr_font
        cell.fill = navy_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for ri, c in enumerate(export_custs, 2):
        new_rem = clean_str(c.get("latest_remark"))
        if c.get("last_called_display") and new_rem:
            new_rem_out = f"{new_rem} [{c['last_called_display']}]"
        elif c.get("next_call_date") and not new_rem:
            new_rem_out = f"Next call: {c['next_call_date']}"
        else:
            new_rem_out = new_rem

        vals = [
            c.get("id"),
            _safe_excel_text(c.get("grade")),
            _safe_excel_text(c.get("customer_name")),
            _safe_excel_text(c.get("firm_name")),
            _safe_excel_text(c.get("phone_1")),
            _safe_excel_text(c.get("phone_2")),
            _safe_excel_text(c.get("phone_3")),
            _safe_excel_text(c.get("address")),
            _safe_excel_text(c.get("area")),
            _safe_excel_text(c.get("city")),
            _safe_excel_text(c.get("state") or "GUJARAT"),
            _safe_excel_text(c.get("pin_code")),
            _safe_excel_text(c.get("gst_number")),
            _safe_excel_text(c.get("credit_rating")),
            _safe_excel_text(c.get("notes")),
            _safe_excel_text(new_rem_out),
        ]
        fill = picked_fill if c.get("today_status") == "today_picked" else (missed_fill if c.get("today_status") == "today_missed" else None)
        for ci, v in enumerate(vals, 1):
            cell = ws.cell(ri, ci, v)
            if fill:
                cell.fill = fill

    widths = [10, 8, 24, 32, 14, 14, 14, 42, 18, 18, 12, 10, 18, 12, 28, 34]
    for ci, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w
    ws.freeze_panes = "A2"

    # Sheet 2: Non-Customers (Exact 7 columns matching original Master Excel)
    ws2 = wb.create_sheet("Non-Customers")
    nheaders = ["Type", "Person Name", "Description", "Phone 1", "Phone 2", "Area/Location", "Remarks"]
    for ci, h in enumerate(nheaders, 1):
        cell = ws2.cell(1, ci, h)
        cell.font = hdr_font
        cell.fill = navy_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for ri, n in enumerate(payload["non_customers"], 2):
        nvals = [
            _safe_excel_text(n.get("type")),
            _safe_excel_text(n.get("person_name")),
            _safe_excel_text(n.get("description")),
            _safe_excel_text(n.get("phone_1")),
            _safe_excel_text(n.get("phone_2")),
            _safe_excel_text(n.get("area")),
            _safe_excel_text(n.get("remarks") or n.get("latest_remark")),
        ]
        for ci, v in enumerate(nvals, 1):
            ws2.cell(ri, ci, v)
    for ci, w in enumerate([16, 24, 30, 14, 14, 18, 30], 1):
        ws2.column_dimensions[get_column_letter(ci)].width = w
    ws2.freeze_panes = "A2"

    # Sheet 3: Lookup (Summary matching original Master Excel)
    ws3 = wb.create_sheet("Lookup")
    ws3.cell(1, 1, "MEHTA IMPEX — CUSTOMER DATABASE SUMMARY").font = Font(name="Calibri", size=12, bold=True, color="1F4E79")
    ws3.cell(3, 1, "Total Customers").font = Font(name="Calibri", size=10, bold=True)
    ws3.cell(3, 2, len(export_custs))
    for ci, h in enumerate(["Area", "City", "Customer Count"], 1):
        cell = ws3.cell(5, ci, h)
        cell.font = hdr_font
        cell.fill = navy_fill
    for idx, a in enumerate(payload["areas"], 6):
        ws3.cell(idx, 1, a["area"])
        ws3.cell(idx, 2, a["city"])
        ws3.cell(idx, 3, a["count"])
    for ci, w in enumerate([26, 22, 16], 1):
        ws3.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
