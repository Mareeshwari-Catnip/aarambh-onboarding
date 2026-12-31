"""Remove ONE candidate completely from Aarambh (for demos and testing).

Usage (from the backend folder, venv active):
    python delete_candidate.py 2            # shows what WOULD be deleted, changes nothing
    python delete_candidate.py 2 --yes      # backs everything up, then deletes

It removes: the database rows, uploaded files, the Excel registration row, RPA results,
validation PDFs and the "already mailed" memory for that candidate.
It never touches HR accounts and NEVER touches Odoo (see the note printed at the end).
"""
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
DB = BACKEND / "aarambh.db"
DATA = BACKEND / "data"
UPLOADS = BACKEND / "uploads"
REG_XLSX = DATA / "candidate_registrations.xlsx"
RPA_XLSX = DATA / "rpa" / "intake_results.xlsx"
REPORTS = DATA / "validation_reports"


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    go = "--yes" in sys.argv
    if len(args) != 1 or not args[0].isdigit():
        sys.exit("Usage: python delete_candidate.py <candidate id> [--yes]")
    cid = int(args[0])

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    user = conn.execute("SELECT id, full_name, email, role, odoo_employee_id FROM users WHERE id = ?", (cid,)).fetchone()
    if not user:
        sys.exit(f"No user with id {cid}.")
    if user["role"] != "candidate":
        sys.exit(f"User {cid} is '{user['role']}', not a candidate. Nothing deleted.")
    print(f"Candidate {cid}: {user['full_name']} <{user['email']}>   Odoo employee id: {user['odoo_employee_id']}")
    print("MODE:", "DELETE" if go else "DRY RUN (nothing changes; add --yes to delete)")

    # --- backup first
    if go:
        backup = DATA / f"backup_before_delete_{cid}_{datetime.now():%Y%m%d_%H%M%S}"
        backup.mkdir(parents=True, exist_ok=True)
        for f in (DB, REG_XLSX, RPA_XLSX):
            if f.is_file():
                shutil.copy2(f, backup / f.name)
        if (UPLOADS / str(cid)).is_dir():
            shutil.copytree(UPLOADS / str(cid), backup / "uploads")
        print("Backup saved in:", backup)

    # --- database: every table that has a user_id / candidate_id column
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for t in tables:
        if t == "users":
            continue
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})")]
        for col in ("user_id", "candidate_id"):
            if col in cols:
                n = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {col} = ?", (cid,)).fetchone()[0]
                if n:
                    print(f"  db   {t}.{col}: {n} row(s)")
                    if go:
                        conn.execute(f"DELETE FROM {t} WHERE {col} = ?", (cid,))
    print("  db   users: 1 row")
    if go:
        conn.execute("DELETE FROM users WHERE id = ?", (cid,))
        conn.commit()
    conn.close()

    # --- folders and files
    for folder in (UPLOADS / str(cid), DATA / "rpa" / str(cid)):
        if folder.is_dir():
            print(f"  dir  {folder.relative_to(BACKEND)}")
            if go:
                shutil.rmtree(folder, ignore_errors=True)
    for f in REPORTS.glob(f"candidate_{cid}_*.*"):
        print(f"  file {f.relative_to(BACKEND)}")
        if go:
            f.unlink(missing_ok=True)
    sent = REPORTS / "_last_sent.json"
    if sent.is_file():
        try:
            memo = json.loads(sent.read_text(encoding="utf-8"))
            if str(cid) in memo:
                print("  file _last_sent.json: entry for this candidate")
                if go:
                    memo.pop(str(cid))
                    sent.write_text(json.dumps(memo), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    # --- Excel files
    try:
        import openpyxl
        for path, header in ((REG_XLSX, "user_id"), (RPA_XLSX, "Candidate ID")):
            if not path.is_file():
                continue
            wb = openpyxl.load_workbook(path)
            hit = 0
            for ws in wb.worksheets:
                head = [c.value for c in ws[1]]
                if header not in head:
                    continue
                idx = head.index(header)
                rows = [r[0].row for r in ws.iter_rows(min_row=2) if str(r[idx].value).strip() == str(cid)]
                hit += len(rows)
                if go:
                    for r in sorted(rows, reverse=True):
                        ws.delete_rows(r)
            if hit:
                print(f"  xlsx {path.relative_to(BACKEND)}: {hit} row(s)")
            if go and hit:
                wb.save(path)
    except PermissionError:
        print("  !! An Excel file is open in Excel. Close it and run again.")
    except ImportError:
        print("  !! openpyxl missing; Excel rows were not touched.")

    print("\nDone." if go else "\nDry run finished. If this list looks right, run it again with --yes.")
    if user["odoo_employee_id"]:
        print(f"\nODOO NOTE: this candidate has an employee record in Odoo (id {user['odoo_employee_id']}). "
              "This script does not touch Odoo. In Odoo, open Employees, open the record and use Action > Archive "
              "(reversible), so the duplicate check does not flag you if you register with the same email or name.")


if __name__ == "__main__":
    main()
