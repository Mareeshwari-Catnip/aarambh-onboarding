"""Second, more careful reading of a HANDWRITTEN bank account number.

Why: the normal extraction reads every field in one pass at a moderate image size. Handwritten
digits (1/7, 4/9, 0/6, 3/8) are easy to misread. This module re-reads ONLY the account number:
  * higher resolution picture,
  * a digit-by-digit prompt (the model must say "?" instead of guessing),
  * optionally a stronger model:  BEDROCK_HANDWRITING_MODEL_ID in .env.

Outcome (see refine):
  * both readings agree           -> confidence is raised, the field is trusted.
  * the readings disagree         -> confidence is lowered, the other reading is kept as an
                                     alternative so that a candidate who typed either reading is
                                     matched, with a note for HR to look at the original.
Never raises. Turn off with ACCOUNT_REREAD=off in .env.
"""
import base64
import json
import logging
import os
import re
from io import BytesIO
from pathlib import Path
from typing import Optional

logger = logging.getLogger("aarambh.account_number_check")

PROMPT = """You are reading a bank ACCOUNT NUMBER from a cheque, passbook page or account letter.
The number may be HANDWRITTEN, or PRINTED IN A DOT-MATRIX STYLE made of tiny dots. A printed form border line may
cross the lower part of the digits: ignore the line and read the shapes of the digits.
Find the bank ACCOUNT NUMBER only. Ignore the IFSC code, MICR code, cheque number, customer ID and phone numbers.

Read the digits from left to right, one at a time. Never guess and never invent digits.
If one digit truly cannot be read, write "?" for that digit.

For EVERY digit also give "alts": a second possible digit ONLY if you genuinely hesitate between two digits,
otherwise an empty string.

Return ONLY this JSON, nothing else:
{"digits": ["1","2","3"], "alts": ["","7",""], "confidence": 0.0, "handwritten": true}
"digits" and "alts" have one string per digit, in order, same length. "confidence" is between 0 and 1 for the whole number.
"handwritten" is true only when the number was written by hand with a pen; false for printed or dot-matrix digits.
If there is no account number, return {"digits": [], "alts": [], "confidence": 0, "handwritten": false}."""

BOX_PROMPT = """Find the bank ACCOUNT NUMBER on this document (handwritten or printed). Ignore IFSC, MICR, customer ID, cheque number.
Return ONLY this JSON: {"page": 1, "box": [left, top, right, bottom]}
The box tightly surrounds the account number digits only. Coordinates are integers from 0 to 1000, relative to the width
and height of that page (0,0 is the top-left). "page" counts from 1. If you cannot find it return {"page": 0, "box": []}."""


def enabled() -> bool:
    return os.getenv("ACCOUNT_REREAD", "on").strip().lower() not in ("off", "0", "false", "no")


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _prep(im, variant: int):
    """Three different views of the same picture: plain, high contrast, enlarged grayscale."""
    from PIL import ImageFilter, ImageOps
    if variant == 1:
        im = ImageOps.autocontrast(im.convert("L"), cutoff=2).filter(ImageFilter.SHARPEN).convert("RGB")
    elif variant == 2:
        g = ImageOps.autocontrast(im.convert("L"), cutoff=1)
        im = g.resize((int(g.width * 1.5), int(g.height * 1.5))).convert("RGB")
    return im


def _images(path: Path, variant: int = 0) -> list:
    """Page pictures at a higher resolution than the normal extraction."""
    from PIL import Image
    out = []

    def jpeg(raw: bytes) -> bytes:
        with Image.open(BytesIO(raw)) as im:
            im = _prep(im.convert("RGB"), variant)
            im.thumbnail((3200, 3200))
            buf = BytesIO()
            im.save(buf, format="JPEG", quality=92)
            return buf.getvalue()

    if path.suffix.lower() == ".pdf":
        import fitz
        with fitz.open(path) as pdf:
            for i, page in enumerate(pdf):
                if i >= 3:
                    break
                out.append(jpeg(page.get_pixmap(matrix=fitz.Matrix(4.0, 4.0), alpha=False).tobytes("png")))
    else:
        out.append(jpeg(path.read_bytes()))
    return out


