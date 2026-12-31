"""Audit log: who did what, when, from where. Stored in SQLite (table audit_log).

Rules
- Nothing here ever raises: a logging problem must never break the real action.
- Request bodies are NEVER stored, so passwords, Aadhaar, PAN, bank numbers or dates of birth
  cannot end up in the log. Only the action, who did it, the candidate it concerned and the result.
- Rows are only added. There is no edit or delete in the app.
"""
import re
import sqlite3
from datetime import datetime
from typing import Optional

import auth_core as core

_READY = False

COLUMNS = [
    ("id", "ID"), ("ts", "Time"), ("actor_name", "Done by"), ("actor_role", "Role"),
    ("category", "Area"), ("action", "Action"), ("candidate_id", "Candidate ID"),
    ("candidate_name", "Candidate"), ("entity", "Item"), ("status", "Result"),
    ("details", "Details"), ("ip", "IP address"),
]


def init() -> None:
    global _READY
    with core.connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                ts             TEXT NOT NULL,
                actor_id       INTEGER,
                actor_name     TEXT,
                actor_role     TEXT,
                category       TEXT,
                action         TEXT NOT NULL,
                candidate_id   INTEGER,
                candidate_name TEXT,
                entity         TEXT,
                status         TEXT NOT NULL DEFAULT 'success',
                details        TEXT,
                ip             TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (ts);
            CREATE INDEX IF NOT EXISTS idx_audit_cand ON audit_log (candidate_id);
            CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log (action);
        """)
    _READY = True


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean(text, limit=300) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def record(action: str, *, actor: Optional[dict] = None, actor_name: str = "", actor_role: str = "",
           category: str = "", candidate_id: Optional[int] = None, entity: str = "",
           status: str = "success", details: str = "", ip: str = "") -> None:
    """Add one row. Never raises."""
    try:
        if not _READY:
            init()
        actor = actor or {}
        with core.connect() as conn:
            cname = ""
            if candidate_id:
                row = conn.execute("SELECT full_name FROM users WHERE id = ?", (candidate_id,)).fetchone()
                cname = row["full_name"] if row else ""
            conn.execute(
                """INSERT INTO audit_log (ts, actor_id, actor_name, actor_role, category, action,
                                          candidate_id, candidate_name, entity, status, details, ip)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (_now(), actor.get("id"), _clean(actor.get("full_name") or actor_name, 120),
                 actor.get("role") or actor_role or "system", _clean(category, 40), _clean(action, 120),
                 candidate_id, cname, _clean(entity, 80), "failed" if status == "failed" else "success",
                 _clean(details), _clean(ip, 60)))
    except Exception as exc:  # noqa: BLE001
        print(f"Audit log write failed: {type(exc).__name__}: {exc}")


def _where(f: dict):
    sql, args = [], []

    def eq(col, key):
        if f.get(key) not in (None, ""):
            sql.append(f"{col} = ?"); args.append(f[key])
    eq("actor_role", "role"); eq("action", "action"); eq("category", "category")
    eq("candidate_id", "candidate_id"); eq("status", "status")
    if f.get("actor"):
        sql.append("(actor_name LIKE ? OR CAST(actor_id AS TEXT) = ?)"); args += [f"%{f['actor']}%", str(f["actor"]).strip()]
    if f.get("date_from"):
        sql.append("ts >= ?"); args.append(f"{f['date_from']} 00:00:00")
    if f.get("date_to"):
        sql.append("ts <= ?"); args.append(f"{f['date_to']} 23:59:59")
    if f.get("q"):
        like = f"%{f['q']}%"
        sql.append("(action LIKE ? OR details LIKE ? OR actor_name LIKE ? OR candidate_name LIKE ? OR entity LIKE ?)")
        args += [like] * 5
    return (" WHERE " + " AND ".join(sql)) if sql else "", args


def query(filters: dict, page: int = 1, page_size: int = 25, everything: bool = False) -> dict:
    """Filtered rows, newest first. everything=True ignores paging (used by exports)."""
    if not _READY:
        init()
    where, args = _where(filters or {})
    with core.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS n FROM audit_log{where}", args).fetchone()["n"]
        sql = f"SELECT * FROM audit_log{where} ORDER BY id DESC"
        if not everything:
            page = max(1, int(page)); page_size = min(200, max(1, int(page_size)))
            sql += " LIMIT ? OFFSET ?"; args = args + [page_size, (page - 1) * page_size]
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        actions = [r["action"] for r in conn.execute("SELECT DISTINCT action FROM audit_log ORDER BY action")]
        cats = [r["category"] for r in conn.execute("SELECT DISTINCT category FROM audit_log WHERE category != '' ORDER BY category")]
    return {"total": total, "page": page, "page_size": page_size, "rows": rows, "actions": actions, "categories": cats}


