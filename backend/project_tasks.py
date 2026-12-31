"""Project-based task assignment.

How it works
- The Odoo project "New Joiner Task Templates" holds every template task.
- Tag a template with a PROJECT NAME (for example  Project-Alpha) to make it belong to that project.
  Any tag other than "Mandatory" and "File required" counts as a project tag.
- Tag "Mandatory" means the task goes to every joiner, whatever the project.
- HR picks the joiner's project (at approval, or on the Onboarding tasks page).
- The bot then gives the joiner: all Mandatory tasks + the tasks tagged with their project.

The steps are separate functions so the Robot Framework bot (rpa/task_assignment.robot) can
run them one by one, and so a plain Python fallback can run them in a row when USE_RPA is off.
"""
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import auth_core as core
import audit_log
import workflow_core as wf

BASE = Path(__file__).resolve().parent
RESULT_SHEET = BASE / "data" / "rpa" / "task_assignment_results.xlsx"
SHEET_HEADERS = ["Run time", "Candidate ID", "Name", "Project", "Mandatory tasks", "Project tasks",
                 "Already had", "Assigned", "Result", "Message", "Started by"]
RUN_COLUMNS = [("id", "Run ID"), ("ts", "Run time"), ("candidate_id", "Candidate ID"), ("candidate_name", "Name"),
               ("project", "Project"), ("mandatory_count", "Mandatory tasks"), ("project_count", "Project tasks"),
               ("already_count", "Already had"), ("assigned_count", "Assigned"), ("status", "Result"),
               ("message", "Message"), ("started_by", "Started by")]


