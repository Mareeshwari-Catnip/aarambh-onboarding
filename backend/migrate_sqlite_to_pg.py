"""Copy the Aarambh SQLite database (aarambh.db) into PostgreSQL.

Run from the backend folder, after DATABASE_URL is in .env:
    .\\venv\\Scripts\\python.exe migrate_sqlite_to_pg.py            # checks and shows what it would copy
    .\\venv\\Scripts\\python.exe migrate_sqlite_to_pg.py --yes      # does the copy

It never changes aarambh.db (opened read-only) and prints only table names and row counts,
never the data itself. Uploaded files and Excel/Data folders are not touched: they stay on disk.
"""
import re
import sqlite3
import sys
from pathlib import Path

import db_pg

BACKEND = Path(__file__).resolve().parent
SQLITE_FILE = Path(__import__("os").environ.get("AARAMBH_DB", BACKEND / "aarambh.db"))


def _sqlite_objects(src):
    tables = src.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
    ).fetchall()
    indexes = src.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
    ).fetchall()
    return tables, indexes


def _create_sql(sql: str) -> str:
    pg_sql, _ = db_pg.convert(sql, has_params=False)
    pg_sql = re.sub(r"^CREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS)", "CREATE TABLE IF NOT EXISTS ", pg_sql, flags=re.I)
    pg_sql = re.sub(r"^CREATE\s+(UNIQUE\s+)?INDEX\s+(?!IF\s+NOT\s+EXISTS)", lambda m: f"CREATE {m.group(1) or ''}INDEX IF NOT EXISTS ", pg_sql, flags=re.I)
    return pg_sql


def main() -> None:
    go = "--yes" in sys.argv
    if not db_pg.configured():
        sys.exit("DATABASE_URL is not set. Add it to backend\\.env first.")
    if not SQLITE_FILE.is_file():
        sys.exit(f"SQLite file not found: {SQLITE_FILE}")

    src = sqlite3.connect(f"file:{SQLITE_FILE.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    tables, indexes = _sqlite_objects(src)
    counts = {t["name"]: src.execute(f'SELECT COUNT(*) FROM "{t["name"]}"').fetchone()[0] for t in tables}

    print(f"SQLite: {SQLITE_FILE}")
    print("MODE:", "COPY" if go else "CHECK ONLY (add --yes to copy)")
    for name, n in counts.items():
        print(f"  {name:28s} {n:6d} row(s)")

    pg = db_pg.connect()
    pg.execute("SELECT 1")
    print("PostgreSQL connection: OK")

    # tables that already hold rows in PostgreSQL = a copy was done before
    existing = {r["table_name"] for r in pg.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'").fetchall()}
    filled = []
    for name in counts:
        if name in existing and pg.execute(f'SELECT COUNT(*) AS n FROM "{name}"').fetchone()["n"] > 0:
            filled.append(name)
    if filled and go:
        sys.exit("PostgreSQL already has data in: " + ", ".join(filled) +
                 "\nNothing was copied. If that was a failed earlier attempt, empty the 'aarambh' database and run again.")
    if not go:
        print("\nNothing changed. Run again with --yes to copy.")
        return

    # 1) create tables (parents first: keep retrying until every table exists)
    pending = {t["name"]: _create_sql(t["sql"]) for t in tables}
    order, last_error = [], {}
    for _ in range(len(pending) + 2):
        for name in list(pending):
            try:
                pg.execute(pending[name])
                pg.commit()
                order.append(name)
                del pending[name]
            except Exception as exc:  # noqa: BLE001
                pg.rollback()
                last_error[name] = str(exc).splitlines()[0][:120]
        if not pending:
            break
    if pending:
        sys.exit("Could not create: " + ", ".join(f"{n} ({last_error.get(n)})" for n in pending))
    for idx in indexes:
        try:
            pg.execute(_create_sql(idx["sql"]))
            pg.commit()
        except Exception:  # noqa: BLE001
            pg.rollback()
    print("\nTables created.")

    # 2) copy rows
    problems = 0
    for name in order:
        cols = [r["name"] for r in src.execute(f'PRAGMA table_info("{name}")')]
        collist = ", ".join(f'"{c}"' for c in cols)
        marks = ", ".join("?" for _ in cols)
        insert = f'INSERT INTO "{name}" ({collist}) VALUES ({marks})'
        copied = failed = 0
        for row in src.execute(f'SELECT {collist} FROM "{name}"'):
            try:
                pg.execute(insert, tuple(row))
                copied += 1
            except Exception as exc:  # noqa: BLE001
                failed += 1
                if failed <= 3:
                    print(f"    ! {name}: row skipped ({str(exc).splitlines()[0][:90]})")
        pg.commit()
        problems += failed
        print(f"  {name:28s} copied {copied:6d}" + (f"   SKIPPED {failed}" if failed else ""))

    # 3) make new ids continue after the copied ones
    for name in order:
        has_id = pg.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name = ? "
            "AND column_name = 'id' AND column_default LIKE 'nextval%'", (name,)).fetchone()
        if has_id:
            pg.execute(
                f"SELECT setval(pg_get_serial_sequence('\"{name}\"', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM \"{name}\"), 0) + 1, false)")
    pg.commit()

    # 4) check the counts
    print("\nCheck (SQLite -> PostgreSQL):")
    bad = 0
    for name in order:
        n_pg = pg.execute(f'SELECT COUNT(*) AS n FROM "{name}"').fetchone()["n"]
        ok = n_pg == counts[name]
        bad += 0 if ok else 1
        print(f"  {name:28s} {counts[name]:6d} -> {n_pg:6d}   {'OK' if ok else 'DIFFERENT'}")
    pg.close()
    print("\nDONE. All rows copied." if not (bad or problems) else
          f"\nDONE with differences ({bad} table(s) differ, {problems} row(s) skipped). Send me this output.")
    print("Your old aarambh.db was not changed. Keep it as a backup.")


if __name__ == "__main__":
    main()
