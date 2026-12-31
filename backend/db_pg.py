"""PostgreSQL adapter for Aarambh.

The whole app opens its database through ``auth_core.connect()`` and writes SQLite-style SQL
(``?`` placeholders, ``INTEGER PRIMARY KEY AUTOINCREMENT``, ``PRAGMA table_info`` ...).
This module gives it a connection that behaves the same way but talks to PostgreSQL, so none
of the other modules has to change.

It is used only when DATABASE_URL is set (environment or backend/.env), for example:
    DATABASE_URL=postgresql://aarambh_user:PASSWORD@localhost:5432/aarambh
Remove that line and Aarambh goes back to SQLite.
"""
import os
import re
import threading
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_FLAGS = re.IGNORECASE


# ---------------------------------------------------------------- configuration
def database_url() -> str:
    value = os.environ.get("DATABASE_URL", "").strip()
    if value:
        return value
    try:
        for line in (_HERE / ".env").read_text(encoding="utf-8-sig").splitlines():
            key, sep, val = line.strip().partition("=")
            if sep and key.strip() == "DATABASE_URL":
                return val.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def configured() -> bool:
    return bool(database_url())


# ---------------------------------------------------------------- SQL translation
def _placeholders(sql: str, has_params: bool) -> str:
    """'?' -> '%s' outside quotes; '%' is doubled only when parameters are passed."""
    if not has_params:
        return sql
    out, in_quote = [], False
    for ch in sql:
        if ch == "'":
            in_quote = not in_quote
            out.append(ch)
        elif ch == "?" and not in_quote:
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
    return "".join(out)


_NOW_UTC = "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"
_NOW_LOCAL = "to_char(now(), 'YYYY-MM-DD HH24:MI:SS')"
_SQLITE_MASTER = (
    "FROM (SELECT table_name AS name, 'table' AS type, table_name AS tbl_name "
    "FROM information_schema.tables WHERE table_schema = 'public') AS sqlite_master"
)


def convert(sql: str, has_params: bool = True):
    """Translate one SQLite statement. Returns (postgres_sql, insert_table_or_None)."""
    s = sql.strip().rstrip(";").strip()
    s = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "SERIAL PRIMARY KEY", s, flags=_FLAGS)
    s = re.sub(r"\bAUTOINCREMENT\b", "", s, flags=_FLAGS)
    # SQLite numbers a plain "id INTEGER PRIMARY KEY" by itself; PostgreSQL needs SERIAL
    s = re.sub(r"(?<![\w])id(\s+)INTEGER\s+PRIMARY\s+KEY\b", r"id\1SERIAL PRIMARY KEY", s, flags=_FLAGS)
    # SQLite date/time helpers -> PostgreSQL (same 'YYYY-MM-DD HH:MM:SS' text)
    s = re.sub(r"\bdatetime\(\s*'now'\s*,\s*'localtime'\s*\)", _NOW_LOCAL, s, flags=_FLAGS)
    s = re.sub(r"\bdatetime\(\s*'now'\s*\)", _NOW_UTC, s, flags=_FLAGS)
    s = re.sub(r"\bstrftime\(\s*'%Y-%m-%d %H:%M:%S'\s*,\s*'now'\s*\)", _NOW_UTC, s, flags=_FLAGS)
    s = re.sub(r"\bBLOB\b", "BYTEA", s, flags=_FLAGS)
    s = re.sub(r"\bexpires_at(\s+)INTEGER\b", r"expires_at\1BIGINT", s, flags=_FLAGS)
    s = re.sub(r"\bFROM\s+sqlite_master\b", _SQLITE_MASTER, s, flags=_FLAGS)
    s = re.sub(r"\bLIKE\b", "ILIKE", s, flags=_FLAGS)       # SQLite LIKE ignores case
    ignore = False
    if re.match(r"INSERT\s+OR\s+IGNORE\s+INTO\b", s, _FLAGS):
        s = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, count=1, flags=_FLAGS)
        ignore = True
    s = _placeholders(s, has_params)
    if ignore:
        s += " ON CONFLICT DO NOTHING"
    table = None
    m = re.match(r"INSERT\s+INTO\s+\"?(\w+)\"?", s, _FLAGS)
    if m:
        table = m.group(1).lower()
    return s, table


def _split_script(script: str):
    parts, buf, in_quote = [], [], False
    for ch in script:
        if ch == "'":
            in_quote = not in_quote
        if ch == ";" and not in_quote:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


# ---------------------------------------------------------------- rows and cursors
class Row:
    """Like sqlite3.Row: row[0], row["name"], dict(row), row.keys()."""
    __slots__ = ("_v", "_k", "_i")

    def __init__(self, values, keys, index):
        self._v, self._k, self._i = tuple(values), tuple(keys), index

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._v[key]
        try:
            return self._v[self._i[key]]
        except KeyError:
            raise IndexError("No item with that key") from None

    def keys(self):
        return list(self._k)

    def __iter__(self):
        return iter(self._v)

    def __len__(self):
        return len(self._v)

    def __eq__(self, other):
        return tuple(self) == tuple(other) if isinstance(other, (Row, tuple)) else NotImplemented

    def __repr__(self):
        return f"Row({dict(zip(self._k, self._v))!r})"


class Cursor:
    def __init__(self, rows=None, lastrowid=None, rowcount=-1):
        self._rows = rows or []
        self._pos = 0
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def fetchone(self):
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchall(self):
        rows = self._rows[self._pos:]
        self._pos = len(self._rows)
        return rows

    def fetchmany(self, size=1):
        rows = self._rows[self._pos:self._pos + size]
        self._pos += len(rows)
        return rows

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        pass