def init() -> None:
    with core.connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS joiner_project (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                project TEXT NOT NULL, set_by INTEGER, set_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS task_bot_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, candidate_id INTEGER,
                candidate_name TEXT, project TEXT, mandatory_count INTEGER DEFAULT 0,
                project_count INTEGER DEFAULT 0, already_count INTEGER DEFAULT 0,
                assigned_count INTEGER DEFAULT 0, status TEXT, message TEXT, started_by TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_runs_cand ON task_bot_runs (candidate_id);
        """)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------- project of a joiner ----------
def get_project(candidate_id: int) -> str:
    init()
    with core.connect() as conn:
        r = conn.execute("SELECT project FROM joiner_project WHERE user_id = ?", (candidate_id,)).fetchone()
    return r["project"] if r else ""


def set_project(candidate_id: int, project: str, hr_id: Optional[int]) -> str:
    init()
    project = " ".join((project or "").split())
    if not 1 <= len(project) <= 80:
        raise core.AuthError("Choose a project.", 400)
    with core.connect() as conn:
        u = conn.execute("SELECT id FROM users WHERE id = ? AND role = 'candidate'", (candidate_id,)).fetchone()
        if not u:
            raise core.AuthError("Candidate not found.", 404)
        conn.execute("""INSERT INTO joiner_project (user_id, project, set_by, set_at) VALUES (?,?,?,?)
                        ON CONFLICT(user_id) DO UPDATE SET project = excluded.project, set_by = excluded.set_by,
                        set_at = excluded.set_at""", (candidate_id, project, hr_id, _now()))
    return project


# ---------- templates from Odoo ----------
def fetch_templates() -> list:
    """[{id, title, description, requires_file, mandatory, projects:[...]}] from the Odoo template project."""
    import odoo_onboarding as ob
    pid = ob.ensure_template_project()
    tasks = ob.odoo_request("project.task", "search_read", {
        "domain": [["project_id", "=", pid]], "fields": ["id", "name", "description", "tag_ids"],
        "order": "id asc", "limit": 500})
    ids = sorted({t for task in tasks for t in (task.get("tag_ids") or [])})
    names = {}
    if ids:
        for r in ob.odoo_request("project.tags", "search_read", {"domain": [["id", "in", ids]], "fields": ["id", "name"], "limit": 500}):
            names[r["id"]] = (r["name"] or "").strip()
    special = {ob.TAG_MANDATORY.lower(), ob.TAG_FILE.lower()}
    out = []
    for task in tasks:
        tags = [names.get(i, "") for i in (task.get("tag_ids") or []) if names.get(i)]
        low = {t.lower() for t in tags}
        out.append({"id": task["id"], "title": (task["name"] or "").strip(), "description": ob._plain(task.get("description")),
                    "mandatory": ob.TAG_MANDATORY.lower() in low, "requires_file": ob.TAG_FILE.lower() in low,
                    "projects": [t for t in tags if t.lower() not in special]})
    return out


def project_names(templates: Optional[list] = None) -> list:
    templates = fetch_templates() if templates is None else templates
    seen = {}
    for t in templates:
        for p in t["projects"]:
            seen.setdefault(p.lower(), p)
    return sorted(seen.values(), key=str.lower)


def select_for(templates: list, project: str) -> dict:
    """Split templates into: mandatory, for this project, and not for this joiner."""
    want = (project or "").strip().lower()
    mand = [t for t in templates if t["mandatory"]]
    proj = [t for t in templates if not t["mandatory"] and want and want in {p.lower() for p in t["projects"]}]
    return {"mandatory": mand, "project": proj}


# ---------- giving the tasks ----------
def already_have(candidate_id: int) -> set:
    return {t["odoo_template_id"] for t in wf._rows(candidate_id) if t["odoo_template_id"] is not None}


def default_due() -> Optional[str]:
    days = int(os.environ.get("AUTO_TASK_DUE_DAYS", "0") or 0)
    return (datetime.now().date() + timedelta(days=days)).isoformat() if days > 0 else None


def create_tasks(candidate_id: int, hr_id: int, chosen: list, due: Optional[str]) -> list:
    have = already_have(candidate_id)
    fresh = [t for t in chosen if t["id"] not in have]
    if not fresh:
        return []
    created = wf.add_tasks(candidate_id, hr_id, [{
        "title": t["title"], "description": t["description"], "due_date": due, "requires_file": t["requires_file"],
        "odoo_template_id": t["id"], "mandatory": t["mandatory"]} for t in fresh])
    try:
        import it_team  # IT only watches: tell them tasks were assigned
        it_team.notify_assigned(candidate_id, [t["title"] for t in fresh])
    except Exception as exc:  # noqa: BLE001
        print(f"IT notice skipped: {exc}")
    return created


def log_run(candidate_id: int, project: str, mand: int, proj: int, already: int, assigned: int,
            status: str, message: str, started_by: str) -> int:
    """Save the bot's result in SQLite (for filters/export) and append a row to the results spreadsheet."""
    init()
    name = wf.candidate_name(candidate_id) if candidate_id else ""
    with core.connect() as conn:
        cur = conn.execute("""INSERT INTO task_bot_runs (ts, candidate_id, candidate_name, project, mandatory_count,
            project_count, already_count, assigned_count, status, message, started_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                           (_now(), candidate_id, name, project, mand, proj, already, assigned, status, message[:300], started_by))
        run_id = cur.lastrowid
    try:
        from openpyxl import Workbook, load_workbook
        RESULT_SHEET.parent.mkdir(parents=True, exist_ok=True)
        if RESULT_SHEET.exists():
            wb = load_workbook(RESULT_SHEET); ws = wb.active
        else:
            wb = Workbook(); ws = wb.active; ws.title = "Task assignment"; ws.append(SHEET_HEADERS)
        ws.append([_now(), candidate_id, name, project, mand, proj, already, assigned, status, message[:300], started_by])
        wb.save(RESULT_SHEET)
    except Exception as exc:  # noqa: BLE001
        print(f"Could not update {RESULT_SHEET.name}: {type(exc).__name__}: {exc}")
    audit_log.record("Task bot " + ("assigned tasks" if status == "assigned" else status), actor_name="Task bot", actor_role="bot",
                     category="RPA", candidate_id=candidate_id,
                     status="failed" if status == "failed" else "success",
                     details=f"project={project or '-'}; assigned={assigned}; {message}"[:300])
    return run_id


def assign_by_project(candidate_id: int, hr_id: int, due: Optional[str] = None, started_by: str = "HR") -> dict:
    """Plain-Python version of the bot (used when USE_RPA is off, and by the Robot library)."""
    project = get_project(candidate_id)
    if not project:
        raise core.AuthError("Set the joiner's project first.", 409)
    wf._require_active(candidate_id)
    templates = fetch_templates()
    sel = select_for(templates, project)
    chosen = sel["mandatory"] + sel["project"]
    have = already_have(candidate_id)
    already = sum(1 for t in chosen if t["id"] in have)
    created = create_tasks(candidate_id, hr_id, chosen, due if due is not None else default_due())
    if created:
        status, msg = "assigned", f"{len(created)} task(s) given: {len(sel['mandatory'])} mandatory + {len(sel['project'])} for {project}."
    elif chosen:
        status, msg = "nothing_new", "All matching tasks were already assigned."
    else:
        status, msg = "no_templates", f"No Mandatory tasks and no tasks tagged '{project}' were found in Odoo."
    run_id = log_run(candidate_id, project, len(sel["mandatory"]), len(sel["project"]), already, len(created), status, msg, started_by)
    return {"status": status, "message": msg, "project": project, "assigned": len(created), "already": already,
            "mandatory": len(sel["mandatory"]), "project_tasks": len(sel["project"]), "run_id": run_id, "bot": "Python"}


def run(candidate_id: int, hr_id: int, due: Optional[str] = None, started_by: str = "HR") -> dict:
    """Use the Robot Framework bot when USE_RPA=on, otherwise the Python version."""
    import rpa_runner
    if rpa_runner.enabled():
        res = rpa_runner.run_task_assignment_bot(candidate_id, hr_id, due or "", started_by)
        if res.get("ok"):
            return res
        if res.get("status") == "failed":  # the bot ran and gave a reason (already logged by the bot)
            raise core.AuthError(res.get("reason") or "The task bot failed.", 409)
        # the bot could not run at all (not installed, timed out): log it and use the Python version
        audit_log.record("Task bot could not run", actor_name="Task bot", actor_role="bot", category="RPA",
                         candidate_id=candidate_id, status="failed", details=str(res.get("reason", ""))[:250])
    return assign_by_project(candidate_id, hr_id, due, started_by)


def _gate(candidate_id: int) -> Optional[dict]:
    """Same rule as the automatic mandatory assignment: every document verified, nothing changed since."""
    try:
        import document_validation as dv
        import excel_store as excel
        run_ = dv.get_latest_validation(candidate_id)
        if not run_:
            return {"status": "skipped", "reason": "Documents have not been validated yet."}
        summ = run_.get("summary") or {}
        if run_.get("overall_status") != "matched" or summ.get("mismatched") or summ.get("missing"):
            return {"status": "skipped", "reason": "Documents are not fully verified, so HR assigns the tasks."}
        saved = excel.get_candidate_profile(candidate_id) or {}
        if dv.profile_fingerprint(saved.get("profile") or {}) != run_.get("profile_fingerprint"):
            return {"status": "skipped", "reason": "Profile changed after the check. Validate again."}
    except Exception as exc:  # noqa: BLE001
        return {"status": "skipped", "reason": f"Could not check the documents: {exc}"}
    return None


def auto_assign(candidate_id: int) -> dict:
    """After the Odoo employee is created. With a project set: project bot. Without: mandatory only."""
    if not get_project(candidate_id):
        return wf.auto_assign_mandatory(candidate_id)
    if os.environ.get("AUTO_ASSIGN_TASKS", "on").strip().lower() in ("off", "0", "false", "no"):
        return {"status": "disabled"}
    gate = _gate(candidate_id)
    if gate:
        return gate
    with core.connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE role = 'hr' ORDER BY id LIMIT 1").fetchone()
    try:
        res = run(candidate_id, row["id"] if row else 0, None, "Automatic")
    except core.AuthError as exc:
        return {"status": "skipped", "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001
        print(f"Project auto-assign failed for candidate_id={candidate_id}: {type(exc).__name__}: {exc}")
        return {"status": "failed"}
    if res.get("status") == "assigned":
        return {"status": "assigned", "count": res["assigned"], "project": res.get("project")}
    return {"status": "skipped", "reason": res.get("message") or "Nothing to assign."}