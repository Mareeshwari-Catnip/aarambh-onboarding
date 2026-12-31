"""Is everything installed?  Read-only.   python check_install.py
Prints OK / MISSING per item. Never prints .env values (only whether a name is present, and three non-secret switches)."""
import re
from pathlib import Path

B = Path(__file__).resolve().parent
F = B.parent / "frontend"
miss = 0


def read(p):
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None


def row(ok, label, fix=""):
    global miss
    if not ok:
        miss += 1
    print(("  OK       " if ok else "  MISSING  ") + label + ("" if ok else f"   -> {fix}"))


print("Files (backend)")
for n in ["document_validation.py", "bedrock_extractor.py", "account_number_check.py", "bank_crosscheck.py", "manual_review.py",
          "field_override.py", "verification_report.py", "auto_onboarding.py", "completion_report.py", "discrepancy_mailer.py",
          "it_team.py", "audit_log.py", "project_tasks.py", "extra_routes.py", "delete_candidate.py"]:
    row((B / n).is_file(), n, "copy it from Downloads")

print("Files (frontend)")
for n in ["hr_manual.js", "hr_project.js", "hr_approval.js", "it.html"]:
    row((F / n).is_file(), n, "copy it from Downloads")

print("Hooks inside files")
checks = [
    ("bedrock_extractor.py", "account_number_check", "account number re-read hook"),
    ("bedrock_extractor.py", "bank_crosscheck", "bank cross-check hook (every page)"),
    ("document_validation.py", "field_override", "HR confirmed-field step"),
    ("document_validation.py", "manual_review", "manual review step"),
    ("document_validation.py", "verification_report", "verification report step"),
    ("document_validation.py", "auto_onboarding.run", "Step 8: ask HR to approve"),
    ("document_validation.py", "printed elsewhere", "matched-value display fix"),
    ("discrepancy_mailer.py", "error_kind", "do not email the candidate for system errors"),
    ("workflow_core.py", "completion_report", "completion report on last task approved"),
    ("extra_routes.py", "completion-report", "HR resend-report route"),
    ("main.py", "auto_onboarding.validate_in_background", "validate as soon as the candidate submits"),
    ("main.py", "Automatic task assignment not done", "reason shown when tasks are not assigned"),
    ("main.py", "manual_review", "manual review routes"),
    ("main.py", "it_team", "IT team routes"),
]
for fn, needle, label in checks:
    t = read(B / fn)
    row(t is not None and needle in t, f"{fn}: {label}", f'add the "{needle}" edit from the guide')
t = read(F / "hr.html")
row(t is not None and "hr_manual.js" in t, "hr.html loads hr_manual.js", 'add <script src="hr_manual.js"></script> after hr_approval.js')

print(".env (names only)")
env = read(B / ".env") or ""
names = dict(re.findall(r"^\s*([A-Z0-9_]+)\s*=\s*(.*)$", env, re.M))
for k in ["AWS_REGION", "BEDROCK_MODEL_ID", "BEDROCK_HANDWRITING_MODEL_ID", "ODOO_URL", "ODOO_DB", "ODOO_API_KEY",
          "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"]:
    row(bool(names.get(k, "").strip()), k, "set it in .env, then restart the server")
for k in ["AUTO_APPROVE", "ODOO_AUTO_CHECKLIST", "USE_RPA"]:
    print(f"  info     {k} = {names.get(k, '(not set)').strip() or '(empty)'}")

print()
print("ALL INSTALLED" if miss == 0 else f"{miss} item(s) MISSING. Fix those, restart the server, and run this again.")