_BOX_CACHE: dict = {}


def _raw_pages(path: Path) -> list:
    """Full-size page pictures (PIL images, RGB) of the document, at most 3 pages."""
    from PIL import Image
    pages = []
    if path.suffix.lower() == ".pdf":
        import fitz
        with fitz.open(path) as pdf:
            for i, page in enumerate(pdf):
                if i >= 3:
                    break
                pages.append(Image.open(BytesIO(page.get_pixmap(matrix=fitz.Matrix(4.0, 4.0), alpha=False).tobytes("png"))).convert("RGB"))
    else:
        pages.append(Image.open(BytesIO(path.read_bytes())).convert("RGB"))
    return pages


def _locate(path: Path):
    """Ask the model where the account number is. Returns (page_index, (l, t, r, b) in 0..1000) or None."""
    from langchain_core.messages import HumanMessage
    key = (str(path), path.stat().st_mtime_ns)
    if key in _BOX_CACHE:
        return _BOX_CACHE[key]
    found = None
    try:
        content = [{"type": "text", "text": BOX_PROMPT}]
        for img in _images(path, 0):
            content.append({"type": "image", "base64": base64.b64encode(img).decode("ascii"), "mime_type": "image/jpeg"})
        reply = _model(False).invoke([HumanMessage(content=content)]).content
        if isinstance(reply, list):
            reply = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in reply)
        m = re.search(r"\{.*\}", str(reply), re.S)
        data = json.loads(m.group(0)) if m else {}
        box = [int(v) for v in data.get("box", [])]
        page = int(data.get("page", 0))
        if page >= 1 and len(box) == 4 and box[0] < box[2] and box[1] < box[3]:
            found = (page - 1, tuple(max(0, min(1000, v)) for v in box))
    except Exception as exc:  # noqa: BLE001
        logger.error("Account number locate failed: %s", type(exc).__name__)
    _BOX_CACHE[key] = found
    return found


def _crop_image(path: Path, variant: int):
    """A zoomed picture of just the account number (JPEG bytes), or None when it could not be located."""
    if os.getenv("ACCOUNT_CROP", "on").strip().lower() in ("off", "0", "false", "no"):
        return None
    try:
        loc = _locate(path)
        if not loc:
            return None
        idx, (l, t, r, b) = loc
        pages = _raw_pages(path)
        if idx >= len(pages):
            return None
        im = pages[idx]
        w, h = im.size
        pad_x, pad_y = int((r - l) * 0.08), int((b - t) * 0.35)           # a little room around the digits
        box = (max(0, int((l - pad_x) / 1000 * w)), max(0, int((t - pad_y) / 1000 * h)),
               min(w, int((r + pad_x) / 1000 * w)), min(h, int((b + pad_y) / 1000 * h)))
        if box[2] - box[0] < 20 or box[3] - box[1] < 10:
            return None
        crop = im.crop(box)
        from PIL import Image
        scale = max(1.0, 1400 / crop.width)                                # enlarge so each digit is big
        if scale > 1:
            crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
        crop = _prep(crop, variant)
        buf = BytesIO()
        crop.save(buf, format="JPEG", quality=95)
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        logger.error("Account number crop failed: %s", type(exc).__name__)
        return None


def _model(for_reading: bool = True):
    """for_reading=True: the strong handwriting model if one is set. Locating the number uses the normal model."""
    from langchain_aws import ChatBedrockConverse
    model_id = ((os.getenv("BEDROCK_HANDWRITING_MODEL_ID") if for_reading else "") or os.getenv("BEDROCK_MODEL_ID") or "").strip()
    if not model_id:
        raise RuntimeError("BEDROCK_MODEL_ID is not set.")
    return ChatBedrockConverse(model=model_id, region_name=os.getenv("AWS_REGION", "us-east-1").strip(),
                               temperature=0, max_tokens=600)


