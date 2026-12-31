"""In-app notifications and the new-joiner task cycle.

Cycle:  HR assigns a task  ->  candidate does it and submits  ->  HR approves
        (or asks for changes)  ->  when every task is approved the candidate's
        onboarding status becomes 'completed'.

Every step creates an in-app notification (bell icon) and, when SMTP is set in
.env, an email as well.
"""
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import auth_core as core
import docs_core as docs
import notifier
import odoo_onboarding as odoo

TASK_DIR = Path(os.environ.get("AARAMBH_UPLOADS", Path(__file__).parent / "uploads")) / "tasks"
ACTIVE_STATUSES = ("employee_created", "onboarding_in_progress", "completed")

# One-click starter tasks for HR. HR can edit or delete them after adding.



def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db() -> None:
    with core.connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind       TEXT NOT NULL,
                title      TEXT NOT NULL,
                body       TEXT,
                link       TEXT,
                created_at TEXT NOT NULL,
                read_at    TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications (user_id, read_at);

            CREATE TABLE IF NOT EXISTS joinee_tasks (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title           TEXT NOT NULL,
                description     TEXT,
                due_date        TEXT,
                requires_file   INTEGER NOT NULL DEFAULT 0,
                status          TEXT NOT NULL DEFAULT 'assigned',
                candidate_note  TEXT,
                hr_comment      TEXT,
                file_name       TEXT,
                file_path       TEXT,
                assigned_by     INTEGER,
                created_at      TEXT NOT NULL,
                submitted_at    TEXT,
                reviewed_at     TEXT
            );
                        CREATE INDEX IF NOT EXISTS idx_task_cand ON joinee_tasks (candidate_id);
            """
        )
        # upgrade databases created before Odoo-sourced tasks existed
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(joinee_tasks)")}
        if "odoo_template_id" not in cols:
            conn.execute("ALTER TABLE joinee_tasks ADD COLUMN odoo_template_id INTEGER")
        if "mandatory" not in cols:
            conn.execute("ALTER TABLE joinee_tasks ADD COLUMN mandatory INTEGER NOT NULL DEFAULT 0")


# ---------------------------------------------------------------- notifications
def _send_email_async(to: str, subject: str, body: str) -> None:
    if not to:
        return
    threading.Thread(target=notifier.send_plain_email, args=([to], subject, body), daemon=True).start()


def notify(user_id: int, kind: str, title: str, body: str = "", link: str = "", email: bool = True) -> None:
    with core.connect() as conn:
        conn.execute(
            "INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
            (user_id, kind, title[:200], body[:600], link, _now()),
        )
        row = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
    if email and row:
        _send_email_async(row["email"], f"Aarambh: {title}", f"{body}\n\nOpen Aarambh to continue.")


def notify_hr(kind: str, title: str, body: str = "", link: str = "") -> int:
    with core.connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE role = 'hr'")]
    for uid in ids:
        notify(uid, kind, title, body, link)
    return len(ids)


def list_notifications(user_id: int, limit: int = 30) -> dict:
    with core.connect() as conn:
        rows = conn.execute(
            "SELECT id, kind, title, body, link, created_at, read_at FROM notifications "
            "WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
        unread = conn.execute(
            "SELECT COUNT(*) c FROM notifications WHERE user_id = ? AND read_at IS NULL", (user_id,)).fetchone()["c"]
    return {"unread": unread, "items": [dict(r) for r in rows]}


def mark_read(user_id: int, ids: Optional[list] = None) -> None:
    with core.connect() as conn:
        if ids:
            marks = ",".join("?" * len(ids))
            conn.execute(f"UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL AND id IN ({marks})",
                         [_now(), user_id, *[int(i) for i in ids]])
        else:
            conn.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (_now(), user_id))


def candidate_name(candidate_id: int) -> str:
    with core.connect() as conn:
        row = conn.execute("SELECT full_name FROM users WHERE id = ?", (candidate_id,)).fetchone()
    return row["full_name"] if row else f"Candidate {candidate_id}"


# ---------------------------------------------------------------- tasks
def _public(row) -> dict:
    d = dict(row)
    d.pop("file_path", None)
    d["has_file"] = bool(d.get("file_name"))
    d["requires_file"] = bool(d["requires_file"])
    d["mandatory"] = bool(d.get("mandatory"))
    d["from_odoo"] = d.get("odoo_template_id") is not None
    return d


def _require_active(candidate_id: int) -> dict:
    with core.connect() as conn:
        row = conn.execute("SELECT id, role, onboarding_status FROM users WHERE id = ?", (candidate_id,)).fetchone()
    if not row or row["role"] != "candidate":
        raise core.AuthError("Candidate not found.", 404)
    if row["onboarding_status"] not in ACTIVE_STATUSES:
        raise core.AuthError("Tasks can be assigned after the employee profile is created.", 409)
    return dict(row)


def list_tasks(candidate_id: int) -> list:
    with core.connect() as conn:
        rows = conn.execute("SELECT * FROM joinee_tasks WHERE candidate_id = ? ORDER BY id", (candidate_id,)).fetchall()
    return [_public(r) for r in rows]


def summary(candidate_id: int) -> dict:
    tasks = list_tasks(candidate_id)
    return {
        "total": len(tasks),
        "approved": sum(1 for t in tasks if t["status"] == "approved"),
        "submitted": sum(1 for t in tasks if t["status"] == "submitted"),
        "open": sum(1 for t in tasks if t["status"] in ("assigned", "changes_requested")),
    }


def _valid_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise core.AuthError("Due date must be YYYY-MM-DD.")
    datetime.strptime(value, "%Y-%m-%d")
    return value


def add_tasks(candidate_id: int, hr_id: int, items: list) -> list:
    _require_active(candidate_id)
    created = []
    with core.connect() as conn:
        for it in items:
            title = (it.get("title") or "").strip()
            if not (3 <= len(title) <= 150):
                raise core.AuthError("Task title must be 3 to 150 characters.")
            cur = conn.execute(
                                """INSERT INTO joinee_tasks (candidate_id, title, description, due_date, requires_file, assigned_by, created_at,
                                            odoo_template_id, mandatory)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (candidate_id, title, (it.get("description") or "").strip()[:1000],
                 _valid_date(it.get("due_date")), 1 if it.get("requires_file") else 0, hr_id, _now(),
                 it.get("odoo_template_id"), 1 if it.get("mandatory") else 0))
            created.append(cur.lastrowid)
        # first task moves the candidate into 'in progress'; a new task reopens a finished onboarding
        conn.execute("UPDATE users SET onboarding_status = 'onboarding_in_progress' WHERE id = ? AND onboarding_status IN ('employee_created','completed')",
                     (candidate_id,))
    if len(created) == 1:
        t = next(x for x in list_tasks(candidate_id) if x["id"] == created[0])
        notify(candidate_id, "task_assigned", f"New task: {t['title']}",
               (t["description"] or "HR has assigned you a new onboarding task.") + (f" Due {t['due_date']}." if t["due_date"] else ""),
               "/tasks.html")
    else:
        notify(candidate_id, "task_assigned", f"{len(created)} new onboarding tasks assigned",
               "HR has assigned you onboarding tasks. Open My tasks to see them.", "/tasks.html")
    return created


