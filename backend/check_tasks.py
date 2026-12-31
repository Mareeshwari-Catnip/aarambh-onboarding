"""Why were the tasks not assigned automatically?  Read-only.   python check_tasks.py <candidate id>
Prints statuses and counts only: no personal data, no numbers."""
import os, sys
from pathlib import Path
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except Exception:
    pass
if len(sys.argv) != 2 or not sys.argv[1].isdigit():
    sys.exit("Usage: python check_tasks.py <candidate id>")
cid = int(sys.argv[1])
import auth_core as core
import document_validation as dv
import excel_store as excel
import project_tasks

print("AUTO_ASSIGN_TASKS =", os.environ.get("AUTO_ASSIGN_TASKS", "(not set = on)"))
with core.connect() as c:
    u = c.execute("SELECT onboarding_status, odoo_employee_id FROM users WHERE id=?", (cid,)).fetchone()
    n = c.execute("SELECT COUNT(*) n FROM joinee_tasks WHERE candidate_id=?", (cid,)).fetchone()["n"]
print("status:", u["onboarding_status"], "| odoo employee linked:", bool(u["odoo_employee_id"]), "| tasks now:", n)
print("project set:", repr(project_tasks.get_project(cid)) or "(none)")
run = dv.get_latest_validation(cid)
if not run:
    sys.exit("RESULT: no validation run exists, so automatic assignment skips. Click Validate documents first.")
s = run.get("summary") or {}
print("latest validation:", run.get("validated_at"), "| overall:", run.get("overall_status"), "| summary:", s)
saved = excel.get_candidate_profile(cid) or {}
same = dv.profile_fingerprint(saved.get("profile") or {}) == run.get("profile_fingerprint")
print("profile unchanged since that validation:", same)
if run.get("overall_status") != "matched" or s.get("mismatched") or s.get("missing"):
    print("RESULT: the latest validation is NOT fully matched, so auto-assign skips. Validate again after fixing.")
elif not same:
    print("RESULT: the profile changed after the last validation. Validate again.")
else:
    print("RESULT: the gate passes. Then the cause is Odoo/templates: look in the backend terminal for 'Auto-assign failed' "
          "or 'Project auto-assign failed', or no 'Mandatory' tasks exist in the Odoo project.")
