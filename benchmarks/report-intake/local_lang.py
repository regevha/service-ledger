import sys
import time

from common import root

# isort: split
from app.services import source_excerpts as excerpts
from app.services import translation as trans

if sys.platform != "win32":
    raise SystemExit("Windows OCR only. No language result on this platform.")
cases = ["en-scan.pdf", "en.png", "he-scan.pdf", "he.png"]

rows = []
for name in cases:
    if "text" in name:
        continue
    t = time.perf_counter()
    words = excerpts._scan_original_words(
        root / name, [1], image=name.endswith(".png")
    ).get(1, [])
    text = " ".join(w.text for w in words)
    share = trans.hebrew_share(text)
    rows.append(
        {
            "case": name,
            "seconds": round(time.perf_counter() - t, 3),
            "words": len(words),
            "share": round(share, 3),
            "would_translate": share > trans.settings.hebrew_letter_threshold,
            "expected": name.startswith("he"),
        }
    )
print(rows)
