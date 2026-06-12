from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_DATA = BASE_DIR / "data"
DATA_DIR = Path(os.getenv("DATA_DIR", str(_DEFAULT_DATA))).resolve()
DB_PATH = DATA_DIR / "profiles.db"
CERT_DIR = DATA_DIR / "certs"

SESSION_TTL_DAYS = int(os.getenv("SESSION_TTL_DAYS", "14"))
DEFAULT_ADMIN_USERNAME = "rubin"
DEFAULT_ADMIN_PASSWORD = "uejsi2025"
DEFAULT_ADMIN_DISPLAY = "Rubin Qenani"


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _table_has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == column for r in rows)


def password_hash(password: str) -> str:
    if password is None:
        password = ""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256$200000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, rounds_s, salt_hex, digest_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        rounds = int(rounds_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_login_at TEXT DEFAULT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT NULL,
                company_name TEXT NOT NULL,
                nipt TEXT NOT NULL,
                environment TEXT NOT NULL DEFAULT 'test',
                wsdl_url TEXT NOT NULL,
                service_url TEXT NOT NULL,
                operator_code TEXT DEFAULT '',
                business_unit_code TEXT DEFAULT '',
                software_code TEXT DEFAULT '',
                certificate_filename TEXT NOT NULL,
                certificate_path TEXT NOT NULL,
                password_encrypted TEXT DEFAULT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        # Migration for old Railway volumes created before per-user profiles.
        if not _table_has_column(conn, "profiles", "user_id"):
            conn.execute("ALTER TABLE profiles ADD COLUMN user_id INTEGER DEFAULT NULL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute("DELETE FROM sessions WHERE datetime(expires_at) < datetime('now')")
        conn.commit()
    admin_id = ensure_initial_admin()
    assign_unowned_profiles(admin_id)


def ensure_initial_admin() -> int:
    """Force fixed Rubin admin login on every startup.

    Fixed login:
      username: rubin
      password: uejsi2025

    This also keeps old Railway variables from breaking the login.
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?)",
            (DEFAULT_ADMIN_USERNAME,),
        ).fetchone()
        if row:
            user_id = int(row["id"])
            conn.execute(
                "UPDATE users SET display_name = ?, password_hash = ?, role = 'admin', is_active = 1 WHERE id = ?",
                (DEFAULT_ADMIN_DISPLAY, password_hash(DEFAULT_ADMIN_PASSWORD), user_id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role, is_active) VALUES (?, ?, ?, ?, 1)",
                (DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_DISPLAY, password_hash(DEFAULT_ADMIN_PASSWORD), "admin"),
            )
            user_id = int(cur.lastrowid)
        conn.commit()
        return user_id


def assign_unowned_profiles(admin_id: int) -> None:
    """Move old shared profiles to Rubin's user so old data stays visible after migration."""
    with get_conn() as conn:
        conn.execute("UPDATE profiles SET user_id = ? WHERE user_id IS NULL", (admin_id,))
        conn.commit()


def login_user(username: str, password: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE lower(username) = lower(?) AND is_active = 1",
            (username.strip(),),
        ).fetchone()
        if not row:
            return None
        user = row_to_dict(row)
        if not verify_password(password, user["password_hash"]):
            return None
        token = secrets.token_urlsafe(36)
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        conn.execute(
            """
            INSERT INTO sessions (token, user_id, expires_at)
            VALUES (?, ?, datetime('now', ?))
            """,
            (token, user["id"], f"+{SESSION_TTL_DAYS} days"),
        )
        conn.execute("UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?", (user["id"],))
        conn.commit()
        return {"token": token, "user": public_user(user)}


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user.get("id"),
        "username": user.get("username"),
        "display_name": user.get("display_name") or user.get("username"),
        "role": user.get("role", "admin"),
    }


def get_user_by_session(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
              AND u.is_active = 1
              AND datetime(s.expires_at) > datetime('now')
            """,
            (token,),
        ).fetchone()
    return public_user(row_to_dict(row)) if row else None


def logout_session(token: str | None) -> None:
    if not token:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()


def list_users() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, username, display_name, role, is_active, created_at, last_login_at FROM users ORDER BY id"
        ).fetchall()
    return [row_to_dict(r) for r in rows]


def create_or_update_user(username: str, password: str, display_name: str = "", role: str = "admin") -> int:
    username = username.strip()
    if not username or not password:
        raise ValueError("Username dhe password jane te detyrueshme")
    with get_conn() as conn:
        existing = conn.execute("SELECT id FROM users WHERE lower(username)=lower(?)", (username,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE users SET display_name=?, password_hash=?, role=?, is_active=1 WHERE id=?",
                (display_name.strip(), password_hash(password), role, existing["id"]),
            )
            user_id = int(existing["id"])
        else:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
                (username, display_name.strip(), password_hash(password), role),
            )
            user_id = int(cur.lastrowid)
        conn.commit()
        return user_id


def create_profile(data: dict[str, Any], user_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO profiles (
                user_id, company_name, nipt, environment, wsdl_url, service_url,
                operator_code, business_unit_code, software_code,
                certificate_filename, certificate_path, password_encrypted
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                data["company_name"], data["nipt"], data["environment"], data["wsdl_url"], data["service_url"],
                data.get("operator_code", ""), data.get("business_unit_code", ""), data.get("software_code", ""),
                data["certificate_filename"], data["certificate_path"], data.get("password_encrypted")
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_profiles(user_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, user_id, company_name, nipt, environment, wsdl_url, service_url,
                   operator_code, business_unit_code, software_code,
                   certificate_filename, password_encrypted, created_at
            FROM profiles
            WHERE user_id = ?
            ORDER BY company_name COLLATE NOCASE ASC, id DESC
            """,
            (user_id,),
        ).fetchall()
    result = []
    for r in rows:
        d = row_to_dict(r)
        d["has_saved_password"] = bool(d.pop("password_encrypted"))
        result.append(d)
    return result


def get_profile(profile_id: int, user_id: int | None = None) -> dict[str, Any] | None:
    with get_conn() as conn:
        if user_id is None:
            row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM profiles WHERE id = ? AND user_id = ?", (profile_id, user_id)).fetchone()
    return row_to_dict(row) if row else None


def delete_profile(profile_id: int, user_id: int | None = None) -> bool:
    profile = get_profile(profile_id, user_id)
    if not profile:
        return False
    with get_conn() as conn:
        if user_id is None:
            conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        else:
            conn.execute("DELETE FROM profiles WHERE id = ? AND user_id = ?", (profile_id, user_id))
        conn.commit()
    cert_path = Path(profile["certificate_path"])
    try:
        if cert_path.exists():
            cert_path.unlink()
    except OSError:
        pass
    return True

# -----------------------------
# V6 Accounting Hub persistence
# -----------------------------
import json as _json
import datetime as _dt


def _float_or_none(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except Exception:
        return None


def _date_only(value: str) -> str:
    value = str(value or "").strip()
    return value[:10] if len(value) >= 10 else value


def _invoice_month(value: str) -> str:
    value = _date_only(value)
    return value[:7] if len(value) >= 7 else ""


def init_hub_tables() -> None:
    """Create V6 tables without touching existing profile/certificate data."""
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS import_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                profile_id INTEGER NOT NULL,
                direction TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'selfcare',
                date_from TEXT DEFAULT '',
                date_to TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'running',
                rows_count INTEGER NOT NULL DEFAULT 0,
                item_rows_count INTEGER NOT NULL DEFAULT 0,
                exports_json TEXT DEFAULT '{}',
                message TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                finished_at TEXT DEFAULT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(profile_id) REFERENCES profiles(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                profile_id INTEGER NOT NULL,
                import_batch_id INTEGER DEFAULT NULL,
                direction TEXT NOT NULL,
                fic TEXT DEFAULT '',
                iic TEXT DEFAULT '',
                invoice_no TEXT DEFAULT '',
                issue_datetime TEXT DEFAULT '',
                invoice_date TEXT DEFAULT '',
                invoice_month TEXT DEFAULT '',
                seller_nipt TEXT DEFAULT '',
                seller_name TEXT DEFAULT '',
                buyer_nipt TEXT DEFAULT '',
                buyer_name TEXT DEFAULT '',
                party_nipt TEXT DEFAULT '',
                party_name TEXT DEFAULT '',
                type_of_invoice TEXT DEFAULT '',
                total_all REAL DEFAULT NULL,
                total_currency REAL DEFAULT NULL,
                tax_free_all REAL DEFAULT NULL,
                vat_all REAL DEFAULT NULL,
                currency TEXT DEFAULT 'ALL',
                exchange_rate REAL DEFAULT 1,
                has_currency INTEGER NOT NULL DEFAULT 0,
                service_start TEXT DEFAULT '',
                service_end TEXT DEFAULT '',
                service_month TEXT DEFAULT '',
                service_differs INTEGER NOT NULL DEFAULT 0,
                has_service_period INTEGER NOT NULL DEFAULT 0,
                is_corrective INTEGER NOT NULL DEFAULT 0,
                items_count INTEGER DEFAULT 0,
                raw_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
                FOREIGN KEY(import_batch_id) REFERENCES import_batches(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_invoices_user_profile_direction ON invoices(user_id, profile_id, direction)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_invoices_date ON invoices(invoice_date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_invoices_fic ON invoices(profile_id, direction, fic)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_batches_user_profile ON import_batches(user_id, profile_id)")
        conn.commit()


# Wrap the original init_db so V6 tables are always created too.
_init_db_base = init_db

def init_db() -> None:  # type: ignore[override]
    _init_db_base()
    init_hub_tables()


def create_import_batch(user_id: int, profile_id: int, direction: str, source: str = "selfcare", date_from: str = "", date_to: str = "") -> int:
    init_hub_tables()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO import_batches (user_id, profile_id, direction, source, date_from, date_to, status)
               VALUES (?, ?, ?, ?, ?, ?, 'running')""",
            (user_id, profile_id, direction, source, date_from, date_to),
        )
        conn.commit()
        return int(cur.lastrowid)


def finish_import_batch(batch_id: int, *, status: str, rows_count: int = 0, item_rows_count: int = 0, exports: dict | None = None, message: str = "") -> None:
    with get_conn() as conn:
        conn.execute(
            """UPDATE import_batches
               SET status=?, rows_count=?, item_rows_count=?, exports_json=?, message=?, finished_at=CURRENT_TIMESTAMP
               WHERE id=?""",
            (status, int(rows_count or 0), int(item_rows_count or 0), _json.dumps(exports or {}, ensure_ascii=False), message, batch_id),
        )
        conn.commit()


def _row_direction(direction: str, row: dict[str, Any]) -> str:
    d = str(direction or row.get("Drejtimi") or "").upper()
    if "BLER" in d or "PURCHASE" in d:
        return "PURCHASES"
    return "SALES"


def _map_invoice_row(user_id: int, profile_id: int, batch_id: int | None, direction: str, row: dict[str, Any]) -> dict[str, Any]:
    d = _row_direction(direction, row)
    seller_name = str(row.get("Shitesi_Emri") or row.get("Seller_Name") or "")
    seller_nipt = str(row.get("Shitesi_NIPT") or row.get("Seller_IDNum") or "")
    buyer_name = str(row.get("Bleresi_Emri") or row.get("Buyer_Name") or "")
    buyer_nipt = str(row.get("Bleresi_NIPT") or row.get("Buyer_IDNum") or "")
    party_name = buyer_name if d == "SALES" else seller_name
    party_nipt = buyer_nipt if d == "SALES" else seller_nipt
    issue_dt = str(row.get("Data_Fatures") or row.get("Fatura_IssueDateTime") or "")
    inv_date = _date_only(issue_dt)
    currency = str(row.get("Monedha") or "ALL").upper()[:8]
    rate = _float_or_none(row.get("Kursi")) or 1.0
    fic = str(row.get("FIC") or row.get("Fatura_FIC") or "")
    iic = str(row.get("IIC") or row.get("Fatura_IIC") or "")
    total_all = _float_or_none(row.get("Totali_ALL") or row.get("Totali") or row.get("Fatura_TotPrice"))
    vat_all = _float_or_none(row.get("TVSH_ALL") or row.get("Fatura_TotVATAmt") or row.get("TotVATAmt"))
    service_start = str(row.get("Periudha_Sherbimit_Nga") or row.get("Periudha_Faturimit_Nga") or "")
    service_end = str(row.get("Periudha_Sherbimit_Deri") or row.get("Periudha_Faturimit_Deri") or "")
    service_month = str(row.get("Muaji_Sherbimit") or _invoice_month(service_start) or "")
    is_corrective = 1 if total_all is not None and total_all < 0 else 0
    raw = dict(row)
    return {
        "user_id": user_id,
        "profile_id": profile_id,
        "import_batch_id": batch_id,
        "direction": d,
        "fic": fic,
        "iic": iic,
        "invoice_no": str(row.get("Nr_Fatures") or row.get("Fatura_InvOrdNum") or ""),
        "issue_datetime": issue_dt,
        "invoice_date": inv_date,
        "invoice_month": _invoice_month(inv_date),
        "seller_nipt": seller_nipt,
        "seller_name": seller_name,
        "buyer_nipt": buyer_nipt,
        "buyer_name": buyer_name,
        "party_nipt": party_nipt,
        "party_name": party_name,
        "type_of_invoice": str(row.get("Lloji_Fatures") or row.get("Fatura_TypeOfInv") or ""),
        "total_all": total_all,
        "total_currency": _float_or_none(row.get("Totali_ne_Monedhe")),
        "tax_free_all": _float_or_none(row.get("Pa_TVSH_ALL") or row.get("Pa_TVSH") or row.get("Fatura_TaxFreeAmt")),
        "vat_all": vat_all,
        "currency": currency,
        "exchange_rate": rate,
        "has_currency": 0 if currency == "ALL" else 1,
        "service_start": service_start,
        "service_end": service_end,
        "service_month": service_month,
        "service_differs": 1 if str(row.get("Ndryshon_Nga_Data_Fatures") or "").lower().startswith("po") else 0,
        "has_service_period": 1 if service_start or service_end or str(row.get("Ka_Periudhe_Sherbimi") or "").lower().startswith("po") else 0,
        "is_corrective": is_corrective,
        "items_count": int(_float_or_none(row.get("Items_Count")) or 0),
        "raw_json": _json.dumps(raw, ensure_ascii=False),
    }


def upsert_invoice_rows(user_id: int, profile_id: int, batch_id: int | None, direction: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    init_hub_tables()
    count = 0
    cols = [
        "user_id", "profile_id", "import_batch_id", "direction", "fic", "iic", "invoice_no", "issue_datetime", "invoice_date", "invoice_month",
        "seller_nipt", "seller_name", "buyer_nipt", "buyer_name", "party_nipt", "party_name", "type_of_invoice", "total_all", "total_currency",
        "tax_free_all", "vat_all", "currency", "exchange_rate", "has_currency", "service_start", "service_end", "service_month", "service_differs",
        "has_service_period", "is_corrective", "items_count", "raw_json"
    ]
    with get_conn() as conn:
        for row in rows:
            data = _map_invoice_row(user_id, profile_id, batch_id, direction, row)
            # Prefer FIC unique replacement; if no FIC, insert as new row.
            existing = None
            if data["fic"]:
                existing = conn.execute(
                    "SELECT id FROM invoices WHERE profile_id=? AND direction=? AND fic=?",
                    (profile_id, data["direction"], data["fic"]),
                ).fetchone()
            if existing:
                assignments = ", ".join([f"{c}=?" for c in cols if c not in {"user_id", "profile_id", "direction", "fic"}]) + ", updated_at=CURRENT_TIMESTAMP"
                values = [data[c] for c in cols if c not in {"user_id", "profile_id", "direction", "fic"}] + [existing["id"]]
                conn.execute(f"UPDATE invoices SET {assignments} WHERE id=?", values)
            else:
                placeholders = ",".join(["?"] * len(cols))
                conn.execute(f"INSERT INTO invoices ({','.join(cols)}) VALUES ({placeholders})", [data[c] for c in cols])
            count += 1
        conn.commit()
    return count


def list_import_batches(user_id: int, profile_id: int | None = None, limit: int = 30) -> list[dict[str, Any]]:
    init_hub_tables()
    sql = "SELECT b.*, p.company_name, p.nipt FROM import_batches b JOIN profiles p ON p.id=b.profile_id WHERE b.user_id=?"
    params: list[Any] = [user_id]
    if profile_id:
        sql += " AND b.profile_id=?"; params.append(profile_id)
    sql += " ORDER BY b.id DESC LIMIT ?"; params.append(int(limit or 30))
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = row_to_dict(r)
        try: d["exports"] = _json.loads(d.pop("exports_json") or "{}")
        except Exception: d["exports"] = {}
        out.append(d)
    return out


def list_invoices(user_id: int, profile_id: int | None = None, direction: str = "", q: str = "", limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
    init_hub_tables()
    sql = "SELECT * FROM invoices WHERE user_id=?"
    params: list[Any] = [user_id]
    if profile_id:
        sql += " AND profile_id=?"; params.append(profile_id)
    direction = (direction or "").upper()
    if direction in {"SALES", "PURCHASES"}:
        sql += " AND direction=?"; params.append(direction)
    q = (q or "").strip()
    if q:
        sql += " AND (invoice_no LIKE ? OR fic LIKE ? OR iic LIKE ? OR party_name LIKE ? OR party_nipt LIKE ?)"
        like = f"%{q}%"; params += [like, like, like, like, like]
    sql += " ORDER BY invoice_date DESC, id DESC LIMIT ? OFFSET ?"
    params += [int(limit or 200), int(offset or 0)]
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = row_to_dict(r)
        d.pop("raw_json", None)
        out.append(d)
    return out


def get_invoice(invoice_id: int, user_id: int) -> dict[str, Any] | None:
    init_hub_tables()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id=? AND user_id=?", (invoice_id, user_id)).fetchone()
    if not row:
        return None
    d = row_to_dict(row)
    try: d["raw"] = _json.loads(d.get("raw_json") or "{}")
    except Exception: d["raw"] = {}
    d.pop("raw_json", None)
    return d


def dashboard_summary(user_id: int, profile_id: int | None = None) -> dict[str, Any]:
    init_hub_tables()
    where = "WHERE user_id=?"
    params: list[Any] = [user_id]
    if profile_id:
        where += " AND profile_id=?"; params.append(profile_id)
    with get_conn() as conn:
        total_profiles = conn.execute("SELECT count(*) c FROM profiles WHERE user_id=?", (user_id,)).fetchone()["c"]
        by_dir = conn.execute(f"SELECT direction, count(*) c, COALESCE(sum(total_all),0) total FROM invoices {where} GROUP BY direction", params).fetchall()
        flags = conn.execute(f"SELECT sum(has_currency) currency_count, sum(has_service_period) service_count, sum(is_corrective) corrective_count FROM invoices {where}", params).fetchone()
        last_imports = list_import_batches(user_id, profile_id, limit=5)
    data = {"profiles": total_profiles, "sales_count": 0, "purchase_count": 0, "sales_total": 0, "purchase_total": 0}
    for r in by_dir:
        if r["direction"] == "SALES":
            data["sales_count"] = r["c"]; data["sales_total"] = r["total"]
        elif r["direction"] == "PURCHASES":
            data["purchase_count"] = r["c"]; data["purchase_total"] = r["total"]
    data.update({
        "currency_count": int(flags["currency_count"] or 0) if flags else 0,
        "service_count": int(flags["service_count"] or 0) if flags else 0,
        "corrective_count": int(flags["corrective_count"] or 0) if flags else 0,
        "last_imports": last_imports,
    })
    return data
