"""Construct process arguments for the batch CLI without invoking a shell."""

import os
import re
import sys
from pathlib import Path

from backend.config import BASE, PARSED, SCRIPT_DIR


def api_environment():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BASE)
    if env.get("OPENROUTER_API_KEY"):
        return env
    for file in (BASE / ".env", SCRIPT_DIR / ".env"):
        if file.is_file():
            for line in file.read_text(encoding="utf-8-sig").splitlines():
                if re.match(r"\s*(?:export\s+)?OPENROUTER_API_KEY\s*=", line):
                    value = line.split("=", 1)[1].strip().strip("\"'")
                    if value:
                        env["OPENROUTER_API_KEY"] = value
                        return env
    return env


def analyze_visual(report: str, k: str, image: Path):
    filename = image.name
    root = PARSED / report
    module = "analyze_figures" if k == "figure" else "analyze_tables"
    cmd = [
        sys.executable,
        "-m",
        "backend.analysis." + module,
        report,
        "--root",
        str(PARSED),
        "--input",
        str(image.parent),
        "--output",
        str(root / ("tables" if k == "table" else "figures_filtered") / "vlm_analysis"),
        "--files",
        filename,
    ]
    return cmd


def rebuild_database(report: str):
    root = PARSED / report
    if (root / "tables" / "vlm_analysis" / "all_tables.json").is_file():
        cmd = [
            sys.executable,
            "-m",
            "backend.analysis.json_to_csv_tables",
            "--report",
            report,
            "--root",
            str(PARSED),
            "--figures-converter",
            str(SCRIPT_DIR / "json_to_csv.py"),
        ]
    else:
        cmd = [
            sys.executable,
            "-m",
            "backend.analysis.json_to_csv",
            "--report",
            report,
            "--root",
            str(PARSED),
            "--report-year",
            report.split("_")[3],
        ]
    return cmd
