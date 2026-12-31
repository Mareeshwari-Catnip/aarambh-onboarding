"""Aarambh backend: authentication API, document upload API, HR API, role-based pages.

Run (from the backend folder):
    pip install -r requirements.txt
    uvicorn main:app --reload --port 5500
Then open http://localhost:5500
"""

import os
import json
import urllib.parse
import asyncio
import employee_service
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import auth_core as core
import docs_core as docs
import excel_store as excel
import document_validation as validation
import assignment_core as assignment
import odoo_assignment
import odoo_client
import onboarding_core
import onboarding_service
import onboarding_report
import workflow_core as wf
import employee_service
import rpa_runner
import audit_log
import extra_routes
import report_jobs
import project_tasks
import it_team
import manual_review


FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
COOKIE = "aarambh_session"
NO_STORE = {"Cache-Control": "no-store"}
# Set AARAMBH_COOKIE_SECURE=1 when the site runs over HTTPS (not needed on localhost).
COOKIE_SECURE = os.environ.get("AARAMBH_COOKIE_SECURE") == "1"

core.init_db()
docs.init_db()
validation.init_db()
assignment.init_db()
onboarding_core.init_db()
wf.init_db()

app = FastAPI(title="Aarambh API")


class SignupIn(BaseModel):
    full_name: str
    email: str
    mobile: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str
    role: Optional[str] = None  # "candidate" or "hr": the tab chosen on the login page


class BulkValidationIn(BaseModel):
    candidate_ids: list[int]
class ApprovalIn(BaseModel):
    work_location_id: int
    joining_date: str            # YYYY-MM-DD, confirmed by HR
    create_employee: bool = True # create the Odoo employee right after approval
    project: Optional[str] = None  # joiner's project: decides which tasks the bot assigns

class TaskIn(BaseModel):
    title: str
    description: Optional[str] = ""
    due_date: Optional[str] = None
    requires_file: bool = False


class FromOdooIn(BaseModel):
    template_ids: Optional[list[int]] = None
    mandatory_only: bool = False
    due_date: Optional[str] = None


class TaskSubmitIn(BaseModel):
    note: Optional[str] = ""


class TaskReviewIn(BaseModel):
    approve: bool
    comment: Optional[str] = ""


class ReadIn(BaseModel):
    ids: Optional[list[int]] = None


class HRDecisionIn(BaseModel):
    reason: Optional[str] = None


@app.exception_handler(core.AuthError)
async def auth_error_handler(request: Request, exc: core.AuthError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=core.SESSION_HOURS * 3600,
        path="/",
    )


def current_user(request: Request) -> Optional[dict]:
    return core.user_from_token(request.cookies.get(COOKIE))


def home_for(user: dict) -> str:
       return {"hr": "/hr.html", "it": "/it.html"}.get(user["role"], "/dashboard.html")


def candidate_only(request: Request) -> dict:
    """Return the signed-in candidate, or raise an error converted to 401/403."""
    user = current_user(request)
    if not user:
        raise core.AuthError("Not signed in", 401)
    if user["role"] != "candidate":
        raise core.AuthError("Candidate access only", 403)
    return user

def it_only(request: Request) -> dict:
    """Return the signed-in IT team user, or raise an error converted to 401/403."""
    user = current_user(request)
    if not user:
        raise core.AuthError("Not signed in", 401)
    if user["role"] != "it":
        raise core.AuthError("IT team access only", 403)
    return user

def hr_only(request: Request) -> dict:
    """Return the signed-in HR user, or raise an error converted to 401/403."""
    user = current_user(request)
    if not user:
        raise core.AuthError("Not signed in", 401)
    if user["role"] != "hr":
        raise core.AuthError("HR access only", 403)
    return user


def _candidate_exists(candidate_id: int) -> bool:
    """Check that the supplied ID belongs to a candidate account."""
    with core.connect() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE id = ? AND role = 'candidate'",
            (candidate_id,),
        ).fetchone()
    return row is not None


# ---------- auth API ----------
@app.post("/api/auth/signup", status_code=201)
def signup(data: SignupIn, response: Response):
    # Website signup always creates a candidate. HR accounts are made with create_hr.py.
    user = core.signup(data.full_name, data.email, data.mobile, data.password, role="candidate")
    _set_cookie(response, core.create_session(user["id"]))
    return user


@app.post("/api/auth/login")
def login(data: LoginIn, request: Request, response: Response):
    user = core.authenticate(data.email, data.password, _client_ip(request), data.role)
    _set_cookie(response, core.create_session(user["id"]))
    return user


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    core.delete_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"message": "Signed out"}


