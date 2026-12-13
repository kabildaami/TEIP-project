"""TEIP report-based manual PDF inspector. Run: python main.py Rapport_Annuel_steg_2015_fr"""

import json
from pathlib import Path

import pymupdf as fitz
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import STATIC
from backend.page_parser.extraction import (
    delete_saved_item,
    nearest_title,
    rename_saved_item,
    save_selection,
    selection_to_bbox,
)


class RenameSelection(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class Box(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class Selection(BaseModel):
    kind: str
    page: int
    box: Box
    rotation: int = 0
    title: str | None = None


def make_app(pdf: Path, out: Path):
    app = FastAPI(title="TEIP Report Inspector")
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
    static = STATIC / "inspector" / "index.html"

    @app.get("/", response_class=HTMLResponse)
    def home():
        return static.read_text(encoding="utf-8")

    @app.get("/api/info")
    def info():
        summary = json.loads(
            (out / "metadata" / "report.json").read_text(encoding="utf-8")
        )
        return {
            "report": pdf.stem,
            "page_count": summary["page_count"],
            "output": str(out),
            "source": str(pdf),
        }

    @app.get("/api/page/{page}")
    def page_image(page: int):
        path = out / "pages" / f"page_{page:03d}.png"
        if not path.is_file():
            raise HTTPException(404, "Page not found")
        return FileResponse(
            path, media_type="image/png", headers={"Cache-Control": "no-cache"}
        )

    @app.get("/api/text/{page}")
    def page_text(page: int):
        path = out / "text" / f"page_{page:03d}.md"
        if not path.is_file():
            raise HTTPException(404, "Page text not found")
        return {"markdown": path.read_text(encoding="utf-8")}

    @app.get("/api/selection-title/{page}")
    def title(page: int, x0: float, y0: float, x1: float, y1: float):
        with fitz.open(pdf) as doc:
            if not 1 <= page <= len(doc):
                raise HTTPException(404, "Page not found")
            try:
                rect = selection_to_bbox(
                    dict(x0=x0, y0=y0, x1=x1, y1=y1), doc[page - 1]
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        return nearest_title(out / "metadata", page, rect)

    @app.post("/api/save")
    def save(item: Selection):
        try:
            return save_selection(
                pdf,
                out,
                item.kind,
                item.page,
                item.box.model_dump(),
                item.rotation,
                item.title,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except Exception as exc:
            raise HTTPException(500, f"Extraction failed: {exc}")

    @app.get("/api/objects")
    def objects():
        path = out / "metadata" / "selected_objects.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    @app.patch("/api/objects/{item_id}")
    def rename_object(item_id: str, item: RenameSelection):
        try:
            return rename_saved_item(out, item_id, item.title)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.delete("/api/objects/{item_id}")
    def delete_object(item_id: str):
        try:
            return delete_saved_item(out, item_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/artifact/{item_id}/{format}")
    def artifact(item_id: str, format: str):
        if format not in ("image", "csv"):
            raise HTTPException(400, "Unsupported format")
        path = out / "metadata" / "selected_objects.json"
        records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        entry = next((v for v in records if v["id"] == item_id), None)
        if not entry or not entry.get(format):
            raise HTTPException(404, "Not found")
        actual = (out / entry[format]).resolve()
        if not actual.is_relative_to(out.resolve()) or not actual.is_file():
            raise HTTPException(404, "File not found")
        return FileResponse(actual, filename=actual.name)

    return app
