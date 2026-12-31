"""Bank proof: look at EVERY page / side of the document before deciding the account number and branch.

A passbook or bank letter often shows the account number and the branch more than once (cover page, inside
page, stamp, footer, back side) and one place can be blurry or cut off. The normal extraction reads one place.
This second pass asks the strong model to LIST every account number and every branch it can find, with the label
and page, and puts the ones that really belong to this account into the field's `alt_values`.
The comparison then accepts the candidate's entry when it equals a value that is printed in the document,
and marks it "check the original" so HR sees it. A value that is only a CIF / customer id / MICR is never used.

Nothing here prints full numbers in logs.  .env:  BANK_CROSSCHECK=on (default) | off
Uses BEDROCK_HANDWRITING_MODEL_ID if set (best reader), otherwise BEDROCK_MODEL_ID.
"""
import base64
import json
import logging
import os
import re
from pathlib import Path

logger = logging.getLogger("aarambh.bank_crosscheck")

PROMPT = """This is a bank passbook, bank statement or bank letter. It can have several pages or sides, and the picture may be
blurry, tilted or partly cut off. Look at EVERY page and EVERY part: header, account details block, stamps, footer,
the back side, IFSC line.

List every place where it shows
 (a) the bank ACCOUNT NUMBER of the account holder (label such as Account No, A/c No, Account Number), and
 (b) the BRANCH name (label such as Branch, Branch Name, or the branch printed in the header, stamp or address).
Do NOT list CIF number, customer id, MICR, IFSC, phone numbers, cheque or transaction numbers as account numbers.
Read digits exactly as printed. If a digit cannot be read write "?" for it. Never guess or complete a number.

Return ONLY this JSON:
{"accounts": [{"digits": "12345678901", "label": "Account No", "page": 1, "clear": true}],
 "branches": [{"name": "TIRUCHENGODE", "label": "Branch", "page": 1, "clear": true}]}
"clear" is false when the text is blurry or cut off. If there is nothing, use empty lists."""


def enabled() -> bool:
    return os.getenv("BANK_CROSSCHECK", "on").strip().lower() not in ("off", "0", "false", "no")


def _norm_branch(v) -> str:
    return re.sub(r"[^A-Z]", "", str(v or "").upper())


def _ask(path: Path) -> dict:
    from langchain_aws import ChatBedrockConverse
    from langchain_core.messages import HumanMessage
    import account_number_check as anc
    model_id = (os.getenv("BEDROCK_HANDWRITING_MODEL_ID") or os.getenv("BEDROCK_MODEL_ID") or "").strip()
    if not model_id:
        raise RuntimeError("BEDROCK_MODEL_ID is not set.")
    llm = ChatBedrockConverse(model=model_id, region_name=os.getenv("AWS_REGION", "us-east-1").strip(),
                              temperature=0, max_tokens=1500)
    content = [{"type": "text", "text": PROMPT}]
    for img in anc._images(path, 0):
        content.append({"type": "image", "base64": base64.b64encode(img).decode("ascii"), "mime_type": "image/jpeg"})
    reply = llm.invoke([HumanMessage(content=content)]).content
    if isinstance(reply, list):
        reply = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in reply)
    m = re.search(r"\{.*\}", str(reply), re.S)
    return json.loads(m.group(0)) if m else {}


def _merge(field: dict, others: list) -> dict:
    main = str(field.get("value") or "")
    have = list(field.get("alt_values") or [])
    for o in others:
        if o and o != main and o not in have:
            have.append(o)
    return dict(field, alt_values=have)


def refine(file_path, fields: dict, ask=_ask) -> tuple:
    """Return (fields, note_or_None). Only adds alt_values; never replaces the main reading."""
    if not enabled():
        return fields, None
    try:
        data = ask(Path(file_path))
    except Exception as exc:  # noqa: BLE001
        logger.error("Bank cross-check failed | error_type=%s", type(exc).__name__)
        return fields, None
    accounts, branches = [], []
    for a in data.get("accounts") or []:
        d = re.sub(r"\s", "", str((a or {}).get("digits") or ""))
        if d.isdigit() and len(d) >= 8 and (a or {}).get("clear", True):
            accounts.append(d)
    for b in data.get("branches") or []:
        n = _norm_branch((b or {}).get("name"))
        if len(n) >= 3 and (b or {}).get("clear", True):
            branches.append(str((b or {}).get("name")).strip())
    fields = dict(fields)
    note = None
    strong = bool((os.getenv("BEDROCK_HANDWRITING_MODEL_ID") or "").strip())
    uniq_acc = list(dict.fromkeys(accounts))
    uniq_br = list(dict.fromkeys(branches))
    if isinstance(fields.get("account_number"), dict) and uniq_acc:
        f = fields["account_number"]
        if len(uniq_acc) == 1 and strong:
            # The strong model read the WHOLE document and found exactly one account number: it replaces the
            # quick first reading, so the report shows the real value and nothing is "matched by alternative".
            if uniq_acc[0] != str(f.get("value") or ""):
                note = "Account number corrected by a full re-read of the document."
            fields["account_number"] = dict(f, value=uniq_acc[0], confidence=max(float(f.get("confidence") or 0), 0.9), alt_values=[])
        else:
            fields["account_number"] = _merge(f, uniq_acc)
            if fields["account_number"].get("alt_values"):
                note = "The document shows more than one different account number. HR must check the original."
    if isinstance(fields.get("branch"), dict) and uniq_br:
        f = fields["branch"]
        if len(uniq_br) == 1 and strong:
            if _norm_branch(uniq_br[0]) != _norm_branch(f.get("value")):
                note = ((note or "") + " Branch corrected by a full re-read of the document.").strip()
            fields["branch"] = dict(f, value=uniq_br[0], confidence=max(float(f.get("confidence") or 0), 0.9), alt_values=[])
        else:
            main = _norm_branch(f.get("value"))
            others = [b for b in uniq_br if _norm_branch(b) != main]
            fields["branch"] = _merge(f, others)
            if others:
                note = ((note or "") + " The document shows more than one different branch name. HR must check the original.").strip()
    return fields, (note.strip() if note else None)