"""Automatic onboarding once every document matches.

Runs as the last step of "Validate documents". When the check finds NOTHING to correct:
  1. the verification report has already gone to the candidate, HR and IT (verification_report.py)
  2. HR is notified
  3. the candidate is approved (recorded under the first HR account, audit actor "System")
  4. the Odoo employee is created
  5. the tasks are sent to the joiner (project tasks if a project is set, otherwise the Mandatory ones)

Safety rules (anything else goes to HR with a notification instead):
  - every document uploaded and readable, nothing mismatched or missing
  - no number was accepted only by "tolerance" / "alternative reading" unless HR confirmed it by hand
  - the candidate has submitted the documents (status hr_review_pending) and chose a job
  - a work location is configured and the normal readiness checks pass (incl. Odoo duplicate check)
  - done once per candidate; never touches an existing Odoo employee

.env:
  AUTO_APPROVE=off|on               default off: HR approves (picks location + joining date)
  AUTO_WORK_LOCATION=Chennai        Odoo work-location id or part of its name (Bengaluru/Chennai/Mumbai/Pune)
  AUTO_JOINING_DAYS=7               joining date = today + N days
  AUTO_VALIDATE_ON_SUBMIT=on|off    run the check as soon as the candidate submits (default on)
"""
import logging
import os
import threading
from datetime import date, timedelta

import audit_log
import auth_core as core
import workflow_core as wf

logger = logging.getLogger("aarambh.auto_onboarding")
_LOCK = threading.Lock()
_RUNNING: set = set()


def _on(name: str, default: str = "on") -> bool:
    return os.environ.get(name, default).strip().lower() not in ("off", "0", "false", "no")


def _audit(cid: int, action: str, details: str = "", failed: bool = False) -> None:
    audit_log.record(action, actor_name="System", actor_role="system", category="Onboarding",
                     candidate_id=cid, status="failed" if failed else "success", details=details)


def _to_hr(cid: int, title: str, body: str) -> None:
    wf.notify_hr("auto_review", title, body, f"/hr.html")


def _first_hr_id() -> int:
    with core.connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE role = 'hr' ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else 0


def _needs_hr_eyes(final: dict) -> list:
    """Number fields accepted by tolerance / alternative reading and not confirmed by HR."""
    out = []
    for doc in final.get("documents", []) or []:
        for item in doc.get("matched", []) or []:
            if item.get("near_match") and not item.get("hr_confirmed"):
                out.append(f'{doc.get("document_type", "document")}: {item.get("field", "field")}')
    return out


def _pick_location():
    import odoo_assignment
    wanted = os.environ.get("AUTO_WORK_LOCATION", "").strip()
    if not wanted:
        return None
    locs = odoo_assignment.list_work_locations()
    if wanted.isdigit():
        return next((l for l in locs if l["id"] == int(wanted)), None)
    return next((l for l in locs if wanted.lower() in l["name"].lower()), None)


def _announce(cid: int) -> None:
    import project_tasks
    name = wf.candidate_name(cid)
    wf.notify(cid, "employee_created", "Your employee profile is ready",
              "Your documents were verified. Your onboarding tasks are being sent.", "/dashboard.html")
    auto = project_tasks.auto_assign(cid)
    if auto.get("status") == "assigned":
        proj = f" ({auto['project']})" if auto.get("project") else ""
        wf.notify(cid, "tasks_assigned", f"{auto['count']} onboarding tasks assigned to you",
                  "Open your dashboard to start.", "/dashboard.html")
        wf.notify_hr("tasks_assigned", f"{auto['count']} tasks sent to {name}{proj}",
                     "Everything matched, so the tasks were assigned automatically.", f"/hr_tasks.html?c={cid}")
        _audit(cid, "Tasks assigned automatically", f"{auto['count']} tasks")
    else:
        wf.notify_hr("employee_created", f"Employee profile created for {name}",
                     "Tasks were not assigned automatically. Assign them manually.", f"/hr_tasks.html?c={cid}")
        _audit(cid, "Automatic task assignment skipped", str(auto.get("reason") or auto.get("status")))


def _ask_hr_to_approve(cid: int) -> dict:
    with core.connect() as conn:
        row = conn.execute("SELECT onboarding_status, odoo_employee_id FROM users WHERE id = ?", (cid,)).fetchone()
    if not row or row["onboarding_status"] != "hr_review_pending" or row["odoo_employee_id"]:
        return {"status": "skipped", "reason": "Not waiting for approval."}
    name = wf.candidate_name(cid)
    wf.notify_hr("ready_to_approve", f"{name}: all documents verified, please approve",
                 "Everything matched and the verification report was sent. Open the candidate, choose the work location "
                 "and joining date, and approve. The Odoo employee and the tasks are then created automatically.", "/hr.html")
    _audit(cid, "HR asked to approve", "All documents matched")
    return {"status": "waiting_for_hr"}


