from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.config import REPORTS
from backend.errors import Conflict
from backend.services.jobs import start_job

router = APIRouter()


@router.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    if not re.fullmatch(r"Rapport_Annuel_steg_(?:19|20)\d{2}_fr\.pdf", name):
        raise HTTPException(400, "Expected filename Rapport_Annuel_steg_YYYY_fr.pdf")
    REPORTS.mkdir(parents=True, exist_ok=True)
    dest = REPORTS / name
    if dest.exists():
        raise HTTPException(409, "PDF already exists; select it from the list")
    size = 0
    limit = 150 * 1024 * 1024
    try:
        with dest.open("xb") as fh:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "PDF exceeds 150 MB")
                fh.write(chunk)
        with dest.open("rb") as fh:
            if fh.read(5) != b"%PDF-":
                raise HTTPException(400, "Uploaded file is not a PDF")
    except FileExistsError:
        raise Conflict("PDF already exists")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return {"report": dest.stem, "job": start_job("prepare", dest.stem)}
