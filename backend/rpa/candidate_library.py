"""Robot keywords: read real data and record checks. Personal data stays in this object."""
import json, re, sys
from pathlib import Path

from robot.api import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth_core as core  # noqa: E402


class candidate_library:
    ROBOT_LIBRARY_SCOPE = "GLOBAL"

    def __init__(self):
        self.data = {"candidate": {}, "documents": [], "hr": {}, "checks": []}

    def _check(self, name, result, note=""):
        self.data["checks"].append({"name": name, "result": result, "note": note})
        logger.info(f"{name}: {result}")

    def get_candidate_details(self, candidate_id):
        with core.connect() as c:
            u = c.execute("SELECT id, full_name, email, mobile, created_at FROM users WHERE id=? AND role='candidate'",
                          (int(candidate_id),)).fetchone()
        if not u:
            raise AssertionError("Candidate data not found.")
        self.data["candidate"] = dict(u)
        self.data["personal"] = self._personal(u["id"])

    def _personal(self, user_id):
        """Registration details from the saved profile. Missing values stay blank."""
        import assignment_core
        import excel_store
        flat = {}

        def walk(node):
            for key, value in node.items():
                if isinstance(value, dict):
                    walk(value)
                elif value:
                    flat.setdefault(key.lower().replace("_", ""), value)

        walk((excel_store.get_candidate_profile(user_id) or {}).get("profile") or {})
        try:
            joining = (assignment_core.get(user_id) or {}).get("joining_date")
        except Exception:  # optional detail: a missing value must not stop the report
            joining = None
        first = lambda *keys: next((flat[k] for k in keys if k in flat), None)
        return {"Gender": first("gender"), "Date of Birth": first("dateofbirth", "dob"),
                "Marital Status": first("maritalstatus"),
                "Father / Spouse Name": first("fathername", "fatherorspousename", "fatherspousename", "spousename"),
                "Date of Joining": joining}

    def validate_mandatory_details(self):
        for key in ("full_name", "email", "mobile"):
            self._check(f"Mandatory: {key}", "Passed" if self.data["candidate"].get(key) else "Missing")

    def validate_email_and_phone_format(self):
        c = self.data["candidate"]
        self._check("Email format", "Passed" if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", c["email"] or "") else "Failed")
        self._check("Phone format", "Passed" if re.fullmatch(r"(\+91)?[6-9]\d{9}", (c["mobile"] or "").replace(" ", "")) else "Failed")

    def get_extracted_document_details(self):
        with core.connect() as c:
            row = c.execute("SELECT report_json FROM document_validation_runs WHERE user_id=? ORDER BY id DESC LIMIT 1",
                            (self.data["candidate"]["id"],)).fetchone()
        if not row:
            raise AssertionError("Document extraction not found. Run Validate documents first.")
        self.data["documents"] = json.loads(row["report_json"]).get("documents", [])

    def compare_candidate_and_document_fields(self):
        for d in self.data["documents"]:
            for kind, result in (("matched", "Passed"), ("mismatched", "Failed"), ("missing", "Missing")):
                for item in d.get(kind, []):
                    self._check(f"{d.get('document_type')}: {item.get('field')}", result, str(item.get("reason") or ""))

    def validate_document_status(self):
        for d in self.data["documents"]:
            status = d.get("status")
            result = "Passed" if status == "completed" else "Missing" if status == "not_uploaded" else "Failed"
            self._check(f"Document: {d.get('document_type')}", result, str(status))

    def get_hr_approval_status(self):
        """Read only. The robot never decides."""
        with core.connect() as c:
            row = c.execute("SELECT decision, reason, reviewed_at FROM hr_decisions WHERE candidate_id=? ORDER BY id DESC LIMIT 1",
                            (self.data["candidate"]["id"],)).fetchone()
        self.data["hr"] = dict(row) if row else {}

    def get_report_data(self):
        return self.data
