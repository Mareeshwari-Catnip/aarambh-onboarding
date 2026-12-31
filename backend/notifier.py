"""Email notification to the HR and IT teams about pending onboarding activities.

Set these in .env to turn email on (otherwise it is skipped and logged):
  SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM
  HR_NOTIFY_EMAIL, IT_NOTIFY_EMAIL   (one or more addresses, comma separated)
Odoo also notifies each assignee itself when a task is assigned to them.
"""

import os
import smtplib
from email.message import EmailMessage


def _recipients(team: str) -> list:
    raw = os.getenv(f"{team}_NOTIFY_EMAIL", "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def send_team_email(team: str, employee_name: str, joining_date: str, tasks: list) -> dict:
    """tasks: [{'title':..., 'due':...}]. Returns {'status': sent|skipped|failed, 'detail': str}."""
    to = _recipients(team)
    host = os.getenv("SMTP_HOST", "")
    if not to:
        return {"status": "skipped", "detail": f"{team}_NOTIFY_EMAIL is not set."}
    if not host:
        return {"status": "skipped", "detail": "SMTP_HOST is not set."}

    lines = [
        f"New joiner: {employee_name}",
        f"Joining date: {joining_date}",
        "",
        f"Pending onboarding activities for {team}:",
    ] + [f"- {t['title']} (due {t['due']})" for t in tasks] + [
        "",
        "Tasks are in the Odoo project 'Employee Onboarding'.",
    ]

    msg = EmailMessage()
    msg["Subject"] = f"Onboarding: {len(tasks)} pending {team} task(s) for {employee_name}"
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")
    msg["To"] = ", ".join(to)
    msg.set_content("\n".join(lines))

    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}
    return {"status": "sent", "detail": f"Sent to {', '.join(to)}"}


def send_plain_email(to: list, subject: str, body: str) -> dict:
    """Generic email used for candidate and HR notifications. Skipped when SMTP is not configured."""
    host = os.getenv("SMTP_HOST", "")
    if not to or not host:
        return {"status": "skipped", "detail": "SMTP_HOST is not set."}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")
    msg["To"] = ", ".join(to)
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        print(f"Email to {to} failed: {type(exc).__name__}: {exc}")
        return {"status": "failed", "detail": str(exc)[:200]}
    return {"status": "sent", "detail": ", ".join(to)}
