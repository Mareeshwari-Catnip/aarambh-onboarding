import json
from datetime import datetime, timezone
import auth_core as core
import excel_store as excel
import document_validation as validation
import odoo_client
import assignment_core
import odoo_assignment


def _parse_time(value):
    """Parse an ISO timestamp; treat a naive one as UTC. Returns None if unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def validation_freshness(user_id: int, saved_profile=None):
    """Has anything changed since HR last ran Validate documents?

    Returns {"fresh": bool, "validated_at": str|None, "changes": [str, ...]}.
    A change is a document uploaded or deleted, or the registration details updated,
    after the latest validation run. With no validation run, fresh is False."""
    with core.connect() as conn:
        run = conn.execute(
            "SELECT created_at, report_json FROM document_validation_runs WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if not run:
            return {"fresh": False, "validated_at": None, "changes": ["Documents have not been validated yet."]}

        validated_at = run["created_at"]
        validated = _parse_time(validated_at)
        changes = []
        try:
            stored_fingerprint = json.loads(run["report_json"]).get("profile_fingerprint")
        except (ValueError, TypeError, AttributeError):
            stored_fingerprint = None

        for row in conn.execute(
            "SELECT doc_type, uploaded_at FROM candidate_documents WHERE user_id = ?", (user_id,)
        ).fetchall():
            when = _parse_time(row["uploaded_at"])
            if when and validated and when > validated:
                changes.append(f"{row['doc_type']} document uploaded or replaced")

        for row in conn.execute(
            "SELECT doc_type, event_type, created_at FROM document_review_events WHERE user_id = ?", (user_id,)
        ).fetchall():
            when = _parse_time(row["created_at"])
            if when and validated and when > validated:
                label = f"{row['doc_type']} document {str(row['event_type']).replace('_', ' ')}"
                if label not in changes and not any(c.startswith(row["doc_type"] + " document") for c in changes):
                    changes.append(label)

    if saved_profile is None:
        saved_profile = excel.get_candidate_profile(user_id)
    current_profile = (saved_profile or {}).get("profile")
    if stored_fingerprint and isinstance(current_profile, dict):
        # Compare what validation actually uses; a job-only edit does not count.
        if validation.profile_fingerprint(current_profile) != stored_fingerprint:
            changes.append("Registration details updated")
    else:
        # Reports made before fingerprints existed: fall back to the update time.
        profile_time = _parse_time((saved_profile or {}).get("updated_at"))
        if profile_time and validated and profile_time > validated:
            changes.append("Registration details updated")

    return {"fresh": not changes, "validated_at": validated_at, "changes": changes}


def check_candidate_readiness(user_id: int):

    # 1. Find the candidate account
    candidates = core.list_candidates()
    candidate = next(
        (item for item in candidates if item["id"] == user_id),
        None
    )

    if not candidate:
        return {
            "ready": False,
            "reason": "Candidate account not found."
        }

    # 2. Read candidate profile from Excel
    saved = excel.get_candidate_profile(user_id)

    if not saved or not isinstance(saved.get("profile"), dict):
        return {
            "ready": False,
            "reason": "Candidate profile not found in Excel."
        }

    profile = saved["profile"]

    # 3. Check mandatory employee information
    employee_data = {
        "name": candidate.get("full_name"),
        "work_email": candidate.get("email"),
        "mobile_phone": candidate.get("mobile")
    }

    missing_fields = [
        field for field, value in employee_data.items()
        if not value or not str(value).strip()
    ]

    if missing_fields:
        return {
            "ready": False,
            "reason": "Mandatory employee information is missing.",
            "missing_fields": missing_fields
        }

    # 4. Confirm document validation report exists
    report = validation.get_latest_validation(user_id)

    if not report:
        return {
            "ready": False,
            "reason": "Document validation has not been completed."
        }

    # 4b. The report must be newer than every document and profile change
    freshness = validation_freshness(user_id, saved)
    if not freshness["fresh"]:
        return {
            "ready": False,
            "reason": "Documents or details changed after the last validation. Run Validate documents again, then approve.",
            "changes_after_validation": freshness["changes"],
            "hr_review_required": True,
        }

    # 5. Check for existing Odoo employee
    duplicates = odoo_client.find_employee_duplicates(
        email=employee_data["work_email"],
        mobile=employee_data["mobile_phone"]
    )

    if duplicates:
        return {
            "ready": False,
            "reason": "Possible duplicate employee found in Odoo.",
            "duplicate_count": len(duplicates),
            "duplicate_employee_ids": [
                item["id"] for item in duplicates
            ],
            "hr_review_required": True
        }

    # 6. Candidate can proceed to HR review
    return {
        "ready": True,
        "reason": "Mandatory information is available and no duplicate was found.",
        "employee_data": employee_data,
        "document_validation_status": report.get("overall_status"),
        "hr_review_required": True
    }
def create_approved_employee(candidate_id: int, reviewer_id: int):

    # 1. Get candidate details and approval status
    candidate = core.get_candidate_for_employee_creation(candidate_id)

    if not candidate:
        raise ValueError("Candidate not found.")

    if candidate["onboarding_status"] != "approved":
        raise ValueError("Only HR-approved candidates can be created.")

    if candidate["odoo_employee_id"] is not None:
        raise ValueError("Odoo employee already linked to this candidate.")

    # 2. Check candidate readiness again
    readiness = check_candidate_readiness(candidate_id)

    if not readiness.get("ready"):
        raise ValueError(readiness.get("reason", "Candidate is not ready."))

    # 3. Retrieve candidate registration from Excel
    saved = excel.get_candidate_profile(candidate_id)

    if not saved:
        raise ValueError("Candidate Excel profile not found.")

    # 4. Prepare employee details
    employee_data = readiness["employee_data"]

    # 5. HR must have confirmed job, location and joining date at approval
    assignment = assignment_core.get(candidate_id)

    if not assignment or not assignment.get("confirmed_at"):
        raise ValueError(
            "HR has not confirmed work location and joining date for this candidate."
        )

    # Re-derive department and manager from Odoo so the record is never stale
    resolved = odoo_assignment.resolve_job(assignment["job_id"])
    assignment = {**assignment, **resolved}

    # 6. Create the employee in Odoo with every field in one call
    odoo_employee_id = odoo_assignment.create_employee_full(
        employee_data, assignment
    )

    # 7. Save Odoo employee ID in SQLite
    result = core.record_employee_created(
        candidate_id=candidate_id,
        reviewer_id=reviewer_id,
        odoo_employee_id=odoo_employee_id
    )

    return {
        "success": True,
        "message": "Employee profile created successfully in Odoo.",
        "candidate_id": candidate_id,
        "odoo_employee_id": odoo_employee_id,
        "onboarding_status": result["onboarding_status"]
    }