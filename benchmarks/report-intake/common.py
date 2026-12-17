import hashlib
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
root = here / "fixtures"
sys.path.insert(0, str(here.parents[1] / "backend"))
hashes = json.loads((here / "checksums.json").read_text())
for name, digest in hashes.items():
    if (
        Path(name).name != name
        or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
    ):
        raise ValueError(f"Unexpected fixture: {name}")
