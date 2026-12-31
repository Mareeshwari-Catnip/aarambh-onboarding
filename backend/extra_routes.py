"""New HR endpoints: project assignment, audit log, filtered views and exports.

main.py adds them with two lines (see the change guide):
    import extra_routes
    app.include_router(extra_routes.build(hr_only, _candidate_exists))
"""
import asyncio
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import audit_log
import auth_core as core
import export_utils
import project_tasks as pt

NO_STORE = {"Cache-Control": "no-store"}


class ProjectIn(BaseModel):
    project: str


class ByProjectIn(BaseModel):
    due_date: Optional[str] = None


# ---- the data sets that can be viewed with filters and exported ----
CAND_COLS = [("id", "Candidate ID"), ("full_name", "Name"), ("email", "Email"), ("mobile", "Mobile"),
             ("status", "Status"), ("position", "Position"), ("project", "Project"),
             ("odoo_employee_id", "Odoo employee ID"), ("tasks_total", "Tasks assigned"),
             ("tasks_approved", "Tasks approved"), ("created_at", "Registered on")]
TASK_COLS = [("id", "Task ID"), ("candidate_id", "Candidate ID"), ("candidate_name", "Candidate"), ("project", "Project"),
             ("title", "Task"), ("mandatory", "Mandatory"), ("from_odoo", "From Odoo template"), ("requires_file", "File required"),
             ("status", "Status"), ("due_date", "Due date"), ("created_at", "Assigned on"),
             ("submitted_at", "Submitted on"), ("reviewed_at", "Reviewed on")]


def _like(row: dict, q: str, keys) -> bool:
    q = q.lower()
    return any(q in str(row.get(k) or "").lower() for k in keys)


def _day(value) -> str:
    return str(value or "")[:10]


def _in_range(value, f: dict) -> bool:
    d = _day(value)
    return (not f.get("date_from") or d >= f["date_from"]) and (not f.get("date_to") or d <= f["date_to"])


def candidates_rows(f: dict) -> list:
    pt.init()
    with core.connect() as conn:
        rows = [dict(r) for r in conn.execute("""
            SELECT u.id, u.full_name, u.email, u.mobile, u.onboarding_status AS status, u.odoo_employee_id,
                   u.created_at, a.job_name AS position, jp.project AS project,
                   (SELECT COUNT(*) FROM joinee_tasks t WHERE t.candidate_id = u.id) AS tasks_total,
                   (SELECT COUNT(*) FROM joinee_tasks t WHERE t.candidate_id = u.id AND t.status = 'approved') AS tasks_approved
            FROM users u
            LEFT JOIN onboarding_assignment a ON a.candidate_id = u.id
            LEFT JOIN joiner_project jp ON jp.user_id = u.id
            WHERE u.role = 'candidate' ORDER BY u.id DESC""")]
    out = []
    for r in rows:
        if f.get("status") and r["status"] != f["status"]:
            continue
        if f.get("project") and (r["project"] or "").lower() != f["project"].lower():
            continue
        if not _in_range(r["created_at"], f):
            continue
        if f.get("q") and not _like(r, f["q"], ("full_name", "email", "mobile", "position", "project")):
            continue
        out.append(r)
    return out


def tasks_rows(f: dict) -> list:
    pt.init()
    with core.connect() as conn:
        rows = [dict(r) for r in conn.execute("""
            SELECT t.id, t.candidate_id, u.full_name AS candidate_name, jp.project AS project, t.title, t.mandatory,
                   t.odoo_template_id IS NOT NULL AS from_odoo, t.requires_file, t.status, t.due_date,
                   t.created_at, t.submitted_at, t.reviewed_at
            FROM joinee_tasks t JOIN users u ON u.id = t.candidate_id
            LEFT JOIN joiner_project jp ON jp.user_id = t.candidate_id ORDER BY t.id DESC""")]
    out = []
    for r in rows:
        if f.get("status") and r["status"] != f["status"]:
            continue
        if f.get("candidate_id") and str(r["candidate_id"]) != str(f["candidate_id"]):
            continue
        if f.get("project") and (r["project"] or "").lower() != f["project"].lower():
            continue
        if f.get("mandatory") in ("yes", "no") and bool(r["mandatory"]) != (f["mandatory"] == "yes"):
            continue
        if not _in_range(r["created_at"], f):
            continue
        if f.get("q") and not _like(r, f["q"], ("title", "candidate_name", "project")):
            continue
        r["mandatory"], r["from_odoo"], r["requires_file"] = bool(r["mandatory"]), bool(r["from_odoo"]), bool(r["requires_file"])
        out.append(r)
    return out


def runs_rows(f: dict) -> list:
    pt.init()
    with core.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM task_bot_runs ORDER BY id DESC")]
    out = []
    for r in rows:
        if f.get("status") and r["status"] != f["status"]:
            continue
        if f.get("candidate_id") and str(r["candidate_id"]) != str(f["candidate_id"]):
            continue
        if f.get("project") and (r["project"] or "").lower() != f["project"].lower():
            continue
        if not _in_range(r["ts"], f):
            continue
        if f.get("q") and not _like(r, f["q"], ("candidate_name", "project", "message", "started_by")):
            continue
        out.append(r)
    return out


