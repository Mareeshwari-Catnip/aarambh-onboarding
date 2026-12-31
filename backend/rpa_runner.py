"""Runs the Robot Framework intake bot (use-case steps 2 and 3) and reads its verdict.

Switch it on with  USE_RPA=on  in .env  (default: off, so the old checks keep working).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
RPA_DIR = BASE / "rpa"
OUT_DIR = BASE / "data" / "rpa"
ROBOT_FILE = RPA_DIR / "onboarding_intake.robot"
TIMEOUT_SECONDS = 120


def enabled() -> bool:
    return os.environ.get("USE_RPA", "off").strip().lower() in ("on", "1", "true", "yes")


def report_path(candidate_id: int) -> Path:
    return OUT_DIR / str(candidate_id) / "report.html"


def run_intake_bot(candidate_id: int, source_file: str = "") -> dict:
    """Run the bot for one candidate. Always returns a dict with 'ok' and 'reason'."""
    out = OUT_DIR / str(candidate_id)
    out.mkdir(parents=True, exist_ok=True)
    result_file = out / "result.json"
    if result_file.exists():
        result_file.unlink()

    cmd = [sys.executable, "-m", "robot", "--nostatusrc", "--outputdir", str(out),
           "--variable", f"CANDIDATE_ID:{candidate_id}",
           "--variable", f"RESULT_FILE:{result_file}",
           "--pythonpath", str(RPA_DIR)]
    if source_file:
        cmd += ["--variable", f"SOURCE_FILE:{source_file}"]
    if os.environ.get("RPA_SKIP_ODOO", "").lower() in ("1", "true", "yes"):
        cmd += ["--variable", "CHECK_ODOO:no"]
    if os.environ.get("RPA_SEND_MAIL", "on").strip().lower() in ("off", "0", "false", "no"):
        cmd += ["--variable", "SEND_MAIL:no"]
    cmd.append(str(ROBOT_FILE))

    try:
        proc = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "The RPA bot timed out."}
    except Exception as exc:
        return {"ok": False, "reason": f"The RPA bot could not start: {exc}"}

    if not result_file.exists():
        tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-6:]
        return {"ok": False, "reason": "The RPA bot did not produce a result.", "bot_output": tail}

    data = json.loads(result_file.read_text(encoding="utf-8"))
    data["bot"] = "Robot Framework"
    data["report_available"] = report_path(candidate_id).exists()
    return data

# ---------- use case 1: task assignment by project ----------
TASK_ROBOT_FILE = RPA_DIR / "task_assignment.robot"


def task_report_path(candidate_id: int) -> Path:
    return OUT_DIR / f"tasks_{candidate_id}" / "report.html"


def run_task_assignment_bot(candidate_id: int, hr_id: int = 0, due_date: str = "", started_by: str = "HR") -> dict:
    """Run task_assignment.robot for one joiner. Returns the bot's result dict (ok, status, message...)."""
    out = OUT_DIR / f"tasks_{candidate_id}"
    out.mkdir(parents=True, exist_ok=True)
    result_file = out / "result.json"
    if result_file.exists():
        result_file.unlink()
    cmd = [sys.executable, "-m", "robot", "--nostatusrc", "--outputdir", str(out),
           "--variable", f"CANDIDATE_ID:{candidate_id}", "--variable", f"HR_ID:{hr_id}",
           "--variable", f"RESULT_FILE:{result_file}", "--variable", f"STARTED_BY:{started_by}",
           "--pythonpath", str(RPA_DIR)]
    if due_date:
        cmd += ["--variable", f"DUE_DATE:{due_date}"]
    cmd.append(str(TASK_ROBOT_FILE))
    try:
        proc = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "The task bot timed out."}
    except Exception as exc:
        return {"ok": False, "reason": f"The task bot could not start: {exc}"}
    if not result_file.exists():
        tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-6:]
        return {"ok": False, "reason": "The task bot did not produce a result.", "bot_output": tail}
    data = json.loads(result_file.read_text(encoding="utf-8"))
    data["bot"] = "Robot Framework"
    data["report_available"] = task_report_path(candidate_id).exists()
    return data

