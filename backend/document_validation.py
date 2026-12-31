"""Compare Bedrock-extracted document fields with the candidate's saved profile."""
import difflib
import json
import os
import re
import hashlib
import logging
logger = logging.getLogger("aarambh.document_validation")


# Parts of the profile that are not compared with any document.
_PROFILE_KEYS_NOT_COMPARED = ("employment", "dpdp_consent")


def profile_fingerprint(profile: dict) -> str:
    """Hash of the registration details that validation compares with documents.
    The job position and consent record are left out, so changing only the
    job does not make an existing validation report out of date."""
    comparable = {k: v for k, v in profile.items() if k not in _PROFILE_KEYS_NOT_COMPARED}
    return hashlib.sha256(
        json.dumps(comparable, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def safe_error_message(exc: Exception) -> str:
    """Remove sensitive credential patterns before writing errors to logs."""
    message = str(exc)[:500]

    message = re.sub(
        r"AKIA[0-9A-Z]{16}",
        "[REDACTED_AWS_ACCESS_KEY]",
        message
    )

    message = re.sub(
        r"(?i)(secret|password|token|api_key)\s*[:=]\s*['\"]?[^,\s'\"]+",
        r"\1=[REDACTED]",
        message
    )

    return message
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import auth_core as core
import docs_core as docs
import excel_store as excel
from bedrock_extractor import extract_document, extract_combined_document

# Extracted field -> acceptable keys in the candidate profile.
FIELD_MAP = {
   "aadhaar": {
    "full_name": [
        "aadhaar_name",
        "name_as_on_aadhaar"
    ],
    "aadhaar_number": [
        "aadhaar_number",
        "aadhar_number",
        "aadhaar"
    ],
    "date_of_birth": [
        "date_of_birth",
        "dob",
        "birth_date"
    ],
},
  "pan": {
    "full_name": [
        "pan_name",
        "name_as_on_pan"
    ],
    "pan_number": [
        "pan_number",
        "pan"
    ],
    "date_of_birth": [
        "date_of_birth",
        "dob",
        "birth_date"
    ],
},
   "bank_proof": {
    "account_holder_name": [
        "account_holder_name",
        "account_name",
        "bank_account_name",
        "holder_name"
    ],
    "account_number": [
        "account_number",
        "bank_account_number",
        "account_no"
    ],
    "ifsc": [
        "ifsc",
        "ifsc_code"
    ],
    "bank_name": [
        "bank_name",
        "name_of_bank"
    ],
    "branch": [
        "branch",
        "branch_name",
        "bank_branch"
    ]
},
    "edu_10th": {
        "full_name": ["full_name"],
        "institution_name": ["institution_name"],
        "passing_year": ["passing_year"],
    },
    "edu_12th": {
        "full_name": ["full_name"],
        "institution_name": ["institution_name"],
        "passing_year": ["passing_year"],
    },
    "edu_degree": {
        "full_name": ["full_name"],
        "institution_name": ["institution_name"],
        "degree": ["degree"],
        "passing_year": ["passing_year"],
    },
    "experience": {
        "employee_name": ["employee_name", "full_name", "name", "candidate_name"],
        "employer_name": ["employer_name", "company_name", "organization"],
        "designation": ["designation", "job_title", "role"],
        "start_date": ["start_date", "date_of_joining"],
        "end_date": ["end_date", "last_working_date", "relieving_date"],
    },
}

def _norm_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())

def _flatten(obj: Any, prefix: str = "") -> dict:
    output = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            output[_norm_key(str(key))] = value
            output[_norm_key(path)] = value
            output.update(_flatten(value, path))
    elif isinstance(obj, list):
        for value in obj:
            output.update(_flatten(value, prefix))
    return output

def _candidate_lookup(profile: dict, keys: list[str]):
    flat = _flatten(profile)
    for key in keys:
        value = flat.get(_norm_key(key))
        if value not in (None, ""):
            return value
    # Compose the candidate's name when it is stored in separate form fields.
    if "full_name" in keys or "student_name" in keys or "employee_name" in keys:
        parts = []
        for key in ("first_name", "middle_name", "last_name"):
            value = flat.get(_norm_key(key))
            if value:
                parts.append(str(value).strip())
        if parts:
            return " ".join(parts)
    return None

def _value(field: Any):
    if isinstance(field, dict):
        return field.get("value"), float(field.get("confidence") or 0)
    return field, 0.5 if field not in (None, "") else 0


def _compare_normalize(value: Any, field: str) -> str:
    text = str(value or "").strip().lower()

    # Normalize dates into YYYY-MM-DD format
    if field in {"date_of_birth", "dob", "birth_date"}:
        date_formats = [
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%d-%m-%Y",
            "%Y/%m/%d",
            "%d.%m.%Y",
        ]

        for date_format in date_formats:
            try:
                return datetime.strptime(text, date_format).strftime("%Y-%m-%d")
            except ValueError:
                continue

        return re.sub(r"\s+", "", text)

    # Normalize identification numbers
    if field in {"aadhaar_number", "pan_number", "account_number", "ifsc", "roll_number"}:
        return re.sub(r"[^a-z0-9]", "", text)

    # Normalize names
    if field in {"full_name", "student_name", "employee_name", "account_holder_name"}:
        text = re.sub(r"^(mr|mrs|ms|miss|dr)\.?\s+", "", text)
        return re.sub(r"[^a-z]", "", text)

    return re.sub(r"\s+", "", text)


def _mask(value: Any, field: str):
    if value in (None, ""):
        return None
    raw = str(value)
    if field in {"aadhaar_number", "account_number"}:
        digits = re.sub(r"\D", "", raw)
        return ("X" * max(0, len(digits) - 4)) + digits[-4:] if digits else "****"
    if field == "pan_number" and len(raw) >= 4:
        return raw[:2] + "****" + raw[-4:]
    return raw

def _get_education_entry(profile: dict, doc_type: str):
    """
    Return only the education row relevant to the uploaded certificate.
    The registration form stores education as a list of objects with
    level/course/institution/year_of_passing keys.
    """
    education = profile.get("education", [])
    if not isinstance(education, list):
        return None

    rows = [item for item in education if isinstance(item, dict)]

    def level_text(item):
        return str(item.get("level") or "").strip().lower()

    if doc_type == "edu_10th":
        matches = [item for item in rows if "10th" in level_text(item) or "sslc" in level_text(item)]
        return matches[0] if matches else None

    if doc_type == "edu_12th":
        matches = [item for item in rows if "12th" in level_text(item) or "hsc" in level_text(item)]
        return matches[0] if matches else None

    if doc_type == "edu_degree":
        # Prefer a degree-level qualification, not the 10th/12th row.
        priorities = [
            ("doctorate", "ph.d", "phd"),
            ("master", "postgraduate"),
            ("bachelor", "undergraduate"),
            ("diploma",),
        ]
        for terms in priorities:
            matches = [
                item for item in rows
                if any(term in level_text(item) for term in terms)
                and "10th" not in level_text(item)
                and "12th" not in level_text(item)
                and "sslc" not in level_text(item)
                and "hsc" not in level_text(item)
            ]
            if matches:
                return matches[0]
        return None

    return None


def _education_candidate_value(profile: dict, doc_type: str, field: str):
    item = _get_education_entry(profile, doc_type)
    if not item:
        return None

    field_keys = {
        "institution_name": ("institution", "institution_name"),
        "passing_year": ("year_of_passing", "passing_year", "year"),
        "degree": ("course", "degree", "qualification"),
        "qualification": ("course", "degree", "qualification"),
    }
    for key in field_keys.get(field, ()):
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None

# Small spelling differences in free-text fields (school, university, bank branch ...) are
# accepted as a near match, with a note for HR. IDs, numbers, dates and personal names are
# NOT relaxed. Threshold: VALIDATION_FUZZY_THRESHOLD in .env (default 0.95; 1 turns it off).
_FUZZY_WORDS = ("institution", "school", "college", "university", "board", "branch", "bank_name")


def _near_match(left: str, right: str, field: str):
    """Return the similarity (0-1) if this field may be matched loosely and is close enough, else None."""
    if not any(w in field for w in _FUZZY_WORDS):
        return None
    try:
        limit = float(os.environ.get("VALIDATION_FUZZY_THRESHOLD", "0.95"))
    except ValueError:
        limit = 0.95
    if limit >= 1:
        return None
    a, b = re.sub(r"[^a-z0-9]", "", left), re.sub(r"[^a-z0-9]", "", right)
    if len(a) < 8 or not b:
        return None
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= limit else None


# Handwritten or dot-matrix digits that look alike. Used ONLY for a handwritten account number that differs from what
# the candidate typed in at most two digits, where each differing digit is either listed by the reader as another
# possible reading, or (when only ONE digit differs) is a look-alike pair. ACCOUNT_DIGIT_TOLERANCE=off turns it off.
_CONFUSABLE = {frozenset(p) for p in ("46", "17", "06", "09", "38", "49", "27", "56", "35", "13")}


def _digit_tolerant_match(left: str, right: str, raw_doc, handwritten_hint: bool = False) -> str | None:
    """left = what the candidate typed, right = what was read. Return a note when they are the same number
    apart from digits the reader flagged as ambiguous, else None."""
    if os.environ.get("ACCOUNT_DIGIT_TOLERANCE", "on").strip().lower() in ("off", "0", "false", "no"):
        return None
    handwritten = bool(isinstance(raw_doc, dict) and raw_doc.get("handwritten")) or handwritten_hint
    if not isinstance(raw_doc, dict) or not handwritten or len(left) != len(right) or len(left) < 8:
        return None
    diff = [i for i in range(len(left)) if left[i] != right[i]]
    if not diff or len(diff) > 2:
        return None
    alts = raw_doc.get("digit_alts") or {}
    for i in diff:
        by_reader = left[i] in (alts.get(str(i)) or [])
        by_shape = len(diff) == 1 and frozenset((left[i], right[i])) in _CONFUSABLE
        if not (by_reader or by_shape):
            return None
    spots = ", ".join("the last digit" if i == len(left) - 1 else f"digit {i + 1}" for i in diff)
    return (f"Handwritten account number: {spots} can be read two ways (it looks like {right[diff[0]]} or {left[diff[0]]}). "
            "Accepted because every other digit matches exactly.")


def compare_one_document(doc_type: str, extracted: dict, profile: dict, candidate_full_name: str | None = None) -> dict:
    expected = FIELD_MAP.get(doc_type, {})
    extracted_fields = extracted.get("fields", {})
    extracted_index = {_norm_key(k): v for k, v in extracted_fields.items()}
    result = {"document_type": doc_type, "status": "completed", "matched": [], "mismatched": [], "missing": [], "notes": extracted.get("notes", [])}

    for field, candidate_keys in expected.items():
        raw_doc = extracted_index.get(_norm_key(field))
        doc_value, confidence = _value(raw_doc)
        # Education documents use the candidate's own full name from the
        # dedicated Excel column. Avoid flattened profile lookup here because
        # nested emergency-contact names can overwrite a generic "full_name".
        if doc_type in {"edu_10th", "edu_12th", "edu_degree"}:
            if field == "full_name":
                candidate_value = candidate_full_name or profile.get("full_name")
            else:
                candidate_value = _education_candidate_value(profile, doc_type, field)
        else:
            candidate_value = _candidate_lookup(profile, candidate_keys)

        if doc_value in (None, ""):
            result["missing"].append({
                "field": field, "missing_from": "document",
                "candidate_value": _mask(candidate_value, field),
                "document_value": None, "confidence": confidence,
            })
            continue
        if candidate_value in (None, ""):
            result["missing"].append({
                "field": field, "missing_from": "candidate_profile",
                "candidate_value": None,
                "document_value": _mask(doc_value, field), "confidence": confidence,
            })
            continue

        left = _compare_normalize(candidate_value, field)
        right = _compare_normalize(doc_value, field)
        item = {
            "field": field,
            "candidate_value": _mask(candidate_value, field),
            "document_value": _mask(doc_value, field),
            "confidence": confidence,
        }
        alts = [_compare_normalize(a, field) for a in (raw_doc.get("alt_values") or [])] if isinstance(raw_doc, dict) else []
        if alts and left and left != right and left in alts:
            # Handwritten value read two ways; the candidate typed one of the readings.
            item["near_match"] = True
            _hit = next((a for a in (raw_doc.get("alt_values") or []) if _compare_normalize(a, field) == left), None)
            if _hit:
                item["document_value"] = _mask(_hit, field)  # show the value that was matched, not the other reading
            item["note"] = "Matches a value printed elsewhere in the document. HR should check the original document."
            result["matched"].append(item)
        elif field == "account_number" and left and confidence >= 0.60 and (_note := _digit_tolerant_match(left, right, raw_doc, "handwritten" in json.dumps(extracted, default=str).lower())):
            item["near_match"] = True
            item["note"] = _note
            result["matched"].append(item)
        elif confidence < 0.60:
            item["reason"] = "Low extraction confidence; HR review required."
            result["mismatched"].append(item)
        elif left and left == right:
            result["matched"].append(item)
        elif left and (near := _near_match(left, right, field)) is not None:
            item["near_match"] = True
            item["note"] = f"Spelling differs slightly ({near:.0%} similar). Accepted as a match; HR may confirm."
            result["matched"].append(item)
        else:
            result["mismatched"].append(item)

    result["summary"] = {
        "matched": len(result["matched"]),
        "mismatched": len(result["mismatched"]),
        "missing": len(result["missing"]),
    }
    return result

def init_db():
    with core.connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS document_validation_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                report_json TEXT NOT NULL
            )
        """)

def run_candidate_validation(user_id: int) -> dict:
    saved = excel.get_candidate_profile(user_id)
    if not saved or not isinstance(saved.get("profile"), dict):
        raise core.AuthError("Candidate registration profile was not found in Excel.", 404)

    profile = saved["profile"]
    uploaded = {item["key"]: item for item in docs.list_documents(user_id)}
    reports_by_type: dict[str, dict] = {}
    file_groups: dict[str, list[tuple[str, Path, str]]] = {}

    # Hash the stored bytes so identical files uploaded in several fields are processed once.
    for doc in docs.DOC_TYPES:
        doc_type = doc["key"]
        if doc_type not in uploaded:
            if doc.get("required"):
                reports_by_type[doc_type] = {
                    "document_type": doc_type, "status": "not_uploaded",
                    "matched": [], "mismatched": [],
                    "missing": [{"field": "document", "missing_from": "upload"}],
                    "summary": {"matched": 0, "mismatched": 0, "missing": 1},
                }
            continue
        found = docs.get_file(user_id, doc_type)
        if not found:
            reports_by_type[doc_type] = {
                "document_type": doc_type, "status": "file_unavailable",
                "matched": [], "mismatched": [],
                "missing": [{"field": "document_file", "missing_from": "storage"}],
                "summary": {"matched": 0, "mismatched":   0, "missing": 1},
            }
            continue
        path, mime, _filename = found
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        file_groups.setdefault(digest, []).append((doc_type, path, mime))

    for digest, group in file_groups.items():
        repeated_pdf = len(group) > 1 and all(path.suffix.lower() == ".pdf" for _, path, _ in group)
        try:
            if repeated_pdf:
                # Classify each page and extract each document type from the PDF once.
                combined = extract_combined_document(group[0][1])
                for doc_type, _path, _mime in group:
                    extracted = combined.get(doc_type)
                    if not extracted:
                        reports_by_type[doc_type] = {
                            "document_type": doc_type,
                            "status": "not_found_in_combined_pdf",
                            "matched": [], "mismatched": [],
                            "missing": [{
                                "field": "document_type", "missing_from": "combined_pdf",
                                "reason": "No page was confidently classified as this document type. HR should inspect the uploaded PDF.",
                            }],
                            "summary": {"matched": 0, "mismatched": 0, "missing": 1},
                            "notes": ["The same PDF was uploaded into multiple document fields and was processed once."],
                        }
                    else:
                        result = compare_one_document(
                            doc_type, extracted, profile,
                            candidate_full_name=saved.get("full_name"),
                        )
                        result["source_pages"] = extracted.get("source_pages", [])
                        page_numbers = extracted.get("source_pages", [])
                        result["notes"] = list(result.get("notes", [])) + [
                            "Combined-PDF classification was used. Source page(s): " + ", ".join(map(str, page_numbers)) + ". HR should inspect these pages."
                        ]
                        reports_by_type[doc_type] = result
            else:
                # Preserve the existing category-specific extraction for unique files.
                for doc_type, path, _mime in group:
                    extracted = extract_document(path, doc_type)
                    reports_by_type[doc_type] = compare_one_document(
                        doc_type, extracted, profile,
                        candidate_full_name=saved.get("full_name"),
                    )
        except Exception as exc:
            logger.error(
                "Document extraction failed | candidate_id=%s | file_sha256_prefix=%s | error_type=%s | error=%s",
                user_id, digest[:12], type(exc).__name__, safe_error_message(exc),
            )
            # A ValueError means the document itself is the problem (password-protected, wrong type, not JSON).
            # Anything else (AWS access, throttling, a code error) is OUR problem: the candidate is not blamed.
            kind = "document" if isinstance(exc, ValueError) else "system"
            for doc_type, _path, _mime in group:
                reports_by_type[doc_type] = {
                    "document_type": doc_type, "status": "extraction_failed", "error_kind": kind,
                    "error": ("Could not read this document." if kind == "document"
                              else "System error while reading this document, not the candidate's fault. Check the backend terminal."),
                    "matched": [], "mismatched": [],
                    "missing": [{"field": "document_fields", "missing_from": "extraction"}],
                    "summary": {"matched": 0, "mismatched": 0, "missing": 1},
                }

    reports = [reports_by_type[d["key"]] for d in docs.DOC_TYPES if d["key"] in reports_by_type]
    # HR can confirm a field the AI misread (after checking the original). Applies only to the same profile and file.
    try:
        import field_override
        field_override.apply(user_id, profile_fingerprint(profile), reports,
                             {dt: dg for dg, grp in file_groups.items() for dt, _p, _m in grp})
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.error("HR confirmation step failed | error_type=%s", type(exc).__name__)
    totals = {"matched": 0, "mismatched": 0, "missing": 0}
    for report in reports:
        for key in totals:
            totals[key] += report.get("summary", {}).get(key, 0)

    final = {
        "candidate_id": user_id,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "profile_fingerprint": profile_fingerprint(profile),
        "overall_status": "review_required" if totals["mismatched"] or totals["missing"] else "matched",
        "summary": totals,
        "documents": reports,
        "hr_note": "AI extraction and page classification are review aids, not identity verification. HR must inspect source documents before approval.",
    }
    # A field that is still wrong after the candidate's re-upload goes to HR for manual verification.
    try:
        import manual_review
        final["manual_review"] = manual_review.track(
            user_id, reports, {dt: dg for dg, grp in file_groups.items() for dt, _p, _m in grp})
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.error("Manual review step failed | error_type=%s", type(exc).__name__)
    # Step 5: CrewAI agents review the comparison for HR. Advisory only; never blocks validation.
    try:
        import discrepancy_crew
        final["ai_review"] = discrepancy_crew.review_report(final)
    except Exception as exc:  # noqa: BLE001
        logger.error("AI review step failed | error_type=%s", type(exc).__name__)
        final["ai_review"] = {"status": "failed", "detail": "The AI review step failed. The field comparison is unaffected."}
    #Step 6: report any mismatched/missing deails to the candidate by e-mail.
    try:
        import discrepancy_mailer
        final["candidate_mail"] = discrepancy_mailer.handle_report(final)
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        final["candidate_mail"] = {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"[:160]}
    # Step 7: everything matched -> verification report to the candidate, HR and IT (once per profile).
    try:
        import verification_report
        final["verification_report"] = verification_report.handle_matched(final)
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.error("Verification report step failed | error_type=%s", type(exc).__name__)
        final["verification_report"] = {"status": "failed"}
    # Step 8: everything matched -> ask HR to approve (or approve automatically if AUTO_APPROVE=on).
    try:
        import auto_onboarding
        final["auto_onboarding"] = auto_onboarding.run(user_id, final)
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.error("Auto onboarding step failed | error_type=%s", type(exc).__name__)
    with core.connect() as conn:
        conn.execute(
            "INSERT INTO document_validation_runs (user_id, created_at, report_json) VALUES (?, ?, ?)",
            (user_id, final["validated_at"], json.dumps(final, ensure_ascii=False)),
        )
    # Every validation run sends the candidate a fresh Robot Framework report.
    try:
        import report_jobs
        report_jobs.enqueue(user_id)
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.error("Report job not queued | error_type=%s", type(exc).__name__)
    return final

def get_latest_validation(user_id: int):
    with core.connect() as conn:
        row = conn.execute(
            "SELECT report_json FROM document_validation_runs WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return json.loads(row["report_json"]) if row else None
