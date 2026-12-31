"""Step 8: onboarding completion report.

One report per employee (printable HTML page) and one summary for all employees (CSV
that opens in Excel). Task status is read live from the Odoo Project; if Odoo cannot
be reached the report says so instead of guessing.
"""

import csv
import io
from datetime import date, datetime, timezone
from html import escape

import assignment_core
import auth_core as core
import odoo_onboarding as odoo
import onboarding_core as store

ONBOARDING_STATUSES = ("employee_created", "onboarding_in_progress", "completed")
STATE_LABEL = {"done": "Done", "cancelled": "Cancelled", "pending": "Pending", "unknown": "Not known"}
TEAM_ORDER = ("HR", "IT", "MANAGER")


def _employee_row(candidate_id: int):
    with core.connect() as conn:
        return conn.execute(
            "SELECT id, full_name, email, mobile, onboarding_status, odoo_employee_id "
            "FROM users WHERE id = ? AND role = 'candidate'",
            (candidate_id,),
        ).fetchone()


def build_report(candidate_id: int) -> dict:
    row = _employee_row(candidate_id)
    if not row:
        raise ValueError("Candidate not found.")
    if row["onboarding_status"] not in ONBOARDING_STATUSES:
        raise ValueError("The onboarding report is available after the Odoo employee is created.")

    a = assignment_core.get(candidate_id) or {}
    saved = list(store.saved_tasks(candidate_id).values())

    live = True
    states = {}
    try:
        states = odoo.task_states([t["odoo_task_id"] for t in saved])
    except Exception:  # noqa: BLE001
        live = False

    today = date.today().isoformat()
    tasks = []
    for t in saved:
        status = states.get(t["odoo_task_id"], "unknown") if live else "unknown"
        tasks.append({
            "team": t["team"],
            "team_label": odoo.TEAM_LABELS.get(t["team"], t["team"]),
            "title": t["title"],
            "due_date": t["due_date"],
            "status": status,
            "overdue": status == "pending" and bool(t["due_date"]) and t["due_date"] < today,
            "assignee": t["assignee_note"],
        })

    total = len(tasks)
    finished = sum(1 for t in tasks if t["status"] in ("done", "cancelled"))
    overdue = sum(1 for t in tasks if t["overdue"])
    all_done = live and total > 0 and finished == total

    if live:
        stored_status = store.sync_completion(candidate_id, all_done)
    else:
        stored_status = row["onboarding_status"]

    if total == 0:
        overall = "Not started"
    elif not live:
        overall = "Status not available"
    elif all_done:
        overall = "Completed"
    elif overdue:
        overall = "In progress, overdue"
    else:
        overall = "In progress"

    per_team = {}
    for team in TEAM_ORDER:
        team_tasks = [t for t in tasks if t["team"] == team]
        if team_tasks:
            per_team[team] = {
                "label": odoo.TEAM_LABELS.get(team, team),
                "done": sum(1 for t in team_tasks if t["status"] in ("done", "cancelled")),
                "total": len(team_tasks),
            }

    return {
        "candidate_id": candidate_id,
        "name": row["full_name"],
        "email": row["email"],
        "odoo_employee_id": row["odoo_employee_id"],
        "position": a.get("job_name"),
        "department": a.get("department_name"),
        "manager": a.get("manager_name"),
        "work_location": a.get("work_location"),
        "joining_date": a.get("joining_date"),
        "portal_status": stored_status,
        "overall": overall,
        "live": live,
        "tasks": tasks,
        "total": total,
        "done": finished,
        "overdue": overdue,
        "per_team": per_team,
        "notifications": list(reversed(store.notifications(candidate_id))),
        "generated_at": datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
    }


def all_reports() -> list:
    reports = []
    with core.connect() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM users WHERE role = 'candidate' AND onboarding_status IN (?, ?, ?) ORDER BY id",
            ONBOARDING_STATUSES,
        )]
    for candidate_id in ids:
        try:
            reports.append(build_report(candidate_id))
        except ValueError:
            continue
    return reports


