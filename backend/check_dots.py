r"""Test: does merging the dots of a dot-matrix number make it readable?
Uses the zoomed crop saved by check_account.py (uploads/<id>/account_crop_debug.jpg).
Prints only the last 4 digits and the POSITIONS that differ from what the candidate typed.
Run from the backend folder:
    .\venv\Scripts\python.exe check_dots.py 4
"""
import io
import os
import re
import sys
from pathlib import Path

import boto3
import numpy as np
from dotenv import load_dotenv
from PIL import Image, ImageFilter, ImageOps

load_dotenv()

import excel_store as excel          # noqa: E402
import document_validation as dv     # noqa: E402

PROMPT = (
    "This image shows a 13-digit bank account number printed in a dot-matrix style. "
    "A form border line may cross the lower part of the digits; ignore the line. "
    "Read the digits from left to right. Reply with JSON only, like "
    '{"digits": "<digits only>", "confidence": <0 to 1>}'
)


def last4(digits):
    return ("X" * max(0, len(digits) - 4)) + digits[-4:] if digits else "(none)"


def variants(path: Path, uid: int):
    base = Image.open(path).convert("L")
    out = {}
    big = base.resize((1600, max(1, int(base.height * 1600 / base.width))), Image.LANCZOS)
    out["original"] = ImageOps.autocontrast(big)

    two = base.resize((base.width * 2, base.height * 2), Image.LANCZOS)
    two = ImageOps.autocontrast(two).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    out["dots merged"] = ImageOps.autocontrast(two)

    three = base.resize((base.width * 3, base.height * 3), Image.LANCZOS)
    three = ImageOps.autocontrast(three).filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(2.0))
    out["dots merged strongly"] = ImageOps.autocontrast(three)

    folder = path.parent
    for name, im in out.items():
        im.save(folder / ("dots_debug_" + name.replace(" ", "_") + ".png"))
    return out


def ask(client, model, image: Image.Image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    resp = client.converse(
        modelId=model,
        messages=[{"role": "user", "content": [
            {"text": PROMPT},
            {"image": {"format": "png", "source": {"bytes": buf.getvalue()}}},
        ]}],
        inferenceConfig={"maxTokens": 200},
    )
    text = resp["output"]["message"]["content"][0]["text"]
    m = re.search(r'"digits"\s*:\s*"([^"]*)"', text)
    return re.sub(r"\D", "", m.group(1)) if m else ""


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    crop = Path("uploads") / str(uid) / "account_crop_debug.jpg"
    if not crop.exists():
        print("Run check_account.py first to create the zoomed crop.")
        return
    saved = excel.get_candidate_profile(uid)
    cand = dv._candidate_lookup(saved["profile"], ["account_number", "bank_account_number", "account_no"])
    typed = dv._compare_normalize(cand, "account_number")
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
    model = os.environ.get("BEDROCK_MODEL_ID", "")
    print("model:", model, "| region:", region, "| typed length:", len(typed))
    client = boto3.client("bedrock-runtime", region_name=region)

    for name, im in variants(crop, uid).items():
        print(f"\n--- {name} ---")
        for n in range(1, 4):
            try:
                digits = ask(client, model, im)
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
                print(f"  read {n}: failed ({code})")
                continue
            line = f"  read {n}: {last4(digits)} ({len(digits)} digits)"
            if typed and len(digits) == len(typed):
                diff = [i + 1 for i in range(len(typed)) if typed[i] != digits[i]]
                line += f" | differs from typed in {len(diff)} position(s): {diff}"
            print(line)


if __name__ == "__main__":
    main()