def _ask_model(path: Path, variant: int = 0) -> str:
    from langchain_core.messages import HumanMessage
    content = [{"type": "text", "text": PROMPT}]
    zoom = _crop_image(path, variant)
    for img in ([zoom] if zoom else _images(path, variant)):
        content.append({"type": "image", "base64": base64.b64encode(img).decode("ascii"), "mime_type": "image/jpeg"})
    reply = _model().invoke([HumanMessage(content=content)]).content
    if isinstance(reply, list):
        reply = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in reply)
    return str(reply)


def reread(path: Path, variant: int = 0) -> Optional[dict]:
    """Second reading: {"value": "123...", "confidence": 0.9} or None when it could not be read."""
    try:
        text = _ask_model(path, variant)
        m = re.search(r"\{.*\}", text, re.S)
        data = json.loads(m.group(0)) if m else {}
        digits = [str(d).strip() for d in data.get("digits", [])]
        if not digits or any(d == "?" or not d.isdigit() for d in digits):
            return None
        alts = [str(a).strip() for a in data.get("alts", [])]
        alts = (alts + [""] * len(digits))[:len(digits)]
        alts = [a if a.isdigit() and len(a) == 1 else "" for a in alts]
        return {"value": "".join(digits), "alts": alts, "handwritten": bool(data.get("handwritten")),
                "confidence": max(0.0, min(1.0, float(data.get("confidence", 0))))}
    except Exception as exc:  # noqa: BLE001
        logger.error("Account number re-read failed: %s", type(exc).__name__)
        return None


def refine(path: Path, field: dict, reader=reread) -> tuple:
    """Return (updated_field, note_or_None). `field` is {"value", "confidence"} from the main extraction.

    Readings = the main extraction + up to ACCOUNT_REREAD_COUNT careful re-reads (default 3, each on a
    differently prepared picture). The most common reading wins."""
    if not enabled():
        return field, None
    try:
        n = max(1, min(5, int(os.getenv("ACCOUNT_REREAD_COUNT", "3"))))
    except ValueError:
        n = 3
    first = _digits(field.get("value"))
    reads = [first] if first else []
    handwritten = False
    alts_by_pos: dict = {}                       # position -> set of other digits some reading suggested

    def note_alts(value: str, alts: list):
        for i, a_ in enumerate(alts or []):
            if a_ and i < len(value) and a_ != value[i]:
                alts_by_pos.setdefault(i, set()).add(a_)

    for variant in range(n):
        r = reader(Path(path), variant)
        if r:
            reads.append(r["value"])
            handwritten = handwritten or bool(r.get("handwritten"))
            note_alts(r["value"], r.get("alts"))
    if not reads or (len(reads) == 1 and first):
        return field, None                      # nothing new learned; leave as it was
    # With a stronger handwriting model configured, ITS readings decide. The quick first reading is a weaker
    # guess and is not allowed to outvote or dilute them.
    if first and len(reads) >= 3 and (os.getenv("BEDROCK_HANDWRITING_MODEL_ID") or "").strip():
        reads = reads[1:]

    counts = {}
    for v in reads:
        counts[v] = counts.get(v, 0) + 1
    top, top_n = max(counts.items(), key=lambda kv: (kv[1], kv[0] == first))
    others = [v for v in counts if v != top]
    # a position where two readings disagree is also an ambiguous digit
    for v in others:
        if len(v) == len(top):
            for i, (x, y) in enumerate(zip(top, v)):
                if x != y:
                    alts_by_pos.setdefault(i, set()).add(y)
    extra = {"handwritten": handwritten, "digit_alts": {str(i): sorted(d) for i, d in alts_by_pos.items()}}

    if top_n >= 2 and not others:               # every reading agrees
        return {"value": top, "confidence": max(field.get("confidence", 0), 0.92), "alt_values": [], **extra}, None
    if top_n >= 2:                              # clear majority, a minority read it differently
        return ({"value": top, "confidence": min(max(field.get("confidence", 0), 0.75), 0.8), "alt_values": others, **extra},
                "Account number looks handwritten. The majority of careful readings agree; HR should confirm against the original.")
    return ({"value": top, "confidence": 0.5, "alt_values": others, **extra},
            "Account number looks handwritten and every reading was different. HR must check the original document.")