# ---------- CSV (Excel) ----------
def _safe(value) -> str:
    """Stop spreadsheet formula injection: a cell starting with = + - @ is shown as text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def render_csv(reports: list) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "Employee", "Email", "Odoo employee ID", "Position", "Department", "Reporting manager",
        "Work location", "Joining date", "Onboarding status", "Tasks done", "Tasks total",
        "HR done/total", "IT done/total", "Manager done/total", "Overdue tasks",
    ])
    for r in reports:
        def team(key):
            t = r["per_team"].get(key)
            return f"{t['done']}/{t['total']}" if t else "-"
        writer.writerow([_safe(x) for x in [
            r["name"], r["email"], r["odoo_employee_id"], r["position"], r["department"], r["manager"],
            r["work_location"], r["joining_date"], r["overall"], r["done"], r["total"],
            team("HR"), team("IT"), team("MANAGER"), r["overdue"],
        ]])
    return out.getvalue()


# ---------- printable HTML (Save as PDF from the browser) ----------
def render_html(r: dict) -> str:
    e = lambda v: escape("" if v is None else str(v))  # noqa: E731

    task_rows = "".join(
        f"<tr><td>{e(t['team_label'])}</td><td>{e(t['title'])}</td><td>{e(t['due_date'])}</td>"
        f"<td class=\"{'bad' if t['overdue'] else ''}\">{e(STATE_LABEL.get(t['status'], t['status']))}"
        f"{' (overdue)' if t['overdue'] else ''}</td></tr>"
        for t in r["tasks"]
    ) or "<tr><td colspan=\"4\">No onboarding tasks have been created yet.</td></tr>"

    team_rows = "".join(
        f"<tr><td>{e(v['label'])}</td><td>{v['done']} of {v['total']}</td></tr>" for v in r["per_team"].values()
    )
    note_rows = "".join(
        f"<li>{e(n['team'])} {e(n['channel'])}: {e(n['status'])} ({e(n['created_at'][:16].replace('T', ' '))})</li>"
        for n in r["notifications"]
    ) or "<li>No notifications recorded.</li>"
    live_note = "" if r["live"] else (
        "<p class=\"bad\">Odoo could not be reached, so task status is not shown in this report.</p>")

    details = [
        ("Employee", r["name"]), ("Email", r["email"]), ("Odoo employee ID", r["odoo_employee_id"]),
        ("Position", r["position"]), ("Department", r["department"]),
        ("Reporting manager", r["manager"]), ("Work location", r["work_location"]),
        ("Joining date", r["joining_date"]),
    ]
    detail_rows = "".join(f"<tr><th>{e(k)}</th><td>{e(v) or '-'}</td></tr>" for k, v in details)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Onboarding completion report - {e(r['name'])}</title>
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; color:#1b2b34; max-width:900px; margin:28px auto; padding:0 18px; }}
  h1 {{ font-size:22px; margin:0 0 4px; }} h2 {{ font-size:16px; margin:26px 0 8px; color:#0b6b64; }}
  .sub {{ color:#667781; font-size:13px; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }}
  th, td {{ border:1px solid #d6dde1; padding:8px 10px; text-align:left; vertical-align:top; }}
  th {{ background:#f2f6f7; width:200px; }} thead th {{ width:auto; }}
  .badge {{ display:inline-block; padding:4px 12px; border-radius:20px; background:#e5f7ee; color:#087443; font-weight:600; }}
  .badge.warn {{ background:#fff4e0; color:#8a5a00; }} .bad {{ color:#a33333; font-weight:600; }}
  .bar {{ margin-top:18px; }} button {{ padding:9px 16px; border:0; border-radius:8px; background:#0b6b64; color:#fff; font:inherit; cursor:pointer; }}
  @media print {{ .bar {{ display:none; }} body {{ margin:0; }} }}
</style></head><body>
<h1>Onboarding completion report</h1>
<div class="sub">Aarambh - HR Employee Onboarding &middot; Generated {e(r['generated_at'])}</div>
<p><span class="badge{'' if r['overall'] == 'Completed' else ' warn'}">{e(r['overall'])}</span>
   &nbsp; {r['done']} of {r['total']} tasks complete{f", {r['overdue']} overdue" if r['overdue'] else ""}</p>
{live_note}
<h2>Employee</h2><table>{detail_rows}</table>
<h2>Progress by team</h2><table><thead><tr><th>Team</th><th>Tasks done</th></tr></thead><tbody>{team_rows}</tbody></table>
<h2>Onboarding checklist</h2>
<table><thead><tr><th>Team</th><th>Task</th><th>Due</th><th>Status</th></tr></thead><tbody>{task_rows}</tbody></table>
<h2>Notifications to HR and IT</h2><ul>{note_rows}</ul>
<p class="sub">Task status is read from the Odoo Project "Employee Onboarding" at the time of generation.
Personal data in this report is processed under the DPDP-compliant onboarding notice.</p>
<div class="bar"><button onclick="window.print()">Print or save as PDF</button></div>
</body></html>"""
