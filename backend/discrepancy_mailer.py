"""Mail the candidate when document validation finds mismatched or missing details.

Runs at the end of "Validate documents" (single and bulk). For every mismatch / missing
field it
  1. builds a PDF report (HTML if PDF fails; saved for HR in data/validation_reports/ and attached to the mail),
  2. emails the candidate a short list of what to correct,
  3. adds an in-app notification for the candidate.
It never raises: a mail problem must not break validation.

.env:  VALIDATION_MAIL=on (default) | off      SMTP_* as for the other mails
The same list of issues is not mailed twice: a new mail goes out only when the issues change.
"""
import hashlib
import json
import logging
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from html import escape
from pathlib import Path

logger = logging.getLogger("aarambh.discrepancy_mailer")

BASE = Path(__file__).resolve().parent
REPORT_DIR = BASE / "data" / "validation_reports"
SENT_FILE = REPORT_DIR / "_last_sent.json"

DOC_LABELS = {
    "aadhaar": "Aadhaar card", "pan": "PAN card", "bank_proof": "Bank proof (cheque / passbook)",
    "edu_10th": "10th marksheet", "edu_12th": "12th marksheet", "edu_degree": "Degree certificate",
    "experience": "Experience letter",
}
# Identity numbers and dates are never repeated in an e-mail, only named.
SENSITIVE_FIELDS = {"aadhaar_number", "pan_number", "account_number", "date_of_birth", "uan"}


def enabled() -> bool:
    return os.environ.get("VALIDATION_MAIL", "on").strip().lower() not in ("off", "0", "false", "no")


def _nice(field: str) -> str:
    return str(field or "").replace("_", " ").strip().capitalize()


# ------------------------------------------------------------------ issues
def collect_issues(report: dict) -> list:
    """Flat list of {document, field, kind, message, candidate_value, document_value}."""
    issues = []
    for doc in report.get("documents", []):
        label = DOC_LABELS.get(doc.get("document_type"), _nice(doc.get("document_type")))
        status = doc.get("status")
        if status == "not_uploaded":
            issues.append({"document": label, "field": "document", "kind": "not_uploaded",
                           "message": "This document has not been uploaded. Please upload it."})
            continue
        if status == "extraction_failed" and doc.get("error_kind") == "system":
            continue  # our own error (AWS, code): never blame or e-mail the candidate for it
        if status in ("extraction_failed", "file_unavailable", "not_found_in_combined_pdf"):
            issues.append({"document": label, "field": "document", "kind": "unreadable",
                           "message": "We could not read this document. Please upload a clear, complete copy."})
            continue
        for item in doc.get("mismatched", []):
            field = item.get("field")
            sensitive = field in SENSITIVE_FIELDS
            if "Low extraction confidence" in str(item.get("reason", "")):
                kind, msg = "unclear", "This part of the document is not clear enough to read. Please upload a clearer copy."
            else:
                kind, msg = "mismatch", "What you entered does not match the document. Please correct your entry, or upload a clearer copy of the document."
            issues.append({"document": label, "field": field, "kind": kind, "message": msg,
                           "candidate_value": None if sensitive else item.get("candidate_value"),
                           "document_value": None if sensitive else item.get("document_value")})
        for item in doc.get("missing", []):
            field = item.get("field")
            where = item.get("missing_from")
            if where == "candidate_profile":
                issues.append({"document": label, "field": field, "kind": "missing_in_profile",
                               "message": "This is on your document but missing in your registration. Please add it."})
            else:
                issues.append({"document": label, "field": field, "kind": "missing_in_document",
                               "message": "We could not find this on the uploaded document. Please upload a clearer or correct copy."})
    return issues


def _signature(issues: list) -> str:
    key = sorted((i["document"], str(i["field"]), i["kind"]) for i in issues)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


