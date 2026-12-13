import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from backend.analysis import analyze_figures as app


class TestAnalyzer(unittest.TestCase):
    def test_title_and_page(self):
        f = "Rapport_Annuel_steg_2015_fr_p018_fig003_Production STEG par combustible"
        self.assertEqual(
            app.clean_title(f, "Rapport_Annuel_steg_2015_fr"),
            "Production STEG par combustible",
        )
        self.assertEqual(app.extract_page(f), 18)

    def test_json_parse(self):
        self.assertEqual(
            app.parse_json_from_model('```json\n{"figure_type":"line_chart"}\n```')[
                "figure_type"
            ],
            "line_chart",
        )
        self.assertIsNone(app.parse_json_from_model("not a json"))

    def test_batch_resume(self):
        with tempfile.TemporaryDirectory() as d:
            folder, out = Path(d) / "figures", Path(d) / "results"
            folder.mkdir()
            (folder / "report_p002_fig001_My figure.png").write_bytes(b"fake image")
            args = Namespace(
                files=None,
                max_tokens=None,
                report="report",
                root=d,
                input=str(folder),
                output=str(out),
                model="openrouter/free",
                limit=None,
                delay=0,
                timeout=10,
                retries=0,
                overwrite=False,
                dry_run=False,
                stop_on_429=True,
            )
            with (
                patch.object(app, "get_api_key", return_value="test"),
                patch.object(
                    app,
                    "call_openrouter",
                    return_value={
                        "model": "test/vision",
                        "choices": [
                            {
                                "message": {
                                    "content": '{"figure_type":"bar_chart","description":"test"}'
                                }
                            }
                        ],
                        "usage": {"total_tokens": 10},
                    },
                ) as caller,
            ):
                self.assertEqual(app.analyze(args), 0)
                self.assertEqual(app.analyze(args), 0)
                self.assertEqual(caller.call_count, 1)
            results = json.loads((out / "all_figures.json").read_text(encoding="utf-8"))
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["page"], 2)
            self.assertEqual(results[0]["analysis"]["figure_type"], "bar_chart")


if __name__ == "__main__":
    unittest.main()