@app.get("/api/auth/me")
def me(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "Not signed in"}, status_code=401)
    return user


# ---------- candidate profile API ----------
@app.get("/api/candidate/profile")
def get_candidate_profile(request: Request):
    """Return only the signed-in candidate's saved onboarding profile."""
    user = candidate_only(request)
    saved = excel.get_candidate_profile(user["id"])
    if not saved:
        return JSONResponse({"detail": "No saved onboarding profile yet."}, status_code=404)
    return saved


@app.post("/api/candidate/profile")
async def submit_candidate_profile(request: Request):
    """Insert a first profile or update the existing Excel row for this candidate."""
    user = candidate_only(request)

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"detail": "Invalid JSON data."}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse({"detail": "Invalid profile data."}, status_code=400)

    # Require fresh consent whenever the candidate submits or updates the form.
    consent = payload.get("dpdp_consent", {})
    if not isinstance(consent, dict) or consent.get("consent_given") is not True:
        return JSONResponse({"detail": "Candidate consent is required."}, status_code=400)

    notice_version = consent.get("notice_version")
    if not isinstance(notice_version, str) or not notice_version.strip():
        return JSONResponse({"detail": "Consent notice version is required."}, status_code=400)

    # Job position: the candidate only chooses the job. Department and manager
    # come from Odoo on the server and are never taken from the browser.
    employment = payload.get("employment")
    job_id = employment.get("job_id") if isinstance(employment, dict) else None
    if isinstance(job_id, str) and job_id.isdigit():
        job_id = int(job_id)
    try:
        resolved_job = await asyncio.to_thread(odoo_assignment.resolve_job, job_id)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    except Exception as exc:
        print(f"Odoo job lookup failed: {type(exc).__name__}: {exc}")
        return JSONResponse(
            {"detail": "Could not verify the job position with Odoo. Please try again shortly."},
            status_code=502,
        )
    payload["employment"] = {
        "job_id": resolved_job["job_id"],
        "job_name": resolved_job["job_name"],
        "department_name": resolved_job["department_name"],
    }

    now = core.datetime.now(core.timezone.utc).isoformat()
    existing = excel.get_candidate_profile(user["id"])
    is_update = existing is not None

    contact = payload.get("contact") or {}
    saved_mobile = contact.get("mobile") or user["mobile"]

    # Excel is the onboarding-profile store. save_candidate_profile uses user_id
    # as the key, so a returning candidate updates their existing row.
    excel.save_candidate_profile(
        user_id=user["id"],
        profile=payload,
        full_name=" ".join(filter(None, [
            (payload.get("personal") or {}).get("first_name"),
            (payload.get("personal") or {}).get("middle_name"),
            (payload.get("personal") or {}).get("last_name"),
        ])) or user["full_name"],
        email=user["email"],
        mobile=saved_mobile,
        consent_notice_version=notice_version,
        consent_given_at=now,
    )

    # Keep the existing SQLite profile table in sync for compatibility.
    profile_json = json.dumps(payload, ensure_ascii=False)
    with core.connect() as conn:
        conn.execute(
            """
            INSERT INTO candidate_profiles (
                user_id, profile_json, consent_notice_version,
                consent_given_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                profile_json = excluded.profile_json,
                consent_notice_version = excluded.consent_notice_version,
                consent_given_at = excluded.consent_given_at,
                updated_at = excluded.updated_at
            """,
            (user["id"], profile_json, notice_version, now, now, now),
        )

        # Only advance a brand-new registration to document_pending.
        # Do not accidentally move a candidate backwards from a later stage.
        conn.execute(
            """
            UPDATE users
            SET onboarding_status = 'document_pending'
            WHERE id = ? AND onboarding_status = 'registration_pending'
            """,
            (user["id"],),
        )

    assignment.save_job_choice(user["id"], resolved_job)

    return {
        "message": "Onboarding details updated successfully." if is_update
                   else "Candidate profile submitted successfully.",
        "action": "updated" if is_update else "created",
        "onboarding_status": "document_pending" if user.get("onboarding_status") == "registration_pending"
                             else user.get("onboarding_status"),
    }


# ---------- document upload API (candidates) ----------
@app.get("/api/documents")
def documents_list(request: Request):
    user = candidate_only(request)
    return {
        "types": docs.DOC_TYPES,
        "documents": docs.list_documents(user["id"]),
        "locked": user["onboarding_status"] not in docs.EDITABLE_STATUSES,
        "max_mb": docs.MAX_BYTES // (1024 * 1024),
    }


