"""One place that turns rows into a CSV or Excel download.

    return export_utils.respond(rows, COLUMNS, "xlsx", "aarambh-audit-log")

COLUMNS is a list of (key, heading). Spreadsheet formula injection is blocked: a cell that
starts with = + - @ is saved as text.
"""
import csv
import io
from datetime import datetime

from fastapi import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

NO_STORE = {"Cache-Control": "no-store"}


def _safe(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") and not value.lstrip("+-").replace(".", "", 1).isdigit():
        return "'" + value
    return value


def to_csv(rows: list, columns: list) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in columns])
    for r in rows:
        w.writerow([_safe(r.get(k)) for k, _ in columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens it with the right characters


def to_xlsx(rows: list, columns: list, sheet: str = "Export") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet[:31]
    ws.append([h for _, h in columns])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1C1C1C")
        c.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append([_safe(r.get(k)) for k, _ in columns])
    for i, (k, h) in enumerate(columns, 1):
        longest = max([len(str(h))] + [len(str(_safe(r.get(k)))) for r in rows[:300]])
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, longest + 2))
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def respond(rows: list, columns: list, fmt: str, basename: str, sheet: str = "Export") -> Response:
    fmt = (fmt or "csv").lower()
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    if fmt in ("xlsx", "excel"):
        body, mime, ext = to_xlsx(rows, columns, sheet), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    else:
        body, mime, ext = to_csv(rows, columns), "text/csv; charset=utf-8", "csv"
    headers = {**NO_STORE, "Content-Disposition": f'attachment; filename="{basename}-{stamp}.{ext}"'}
    return Response(content=body, media_type=mime, headers=headers)
