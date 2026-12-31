"""AWS Bedrock + LangChain document extraction for Aarambh.

Expected environment variables in backend/.env:
    AWS_ACCESS_KEY_ID
    AWS_SECRET_ACCESS_KEY
    AWS_REGION
    BEDROCK_MODEL_ID

Public function used by document_validation.py:
    extract_document(file_path, doc_type) -> dict

The function returns a JSON-compatible object with canonical field names,
values, confidence scores, and notes. It does not log document contents.
"""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import HumanMessage

try:
    import fitz  # PyMuPDF
except ImportError:  # Gives a clearer error only when a PDF is processed.
    fitz = None

try:
    from PIL import Image
except ImportError:
    Image = None

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")

AWS_REGION = os.getenv("AWS_REGION", "ap-southeast-2").strip()
BEDROCK_MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "").strip()

# Canonical keys are deliberately consistent with document_validation.py.
DOCUMENT_FIELDS: dict[str, list[str]] = {
    "aadhaar": ["full_name", "aadhaar_number", "date_of_birth", "gender", "address"],
    "pan": ["full_name", "pan_number", "father_name", "date_of_birth"],
    "bank_proof": ["account_holder_name", "account_number", "ifsc", "bank_name", "branch"],
   "edu_10th": [
    "full_name",
    "board",
    "institution_name",
    "passing_year",
    "percentage"
],

"edu_12th": [
    "full_name",
    "board",
    "institution_name",
    "passing_year",
    "percentage"
],
    "edu_degree": ["full_name", "institution_name", "university", "degree", "specialization", "passing_year", "percentage", "registration_number"],
    "experience": ["full_name", "employer_name", "designation", "start_date", "end_date", "employee_id"],
}

DOC_TYPE_ALIASES = {
    "aadhar": "aadhaar",
    "aadhaar_card": "aadhaar",
    "pan_card": "pan",
    "bank": "bank_proof",
    "bank_statement": "bank_proof",
    "10th": "edu_10th",
    "sslc": "edu_10th",
    "12th": "edu_12th",
    "hsc": "edu_12th",
    "degree": "edu_degree",
    "education": "edu_degree",
    "experience_letter": "experience",
}


def _get_model() -> ChatBedrockConverse:
    """Create the LangChain model lazily, so API startup works before config checks."""
    load_dotenv(BACKEND_DIR / ".env", override=False)

    access_key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
    region = os.getenv("AWS_REGION", AWS_REGION).strip()
    model_id = os.getenv("BEDROCK_MODEL_ID", BEDROCK_MODEL_ID).strip()

    if not access_key or not secret_key:
        raise RuntimeError(
            "AWS credentials are missing. Set AWS_ACCESS_KEY_ID and "
            "AWS_SECRET_ACCESS_KEY in backend/.env."
        )
    if not region:
        raise RuntimeError("AWS_REGION is missing in backend/.env.")
    if not model_id:
        raise RuntimeError("BEDROCK_MODEL_ID is missing in backend/.env.")

    # ChatBedrockConverse reads the standard AWS credential environment
    # variables. Do not pass or print the secret values in application code.
    return ChatBedrockConverse(
        model=model_id,
        region_name=region,
        temperature=0,
        max_tokens=2500,
    )


