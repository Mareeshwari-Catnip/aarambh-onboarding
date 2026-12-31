"""Steps 6 and 7: create the onboarding checklist in the Odoo Project and notify HR and IT.

Safe to run again: a task already created for a candidate is never created twice,
so a retry after a partial failure only adds what is missing.
"""

import auth_core as core
import assignment_core
import notifier
import odoo_onboarding as odoo
import onboarding_core as store


def _candidate(candidate_id: int) -> dict:
    item = next((c for c in core.list_candidates() if c["id"] == candidate_id), None)
    if not item:
        raise ValueError("Candidate not found.")
    status = item.get("status") or item.get("onboarding_status")
    if status not in ("employee_created", "onboarding_in_progress"):
        raise ValueError("Onboarding tasks are created after the Odoo employee exists.")
    return item


def _html(text: str, employee: str, a: dict) -> str:
    rows = [
        ("Employee", employee),
        ("Position", a.get("job_name")),
        ("Department", a.get("department_name")),
        ("Reporting manager", a.get("manager_name")),
        ("Work location", a.get("work_location")),
        ("Joining date", a.get("joining_date")),
    ]
    details = "".join(f"<li>{k}: {v or '-'}</li>" for k, v in rows)
    return f"<p>{text}</p><ul>{details}</ul>"


def start_onboarding(candidate_id: int) -> dict:
    candidate = _candidate(candidate_id)
    a = assignment_core.get(candidate_id)
    if not a or not a.get("joining_date"):
        raise ValueError("HR has not confirmed the joining date for this candidate.")
    name = candidate.get("full_name") or candidate.get("name") or f"Candidate {candidate_id}"

    project_id = odoo.ensure_project()
    tags = odoo.ensure_tags(["Onboarding"] + list(odoo.TEAM_LABELS.values()))
    hr_users, hr_missing = odoo.resolve_logins("ONBOARDING_HR_LOGINS")
    it_users, it_missing = odoo.resolve_logins("ONBOARDING_IT_LOGINS")
    mgr_user = odoo.manager_user_id(a.get("manager_id"))
    assignees = {"HR": hr_users, "IT": it_users, "MANAGER": [mgr_user] if mgr_user else []}

    existing = store.saved_tasks(candidate_id)
    checklist = odoo.checklist_for(a.get("department_name"), a.get("job_name"))
    created = []
    for key, team, title, offset, text in checklist:
        if key in existing:
            continue
        due = odoo.due_date(a["joining_date"], offset)
        users = assignees[team]
        task_id = odoo.create_task(
            project_id,
            f"[{name}] {title}",
            _html(text, name, a),
            due,
            users,
            [tags["Onboarding"], tags[odoo.TEAM_LABELS[team]]],
        )
        note = "assigned" if users else "unassigned (no Odoo user found for this team)"
        store.save_task(candidate_id, key, team, title, due, task_id, note)
        created.append({"team": team, "title": title, "due": due})

    store.set_status_in_progress(candidate_id)

    # Step 7: tell HR and IT what is pending for this joiner.
    notifications = []
    if created:
        for team in ("HR", "IT"):
            team_tasks = [t for t in created if t["team"] == team]
            if not team_tasks:
                continue
            result = notifier.send_team_email(team, name, a["joining_date"], team_tasks)
            store.log_notification(candidate_id, team, "email", result["status"], result["detail"])
            notifications.append({"team": team, **result})

    total = len(checklist)
    warnings = []
    if hr_missing: warnings.append("No Odoo user for HR login(s): " + ", ".join(hr_missing))
    if it_missing: warnings.append("No Odoo user for IT login(s): " + ", ".join(it_missing))
    if not hr_users: warnings.append("ONBOARDING_HR_LOGINS not set: HR tasks are unassigned.")
    if not it_users: warnings.append("ONBOARDING_IT_LOGINS not set: IT tasks are unassigned.")
    if not mgr_user: warnings.append("Reporting manager has no Odoo user: manager task is unassigned.")

    return {
        "project_id": project_id,
        "tasks_total": total,
        "tasks_created": len(created),
        "tasks_existing": total - len(created),
        "notifications": notifications,
        "warnings": warnings,
    }


def onboarding_overview(candidate_id: int) -> dict:
    """Checklist with live status from Odoo (falls back to stored data if Odoo is unreachable)."""
    item = next((c for c in core.list_candidates() if c["id"] == candidate_id), None)
    if not item:
        raise ValueError("Candidate not found.")
    saved = store.saved_tasks(candidate_id)
    tasks = list(saved.values())

    live_ok = True
    states = {}
    try:
        states = odoo.task_states([t["odoo_task_id"] for t in tasks])
    except Exception:  # noqa: BLE001
        live_ok = False

    rows = [{
        "title": t["title"], "team": odoo.TEAM_LABELS.get(t["team"], t["team"]),
        "due_date": t["due_date"], "assignee": t["assignee_note"],
        "status": states.get(t["odoo_task_id"], "unknown") if live_ok else "unknown",
    } for t in tasks]
    done = sum(1 for r in rows if r["status"] in ("done", "cancelled"))
    # Completion of the whole onboarding is decided by the new-joiner tasks (workflow_core),
    # not by the HR/IT checklist in Odoo.
    return {
        "candidate": item.get("full_name") or item.get("name"),
        "tasks": rows,
        "total": len(rows),
        "done": done,
        "live": live_ok,
        "all_done": bool(rows) and done == len(rows),
        "notifications": store.notifications(candidate_id),
    }
