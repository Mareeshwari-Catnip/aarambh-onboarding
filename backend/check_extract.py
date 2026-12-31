r"""Run every uploaded document of one candidate through the extractor and show the REAL error, if any.
Prints no document values: only the document name, the error type and where it happened.

    .\venv\Scripts\python.exe check_extract.py 6
"""
import sys
import traceback

from dotenv import load_dotenv

load_dotenv()

import docs_core as docs                      # noqa: E402
from bedrock_extractor import extract_document  # noqa: E402


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    for item in docs.list_documents(uid):
        key = item["key"]
        found = docs.get_file(uid, key)
        if not found:
            print(f"{key}: file missing on disk")
            continue
        try:
            result = extract_document(found[0], key)
            filled = sum(1 for v in result.get("fields", {}).values() if isinstance(v, dict) and v.get("value"))
            print(f"{key}: OK ({filled} fields read)")
        except Exception as exc:  # noqa: BLE001
            print(f"{key}: FAILED  {type(exc).__name__}: {str(exc)[:200]}")
            tb = traceback.extract_tb(exc.__traceback__)[-2:]
            for frame in tb:
                print(f"      at {frame.filename.split(chr(92))[-1]} line {frame.lineno}: {frame.line}")


if __name__ == "__main__":
    main()
