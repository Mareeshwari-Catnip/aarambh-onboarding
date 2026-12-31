r"""Test: can Amazon Textract read the handwritten account number better?
Prints only the last 4 digits, the confidence, and HOW MANY digits differ from what the candidate typed.
Run from the backend folder:
    .\venv\Scripts\python.exe check_textract.py 4
"""
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import boto3  # noqa: E402

import docs_core as docs          # noqa: E402
import excel_store as excel       # noqa: E402
import document_validation as dv  # noqa: E402


def last4(digits):
    return ("X" * max(0, len(digits) - 4)) + digits[-4:] if digits else "(none)"


def scan(client, label, data, typed):
    print(f"\n--- {label} ---")
    try:
        resp = client.detect_document_text(Document={"Bytes": data})
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
        print("Textract call failed:", code)
        return
    found = 0
    for block in resp.get("Blocks", []):
        if block.get("BlockType") not in ("WORD", "LINE"):
            continue
        digits = re.sub(r"\D", "", block.get("Text", ""))
        if len(digits) < 9:
            continue
        found += 1
        info = f"{block['BlockType']:4} | {block.get('TextType', '?'):11} | confidence {block.get('Confidence', 0):.0f}% | {last4(digits)} ({len(digits)} digits)"
        if typed and len(digits) == len(typed):
            diff = [i + 1 for i in range(len(typed)) if typed[i] != digits[i]]
            info += f" | differs from typed in {len(diff)} position(s): {diff}"
        print(" ", info)
    if not found:
        print("  no block with 9+ digits found")


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
    print("Textract region:", region)
    saved = excel.get_candidate_profile(uid)
    cand = dv._candidate_lookup(saved["profile"], ["account_number", "bank_account_number", "account_no"])
    typed = dv._compare_normalize(cand, "account_number")
    print("typed number length:", len(typed), "| last 4:", last4(typed))

    client = boto3.client("textract", region_name=region)
    found = docs.get_file(uid, "bank_proof")
    if found and found[0].suffix.lower() in (".jpg", ".jpeg", ".png"):
        scan(client, "full page", found[0].read_bytes(), typed)
    crop = Path("uploads") / str(uid) / "account_crop_debug.jpg"
    if crop.exists():
        scan(client, "zoomed crop (from check_account.py)", crop.read_bytes(), typed)
    else:
        print("\n(no zoomed crop yet; run check_account.py 4 first to create it)")


if __name__ == "__main__":
    main()