@app.post("/api/documents/submit")
def documents_submit(request: Request):
    user = candidate_only(request)
    result = docs.submit_documents(user)
    try: 
        import auto_onboarding 
        auto_onboarding.validate_in_background(user["id"]) 
    except ModuleNotFoundError: pass
    wf.notify_hr("documents_submitted", f"{user['full_name']} submitted documents for review",
                 "Run validation and approve or reject.", "/hr.html")
    wf.notify(user["id"], "documents_submitted", "Documents submitted",
              "HR will verify your details and documents shortly.", "/dashboard.html", email=False)
    return result


@app.put("/api/documents/{doc_type}")
async def documents_upload(doc_type: str, request: Request):
    """The file is sent as the raw body; its name is in the X-File-Name header."""
    user = candidate_only(request)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > docs.MAX_BYTES + 1024:
        raise core.AuthError("File is too large. Maximum size is 5 MB.", 413)
    data = await request.body()
    filename = urllib.parse.unquote(request.headers.get("x-file-name", ""))
    return docs.save_document(user, doc_type, filename, data)


@app.delete("/api/documents/{doc_type}")
def documents_delete(doc_type: str, request: Request):
    return docs.delete_document(candidate_only(request), doc_type)


@app.get("/api/documents/{doc_type}/file")
def documents_file(doc_type: str, request: Request):
    user = candidate_only(request)
    found = docs.get_file(user["id"], doc_type)
    if not found:
        return JSONResponse({"detail": "No file uploaded."}, status_code=404)
    path, mime, name = found
    return FileResponse(path, media_type=mime, headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline; filename*=UTF-8''" + urllib.parse.quote(name),
    })


# ---------- HR API ----------
# ---------- job positions and work locations ----------
@app.get("/api/jobs")
async def jobs_list(request: Request):
    """Job positions from Odoo for the candidate dropdown (department shown read-only)."""
    if not current_user(request):
        raise core.AuthError("Not signed in", 401)
    try:
        jobs = await asyncio.to_thread(odoo_assignment.list_job_positions)
    except Exception as exc:
        print(f"Odoo job list failed: {type(exc).__name__}: {exc}")
        return JSONResponse({"detail": "Could not load job positions from Odoo."}, status_code=502)
    return {"jobs": jobs}


@app.get("/api/hr/work-locations")
async def hr_work_locations(request: Request):
    hr_only(request)
    try:
        locations = await asyncio.to_thread(odoo_assignment.list_work_locations)
    except Exception as exc:
        print(f"Odoo work location list failed: {type(exc).__name__}: {exc}")
        return JSONResponse({"detail": "Could not load work locations from Odoo."}, status_code=502)
    return {"locations": locations}


@app.get("/api/hr/candidates/{candidate_id}/assignment")
def hr_candidate_assignment(candidate_id: int, request: Request):
    hr_only(request)
    data = assignment.get(candidate_id)
    if not data:
        return JSONResponse({"detail": "Candidate has not selected a job position yet."}, status_code=404)
    data["validation"] = employee_service.validation_freshness(candidate_id)
    return data

# ---------- onboarding checklist (steps 6 and 7) ----------
@app.get("/api/hr/candidates/{candidate_id}/onboarding")
async def hr_onboarding_overview(candidate_id: int, request: Request):
    hr_only(request)
    try:
        return await asyncio.to_thread(onboarding_service.onboarding_overview, candidate_id)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)


@app.get("/api/hr/candidates/{candidate_id}/onboarding/report")
async def hr_onboarding_report(candidate_id: int, request: Request):
    """Printable onboarding completion report for one employee (HTML; Save as PDF in the browser)."""
    hr_only(request)
    try:
        report = await asyncio.to_thread(onboarding_report.build_report, candidate_id)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    return HTMLResponse(onboarding_report.render_html(report), headers=NO_STORE)


@app.get("/api/hr/reports/onboarding.csv")
async def hr_onboarding_csv(request: Request):
    """Summary of every employee in onboarding, as a CSV that opens in Excel."""
    hr_only(request)
    reports = await asyncio.to_thread(onboarding_report.all_reports)
    body = "\ufeff" + onboarding_report.render_csv(reports)
    headers = {**NO_STORE, "Content-Disposition": 'attachment; filename="aarambh-onboarding-report.csv"'}
    return Response(content=body, media_type="text/csv; charset=utf-8", headers=headers)


