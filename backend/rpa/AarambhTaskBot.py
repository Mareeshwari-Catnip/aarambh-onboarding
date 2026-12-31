"""Robot Framework keyword library: assign onboarding tasks to a joiner by PROJECT.

Each keyword is one visible step in the bot's report.html. The real work lives in
project_tasks.py so the same logic is used by the Python fallback.
"""
import json
import sys
from pathlib import Path

from robot.api import logger
from robot.api.deco import keyword, library

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except Exception:
    pass

import auth_core as core            # noqa: E402
import project_tasks as pt          # noqa: E402
import workflow_core as wf          # noqa: E402


@library(scope="GLOBAL", auto_keywords=False)
class AarambhTaskBot:

    @keyword("Read Joiner And Project")
    def read_joiner_and_project(self, candidate_id):
        """Returns {id, name, project, status}. Fails when the joiner has no project or is not an employee yet."""
        cid = int(candidate_id)
        project = pt.get_project(cid)
        with core.connect() as conn:
            u = conn.execute("SELECT id, full_name, onboarding_status FROM users WHERE id = ? AND role = 'candidate'", (cid,)).fetchone()
        if not u:
            raise AssertionError("Candidate not found.")
        if not project:
            raise AssertionError("No project is set for this joiner.")
        if u["onboarding_status"] not in wf.ACTIVE_STATUSES:
            raise AssertionError("The Odoo employee profile is not created yet.")
        logger.info(f"Joiner {u['full_name']} is on project {project}")
        return {"id": cid, "name": u["full_name"], "project": project}

    @keyword("Fetch Task Templates From Odoo")
    def fetch_task_templates_from_odoo(self):
        templates = pt.fetch_templates()
        logger.info(f"{len(templates)} template task(s) found in Odoo; projects: {', '.join(pt.project_names(templates)) or 'none'}")
        return templates

    @keyword("Select Tasks For Project")
    def select_tasks_for_project(self, templates, project):
        """Returns {mandatory, project, ids}: Mandatory tasks plus tasks tagged with the project."""
        sel = pt.select_for(templates, project)
        logger.info(f"Mandatory: {[t['title'] for t in sel['mandatory']]}")
        logger.info(f"For {project}: {[t['title'] for t in sel['project']]}")
        return sel

    @keyword("Assign Tasks To Joiner")
    def assign_tasks_to_joiner(self, joiner, selection, hr_id, due_date=""):
        """Creates the tasks the joiner does not have yet. Returns {assigned, already}."""
        cid = int(joiner["id"])
        chosen = selection["mandatory"] + selection["project"]
        have = pt.already_have(cid)
        already = sum(1 for t in chosen if t["id"] in have)
        created = pt.create_tasks(cid, int(hr_id), chosen, due_date or pt.default_due())
        logger.info(f"{len(created)} task(s) created, {already} already existed")
        return {"assigned": len(created), "already": already}

    @keyword("Store Task Result In Spreadsheet")
    def store_task_result_in_spreadsheet(self, joiner, selection, outcome, started_by, status="", message=""):
        n_m, n_p = len(selection["mandatory"]), len(selection["project"])
        if not status:
            status = "assigned" if outcome["assigned"] else ("nothing_new" if (n_m + n_p) else "no_templates")
        if not message:
            message = (f"{outcome['assigned']} task(s) given: {n_m} mandatory + {n_p} for {joiner['project']}." if outcome["assigned"]
                       else "All matching tasks were already assigned." if (n_m + n_p)
                       else f"No Mandatory tasks and no tasks tagged '{joiner['project']}' were found in Odoo.")
        run_id = pt.log_run(int(joiner["id"]), joiner["project"], n_m, n_p, outcome["already"], outcome["assigned"], status, message, started_by)
        return {"status": status, "message": message, "run_id": run_id, "project": joiner["project"],
                "assigned": outcome["assigned"], "already": outcome["already"], "mandatory": n_m, "project_tasks": n_p}

    @keyword("Write Task Result File")
    def write_task_result_file(self, path, result):
        Path(path).write_text(json.dumps(dict(result, ok=True), indent=2), encoding="utf-8")

    @keyword("Save Task Failure")
    def save_task_failure(self, path, candidate_id, test_status, message, started_by="HR"):
        """Test teardown: when a step failed, write the reason and log it."""
        if test_status == "PASS" or Path(path).exists():
            return
        cid = int(candidate_id) if str(candidate_id).isdigit() else None
        project = pt.get_project(cid) if cid else ""
        pt.log_run(cid, project, 0, 0, 0, 0, "failed", str(message), started_by)
        Path(path).write_text(json.dumps({"ok": False, "status": "failed", "reason": str(message)}), encoding="utf-8")
