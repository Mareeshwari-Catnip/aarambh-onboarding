"""Document upload logic for Aarambh: categories, validation and storage."""
import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import auth_core as core

UPLOAD_DIR = Path(os.environ.get("AARAMBH_UPLOADS", Path(__file__).parent / "uploads"))
MAX_BYTES = 5 * 1024 * 1024                      # 5 MB per file
ALLOWED = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}
EXT_ALIASES = {"jpeg": "jpg"}
# Candidates may correct documents while HR is reviewing them.
EDITABLE_STATUSES = ("registration_pending", "document_pending", "hr_review_pending")
SUBMITTABLE_STATUSES = ("registration_pending", "document_pending")
STATUS_AFTER_SUBMIT = "hr_review_pending"

DOC_TYPES = [
    {"key": "aadhaar", "group": "Identity proof", "label": "Aadhaar card",
     "help": "Front and back in one file, if possible.", "required": True},
    {"key": "pan", "group": "Identity proof", "label": "PAN card",
     "help": "A clear scan or photo of the card.", "required": True},
    {"key": "bank_proof", "group": "Bank proof", "label": "Cancelled cheque or passbook first page",
     "help": "Account holder name, account number and IFSC must be visible.", "required": True},
    {"key": "edu_10th", "group": "Education certificates", "label": "10th marksheet",
     "help": "", "required": True},
    {"key": "edu_12th", "group": "Education certificates", "label": "12th marksheet",
     "help": "", "required": True},
    {"key": "edu_degree", "group": "Education certificates", "label": "Degree certificate or marksheets",
    "help": "Upload your degree certificate or latest marksheets if available. If you are still pursuing your degree or do not have the certificate yet, you may skip this upload.",
     "required": False},
    {"key": "experience", "group": "Experience (if any)", "label": "Relieving or experience letter",
     "help": "Only if you have worked before.", "required": False},
]
_TYPES = {t["key"]: t for t in DOC_TYPES}