@app.post("/api/hr/candidates/{candidate_id}/onboarding/start")
async def hr_onboarding_start(candidate_id: int, request: Request):
    """Create the checklist (or only the missing tasks). Safe to press again."""
    hr_only(request)
    summary, error = await _start_onboarding(candidate_id)
    if error:
        return JSONResponse({"detail": error}, status_code=409)
    return summary


@app.get("/api/hr/candidates")
def hr_candidates(request: Request):
    hr_only(request)
    positions = assignment.positions_by_candidate()
    candidates = core.list_candidates()
    with core.connect() as conn:
        odoo_ids = {r["id"]: r["odoo_employee_id"] for r in conn.execute(
            "SELECT id, odoo_employee_id FROM users WHERE role = 'candidate'")}
    for c in candidates:
        c["position"] = positions.get(c["id"])
        c["odoo_employee_id"] = odoo_ids.get(c["id"])
        return {"statuses": core.STATUSES, "candidates": candidates, "odoo_url": odoo_client.ODOO_URL or "http://localhost:8069"}

@app.get("/api/hr/candidates/{candidate_id}/validation-report")
async def hr_validation_report(candidate_id: int, request: Request):
    """The latest discrepancy report that was mailed to the candidate (HR only)."""
    hr_only(request)
    import discrepancy_mailer
    path = discrepancy_mailer.latest_report_path(candidate_id)
    if not path:
        return JSONResponse({"detail": "No discrepancy report has been generated for this candidate."}, status_code=404)
    return FileResponse(path)


@app.post("/api/hr/candidates/{candidate_id}/validate-documents")
async def hr_validate_candidate_documents(candidate_id: int, request: Request):
    """Run Bedrock extraction and compare uploaded documents with Excel profile data.

    This endpoint is HR-only. It creates a validation report; it does not approve
    the candidate or create an Odoo employee record.
    """
    hr_only(request)
    if not _candidate_exists(candidate_id):
        return JSONResponse({"detail": "Candidate not found."}, status_code=404)

    try:
        report = await asyncio.to_thread(validation.run_candidate_validation, candidate_id)
        return report
    except Exception as exc:
        # Do not expose credentials, document contents, or internal stack traces.
        print(f"Document validation failed for candidate_id={candidate_id}: {type(exc).__name__}: {exc}")
        return JSONResponse(
            {"detail": "Document validation failed. Check the backend terminal for the error type."},
            status_code=502,
        )


@app.post("/api/hr/candidates/validate-selected")
async def hr_validate_selected_candidates(payload: BulkValidationIn, request: Request):
    """Run document validation for selected candidates (HR-only).

    Candidates are processed sequentially to reduce concurrent Bedrock requests.
    This endpoint creates validation reports only; it does not approve candidates
    or create Odoo employee records.
    """
    hr_only(request)

    # Remove duplicate IDs while preserving the user's selection order.
    candidate_ids = list(dict.fromkeys(payload.candidate_ids))

    if not candidate_ids:
        return JSONResponse({"detail": "Select at least one candidate."}, status_code=400)

    if len(candidate_ids) > 50:
        return JSONResponse(
            {"detail": "You can validate a maximum of 50 candidates at a time."},
            status_code=400,
        )

    results = []

    for candidate_id in candidate_ids:
        if not _candidate_exists(candidate_id):
            results.append({
                "candidate_id": candidate_id,
                "candidate_name": "Unknown candidate",
                "success": False,
                "error": "Candidate not found.",
            })
            continue

        # Retrieve the candidate's display name without accepting arbitrary IDs.
        candidate = next(
            (item for item in core.list_candidates() if int(item["id"]) == candidate_id),
            None,
        )
        candidate_name = candidate["full_name"] if candidate else "Candidate"

        try:
            report = await asyncio.to_thread(
                validation.run_candidate_validation,
                candidate_id,
            )
            results.append({
                "candidate_id": candidate_id,
                "candidate_name": candidate_name,
                "success": True,
                "report": report,
            })
        except Exception as exc:
            # Keep processing the remaining candidates; do not expose internal errors.
            print(
                f"Bulk document validation failed for candidate_id={candidate_id}: "
                f"{type(exc).__name__}: {exc}"
            )
            results.append({
                "candidate_id": candidate_id,
                "candidate_name": candidate_name,
                "success": False,
                "error": "Validation failed. Check the backend terminal for details.",
            })

    success_count = sum(1 for item in results if item["success"])

    return {
        "selected_count": len(candidate_ids),
        "processed_count": len(results),
        "success_count": success_count,
        "failed_count": len(results) - success_count,
        "results": results,
    }


