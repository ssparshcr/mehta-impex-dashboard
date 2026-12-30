from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import auth
import customers
import engine
import pdf_report

STATIC_DIR = BASE_DIR / "static"
PORT = int(os.environ.get("PORT", "8090"))
COOKIE_NAME = "mi_session"
MAX_BODY_BYTES = 20 * 1024 * 1024  # 20 MB cap
MAX_UPLOAD_BYTES = 12 * 1024 * 1024  # 12 MB decoded file cap


def _reject_non_finite(const: str):
    raise ValueError(f"Non-finite JSON constant not allowed: {const}")


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "MehtaImpexDashboard/2.1"

    def log_message(self, fmt, *args):
        sys.stdout.write(f"[{self.log_date_time_string()}] {fmt % args}\n")
        sys.stdout.flush()

    def _add_security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def _current_user(self) -> dict | None:
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return None
        c = SimpleCookie()
        try:
            c.load(raw_cookie)
        except Exception:
            return None
        morsel = c.get(COOKIE_NAME)
        if not morsel:
            return None
        return auth.verify_session_token(morsel.value)

    def _require_perm(self, perm: str) -> dict | None:
        user = self._current_user()
        if not user:
            self._send_json({"error": "Authentication required"}, status=401)
            return None
        if not auth.has_perm(user, perm):
            self._send_json({"error": f"Permission denied ({perm} required)"}, status=403)
            return None
        return user

    def _check_csrf_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        try:
            origin_netloc = urlparse(origin).netloc
            return origin_netloc.lower() == host.lower()
        except Exception:
            return False

    def _send_json(self, payload: dict, status: int = 200, extra_headers: dict | None = None):
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str, filename: str | None = None, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self._add_security_headers()
        if filename:
            safe_fn = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)
            self.send_header("Content-Disposition", f'attachment; filename="{safe_fn}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> tuple[dict | None, int]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return None, 400
        if length < 0 or length > MAX_BODY_BYTES:
            return None, 413
        raw = self.rfile.read(length) if length > 0 else b"{}"
        parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_non_finite)
        if not isinstance(parsed, dict):
            return None, 400
        return parsed, 200

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return self._send_json({"ok": True, "cloud_sync": auth.cloud_sync.get_status()})

        if path == "/api/auth/me":
            user = self._current_user()
            if not user:
                return self._send_json({"authenticated": False})
            return self._send_json({"authenticated": True, "user": auth.public_user(user)})

        if path == "/api/dashboard":
            user = self._require_perm("can_view")
            if not user:
                return
            mode = qs.get("mode", ["smart"])[0]
            if mode not in ("smart", "overall", "recent"):
                mode = "smart"
            try:
                lookback = max(1, min(12, int(qs.get("lookback", ["3"])[0])))
            except ValueError:
                lookback = 3
            store = engine.ensure_store()
            analysis = engine.analyze_store(store, mode=mode, lookback_months=lookback)
            analysis["current_user"] = auth.public_user(user)
            analysis["uploads_count"] = len(auth.list_uploads(limit=500))
            return self._send_json(analysis)

        if path == "/api/uploads":
            user = self._require_perm("can_view")
            if not user:
                return
            return self._send_json({"uploads": auth.list_uploads(250)})

        if path == "/api/uploads/download":
            user = self._require_perm("can_view")
            if not user:
                return
            uid = qs.get("id", [""])[0].strip()
            rec, target = auth.get_upload_file(uid)
            if not rec or not target:
                return self._send_json({"error": "Uploaded file not found"}, status=404)
            ctype, _ = mimetypes.guess_type(str(target))
            return self._send_bytes(
                target.read_bytes(),
                ctype or "application/octet-stream",
                filename=rec.get("original_filename") or rec.get("stored_filename"),
            )

        if path == "/api/export/stock-pdf":
            user = self._require_perm("can_export")
            if not user:
                return
            mode = qs.get("mode", ["smart"])[0]
            if mode not in ("smart", "overall", "recent"):
                mode = "smart"
            store = engine.ensure_store()
            analysis = engine.analyze_store(store, mode=mode)
            pdf_bytes = pdf_report.generate_current_stock_pdf(analysis)
            safe_date = re.sub(r"[^A-Za-z0-9._-]+", "_", store.get("stock_as_of") or "latest")
            auth.log_event(user["username"], "EXPORT_STOCK_PDF", f"Downloaded 1-page Current Stock Report PDF ({store.get('stock_as_of') or 'latest'})")
            return self._send_bytes(
                pdf_bytes,
                "application/pdf",
                filename=f"Current_Stock_Report_{safe_fn_part(safe_date)}.pdf",
            )

        if path == "/api/export/pdf":
            user = self._require_perm("can_export")
            if not user:
                return
            mode = qs.get("mode", ["smart"])[0]
            if mode not in ("smart", "overall", "recent"):
                mode = "smart"
            store = engine.ensure_store()
            analysis = engine.analyze_store(store, mode=mode)
            pdf_bytes = pdf_report.generate_order_pdf(analysis)
            safe_date = re.sub(r"[^A-Za-z0-9._-]+", "_", store.get("stock_as_of") or "latest")
            auth.log_event(user["username"], "EXPORT_PDF", f"Downloaded Purchase Order & Refill PDF ({mode})")
            return self._send_bytes(
                pdf_bytes,
                "application/pdf",
                filename=f"Mehta_Impex_Order_Report_{safe_fn_part(safe_date)}.pdf",
            )

        if path == "/api/export/excel":
            user = self._require_perm("can_export")
            if not user:
                return
            mode = qs.get("mode", ["smart"])[0]
            if mode not in ("smart", "overall", "recent"):
                mode = "smart"
            store = engine.ensure_store()
            xlsx_bytes = engine.export_corrected_excel(store, mode=mode)
            safe_date = re.sub(r"[^A-Za-z0-9._-]+", "_", store.get("stock_as_of") or "latest")
            auth.log_event(user["username"], "EXPORT_EXCEL", f"Exported corrected workbook ({mode})")
            return self._send_bytes(
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=f"Mehta_Impex_Stock_Analysis_{safe_fn_part(safe_date)}.xlsx",
            )

        if path == "/api/customers":
            user = self._require_perm("can_view")
            if not user:
                return
            cstore = customers.ensure_customers_store()
            return self._send_json(customers.build_customers_payload(cstore))

        if path == "/api/customers/export":
            user = self._require_perm("can_export")
            if not user:
                return
            cstore = customers.ensure_customers_store()
            xlsx_bytes = customers.export_customers_excel(cstore)
            today_slug = customers.ist_today_str()
            auth.log_event(user["username"], "EXPORT_CUSTOMERS", "Exported Customer Calling & Non-Customers Excel")
            return self._send_bytes(
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=f"Mehta_Impex_Customers_Calling_{today_slug}.xlsx",
            )

        if path == "/api/admin/overview":
            user = self._require_perm("is_admin")
            if not user:
                return
            users_data = auth.ensure_users()
            return self._send_json({
                "logs": auth.get_logs(250),
                "backups": auth.list_backups(),
                "users": [auth.public_user(u) for u in users_data.get("users", [])],
                "default_admin_password": auth.is_default_admin_password(),
                "cloud_sync": auth.cloud_sync.get_status(),
            })

        # Serve static frontend safely using Path.relative_to()
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        static_root = STATIC_DIR.resolve()
        target = (STATIC_DIR / rel).resolve()
        try:
            target.relative_to(static_root)
        except ValueError:
            return self._send_json({"error": "Forbidden"}, status=403)
        if not target.is_file():
            return self._send_json({"error": "Not found"}, status=404)

        ctype, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        return self._send_bytes(data, ctype or "application/octet-stream")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if not self._check_csrf_origin():
            return self._send_json({"error": "Cross-origin POST rejected"}, status=403)

        try:
            body, code = self._read_json_body()
        except Exception as exc:
            return self._send_json({"error": f"Invalid JSON: {exc}"}, status=400)
        if body is None:
            msg = "Payload too large" if code == 413 else "Invalid request body"
            return self._send_json({"error": msg}, status=code)

        # Auth endpoints
        if path == "/api/auth/login":
            username = (body.get("username") or "").strip()
            password = body.get("password") or ""
            ip = self.client_address[0] if self.client_address else "local"
            rl_key = f"{ip}:{username.lower()}"
            wait_sec = auth.check_rate_limit(rl_key)
            if wait_sec > 0:
                return self._send_json({"error": f"Too many failed attempts. Try again in {wait_sec}s."}, status=429)

            user = auth.authenticate(username, password)
            if not user:
                auth.record_login_failure(rl_key)
                auth.log_event(username or "unknown", "LOGIN_FAILED", f"Invalid credentials from {ip}")
                return self._send_json({"error": "Invalid username or password"}, status=401)

            auth.clear_login_failures(rl_key)
            token = auth.create_session_token(user)
            auth.log_event(user["username"], "LOGIN", f"Signed in ({user.get('role', 'user')})")
            is_https = (self.headers.get("X-Forwarded-Proto", "").lower() == "https")
            sec_flag = "; Secure" if is_https else ""
            cookie_hdr = f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age={7 * 86400}"
            return self._send_json(
                {"ok": True, "user": auth.public_user(user)},
                extra_headers={"Set-Cookie": cookie_hdr},
            )

        if path == "/api/auth/logout":
            user = self._current_user()
            if user:
                auth.log_event(user["username"], "LOGOUT", "Signed out")
            is_https = (self.headers.get("X-Forwarded-Proto", "").lower() == "https")
            sec_flag = "; Secure" if is_https else ""
            cookie_hdr = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age=0"
            return self._send_json({"ok": True}, extra_headers={"Set-Cookie": cookie_hdr})

        # Protected endpoints
        if path == "/api/parse-upload":
            user = self._require_perm("can_upload")
            if not user:
                return
            import base64
            filename = os.path.basename(str(body.get("filename", "upload.xlsx")))
            b64 = str(body.get("content_base64", ""))
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64, validate=True)
                if len(raw_bytes) > MAX_UPLOAD_BYTES:
                    return self._send_json({"error": "File exceeds 12 MB limit"}, status=413)
                target_type = str(body.get("target_type", "auto")).lower()
                if target_type not in ("outward", "stock", "auto"):
                    target_type = "auto"
                rows, detected_col = engine.parse_tabular_upload(filename, raw_bytes, target_type=target_type, return_meta=True)
                return self._send_json({"rows": rows, "count": len(rows), "detected_column": detected_col})
            except Exception as exc:
                return self._send_json({"error": f"Failed to parse file: {exc}"}, status=400)

        if path == "/api/tally/parse-combined":
            user = self._require_perm("can_upload")
            if not user:
                return
            import base64
            filename = os.path.basename(str(body.get("filename", "tally.xls")))
            b64 = str(body.get("content_base64", ""))
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64, validate=True)
                if len(raw_bytes) > MAX_UPLOAD_BYTES:
                    return self._send_json({"error": "File exceeds 12 MB limit"}, status=413)
                parsed_tally = engine.parse_tally_combined(filename, raw_bytes)
                return self._send_json(parsed_tally)
            except Exception as exc:
                return self._send_json({"error": f"Failed to parse Tally file: {exc}"}, status=400)

        with auth.DATA_LOCK:
            store = engine.ensure_store()

            if path == "/api/tally/apply-combined":
                user = self._require_perm("can_upload")
                if not user:
                    return
                outward_rows = body.get("outward_rows", [])
                stock_rows = body.get("stock_rows", [])
                if not isinstance(outward_rows, list) or not isinstance(stock_rows, list) or (not outward_rows and not stock_rows):
                    return self._send_json({"error": "outward_rows or stock_rows is required"}, status=400)

                period_label = (body.get("period_label") or "").strip()
                stock_as_of = (body.get("stock_as_of") or period_label).strip()
                if outward_rows and not period_label:
                    return self._send_json({"error": "period_label is required when outward rows are present"}, status=400)
                if not outward_rows and not stock_as_of:
                    return self._send_json({"error": "stock_as_of date is required"}, status=400)
                days = body.get("days")
                try:
                    days_int = int(days) if days not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    return self._send_json({"error": "days must be an integer between 1 and 31"}, status=400)
                if days_int is not None and (days_int < 1 or days_int > 31):
                    return self._send_json({"error": "days must be between 1 and 31"}, status=400)

                replace_existing = bool(body.get("replace_existing", True))
                zero_missing = bool(body.get("zero_missing", True))
                confirm_future = bool(body.get("confirm_future", False))

                if not confirm_future:
                    for chk_lbl in ([period_label] if outward_rows else []) + [stock_as_of]:
                        is_fut, dt_val, today_ist = engine.is_future_date_label(chk_lbl)
                        if is_fut:
                            return self._send_json({
                                "error": f"Date '{chk_lbl}' ({dt_val.strftime('%d-%b-%Y')}) is in the future compared to today ({today_ist.strftime('%d-%b-%Y')}). Set the actual cutoff date (e.g. 10-Dec-26) and active days first.",
                                "code": "FUTURE_DATE",
                            }, status=400)

                log_lbl = period_label if outward_rows else stock_as_of
                orig_fn = (body.get("uploaded_file") or {}).get("filename") or ""
                recent_ups = auth.list_uploads(limit=1)
                if recent_ups:
                    last_u = recent_ups[0]
                    try:
                        last_ts = datetime.datetime.fromisoformat(last_u.get("timestamp", ""))
                        secs_ago = abs((datetime.datetime.now() - last_ts).total_seconds())
                    except Exception:
                        secs_ago = 999
                    if secs_ago <= 15 and last_u.get("label") == log_lbl and last_u.get("original_filename") == orig_fn and last_u.get("uploaded_by") == user["username"]:
                        return self._send_json({
                            "ok": True,
                            "deduplicated": True,
                            "cloud_synced": True,
                            "upload_record": last_u,
                            "stock_as_of": store.get("stock_as_of", stock_as_of),
                            "matched": last_u.get("matched_count", 0),
                            "added_new": last_u.get("added_new", 0),
                            "new_items_detail": [],
                            "report": engine.build_upload_report(store),
                        })

                bk = auth.create_backup(f"before_tally_{log_lbl}", actor=user["username"])
                res_out = engine.add_monthly_outward(store, period_label, days_int, outward_rows, replace_existing=replace_existing) if outward_rows else {"matched": 0, "added_new": 0, "new_items_detail": [], "period": None}
                res_stk = engine.update_current_stock(store, stock_as_of, stock_rows, zero_missing=zero_missing) if stock_rows else {"matched": 0, "added_new": 0, "new_items_detail": [], "stock_as_of": stock_as_of}

                seen_new = {}
                for d in (res_out.get("new_items_detail", []) + res_stk.get("new_items_detail", [])):
                    seen_new[d["name"]] = d
                new_items_detail = list(seen_new.values())

                up_rec = _archive_upload_payload(
                    "tally_summary" if outward_rows else "stock",
                    log_lbl,
                    body.get("uploaded_file"),
                    outward_rows or stock_rows,
                    max(res_out.get("matched", 0), res_stk.get("matched", 0)),
                    len(new_items_detail),
                    user["username"],
                    bk["filename"] if bk else None,
                )
                detail_msg = (
                    f"Imported Tally {period_label} (Outward: {sum(r.get('qty', 0) for r in outward_rows)} sheets, Stock as of {stock_as_of}: {sum(r.get('qty', 0) for r in stock_rows)} sheets)"
                    if outward_rows
                    else f"Imported Tally Closing Stock as of {stock_as_of} ({sum(r.get('qty', 0) for r in stock_rows)} sheets; outward unchanged)"
                )
                auth.log_event(
                    user["username"],
                    "UPLOAD_TALLY_SUMMARY" if outward_rows else "UPLOAD_STOCK",
                    detail_msg,
                    backup_file=bk["filename"] if bk else None,
                    upload_id=up_rec["id"] if up_rec else None,
                    upload_filename=up_rec["original_filename"] if up_rec else None,
                )
                files = ["stock_store.json", "audit_log.json", "uploads_index.json"]
                if bk:
                    files.append(f"backups/{bk['filename']}")
                if up_rec:
                    files.append(f"uploads/{up_rec['stored_filename']}")
                synced, sync_msg = auth.sync_to_cloud(files, f"Tally {'summary ' + period_label if outward_rows else 'stock ' + stock_as_of} by {user['username']}")
                return self._send_json({
                    "ok": True,
                    "cloud_synced": synced,
                    "cloud_msg": sync_msg,
                    "upload_record": up_rec,
                    "period": res_out.get("period"),
                    "stock_as_of": res_stk.get("stock_as_of"),
                    "matched": max(res_out.get("matched", 0), res_stk.get("matched", 0)),
                    "added_new": len(new_items_detail),
                    "new_items_detail": new_items_detail,
                    "report": engine.build_upload_report(store),
                })

            if path == "/api/outward/add":
                user = self._require_perm("can_upload")
                if not user:
                    return
                period_label = (body.get("period_label") or "").strip()
                if not period_label:
                    return self._send_json({"error": "period_label is required"}, status=400)
                days = body.get("days")
                try:
                    days_int = int(days) if days not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    return self._send_json({"error": "days must be an integer between 1 and 31"}, status=400)
                if days_int is not None and (days_int < 1 or days_int > 31):
                    return self._send_json({"error": "days must be between 1 and 31"}, status=400)
                entries = body.get("entries", [])
                if not isinstance(entries, list) or not entries:
                    return self._send_json({"error": "entries list is required"}, status=400)
                replace_existing = bool(body.get("replace_existing", True))

                bk = auth.create_backup(f"before_outward_{period_label}", actor=user["username"])
                res = engine.add_monthly_outward(store, period_label, days_int, entries, replace_existing=replace_existing)
                up_rec = _archive_upload_payload(
                    "outward", period_label, body.get("uploaded_file"), entries,
                    res["matched"], res["added_new"], user["username"],
                    bk["filename"] if bk else None,
                )
                auth.log_event(
                    user["username"],
                    "UPLOAD_OUTWARD",
                    f"Saved outward for {period_label} (matched {res['matched']}, new {res['added_new']})",
                    backup_file=bk["filename"] if bk else None,
                    upload_id=up_rec["id"] if up_rec else None,
                    upload_filename=up_rec["original_filename"] if up_rec else None,
                )
                files = ["stock_store.json", "audit_log.json", "uploads_index.json"]
                if bk:
                    files.append(f"backups/{bk['filename']}")
                if up_rec:
                    files.append(f"uploads/{up_rec['stored_filename']}")
                synced, sync_msg = auth.sync_to_cloud(files, f"Upload outward {period_label} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced, "cloud_msg": sync_msg, "upload_record": up_rec, **res})

            if path == "/api/stock/update":
                user = self._require_perm("can_upload")
                if not user:
                    return
                stock_as_of = (body.get("stock_as_of") or "").strip()
                entries = body.get("entries", [])
                if not isinstance(entries, list) or not entries:
                    return self._send_json({"error": "entries list is required"}, status=400)
                zero_missing = bool(body.get("zero_missing", False))

                bk = auth.create_backup(f"before_stock_{stock_as_of or 'update'}", actor=user["username"])
                res = engine.update_current_stock(store, stock_as_of, entries, zero_missing=zero_missing)
                up_rec = _archive_upload_payload(
                    "stock", res["stock_as_of"] or "Latest", body.get("uploaded_file"), entries,
                    res["matched"], res["added_new"], user["username"],
                    bk["filename"] if bk else None,
                )
                auth.log_event(
                    user["username"],
                    "UPLOAD_STOCK",
                    f"Updated current stock as of {res['stock_as_of']} (matched {res['matched']}, new {res['added_new']})",
                    backup_file=bk["filename"] if bk else None,
                    upload_id=up_rec["id"] if up_rec else None,
                    upload_filename=up_rec["original_filename"] if up_rec else None,
                )
                files = ["stock_store.json", "audit_log.json", "uploads_index.json"]
                if bk:
                    files.append(f"backups/{bk['filename']}")
                if up_rec:
                    files.append(f"uploads/{up_rec['stored_filename']}")
                synced, sync_msg = auth.sync_to_cloud(files, f"Update stock {res['stock_as_of']} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced, "cloud_msg": sync_msg, "upload_record": up_rec, **res})

            if path == "/api/periods/relabel":
                user = self._require_perm("can_edit_items")
                if not user:
                    return
                old_id = (body.get("period_id") or "").strip()
                new_label = (body.get("new_label") or "").strip()
                if not old_id or not new_label:
                    return self._send_json({"error": "period_id and new_label are required"}, status=400)
                new_days = body.get("new_days")
                try:
                    new_days_int = int(new_days) if new_days not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    return self._send_json({"error": "new_days must be an integer 1..31"}, status=400)
                new_stock_as_of = (body.get("new_stock_as_of") or "").strip() or None
                bk = auth.create_backup(f"before_relabel_{old_id}", actor=user["username"])
                try:
                    res = engine.relabel_period(store, old_id, new_label, new_days=new_days_int, new_stock_as_of=new_stock_as_of)
                except ValueError as ve:
                    return self._send_json({"error": str(ve)}, status=404)
                auth.log_event(
                    user["username"],
                    "RELABEL_PERIOD",
                    f"Corrected period {old_id} -> {res['new_period']['label']} ({res['new_period']['days']} days, stock_as_of={res['stock_as_of']})",
                    backup_file=bk["filename"] if bk else None,
                )
                files = ["stock_store.json", "audit_log.json"]
                if bk:
                    files.append(f"backups/{bk['filename']}")
                synced, sync_msg = auth.sync_to_cloud(files, f"Fix period {old_id} -> {res['new_period']['label']} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced, "cloud_msg": sync_msg, **res})

            if path == "/api/item/update":
                user = self._require_perm("can_edit_items")
                if not user:
                    return
                sr = body.get("sr")
                match_name = body.get("match_name")
                target_item = None
                for it in store["items"]:
                    if (sr is not None and it["sr"] == int(sr)) or (match_name and it["name"] == match_name):
                        target_item = it
                        break
                if not target_item:
                    return self._send_json({"error": "Item not found"}, status=404)

                bk = auth.create_backup(f"before_edit_sr{target_item['sr']}", actor=user["username"])
                name_changed = False
                if "name" in body and str(body["name"]).strip():
                    new_name = str(body["name"]).strip()
                    if new_name != target_item["name"]:
                        target_item["name"] = new_name
                        name_changed = True
                if name_changed:
                    meta = engine.classify_item(target_item["name"])
                    target_item["thickness"] = meta["thickness"]
                    target_item["size"] = meta["size"]
                    target_item["family"] = meta["family"]

                if "current_stock" in body:
                    target_item["current_stock"] = engine.safe_num(body["current_stock"], min_val=0.0)
                if "category" in body and body["category"]:
                    target_item["category"] = str(body["category"]).strip()
                if "thickness" in body and str(body["thickness"]).strip():
                    target_item["thickness"] = str(body["thickness"]).strip()
                if "size" in body and str(body["size"]).strip():
                    target_item["size"] = str(body["size"]).strip()
                if "family" in body and str(body["family"]).strip():
                    target_item["family"] = str(body["family"]).strip()
                if "discontinued" in body:
                    target_item["discontinued"] = bool(body["discontinued"])
                if "show_in_stock_report" in body:
                    val_sr = body["show_in_stock_report"]
                    target_item["show_in_stock_report"] = None if val_sr is None else bool(val_sr)
                if "notes" in body:
                    target_item["notes"] = str(body["notes"])
                if isinstance(body.get("outward"), dict):
                    valid_pids = {p["id"] for p in store.get("periods", [])}
                    for pid, val in body["outward"].items():
                        if pid in valid_pids:
                            target_item.setdefault("outward", {})[pid] = engine.safe_num(val, min_val=0.0)

                engine.save_store(store)
                auth.log_event(
                    user["username"],
                    "EDIT_ITEM",
                    f"Edited #{target_item['sr']} {target_item['name']} (Cat: {target_item['category']}, Stock: {target_item['current_stock']})",
                    backup_file=bk["filename"] if bk else None,
                )
                files = ["stock_store.json", "audit_log.json"] + ([f"backups/{bk['filename']}"] if bk else [])
                synced, _ = auth.sync_to_cloud(files, f"Edit #{target_item['sr']} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced})

            if path == "/api/item/add":
                user = self._require_perm("can_edit_items")
                if not user:
                    return
                name = (body.get("name") or "").strip()
                if not name:
                    return self._send_json({"error": "Item name is required"}, status=400)
                bk = auth.create_backup("before_add_item", actor=user["username"])
                meta = engine.classify_item(name)
                next_sr = max([it["sr"] for it in store["items"]], default=0) + 1
                stk = engine.safe_num(body.get("current_stock", 0), min_val=0.0)
                cat = (body.get("category") or meta["category"]).strip()
                store["items"].append({
                    "sr": next_sr,
                    "name": name,
                    "category": cat,
                    "thickness": meta["thickness"],
                    "size": meta["size"],
                    "family": meta["family"],
                    "brand": meta["brand"],
                    "discontinued": bool(body.get("discontinued", meta["discontinued"])),
                    "outward": {},
                    "current_stock": stk,
                    "notes": str(body.get("notes", "")),
                })
                engine.save_store(store)
                auth.log_event(
                    user["username"],
                    "ADD_ITEM",
                    f"Added #{next_sr} {name} ({cat}, Stock: {stk})",
                    backup_file=bk["filename"] if bk else None,
                )
                files = ["stock_store.json", "audit_log.json"] + ([f"backups/{bk['filename']}"] if bk else [])
                synced, _ = auth.sync_to_cloud(files, f"Add #{next_sr} {name} by {user['username']}")
                return self._send_json({"ok": True, "sr": next_sr, "cloud_synced": synced})

            if path == "/api/item/delete":
                user = self._require_perm("can_delete_items")
                if not user:
                    return
                sr = body.get("sr")
                if sr is None:
                    return self._send_json({"error": "sr is required"}, status=400)
                try:
                    sr_int = int(sr)
                except (TypeError, ValueError):
                    return self._send_json({"error": "Invalid sr"}, status=400)
                target = next((it for it in store["items"] if it["sr"] == sr_int), None)
                if not target:
                    return self._send_json({"error": "Item not found"}, status=404)
                bk = auth.create_backup(f"before_delete_sr{sr_int}", actor=user["username"])
                store["items"] = [it for it in store["items"] if it["sr"] != sr_int]
                engine.save_store(store)
                auth.log_event(
                    user["username"],
                    "DELETE_ITEM",
                    f"Deleted #{sr_int} {target['name']}",
                    backup_file=bk["filename"] if bk else None,
                )
                files = ["stock_store.json", "audit_log.json"] + ([f"backups/{bk['filename']}"] if bk else [])
                synced, _ = auth.sync_to_cloud(files, f"Delete #{sr_int} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced})

            # Admin Portal Actions
            if path == "/api/admin/backup/create":
                user = self._require_perm("is_admin")
                if not user:
                    return
                reason = (body.get("reason") or "manual_snapshot").strip()
                bk = auth.create_backup(reason, actor=user["username"])
                auth.log_event(user["username"], "CREATE_BACKUP", f"Created manual snapshot ({reason})", backup_file=bk["filename"] if bk else None)
                files = ["audit_log.json"] + ([f"backups/{bk['filename']}"] if bk else [])
                synced, _ = auth.sync_to_cloud(files, f"Manual backup ({reason}) by {user['username']}")
                return self._send_json({"ok": True, "backup": bk, "cloud_synced": synced})

            if path == "/api/admin/backup/restore":
                user = self._require_perm("is_admin")
                if not user:
                    return
                fname = (body.get("filename") or "").strip()
                try:
                    res = auth.restore_backup(fname, actor=user["username"])
                    sb = res.get("safety_backup")
                    files = ["stock_store.json", "audit_log.json"] + ([f"backups/{sb['filename']}"] if sb else [])
                    synced, _ = auth.sync_to_cloud(files, f"Restore {fname} by {user['username']}")
                    return self._send_json({"ok": True, "cloud_synced": synced, **res})
                except Exception as exc:
                    return self._send_json({"error": str(exc)}, status=400)

            if path == "/api/admin/users/save":
                user = self._require_perm("is_admin")
                if not user:
                    return
                uname = (body.get("username") or "").strip()
                if not re.match(r"^[A-Za-z0-9_.-]{2,32}$", uname):
                    return self._send_json({"error": "Username must be 2–32 characters (letters, numbers, _, ., -)"}, status=400)
                users_data = auth.ensure_users()
                existing = next((u for u in users_data["users"] if u["username"].lower() == uname.lower()), None)
                perms = body.get("permissions") or {}
                clean_perms = {p: bool(perms.get(p, False)) for p in auth.ALL_PERMISSIONS}
                clean_perms["can_view"] = True

                if existing:
                    existing["display_name"] = (body.get("display_name") or existing["display_name"]).strip()
                    existing["role"] = "admin" if clean_perms["is_admin"] else "uploader"
                    new_active = bool(body.get("active", True))
                    if existing["username"].lower() == user["username"].lower():
                        clean_perms["is_admin"] = True
                        new_active = True
                    if not new_active and existing.get("active", True):
                        existing["token_version"] = int(existing.get("token_version", 1)) + 1
                    existing["active"] = new_active
                    existing["permissions"] = clean_perms
                    if body.get("password"):
                        existing["password_hash"] = auth.hash_password(str(body["password"]))
                        existing["token_version"] = int(existing.get("token_version", 1)) + 1
                    auth.log_event(user["username"], "UPDATE_USER", f"Updated user '{existing['username']}' ({existing['role']})")
                else:
                    pw = str(body.get("password") or "")
                    if not pw:
                        return self._send_json({"error": "Password is required for new user"}, status=400)
                    import datetime
                    users_data["users"].append({
                        "username": uname,
                        "display_name": (body.get("display_name") or uname).strip(),
                        "role": "admin" if clean_perms["is_admin"] else "uploader",
                        "password_hash": auth.hash_password(pw),
                        "token_version": 1,
                        "active": bool(body.get("active", True)),
                        "permissions": clean_perms,
                        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                    })
                    auth.log_event(user["username"], "CREATE_USER", f"Created user '{uname}' ({'admin' if clean_perms['is_admin'] else 'uploader'})")

                auth.save_users(users_data)
                synced, _ = auth.sync_to_cloud(["users.json", "audit_log.json"], f"Save user {uname} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced})

            if path == "/api/admin/users/delete":
                user = self._require_perm("is_admin")
                if not user:
                    return
                uname = (body.get("username") or "").strip()
                if uname.lower() == user["username"].lower():
                    return self._send_json({"error": "Cannot delete your own logged-in admin account"}, status=400)
                users_data = auth.ensure_users()
                before = len(users_data["users"])
                users_data["users"] = [u for u in users_data["users"] if u["username"].lower() != uname.lower()]
                if len(users_data["users"]) == before:
                    return self._send_json({"error": "User not found"}, status=404)
                auth.save_users(users_data)
                auth.log_event(user["username"], "DELETE_USER", f"Deleted user '{uname}'")
                synced, _ = auth.sync_to_cloud(["users.json", "audit_log.json"], f"Delete user {uname} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced})

            # --- Customer Calling CRM Endpoints ---
            if path == "/api/customers/call":
                user = self._require_perm("can_view")
                if not user:
                    return
                cstore = customers.ensure_customers_store()
                kind = str(body.get("kind") or "customer").strip().lower()
                if kind not in ("customer", "non_customer"):
                    return self._send_json({"error": "kind must be 'customer' or 'non_customer'"}, status=400)
                cid = str(body.get("id") or "").strip()
                status_val = str(body.get("status") or "").strip().lower()
                remark = str(body.get("remark") or "")
                follow_up = body.get("follow_up_date")
                snooze_days = body.get("snooze_days")
                is_regular = body.get("is_regular")
                try:
                    updated = customers.log_contact_call(
                        cstore, kind, cid, status_val, remark, user["username"],
                        follow_up_date=follow_up, snooze_days=snooze_days, is_regular=is_regular,
                    )
                except ValueError as ve:
                    return self._send_json({"error": str(ve)}, status=400)
                target_lbl = updated.get("firm_name") or updated.get("person_name") or updated.get("customer_name") or cid
                status_map = {
                    "picked": "Picked Up",
                    "missed": "Didn't Pick Up",
                    "snooze": "Scheduled Callback",
                    "ordered": "Already Ordered",
                    "let_know": "Will Let Us Know",
                    "note": "Note",
                }
                status_txt = status_map.get(status_val, status_val)
                auth.log_event(user["username"], "CUSTOMER_CALL", f"{status_txt}: {target_lbl} ({cid}) — {remark[:80]}")
                customers.schedule_cloud_sync(f"Call log {cid} ({status_val}) by {user['username']}")
                full_payload = customers.build_customers_payload(cstore)
                return self._send_json({
                    "ok": True,
                    "contact": updated,
                    "kpis": full_payload["kpis"],
                    "recent_calls": full_payload["recent_calls"][:50],
                })

            if path == "/api/customers/regular":
                user = self._require_perm("can_view")
                if not user:
                    return
                cstore = customers.ensure_customers_store()
                cid = str(body.get("id") or "").strip()
                is_reg = body.get("is_regular")
                try:
                    updated = customers.toggle_regular_customer(cstore, cid, is_reg)
                except ValueError as ve:
                    return self._send_json({"error": str(ve)}, status=400)
                nm = updated.get("firm_name") or updated.get("customer_name") or cid
                auth.log_event(user["username"], "REGULAR_CUSTOMER", f"Set regular={updated['is_regular']} for {nm} ({cid})")
                customers.schedule_cloud_sync(f"Regular flag {cid} by {user['username']}")
                full_payload = customers.build_customers_payload(cstore)
                return self._send_json({"ok": True, "contact": updated, "kpis": full_payload["kpis"]})

            if path == "/api/customers/save":
                user = self._current_user()
                if not user:
                    return self._send_json({"error": "Authentication required"}, status=401)
                if not (auth.has_perm(user, "can_upload") or auth.has_perm(user, "can_edit_items")):
                    return self._send_json({"error": "Permission denied"}, status=403)
                cstore = customers.ensure_customers_store()
                kind = str(body.get("kind") or "customer").strip().lower()
                if kind not in ("customer", "non_customer"):
                    return self._send_json({"error": "kind must be 'customer' or 'non_customer'"}, status=400)
                contact_data = body.get("contact") if isinstance(body.get("contact"), dict) else body
                try:
                    saved = customers.upsert_contact(cstore, kind, contact_data)
                except ValueError as ve:
                    return self._send_json({"error": str(ve)}, status=400)
                nm = saved.get("firm_name") or saved.get("person_name") or saved.get("customer_name") or saved["id"]
                auth.log_event(user["username"], "SAVE_CONTACT", f"Saved {kind} {saved['id']} ({nm})")
                synced, _ = auth.sync_to_cloud(["customers_store.json", "audit_log.json"], f"Save contact {saved['id']} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced, "contact": saved})

            if path == "/api/customers/delete":
                user = self._require_perm("can_delete_items")
                if not user:
                    return
                cstore = customers.ensure_customers_store()
                kind = str(body.get("kind") or "customer").strip().lower()
                cid = str(body.get("id") or "").strip()
                removed = customers.delete_contact(cstore, kind, cid)
                if not removed:
                    return self._send_json({"error": "Contact not found"}, status=404)
                nm = removed.get("firm_name") or removed.get("person_name") or cid
                auth.log_event(user["username"], "DELETE_CONTACT", f"Deleted {kind} {cid} ({nm})")
                synced, _ = auth.sync_to_cloud(["customers_store.json", "audit_log.json"], f"Delete contact {cid} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced})

            if path == "/api/customers/import":
                user = self._require_perm("can_upload")
                if not user:
                    return
                import base64
                filename = os.path.basename(str(body.get("filename") or "Customer_Master.xlsx"))
                b64 = str(body.get("content_base64") or "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                try:
                    raw_bytes = base64.b64decode(b64, validate=True)
                    if len(raw_bytes) > MAX_UPLOAD_BYTES:
                        return self._send_json({"error": "File exceeds 12 MB limit"}, status=413)
                    replace_mode = "replace" if str(body.get("mode") or "merge") == "replace" else "merge"
                    cstore = customers.ensure_customers_store()
                    res = customers.import_customer_workbook(cstore, raw_bytes, filename, replace_mode=replace_mode)
                except Exception as exc:
                    return self._send_json({"error": f"Failed to import Customer Excel: {exc}"}, status=400)
                auth.log_event(
                    user["username"],
                    "IMPORT_CUSTOMERS",
                    f"Imported {filename}: {res['total_customers']} customers ({res['added_customers']} new), {res['total_non_customers']} non-customers",
                )
                synced, _ = auth.sync_to_cloud(["customers_store.json", "audit_log.json"], f"Import customers {filename} by {user['username']}")
                return self._send_json({"ok": True, "cloud_synced": synced, **res, "payload": customers.build_customers_payload(cstore)})

        return self._send_json({"error": "Unknown endpoint"}, status=404)


def safe_fn_part(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "latest").strip("_") or "latest"


def _archive_upload_payload(
    upload_type: str,
    label: str,
    uploaded_file: dict | None,
    entries: list[dict],
    matched: int,
    added_new: int,
    actor: str,
    backup_file: str | None,
) -> dict | None:
    """Save original uploaded Excel/CSV bytes (or generate a CSV record for pasted entries)."""
    import base64
    import csv
    import io

    raw_bytes = None
    orig_name = None
    if isinstance(uploaded_file, dict) and uploaded_file.get("content_base64"):
        orig_name = os.path.basename(str(uploaded_file.get("filename") or f"{upload_type}_{label}.xlsx"))
        b64 = str(uploaded_file["content_base64"])
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        try:
            decoded = base64.b64decode(b64, validate=True)
            if len(decoded) <= MAX_UPLOAD_BYTES:
                raw_bytes = decoded
        except Exception:
            raw_bytes = None

    if raw_bytes is None:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["SR", "Particulars", "Qty"])
        for e in entries:
            w.writerow([e.get("sr", ""), e.get("name", ""), e.get("qty", 0)])
        raw_bytes = buf.getvalue().encode("utf-8")
        orig_name = f"pasted_{upload_type}_{safe_fn_part(label)}.csv"

    return auth.save_uploaded_file(
        upload_type=upload_type,
        label=label,
        original_filename=orig_name,
        content_bytes=raw_bytes,
        row_count=len(entries),
        matched_count=matched,
        added_new=added_new,
        actor=actor,
        backup_file=backup_file,
    )


def run():
    if auth.cloud_sync.is_enabled():
        ok_pull, msg_pull = auth.cloud_sync.pull_on_startup(str(auth.DATA_DIR))
        print(f"CloudSync startup pull: {ok_pull} — {msg_pull}")
    engine.ensure_store()
    auth.ensure_users()
    if not auth.list_backups():
        bk = auth.create_backup("initial_baseline", actor="system")
        auth.log_event("system", "SYSTEM_INIT", "Initialized Mehta Impex baseline snapshot")
        if bk:
            auth.sync_to_cloud(["stock_store.json", "users.json", "audit_log.json", f"backups/{bk['filename']}"], "Initial baseline sync")
    if not auth.list_uploads() and engine.DEFAULT_UPLOADED_XLS.exists():
        raw_xls = engine.DEFAULT_UPLOADED_XLS.read_bytes()
        rec = auth.save_uploaded_file(
            upload_type="baseline",
            label="21-NOV",
            original_filename="Mehta_Impex_Baseline_21_NOV.xls",
            content_bytes=raw_xls,
            row_count=len(engine.ensure_store().get("items", [])),
            matched_count=len(engine.ensure_store().get("items", [])),
            added_new=0,
            actor="system",
            backup_file=None,
        )
        auth.log_event(
            "system",
            "BASELINE_IMPORT",
            "Archived initial 21-NOV Excel workbook",
            upload_id=rec["id"],
            upload_filename=rec["original_filename"],
        )

    host = os.environ.get("HOST") or ("0.0.0.0" if (os.environ.get("RENDER") or os.environ.get("PORT")) else "127.0.0.1")
    server = ThreadingHTTPServer((host, PORT), DashboardHandler)
    print(f"Mehta Impex Stock Dashboard listening on http://{host}:{PORT}")
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    run()
