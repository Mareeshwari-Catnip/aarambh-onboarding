
import json
import threading
from pathlib import Path
from datetime import datetime, timezone

from openpyxl import Workbook, load_workbook

# Excel file location
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXCEL_FILE = DATA_DIR / "candidate_registrations.xlsx"

# Prevent simultaneous workbook access in this process
_excel_lock = threading.Lock()

HEADERS = [
    "user_id",
    "full_name",
    "email",
    "mobile",
    "profile_json",
    "consent_notice_version",
    "consent_given_at",
    "created_at",
    "updated_at",
]


def _ensure_workbook():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not EXCEL_FILE.exists():
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Candidates"
        sheet.append(HEADERS)
        workbook.save(EXCEL_FILE)
        workbook.close()


def save_candidate_profile(
    user_id: int,
    profile: dict,
    full_name: str,
    email: str,
    mobile: str,
    consent_notice_version: str,
    consent_given_at: str,
) -> str:
    """Insert or update a candidate's registration profile."""

    with _excel_lock:
        _ensure_workbook()

        workbook = load_workbook(EXCEL_FILE)
        sheet = workbook["Candidates"]

        now = datetime.now(timezone.utc).isoformat()
        existing_row = None

        for row in range(2, sheet.max_row + 1):
            if sheet.cell(row, 1).value == user_id:
                existing_row = row
                break

        if existing_row is None:
            target_row = sheet.max_row + 1
            created_at = now
        else:
            target_row = existing_row
            created_at = sheet.cell(target_row, 8).value or now

        values = [
            user_id,
            full_name,
            email,
            mobile,
            json.dumps(profile, ensure_ascii=False),
            consent_notice_version,
            consent_given_at,
            created_at,
            now,
        ]

        for column, value in enumerate(values, start=1):
            sheet.cell(target_row, column).value = value

        workbook.save(EXCEL_FILE)
        workbook.close()

        return now


def get_candidate_profile(user_id: int):
    """Retrieve a candidate's saved profile from Excel."""

    with _excel_lock:
        if not EXCEL_FILE.exists():
            return None

        workbook = load_workbook(EXCEL_FILE, read_only=True, data_only=True)
        sheet = workbook["Candidates"]

        try:
            for row in sheet.iter_rows(min_row=2, values_only=True):
                if row[0] == user_id:
                    return {
                        "full_name": row[1],
                        "profile": json.loads(row[4]),
                        "updated_at": row[8],
                    }
            return None
        finally:
            workbook.close()