FILTER_KEYS = ("q", "status", "project", "candidate_id", "mandatory", "date_from", "date_to",
               "actor", "role", "action", "category")


def _filters(request: Request) -> dict:
    return {k: (request.query_params.get(k) or "").strip() for k in FILTER_KEYS if (request.query_params.get(k) or "").strip()}


def build(hr_only, candidate_exists) -> APIRouter:
    r = APIRouter()
    audit_log.init()
    pt.init()
    try:
        import assignment_core
        assignment_core.init_db()
    except Exception as exc:  # noqa: BLE001
        print(f"assignment table check failed: {exc}")

    @r.get("/api/hr/projects")
    async def projects(request: Request):
        hr_only(request)
        used = set()
        with core.connect() as conn:
            used = {x["project"] for x in conn.execute("SELECT DISTINCT project FROM joiner_project")}
        try:
            names = await asyncio.to_thread(pt.project_names)
            err = ""
        except Exception as exc:  # noqa: BLE001
            names, err = [], "Could not read the project tags from Odoo."
            print(f"Project list failed: {type(exc).__name__}: {exc}")
        lower = {n.lower() for n in names}
        names += sorted(u for u in used if u.lower() not in lower)
        return JSONResponse({"projects": names, "error": err}, headers=NO_STORE)

    @r.get("/api/hr/candidates/{candidate_id}/project")
    def get_project(candidate_id: int, request: Request):
        hr_only(request)
        return JSONResponse({"project": pt.get_project(candidate_id)}, headers=NO_STORE)

    @r.put("/api/hr/candidates/{candidate_id}/project")
    def put_project(candidate_id: int, data: ProjectIn, request: Request):
        hr = hr_only(request)
        if not candidate_exists(candidate_id):
            return JSONResponse({"detail": "Candidate not found."}, status_code=404)
        return {"project": pt.set_project(candidate_id, data.project, hr["id"])}

    @r.post("/api/hr/candidates/{candidate_id}/tasks/by-project", status_code=201)
    async def by_project(candidate_id: int, data: ByProjectIn, request: Request):
        hr = hr_only(request)
        if not candidate_exists(candidate_id):
            return JSONResponse({"detail": "Candidate not found."}, status_code=404)
        res = await asyncio.to_thread(pt.run, candidate_id, hr["id"], data.due_date, hr["full_name"])
        return res

    @r.post("/api/hr/candidates/{candidate_id}/completion-report")
    async def resend_completion(candidate_id: int, request: Request):
        hr_only(request)
        with core.connect() as conn:
            row = conn.execute("SELECT onboarding_status FROM users WHERE id = ? AND role = 'candidate'", (candidate_id,)).fetchone()
        if not row:
            return JSONResponse({"detail": "Candidate not found."}, status_code=404)
        if row["onboarding_status"] != "completed":
            return JSONResponse({"detail": "Onboarding is not complete yet."}, status_code=409)
        import completion_report
        res = await asyncio.to_thread(completion_report.send_report, candidate_id)
        return res

    @r.get("/api/hr/data/{kind}")
    async def data(kind: str, request: Request):
        """JSON for the on-screen table, or a CSV/Excel download of the SAME filtered rows (?format=csv|xlsx)."""
        hr = hr_only(request)
        f = _filters(request)
        fmt = (request.query_params.get("format") or "json").lower()
        if kind == "audit":
            res = audit_log.query(f, int(request.query_params.get("page") or 1), int(request.query_params.get("page_size") or 25),
                                  everything=fmt != "json")
            rows, cols, base = res["rows"], audit_log.COLUMNS, "aarambh-audit-log"
        elif kind == "candidates":
            rows, cols, base, res = candidates_rows(f), CAND_COLS, "aarambh-candidates", None
        elif kind == "tasks":
            rows, cols, base, res = tasks_rows(f), TASK_COLS, "aarambh-tasks", None
        elif kind == "bot-runs":
            rows, cols, base, res = runs_rows(f), pt.RUN_COLUMNS, "aarambh-task-bot-runs", None
        else:
            return JSONResponse({"detail": "Unknown data set."}, status_code=404)
        if fmt in ("csv", "xlsx", "excel"):
            audit_log.record(f"Exported {kind} as {'Excel' if fmt != 'csv' else 'CSV'}", actor=hr, category="Export",
                             details=f"{len(rows)} row(s); filters: " + (", ".join(f"{k}={v}" for k, v in f.items()) or "none"),
                             ip=request.client.host if request.client else "")
            return export_utils.respond(rows, cols, fmt, base, kind.title())
        if kind == "audit":
            return JSONResponse({**res, "columns": cols}, headers=NO_STORE)
        return JSONResponse({"total": len(rows), "rows": rows[:500], "columns": [list(c) for c in cols], "capped": len(rows) > 500},
                            headers=NO_STORE)

    return r