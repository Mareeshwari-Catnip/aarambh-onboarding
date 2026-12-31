"""A document field that is still wrong after the candidate re-uploads goes to HR for manual verification.

The flow
  1. First mismatch   -> the candidate is e-mailed and gets a bell notice (discrepancy_mailer, unchanged).
                         The candidate re-uploads the document or corrects the entry.
  2. Second mismatch  -> the item is escalated: HR gets a bell notice (and e-mail), the candidate is told that HR
     (a new attempt)     will check it by hand, and the item appears in HR's "Manual review needed" list.
  3. HR opens the ORIGINAL document, writes a short note and presses "Verified". The field is then treated as matched
     (field_override.py), validation runs again, and HR approves the employee as usual.

What counts as a new attempt: the candidate uploads a different file, or changes the value they entered for that field.
Running "Validate documents" again on the same file and entry is NOT a new attempt.

Safety rules
- Only HR can open the original or verify (checked in every endpoint). IT and candidates get 403.
- A verification is tied to the current file and the current profile (field_override). If either changes, the field is
  checked again from the start.
- No document values are stored or shown in the list: only names of documents and fields.
- Every escalation, document opening and verification is written to the audit log.

.env:  MANUAL_REVIEW_AFTER=2   (number of mismatching attempts before HR is asked; 1 = ask HR straight away)
"""
import asyncio
import hashlib
import logging
import os
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import auth_core as core

logger = logging.getLogger("aarambh.manual_review")
NO_STORE = {"Cache-Control": "no-store"}


