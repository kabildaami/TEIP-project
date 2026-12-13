from __future__ import annotations

import os
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("TEIP_DATA_DIR", BASE / "data")).expanduser().resolve()
REPORTS = Path(os.getenv("TEIP_REPORTS_DIR", DATA / "reports")).expanduser().resolve()
PARSED = (
    Path(os.getenv("TEIP_PARSED_DIR", DATA / "reports_parsed")).expanduser().resolve()
)
SCRIPT_DIR = BASE / "backend" / "analysis"
STATIC = BASE / "frontend"
