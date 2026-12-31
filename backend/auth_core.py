"""Authentication logic for Aarambh (signup, login, sessions).

Uses only the Python standard library:
  - passwords are hashed with scrypt (never stored in plain text)
  - login sessions are random tokens; only a SHA-256 hash of the token is stored
  - SQLite for now; on Day 4 the same tables can move to the PostgreSQL container
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DB_PATH = Path(os.environ.get("AARAMBH_DB", Path(__file__).parent / "aarambh.db"))
SESSION_HOURS = 8
MAX_FAILS = 5          # failed logins allowed ...
WINDOW_SECONDS = 600   # ... within this many seconds

_fails = {}  # in-memory failed-login tracker: "ip|email" -> [timestamps]

# Onboarding statuses, in order (candidate progress follows this list)
STATUSES = [
    "registration_pending",
    "document_pending",
    "hr_review_pending",
    "approved",
    "rejected",
    "employee_created",
    "onboarding_in_progress",
    "completed",
]
ROLES = ("candidate", "hr", "it")


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------- database ----------
try:
    import psycopg2 as _pg2
    _INTEGRITY_ERRORS = (sqlite3.IntegrityError, _pg2.IntegrityError)
except ImportError:
    _INTEGRITY_ERRORS = (sqlite3.IntegrityError,)


def connect():
    import db_pg
    if db_pg.configured():
        return db_pg.connect()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn



def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name     TEXT NOT NULL,
                email         TEXT NOT NULL UNIQUE,
                mobile        TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'candidate',
                created_at    TEXT NOT NULL,
                onboarding_status TEXT NOT NULL DEFAULT 'registration_pending'
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS candidate_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE,
                profile_json TEXT NOT NULL,
                consent_notice_version TEXT NOT NULL,
                consent_given_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS hr_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    reviewed_by INTEGER NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('approved', 'rejected')),
    reason TEXT,
    reviewed_at TEXT NOT NULL,
    FOREIGN KEY (candidate_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (reviewed_by) REFERENCES users(id)
);
            """
        )

        # Upgrade an older database that was created before the status column existed
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "onboarding_status" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN onboarding_status TEXT NOT NULL DEFAULT 'registration_pending'")
            # Add Odoo employee tracking columns
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}

        if "odoo_employee_id" not in cols:
           conn.execute(
          "ALTER TABLE users ADD COLUMN odoo_employee_id INTEGER"
    )

        if "employee_created_at" not in cols:
           conn.execute(
        "ALTER TABLE users ADD COLUMN employee_created_at TEXT"
    )

# ---------- validation ----------
EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}")
NAME_RE = re.compile(r"[^\W\d_](?:[^\W\d_]|[ .'\-]){1,49}")


def normalize_mobile(value: str) -> str:
    s = re.sub(r"[\s-]", "", value or "")
    s = re.sub(r"^(\+91|91|0)(?=\d{10}$)", "", s)
    return s if re.fullmatch(r"[6-9]\d{9}", s) else ""


def check_password_rules(pw: str) -> Optional[str]:
    if len(pw) < 8 or len(pw) > 128:
        return "Password must be 8 to 128 characters."
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw)
            and re.search(r"\d", pw) and re.search(r"[^A-Za-z0-9]", pw)):
        return "Password needs an uppercase letter, a lowercase letter, a number and a special character."
    return None


# ---------- password hashing ----------
def hash_password(password: str) -> str:
    n, r, p = 16384, 8, 1
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt_hex, hash_hex = stored.split("$")
        dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex),
                            n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(dk, bytes.fromhex(hash_hex))
    except Exception:
        return False


_DUMMY_HASH = hash_password("dummy-password-for-timing")


# ---------- signup / login ----------
def signup(full_name: str, email: str, mobile: str, password: str, role: str = "candidate") -> dict:
    if role not in ROLES:
        raise AuthError("Invalid role.")
    full_name = (full_name or "").strip()
    email = (email or "").strip().lower()
    mob = normalize_mobile((mobile or "").strip())

    if not NAME_RE.fullmatch(full_name):
        raise AuthError("Enter your full name using letters only (2 to 50 characters).")
    if not EMAIL_RE.fullmatch(email):
        raise AuthError("Enter a valid email address.")
    if not mob:
        raise AuthError("Enter a valid 10-digit mobile number starting with 6 to 9.")
    problem = check_password_rules(password or "")
    if problem:
        raise AuthError(problem)

    try:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO users (full_name, email, mobile, password_hash, role, created_at) VALUES (?,?,?,?,?,?)",
                (full_name, email, mob, hash_password(password), role,
                 datetime.now(timezone.utc).isoformat()),
            )
            user_id = cur.lastrowid
    except _INTEGRITY_ERRORS:
        raise AuthError("An account with this email already exists.", 409)
    return {"id": user_id, "full_name": full_name, "email": email, "mobile": mob,
            "role": role, "onboarding_status": "registration_pending"}


def _too_many(key: str) -> bool:
    now = time.time()
    recent = [t for t in _fails.get(key, []) if now - t < WINDOW_SECONDS]
    _fails[key] = recent
    return len(recent) >= MAX_FAILS


