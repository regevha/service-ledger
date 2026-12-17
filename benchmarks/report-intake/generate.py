import argparse
from pathlib import Path

import pypdfium2 as pdfium
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

parser = argparse.ArgumentParser()
parser.add_argument("destination", type=Path)
parser.add_argument(
    "--font",
    required=True,
    help="Path to a TrueType font supporting Hebrew and English",
)
args = parser.parse_args()
root = args.destination
root.mkdir(parents=True, exist_ok=False)


def fixtures():
    pdfmetrics.registerFont(TTFont("Body", args.font))
    for lang in ("en", "he"):
        path = root / (lang + "-text.pdf")
        c = Canvas(str(path), pagesize=(600, 800), invariant=1)
        c.setFont("Body", 14)
        pairs = [
            ("Service report - Repair", "דוח שירות לתיקון תקלה", ""),
            ("Work order", "מספר הזמנת עבודה", "WO-00000001"),
            ("Instrument", "מכשיר", "BD FACSAria III"),
            ("Serial number", "מספר סידורי", "P000000000001"),
            ("Service date", "תאריך שירות", "15/01/2026"),
            ("Fault description", "תיאור התקלה", ""),
            ("Connector leaking water", "דליפת מים מהמחבר", ""),
            ("Root cause", "סיבת התקלה", ""),
            ("Cracked connector", "סדק במחבר", ""),
            ("Work performed", "עבודה שבוצעה", ""),
            (
                "Replaced connector and confirmed no leaks",
                "המחבר הוחלף ונבדק שאין עוד דליפה",
                "",
            ),
            ("Parts used", "חלקים שהוחלפו", ""),
            ("Blue connector", "מחבר כחול", "901234   x 1"),
            ("Labor hours", "שעות עבודה", "3"),
            ("Travel hours", "שעות נסיעה", "1"),
        ]
        for i, (en, he, val) in enumerate(pairs):
            if lang == "he":
                c.drawRightString(
                    545, 740 - 39 * i, (val + "  :" if val else "") + he[::-1]
                )
            else:
                c.drawString(55, 740 - 39 * i, en + (":  " + val if val else ""))
        c.save()
        with pdfium.PdfDocument(str(path)) as doc:
            image = doc[0].render(scale=1.5).to_pil().copy()
            image.save(root / (lang + ".png"))
            image.thumbnail((320, 427))
            image.save(root / (lang + "-preview.png"))
        c = Canvas(str(root / (lang + "-scan.pdf")), pagesize=(600, 800), invariant=1)
        c.drawImage(str(root / (lang + ".png")), 0, 0, 600, 800)
        c.save()


fixtures()
for i, title in enumerate(
    [
        "PARTS",
        "PARTS",
        "PARTS USED",
        "PARTS",
        "PARTS",
        "PARTS USED",
        "PARTS",
        "PARTS USED",
        None,
        "PARTS",
    ]
):
    pdf = root / f"table{i}.pdf"
    c = Canvas(str(pdf), pagesize=(600, 800), invariant=1)
    c.drawString(40, 755, "Fictional service report")
    if i in (3, 5):
        c.showPage()
    c.setFont("Helvetica", 10)
    x = 40 + 5 * (i % 4)

    def line(y, *cols, x=x, c=c):
        for a, b in zip([x, 280, 430], cols):
            c.drawString(a, 800 - y, b)

    if title:
        line(95, title)
        line(120, "Part In", "Part Number", "Line Qty")
        if i != 7:
            line(143, "Blue connector", "901234", "1")
        if i in (1, 4, 5):
            line(163, "Sensor", "822123", "2")
            line(176, "assembly")
    if i == 9:
        line(215, "PARTS")
        line(238, "Part In", "Part Number", "Line Qty")
        line(261, "Red seal", "772111", "1")
    y = 310 + i * 8
    for j, name in enumerate(["LABOR", "TRAVEL"]):
        top = y + 120 * j
        line(top, name)
        line(
            top + (62 if i == 6 else 35),
            "Start Date And Time",
            "End Date And Time",
            "Total Rounded Hours",
        )
        line(top + (82 if i == 6 else 55), "18/04/2021 10:00", "18/04/2021 11:00", "1")
        if j and i in (1, 5):
            line(top + 75, "18/04/2021 15:00", "18/04/2021 16:00", "1")
    c.save()

pdf = root / "fiction.pdf"
if not pdf.exists():
    c = Canvas(str(pdf), invariant=1)
    for lines in [
        [
            "Service report - Repair",
            "Work Order Number: WO-00000001",
            "Instrument: BD FACSAria III",
            "Serial Number: P000000000001",
            "Service date: 15/01/2026",
            "Subject: Connector leak",
            "Description: Water leaking at connector.",
            "CAUSE",
            "Cracked connector",
            "WORK PERFORMED / SOLUTION COMMENTS",
        ],
        [
            "Replaced connector and confirmed no leaks.",
            "PARTS",
            "Part In                              Part Number                 Line Qty",
            "Blue connector                   901234                        1",
            "LABOR",
            "Start Date And Time                              Total Rounded Hours",
            "15/01/2026 10:00                                  3",
            "TRAVEL",
            "Start Date And Time                              Total Rounded Hours",
            "15/01/2026 09:00                                  1",
        ],
    ]:
        for i, line in enumerate(lines):
            c.drawString(55, 770 - i * 28, line)
        c.showPage()
    c.save()

with pdfium.PdfDocument(str(pdf)) as doc:
    c = Canvas(str(root / "fiction-scan.pdf"), invariant=1)
    for page in doc:
        c.drawImage(
            ImageReader(page.render(scale=1.5).to_pil()), 0, 0, *page.get_size()
        )
        c.showPage()
    c.save()