@app.get("/api/hr/candidates/{candidate_id}/validation")
def hr_get_candidate_validation(candidate_id: int, request: Request):
    """Return the latest saved validation report for one candidate (HR-only)."""
    hr_only(request)
    if not _candidate_exists(candidate_id):
        return JSONResponse({"detail": "Candidate not found."}, status_code=404)

    report = validation.get_latest_validation(candidate_id)
    if not report:
        return JSONResponse({"detail": "No validation report is available yet."}, status_code=404)
    return report

@app.post("/api/hr/candidates/{candidate_id}/readiness-check")
async def hr_candidate_readiness(candidate_id: int, request: Request):
    """Check mandatory information and Odoo duplicates. HR-only."""

    hr_only(request)

    if not _candidate_exists(candidate_id):
        return JSONResponse(
            {"detail": "Candidate not found."},
            status_code=404
        )

    try:
        result = await asyncio.to_thread(
            employee_service.check_candidate_readiness,
            candidate_id
        )
        return result

    except Exception as exc:
        print(
            f"Readiness check failed for candidate_id={candidate_id}: "
            f"{type(exc).__name__}: {exc}"
        )

        return JSONResponse(
            {"detail": "Readiness check failed. Check the backend terminal."},
            status_code=502
        )
@app.get("/api/hr/candidates/{candidate_id}/rpa-report")
async def hr_rpa_report(candidate_id: int, request: Request):
    """The Robot Framework report for the last intake-bot run (HR only)."""
    hr_only(request)
    path = rpa_runner.report_path(candidate_id)
    if not path.exists():
        return JSONResponse({"detail": "No RPA bot report yet for this candidate."}, status_code=404)
    return FileResponse(path, media_type="text/html")
@app.post("/api/hr/candidates/{candidate_id}/create-employee")
async def hr_create_employee(candidate_id: int, request: Request):
    """
    Create a basic Odoo employee profile for an HR-approved candidate.
    HR-only.
    """

    hr_user = hr_only(request)

    if not _candidate_exists(candidate_id):
        return JSONResponse(
            {"detail": "Candidate not found."},
            status_code=404
        )

    try:
        result = await asyncio.to_thread(
            employee_service.create_approved_employee,
            candidate_id,
            hr_user["id"]
        )

        _announce_employee_created(candidate_id)
        summary, error = await _start_onboarding(candidate_id)
        result = {**result, "onboarding": summary}
        if error:
            result["onboarding_error"] = error

        return result

    except core.AuthError:
        raise

    except ValueError as exc:
        return JSONResponse(
            {"detail": str(exc)},
            status_code=409
        )

    except Exception as exc:
        print(
            f"Odoo employee creation failed for candidate_id={candidate_id}: "
            f"{type(exc).__name__}: {exc}"
        )

        return JSONResponse(
            {
                "detail": (
                    "Employee creation failed. Check the backend terminal. "
                    "Verify whether Odoo already created the employee before retrying."
                )
            },
            status_code=502
        )
def _announce_employee_created(candidate_id: int) -> None:
    """Employee profile exists: tell the candidate and every HR user to assign tasks."""
    name = wf.candidate_name(candidate_id)
    wf.notify(candidate_id, "employee_created", "Your employee profile is ready",
              "HR will assign your onboarding tasks. You will be notified.", "/dashboard.html")
    auto = project_tasks.auto_assign(candidate_id)
    if auto.get("status") == "failed":  # often a short Odoo hiccup: try once more
        auto = project_tasks.auto_assign(candidate_id)
    try:
        import audit_log
        audit_log.record("Tasks assigned automatically" if auto.get("status") == "assigned" else "Automatic task assignment not done",
                         actor_name="System", actor_role="system", category="Onboarding", candidate_id=candidate_id,
                         status="success" if auto.get("status") == "assigned" else "failed",
                         details=f"{auto.get('status')}: {auto.get('reason') or auto.get('count') or ''}"[:250])
    except Exception:  # noqa: BLE001
        pass
    if auto.get("status") == "assigned":
        wf.notify(candidate_id, "tasks_assigned", f"{auto['count']} onboarding tasks assigned to you",
                  "Open your dashboard to start.", "/dashboard.html")
        wf.notify_hr("tasks_assigned", f"{auto['count']} tasks sent to {name}" + (f" ({auto['project']})" if auto.get("project") else ""),
                     "All documents were verified, so the tasks were assigned automatically.", f"/hr_tasks.html?c={candidate_id}")
        return
    why = auto.get("reason") or ("Odoo or the task bot did not respond; see the backend terminal."
                                 if auto.get("status") == "failed" else str(auto.get("status") or "unknown"))
    wf.notify_hr("employee_created", f"Employee profile created for {name}",
                 f"Tasks were NOT assigned automatically: {why} Assign them on the Onboarding tasks page.", f"/hr_tasks.html?c={candidate_id}")


