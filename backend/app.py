from __future__ import annotations

from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
)
from fastapi.staticfiles import StaticFiles

from backend.api import jobs, library, uploads
from backend.api.inspector import make_app
from backend.config import STATIC
from backend.errors import Conflict, InvalidInput, Missing
from backend.report_catalogue.store import (
    output_path,
    report_path,
    valid_report,
)

app = FastAPI(title="TEIP | Energy intelligence", version="1.0.0")
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

for router in (library.router, jobs.router, uploads.router):
    app.include_router(router)


async def error_response(request, exc):
    return JSONResponse(
        {"detail": str(exc)},
        status_code={InvalidInput: 400, Missing: 404, Conflict: 409}[type(exc)],
    )


for error in (InvalidInput, Missing, Conflict):
    app.add_exception_handler(error, error_response)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/parse_visuals/{report}/")
@app.get("/parse_visuals/{report}")
def inspector_home(report: str):
    p = report_path(report)
    out = output_path(report)
    if not p.is_file():
        raise HTTPException(404, "Report PDF not found")
    if not (out / "metadata" / "report.json").is_file():
        return HTMLResponse(
            '<html><body style="font:18px Arial;padding:50px"><h2>Report not parsed yet</h2><p>Return to dashboard and select Prepare & Open Inspector.</p><a href="/">Dashboard</a></body></html>',
            status_code=409,
        )

    template = (STATIC / "inspector/index.html").read_text(encoding="utf-8")
    controls = (
        (STATIC / "inspector/controls.html")
        .read_text(encoding="utf-8")
        .replace("__REPORT__", report)
    )
    return HTMLResponse(template.replace("</body>", controls + "</body>"))


@lru_cache(maxsize=16)
def inspector(report):
    return make_app(report_path(report), output_path(report))


async def dispatch(scope, receive, send):
    report = valid_report(scope["path_params"]["report"])
    if not report_path(report).is_file():
        raise Missing("Report PDF not found")
    await inspector(report)(scope, receive, send)


app.mount("/parse_visuals/{report}", dispatch)
