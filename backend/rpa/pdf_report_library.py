"""Robot keyword: Generate PDF Validation Report (ReportLab), verification-report layout."""
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

H = colors.HexColor
NAVY, SLATE, GREEN, RED, AMBER = H("#1d3319"), H("#2f4a29"), H("#3f9e33"), H("#c0392b"), H("#b7791f")
ACCENT, PAGE, INK = H("#5fd84f"), H("#1c1c1c"), H("#eef2ec")
GREY, PALE, LINE, WHITE = H("#9ca89a"), H("#272d25"), H("#35402f"), colors.white
WIDTH = 515
TONE = {"MATCHED": GREEN, "MISMATCHED": RED, "RE-UPLOAD": AMBER, "PENDING": SLATE}
NAMES = {"pan": "PAN Card", "aadhaar": "Aadhaar Card", "bank_proof": "Bank Proof", "edu_10th": "10th Mark Sheet",
         "edu_12th": "12th Mark Sheet", "edu_degree": "Degree Certificate", "experience": "Experience Letter"}

BRIGHT = {"MATCHED": ACCENT, "MISMATCHED": H("#ff7b6b"), "RE-UPLOAD": H("#f0b254"), "PENDING": H("#9fc0ea")}


def text(value, size=8.5, color=INK, bold=False, center=False):
    style = ParagraphStyle("x", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                           leading=size * 1.35, textColor=color, alignment=1 if center else 0)
    return Paragraph(escape(str(value if value not in (None, "") else "—")), style)


def box(rows, widths, *style, **kw):
    table = Table(rows, colWidths=widths, **kw)
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), *style]))
    return table


def pair(label, value):
    return [text(label.upper(), 7.5, GREY), text(value, 10, bold=True)]


def generate_pdf_validation_report(data, path, report_id):
    c, hr = data["candidate"], data["hr"]
    rows, styles, counts = [], [], dict.fromkeys(TONE, 0)
    rows.append([text(h, 7.5, WHITE, True) for h in ("DOCUMENT", "FIELD", "ENTERED VALUE", "EXTRACTED VALUE", "STATUS")])
    for d in data["documents"]:
        fields = [(i, "MATCHED") for i in d.get("matched", [])] + \
                 [(i, "MISMATCHED") for i in d.get("mismatched", []) + d.get("missing", [])]
        status = d.get("status")
        if status == "not_uploaded":
            overall = "PENDING"
        elif status != "completed":
            overall = "RE-UPLOAD"
        else:
            overall = "MISMATCHED" if any(s != "MATCHED" for _, s in fields) else "MATCHED"
        counts[overall] += 1
        y = len(rows)
        kind = str(d.get("document_type", ""))
        name = NAMES.get(kind, kind.replace("_", " ").title())
        rows.append([text(name, bold=True), "", "", "", text(overall, 7.5, WHITE, True, True)])
        styles += [("SPAN", (0, y), (3, y)), ("BACKGROUND", (0, y), (3, y), PALE), ("BACKGROUND", (4, y), (4, y), TONE[overall])]
        for item, result in fields:
            rows.append(["", text(str(item.get("field", "")).replace("_", " ").title(), color=GREY),
                         text(item.get("candidate_value")), text(item.get("document_value")),
                         text(result, 7.5, BRIGHT[result], True)])

    clean = bool(data["documents"]) and counts["MATCHED"] == len(data["documents"])
    decision = hr.get("decision")
    when = datetime.now().strftime("%d %B %Y at %I:%M %p")
    gap = Spacer(1, 12)

    title = box([[text("AARAMBH ONBOARDING VERIFICATION REPORT", 15, WHITE, True)], [text("CATNIP INFOTECH PRIVATE LIMITED", 8.5, ACCENT, True)]],
                [WIDTH], ("BACKGROUND", (0, 0), (-1, -1), NAVY), ("LEFTPADDING", (0, 0), (-1, -1), 14), ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10))
    who = box([[pair("Candidate name", c["full_name"]), pair("Email address", c["email"])],
               [pair("Application ID", f"APP-{c['id']:06d}"), pair("Verification date", when)]],
              [WIDTH / 2] * 2, ("BACKGROUND", (0, 0), (-1, -1), PALE), ("BOX", (0, 0), (-1, -1), .5, LINE))
    head = "EVERYTHING MATCHED" if clean else "SOME DETAILS DID NOT MATCH"
    note = ("All submitted documents match the entered information." if clean
            else "Please check the items marked Mismatched, Re-upload or Pending below.")
    banner = box([[text(head, 13, WHITE, True)], [text(note, 8.5, WHITE)]], [WIDTH],
                 ("BACKGROUND", (0, 0), (-1, -1), GREEN if clean else RED), ("LEFTPADDING", (0, 0), (-1, -1), 14))
    section = box([[text("PERSONAL DETAILS", 8.5, WHITE, True)]], [WIDTH], ("BACKGROUND", (0, 0), (-1, -1), SLATE))
    details = {"Full Name": c["full_name"], **data["personal"], "Mobile Number": c["mobile"]}
    order = ["Full Name", "Gender", "Date of Birth", "Marital Status", "Father / Spouse Name", "Date of Joining", "Mobile Number"]
    cells = [[text(k, 7.5, GREY), text(details.get(k), 9.5, bold=True)] for k in order] + [""]
    personal = box([cells[i:i + 2] for i in range(0, 8, 2)], [WIDTH / 2] * 2)
    cards = box([[[text(n, 20, WHITE, True, True), Spacer(1, 6), text(k, 7.5, WHITE, center=True)] for k, n in counts.items()]],
                [WIDTH / 4] * 4, *[("BACKGROUND", (i, 0), (i, 0), TONE[k]) for i, k in enumerate(counts)],
                ("LINEAFTER", (0, 0), (-2, -1), 8, PAGE), ("BOTTOMPADDING", (0, 0), (-1, -1), 10))
    table = box(rows, [112, 105, 108, 108, 82], ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("LINEBELOW", (0, 1), (-1, -1), .5, LINE), *styles, repeatRows=1)
    action = ("No further action is required." if clean else "Correct the details or upload the documents again, or contact HR.")
    review = [[text("HR REVIEW", 8.5, WHITE, True)],
              [text(f"Decision: {(decision or 'Pending').upper()}" + (f"  ({hr.get('reviewed_at')})" if decision else ""), bold=True)]]
    if hr.get("reason"):
        review.append([text(f"HR comments: {hr['reason']}")])
    review.append([text(action if decision != "rejected" else "Please see the HR comments and contact HR.")])
    closing = box(review, [WIDTH], ("BACKGROUND", (0, 0), (-1, 0), SLATE), ("BACKGROUND", (0, 1), (-1, -1), PALE))

    def footer(canvas, doc):
        canvas.setFillColor(PAGE)
        canvas.rect(0, 0, 595, 842, fill=1, stroke=0)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(GREY)
        canvas.drawString(40, 24, f"Aarambh Onboarding Verification Report · Catnip InfoTech Private Limited · {report_id}")
        canvas.drawRightString(555, 24, f"Page {doc.page}")

    SimpleDocTemplate(str(path), pagesize=(595, 842), leftMargin=40, rightMargin=40, topMargin=36, bottomMargin=42).build(
        [title, gap, who, gap, banner, gap, section, personal, gap, cards, gap, table, gap, closing],
        onFirstPage=footer, onLaterPages=footer)
