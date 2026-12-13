from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    StreamingResponse,
)

from backend.config import STATIC
from backend.report_catalogue.queries import reports, visuals
from backend.report_catalogue.store import (
    find_image,
    report_path,
)
from backend.services.exports import clean_filename, convert_visual

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home():
    return (STATIC / "index.html").read_text(encoding="utf-8")


router.add_api_route("/api/reports", reports)
router.add_api_route("/api/visuals", visuals)


@router.get("/api/visual/{report}/{kind}/{name}")
def image(report: str, kind: str, name: str):
    return FileResponse(
        find_image(report, kind, name),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/api/csv/{report}/{kind}/{name}")
def visual_csv(report: str, kind: str, name: str):
    find_image(report, kind, name)
    try:
        data = convert_visual(report, kind, name)
    except ValueError as e:
        raise HTTPException(404, str(e))
    filename = clean_filename(name)
    return StreamingResponse(
        iter([data.encode("utf-8-sig")]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/pdf/{report}")
def pdf_file(report: str):
    p = report_path(report)
    if not p.is_file():
        raise HTTPException(404, "PDF not found")
    return FileResponse(p, media_type="application/pdf")
