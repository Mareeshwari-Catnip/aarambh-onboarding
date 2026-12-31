"""SQLite storage for onboarding checklist tasks and notification log (steps 6 and 7)."""

from datetime import datetime, timezone

import auth_core as core


def init_db() -> None:
    with core.connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS onboarding_task (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                task_key      TEXT NOT NULL,
                team          TEXT NOT NULL,
                title         TEXT NOT NULL,
                due_date      TEXT,
                odoo_task_id  INTEGER NOT NULL,
                assignee_note TEXT,
                created_at    TEXT NOT NULL,
                UNIQUE (candidate_id, task_key)
            );

            CREATE TABLE IF NOT EXISTS onboarding_notification (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                team          TEXT NOT NULL,
                channel       TEXT NOT NULL,
                status        TEXT NOT NULL,
                detail        TEXT,
                created_at    TEXT NOT NULL
            );
            """
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def saved_tasks(candidate_id: int) -> dict:
    with core.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM onboarding_task WHERE candidate_id = ? ORDER BY id", (candidate_id,)
        ).fetchall()
    return {r["task_key"]: dict(r) for r in rows}


def save_task(candidate_id: int, task_key: str, team: str, title: str,
              due_date: str, odoo_task_id: int, assignee_note: str) -> None:
    with core.connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO onboarding_task
               (candidate_id, task_key, team, title, due_date, odoo_task_id, assignee_note, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (candidate_id, task_key, team, title, due_date, odoo_task_id, assignee_note, _now()),
        )


def log_notification(candidate_id: int, team: str, channel: str, status: str, detail: str) -> None:
    with core.connect() as conn:
        conn.execute(
            """INSERT INTO onboarding_notification
               (candidate_id, team, channel, status, detail, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (candidate_id, team, channel, status, detail[:500], _now()),
        )


def notifications(candidate_id: int) -> list:
    with core.connect() as conn:
        rows = conn.execute(
            "SELECT team, channel, status, detail, created_at FROM onboarding_notification "
            "WHERE candidate_id = ? ORDER BY id DESC LIMIT 20",
            (candidate_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def set_status_in_progress(candidate_id: int) -> None:
    with core.connect() as conn:
        conn.execute(
            "UPDATE users SET onboarding_status = 'onboarding_in_progress' "
            "WHERE id = ? AND onboarding_status = 'employee_created'",
            (candidate_id,),
        )


def sync_completion(candidate_id: int, all_done: bool) -> str:
    """Keep the candidate status in step with the Odoo tasks.
    All tasks done -> 'completed'. A task reopened later -> back to 'onboarding_in_progress'."""
    with core.connect() as conn:
        if all_done:
            conn.execute(
                "UPDATE users SET onboarding_status = 'completed' "
                "WHERE id = ? AND onboarding_status IN ('employee_created', 'onboarding_in_progress')",
                (candidate_id,),
            )
        else:
            conn.execute(
                "UPDATE users SET onboarding_status = 'onboarding_in_progress' "
                "WHERE id = ? AND onboarding_status = 'completed'",
                (candidate_id,),
            )
        row = conn.execute("SELECT onboarding_status FROM users WHERE id = ?", (candidate_id,)).fetchone()
    return row["onboarding_status"] if row else ""
