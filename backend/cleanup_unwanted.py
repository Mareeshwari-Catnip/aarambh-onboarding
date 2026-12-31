r"""List (and, only if you confirm, delete) leftover test files and caches in the Aarambh project.

Default = DRY RUN: it only prints what it found. Nothing is deleted.

    .\venv\Scripts\python.exe cleanup_unwanted.py                       (list only)
    .\venv\Scripts\python.exe cleanup_unwanted.py --delete               (asks you to type YES first)
    .\venv\Scripts\python.exe cleanup_unwanted.py --delete --include-venv-old   (also the old copied venv)

What it looks for
  - my diagnostic scripts: check_account.py, check_textract.py, check_dots.py, debug_validate.py
  - debug pictures in uploads: account_crop_debug.jpg, dots_debug_*.png
  - __pycache__ folders and .pyc files (Python rebuilds them)
  - editor leftovers: *.bak, *.orig, *.tmp, "* - Copy*"
  - venv_old (only with --include-venv-old)

What it NEVER touches: .env, aarambh.db, data/, the uploaded documents, venv/, your source code, frontend files.
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKIP_DIRS = {"venv", "venv_old", "node_modules", ".git"}
DIAGNOSTIC_FILES = {"check_account.py", "check_textract.py", "check_dots.py", "debug_validate.py"}
NEVER = {".env", "aarambh.db"}


def size_of(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def find(include_venv_old: bool) -> list:
    found = []

    def walk(folder: Path):
        for p in sorted(folder.iterdir()):
            if p.name in NEVER:
                continue
            if p.is_dir():
                if p.name == "__pycache__":
                    found.append((p, "Python cache"))
                    continue
                if p.name in SKIP_DIRS:
                    continue
                walk(p)
                continue
            name = p.name
            if folder == ROOT and name in DIAGNOSTIC_FILES:
                found.append((p, "diagnostic script"))
            elif name == "account_crop_debug.jpg" or (name.startswith("dots_debug_") and name.endswith(".png")):
                found.append((p, "debug picture"))
            elif name.endswith((".bak", ".orig", ".tmp", ".pyc")) or " - Copy" in name:
                found.append((p, "editor leftover"))

    walk(ROOT)
    if include_venv_old and (ROOT / "venv_old").is_dir():
        found.append((ROOT / "venv_old", "old copied virtual environment"))
    parent_frontend = ROOT.parent / "frontend"
    if parent_frontend.is_dir():
        for p in sorted(parent_frontend.iterdir()):
            if p.is_file() and (p.name.endswith((".bak", ".orig", ".tmp")) or " - Copy" in p.name):
                found.append((p, "editor leftover"))
    return found


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delete", action="store_true", help="really delete (after you type YES)")
    ap.add_argument("--include-venv-old", action="store_true", help="also list the venv_old folder")
    args = ap.parse_args()

    items = find(args.include_venv_old)
    if not items:
        print("Nothing to clean up.")
        return
    total = 0
    print(f"Project folder: {ROOT}\n")
    for p, why in items:
        sz = size_of(p)
        total += sz
        print(f"  {human(sz):>9}  {why:<32} {p.relative_to(ROOT.parent)}")
    print(f"\n{len(items)} item(s), {human(total)} in total.")
    if not args.delete:
        print("\nDRY RUN: nothing was deleted. Run again with --delete to remove these.")
        return
    if input("\nType YES to delete the items above: ").strip() != "YES":
        print("Cancelled. Nothing was deleted.")
        return
    for p, _why in items:
        resolved = p.resolve()
        if ROOT.parent not in resolved.parents:  # never leave the project folder
            print("  skipped (outside the project):", p)
            continue
        try:
            shutil.rmtree(resolved) if resolved.is_dir() else resolved.unlink()
            print("  deleted:", p.relative_to(ROOT.parent))
        except OSError as exc:
            print(f"  could not delete {p.name}: {exc}")
    print("Done.")


if __name__ == "__main__":
    sys.exit(main())