def odoo_templates(candidate_id: int) -> dict:
    """Standard tasks from Odoo, each marked with whether this joiner already has it."""
    have = {t["odoo_template_id"] for t in _rows(candidate_id) if t["odoo_template_id"] is not None}
    items = odoo.list_joinee_templates()
    for t in items:
        t["assigned"] = t["id"] in have
    return {"templates": items, "missing_mandatory": [t["title"] for t in items if t["mandatory"] and not t["assigned"]]}


def _rows(candidate_id: int) -> list:
    with core.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM joinee_tasks WHERE candidate_id = ?", (candidate_id,))]


def assign_from_odoo(candidate_id: int, hr_id: int, template_ids: Optional[list], mandatory_only: bool, due_date: Optional[str]) -> list:
    """Create joiner tasks from Odoo templates. The title and instructions come from Odoo, never from the browser."""
    _require_active(candidate_id)
    due = _valid_date(due_date)
    have = {t["odoo_template_id"] for t in _rows(candidate_id) if t["odoo_template_id"] is not None}
    wanted = [t for t in odoo.list_joinee_templates()
              if t["id"] not in have and ((t["mandatory"]) if mandatory_only else (t["id"] in set(template_ids or [])))]
    if not wanted:
        raise core.AuthError("Nothing to assign: those tasks are already assigned.", 409)
    return add_tasks(candidate_id, hr_id, [{
        "title": t["title"], "description": t["description"], "due_date": due, "requires_file": t["requires_file"],
        "odoo_template_id": t["id"], "mandatory": t["mandatory"]} for t in wanted])