def init_db() -> None:
    with core.connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS candidate_documents (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                doc_type      TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_name   TEXT NOT NULL,
                mime          TEXT NOT NULL,
                size_bytes    INTEGER NOT NULL,
                sha256        TEXT NOT NULL,
                uploaded_at   TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'not_submitted',
                review_updated_at TEXT,
                UNIQUE (user_id, doc_type)
            );

            CREATE TABLE IF NOT EXISTS document_review_events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                doc_type      TEXT NOT NULL,
                event_type    TEXT NOT NULL,
                old_name      TEXT,
                new_name      TEXT,
                created_at    TEXT NOT NULL,
                notification_status TEXT NOT NULL DEFAULT 'pending'
            );
            """
        )
        # Safe migration for databases created before review tracking existed.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(candidate_documents)").fetchall()}
        if "review_status" not in columns:
            conn.execute("ALTER TABLE candidate_documents ADD COLUMN review_status TEXT NOT NULL DEFAULT 'not_submitted'")
        if "review_updated_at" not in columns:
            conn.execute("ALTER TABLE candidate_documents ADD COLUMN review_updated_at TEXT")


# ---------- validation ----------
def clean_name(name: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:120] or "document"


def sniff(data: bytes) -> Optional[str]:
    """Identify the real file type from its first bytes (not from its name)."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def validate_upload(filename: str, data: bytes) -> str:
    if not data:
        raise core.AuthError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise core.AuthError("File is too large. Maximum size is 5 MB.", 413)
    name = clean_name(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    ext = EXT_ALIASES.get(ext, ext)
    if ext not in ALLOWED:
        raise core.AuthError("Unsupported file type. Upload a PDF, JPG or PNG.", 415)
    if sniff(data) != ext:
        raise core.AuthError("The file is damaged or is not a real " + ext.upper() + ". Upload a valid PDF, JPG or PNG.", 415)
    return ext


def _ensure_editable(user: dict) -> None:
    if user["onboarding_status"] not in EDITABLE_STATUSES:
        raise core.AuthError("Your documents can no longer be changed. Please contact HR.", 409)


def _record_hr_review_event(conn, user_id: int, doc_type: str, event_type: str,
                            old_name: Optional[str] = None, new_name: Optional[str] = None) -> None:
    """Queue an in-app HR review notification for a document changed during HR review."""
    conn.execute(
        """INSERT INTO document_review_events
           (user_id, doc_type, event_type, old_name, new_name, created_at, notification_status)
           VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
        (user_id, doc_type, event_type, old_name, new_name, datetime.now(timezone.utc).isoformat())
    )


def _type_or_404(doc_type: str) -> dict:
    t = _TYPES.get(doc_type)
    if not t:
        raise core.AuthError("Unknown document type.", 404)
    return t


def _public(row) -> dict:
    keys = set(row.keys())
    return {
        "key": row["doc_type"],
        "original_name": row["original_name"],
        "mime": row["mime"],
        "size_bytes": row["size_bytes"],
        "uploaded_at": row["uploaded_at"],
        "review_status": row["review_status"] if "review_status" in keys else "not_submitted",
        "review_updated_at": row["review_updated_at"] if "review_updated_at" in keys else None,
    }


# ---------- operations ----------
def list_documents(user_id: int) -> list:
    with core.connect() as conn:
        rows = conn.execute("SELECT * FROM candidate_documents WHERE user_id = ?", (user_id,)).fetchall()
    return [_public(r) for r in rows]


def save_document(user: dict, doc_type: str, filename: str, data: bytes) -> dict:
    _type_or_404(doc_type)
    _ensure_editable(user)
    kind = validate_upload(filename, data)

    stored = f"{uuid.uuid4().hex}.{kind}"            # never use the uploaded name on disk
    folder = UPLOAD_DIR / str(user["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / stored).write_bytes(data)

    old_stored_name = None
    old_original_name = None
    is_hr_review = user["onboarding_status"] == STATUS_AFTER_SUBMIT
    now = datetime.now(timezone.utc).isoformat()

    try:
        with core.connect() as conn:
            old = conn.execute(
                "SELECT stored_name, original_name FROM candidate_documents WHERE user_id = ? AND doc_type = ?",
                (user["id"], doc_type)
            ).fetchone()
            if old:
                old_stored_name = old["stored_name"]
                old_original_name = old["original_name"]

            review_status = "pending_review" if is_hr_review else "not_submitted"
            conn.execute(
                """INSERT INTO candidate_documents
                   (user_id, doc_type, original_name, stored_name, mime, size_bytes,
                    sha256, uploaded_at, review_status, review_updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (user_id, doc_type) DO UPDATE SET
                     original_name = excluded.original_name,
                     stored_name = excluded.stored_name,
                     mime = excluded.mime,
                     size_bytes = excluded.size_bytes,
                     sha256 = excluded.sha256,
                     uploaded_at = excluded.uploaded_at,
                     review_status = excluded.review_status,
                     review_updated_at = excluded.review_updated_at""",
                (user["id"], doc_type, clean_name(filename), stored, ALLOWED[kind], len(data),
                 hashlib.sha256(data).hexdigest(), now, review_status, now if is_hr_review else None),
            )

            if is_hr_review:
                _record_hr_review_event(
                    conn, user["id"], doc_type,
                    "replaced" if old else "uploaded_after_submission",
                    old_original_name, clean_name(filename)
                )

            row = conn.execute(
                "SELECT * FROM candidate_documents WHERE user_id = ? AND doc_type = ?",
                (user["id"], doc_type)
            ).fetchone()
    except Exception:
        (folder / stored).unlink(missing_ok=True)
        raise

    if old_stored_name:
        (folder / old_stored_name).unlink(missing_ok=True)
    return _public(row)

def delete_document(user: dict, doc_type: str) -> dict:
    _type_or_404(doc_type)
    _ensure_editable(user)
    is_hr_review = user["onboarding_status"] == STATUS_AFTER_SUBMIT

    with core.connect() as conn:
        row = conn.execute(
            "SELECT stored_name, original_name FROM candidate_documents WHERE user_id = ? AND doc_type = ?",
            (user["id"], doc_type)
        ).fetchone()

        if row and is_hr_review:
            _record_hr_review_event(
                conn, user["id"], doc_type, "removed", row["original_name"], None
            )

        conn.execute(
            "DELETE FROM candidate_documents WHERE user_id = ? AND doc_type = ?",
            (user["id"], doc_type)
        )

    if row:
        (UPLOAD_DIR / str(user["id"]) / row["stored_name"]).unlink(missing_ok=True)

    return {
        "message": "Removed",
        "hr_review_required": bool(row and is_hr_review)
    }

def list_pending_hr_review_events(limit: int = 100) -> list:
    """Return queued document-change notifications for the HR dashboard."""
    limit = max(1, min(int(limit), 500))
    with core.connect() as conn:
        rows = conn.execute(
            """SELECT e.id, e.user_id, u.full_name, u.email, e.doc_type, e.event_type,
                      e.old_name, e.new_name, e.created_at
               FROM document_review_events e
               JOIN users u ON u.id = e.user_id
               WHERE e.notification_status = 'pending'
               ORDER BY e.created_at ASC
               LIMIT ?""",
            (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def mark_hr_review_event_notified(event_id: int) -> None:
    """Mark a queued event as delivered after the HR notification is shown/sent."""
    with core.connect() as conn:
        conn.execute(
            "UPDATE document_review_events SET notification_status = 'notified' WHERE id = ?",
            (event_id,)
        )


def get_file(user_id: int, doc_type: str):
    """Return (path, mime, original_name) for one of the user's own documents, or None."""
    if doc_type not in _TYPES:
        return None
    with core.connect() as conn:
        row = conn.execute("SELECT * FROM candidate_documents WHERE user_id = ? AND doc_type = ?",
                           (user_id, doc_type)).fetchone()
    if not row:
        return None
    path = UPLOAD_DIR / str(user_id) / row["stored_name"]
    return (path, row["mime"], row["original_name"]) if path.is_file() else None


def submit_documents(user: dict) -> dict:
    if user["onboarding_status"] not in SUBMITTABLE_STATUSES:
        raise core.AuthError("Your documents have already been submitted. You can replace or remove individual documents while HR reviews them.", 409)
    have = {d["key"] for d in list_documents(user["id"])}
    missing = [t["label"] for t in DOC_TYPES if t["required"] and t["key"] not in have]
    if missing:
        raise core.AuthError("Please upload all required documents. Missing: " + ", ".join(missing) + ".")
    now = datetime.now(timezone.utc).isoformat()
    with core.connect() as conn:
        conn.execute("UPDATE users SET onboarding_status = ? WHERE id = ?", (STATUS_AFTER_SUBMIT, user["id"]))
        conn.execute(
            "UPDATE candidate_documents SET review_status = 'pending_review', review_updated_at = ? WHERE user_id = ?",
            (now, user["id"])
        )
    return {"onboarding_status": STATUS_AFTER_SUBMIT}