def _normalise_doc_type(doc_type: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", str(doc_type).strip().lower()).strip("_")
    key = DOC_TYPE_ALIASES.get(key, key)
    if key not in DOCUMENT_FIELDS:
        raise ValueError(f"Unsupported document type: {doc_type}")
    return key


def _image_to_jpeg_bytes(raw: bytes, max_dimension: int = 1800) -> bytes:
    if Image is None:
        return raw
    from io import BytesIO

    with Image.open(BytesIO(raw)) as image:
        image = image.convert("RGB")
        image.thumbnail((max_dimension, max_dimension))
        output = BytesIO()
        image.save(output, format="JPEG", quality=88, optimize=True)
        return output.getvalue()


def _read_document(file_path: Path) -> tuple[str, list[tuple[bytes, str]]]:
    """Return extracted PDF text plus up to three page images, or one image."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        if fitz is None:
            raise RuntimeError("PyMuPDF is required to read PDF files. Install pymupdf.")
        text_parts: list[str] = []
        page_images: list[tuple[bytes, str]] = []
        with fitz.open(file_path) as pdf:
            if pdf.is_encrypted:
                raise ValueError("The uploaded PDF is password-protected.")
            for page_index, page in enumerate(pdf):
                page_text = page.get_text("text").strip()
                if page_text:
                    text_parts.append(f"--- PDF page {page_index + 1} ---\n{page_text}")
                # Render first three pages as visual evidence. This also supports
                # scanned PDFs and handwritten/positioned fields.
                if page_index < 3:
                    pix = page.get_pixmap(matrix=fitz.Matrix(3.0, 3.0), alpha=False)
                    png_bytes = pix.tobytes("png")
                    page_images.append((_image_to_jpeg_bytes(png_bytes), "image/jpeg"))
        return "\n\n".join(text_parts), page_images

    if suffix in {".jpg", ".jpeg", ".png"}:
        raw = file_path.read_bytes()
        return "", [(_image_to_jpeg_bytes(raw), "image/jpeg")]

    raise ValueError("Unsupported file type. Upload a PDF, JPG, or PNG document.")


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content)


def _parse_json_response(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Recover a JSON object if the model added a short explanation around it.
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("Bedrock did not return valid JSON for this document.")
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Bedrock returned an unexpected JSON structure.")
    return parsed


def extract_document(file_path: str | Path, doc_type: str) -> dict[str, Any]:
    """Extract fields from one uploaded candidate document using Bedrock.

    Args:
        file_path: Local path returned by docs_core.get_file().
        doc_type: One of aadhaar, pan, bank_proof, edu_10th, edu_12th,
                  edu_degree, or experience.

    Returns:
        {"document_type": ..., "fields": {canonical_key: {
            "value": ..., "confidence": 0.0-1.0}}, "notes": [...]}
    """
    path = Path(file_path).resolve()
    if not path.is_file():
        raise FileNotFoundError("The uploaded document file could not be found.")

    canonical_type = _normalise_doc_type(doc_type)
    allowed_fields = DOCUMENT_FIELDS[canonical_type]
    extracted_text, images = _read_document(path)
    doc_specific_instruction = ""

    if canonical_type == "pan":
        doc_specific_instruction = """
PAN-SPECIFIC EXTRACTION RULES:

1. Read the value printed against the "Name" field on the PAN card.
2. Return this value under the canonical key "full_name".
3. Do not extract the Father's Name as the cardholder's name.
4. Do not extract an emergency contact name, nominee name, or guardian name.
5. Do not use candidate registration form values.
6. If the PAN card's Name field is unclear or missing, return null.
"""
    elif canonical_type == "aadhaar":
     doc_specific_instruction = """
AADHAAR NUMBER EXTRACTION - STRICT RULES:

1. Read the 12-digit Aadhaar number directly from the Aadhaar document.
2. Examine every digit individually, from left to right.
3. Pay special attention to visually similar digits such as 1 and 8,
   0 and 6, and 3 and 8.
4. Do not use the candidate registration value to guess or correct digits.
5. Do not change a digit just to make it match the registration form.
6. Remove spaces between digit groups.
7. Return exactly 12 digits only when all digits are clearly readable.
8. If any digit is uncertain, return null for aadhaar_number
   and explain the uncertainty in notes.
"""
    elif canonical_type == "bank_proof":
        doc_specific_instruction = """
BANK PASSBOOK / BANK PROOF EXTRACTION RULES:

IMPORTANT:
Extract each field independently. Never use the value of one
field as the value of another field.

1. ACCOUNT HOLDER NAME:
   - Find the actual account holder/customer name.
   - Look for labels such as Account Holder, Customer Name,
     Name of Account Holder, or the printed customer name.
   - The name may appear in the centre of the passbook page.
   - Do not extract the bank name, branch name, nominee name,
     guardian name, or bank employee name.
   - Never return an account number as a person's name.
   -The account name is given as bold of the passbook center 
2. ACCOUNT NUMBER:
   - Find labels such as Account No, A/c No,
     Account Number, or Savings Account Number.
   - Extract only the digits belonging to this field.
   - Preserve every digit in the correct order.
   - Remove spaces between digit groups.
   - Do not confuse it with CIF, Customer ID, IFSC,
     MICR, mobile number, or transaction number.
   - Do not assume a fixed account-number length.
   - Never guess missing digits.

3. BANK NAME:
   - Read the official bank name from the heading,
     logo, or printed bank information.
   - Do not return the branch name as the bank name.

4. BRANCH:
   - Look for labels such as Branch, Branch Name,
     Branch Office, or Home Branch.
   - Extract the actual branch name.
   - If a branch address is printed, include it in notes
     or use it to clarify the branch location.
   - Do not substitute the account holder's address.
   - Do not invent a branch name.

5. IFSC:
   - Look for the label IFSC or IFSC Code.
   - Extract exactly 11 characters when clearly visible.
   - The first four characters are letters.
   - The fifth character is 0.
   - The remaining six characters are alphanumeric.
   - Convert letters to uppercase.
   - Do not confuse IFSC with MICR or account number.
   - Never generate or guess an IFSC from memory.
   - If not printed or not readable, return null.

6. CROSS-CHECK:
   - Check that account_holder_name contains a person's name,
     not a number or bank name.
   - Check that account_number contains only digits.
   - Check that IFSC follows the 11-character format.
   - Check that branch contains a branch name, not an IFSC.
   - If fields cannot be identified confidently, return null
     and explain the uncertainty in notes.
7. IGNORE UNRELATED PASSBOOK INFORMATION:
   - Do not use transaction descriptions, debit entries,
     credit entries, balances, or transaction dates
     to identify the five requested fields.
   - Do not mistake CIF number, customer ID, cheque number,
     or transaction reference for account number.
   - Give priority to the account information section
     and customer details section.

8. FIELD LOCATION:
   - Identify the label associated with each value.
   - Use nearby labels and document layout to determine
     which value belongs to which field.
   - The account holder's name may be printed in bold
     or in a prominent section of the passbook.
   - Do not select a value merely because it appears
     near another matching field.

9. MULTIPLE VALUES:
   - If multiple possible account numbers or names appear,
     identify the one explicitly associated with the account.
   - If the correct value cannot be distinguished,
     return null instead of choosing randomly.
Return only the requested canonical fields.
"""
    elif canonical_type in {"edu_10th", "edu_12th", "edu_degree"}:
        doc_specific_instruction = """
EDUCATION CERTIFICATE EXTRACTION RULES:

1. Extract the student's own full name only.

2. Look specifically for labels such as:
   - Name of the Candidate
   - Student Name
   - Candidate Name
   - Name of the Student

3. Do not extract names belonging to:
   - Emergency contacts
   - Father or mother
   - Guardian
   - School correspondent
   - Principal or headmaster
   - Teachers or school staff

4. Never use the emergency contact's name as the student's name.

5. Extract the name exactly as printed. Do not use the
   candidate registration form to guess the name.

6. For passing_year, extract the actual examination
   passing year. Do not use the admission year,
   academic session start year, or certificate issue date.

7. Extract the institution name, board, and percentage
   only when they are visibly available.

8. If the student's name cannot be identified confidently,
   return null and explain the uncertainty.

9. Do not extract roll numbers or registration numbers.
STUDENT NAME:
- Find the field labelled NAME OF THE CANDIDATE.
- Extract the candidate's own name from this field.
- Never extract emergency contact, father, mother,
  guardian, or correspondent names as the student name.
- Compare this extracted name with the full_name
  provided in the candidate onboarding registration.
- Do not replace the document name with the onboarding name.

EXAMINATION YEAR:
- Extract the actual examination passing year.
- Look for Examination Year, Year of Passing,
  Examination Session, or equivalent information.
- Do not use admission year or certificate issue date.
- If the examination year is unclear, return null.
"""
    prompt = f"""You are a careful document data-extraction assistant for an HR onboarding workflow.
Document category: {canonical_type}

{doc_specific_instruction}

Extract only information visibly present in this document. Do not guess, infer,
complete, or fabricate missing values. Preserve names and identifiers exactly as
printed, except remove obvious visual spacing in identifiers when appropriate.
For handwritten text, transcribe only when reasonably legible. If uncertain,
return null and explain the uncertainty in notes.

Return exactly one JSON object with this schema:
{{
  "document_type": "{canonical_type}",
  "fields": {{
    "canonical_field_name": {{"value": "string or null", "confidence": 0.0}}
  }},
  "notes": ["short extraction notes"]
}}

Use ONLY these canonical field names for this document type:
{json.dumps(allowed_fields)}

Include every listed key in fields, even if its value is null. Confidence must be
between 0 and 1. A value should be null when absent or unreadable. Do not include
Markdown fences or text outside the JSON object.

Important privacy instruction: extract only the listed fields. Do not include
full document text, unrelated personal information, or extra sensitive data.
"""

    message_content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if extracted_text:
        message_content.append({
            "type": "text",
            "text": "Selectable text extracted from the PDF (use the page images too):\n" + extracted_text[:24000],
        })
    for image_bytes, mime_type in images:
        message_content.append({
            "type": "image",
            "base64": base64.b64encode(image_bytes).decode("ascii"),
            "mime_type": mime_type,
        })

    response = _get_model().invoke([HumanMessage(content=message_content)])
    result = _parse_json_response(_message_text(response.content))

    raw_fields = result.get("fields", {})
    if not isinstance(raw_fields, dict):
        raw_fields = {}

    # Enforce a stable output shape for the comparison module.
    clean_fields: dict[str, dict[str, Any]] = {}
    for field_name in allowed_fields:
        item = raw_fields.get(field_name)
        if isinstance(item, dict):
            value = item.get("value")
            confidence = item.get("confidence", 0.0)
        else:
            value = item
            confidence = 0.0 if item in (None, "") else 0.65
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        if value is not None:
            value = str(value).strip() or None
        clean_fields[field_name] = {"value": value, "confidence": confidence}
          # Handwritten account number: zoomed majority read (account_number_check.py).
    extra_note = None
    if canonical_type == "bank_proof" and isinstance(clean_fields.get("account_number"), dict):
        try:
            import account_number_check
            clean_fields["account_number"], extra_note = account_number_check.refine(path, clean_fields["account_number"])
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("aarambh.bedrock").error("Account number re-read failed | error_type=%s", type(exc).__name__)
        if canonical_type == "bank_proof":
            try:
                 import bank_crosscheck
                 clean_fields, _bn = bank_crosscheck.refine(file_path, clean_fields)
                 if _bn:
                   extra_note = (str(extra_note) + " " + _bn) if extra_note else _bn
            except Exception:  # noqa: BLE001
             pass
    notes = result.get("notes", [])
    if not isinstance(notes, list):
        notes = [str(notes)] if notes else []
    if extra_note:
        notes = list(notes) + [str(extra_note)]
    return {
        "document_type": canonical_type,
        "fields": clean_fields,
        "notes": [str(note)[:500] for note in notes[:10]],
    }
    


# Compatibility alias in case the validation module uses this function name.
extract_document_from_file = extract_document


def _load_pdf_pages(path: Path, max_pages: int) -> list[dict[str, Any]]:
    """Render every page of a PDF: selectable text plus a JPEG image (PyMuPDF + Pillow)."""
    pages: list[dict[str, Any]] = []
    with fitz.open(path) as pdf:
        if pdf.is_encrypted:
            raise ValueError("The uploaded PDF is password-protected.")
        page_count = len(pdf)
        if page_count == 0:
            raise ValueError("The uploaded PDF has no pages.")
        if page_count > max_pages:
            raise ValueError(f"Combined PDF has {page_count} pages. Current AI processing limit is {max_pages} pages.")
        for page_index, page in enumerate(pdf):
            pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), alpha=False)
            pages.append({
                "index": page_index,
                "text": page.get_text("text").strip(),
                "image": _image_to_jpeg_bytes(pix.tobytes("png")),
            })
    return pages


def _classify_page(model, page_index: int, page_text: str, page_image: bytes) -> dict[str, Any]:
    """One Bedrock call: which document is on this page, and its fields."""
    type_names = ", ".join(DOCUMENT_FIELDS.keys())
    prompt = f'''You classify and extract Indian HR onboarding documents.
This is page {page_index + 1} of a combined PDF.
Identify the single best document category visible on THIS page from:
{type_names}
If blank, unrelated, or uncertain, set document_type to "unknown".
For the selected category, extract only its canonical fields below. Use null for
fields not visible. Never guess or use candidate registration details. Preserve
printed values faithfully. Extract handwriting only when legible. Confidence 0-1.
Allowed fields by category:
{json.dumps(DOCUMENT_FIELDS, ensure_ascii=False)}
Selectable text from this page (may be empty):
{page_text[:10000]}
Return ONLY JSON:
{{"document_type":"allowed category or unknown","fields":{{"field_name":{{"value":"string or null","confidence":0.0}}}},"notes":["brief notes"]}}
Do not include full page text or unrelated personal information.'''
    content = [
        {"type": "text", "text": prompt},
        {"type": "image", "base64": base64.b64encode(page_image).decode("ascii"), "mime_type": "image/jpeg"},
    ]
    response = model.invoke([HumanMessage(content=content)])
    return _parse_json_response(_message_text(response.content))


def _merge_page_result(combined: dict[str, dict[str, Any]], parsed: dict[str, Any], page_index: int) -> None:
    """Add one classified page to the per-document-type result."""
    doc_type = str(parsed.get("document_type", "unknown")).strip().lower()
    if doc_type not in DOCUMENT_FIELDS:
        return

    raw_fields = parsed.get("fields", {})
    if not isinstance(raw_fields, dict):
        raw_fields = {}
    target = combined.setdefault(doc_type, {
        "document_type": doc_type, "fields": {}, "notes": [], "source_pages": []
    })
    target["source_pages"].append(page_index + 1)
    notes = parsed.get("notes", [])
    if isinstance(notes, list):
        target["notes"].extend(str(note)[:300] for note in notes[:3])

    # Merge fields across pages of the same document; retain the clearest value.
    for field_name in DOCUMENT_FIELDS[doc_type]:
        item = raw_fields.get(field_name)
        if isinstance(item, dict):
            value = item.get("value")
            try:
                confidence = float(item.get("confidence", 0.0))
            except (TypeError, ValueError):
                confidence = 0.0
        else:
            value = item
            confidence = 0.0 if item in (None, "") else 0.5
        confidence = max(0.0, min(1.0, confidence))
        value = str(value).strip() or None if value is not None else None
        previous = target["fields"].get(field_name)
        if value and (not previous or confidence > previous.get("confidence", 0.0)):
            target["fields"][field_name] = {"value": value, "confidence": confidence}


def _finalize_combined(combined: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    for doc_type, result in combined.items():
        for field_name in DOCUMENT_FIELDS[doc_type]:
            result["fields"].setdefault(field_name, {"value": None, "confidence": 0.0})
        result["notes"] = result["notes"][:10]
    return combined


def extract_combined_document(file_path: str | Path, max_pages: int = 30) -> dict[str, dict[str, Any]]:
    """Classify and extract every page of a combined onboarding PDF.

    One Bedrock request is made per page. Pages are processed in parallel by the
    LangGraph pipeline in combined_graph.py (falls back to a plain loop if LangGraph
    is not installed). The result has the same structure as extract_document(),
    keyed by detected document type, plus source_pages.
    """
    path = Path(file_path).resolve()
    if not path.is_file():
        raise FileNotFoundError("The uploaded combined PDF could not be found.")
    if path.suffix.lower() != ".pdf":
        raise ValueError("Combined-document processing currently supports PDF files only.")
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to read PDF files. Install pymupdf.")

    pages = _load_pdf_pages(path, max_pages)
    model = _get_model()

    def classify(page: dict[str, Any]) -> dict[str, Any]:
        return _classify_page(model, page["index"], page["text"], page["image"])

    try:
        from combined_graph import run_page_graph
    except ImportError:
        run_page_graph = None

    if run_page_graph is not None:
        classified = run_page_graph(pages, classify)
    else:
        classified = [(page["index"], classify(page)) for page in pages]

    combined: dict[str, dict[str, Any]] = {}
    for page_index, parsed in classified:
        _merge_page_result(combined, parsed, page_index)
    return _finalize_combined(combined)
