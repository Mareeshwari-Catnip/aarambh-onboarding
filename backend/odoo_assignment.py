"""Odoo helpers for job position -> department -> manager, work locations,
and creating the employee with every assignment field in ONE call.

Uses the existing odoo_request() from odoo_client.py (Odoo 19 /json/2 API).
"""

import re
from datetime import date

from odoo_client import odoo_request

# HR may only choose from these cities. Odoo work locations whose name
# contains one of these words are offered (e.g. "Bengaluru Office").
ALLOWED_CITIES = ["Bengaluru", "Chennai", "Mumbai", "Pune"]


# ---------- job positions ----------
def list_job_positions() -> list:
    """Jobs the candidate may choose from: only jobs that have a department."""
    jobs = odoo_request(
        "hr.job",
        "search_read",
        {
            "domain": [["department_id", "!=", False]],
            "fields": ["id", "name", "department_id"],
            "order": "name asc",
            "limit": 200,
        },
    )
    return [
        {
            "id": j["id"],
            "name": j["name"],
            "department_id": j["department_id"][0],
            "department_name": j["department_id"][1],
        }
        for j in jobs
    ]


def resolve_job(job_id: int) -> dict:
    """job -> department -> department manager, all read from Odoo.
    Raises ValueError with a clear message HR/candidate can act on."""
    if not isinstance(job_id, int) or job_id <= 0:
        raise ValueError("Please select a valid job position.")

    jobs = odoo_request(
        "hr.job",
        "search_read",
        {"domain": [["id", "=", job_id]], "fields": ["id", "name", "department_id"], "limit": 1},
    )
    if not jobs:
        raise ValueError("Selected job position does not exist in Odoo.")

    job = jobs[0]
    if not job.get("department_id"):
        raise ValueError(f"Job position '{job['name']}' has no department in Odoo.")

    dept_id, dept_name = job["department_id"]
    depts = odoo_request(
        "hr.department",
        "search_read",
        {"domain": [["id", "=", dept_id]], "fields": ["id", "name", "manager_id"], "limit": 1},
    )
    manager = depts[0].get("manager_id") if depts else None
    if not manager:
        raise ValueError(
            f"Department '{dept_name}' has no manager in Odoo. "
            "Set a Manager on the department before approving."
        )

    return {
        "job_id": job["id"],
        "job_name": job["name"],
        "department_id": dept_id,
        "department_name": dept_name,
        "manager_id": manager[0],
        "manager_name": manager[1],
    }


# ---------- work locations ----------
def list_work_locations() -> list:
    rows = odoo_request(
        "hr.work.location",
        "search_read",
        {"domain": [], "fields": ["id", "name"], "order": "name asc", "limit": 200},
    )
    allowed = []
    for r in rows:
        name = r["name"] or ""
        if any(city.lower() in name.lower() for city in ALLOWED_CITIES):
            allowed.append({"id": r["id"], "name": name})
    return allowed


def resolve_work_location(location_id: int) -> dict:
    for loc in list_work_locations():
        if loc["id"] == location_id:
            return loc
    raise ValueError("Work location must be Bengaluru, Chennai, Mumbai or Pune.")


# ---------- joining date ----------
def validate_joining_date(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Joining date must be in YYYY-MM-DD format.")
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise ValueError("Joining date is not a valid date.")
    if d < date.today():
        raise ValueError("Joining date cannot be in the past.")
    return value


# ---------- create employee (single call) ----------
def create_employee_full(employee_data: dict, assignment: dict) -> int:
    """Create the employee with name, contact, job, department, manager,
    work location and joining date in one Odoo create call."""
    for key in ("name", "work_email", "mobile_phone"):
        if not str(employee_data.get(key) or "").strip():
            raise ValueError(f"Missing mandatory field: {key}")

    needed = ["job_id", "department_id", "manager_id", "work_location_id", "joining_date"]
    missing = [k for k in needed if not assignment.get(k)]
    if missing:
        raise ValueError("HR has not confirmed: " + ", ".join(missing))

    vals = {
        "name": employee_data["name"].strip(),
        "work_email": employee_data["work_email"].strip(),
        "mobile_phone": employee_data["mobile_phone"].strip(),
        "job_id": assignment["job_id"],
        "department_id": assignment["department_id"],
        "parent_id": assignment["manager_id"],
        "work_location_id": assignment["work_location_id"],
        "x_joining_date": assignment["joining_date"],
    }

    result = odoo_request("hr.employee", "create", {"vals_list": [vals]})
    if isinstance(result, list) and len(result) == 1:
        result = result[0]
    if not isinstance(result, int) or result <= 0:
        raise RuntimeError(f"Invalid Odoo employee ID: {result}")
    return result