def run(cid: int, final: dict) -> dict:
    """Never raises. Returns {"status": ...} stored in the validation report."""
    try:
        return _run(cid, final)
    except Exception as exc:  # noqa: BLE001
        logger.error("Auto onboarding failed | candidate=%s error_type=%s", cid, type(exc).__name__)
        _audit(cid, "Automatic onboarding failed", type(exc).__name__, failed=True)
        _to_hr(cid, f"Automatic onboarding stopped for {wf.candidate_name(cid)}",
               "Something went wrong. Please check and approve manually.")
        return {"status": "failed"}


def _run(cid: int, final: dict) -> dict:
    import verification_report
    if not verification_report.all_matched(final):
        return {"status": "skipped", "reason": "Not everything matched."}
    if not _on("AUTO_APPROVE", "off"):
        # HR approves: tell HR once everything matched. HR picks the work location and joining date;
        # the Odoo employee and the tasks then follow automatically (approve route does both).
        return _ask_hr_to_approve(cid)

    with _LOCK:
        if cid in _RUNNING:
            return {"status": "skipped", "reason": "Already running."}
        _RUNNING.add(cid)
    try:
        name = wf.candidate_name(cid)
        with core.connect() as conn:
            row = conn.execute("SELECT onboarding_status, odoo_employee_id FROM users WHERE id = ?", (cid,)).fetchone()
        if not row or row["onboarding_status"] != "hr_review_pending" or row["odoo_employee_id"]:
            return {"status": "skipped", "reason": "Not waiting for approval."}

        # Everything matched: tell HR (the report to candidate / HR / IT is Step 7).
        wf.notify_hr("all_matched", f"All details matched for {name}",
                     "The verification report was sent to the candidate, HR and IT.", f"/hr.html")

        eyes = _needs_hr_eyes(final)
        if eyes:
            _audit(cid, "Automatic approval held for HR", "Number matched by tolerance: " + ", ".join(eyes))
            _to_hr(cid, f"{name}: please check before approval",
                   "All fields matched, but some numbers were matched loosely (" + ", ".join(eyes)
                   + "). Compare with the original and approve manually.")
            return {"status": "held", "reason": "needs_hr_check", "fields": eyes}

        import assignment_core as assignment
        import employee_service
        import odoo_assignment
        chosen = assignment.get(cid)
        if not chosen:
            _to_hr(cid, f"{name}: no job selected", "Everything matched but the candidate has not chosen a job. Approve manually.")
            return {"status": "held", "reason": "no_job"}
        location = _pick_location()
        if not location:
            _audit(cid, "Automatic approval held for HR", "AUTO_WORK_LOCATION missing or not found", failed=True)
            _to_hr(cid, f"{name}: choose a work location",
                   "Everything matched. Set AUTO_WORK_LOCATION in .env, or approve manually with a location and joining date.")
            return {"status": "held", "reason": "no_location"}
        joining = odoo_assignment.validate_joining_date(
            (date.today() + timedelta(days=int(os.environ.get("AUTO_JOINING_DAYS", "7") or 7))).isoformat())
        resolved = odoo_assignment.resolve_job(chosen["job_id"])
        readiness = employee_service.check_candidate_readiness(cid)
        if not readiness.get("ready"):
            _audit(cid, "Automatic approval held for HR", "Readiness check not passed")
            _to_hr(cid, f"{name}: not ready for approval", "Everything matched but the readiness check did not pass. Open the candidate to see why.")
            return {"status": "held", "reason": "not_ready", "readiness": readiness}

        hr_id = _first_hr_id()
        core.record_hr_decision(cid, hr_id, "approved", "")
        assignment.save_hr_confirmation(cid, resolved, location["id"], location["name"], joining, hr_id)
        _audit(cid, "Candidate approved automatically", f"All documents matched. Location {location['name']}, joining {joining}")
        wf.notify(cid, "approved", "Your documents are approved",
                  "Everything matched. Your employee profile is being created.", "/dashboard.html")

        try:
            employee_service.create_approved_employee(cid, hr_id)
        except Exception as exc:  # noqa: BLE001
            _audit(cid, "Automatic employee creation failed", type(exc).__name__, failed=True)
            _to_hr(cid, f"{name}: approved, employee not created",
                   "The candidate was approved automatically but the Odoo employee could not be created. Use Create employee.")
            return {"status": "approved_only", "reason": "employee_failed"}
        _audit(cid, "Odoo employee created automatically", "")
        _announce(cid)
        return {"status": "done", "location": location["name"], "joining_date": joining}
    finally:
        with _LOCK:
            _RUNNING.discard(cid)


def validate_in_background(cid: int) -> None:
    """Called when the candidate submits: run the check (and so the whole chain) without HR."""
    if not _on("AUTO_VALIDATE_ON_SUBMIT"):
        return

    def work():
        try:
            import document_validation as dv
            dv.run_candidate_validation(cid)
        except Exception as exc:  # noqa: BLE001
            logger.error("Validation on submit failed | candidate=%s error_type=%s", cid, type(exc).__name__)
            _to_hr(cid, f"Validation did not run for {wf.candidate_name(cid)}", "Open HR and click Validate documents.")
    threading.Thread(target=work, daemon=True).start()
