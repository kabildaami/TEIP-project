import tempfile
import unittest
from pathlib import Path

from backend.analysis import analyze_tables as t


class TableTests(unittest.TestCase):
    def test_parse_fenced(self):
        self.assertEqual(
            t.parse_response('```json\n{"rows":[],"columns":[]}\n```')["rows"], []
        )

    def test_structure(self):
        a = {
            "columns": [
                {
                    "column_id": "y2025",
                    "label": "2025",
                    "kind": "year",
                    "year": 2025,
                    "unit": "GWh",
                },
                {
                    "column_id": "share",
                    "label": "Part %",
                    "kind": "share",
                    "year": 2025,
                    "unit": "%",
                },
            ],
            "rows": [
                {
                    "row_id": "r1",
                    "label": "National",
                    "level": 0,
                    "role": "subtotal",
                    "cells": {
                        "y2025": {"raw": "1 259", "value": 1259, "status": "observed"}
                    },
                },
                {
                    "row_id": "r2",
                    "label": "Gaz Miskar",
                    "parent_row_id": "r1",
                    "level": 1,
                    "role": "component",
                    "cells": {
                        "y2025": {"raw": "327", "value": 327, "status": "observed"},
                        "share": {"raw": "25,9", "value": 25.9, "status": "observed"},
                    },
                },
            ],
        }
        self.assertEqual(t.validate(a), [])
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            stats = t.export(
                [
                    {
                        "status": "success",
                        "report": "Rapport_Annuel_steg_2025_fr",
                        "source_image": "demo.png",
                        "page": 8,
                        "analysis": a,
                    }
                ],
                out,
            )
            self.assertEqual(stats["numerical_observations"], 3)
            import csv

            with (out / "observations.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["aggregation_role"], "subtotal")
            self.assertEqual(rows[1]["parent_row_id"], "r1")
            self.assertEqual(rows[2]["unit"], "%")

    def test_missing_no_invention(self):
        a = {
            "columns": [
                {
                    "column_id": "a",
                    "label": "2025",
                    "kind": "year",
                    "year": 2025,
                    "unit": "DT",
                }
            ],
            "rows": [
                {
                    "row_id": "r",
                    "label": "result",
                    "cells": {"a": {"raw": "-", "value": None, "status": "dash"}},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            summary = t.export(
                [
                    {
                        "status": "success",
                        "report": "R_2025",
                        "source_image": "a.png",
                        "analysis": a,
                    }
                ],
                Path(d),
            )
            self.assertEqual(summary["numerical_observations"], 0)
            self.assertEqual(summary["all_cells"], 1)


if __name__ == "__main__":
    unittest.main()
