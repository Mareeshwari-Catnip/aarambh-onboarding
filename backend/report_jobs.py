"""Background queue: HR decision -> Robot Framework -> PDF -> email. Never changes a decision."""
import json, os, queue, smtplib, subprocess, sys, threading
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

import auth_core as core

BASE = Path(__file__).resolve().parent
_queue, _worker = queue.Queue(), None


def _set(job_id, **v):
    with core.connect() as c:
        c.execute(f"UPDATE report_jobs SET {', '.join(k + '=?' for k in v)}, updated_at=datetime('now') WHERE id=?",
                  [*v.values(), job_id])


def get(job_id):
    with core.connect() as c:
        row = c.execute("SELECT * FROM report_jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def init():
    global _worker
    with core.connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS report_jobs (id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL, "
                  "automation_status TEXT DEFAULT 'Pending', email_status TEXT DEFAULT 'Pending', pdf_path TEXT, "
                  "error TEXT, email_error TEXT, updated_at TEXT DEFAULT (datetime('now')))")
        # jobs interrupted by a restart run again
        waiting = [r["id"] for r in c.execute("SELECT id FROM report_jobs WHERE automation_status IN ('Pending','Running')")]
    if not _worker:
        _worker = threading.Thread(target=_work, daemon=True)
        _worker.start()
        for job_id in waiting:
            _queue.put(job_id)


def enqueue(candidate_id):
    """Never raises: the HR decision is already saved."""
    try:
        with core.connect() as c:
            job_id = c.execute("INSERT INTO report_jobs (candidate_id) VALUES (?)", (candidate_id,)).lastrowid
        _queue.put(job_id)
        return job_id
    except Exception as exc:  # noqa: BLE001
        print(f"Report job not queued: {type(exc).__name__}")


def _work():
    while True:
        job_id = _queue.get()
        try:
            run(job_id)
        except Exception as exc:  # noqa: BLE001
            _set(job_id, automation_status="Failed", error=f"{type(exc).__name__}: {exc}"[:300])


def run(job_id):
    job = get(job_id)
    cid = job["candidate_id"]
    out = BASE / "data" / "rpa" / str(cid) / f"validation_{job_id}"
    out.mkdir(parents=True, exist_ok=True)
    pdf = out / f"Candidate_Validation_Report_{cid}.pdf"
    _set(job_id, automation_status="Running", error=None)
    proc = subprocess.run(
        [sys.executable, "-m", "robot", "--outputdir", str(out), "--maxassignlength", "0",
         "--variable", f"CANDIDATE_ID:{cid}", "--variable", f"PDF_PATH:{pdf}", "--variable", f"REPORT_ID:VAL-{cid}-{job_id}",
         str(BASE / "rpa" / "validation_report.robot")],
        cwd=str(BASE), capture_output=True, text=True, timeout=180)
    if proc.returncode or not pdf.exists():
        return _set(job_id, automation_status="Failed", error="Robot run failed. See log.html in " + out.relative_to(BASE).as_posix())
    _set(job_id, automation_status="Completed", pdf_path=pdf.relative_to(BASE).as_posix())
    send(job_id)


def send(job_id):
    """Email only. Safe to retry without running validation again."""
    job = get(job_id)
    try:
        with core.connect() as c:
            user = c.execute("SELECT full_name, email FROM users WHERE id=?", (job["candidate_id"],)).fetchone()
        host = os.getenv("SMTP_HOST", "")
        if not host:
            raise RuntimeError("SMTP_HOST is not set.")
        company = os.getenv("COMPANY_NAME", "Catnip InfoTech Private Limited")
        msg = EmailMessage()
        msg["Subject"], msg["To"] = f"{company}: your validation report", user["email"]
        msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")
        msg.set_content(f"Dear {user['full_name']},\n\nYour latest verification report is attached.\n\n"
                        f"Regards,\nHR Team, {company}")
        path = BASE / job["pdf_path"]
        msg.add_attachment(path.read_bytes(), maintype="application", subtype="pdf", filename=path.name)
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        _set(job_id, email_status="Completed", email_error=None)
    except Exception as exc:  # noqa: BLE001
        _set(job_id, email_status="Failed", email_error=f"{type(exc).__name__}: {exc}"[:200])


def build_router(hr_only):
    init()
    r = APIRouter(prefix="/api/hr/validation-reports")
    missing = lambda: JSONResponse({"detail": "Not available."}, status_code=404)

    @r.get("/candidate/{candidate_id}")
    def jobs(candidate_id: int, request: Request):
        hr_only(request)
        with core.connect() as c:
            return [dict(x) for x in c.execute("SELECT * FROM report_jobs WHERE candidate_id=? ORDER BY id DESC", (candidate_id,))]

    @r.get("/{job_id}/pdf")
    def pdf(job_id: int, request: Request):
        hr_only(request)
        job = get(job_id)
        return FileResponse(BASE / job["pdf_path"], media_type="application/pdf") if job and job["pdf_path"] else missing()

    @r.post("/{job_id}/retry-email")
    def retry_email(job_id: int, request: Request):
        hr_only(request)
        job = get(job_id)
        if not job or not job["pdf_path"] or job["email_status"] != "Failed":
            return missing()
        send(job_id)
        return get(job_id)

    return r
