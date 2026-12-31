"""Diagnose the handwritten account number read for one candidate.   python check_account.py <candidate_id>
Shows each step and the real error if a step fails. Prints no account number in full: only the last 4 digits."""
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent / ".env")
import os
import docs_core as docs
import account_number_check as a


def last4(v):
    v = "".join(ch for ch in str(v) if ch.isdigit())
    return ("X" * max(0, len(v) - 4)) + v[-4:]


cid = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if len(sys.argv) > 2:                      # test another model without touching .env:  python check_account.py 4 <model id>
    os.environ["BEDROCK_HANDWRITING_MODEL_ID"] = sys.argv[2]
    print("Testing model:", sys.argv[2])
print("ACCOUNT_REREAD enabled:", a.enabled(), "| ACCOUNT_CROP:", os.getenv("ACCOUNT_CROP", "on"),
      "| model set:", bool(os.getenv("BEDROCK_HANDWRITING_MODEL_ID") or os.getenv("BEDROCK_MODEL_ID")),
      "| handwriting model separate:", bool(os.getenv("BEDROCK_HANDWRITING_MODEL_ID")))
found = docs.get_file(cid, "bank_proof")
if not found:
    sys.exit("No bank proof uploaded for this candidate.")
path = Path(found[0])
print("File:", path.name)

print("\n1) Locate the number")
try:
    loc = a._locate(path)
    print("   box:", loc)
except Exception as exc:
    print("   FAILED:", type(exc).__name__, exc)
    loc = None
if loc:
    crop = a._crop_image(path, 0)
    if crop:
        out = path.parent / "account_crop_debug.jpg"
        out.write_bytes(crop)
        print("   zoomed picture saved:", out, " (open it: do you see only the digits?)")
    else:
        print("   crop could not be made")

print("\n2) Read the digits (3 pictures)")
for v in range(3):
    try:
        text = a._ask_model(path, v)
        r = a.reread(path, v)
        print(f"   read {v + 1}:", None if not r else (last4(r['value']), "handwritten" if r['handwritten'] else "printed",
              "alts at positions", [i + 1 for i, x in enumerate(r['alts']) if x]))
        if not r:
            print("   raw model reply:", text[:300].replace("\n", " "))
    except Exception as exc:
        print(f"   read {v + 1} FAILED:", type(exc).__name__, exc)