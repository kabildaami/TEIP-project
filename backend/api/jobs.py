from __future__ import annotations

from fastapi import APIRouter

from backend.report_catalogue.store import (
    find_image,
)
from backend.services.jobs import cancel_job, job, start_job

router = APIRouter()


@router.post("/api/parse/cancel/{jid}")
@router.post("/api/jobs/{jid}/cancel")
def cancel(jid: str):
    return cancel_job(jid)


@router.post("/api/jobs/prepare/{report}")
def prepare(report: str):
    return start_job("prepare", report)


@router.post("/api/jobs/extract-all/{report}")
def extract_all(report: str):
    return start_job("extract_all", report)


@router.post("/api/jobs/extract-one/{report}/{kind}/{name}")
def extract_one(report: str, kind: str, name: str):
    find_image(report, kind, name)
    return start_job("extract_one", report, kind, name)


@router.get("/api/jobs/{jid}")
def status(jid: str):
    return job(jid)
