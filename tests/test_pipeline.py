import tempfile
from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient

from backend.api.inspector import make_app
from backend.page_parser.config import Settings
from backend.page_parser.extraction import save_selection
from backend.page_parser.report_parser import parse_report


def test_local_flow():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        pdf = root / "Rapport_Test.pdf"
        out = root / "parsed" / "Rapport_Test"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_text(
            (55, 80), "BILAN NATIONAL ELECTRICITE 2015", fontsize=19, fontname="hebo"
        )
        pg.insert_text((55, 115), "Voici les donnees de production.", fontsize=11)
        # Table with ruled boundaries to test native table extraction.
        for x in (55, 230, 325, 420):
            pg.draw_line((x, 175), (x, 255), color=(0, 0, 0))
        for y in (175, 201, 228, 255):
            pg.draw_line((55, y), (420, y), color=(0, 0, 0))
        for y, row in [
            (193, ["Type", "2014", "2015"]),
            (219, ["Gaz", "100", "110"]),
            (246, ["Eolien", "50", "60"]),
        ]:
            for x, value in zip((62, 238, 334), row):
                pg.insert_text((x, y), value, fontsize=10)
        pg.insert_text((55, 300), "EVOLUTION PRODUCTION", fontsize=16, fontname="hebo")
        pg.draw_rect(fitz.Rect(65, 335, 360, 530), color=(0, 0, 0))
        for x, y, h in [(115, 400, 100), (200, 360, 140), (285, 380, 120)]:
            pg.draw_rect(
                fitz.Rect(x, y, x + 20, 500), color=(0, 0.5, 0.4), fill=(0, 0.5, 0.4)
            )
        doc.save(pdf)
        doc.close()
        settings = Settings(
            reports_dir=root,
            parsed_dir=root / "parsed",
            render_dpi=100,
            ocr_dpi=100,
            ocr_languages="eng",
        )
        assert parse_report(pdf, out, settings) == 1
        assert (out / "pages/page_001.png").exists()
        assert (
            "# BILAN NATIONAL ELECTRICITE 2015"
            in (out / "text/page_001.md").read_text()
        )
        b = {"x0": 55 / 595, "y0": 175 / 842, "x1": 420 / 595, "y1": 255 / 842}
        table = save_selection(pdf, out, "table", 1, b, 0)
        assert table["csv"] and (out / table["csv"]).is_file()
        assert table["title"] == "Bilan national electricite 2015"
        fig = save_selection(
            pdf,
            out,
            "figure",
            1,
            {"x0": 65 / 595, "y0": 335 / 842, "x1": 360 / 595, "y1": 530 / 842},
            90,
        )
        assert fig["rotation"] == 90 and (out / fig["image"]).exists()
        from PIL import Image

        im = Image.open(out / fig["image"])
        assert im.width < im.height
        client = TestClient(make_app(pdf, out))
        assert client.get("/api/info").json()["page_count"] == 1
        assert len(client.get("/api/objects").json()) == 2
        assert client.get("/api/page/1").status_code == 200
        assert client.get("/api/artifact/" + table["id"] + "/csv").status_code == 200
        assert client.get("/api/artifact/x/other").status_code == 400
        print(
            "PASS: render, markdown, heading, select table, CSV, figure rotation, REST UI, metadata"
        )


if __name__ == "__main__":
    test_local_flow()
