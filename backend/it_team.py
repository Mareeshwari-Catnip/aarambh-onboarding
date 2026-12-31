"""IT team: its own login and its own READ-ONLY page to track onboarding progress.

HR approves candidates and reviews tasks. The IT team only watches:
  - every joiner with status, project, and how many tasks are assigned / submitted / approved,
  - the task list of one joiner (title, status, due date; no files, no notes, no personal documents),
  - CSV / Excel export of the same filtered list,
  - a bell notice when tasks are assigned to a joiner and when a joiner's onboarding completes
    (the completion report is also emailed to IT, see completion_report.py).
The IT login cannot approve, reject, assign, delete, or open candidate profiles, documents or the audit log.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import audit_log
import auth_core as core
import export_utils
import workflow_core as wf

NO_STORE = {"Cache-Control": "no-store"}
COLUMNS = [("id", "Candidate ID"), ("candidate_name", "Joiner"), ("project", "Project"), ("position", "Position"),
           ("status", "Onboarding status"), ("tasks_total", "Tasks assigned"), ("tasks_approved", "Approved"),
           ("tasks_submitted", "Waiting for HR review"), ("tasks_open", "Not yet submitted"), ("percent", "Progress %"),
           ("last_update", "Last task update"), ("registered", "Registered on")]
STATUSES = ["registration_pending", "document_pending", "hr_review_pending", "approved", "rejected",
            "employee_created", "onboarding_in_progress", "completed"]


def notify_assigned(candidate_id: int, titles: list) -> None:
    """Tell every IT user that tasks were assigned to a joiner. Never raises."""
    try:
        if not titles:
            return
        with core.connect() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE role = 'it'")]
        body = "; ".join(titles)[:300]
        for uid in ids:
            wf.notify(uid, "it_progress", f"{len(titles)} task(s) assigned to {wf.candidate_name(candidate_id)}", body, "/it.html", email=False)
    except Exception as exc:  # noqa: BLE001
        print(f"IT notification failed: {type(exc).__name__}: {exc}")


def progress_rows(f: dict) -> list:
    with core.connect() as conn:
        has_proj = conn.execute("SELECT name FROM sqlite_master WHERE name='joiner_project'").fetchone()
        has_asg = conn.execute("SELECT name FROM sqlite_master WHERE name='onboarding_assignment'").fetchone()
        sql = """SELECT u.id, u.full_name AS candidate_name, u.onboarding_status AS status, u.created_at AS registered,
                   {proj} AS project, {pos} AS position,
                   (SELECT COUNT(*) FROM joinee_tasks t WHERE t.candidate_id = u.id) AS tasks_total,
                   (SELECT COUNT(*) FROM joinee_tasks t WHERE t.candidate_id = u.id AND t.status = 'approved') AS tasks_approved,
                   (SELECT COUNT(*) FROM joinee_tasks t WHERE t.candidate_id = u.id AND t.status = 'submitted') AS tasks_submitted,
                   (SELECT MAX(COALESCE(t.reviewed_at, t.submitted_at, t.created_at)) FROM joinee_tasks t WHERE t.candidate_id = u.id) AS last_update
                 FROM users u {j1} {j2} WHERE u.role = 'candidate' ORDER BY u.id DESC""".format(
            proj="jp.project" if has_proj else "NULL", pos="a.job_name" if has_asg else "NULL",
            j1="LEFT JOIN joiner_project jp ON jp.user_id = u.id" if has_proj else "",
            j2="LEFT JOIN onboarding_assignment a ON a.candidate_id = u.id" if has_asg else "")
        data = [dict(r) for r in conn.execute(sql)]
    out = []
    for r in data:
        r["tasks_open"] = r["tasks_total"] - r["tasks_approved"] - r["tasks_submitted"]
        r["percent"] = round(100 * r["tasks_approved"] / r["tasks_total"]) if r["tasks_total"] else 0
        r["last_update"] = str(r["last_update"] or "")[:16].replace("T", " ")
        r["registered"] = str(r["registered"] or "")[:10]
        if f.get("status") and r["status"] != f["status"]:
            continue
        if f.get("project") and (r["project"] or "").lower() != f["project"].lower():
            continue
        if f.get("date_from") and r["registered"] < f["date_from"]:
            continue
        if f.get("date_to") and r["registered"] > f["date_to"]:
            continue
        if f.get("q") and f["q"].lower() not in f"{r['candidate_name']} {r['project'] or ''} {r['position'] or ''}".lower():
            continue
        out.append(r)
    return out


def build(it_only) -> APIRouter:
    r = APIRouter()

    @r.get("/api/it/progress")
    def progress(request: Request):
        user = it_only(request)
        q = request.query_params
        f = {k: (q.get(k) or "").strip() for k in ("status", "project", "q", "date_from", "date_to") if (q.get(k) or "").strip()}
        data = progress_rows(f)
        fmt = (q.get("format") or "json").lower()
        if fmt in ("csv", "xlsx", "excel"):
            audit_log.record("IT exported progress as " + ("CSV" if fmt == "csv" else "Excel"), actor=user, category="Export",
                             details=f"{len(data)} row(s)", ip=request.client.host if request.client else "")
            return export_utils.respond(data, COLUMNS, fmt, "aarambh-onboarding-progress", "Progress")
        everyone = progress_rows({})
        kpi = {"total": len(everyone), "in_progress": sum(1 for x in everyone if x["status"] in ("employee_created", "onboarding_in_progress")),
               "completed": sum(1 for x in everyone if x["status"] == "completed"),
               "waiting_review": sum(x["tasks_submitted"] for x in everyone)}
        projects = sorted({x["project"] for x in everyone if x["project"]}, key=str.lower)
        return JSONResponse({"rows": data, "total": len(data), "kpi": kpi, "projects": projects, "statuses": STATUSES}, headers=NO_STORE)

    @r.get("/api/it/candidates/{candidate_id}/tasks")
    def tasks(candidate_id: int, request: Request):
        it_only(request)
        keep = ("id", "title", "mandatory", "status", "due_date", "submitted_at", "reviewed_at")
        return JSONResponse({"tasks": [{k: t.get(k) for k in keep} for t in wf.list_tasks(candidate_id)]}, headers=NO_STORE)

    return r
