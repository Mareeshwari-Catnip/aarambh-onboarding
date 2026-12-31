"""Odoo side of onboarding: the Employee Onboarding project and its checklist tasks.

Needs the Odoo Project app. Tasks are assigned to Odoo users named in .env:
  ONBOARDING_HR_LOGINS=hr1@company.com,hr2@company.com   (Odoo user logins)
  ONBOARDING_IT_LOGINS=it1@company.com
The manager task goes to the reporting manager's Odoo user, when that employee has one.
A task whose assignee cannot be found is still created, tagged with its team.
"""

import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from odoo_client import odoo_request

logger = logging.getLogger("aarambh.onboarding")

PROJECT_NAME = os.getenv("ONBOARDING_PROJECT_NAME", "Employee Onboarding")

TEAM_LABELS = {"HR": "HR", "IT": "IT", "MANAGER": "Reporting Manager"}

# (key, team, title, days relative to joining date, what to do)
CHECKLIST = [
    ("hr_docs", "HR", "Verify original documents", -2,
     "Check the original documents against the copies uploaded and the validation report."),
    ("hr_master", "HR", "Complete employee master data and payroll setup", -1,
     "Complete bank, tax and statutory details and add the employee to payroll."),
    ("hr_induction", "HR", "Conduct HR induction and policy briefing", 0,
     "Cover HR policies, leave, attendance, and the data privacy (DPDP) notice."),
    ("it_email", "IT", "Create company email ID", -3,
     "Create the company mailbox and share the credentials securely."),
    ("it_laptop", "IT", "Provision laptop and accessories", -2,
     "Prepare the laptop, charger and accessories; record the asset tag."),
    ("it_access", "IT", "Grant system and application access", -1,
     "Give access to the required systems, tools and shared drives for the role."),
    ("mgr_plan", "MANAGER", "Plan first-week work and assign an onboarding buddy", -1,
     "Prepare the first-week plan and name a buddy for the new joiner."),
]


CHECKLIST_FILE = Path(__file__).with_name("onboarding_checklist.json")
VALID_TEAMS = ("HR", "IT", "MANAGER")


def _clean_entries(entries, source: str) -> list:
    """Turn JSON entries into (key, team, title, days, text) tuples. Bad entries are skipped."""
    cleaned = []
    for entry in entries or []:
        try:
            key = str(entry["key"]).strip()
            team = str(entry["team"]).strip().upper()
            title = str(entry["title"]).strip()
            days = int(entry.get("days", 0))
            text = str(entry.get("text", "")).strip()
            if not re.fullmatch(r"[a-z0-9_]{2,40}", key) or team not in VALID_TEAMS or not title or len(title) > 120:
                raise ValueError("invalid key, team or title")
            cleaned.append((key, team, title, days, text))
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Skipped a checklist entry in %s: %s", source, exc)
    return cleaned


def _match(table: dict, name) -> list:
    wanted = str(name or "").strip().lower()
    for label, entries in (table or {}).items():
        if str(label).strip().lower() == wanted:
            return entries
    return []


def checklist_for(department_name, job_name) -> list:
    """The tasks for one new joiner: the common list, then extras for their department, then for their job.
    Read from onboarding_checklist.json each time, so edits apply without a restart.
    A missing or broken file falls back to the built-in common list."""
    try:
        config = json.loads(CHECKLIST_FILE.read_text(encoding="utf-8"))
        common = _clean_entries(config.get("common"), "common") or list(CHECKLIST)
        extras = (_clean_entries(_match(config.get("by_department"), department_name), "by_department")
                  + _clean_entries(_match(config.get("by_job"), job_name), "by_job"))
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning("Checklist file not usable (%s). Using the built-in common list.", exc)
        common, extras = list(CHECKLIST), []

    seen, result = set(), []
    for item in common + extras:
        if item[0] not in seen:          # a repeated key is ignored
            seen.add(item[0])
            result.append(item)
    return result


def _first_id(result):
    if isinstance(result, list):
        result = result[0] if result else None
    if not isinstance(result, int) or result <= 0:
        raise RuntimeError(f"Unexpected Odoo response: {result}")
    return result


def check_project_app() -> None:
    try:
        rows = odoo_request(
            "ir.model", "search_read",
            {"domain": [["model", "in", ["project.project", "project.task"]]],
             "fields": ["model"], "limit": 5},
        )
    except requests.HTTPError:
        return  # cannot inspect models with this key; let the real calls report errors
    found = {r["model"] for r in rows}
    if {"project.project", "project.task"} - found:
        raise ValueError("The Odoo Project app is not installed. Install it in Odoo (Apps > Project), then retry.")