def missing_mandatory(candidate_id: int) -> list:
    """Mandatory Odoo templates this joiner has not been given yet. Empty if Odoo cannot be reached."""
    try:
        return odoo_templates(candidate_id)["missing_mandatory"]
    except Exception as exc:  # noqa: BLE001
        print(f"Could not check mandatory tasks in Odoo: {type(exc).__name__}: {exc}")
        return []


def delete_task(task_id: int) -> None:
    with core.connect() as conn:
        row = conn.execute("SELECT candidate_id, status, file_path FROM joinee_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise core.AuthError("Task not found.", 404)
        if row["status"] == "approved":
            raise core.AuthError("An approved task cannot be deleted.", 409)
        conn.execute("DELETE FROM joinee_tasks WHERE id = ?", (task_id,))
    if row["file_path"]:
        Path(row["file_path"]).unlink(missing_ok=True)
    sync_completion(row["candidate_id"])


def _own_task(candidate_id: int, task_id: int):
    with core.connect() as conn:
        row = conn.execute("SELECT * FROM joinee_tasks WHERE id = ? AND candidate_id = ?", (task_id, candidate_id)).fetchone()
    if not row:
        raise core.AuthError("Task not found.", 404)
    return row


def save_task_file(candidate_id: int, task_id: int, filename: str, data: bytes) -> dict:
    row = _own_task(candidate_id, task_id)
    if row["status"] in ("submitted", "approved"):
        raise core.AuthError("This task is already submitted. You cannot change the file now.", 409)
    ext = docs.validate_upload(filename, data)
    TASK_DIR.mkdir(parents=True, exist_ok=True)
    path = TASK_DIR / f"{candidate_id}_{task_id}_{uuid.uuid4().hex[:8]}.{ext}"
    path.write_bytes(data)
    if row["file_path"]:
        Path(row["file_path"]).unlink(missing_ok=True)
    with core.connect() as conn:
        conn.execute("UPDATE joinee_tasks SET file_name = ?, file_path = ? WHERE id = ?",
                     (docs.clean_name(filename), str(path), task_id))
    return {"file_name": docs.clean_name(filename)}


def submit_task(candidate_id: int, task_id: int, note: str) -> dict:
    row = _own_task(candidate_id, task_id)
    if row["status"] in ("submitted", "approved"):
        raise core.AuthError("This task is already submitted.", 409)
    note = (note or "").strip()[:1000]
    if row["requires_file"] and not row["file_path"]:
        raise core.AuthError("Please upload the required file before submitting.")
    if not row["requires_file"] and not note:
        raise core.AuthError("Add a short note confirming you completed this task.")
    with core.connect() as conn:
        conn.execute("UPDATE joinee_tasks SET status='submitted', candidate_note=?, submitted_at=?, hr_comment=NULL WHERE id=?",
                     (note, _now(), task_id))
    name = candidate_name(candidate_id)
    notify_hr("task_submitted", f"{name} submitted: {row['title']}", "Review and approve it.", f"/hr_tasks.html?c={candidate_id}")
    return {"status": "submitted"}


def get_task_file(task_id: int, candidate_id: Optional[int] = None):
    with core.connect() as conn:
        row = conn.execute("SELECT * FROM joinee_tasks WHERE id = ?", (task_id,)).fetchone()
    if not row or not row["file_path"] or (candidate_id is not None and row["candidate_id"] != candidate_id):
        return None
    mime = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}[row["file_path"].rsplit(".", 1)[-1]]
    return row["file_path"], mime, row["file_name"] or "file"