# ---------- automatic logging of every request that changes something ----------
# (method, regex, category, friendly action). First match wins.
_RULES = [
    ("POST", r"^/api/auth/signup$", "Account", "Candidate registered an account"),
    ("POST", r"^/api/auth/login$", "Account", "Signed in"),
    ("POST", r"^/api/auth/logout$", "Account", "Signed out"),
    ("POST", r"^/api/candidate/profile", "Profile", "Candidate saved profile"),
    ("POST", r"^/api/documents/submit", "Documents", "Candidate submitted documents for review"),
    ("PUT", r"^/api/documents/", "Documents", "Candidate uploaded a document"),
    ("DELETE", r"^/api/documents/", "Documents", "Candidate removed a document"),
    ("PUT", r"^/api/candidate/tasks/\d+/file", "Tasks", "Joiner uploaded a task file"),
    ("POST", r"^/api/candidate/tasks/\d+/submit", "Tasks", "Joiner submitted a task"),
    ("POST", r"^/api/hr/candidates/\d+/validate-documents", "Documents", "HR validated documents"),
    ("POST", r"^/api/hr/candidates/validate-selected", "Documents", "HR validated selected candidates"),
    ("POST", r"^/api/hr/candidates/\d+/readiness-check", "RPA", "Intake bot readiness check"),
    ("POST", r"^/api/hr/candidates/\d+/approve", "Approval", "HR approved candidate"),
    ("POST", r"^/api/hr/candidates/\d+/reject", "Approval", "HR rejected candidate"),
    ("POST", r"^/api/hr/candidates/\d+/create-employee", "Odoo", "HR created Odoo employee"),
    ("POST", r"^/api/hr/candidates/\d+/tasks/from-odoo", "Tasks", "HR assigned Odoo template tasks"),
    ("POST", r"^/api/hr/candidates/\d+/completion-report", "Report", "HR re-sent the completion report"),
    ("POST", r"^/api/hr/candidates/\d+/tasks/by-project", "Tasks", "HR ran the project task bot"),
    ("POST", r"^/api/hr/candidates/\d+/tasks$", "Tasks", "HR assigned a custom task"),
    ("PUT", r"^/api/hr/candidates/\d+/project", "Tasks", "HR set the joiner's project"),
    ("DELETE", r"^/api/hr/tasks/\d+", "Tasks", "HR deleted a task"),
    ("POST", r"^/api/hr/tasks/\d+/review", "Tasks", "HR reviewed a task"),
    ("POST", r"^/api/it/tasks/\d+/review", "Tasks", "IT team reviewed a task"),
    ("POST", r"^/api/hr/candidates/\d+/onboarding/start", "Odoo", "HR started the Odoo checklist"),
]
# GET requests that are worth recording (downloads / views of personal data / exports)
_GET_RULES = [
    (r"^/api/hr/candidates/\d+/validation-report", "Documents", "HR opened the validation report"),
    (r"^/api/hr/candidates/\d+/rpa-report", "RPA", "HR opened the RPA bot report"),
    (r"^/api/hr/tasks/\d+/file", "Tasks", "HR opened a submitted task file"),
    (r"^/api/it/tasks/\d+/file", "Tasks", "IT team opened a submitted task file"),
    (r"^/api/hr/candidates/\d+/documents/[^/]+/file", "Documents", "HR opened a candidate document"),
    (r"^/api/hr/reports/onboarding", "Export", "HR downloaded the onboarding report"),
]
_SKIP = (r"^/api/notifications",)  # the page polls this; do not log reads


def classify(method: str, path: str):
    if method == "GET":
        for rx, cat, act in _GET_RULES:
            if re.search(rx, path):
                return cat, act
        return None
    for m, rx, cat, act in _RULES:
        if m == method and re.search(rx, path):
            return cat, act
    if path.startswith("/api/"):
        return "Other", f"{method} {re.sub(r'/[0-9]+', '/{id}', path)}"
    return None


def install(app, cookie_name: str) -> None:
    """Add the middleware that records every state-changing /api/ request."""
    from starlette.requests import Request

    @app.middleware("http")
    async def _audit(request: Request, call_next):
        path = request.url.path
        found = classify(request.method, path) if path.startswith("/api/") else None
        if found and any(re.search(s, path) for s in _SKIP):
            found = None
        response = await call_next(request)
        if not found:
            return response
        try:
            category, action = found
            actor = core.user_from_token(request.cookies.get(cookie_name))
            if path == "/api/auth/login":
                m = re.search(rf"{cookie_name}=([^;]+)", response.headers.get("set-cookie", ""))
                actor = core.user_from_token(m.group(1)) if m else None
                if not actor:
                    action = "Sign-in failed"
            cand = re.search(r"/candidates/(\d+)", path)
            cand_id = int(cand.group(1)) if cand else (actor["id"] if actor and actor["role"] == "candidate" else None)
            ent = re.search(r"/(tasks|documents)/(\d+)", path)
            entity = f"{ent.group(1)[:-1]} #{ent.group(2)}" if ent else ""
            if ent and ent.group(1) == "tasks" and not cand_id:
                with core.connect() as conn:
                    r = conn.execute("SELECT candidate_id FROM joinee_tasks WHERE id = ?", (int(ent.group(2)),)).fetchone()
                cand_id = r["candidate_id"] if r else None
            ok = response.status_code < 400
            record(action, actor=actor, category=category, candidate_id=cand_id, entity=entity,
                   status="success" if ok else "failed",
                   details=f"{request.method} {re.sub(r'[?].*', '', path)} -> {response.status_code}",
                   ip=request.client.host if request.client else "")
        except Exception as exc:  # noqa: BLE001
            print(f"Audit middleware error: {type(exc).__name__}: {exc}")
        return response