# ---------------------------------------------------------------- pool
_pool = None
_pool_lock = threading.Lock()
_serial_tables = set()      # tables that have a serial "id" column
_checked_tables = set()     # tables already looked at
_serial_lock = threading.Lock()


def _psycopg2():
    try:
        import psycopg2  # noqa: F401
        import psycopg2.pool  # noqa: F401
        return psycopg2
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "DATABASE_URL is set but the PostgreSQL driver is missing. Run: "
            "python -m pip install psycopg2-binary") from exc


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                pg = _psycopg2()
                _pool = pg.pool.ThreadedConnectionPool(1, 30, database_url(), connect_timeout=10)
    return _pool


class Connection:
    """sqlite3-style connection on top of psycopg2."""
    row_factory = None   # accepted and ignored (rows are always Row objects)

    def __init__(self):
        self._conn = None
        self._pooled = False
        self._ensure()

    # -- connection handling
    def _ensure(self):
        if self._conn is not None and not self._conn.closed:
            return
        pg = _psycopg2()
        pool = _get_pool()
        conn, pooled = None, False
        for _ in range(3):
            try:
                conn = pool.getconn()
                pooled = True
            except pg.pool.PoolError:      # pool is busy: use a one-off connection
                conn = pg.connect(database_url(), connect_timeout=10)
                pooled = False
            if not conn.closed:
                break
            if pooled:
                pool.putconn(conn, close=True)
            conn = None
        if conn is None:
            conn = pg.connect(database_url(), connect_timeout=10)
            pooled = False
        conn.autocommit = False
        self._conn, self._pooled = conn, pooled

    def _release(self, commit: bool):
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            if not conn.closed:
                conn.commit() if commit else conn.rollback()
        except Exception:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            self._give_back(conn)
            raise
        self._give_back(conn)

    def _give_back(self, conn):
        try:
            if self._pooled and not conn.closed:
                _get_pool().putconn(conn)
            else:
                conn.close()
        except Exception:  # noqa: BLE001
            pass

    def commit(self):
        if self._conn is not None and not self._conn.closed:
            self._conn.commit()

    def rollback(self):
        if self._conn is not None and not self._conn.closed:
            self._conn.rollback()

    def close(self):
        self._release(commit=False)

    def __enter__(self):
        self._ensure()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._release(commit=exc_type is None)
        return False

    def __del__(self):
        try:
            self._release(commit=False)
        except Exception:  # noqa: BLE001
            pass

    # -- running SQL
    def _has_serial_id(self, table: str) -> bool:
        if table not in _checked_tables:
            with _serial_lock:
                cur = self._conn.cursor()
                cur.execute(
                    "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND column_name = 'id' AND (column_default LIKE 'nextval%' OR is_identity = 'YES')")
                for (name,) in cur.fetchall():
                    _serial_tables.add(name.lower())
                cur.close()
                _checked_tables.add(table)
        return table in _serial_tables

    def _pragma(self, sql: str) -> Cursor:
        m = re.match(r"PRAGMA\s+table_info\(\s*\"?(\w+)\"?\s*\)", sql, _FLAGS)
        if not m:
            return Cursor()
        cur = self._conn.cursor()
        cur.execute(
            "SELECT ordinal_position - 1, column_name, data_type, "
            "CASE WHEN is_nullable = 'NO' THEN 1 ELSE 0 END, column_default, 0 "
            "FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s "
            "ORDER BY ordinal_position", (m.group(1).lower(),))
        keys = ["cid", "name", "type", "notnull", "dflt_value", "pk"]
        index = {k: i for i, k in enumerate(keys)}
        rows = [Row(r, keys, index) for r in cur.fetchall()]
        cur.close()
        return Cursor(rows)

    def execute(self, sql, params=()):
        self._ensure()
        text = sql.strip()
        if text.upper().startswith("PRAGMA"):
            return self._pragma(text)
        args = tuple(int(p) if isinstance(p, bool) else p for p in (params or ()))
        pg_sql, table = convert(text, bool(args))
        returning = False
        if table and self._has_serial_id(table) and not re.search(r"\bRETURNING\b", pg_sql, _FLAGS):
            pg_sql += " RETURNING id"
            returning = True
        is_write = bool(re.match(r"(INSERT|UPDATE|DELETE)\b", pg_sql, _FLAGS))
        cur = self._conn.cursor()
        rows, lastrowid, got = [], None, []
        try:
            if is_write:      # like SQLite: a failed statement does not spoil the whole transaction
                cur.execute("SAVEPOINT aarambh_stmt")
            cur.execute(pg_sql, args if args else None)
            if cur.description:                     # read the result BEFORE releasing the savepoint
                got = cur.fetchall()
                keys = [d[0] for d in cur.description]
            rowcount = cur.rowcount
            if is_write:
                cur.execute("RELEASE SAVEPOINT aarambh_stmt")
        except Exception:
            if is_write:
                try:
                    cur.execute("ROLLBACK TO SAVEPOINT aarambh_stmt")
                except Exception:  # noqa: BLE001
                    pass
            cur.close()
            raise
        if returning:
            lastrowid = got[0][0] if got else None
        elif got:
            index = {k: i for i, k in enumerate(keys)}
            rows = [Row(r, keys, index) for r in got]
        result = Cursor(rows, lastrowid, rowcount)
        cur.close()
        return result

    def executemany(self, sql, seq):
        last = Cursor()
        for params in seq:
            last = self.execute(sql, params)
        return last

    def executescript(self, script: str):
        for statement in _split_script(script):
            self.execute(statement)
        return Cursor()


def connect() -> Connection:
    return Connection()