def review_task(task_id: int, approve: bool, comment: str) -> dict:
    comment = (comment or "").strip()[:600]
    if not approve and not comment:
        raise core.AuthError("Tell the candidate what needs to change.")
    with core.connect() as conn:
        row = conn.execute("SELECT * FROM joinee_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise core.AuthError("Task not found.", 404)
        if row["status"] != "submitted":
            raise core.AuthError("Only a submitted task can be reviewed.", 409)
        conn.execute("UPDATE joinee_tasks SET status=?, hr_comment=?, reviewed_at=? WHERE id=?",
                     ("approved" if approve else "changes_requested", comment, _now(), task_id))
    cid = row["candidate_id"]
    if approve:
        notify(cid, "task_approved", f"Approved: {row['title']}", comment or "HR approved your submission.", "/tasks.html")
    else:
        notify(cid, "task_changes", f"Changes needed: {row['title']}", comment, "/tasks.html")
    status = sync_completion(cid)
    return {"status": "approved" if approve else "changes_requested", "onboarding_status": status}


def sync_completion(candidate_id: int) -> str:
    """All tasks approved -> completed. Anything open again -> back to in progress."""
    t = summary(candidate_id)
    with core.connect() as conn:
        cur = conn.execute("SELECT onboarding_status FROM users WHERE id = ?", (candidate_id,)).fetchone()
        status = cur["onboarding_status"] if cur else ""
        if status not in ACTIVE_STATUSES:
            return status
        all_ok = bool(t["total"]) and t["approved"] == t["total"]
    if all_ok and status != "completed" and missing_mandatory(candidate_id):
        all_ok = False  # HR has not yet assigned every mandatory Odoo task
    with core.connect() as conn:
        if all_ok and status != "completed":
            conn.execute("UPDATE users SET onboarding_status = 'completed' WHERE id = ?", (candidate_id,))
            status = "completed"
            finished = True
        else:
            finished = False
            if status == "completed" and t["approved"] != t["total"]:
                conn.execute("UPDATE users SET onboarding_status = 'onboarding_in_progress' WHERE id = ?", (candidate_id,))
                status = "onboarding_in_progress"
    if finished:
        notify(candidate_id, "onboarding_complete", "Onboarding complete", "All your tasks are approved. You are all set for your first day.", "/dashboard.html")
        notify_hr("onboarding_complete", f"{candidate_name(candidate_id)} completed onboarding", "All tasks have been approved.", f"/hr_tasks.html?c={candidate_id}")
        import completion_report
        completion_report.send_async(candidate_id)  # PDF report to the candidate, HR and IT
    return status


def hr_overview() -> list:
    """Candidates in the onboarding stage with their task counts (for the HR tasks page)."""
    with core.connect() as conn:
        rows = conn.execute(
            f"SELECT id, full_name, email, onboarding_status FROM users WHERE role='candidate' "
            f"AND onboarding_status IN ({','.join('?' * len(ACTIVE_STATUSES))}) ORDER BY id DESC", ACTIVE_STATUSES).fetchall()
    return [{**dict(r), "tasks": summary(r["id"])} for r in rows]
