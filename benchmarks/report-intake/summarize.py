import json
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Provide the run directory")
paths = sorted(Path(sys.argv[1]).glob("*.stages.json"))
if not paths:
    raise SystemExit("No run records")
for f in paths:
    r = json.loads(f.read_text(encoding="utf8"))
    if not r.get("ok"):
        print(f.name, "failed", r.get("error"))
        continue
    m = r["ms"]
    total = sum(
        m.get(k, 0)
        for k in (
            "inspect",
            "layer",
            "gate",
            "identifiers",
            "local_classify",
            "classify",
            "extract",
            "review",
        )
    )
    fields = r["fields"]
    parts = fields.get("components_replaced") or []
    first = parts[0] if isinstance(parts, list) and isinstance(parts[0], dict) else {}
    checks = [
        *r["classified"],
        r["date"],
        fields.get("labor_hours"),
        first.get("part_number"),
        first.get("qty"),
    ]
    expected = [
        "repair",
        "FACSAria III",
        "P000000000001",
        "WO-00000001",
        "2026-01-15",
        3,
        "901234",
        1,
    ]
    wrong = [
        label
        for label, a, b in zip(
            ["type", "model", "serial", "order", "date", "labor", "part", "quantity"],
            checks,
            expected,
        )
        if a != b
    ]
    print(
        r["case"],
        r["model"],
        r["effort"],
        round(total / 1000, 3),
        "s",
        "mismatches",
        wrong,
        "excerpts",
        len(r["excerpts"]),
    )
    for key, call in r["calls"].items():
        print(" ", key, m.get(key + "_cli"), "ms", call["usage"] or "usage unavailable")
