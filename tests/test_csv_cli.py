import json
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "kind,content",
    [
        ("figures", {"data_points": [{"year": 2020, "value": 123}]}),
        (
            "tables",
            {
                "columns": [{"column_id": "y"}],
                "rows": [{"label": "Energy", "cells": {"y": {"value": 123}}}],
            },
        ),
    ],
)
def test_output_file(tmp_path, kind, content):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(content))
    dest = tmp_path / "exports" / "result.csv"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.analysis.visual_csv_" + kind,
            str(source),
            "--output",
            str(dest),
        ],
        check=True,
    )
    assert "123" in dest.read_text(encoding="utf-8-sig")