def ensure_project() -> int:
    check_project_app()
    rows = odoo_request(
        "project.project", "search_read",
        {"domain": [["name", "=", PROJECT_NAME]], "fields": ["id"], "limit": 1},
    )
    if rows:
        return rows[0]["id"]
    return _first_id(odoo_request("project.project", "create", {"vals_list": [{"name": PROJECT_NAME}]}))


def ensure_tags(names: list) -> dict:
    rows = odoo_request(
        "project.tags", "search_read",
        {"domain": [["name", "in", names]], "fields": ["id", "name"], "limit": 50},
    )
    tags = {r["name"]: r["id"] for r in rows}
    for name in names:
        if name not in tags:
            tags[name] = _first_id(odoo_request("project.tags", "create", {"vals_list": [{"name": name}]}))
    return tags


def resolve_logins(env_name: str):
    """Odoo user ids for the logins in an env variable. Returns (ids, missing_logins)."""
    logins = [x.strip() for x in os.getenv(env_name, "").split(",") if x.strip()]
    if not logins:
        return [], []
    rows = odoo_request(
        "res.users", "search_read",
        {"domain": [["login", "in", logins]], "fields": ["id", "login"], "limit": 50},
    )
    found = {r["login"]: r["id"] for r in rows}
    return list(found.values()), [x for x in logins if x not in found]


def manager_user_id(manager_employee_id):
    if not manager_employee_id:
        return None
    rows = odoo_request(
        "hr.employee", "search_read",
        {"domain": [["id", "=", manager_employee_id]], "fields": ["user_id"], "limit": 1},
    )
    user = rows[0].get("user_id") if rows else None
    return user[0] if user else None


def due_date(joining_date: str, offset_days: int) -> str:
    joining = date.fromisoformat(joining_date)
    return max(joining + timedelta(days=offset_days), date.today()).isoformat()


def create_task(project_id: int, title: str, html: str, due: str, user_ids: list, tag_ids: list) -> int:
    vals = {
        "name": title,
        "project_id": project_id,
        "description": html,
        "date_deadline": f"{due} 12:00:00",
        "tag_ids": [[6, 0, tag_ids]],
    }
    if user_ids:
        vals["user_ids"] = [[6, 0, user_ids]]
    return _first_id(odoo_request("project.task", "create", {"vals_list": [vals]}))


def task_states(task_ids: list) -> dict:
    """odoo task id -> 'done' | 'cancelled' | 'pending'."""
    if not task_ids:
        return {}
    rows = odoo_request(
        "project.task", "search_read",
        {"domain": [["id", "in", task_ids]], "fields": ["id", "state"], "limit": len(task_ids)},
    )
    mapping = {"1_done": "done", "1_canceled": "cancelled"}
    return {r["id"]: mapping.get(r.get("state"), "pending") for r in rows}

# ---------------------------------------------------------------------------
# Standard tasks for every new joiner. They live in their own Odoo project, so
# HR admins can add, edit or archive them in Odoo (Project app) without touching code.
#   Tag "Mandatory"      -> every joiner must be given this task before onboarding can complete
#   Tag "File required"  -> the joiner has to upload a file (PDF, JPG, PNG) to submit it
# ---------------------------------------------------------------------------
TEMPLATE_PROJECT_NAME = os.getenv("JOINEE_TEMPLATE_PROJECT", "New Joiner Task Templates")
TAG_MANDATORY = "Mandatory"
TAG_FILE = "File required"

_SEED = [
    ("Upload a passport-size photo", "A recent photo with a plain background, for your ID card.", True, True),
    ("Sign and upload your offer letter", "Print the offer letter, sign it and upload a clear scan.", True, True),
    ("Read and accept the company policies", "Read the HR, IT security and code-of-conduct policies. Add a note confirming you accept them.", True, False),
    ("Complete the company induction", "Attend or complete the induction session and note the date you completed it.", True, False),
    ("Confirm laptop and email access", "Once IT hands over your laptop and email ID, log in and confirm here that everything works.", False, False),
]


def _plain(html) -> str:
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", html or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"&nbsp;", " ", text)).strip()


def ensure_template_project() -> int:
    """Find the template project; create it with five starter templates the first time."""
    check_project_app()
    rows = odoo_request("project.project", "search_read",
                        {"domain": [["name", "=", TEMPLATE_PROJECT_NAME]], "fields": ["id"], "limit": 1})
    if rows:
        return rows[0]["id"]
    pid = _first_id(odoo_request("project.project", "create", {"vals_list": [{"name": TEMPLATE_PROJECT_NAME}]}))
    tags = ensure_tags([TAG_MANDATORY, TAG_FILE])
    for title, text, mandatory, file_req in _SEED:
        tag_ids = ([tags[TAG_MANDATORY]] if mandatory else []) + ([tags[TAG_FILE]] if file_req else [])
        odoo_request("project.task", "create", {"vals_list": [{
            "name": title, "project_id": pid, "description": f"<p>{text}</p>", "tag_ids": [[6, 0, tag_ids]]}]})
    return pid