async def _start_onboarding(candidate_id: int):
    """Create the Odoo checklist and notify HR/IT. Never raises: returns (summary, error).
        The employee already exists, so a failure here must not undo it.

    The automatic HR/IT/manager checklist in Odoo is OFF by default. Joiner tasks are now
    assigned by HR on the Onboarding tasks page. Set ODOO_AUTO_CHECKLIST=on in .env to bring it back."""
    if os.environ.get("ODOO_AUTO_CHECKLIST", "off").strip().lower() not in ("on", "1", "true", "yes"):
        return None, None
    try:
        summary = await asyncio.to_thread(onboarding_service.start_onboarding, candidate_id)
        return summary, None
    except ValueError as exc:
        return None, str(exc)
    except Exception as exc:  # noqa: BLE001
        print(f"Onboarding checklist failed for candidate_id={candidate_id}: {type(exc).__name__}: {exc}")
        return None, "Could not create the onboarding checklist in Odoo. Check the backend terminal."


@app.post("/api/hr/candidates/{candidate_id}/approve")
async def hr_approve_candidate(candidate_id: int, data: ApprovalIn, request: Request):
    """Approve after HR review. HR supplies Work Location and Joining Date.
    Job, department and manager are re-read from Odoo. The Odoo employee is
    created only after the approval is recorded."""

    hr_user = hr_only(request)

    if not _candidate_exists(candidate_id):
        return JSONResponse({"detail": "Candidate not found."}, status_code=404)

    try:
        chosen = assignment.get(candidate_id)
        if not chosen:
            return JSONResponse(
                {"detail": "Candidate has not selected a job position yet."},
                status_code=409,
            )

        # Fresh department and manager from Odoo (blocks if the department has no manager)
        resolved = await asyncio.to_thread(odoo_assignment.resolve_job, chosen["job_id"])
        location = await asyncio.to_thread(odoo_assignment.resolve_work_location, data.work_location_id)
        joining_date = odoo_assignment.validate_joining_date(data.joining_date)

        readiness = await asyncio.to_thread(employee_service.check_candidate_readiness, candidate_id)
        if not readiness.get("ready"):
            return JSONResponse(
                {"detail": "Candidate is not ready for approval.", "readiness": readiness},
                status_code=409,
            )

        decision = await asyncio.to_thread(
            core.record_hr_decision, candidate_id, hr_user["id"], "approved", ""
        )
        if data.project:
            project_tasks.set_project(candidate_id, data.project, hr_user["id"])
        await asyncio.to_thread(
            assignment.save_hr_confirmation,
            candidate_id, resolved, location["id"], location["name"], joining_date, hr_user["id"],
        )

        report_jobs.enqueue(candidate_id)
        response = {"message": "Candidate approved successfully.", "decision": decision}
        wf.notify(candidate_id, "approved", "Your documents are approved",
                  "HR approved your details. Your employee profile is being created.", "/dashboard.html")

        if data.create_employee:
            try:
                created = await asyncio.to_thread(
                    employee_service.create_approved_employee, candidate_id, hr_user["id"]
                )
                response["message"] = "Candidate approved and Odoo employee created."
                response["employee"] = created
                _announce_employee_created(candidate_id)
                summary, error = await _start_onboarding(candidate_id)
                response["onboarding"] = summary
                if error:
                    response["onboarding_error"] = error
            except Exception as exc:
                # Approval stays recorded. HR can retry with the Create employee action.
                print(f"Employee creation after approval failed for candidate_id={candidate_id}: "
                      f"{type(exc).__name__}: {exc}")
                response["message"] = "Candidate approved, but the Odoo employee could not be created yet."
                response["employee_error"] = str(exc) if isinstance(exc, ValueError) else "Check the backend terminal."

        return response

    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    except core.AuthError:
        raise
    except Exception as exc:
        print(f"HR approval failed for candidate_id={candidate_id}: {type(exc).__name__}: {exc}")
        return JSONResponse({"detail": "Approval failed. Check the backend terminal."}, status_code=500)


