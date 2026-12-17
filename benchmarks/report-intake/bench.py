import statistics
import time

from common import root

# isort: split
from app import schemas
from app.services import field_locator as fl
from app.services.source_excerpts import build_excerpts

for name in ("fiction.pdf", "fiction-scan.pdf"):
    pdf = root / name
    wanted = [
        fl.FieldToLocate(k, k, v)
        for k, v in {
            "fault_description": "Water leaking at connector.",
            "root_cause": "Cracked connector",
            "work_performed": "Replaced connector and confirmed no leaks.",
            "labor_hours": 3,
            "components_replaced": [{"part_number": "901234", "quantity": 1}],
            "report_date": "2026-01-15",
        }.items()
    ]
    times = []
    for i in range(32 if name == "fiction.pdf" else 4):
        t = time.perf_counter()
        loc = fl.locate_fields(pdf, wanted)
        fields = {
            k: schemas.FieldLocationOut(
                page=l.page,
                rects=[schemas.RectOut(x=r.x, y=r.y, w=r.w, h=r.h) for r in l.rects],
                matches=l.matches,
                ambiguous=l.ambiguous,
                source=l.source,
            )
            for k, l in loc.fields.items()
        }
        crops = build_excerpts(pdf, loc, wanted, fields)
        times.append(round((time.perf_counter() - t) * 1000, 2))

    print(
        name,
        "ms",
        times,
        "median after 2 warmups",
        statistics.median(times[2:]),
        "excerpts",
        sorted(crops),
    )