def list_joinee_templates() -> list:
    """[{id, title, description, mandatory, requires_file}] from the Odoo template project."""
    pid = ensure_template_project()
    tasks = odoo_request("project.task", "search_read", {
        "domain": [["project_id", "=", pid]], "fields": ["id", "name", "description", "tag_ids"],
        "order": "id asc", "limit": 200})
    tag_ids = sorted({t for task in tasks for t in (task.get("tag_ids") or [])})
    names = {}
    if tag_ids:
        for r in odoo_request("project.tags", "search_read", {"domain": [["id", "in", tag_ids]], "fields": ["id", "name"], "limit": 200}):
            names[r["id"]] = (r["name"] or "").strip().lower()
    out = []
    for task in tasks:
        tags = {names.get(i, "") for i in (task.get("tag_ids") or [])}
        out.append({"id": task["id"], "title": (task["name"] or "").strip(), "description": _plain(task.get("description")),
                    "mandatory": TAG_MANDATORY.lower() in tags, "requires_file": TAG_FILE.lower() in tags})
    return out
# ---------------------------------------------------------------------------
# Standard tasks for every new joiner (kept in an Odoo project)
#   Tag "Mandatory"      -> must be assigned before onboarding can complete
#   Tag "File required"  -> the joiner uploads a file to submit it
# ---------------------------------------------------------------------------
TEMPLATE_PROJECT_NAME = os.getenv("JOINEE_TEMPLATE_PROJECT", "New Joiner Task Templates")
TAG_MANDATORY = "Mandatory"
TAG_FILE = "File required"

_SEED = [
    ("Upload a passport-size photo", "A recent photo with a plain background, for your ID card.", True, True),
    ("Sign and upload your offer letter", "Print the offer letter, sign it and upload a clear scan.", True, True),
    ("Read and accept the company policies", "Read the HR, IT security and code-of-conduct policies. Add a note confirming you accept them.", True, False),
    ("Complete the company induction", "Attend or complete the induction session and note the date you completed it.", True, False),
    ("Confirm laptop and email access", "Once IT hands over your laptop and email ID, log in and confirm here that everything works.", False, False),
]


def _plain(html) -> str:
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", html or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"&nbsp;", " ", text)).strip()


def ensure_template_project() -> int:
    """Find the template project; create it with five starter templates the first time."""
    check_project_app()
    rows = odoo_request("project.project", "search_read",
                        {"domain": [["name", "=", TEMPLATE_PROJECT_NAME]], "fields": ["id"], "limit": 1})
    if rows:
        return rows[0]["id"]
    pid = _first_id(odoo_request("project.project", "create", {"vals_list": [{"name": TEMPLATE_PROJECT_NAME}]}))
    tags = ensure_tags([TAG_MANDATORY, TAG_FILE])
    for title, text, mandatory, file_req in _SEED:
        tag_ids = ([tags[TAG_MANDATORY]] if mandatory else []) + ([tags[TAG_FILE]] if file_req else [])
        odoo_request("project.task", "create", {"vals_list": [{
            "name": title, "project_id": pid, "description": f"<p>{text}</p>", "tag_ids": [[6, 0, tag_ids]]}]})
    return pid


def list_joinee_templates() -> list:
    """[{id, title, description, mandatory, requires_file}] from the Odoo template project."""
    pid = ensure_template_project()
    tasks = odoo_request("project.task", "search_read", {
        "domain": [["project_id", "=", pid]], "fields": ["id", "name", "description", "tag_ids"],
        "order": "id asc", "limit": 200})
    tag_ids = sorted({t for task in tasks for t in (task.get("tag_ids") or [])})
    names = {}
    if tag_ids:
        for r in odoo_request("project.tags", "search_read", {"domain": [["id", "in", tag_ids]], "fields": ["id", "name"], "limit": 200}):
            names[r["id"]] = (r["name"] or "").strip().lower()
    out = []
    for task in tasks:
        tags = {names.get(i, "") for i in (task.get("tag_ids") or [])}
        out.append({"id": task["id"], "title": (task["name"] or "").strip(), "description": _plain(task.get("description")),
                    "mandatory": TAG_MANDATORY.lower() in tags, "requires_file": TAG_FILE.lower() in tags})
    return out
