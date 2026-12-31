"""Dark and green theme shared by the verification report and the completion report (matches the portal).

page(...) builds the HTML, to_pdf(...) turns it into a PDF with a dark background and a footer on every page.
No personal numbers are ever written here: callers pass labels and statuses only.
"""
import os
from html import escape

BG = "#1c1c1c"; PANEL = "#242b24"; BAR = "#2f4a2f"; HEAD = "#1b331b"; LINE = "#3a3f3a"
GREEN = "#3fa535"; LIME = "#5ed84f"; RED = "#c0392b"; AMBER = "#b8741a"; MUTED = "#9aa39a"; TEXT = "#f0f0f0"

CSS = f"""
body {{ font-family: Helvetica, Arial, sans-serif; color: {TEXT}; font-size: 10pt; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ vertical-align: top; }}
.hero {{ background-color: {HEAD}; padding: 14px 16px; }}
.hero h1 {{ font-size: 17pt; margin: 0; color: #ffffff; }}
.hero p {{ font-size: 9pt; margin: 6px 0 0 0; color: {LIME}; font-weight: bold; }}
.info td {{ background-color: {PANEL}; padding: 8px 12px; width: 50%; border: 1px solid {LINE}; }}
.lbl {{ font-size: 7.5pt; color: {MUTED}; }}
.val {{ font-size: 11pt; font-weight: bold; color: #ffffff; }}
.banner {{ padding: 12px 16px; }}
.banner h2 {{ font-size: 14pt; margin: 0; color: #ffffff; }}
.banner p {{ font-size: 9pt; margin: 4px 0 0 0; color: #ffffff; }}
.tile {{ text-align: center; padding: 14px 4px; color: #ffffff; }}
.tile b {{ font-size: 22pt; }}
.tile span {{ font-size: 8pt; }}
.sec {{ background-color: {BAR}; padding: 6px 12px; font-weight: bold; font-size: 9.5pt; color: #ffffff; }}
.th {{ background-color: {HEAD}; padding: 6px 10px; font-size: 8pt; font-weight: bold; color: #ffffff; }}
.doc {{ background-color: {BAR}; padding: 6px 10px; font-weight: bold; color: #ffffff; }}
.c {{ padding: 5px 10px; border-bottom: 1px solid {LINE}; font-size: 9.5pt; }}
.f {{ color: {MUTED}; }}
.ok {{ color: {LIME}; font-weight: bold; font-size: 8.5pt; }}
.bad {{ color: #ff6b5c; font-weight: bold; font-size: 8.5pt; }}
.wait {{ color: #e0a040; font-weight: bold; font-size: 8.5pt; }}
.pill {{ text-align: center; padding: 5px 8px; font-weight: bold; font-size: 8.5pt; color: #ffffff; }}
.note {{ color: {MUTED}; font-size: 8pt; padding: 10px 2px; }}
"""


def _info(pairs):
    cells = [f'<td><span class="lbl">{escape(l.upper())}</span><br><span class="val">{escape(str(v) or "-")}</span></td>' for l, v in pairs]
    if len(cells) % 2:
        cells.append("<td></td>")
    rows = "".join("<tr>" + "".join(cells[i:i + 2]) + "</tr>" for i in range(0, len(cells), 2))
    return f'<table class="info">{rows}</table>'


def _tiles(tiles):
    w = 100 // max(1, len(tiles))
    cells = "".join(f'<td class="tile" style="background-color:{c}; width:{w}%;"><b>{n}</b><br><span>{escape(t)}</span></td>' for n, t, c in tiles)
    return f'<table><tr>{cells}</tr></table>'


def page(title: str, company: str, info, banner_title: str, banner_text: str, banner_color: str, tiles, body: str, note: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body>
<div class="hero"><h1>{escape(title)}</h1><p>{escape(company.upper())}</p></div>
<p></p>{_info(info)}<p></p>
<div class="banner" style="background-color:{banner_color};"><h2>{escape(banner_title)}</h2><p>{escape(banner_text)}</p></div>
<p></p>{_tiles(tiles)}<p></p>
{body}
<p class="note">{escape(note)}</p></body></html>"""


def to_pdf(html: str, footer: str):
    """HTML -> PDF with a dark page background and a footer line. None if the PDF cannot be built."""
    import discrepancy_mailer as mailer
    raw = mailer.build_report_pdf(html)
    if not raw:
        return None
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        def rgb(h):
            h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        doc = fitz.open(stream=raw, filetype="pdf")
        n = doc.page_count
        for i, page in enumerate(doc, start=1):
            r = page.rect
            page.draw_rect(r, color=None, fill=rgb(BG), overlay=False)   # behind the text
            page.insert_text((36, r.height - 20), footer, fontsize=7.5, color=rgb(MUTED))
            label = f"Page {i}"
            page.insert_text((r.width - 36 - 6 * len(label), r.height - 20), label, fontsize=7.5, color=rgb(MUTED))
        out = doc.tobytes(garbage=3, deflate=True)
        doc.close()
        return out
    except Exception as exc:  # noqa: BLE001
        import logging
        logging.getLogger("aarambh.report_theme").error("Theme step failed (%s); using the plain PDF.", type(exc).__name__)
        return raw