def authenticate(email: str, password: str, client_ip: str = "", role: Optional[str] = None) -> dict:
    email = (email or "").strip().lower()
    key = f"{client_ip}|{email}"
    if _too_many(key):
        raise AuthError("Too many failed attempts. Please try again in a few minutes.", 429)

    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    stored = row["password_hash"] if row else _DUMMY_HASH  # same work whether or not the user exists
    ok = verify_password(password or "", stored)

    if not (row and ok):
        _fails.setdefault(key, []).append(time.time())
        raise AuthError("Invalid email or password.", 401)

    # The password is correct. If the person picked the wrong tab (Candidate / HR), say so clearly.
    if role and row["role"] != role:
        raise AuthError({"hr": "This is an HR account. Please use the HR tab.",
                         "it": "This is an IT team account. Please use the IT team tab."}.get(
                            row["role"], "This is a candidate account. Please use the Candidate tab."), 403)

    _fails.pop(key, None)
    return {"id": row["id"], "full_name": row["full_name"], "email": row["email"],
            "mobile": row["mobile"], "role": row["role"], "onboarding_status": row["onboarding_status"]}


# ---------- sessions ----------
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = int(time.time()) + SESSION_HOURS * 3600
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
        conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                     (_hash_token(token), user_id, expires))
    return token


def user_from_token(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    with connect() as conn:
        row = conn.execute(
            """SELECT u.id, u.full_name, u.email, u.mobile, u.role, u.onboarding_status
               FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (_hash_token(token), int(time.time())),
        ).fetchone()
    return dict(row) if row else None


def delete_session(token: Optional[str]) -> None:
    if token:
        with connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


# ---------- HR views ----------
def list_candidates() -> list:
    with connect() as conn:
        rows = conn.execute(
            """SELECT id, full_name, email, mobile, onboarding_status, created_at
               FROM users WHERE role = 'candidate' ORDER BY created_at DESC"""
        ).fetchall()
    return [dict(r) for r in rows]
def get_candidate_for_employee_creation(candidate_id: int):
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id, full_name, email, mobile,
                   role, onboarding_status, odoo_employee_id
            FROM users
            WHERE id = ? AND role = 'candidate'
            """,
            (candidate_id,)
        ).fetchone()

    return dict(row) if row else None
def record_hr_decision(
    candidate_id: int,
    reviewer_id: int,
    decision: str,
    reason: str = ""
) -> dict:

    if decision not in ("approved", "rejected"):
        raise AuthError("Invalid HR decision.")

    reason = (reason or "").strip()

    if decision == "rejected" and not reason:
        raise AuthError("Please provide a reason for rejection.")

    reviewed_at = datetime.now(timezone.utc).isoformat()

    with connect() as conn:

        reviewer = conn.execute(
            "SELECT id, role FROM users WHERE id = ?",
            (reviewer_id,)
        ).fetchone()

        if not reviewer or reviewer["role"] != "hr":
            raise AuthError("Only HR users can make this decision.", 403)

        candidate = conn.execute(
            "SELECT id, role, onboarding_status FROM users WHERE id = ?",
            (candidate_id,)
        ).fetchone()

        if not candidate or candidate["role"] != "candidate":
            raise AuthError("Candidate not found.", 404)

        if candidate["onboarding_status"] != "hr_review_pending":
            raise AuthError(
                "Candidate is not currently waiting for HR review.",
                409
            )

        conn.execute(
            """
            INSERT INTO hr_decisions
            (candidate_id, reviewed_by, decision, reason, reviewed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (candidate_id, reviewer_id, decision, reason, reviewed_at)
        )

        conn.execute(
            """
            UPDATE users
            SET onboarding_status = ?
            WHERE id = ?
            """,
            (decision, candidate_id)
        )

    return {
        "candidate_id": candidate_id,
        "decision": decision,
        "reason": reason,
        "reviewed_by": reviewer_id,
        "reviewed_at": reviewed_at
    }
def record_employee_created(
    candidate_id: int,
    reviewer_id: int,
    odoo_employee_id: int
) -> dict:

    if not isinstance(odoo_employee_id, int) or odoo_employee_id <= 0:
        raise AuthError("Invalid Odoo employee ID.")

    created_at = datetime.now(timezone.utc).isoformat()

    with connect() as conn:

        # Verify HR user
        reviewer = conn.execute(
            "SELECT id, role FROM users WHERE id = ?",
            (reviewer_id,)
        ).fetchone()

        if not reviewer or reviewer["role"] != "hr":
            raise AuthError("Only HR users can create employee records.", 403)

        # Verify candidate
        candidate = conn.execute(
            """
            SELECT id, onboarding_status, odoo_employee_id
            FROM users
            WHERE id = ? AND role = 'candidate'
            """,
            (candidate_id,)
        ).fetchone()

        if not candidate:
            raise AuthError("Candidate not found.", 404)

        if candidate["onboarding_status"] != "approved":
            raise AuthError(
                "Only approved candidates can be created as employees.",
                409
            )

        if candidate["odoo_employee_id"] is not None:
            raise AuthError(
                "An Odoo employee is already linked to this candidate.",
                409
            )

        conn.execute(
            """
            UPDATE users
            SET onboarding_status = ?,
                odoo_employee_id = ?,
                employee_created_at = ?
            WHERE id = ?
            """,
            (
                "employee_created",
                odoo_employee_id,
                created_at,
                candidate_id
            )
        )

    return {
        "candidate_id": candidate_id,
        "odoo_employee_id": odoo_employee_id,
        "onboarding_status": "employee_created",
        "employee_created_at": created_at
    }