@app.post("/api/hr/candidates/{candidate_id}/reject")
def hr_reject_candidate(
    candidate_id: int,
    payload: HRDecisionIn,
    request: Request
):
    """Reject a candidate with a reason. HR-only."""

    hr_user = hr_only(request)

    if not _candidate_exists(candidate_id):
        return JSONResponse(
            {"detail": "Candidate not found."},
            status_code=404
        )

    reason = (payload.reason or "").strip()

    if not reason:
        return JSONResponse(
            {"detail": "Please provide a reason for rejection."},
            status_code=400
        )

    try:
        decision = core.record_hr_decision(
            candidate_id,
            hr_user["id"],
            "rejected",
            reason
        )

        report_jobs.enqueue(candidate_id)
        wf.notify(candidate_id, "rejected", "Your application needs attention", reason, "/dashboard.html")
        return {
            "message": "Candidate rejected successfully.",
            "decision": decision
        }

    except core.AuthError:
        raise
    except Exception as exc:
        print(
            f"HR rejection failed for candidate_id={candidate_id}: "
            f"{type(exc).__name__}: {exc}"
        )
        return JSONResponse(
            {"detail": "Rejection failed. Check the backend terminal."},
            status_code=500
        )

# ---------- notifications (any signed-in user) ----------
def _signed_in(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise core.AuthError("Not signed in", 401)
    return user


@app.get("/api/notifications")
def notifications_list(request: Request):
    return JSONResponse(wf.list_notifications(_signed_in(request)["id"]), headers=NO_STORE)


@app.post("/api/notifications/read")
def notifications_read(data: ReadIn, request: Request):
    wf.mark_read(_signed_in(request)["id"], data.ids)
    return {"ok": True}


# ---------- candidate: journey overview and tasks ----------
@app.get("/api/candidate/overview")
def candidate_overview(request: Request):
    user = candidate_only(request)
    status = user["onboarding_status"]
    out = {"status": status, "tasks": wf.summary(user["id"]), "assignment": None, "rejection_reason": None}
    if status in ("approved", "employee_created", "onboarding_in_progress", "completed"):
        a = assignment.get(user["id"])
        if a:
            out["assignment"] = {k: a.get(k) for k in ("job_name", "department_name", "manager_name", "work_location", "joining_date")}
    if status == "rejected":
        with core.connect() as conn:
            r = conn.execute("SELECT reason FROM hr_decisions WHERE candidate_id = ? AND decision = 'rejected' ORDER BY id DESC LIMIT 1",
                             (user["id"],)).fetchone()
        out["rejection_reason"] = r["reason"] if r else None
    return JSONResponse(out, headers=NO_STORE)


@app.get("/api/candidate/tasks")
def candidate_tasks(request: Request):
    user = candidate_only(request)
    return JSONResponse({"status": user["onboarding_status"], "tasks": wf.list_tasks(user["id"])}, headers=NO_STORE)


@app.put("/api/candidate/tasks/{task_id}/file")
async def candidate_task_file_put(task_id: int, request: Request):
    user = candidate_only(request)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > docs.MAX_BYTES + 1024:
        raise core.AuthError("File is too large. Maximum size is 5 MB.", 413)
    data = await request.body()
    filename = urllib.parse.unquote(request.headers.get("x-file-name", ""))
    return wf.save_task_file(user["id"], task_id, filename, data)


@app.post("/api/candidate/tasks/{task_id}/submit")
def candidate_task_submit(task_id: int, data: TaskSubmitIn, request: Request):
    user = candidate_only(request)
    return wf.submit_task(user["id"], task_id, data.note or "")


@app.get("/api/candidate/tasks/{task_id}/file")
def candidate_task_file_get(task_id: int, request: Request):
    user = candidate_only(request)
    return _task_file_response(wf.get_task_file(task_id, user["id"]))


def _task_file_response(found):
    if not found:
        return JSONResponse({"detail": "No file uploaded."}, status_code=404)
    path, mime, name = found
    return FileResponse(path, media_type=mime, headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline; filename*=UTF-8''" + urllib.parse.quote(name),
    })


# ---------- HR: assign, review and approve joiner tasks ----------
@app.get("/api/hr/onboarding/candidates")
def hr_onboarding_candidates(request: Request):
    hr_only(request)
    return JSONResponse({"candidates": wf.hr_overview()}, headers=NO_STORE)