# ------------------------------------------------------------------ report + mail text
def build_report_html(name: str, issues: list, generated: str) -> str:
    rows = []
    for i in issues:
        cand = escape(str(i.get("candidate_value") or "—"))
        doc = escape(str(i.get("document_value") or "—"))
        rows.append(f"<tr><td>{escape(i['document'])}</td><td>{escape(_nice(i['field']))}</td>"
                    f"<td>{cand}</td><td>{doc}</td><td>{escape(i['message'])}</td></tr>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Document check report - {escape(name)}</title>
<style>body{{font-family:Arial,sans-serif;margin:32px;color:#222}}h1{{font-size:20px}}
table{{border-collapse:collapse;width:100%;margin-top:16px}}th,td{{border:1px solid #ccc;padding:8px;text-align:left;font-size:13px;vertical-align:top}}
th{{background:#eee}}p.note{{color:#555;font-size:12px;margin-top:20px}}</style></head><body>
<h1>Document check report</h1>
<p><b>Candidate:</b> {escape(name)}<br><b>Generated:</b> {escape(generated)}<br><b>Items to correct:</b> {len(issues)}</p>
<table><tr><th>Document</th><th>Field</th><th>Your entry</th><th>On the document</th><th>What to do</th></tr>
{''.join(rows)}</table>
<p class="note">This is an automated check. If a detail is correct as entered, upload a clearer copy of the document or contact HR.
Identity and account numbers are not shown in this report.</p></body></html>"""


def build_mail_text(name: str, issues: list) -> tuple:
    company = os.getenv("COMPANY_NAME", "Catnip Infotech")
    lines = []
    for i in issues:
        lines.append(f"  - {i['document']} / {_nice(i['field'])}: {i['message']}")
    body = (f"Dear {name},\n\n"
            "We checked your registration details against the documents you uploaded. "
            "The following items are missing or do not match our records:\n\n"
            + "\n".join(lines) +
            "\n\nPlease log in to Aarambh, correct your details or upload the right document, and submit again. "
            "A detailed report is attached.\n\n"
            f"Regards,\nHR Team, {company}")
    return f"{company}: please correct your onboarding details", body


def build_report_pdf(html: str):
    """HTML -> PDF bytes with PyMuPDF (already in requirements). None if it cannot be made."""
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        story = fitz.Story(html=html)
        writer_stream = __import__("io").BytesIO()
        writer = fitz.DocumentWriter(writer_stream)
        page = fitz.paper_rect("a4")
        area = page + (36, 36, -36, -36)
        more = True
        while more:
            device = writer.begin_page(page)
            more, _ = story.place(area)
            story.draw(device)
            writer.end_page()
        writer.close()
        return writer_stream.getvalue()
    except Exception as exc:  # noqa: BLE001
        logger.error("PDF report could not be built (%s: %s); sending HTML instead.", type(exc).__name__, exc)
        return None


def _send(to: str, subject: str, body: str, attachment_name: str, attachment: bytes, subtype: str) -> dict:
    host = os.getenv("SMTP_HOST", "")
    if not host:
        return {"status": "skipped", "detail": "SMTP_HOST is not set."}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")
    msg["To"] = to
    msg.set_content(body)
    maintype = "application" if subtype == "pdf" else "text"
    msg.add_attachment(attachment, maintype=maintype, subtype=subtype, filename=attachment_name)
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        logger.error("Discrepancy mail failed: %s: %s", type(exc).__name__, exc)
        return {"status": "failed", "detail": str(exc)[:160]}
    return {"status": "sent", "detail": to}


# ------------------------------------------------------------------ entry point
def _load_sent() -> dict:
    try:
        return json.loads(SENT_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def latest_report_path(candidate_id: int):
    files = sorted(REPORT_DIR.glob(f"candidate_{candidate_id}_*.*"))
    return files[-1] if files else None


def handle_report(report: dict) -> dict:
    """Called with the finished validation report. Returns a small status dict stored in the report."""
    try:
        if not enabled():
            return {"status": "disabled"}
        candidate_id = int(report.get("candidate_id"))
        issues = collect_issues(report)
        if not issues:
            return {"status": "no_issues", "issues": 0}

        import auth_core as core
        with core.connect() as conn:
            row = conn.execute("SELECT full_name, email FROM users WHERE id = ?", (candidate_id,)).fetchone()
        if not row:
            return {"status": "failed", "detail": "Candidate not found."}
        name, email = row["full_name"], row["email"]

        generated = datetime.now().strftime("%Y-%m-%d %H:%M")
        html = build_report_html(name, issues, generated)
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        pdf = build_report_pdf(html)
        if pdf:
            path, payload, subtype = REPORT_DIR / f"candidate_{candidate_id}_{stamp}.pdf", pdf, "pdf"
            path.write_bytes(pdf)
        else:  # fall back to the printable HTML page
            path, payload, subtype = REPORT_DIR / f"candidate_{candidate_id}_{stamp}.html", html.encode("utf-8"), "html"
            path.write_bytes(payload)

        signature = _signature(issues)
        sent = _load_sent()
        if sent.get(str(candidate_id)) == signature:
            return {"status": "already_sent", "issues": len(issues), "report_file": path.name,
                    "detail": "Same issues were already mailed; nothing new to send."}

        subject, body = build_mail_text(name, issues)
        result = _send(email, subject, body, path.name, payload, subtype)
        if result["status"] == "sent":
            sent[str(candidate_id)] = signature
            SENT_FILE.write_text(json.dumps(sent), encoding="utf-8")

        try:  # in-app bell for the candidate (e-mail already handled above)
            import workflow_core as wf
            wf.notify(candidate_id, "validation_issues", "Some details need your attention",
                      f"{len(issues)} item(s) are missing or do not match your documents. Check your e-mail or update your details.",
                      "/register.html", email=False)
        except Exception as exc:  # noqa: BLE001
            logger.error("Could not add in-app notification: %s", exc)

        result.update({"issues": len(issues), "report_file": path.name, "to": email})
        return result
    except Exception as exc:  # noqa: BLE001
        logger.error("Discrepancy mailer failed: %s: %s", type(exc).__name__, exc)
        return {"status": "failed", "detail": f"{type(exc).__name__}"}
