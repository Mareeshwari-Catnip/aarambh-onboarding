"""Switch Aarambh's database layer to PostgreSQL (when DATABASE_URL is set).

Run once from the backend folder:
    .\\venv\\Scripts\\python.exe apply_pg_patch.py

It edits two files (a .bak copy of each is saved first) and is safe to run twice:
  auth_core.py       connect() uses db_pg when DATABASE_URL is set, and the duplicate-email
                     check also understands PostgreSQL errors.
  delete_candidate.py opens the database through auth_core.connect() instead of sqlite3.
"""
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _edit(name, edits):
    path = HERE / name
    if not path.is_file():
        print(f"  !! {name} not found"); return False
    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    original = text
    for label, pattern, repl, marker in edits:
        if marker in text:
            print(f"  {name}: {label} already done"); continue
        text, n = re.subn(pattern, lambda m, r=repl: r.replace("\n", nl).replace("{ws}", m.groupdict().get("ws", "")), text, count=1, flags=re.M)
        print(f"  {name}: {label} {'DONE' if n else 'NOT FOUND (send me this line)'}")
        if not n:
            return False
    if text != original:
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    return True


def main():
    if not (HERE / "db_pg.py").is_file():
        sys.exit("db_pg.py is not in this folder. Copy it here first.")
    ok = _edit("auth_core.py", [
        ("PostgreSQL connect()",
         r"^def connect\(\)[^\n]*:\r?\n(?P<ws>[ \t]+)conn = sqlite3\.connect\(DB_PATH\)",
         "try:\n    import psycopg2 as _pg2\n    _INTEGRITY_ERRORS = (sqlite3.IntegrityError, _pg2.IntegrityError)\n"
         "except ImportError:\n    _INTEGRITY_ERRORS = (sqlite3.IntegrityError,)\n\n\n"
         "def connect():\n    import db_pg\n    if db_pg.configured():\n        return db_pg.connect()\n"
         "{ws}conn = sqlite3.connect(DB_PATH)",
         "import db_pg"),
        ("duplicate-email check",
         r"except sqlite3\.IntegrityError:",
         "except _INTEGRITY_ERRORS:",
         "except _INTEGRITY_ERRORS:"),
    ])
    ok = _edit("delete_candidate.py", [
        ("PostgreSQL connection",
         r"^(?P<ws>[ \t]+)conn = sqlite3\.connect\(DB\)\r?\n[ \t]+conn\.row_factory = sqlite3\.Row",
         "{ws}import auth_core\n{ws}conn = auth_core.connect()",
         "auth_core.connect()"),
    ]) and ok
    print("\nDONE. Now add DATABASE_URL to .env, run migrate_sqlite_to_pg.py, then restart the server."
          if ok else "\nSomething was not found. Send me the lines above.")


if __name__ == "__main__":
    main()