@app.get("/api/hr/candidates/{candidate_id}/tasks")
def hr_tasks_list(candidate_id: int, request: Request):
    hr_only(request)
    if not _candidate_exists(candidate_id):
        return JSONResponse({"detail": "Candidate not found."}, status_code=404)
    return JSONResponse({"tasks": wf.list_tasks(candidate_id), "name": wf.candidate_name(candidate_id)}, headers=NO_STORE)


@app.post("/api/hr/candidates/{candidate_id}/tasks", status_code=201)
def hr_task_add(candidate_id: int, data: TaskIn, request: Request):
    hr = hr_only(request)
    return {"created": wf.add_tasks(candidate_id, hr["id"], [data.model_dump()])}


@app.get("/api/hr/candidates/{candidate_id}/task-templates")
async def hr_task_templates(candidate_id: int, request: Request):
    """Standard new-joiner tasks kept in Odoo (Project app), with what this joiner already has."""
    hr_only(request)
    if not _candidate_exists(candidate_id):
        return JSONResponse({"detail": "Candidate not found."}, status_code=404)
    try:
        data = await asyncio.to_thread(wf.odoo_templates, candidate_id)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    except Exception as exc:  # noqa: BLE001
        print(f"Odoo task templates failed: {type(exc).__name__}: {exc}")
        return JSONResponse({"detail": "Could not read the standard tasks from Odoo. Check the backend terminal."}, status_code=502)
    return JSONResponse(data, headers=NO_STORE)


@app.post("/api/hr/candidates/{candidate_id}/tasks/from-odoo", status_code=201)
async def hr_tasks_from_odoo(candidate_id: int, data: FromOdooIn, request: Request):
    hr = hr_only(request)
    try:
        created = await asyncio.to_thread(wf.assign_from_odoo, candidate_id, hr["id"], data.template_ids, data.mandatory_only, data.due_date)
    except core.AuthError:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"Assigning Odoo tasks failed: {type(exc).__name__}: {exc}")
        return JSONResponse({"detail": "Could not read the standard tasks from Odoo. Check the backend terminal."}, status_code=502)
    return {"created": created}


@app.delete("/api/hr/tasks/{task_id}")
def hr_task_delete(task_id: int, request: Request):
    hr_only(request)
    wf.delete_task(task_id)
    return {"ok": True}


@app.post("/api/hr/tasks/{task_id}/review")
def hr_task_review(task_id: int, data: TaskReviewIn, request: Request):
    hr_only(request)
    return wf.review_task(task_id, data.approve, data.comment or "")


@app.get("/api/hr/tasks/{task_id}/file")
def hr_task_file(task_id: int, request: Request):
    hr_only(request)
    return _task_file_response(wf.get_task_file(task_id))


# ---------- pages ----------
def _page(request: Request, filename: str, role: str):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login.html", status_code=303)
    if user["role"] != role:
        return RedirectResponse(home_for(user), status_code=303)
    return FileResponse(FRONTEND / filename, headers=NO_STORE)


@app.get("/")
@app.get("/index.html")
def root(request: Request):
    user = current_user(request)
    return RedirectResponse(home_for(user) if user else "/login.html", status_code=303)


@app.get("/dashboard.html")
def candidate_dashboard(request: Request):
    return _page(request, "dashboard.html", "candidate")


@app.get("/register.html")
def candidate_register(request: Request):
    return _page(request, "register.html", "candidate")


@app.get("/documents.html")
def candidate_documents(request: Request):
    return _page(request, "documents.html", "candidate")


@app.get("/tasks.html")
def candidate_tasks_page(request: Request):
    return _page(request, "tasks.html", "candidate")


@app.get("/hr_tasks.html")
def hr_tasks_page(request: Request):
    return _page(request, "hr_tasks.html", "hr")

@app.get("/it.html")
def it_page(request: Request):
    return _page(request, "it.html", "it")

@app.get("/hr.html")
def hr_dashboard(request: Request):
    return _page(request, "hr.html", "hr")


# Everything else (login.html, signup.html, style.css, JS files).
class NoCacheStatic(StaticFiles):
    """Always re-check JS/CSS/HTML so an updated file is never hidden by the browser cache."""
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


audit_log.install(app, COOKIE)
app.include_router(it_team.build(it_only))
app.include_router(manual_review.build(hr_only, _candidate_exists))
app.include_router(extra_routes.build(hr_only, _candidate_exists))
app.include_router(report_jobs.build_router(hr_only))

app.mount("/", NoCacheStatic(directory=FRONTEND), name="frontend")