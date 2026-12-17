import json

from common import root

# isort: split
from app import schemas
from app.services import field_locator as fl
from app.services.source_excerpts import build_excerpts

rows = []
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
    y = 310 + i * 8  # Labor heading in the fixture generator
    pdf = root / f"table{i}.pdf"
    wanted = [
        fl.FieldToLocate(
            "components_replaced",
            "Parts Used" if title == "PARTS USED" else "components_replaced",
            []
            if i in (7, 8)
            else [{"part_name": "Blue connector", "part_number": "901234", "qty": 1}],
        ),
        fl.FieldToLocate("labor_hours", "labor_hours", 1),
        fl.FieldToLocate("report_date", "Service date", "2021-04-18"),
    ]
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
    views = build_excerpts(pdf, loc, wanted, fields)
    for k in ["components_replaced", "labor_hours", "report_date"]:
        v = views.get(k)
        words = loc.pages[loc.page_count]
        required = [
            w
            for w in words
            if (
                75 < w.y * 800 < 190
                if k == "components_replaced"
                else y - 15 < w.y * 800 < y + 95 and (w.x < 0.4 or w.x > 0.69)
            )
        ]
        boxes = (
            ([r for pair in v.pairs for r in [pair.title, pair.cell]] or [v.crop])
            if v
            else []
        )

        def contains(w, boxes=boxes):
            return any(
                b.x <= w.x + 0.001
                and b.y <= w.y + 0.001
                and b.x + b.w >= w.x + w.w - 0.001
                and b.y + b.h >= w.y + w.h - 0.001
                for b in boxes
            )

        if k == "report_date":
            required = [w for w in required if w.x < 0.4]
        missing = [w.text for w in required if not contains(w)]
        status = (
            "fallback"
            if not v
            else "incomplete"
            if missing or v.page != loc.page_count
            else "covered"
        )
        rows.append(
            {
                "case": i,
                "field": k,
                "status": status,
                "kind": v.kind if v else None,
                "missing": missing,
                "ambiguous": k == "components_replaced" and i in (8, 9),
            }
        )

baseline = json.loads((root.parent / "coverage.json").read_text())
lost = []
for r in rows:
    old = baseline[str(r["case"])][r["field"]]
    status = r["status"]
    if (old == "covered" and status != "covered") or (
        r["ambiguous"] and status != "fallback"
    ):
        lost.append((r["case"], r["field"]))
    print(r["case"], r["field"], old, "->", status, r["kind"] or "")
if lost:
    raise SystemExit(f"Check regressions: {lost}")
