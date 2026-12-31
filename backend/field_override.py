"""HR confirms a field that the AI misread.

Handwritten or blurry documents can make the AI read a value wrongly (for example the last digit of an account
number). After HR has opened the ORIGINAL document and seen that the candidate's entry is correct, HR can press
"Confirm ... is correct" on that mismatched field. The next validation then treats the field as matched, so the
verification report, the task assignment and the rest of the flow continue.

Safety rules
- Only HR can confirm (checked in the endpoint). Each confirmation is recorded in the audit log with who and when.
- A confirmation is tied to the candidate's CURRENT profile and the CURRENT uploaded file. If the candidate edits
  the profile or uploads another file, the confirmation no longer applies and the field is checked again.
- No document values are stored here. Only the candidate, document type, field name, a hash of the profile and a
  hash of the uploaded file.
"""
from datetime import datetime

import auth_core as core


def init() -> None:
    with core.connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS hr_field_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id INTEGER NOT NULL, document_type TEXT NOT NULL,
            field TEXT NOT NULL, profile_fingerprint TEXT NOT NULL, file_sha TEXT NOT NULL,
            confirmed_by INTEGER, note TEXT, created_at TEXT NOT NULL)""")


def add(candidate_id: int, document_type: str, field: str, fingerprint: str, file_sha: str, hr_id: int, note: str = "") -> None:
    init()
    with core.connect() as conn:
        conn.execute("DELETE FROM hr_field_confirmations WHERE candidate_id=? AND document_type=? AND field=?",
                     (candidate_id, document_type, field))
        conn.execute("""INSERT INTO hr_field_confirmations (candidate_id, document_type, field, profile_fingerprint, file_sha,
                        confirmed_by, note, created_at) VALUES (?,?,?,?,?,?,?,?)""",
                     (candidate_id, document_type, field, fingerprint, file_sha, hr_id, (note or "")[:200],
                      datetime.now().strftime("%Y-%m-%d %H:%M:%S")))


def apply(candidate_id: int, fingerprint: str, reports: list, digest_by_type: dict) -> int:
    """Move HR-confirmed mismatches to 'matched' inside the validation reports. Returns how many were moved."""
    try:
        init()
        with core.connect() as conn:
            rows = conn.execute("SELECT document_type, field, profile_fingerprint, file_sha FROM hr_field_confirmations WHERE candidate_id = ?",
                                (candidate_id,)).fetchall()
        valid = {(r["document_type"], r["field"]) for r in rows
                 if r["profile_fingerprint"] == fingerprint and r["file_sha"] == digest_by_type.get(r["document_type"])}
        moved = 0
        for rep in reports:
            keep = []
            for item in rep.get("mismatched", []):
                if (rep.get("document_type"), item.get("field")) in valid:
                    item = dict(item, hr_confirmed=True, note="Confirmed by HR against the original document.")
                    item.pop("reason", None)
                    rep.setdefault("matched", []).append(item)
                    moved += 1
                else:
                    keep.append(item)
            if len(keep) != len(rep.get("mismatched", [])):
                rep["mismatched"] = keep
                rep["summary"] = {"matched": len(rep["matched"]), "mismatched": len(keep), "missing": len(rep.get("missing", []))}
        return moved
    except Exception as exc:  # noqa: BLE001
        print(f"HR confirmations skipped: {type(exc).__name__}: {exc}")
        return 0
