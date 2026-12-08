from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from cloud_sync import CloudDataSync

DATA_DIR = Path(os.environ.get("DATA_DIR") or (BASE_DIR / "data")).resolve()
USERS_PATH = DATA_DIR / "users.json"
AUDIT_PATH = DATA_DIR / "audit_log.json"
BACKUPS_DIR = DATA_DIR / "backups"
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_INDEX_PATH = DATA_DIR / "uploads_index.json"
SECRET_PATH = DATA_DIR / ".session_secret"
STORE_PATH = DATA_DIR / "stock_store.json"

DATA_LOCK = threading.RLock()
cloud_sync = CloudDataSync()
_LOGIN_FAILS: dict[str, list[float]] = {}
MAX_LOGIN_FAILS = 5
LOCKOUT_SECONDS = 60

ALL_PERMISSIONS = [
    "can_view",
    "can_upload",
    "can_export",
    "can_edit_items",
    "can_delete_items",
    "is_admin",
]


def sync_to_cloud(rel_paths: list[str], message: str) -> tuple[bool, str]:
    """Push updated data files to private GitHub backup repo when configured."""
    if not cloud_sync.is_enabled():
        return False, "local_only"
    return cloud_sync.push_files(str(DATA_DIR), rel_paths, message)


def atomic_write_json(path: Path, data: dict | list) -> None:
    """Thread-safe, crash-safe atomic JSON write (rejects NaN/Infinity)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
    payload = json.dumps(data, indent=2, allow_nan=False)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _get_secret() -> bytes:
    env_sec = os.environ.get("SESSION_SECRET", "").strip()
    if env_sec:
        return env_sec.encode("utf-8")
    with DATA_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if SECRET_PATH.exists():
            return SECRET_PATH.read_bytes().strip()
        sec = secrets.token_hex(32).encode("utf-8")
        SECRET_PATH.write_bytes(sec)
        try:
            os.chmod(SECRET_PATH, 0o600)
        except OSError:
            pass
        return sec


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        alg, salt, hexdigest = stored.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), hexdigest)
    except Exception:
        return False


def ensure_users() -> dict:
    with DATA_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if USERS_PATH.exists():
            with open(USERS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            changed = False
            for u in data.get("users", []):
                if "token_version" not in u:
                    u["token_version"] = 1
                    changed = True
            if changed:
                save_users(data)
            return data

        default_users = {
            "users": [
                {
                    "username": "admin",
                    "display_name": "Admin",
                    "role": "admin",
                    "password_hash": hash_password("admin"),
                    "token_version": 1,
                    "active": True,
                    "permissions": {
                        "can_view": True,
                        "can_upload": True,
                        "can_export": True,
                        "can_edit_items": True,
                        "can_delete_items": True,
                        "is_admin": True,
                    },
                    "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                },
                {
                    "username": "user",
                    "display_name": "Staff (View & Upload)",
                    "role": "uploader",
                    "password_hash": hash_password("user"),
                    "token_version": 1,
                    "active": True,
                    "permissions": {
                        "can_view": True,
                        "can_upload": True,
                        "can_export": True,
                        "can_edit_items": False,
                        "can_delete_items": False,
                        "is_admin": False,
                    },
                    "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                },
            ]
        }
        save_users(default_users)
        return default_users


def save_users(data: dict) -> None:
    with DATA_LOCK:
        atomic_write_json(USERS_PATH, data)


def find_user(username: str) -> dict | None:
    data = ensure_users()
    u_low = (username or "").strip().lower()
    for u in data.get("users", []):
        if u["username"].lower() == u_low:
            return u
    return None


def check_rate_limit(key: str) -> int:
    """Return remaining lockout seconds (>0) if locked out, else 0."""
    now = time.time()
    with DATA_LOCK:
        stamps = [t for t in _LOGIN_FAILS.get(key, []) if now - t < LOCKOUT_SECONDS]
        _LOGIN_FAILS[key] = stamps
        if len(stamps) >= MAX_LOGIN_FAILS:
            return max(1, int(LOCKOUT_SECONDS - (now - stamps[0])))
        return 0


def record_login_failure(key: str) -> None:
    now = time.time()
    with DATA_LOCK:
        stamps = [t for t in _LOGIN_FAILS.get(key, []) if now - t < LOCKOUT_SECONDS]
        stamps.append(now)
        _LOGIN_FAILS[key] = stamps


def clear_login_failures(key: str) -> None:
    with DATA_LOCK:
        _LOGIN_FAILS.pop(key, None)


def authenticate(username: str, password: str) -> dict | None:
    user = find_user(username)
    if not user or not user.get("active", True):
        # Constant-time dummy check to avoid username enumeration timing side-channel
        verify_password(password, hash_password("dummy-timing-check"))
        return None
    if not verify_password(password, user.get("password_hash", "")):
        return None
    return user


def is_default_admin_password() -> bool:
    u = find_user("admin")
    return bool(u and verify_password("admin", u.get("password_hash", "")))


def public_user(user: dict) -> dict:
    return {
        "username": user["username"],
        "display_name": user.get("display_name") or user["username"],
        "role": user.get("role", "uploader"),
        "active": user.get("active", True),
        "permissions": user.get("permissions", {}),
        "created_at": user.get("created_at", ""),
    }


def create_session_token(user: dict, ttl_hours: int = 24 * 7) -> str:
    exp = int(datetime.datetime.now().timestamp()) + ttl_hours * 3600
    payload_obj = {
        "u": user["username"],
        "tv": int(user.get("token_version", 1)),
        "exp": exp,
    }
    payload = base64.urlsafe_b64encode(json.dumps(payload_obj).encode("utf-8")).decode("ascii")
    sig = hmac.new(_get_secret(), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        payload, sig = token.split(".", 1)
        expected = hmac.new(_get_secret(), payload.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8"))
        if int(data.get("exp", 0)) < int(datetime.datetime.now().timestamp()):
            return None
        user = find_user(data.get("u", ""))
        if not user or not user.get("active", True):
            return None
        if int(data.get("tv", 1)) != int(user.get("token_version", 1)):
            return None
        return user
    except Exception:
        return None


def has_perm(user: dict | None, perm: str) -> bool:
    if not user:
        return False
    perms = user.get("permissions", {})
    if perms.get("is_admin"):
        return True
    return bool(perms.get(perm, False))


# --- Audit Log & Timestamped Backups ---

def create_backup(reason: str, actor: str = "system") -> dict | None:
    """Create a timestamped snapshot copy of stock_store.json before mutations."""
    with DATA_LOCK:
        if not STORE_PATH.exists():
            return None
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now()
        ts_slug = now.strftime("%Y%m%d_%H%M%S_%f")[:19]
        safe_reason = "".join(c if c.isalnum() or c in "-_" else "_" for c in reason)[:40].strip("_") or "snapshot"
        fname = f"backup_{ts_slug}_{safe_reason}.json"
        dest = BACKUPS_DIR / fname
        shutil.copy2(STORE_PATH, dest)

        try:
            with open(dest, "r", encoding="utf-8") as f:
                st = json.load(f)
            sku_count = len(st.get("items", []))
            total_stock = round(sum(float(it.get("current_stock", 0) or 0) for it in st.get("items", [])), 2)
            stock_as_of = st.get("stock_as_of", "")
            period_count = len(st.get("periods", []))
        except Exception:
            sku_count, total_stock, stock_as_of, period_count = 0, 0, "", 0

        return {
            "filename": fname,
            "timestamp": now.isoformat(timespec="seconds"),
            "reason": reason,
            "actor": actor,
            "sku_count": sku_count,
            "period_count": period_count,
            "total_stock": total_stock,
            "stock_as_of": stock_as_of,
        }


def list_backups() -> list[dict]:
    with DATA_LOCK:
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        out = []
        for p in sorted(BACKUPS_DIR.glob("backup_*.json"), reverse=True):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    st = json.load(f)
                sku_count = len(st.get("items", []))
                total_stock = round(sum(float(it.get("current_stock", 0) or 0) for it in st.get("items", [])), 2)
                stock_as_of = st.get("stock_as_of", "")
                period_count = len(st.get("periods", []))
            except Exception:
                sku_count, total_stock, stock_as_of, period_count = 0, 0, "", 0
            mtime = datetime.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
            out.append({
                "filename": p.name,
                "timestamp": mtime,
                "size_kb": round(p.stat().st_size / 1024, 1),
                "sku_count": sku_count,
                "period_count": period_count,
                "total_stock": total_stock,
                "stock_as_of": stock_as_of,
            })
        return out


def restore_backup(filename: str, actor: str = "admin") -> dict:
    if not re.match(r"^backup_[A-Za-z0-9_.-]+\.json$", filename or ""):
        raise ValueError("Invalid backup filename")
    with DATA_LOCK:
        base_dir = BACKUPS_DIR.resolve()
        target = (BACKUPS_DIR / filename).resolve()
        try:
            target.relative_to(base_dir)
        except ValueError:
            raise ValueError("Invalid backup path")
        if not target.is_file():
            raise FileNotFoundError("Backup file not found")
        # Validate JSON integrity before overwriting live store
        with open(target, "r", encoding="utf-8") as f:
            parsed = json.load(f)
        if not isinstance(parsed, dict) or "items" not in parsed or "periods" not in parsed:
            raise ValueError("Corrupt backup snapshot")
        safety = create_backup(f"before_restore_{filename}", actor=actor)
        atomic_write_json(STORE_PATH, parsed)
        log_event(actor, "RESTORE_BACKUP", f"Restored snapshot {filename}", backup_file=safety["filename"] if safety else None)
        return {"restored": filename, "safety_backup": safety}


def log_event(
    actor: str,
    action: str,
    details: str,
    backup_file: str | None = None,
    upload_id: str | None = None,
    upload_filename: str | None = None,
    extra: dict | None = None,
) -> None:
    with DATA_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        logs = []
        if AUDIT_PATH.exists():
            try:
                with open(AUDIT_PATH, "r", encoding="utf-8") as f:
                    logs = json.load(f)
            except Exception:
                logs = []
        entry = {
            "id": secrets.token_hex(6),
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            "actor": actor,
            "action": action,
            "details": details,
            "backup_file": backup_file,
            "upload_id": upload_id,
            "upload_filename": upload_filename,
        }
        if extra:
            entry["extra"] = extra
        logs.insert(0, entry)
        logs = logs[:500]
        atomic_write_json(AUDIT_PATH, logs)


def save_uploaded_file(
    upload_type: str,
    label: str,
    original_filename: str,
    content_bytes: bytes,
    row_count: int,
    matched_count: int,
    added_new: int,
    actor: str,
    backup_file: str | None = None,
) -> dict:
    """Persist uploaded Excel/CSV file into data/uploads/ and record metadata in uploads_index.json."""
    with DATA_LOCK:
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now()
        ts_slug = now.strftime("%Y%m%d_%H%M%S")
        uid = secrets.token_hex(5)
        base_orig = os.path.basename(original_filename or "pasted_data.csv")
        safe_orig = re.sub(r"[^A-Za-z0-9._-]+", "_", base_orig).strip("_") or "upload.csv"
        safe_type = re.sub(r"[^a-z0-9_]+", "", upload_type.lower()) or "upload"
        stored_name = f"{ts_slug}_{uid}_{safe_type}_{safe_orig}"
        dest = UPLOADS_DIR / stored_name
        tmp = dest.with_suffix(dest.suffix + f".tmp.{os.getpid()}")
        with open(tmp, "wb") as f:
            f.write(content_bytes)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dest)

        records = list_uploads(limit=500)
        rec = {
            "id": uid,
            "timestamp": now.isoformat(timespec="seconds"),
            "upload_type": upload_type,
            "label": label,
            "original_filename": base_orig,
            "stored_filename": stored_name,
            "size_bytes": len(content_bytes),
            "row_count": int(row_count),
            "matched_count": int(matched_count),
            "added_new": int(added_new),
            "uploaded_by": actor,
            "backup_file": backup_file,
        }
        records.insert(0, rec)
        records = records[:300]
        atomic_write_json(UPLOADS_INDEX_PATH, records)
        return rec


def list_uploads(limit: int = 200) -> list[dict]:
    with DATA_LOCK:
        if not UPLOADS_INDEX_PATH.exists():
            return []
        try:
            with open(UPLOADS_INDEX_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data[:limit]
        except Exception:
            return []


def get_upload_file(upload_id: str) -> tuple[dict, Path] | tuple[None, None]:
    """Safely locate an archived uploaded file by ID."""
    with DATA_LOCK:
        records = list_uploads(limit=500)
        rec = next((r for r in records if r.get("id") == upload_id), None)
        if not rec:
            return None, None
        base_dir = UPLOADS_DIR.resolve()
        target = (UPLOADS_DIR / rec["stored_filename"]).resolve()
        try:
            target.relative_to(base_dir)
        except ValueError:
            return None, None
        if not target.is_file():
            return None, None
        return rec, target


def get_logs(limit: int = 200) -> list[dict]:
    with DATA_LOCK:
        if not AUDIT_PATH.exists():
            return []
        try:
            with open(AUDIT_PATH, "r", encoding="utf-8") as f:
                logs = json.load(f)
            return logs[:limit]
        except Exception:
            return []