def threshold() -> int:
    try:
        return max(1, int(os.environ.get("MANUAL_REVIEW_AFTER", "2")))
    except ValueError:
        return 2


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init() -> None:
    with core.connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS manual_review_items (
            candidate_id INTEGER NOT NULL, document_type TEXT NOT NULL, field TEXT NOT NULL,
            attempt_id TEXT NOT NULL, strikes INTEGER NOT NULL DEFAULT 1,
            escalated_at TEXT, updated_at TEXT NOT NULL,
            PRIMARY KEY (candidate_id, document_type, field))""")


def _nice(field: str) -> str:
    return str(field or "").replace("_", " ").strip().capitalize()


def _doc_label(doc_type: str) -> str:
    try:
        import docs_core as docs
        for t in docs.DOC_TYPES:
            if t["key"] == doc_type:
                return t["label"]
    except Exception:  # noqa: BLE001
        pass
    return _nice(doc_type)


def _attempt_id(file_sha: str, candidate_value) -> str:
    return hashlib.sha256(f"{file_sha}|{candidate_value}".encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ called after every validation
def track(user_id: int, reports: list, digest_by_type: dict) -> dict:
    """Count attempts for every field that still mismatches. Escalate to HR at the threshold.
    Returns {"required": bool, "threshold": n, "items": [...]} which is stored in the validation report."""
    limit = threshold()
    init()
    current = {}
    for rep in reports:
        dt = rep.get("document_type")
        for item in rep.get("mismatched", []):
            current[(dt, item.get("field"))] = item
    newly, pending = [], []
    with core.connect() as conn:
        rows = {(r["document_type"], r["field"]): r for r in conn.execute(
            "SELECT * FROM manual_review_items WHERE candidate_id = ?", (user_id,))}
        for key in set(rows) - set(current):  # fixed, or confirmed by HR
            conn.execute("DELETE FROM manual_review_items WHERE candidate_id=? AND document_type=? AND field=?",
                         (user_id, key[0], key[1]))
        for (dt, field), item in current.items():
            attempt = _attempt_id(digest_by_type.get(dt, ""), item.get("candidate_value"))
            row = rows.get((dt, field))
            if row is None:
                strikes, escalated = 1, None
                conn.execute("INSERT INTO manual_review_items (candidate_id, document_type, field, attempt_id, strikes, updated_at) "
                             "VALUES (?,?,?,?,?,?)", (user_id, dt, field, attempt, strikes, _now()))
            else:
                strikes, escalated = row["strikes"], row["escalated_at"]
                if row["attempt_id"] != attempt:  # new file or a changed entry
                    strikes += 1
                    conn.execute("UPDATE manual_review_items SET attempt_id=?, strikes=?, updated_at=? "
                                 "WHERE candidate_id=? AND document_type=? AND field=?",
                                 (attempt, strikes, _now(), user_id, dt, field))
            if strikes >= limit:
                if not escalated:
                    conn.execute("UPDATE manual_review_items SET escalated_at=? WHERE candidate_id=? AND document_type=? AND field=?",
                                 (_now(), user_id, dt, field))
                    newly.append((dt, field))
                pending.append({"document_type": dt, "document": _doc_label(dt), "field": field,
                                "field_label": _nice(field), "strikes": strikes})
    for dt, field in newly:
        _escalate(user_id, dt, field)
    return {"required": bool(pending), "threshold": limit, "items": pending}


def _escalate(user_id: int, dt: str, field: str) -> None:
    try:
        import workflow_core as wf
        with core.connect() as conn:
            row = conn.execute("SELECT full_name FROM users WHERE id = ?", (user_id,)).fetchone()
        name = row["full_name"] if row else f"Candidate #{user_id}"
        label, fl = _doc_label(dt), _nice(field)
        wf.notify_hr("manual_review", f"Manual review needed: {name}",
                     f"{label} / {fl} still does not match after the candidate's re-upload. "
                     "Open the original document, check it, and verify it on the HR page.", "/hr.html")
        wf.notify(user_id, "manual_review", "HR will check your document",
                  f"{label}: HR will check the {fl.lower()} by hand. You do not need to do anything unless HR contacts you.",
                  "/documents.html", email=False)
        try:
            import audit_log
            audit_log.record("Sent to HR manual review", actor_name="System", actor_role="system", category="Documents",
                             candidate_id=user_id, entity=f"{dt}/{field}",
                             details="Field still mismatched after the candidate's re-upload.")
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        logger.error("Manual review notice failed | error_type=%s", type(exc).__name__)


def pending_items() -> list:
    init()
    limit = threshold()
    with core.connect() as conn:
        rows = conn.execute(
            "SELECT m.candidate_id, m.document_type, m.field, m.strikes, m.escalated_at, u.full_name "
            "FROM manual_review_items m JOIN users u ON u.id = m.candidate_id "
            "WHERE m.strikes >= ? ORDER BY m.escalated_at, m.candidate_id", (limit,)).fetchall()
    return [{"candidate_id": r["candidate_id"], "candidate": r["full_name"], "document_type": r["document_type"],
             "document": _doc_label(r["document_type"]), "field": r["field"], "field_label": _nice(r["field"]),
             "strikes": r["strikes"], "since": r["escalated_at"]} for r in rows]


# ------------------------------------------------------------------ HR endpoints
class VerifyIn(BaseModel):
    document_type: str
    field: str
    note: str = ""


def build(hr_only, candidate_exists) -> APIRouter:
    r = APIRouter()

    @r.get("/api/hr/manual-review")
    async def queue(request: Request):
        hr_only(request)
        return JSONResponse({"items": pending_items(), "threshold": threshold()}, headers=NO_STORE)

    @r.get("/api/hr/candidates/{candidate_id}/documents/{doc_type}/file")
    async def open_original(candidate_id: int, doc_type: str, request: Request):
        """HR opens the candidate's original upload (needed to verify by hand). Audit-logged."""
        hr_only(request)
        import docs_core as docs
        found = docs.get_file(candidate_id, doc_type)
        if not found:
            return JSONResponse({"detail": "Document not found."}, status_code=404)
        path, mime, _name = found
        return FileResponse(path, media_type=mime, headers=NO_STORE, content_disposition_type="inline")

    @r.post("/api/hr/candidates/{candidate_id}/manual-verify")
    async def manual_verify(candidate_id: int, data: VerifyIn, request: Request):
        """HR checked the ORIGINAL document and confirms this field is correct."""
        hr = hr_only(request)
        if not candidate_exists(candidate_id):
            return JSONResponse({"detail": "Candidate not found."}, status_code=404)
        import docs_core as docs
        import document_validation as dv
        import excel_store as excel
        import field_override
        if data.field not in dv.FIELD_MAP.get(data.document_type, {}):
            return JSONResponse({"detail": "Unknown document field."}, status_code=400)
        note = (data.note or "").strip()
        if len(note) < 5:
            return JSONResponse({"detail": "Write a short note saying what you checked (at least 5 characters)."}, status_code=400)
        init()
        with core.connect() as conn:
            row = conn.execute("SELECT strikes FROM manual_review_items WHERE candidate_id=? AND document_type=? AND field=?",
                               (candidate_id, data.document_type, data.field)).fetchone()
        if not row or row["strikes"] < threshold():
            return JSONResponse({"detail": "This item is not waiting for manual review."}, status_code=409)
        saved = excel.get_candidate_profile(candidate_id)
        found = docs.get_file(candidate_id, data.document_type)
        if not saved or not found:
            return JSONResponse({"detail": "The profile or the uploaded document was not found."}, status_code=404)
        fingerprint = dv.profile_fingerprint(saved.get("profile") or {})
        file_sha = hashlib.sha256(found[0].read_bytes()).hexdigest()
        field_override.add(candidate_id, data.document_type, data.field, fingerprint, file_sha, hr["id"], note)
        request.state.audit_entity = f"{data.document_type}/{data.field}"
        request.state.audit_note = "HR verified the field by hand against the original document"
        try:
            report = await asyncio.to_thread(dv.run_candidate_validation, candidate_id)
        except Exception as exc:  # noqa: BLE001
            logger.error("Validation after manual verify failed | error_type=%s", type(exc).__name__)
            return {"status": "verified", "revalidated": False,
                    "detail": "Verified. Press Validate documents to refresh the report."}
        return {"status": "verified", "revalidated": True, "overall_status": report.get("overall_status"),
                "summary": report.get("summary"), "manual_review": report.get("manual_review")}

    return r
