from collections import Counter
from datetime import datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from .models import DoseLog

FONT_DIR = Path(reportlab.__file__).parent / "fonts"
for name, filename in (("VisitSans", "Vera.ttf"), ("VisitBold", "VeraBd.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / filename)))


def visit_pdf(patient):
    now = timezone.localtime()
    first = now.date() - timedelta(days=6)
    start = timezone.make_aware(datetime.combine(first, time.min))
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=40, rightMargin=40,
                            topMargin=45, bottomMargin=48, title="MediCare+ | Visit report")
    story = []

    def paragraph(value, size=10, bold=False):
        style = ParagraphStyle("text", fontName="VisitBold" if bold else "VisitSans",
                               fontSize=size, leading=size * 1.38, textColor=colors.HexColor("#183E38"))
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def heading(value):
        story.extend([Spacer(1, 12), paragraph(value, 15, True), Spacer(1, 5)])
        story[-2].keepWithNext = True
        story[-1].keepWithNext = True

    def table(headers, rows, widths, empty):
        if not rows:
            story.append(paragraph(empty))
            return
        data = [[paragraph(v, 9, True) for v in headers]]
        data.extend([paragraph(v, 9) for v in row] for row in rows)
        grid = LongTable(data, colWidths=widths, repeatRows=1, splitInRow=1, hAlign="LEFT")
        grid.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DFEDE4")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAF8EF")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        story.append(grid)

    def stamp(value):
        return timezone.localtime(value).strftime("%d %b %Y, %H:%M")

    story.extend([paragraph("MediCare+", 13, True), paragraph("Visit report", 26, True),
                  paragraph(f"{patient.get_full_name() or patient.username}  (@{patient.username})", 13),
                  paragraph(f"Reporting period: {first:%d %b %Y} through {stamp(now)} ({now.tzname()})")])
    upcoming = patient.appointments.filter(cancelled=False, starts_at__gte=now)
    heading("Upcoming appointments")
    table(["Date and time", "Clinic / doctor", "Location"],
          [(stamp(v.starts_at), "\n".join(filter(None, [v.clinic, v.doctor])), v.location or "—")
           for v in upcoming], [145, 195, 160], "No upcoming appointment recorded.")
    next_visit = upcoming.first()
    if next_visit and next_visit.questions:
        heading("Questions for my next visit")
        story.append(paragraph(next_visit.questions))
    heading("Current medicines and schedule")
    meds = patient.medications.prefetch_related("schedules")
    table(["Medicine", "Current schedule", "Saved instructions"],
          [(f"{m.name}\n{m.dosage}", "\n".join(f"{s.days_label} · {s.time:%H:%M}" for s in m.schedules.all())
            or "No reminder times", f"{m.units_per_dose} unit(s) per dose\n{m.instructions}") for m in meds],
          [140, 180, 180], "No medicines recorded.")
    logs = list(DoseLog.objects.filter(medication__user=patient, due_at__range=(start, now))
                .select_related("medication").order_by("due_at", "pk"))
    counts = Counter()
    rows = []
    for log in logs:
        state = log.status
        if state == "pending" and log.due_at + timedelta(minutes=patient.grace_minutes) <= now:
            state = "unconfirmed"
        counts[state] += 1
        rows.append((stamp(log.due_at), log.medication.name,
                     dict(DoseLog.Status.choices)[state], stamp(log.responded_at) if log.responded_at else "—"))
    heading("Dose progress over seven days")
    story.append(paragraph(f"{counts['taken']} marked taken · {counts['skipped']} skipped · "
                           f"{counts['unconfirmed']} unconfirmed · {counts['pending']} awaiting response", 11, True))
    story.append(paragraph("Based on saved dose records. Taken is a patient entry. Unconfirmed means no response was recorded."))
    if logs:
        progress = 100 * counts["taken"] / len(logs)
        story.append(paragraph(f"{counts['taken']} of {len(logs)} logged dose slots marked taken ({progress:.0f}%)."))
    heading("Blood pressure log")
    readings = patient.bp_readings.filter(measured_at__range=(start, now)).order_by("measured_at")
    table(["Measured at", "Blood pressure", "Pulse", "Patient note"],
          [(stamp(r.measured_at), f"{r.systolic}/{r.diastolic} mmHg", str(r.pulse or "—"), r.note)
           for r in readings], [144, 113, 55, 188], "No readings recorded in this period.")

    heading("Detailed dose record")
    table(["Scheduled for", "Medicine", "Recorded status", "Response time"], rows,
          [135, 120, 110, 135], "No dose records for this period.")

    def footer(canvas, document):
        canvas.setFont("VisitSans", 8)
        canvas.drawString(40, 24, f"MediCare+  |  Patient record #{patient.pk}  |  Generated {stamp(now)}")
        canvas.drawRightString(A4[0]-40, 24, f"Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
