from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from backend.analysis.csv_writer import write_csv
from backend.analysis.visual_csv_figures import rows_from_figure
from backend.analysis.visual_csv_tables import rows_from_table
from backend.report_catalogue.store import display_name, visual_analysis_json


def clean_filename(name):
    title = display_name(Path(name))
    title = unicodedata.normalize("NFKD", title)
    title = "".join(ch for ch in title if not unicodedata.combining(ch))
    title = re.sub(r"[^a-zA-Z0-9._ -]+", "", title).strip(" .")
    title = re.sub(r"\s+", "_", title)
    return (title[:110] or "visual") + ".csv"


def convert_visual(report, kind, name):
    doc = visual_analysis_json(report, kind, name)
    if doc is None:
        raise ValueError("Analysis JSON missing; run Extract CSV first")
    header, rows = rows_from_table(doc) if kind == "table" else rows_from_figure(doc)
    return write_csv(header, rows)
