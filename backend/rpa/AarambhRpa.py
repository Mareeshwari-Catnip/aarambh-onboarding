"""Robot Framework keyword library for the Aarambh intake bot.

Use-case step 2: read new employee details from Excel / CSV.
Use-case step 3: validate mandatory information and check duplicate employee records.
"""
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from robot.api import logger
from robot.api.deco import keyword, library

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

try:  # so a manual "robot ..." run also sees SMTP_* and Odoo settings from .env
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except Exception:
    pass

DEFAULT_EXCEL = BACKEND / "data" / "candidate_registrations.xlsx"
RESULTS_SHEET = BACKEND / "data" / "rpa" / "intake_results.xlsx"
SHEET_HEADERS = ["Run time", "Candidate ID", "Name", "Email", "Mobile", "Status", "Reason",
                 "Missing fields", "Duplicate in file", "Duplicate in Odoo", "Email status"]
COLUMNS = ["user_id", "full_name", "email", "mobile", "profile_json"]

# Fields the bot insists on (step 3). Edit this list to change the rule.
MANDATORY_TOP = {"full_name": "Full name", "email": "Email", "mobile": "Mobile number"}
# Paths into the saved registration profile (the form saves it in sections).
MANDATORY_PROFILE = {
    "personal.first_name": "First name", "personal.last_name": "Last name",
    "personal.date_of_birth": "Date of birth",
    "bank.bank_name": "Bank name", "bank.account_number": "Account number", "bank.ifsc": "IFSC code",
}


