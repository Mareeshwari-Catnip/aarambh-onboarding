"""Job position / assignment storage for Aarambh (SQLite).

One row per candidate. The candidate only chooses a job position.
Department and reporting manager are always re-derived from Odoo on the server.
HR adds Work Location and Joining Date at approval.
"""

from datetime import datetime, timezone

import auth_core as core


def init_db() -> None:
    with core.connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS onboarding_assignment (
                candidate_id     INTEGER PRIMARY KEY,
                job_id           INTEGER NOT NULL,
                job_name         TEXT,
                department_id    INTEGER,
                department_name  TEXT,
                manager_id       INTEGER,
                manager_name     TEXT,
                work_location_id INTEGER,
                work_location    TEXT,
                joining_date     TEXT,
                confirmed_by     INTEGER,
                confirmed_at     TEXT,
                updated_at       TEXT NOT NULL,
                FOREIGN KEY (candidate_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )


def save_job_choice(candidate_id: int, resolved: dict) -> None:
    """Candidate step: store the chosen job and the department/manager derived from Odoo.
    Clears any earlier HR confirmation only if the job actually changed."""
    now = datetime.now(timezone.utc).isoformat()
    with core.connect() as conn:
        old = conn.execute(
            "SELECT job_id FROM onboarding_assignment WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()

        if old and old["job_id"] != resolved["job_id"]:
            conn.execute(
                """UPDATE onboarding_assignment
                   SET work_location_id = NULL, work_location = NULL,
                       joining_date = NULL, confirmed_by = NULL, confirmed_at = NULL
                   WHERE candidate_id = ?""",
                (candidate_id,),
            )

        conn.execute(
            """
            INSERT INTO onboarding_assignment
                (candidate_id, job_id, job_name, department_id, department_name,
                 manager_id, manager_name, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candidate_id) DO UPDATE SET
                job_id = excluded.job_id,
                job_name = excluded.job_name,
                department_id = excluded.department_id,
                department_name = excluded.department_name,
                manager_id = excluded.manager_id,
                manager_name = excluded.manager_name,
                updated_at = excluded.updated_at
            """,
            (
                candidate_id,
                resolved["job_id"], resolved["job_name"],
                resolved["department_id"], resolved["department_name"],
                resolved["manager_id"], resolved["manager_name"],
                now,
            ),
        )


def save_hr_confirmation(
    candidate_id: int,
    resolved: dict,
    work_location_id: int,
    work_location: str,
    joining_date: str,
    reviewer_id: int,
) -> None:
    """HR step: store the fresh Odoo-derived values plus location and joining date."""
    now = datetime.now(timezone.utc).isoformat()
    with core.connect() as conn:
        conn.execute(
            """
            INSERT INTO onboarding_assignment
                (candidate_id, job_id, job_name, department_id, department_name,
                 manager_id, manager_name, work_location_id, work_location,
                 joining_date, confirmed_by, confirmed_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candidate_id) DO UPDATE SET
                job_id = excluded.job_id,
                job_name = excluded.job_name,
                department_id = excluded.department_id,
                department_name = excluded.department_name,
                manager_id = excluded.manager_id,
                manager_name = excluded.manager_name,
                work_location_id = excluded.work_location_id,
                work_location = excluded.work_location,
                joining_date = excluded.joining_date,
                confirmed_by = excluded.confirmed_by,
                confirmed_at = excluded.confirmed_at,
                updated_at = excluded.updated_at
            """,
            (
                candidate_id,
                resolved["job_id"], resolved["job_name"],
                resolved["department_id"], resolved["department_name"],
                resolved["manager_id"], resolved["manager_name"],
                work_location_id, work_location, joining_date,
                reviewer_id, now, now,
            ),
        )


def get(candidate_id: int):
    with core.connect() as conn:
        row = conn.execute(
            "SELECT * FROM onboarding_assignment WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
    return dict(row) if row else None


def positions_by_candidate() -> dict:
    """candidate_id -> job_name, used to fill the Position column on the HR dashboard."""
    with core.connect() as conn:
        rows = conn.execute(
            "SELECT candidate_id, job_name FROM onboarding_assignment"
        ).fetchall()
    return {r["candidate_id"]: r["job_name"] for r in rows}
