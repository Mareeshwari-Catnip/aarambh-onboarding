"""Diagnostic: why does the account number not match? Prints structure only, last 4 digits at most.
Run from the backend folder:  .\venv\Scripts\python.exe debug_validate.py 4
"""
import json
import re
import sys

from dotenv import load_dotenv

load_dotenv()

import docs_core as docs          # noqa: E402
import excel_store as excel       # noqa: E402
import document_validation as dv  # noqa: E402
from bedrock_extractor import extract_document  # noqa: E402


def last4(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return ("X" * max(0, len(digits) - 4)) + digits[-4:] if digits else "(none)"


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    print("document_validation file:", dv.__file__)
    found = docs.get_file(uid, "bank_proof")
    if not found:
        print("No bank_proof file for this candidate.")
        return
    path = found[0]
    print("bank proof file:", path.name)

    extracted = extract_document(path, "bank_proof")
    print("\nextracted keys:", sorted(extracted.keys()))
    notes = extracted.get("notes")
    print("notes type:", type(notes).__name__, "| contains 'handwritten':", "handwritten" in json.dumps(notes, default=str).lower())
    print("'handwritten' anywhere in result:", "handwritten" in json.dumps(extracted, default=str).lower())

    fields = extracted.get("fields", {})
    raw = {re.sub(r"[^a-z0-9]", "", k.lower()): v for k, v in fields.items()}.get("accountnumber")
    print("\naccount_number field type:", type(raw).__name__)
    if isinstance(raw, dict):
        print("  keys:", sorted(raw.keys()))
        print("  value (last 4):", last4(raw.get("value")), "| confidence:", raw.get("confidence"))
        print("  handwritten flag:", raw.get("handwritten"), "| has digit_alts:", bool(raw.get("digit_alts")), "| alt_values:", len(raw.get("alt_values") or []))

    saved = excel.get_candidate_profile(uid)
    profile = saved["profile"]
    result = dv.compare_one_document("bank_proof", extracted, profile, candidate_full_name=saved.get("full_name"))
    for bucket in ("matched", "mismatched", "missing"):
        for item in result[bucket]:
            if item["field"] == "account_number":
                print(f"\nRESULT for account_number: {bucket.upper()}")
                print("  candidate:", item.get("candidate_value"), "| document:", item.get("document_value"))
                print("  note:", item.get("note"), "| reason:", item.get("reason"))

    cand = dv._candidate_lookup(profile, ["account_number", "bank_account_number", "account_no"])
    left = dv._compare_normalize(cand, "account_number")
    right = dv._compare_normalize((raw or {}).get("value") if isinstance(raw, dict) else raw, "account_number")
    diff = [i for i in range(min(len(left), len(right))) if left[i] != right[i]]
    print("\nlengths typed/read:", len(left), len(right), "| differing positions:", len(diff))
    if len(diff) == 1 and len(left) == len(right):
        print("differing pair:", left[diff[0]], right[diff[0]], "| in _CONFUSABLE:", frozenset((left[diff[0]], right[diff[0]])) in dv._CONFUSABLE)


if __name__ == "__main__":
    main()