@library(scope="GLOBAL", auto_keywords=False)
class AarambhRpa:

    # ---------------- Step 2: read from Excel / CSV ----------------
    @keyword("Read All Candidate Rows")
    def read_all_candidate_rows(self, source=None):
        """Read every candidate row from the Excel (.xlsx) or CSV file. Returns a list of dicts."""
        path = Path(source) if source else DEFAULT_EXCEL
        if not path.exists():
            raise AssertionError(f"Source file not found: {path}")
        rows = self._read_csv(path) if path.suffix.lower() == ".csv" else self._read_xlsx(path)
        logger.info(f"Read {len(rows)} candidate row(s) from {path.name}")
        return rows

    @keyword("Find Candidate Row")
    def find_candidate_row(self, rows, candidate_id):
        """Return the row for one candidate id, or fail if the file has no such candidate."""
        for row in rows:
            if str(row.get("user_id")) == str(candidate_id):
                return row
        raise AssertionError(f"Candidate {candidate_id} was not found in the source file.")

    # ---------------- Step 3: validate + duplicates ----------------
    @keyword("Check Mandatory Information")
    def check_mandatory_information(self, row):
        """Return the list of mandatory fields that are empty."""
        missing = [label for key, label in MANDATORY_TOP.items() if not self._has(row.get(key))]
        profile = row.get("profile") or {}
        missing += [label for path, label in MANDATORY_PROFILE.items() if not self._has(self._dig(profile, path))]
        return missing

    @keyword("Find Duplicates In Source File")
    def find_duplicates_in_source_file(self, rows, row):
        """Other candidates in the file that share this candidate's email or mobile."""
        email = str(row.get("email") or "").strip().lower()
        mobile = str(row.get("mobile") or "").strip()
        found = []
        for other in rows:
            if str(other.get("user_id")) == str(row.get("user_id")):
                continue
            same_email = email and str(other.get("email") or "").strip().lower() == email
            same_mobile = mobile and str(other.get("mobile") or "").strip() == mobile
            if same_email or same_mobile:
                found.append({"user_id": other.get("user_id"), "name": other.get("full_name"),
                              "match": "email" if same_email else "mobile"})
        return found

    @keyword("Find Duplicates In Odoo")
    def find_duplicates_in_odoo(self, row):
        """Existing Odoo employees with the same work email or mobile. Fails if Odoo cannot be reached."""
        try:
            import odoo_client
            hits = odoo_client.find_employee_duplicates(email=row.get("email"), mobile=row.get("mobile"))
        except Exception as exc:  # fail closed: never approve blind
            raise AssertionError(f"Could not check Odoo for duplicates: {exc}")
        return [{"id": h["id"], "name": h.get("name"), "work_email": h.get("work_email")} for h in hits]

    @keyword("Select Target Rows")
    def select_target_rows(self, rows, candidate_id=""):
        """One candidate when an id is given, otherwise every candidate in the file."""
        if str(candidate_id or "").strip():
            return [self.find_candidate_row(rows, candidate_id)]
        return list(rows)

    @keyword("Validate Candidates")
    def validate_candidates(self, rows, targets, check_odoo="yes"):
        """Step 3 for each target: mandatory fields, duplicates in the file, duplicates in Odoo."""
        results = []
        for row in targets:
            missing = self.check_mandatory_information(row)
            file_dupes = self.find_duplicates_in_source_file(rows, row)
            odoo_dupes, odoo_error = [], ""
            if str(check_odoo).lower() in ("yes", "true", "1", "on"):
                try:
                    odoo_dupes = self.find_duplicates_in_odoo(row)
                except AssertionError as exc:
                    odoo_error = str(exc)
            if odoo_error:
                reason = odoo_error
            elif missing:
                reason = "Mandatory information is missing: " + ", ".join(missing)
            elif odoo_dupes:
                reason = "Possible duplicate employee found in Odoo."
            elif file_dupes:
                reason = "Another candidate in the source file has the same email or mobile."
            else:
                reason = "Mandatory information is present and no duplicate was found."
            ok = not (missing or file_dupes or odoo_dupes or odoo_error)
            result = {"ok": ok, "reason": reason, "candidate_id": row.get("user_id"),
                      "name": row.get("full_name"), "email": row.get("email"), "mobile": row.get("mobile"),
                      "source": "", "missing_fields": missing, "file_duplicates": file_dupes,
                      "odoo_duplicates": odoo_dupes, "email_status": "not sent"}
            logger.info(f"Candidate {result['candidate_id']}: {'PASS' if ok else 'FAIL'} - {reason}")
            results.append(result)
        return results

    @keyword("Write Verdict File")
    def write_verdict_file(self, path, results, source=""):
        """For the backend: write the verdict of the first (single) candidate as JSON."""
        if not path or not results:
            return
        data = dict(results[0])
        data["source"] = str(source)
        data["candidate_id"] = int(data["candidate_id"] or 0)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

    @keyword("Email Candidates")
    def email_candidates(self, results, send="yes"):
        """Send each candidate a mail with the outcome of the checks."""
        import notifier
        for result in results:
            if str(send).lower() not in ("yes", "true", "1", "on"):
                result["email_status"] = "disabled"
                continue
            to = str(result.get("email") or "").strip()
            if not to:
                result["email_status"] = "no email address"
                continue
            subject, body = self._mail_text(result)
            outcome = notifier.send_plain_email([to], subject, body)
            status = outcome.get("status", "failed")
            result["email_status"] = status if status == "sent" else f"{status}: {outcome.get('detail', '')}"[:120]
            logger.info(f"Mail to {to}: {result['email_status']}")

    @keyword("Store Results In Spreadsheet")
    def store_results_in_spreadsheet(self, results, path=None):
        """Append one row per candidate to the results workbook (created on first use)."""
        from openpyxl import Workbook
        target = Path(path) if path else RESULTS_SHEET
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            wb = load_workbook(target)
            sheet = wb["Intake results"]
        else:
            wb = Workbook()
            sheet = wb.active
            sheet.title = "Intake results"
            sheet.append(SHEET_HEADERS)
            for col, width in zip("ABCDEFGHIJK", (20, 12, 24, 30, 16, 10, 60, 30, 18, 18, 30)):
                sheet.column_dimensions[col].width = width
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for r in results:
            sheet.append([now, r.get("candidate_id"), r.get("name"), r.get("email"), r.get("mobile"),
                          "PASS" if r.get("ok") else "FAIL", r.get("reason"),
                          ", ".join(r.get("missing_fields") or []),
                          ", ".join(str(d.get("user_id")) for d in r.get("file_duplicates") or []),
                          ", ".join(str(d.get("id")) for d in r.get("odoo_duplicates") or []),
                          r.get("email_status")])
        wb.save(target)
        wb.close()
        logger.info(f"Stored {len(results)} row(s) in {target}")
        return str(target)

    @staticmethod
    def _mail_text(result):
        name = (result.get("name") or "Candidate").strip()
        company = os.getenv("COMPANY_NAME", "Catnip Infotech")
        if result.get("ok"):
            return (f"{company}: your onboarding details are verified",
                    f"Dear {name},\n\nYour registration details were checked and everything required is present. "
                    f"HR will now review your documents and get back to you.\n\nRegards,\nHR Team, {company}")
        if result.get("missing_fields"):
            todo = "Please log in to Aarambh and complete these details: " + ", ".join(result["missing_fields"]) + "."
        else:
            # Never name other people's records in a candidate's mail.
            todo = "Our check found a possible duplicate record. HR will contact you to confirm your details."
        return (f"{company}: action needed on your onboarding details",
                f"Dear {name},\n\nWe checked your registration details and could not complete the verification.\n\n"
                f"{todo}\n\nRegards,\nHR Team, {company}")

    @keyword("Save Failure If Needed")
    def save_failure_if_needed(self, path, candidate_id, status, message):
        """Test teardown: if a step crashed before the verdict was written, record why."""
        if status != "FAIL" or not path or Path(path).exists():
            return
        result = {"ok": False, "reason": str(message), "candidate_id": int(candidate_id or 0), "source": "",
                  "missing_fields": [], "file_duplicates": [], "odoo_duplicates": []}
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(result, indent=2), encoding="utf-8")

    # ---------------- helpers ----------------
    @staticmethod
    def _dig(profile, path):
        """Value at 'section.field' in the nested profile (falls back to a flat 'field' for CSV files)."""
        node = profile
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node is None and isinstance(profile, dict):
            node = profile.get(path.split(".")[-1])
        return node

    @staticmethod
    def _has(value):
        return value is not None and str(value).strip() != ""

    @staticmethod
    def _profile(raw):
        try:
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def _read_xlsx(self, path):
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = wb["Candidates"] if "Candidates" in wb.sheetnames else wb.active
            it = sheet.iter_rows(values_only=True)
            header = [str(h or "").strip() for h in next(it, [])]
            rows = []
            for values in it:
                if not any(values):
                    continue
                row = dict(zip(header, values))
                row["profile"] = self._profile(row.get("profile_json"))
                rows.append(row)
            return rows
        finally:
            wb.close()

    def _read_csv(self, path):
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = []
            for row in csv.DictReader(handle):
                row = {k.strip(): v for k, v in row.items() if k}
                row["profile"] = self._profile(row.get("profile_json"))
                rows.append(row)
            return rows
