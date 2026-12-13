from __future__ import annotations

import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from backend.analysis.commands import analyze_visual, api_environment, rebuild_database
from backend.config import BASE, PARSED, REPORTS
from backend.errors import Conflict, InvalidInput, Missing
from backend.page_parser.config import Settings
from backend.page_parser.report_parser import parse_report
from backend.report_catalogue.store import (
    display_name,
    find_image,
    list_visuals,
    output_path,
    report_path,
    valid_report,
)
from backend.services.exports import clean_filename, convert_visual

LOCK = threading.RLock()
JOBS = {}
ACTIVE = {}


def _progress(
    jid,
    *,
    current=None,
    phase=None,
    completed=None,
    total=None,
    message=None,
    event=None,
):
    with LOCK:
        j = JOBS[jid]
        if current is not None:
            j["current_visual"] = current
        if phase is not None:
            j["phase"] = phase
        if completed is not None:
            j["completed"] = completed
        if total is not None:
            j["total"] = total
        if message is not None:
            j["message"] = message
        if total is not None or completed is not None:
            j["percentage"] = round(
                100 * j.get("completed", 0) / max(1, j.get("total", 1)), 1
            )
        if (
            j.get("started")
            and j.get("completed", 0) > 0
            and j.get("status") == "running"
        ):
            elapsed = time.time() - j["started"]
            c = j["completed"]
            t = j.get("total", 0)
            j["eta_seconds"] = round(elapsed / c * max(0, t - c))
        if event:
            events = j["events"]
            events.append({"time": time.time(), "text": event})
            del events[:-80]


def _run_command(jid, label, cmd):
    proc = subprocess.Popen(
        cmd,
        cwd=BASE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=api_environment(),
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    with LOCK:
        JOBS[jid]["pid"] = proc.pid
    for line in proc.stdout:
        with LOCK:
            logs = JOBS[jid]["logs"]
            logs.append(line.rstrip())
            del logs[:-350]
    proc.wait()
    if proc.returncode:
        raise RuntimeError(
            f"{label} failed (exit {proc.returncode}); see logs. Saved analyses remain available."
        )


class ParsingCancelled(Exception):
    pass


def execute(job_id, action, report, kind=None, name=None):
    with LOCK:
        JOBS[job_id].update(status="running", started=time.time())
    root = output_path(report)
    try:
        if action == "prepare":
            prepare_pdf(job_id, report, root)
        else:
            extract_visuals(job_id, report, root, action, kind, name)
        with LOCK:
            if action == "prepare" and JOBS[job_id].get("cancel_requested"):
                raise ParsingCancelled("PDF parsing canceled by user")
            JOBS[job_id].update(
                status="success",
                message="Completed",
                percentage=100,
                eta_seconds=0,
                finished=time.time(),
            )
    except ParsingCancelled:
        with LOCK:
            can_clean = JOBS[job_id].get("cleanup_allowed", False)
        if can_clean and root.exists():
            shutil.rmtree(root, ignore_errors=True)
        _progress(job_id, event="PDF parsing canceled; temporary pages removed")
        with LOCK:
            JOBS[job_id].update(
                status="canceled",
                message="PDF parsing canceled",
                eta_seconds=None,
                finished=time.time(),
            )
    except Exception as ex:
        _progress(job_id, event="Error: " + str(ex))
        with LOCK:
            JOBS[job_id].update(
                status="error", message=str(ex), eta_seconds=None, finished=time.time()
            )
    finally:
        with LOCK:
            if ACTIVE.get(report) == job_id:
                ACTIVE.pop(report, None)


def start_job(action, report, kind=None, name=None):
    valid_report(report)
    with LOCK:
        active = ACTIVE.get(report)
        if active and JOBS[active]["status"] in ("pending", "running"):
            raise Conflict("A job is already running for this report")
        jid = uuid.uuid4().hex[:12]
        JOBS[jid] = {
            "id": jid,
            "report": report,
            "action": action,
            "kind": kind,
            "name": name,
            "status": "pending",
            "message": "Queued",
            "logs": [],
            "events": [],
            "percentage": 0,
            "completed": 0,
            "total": 0,
            "eta_seconds": None,
            "current_visual": None,
            "phase": "queued",
            "created": time.time(),
            "cancel_requested": False,
        }
        ACTIVE[report] = jid
    threading.Thread(
        target=execute, args=(jid, action, report, kind, name), daemon=True
    ).start()
    return JOBS[jid]


def cancel_job(jid: str):
    with LOCK:
        item = JOBS.get(jid)
        if item is None:
            raise Missing("Job not found")
        if item["action"] != "prepare":
            raise InvalidInput("Only PDF parsing can be canceled here")
        if item["status"] in ("success", "error", "canceled"):
            return dict(item)
        item["cancel_requested"] = True
        item["message"] = "Canceling PDF parsing…"
        item["phase"] = "canceling"
        return dict(item)


def job(jid: str):
    with LOCK:
        if jid not in JOBS:
            raise Missing("Job not found")
        return dict(JOBS[jid])


def prepare_pdf(job_id, report, root):
    p = report_path(report)
    if not p.is_file():
        raise FileNotFoundError(p)
    settings = Settings(
        reports_dir=REPORTS,
        parsed_dir=PARSED,
        render_dpi=160,
        ocr_dpi=300,
        ocr_languages="fra+eng",
    )
    with LOCK:
        JOBS[job_id]["cleanup_allowed"] = not root.exists()

    def on_page(completed, total, page_number, status):
        with LOCK:
            if JOBS[job_id].get("cancel_requested"):
                raise ParsingCancelled("PDF parsing canceled by user")
        title = f"Page {completed} of {total}" if total else "Reading PDF"
        _progress(
            job_id,
            total=total,
            completed=completed,
            phase="parsing",
            message=title,
            event=(
                f"Page {page_number}/{total} · {status}"
                if page_number
                else ("PDF opened" if status == "started" else None)
            ),
        )
        with LOCK:
            JOBS[job_id]["pages_completed"] = completed
            JOBS[job_id]["pages_total"] = total
            JOBS[job_id]["page_status"] = status

    with LOCK:
        if JOBS[job_id].get("cancel_requested"):
            raise ParsingCancelled("PDF parsing canceled by user")
    _progress(
        job_id,
        phase="parsing",
        message="Opening PDF…",
        event="Started PDF parsing",
    )
    parse_report(p, root, settings, force=False, progress_callback=on_page)
    _progress(job_id, message="PDF ready", event="PDF parsing completed")


def extract_visuals(job_id, report, root, action, kind, name):
    selected = []
    if action == "extract_all":
        selected = [
            (k, p.name) for k in ("figure", "table") for p in list_visuals(report, k)
        ]
    elif action == "extract_one":
        selected = [(kind, name)]
    if not selected:
        raise ValueError("No visuals found for extraction")
    # Reserve last step for rebuilding shared figure + table datasets.
    total = len(selected) + 1
    _progress(
        job_id,
        total=total,
        completed=0,
        phase="analysis",
        message="Starting visual extraction…",
        event=f"Queued {len(selected)} visuals",
    )
    for i, (k, filename) in enumerate(selected):
        image = find_image(report, k, filename)
        title = display_name(Path(filename))
        category = "Figure" if k == "figure" else "Table"
        _progress(
            job_id,
            current={
                "kind": k,
                "name": filename,
                "title": title,
                "index": i + 1,
                "count": len(selected),
            },
            completed=i,
            phase="analysis",
            message=f"{category} {i + 1}/{len(selected)} · {title}",
            event=f"Analyzing {category.lower()} {i + 1}/{len(selected)}: {title}",
        )
        _run_command(job_id, category + " analyzer", analyze_visual(report, k, image))
        _progress(
            job_id,
            completed=i + 1,
            event=f"Finished {category.lower()}: {title}",
        )
    if action == "extract_one":
        _progress(
            job_id,
            current=None,
            phase="csv",
            message="Building clean visual CSV…",
            event="Converting only the selected visual JSON to a clean CSV",
        )
        content = convert_visual(report, kind, name)
        export_dir = root / "visual_csv_exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        filename = clean_filename(name)
        (export_dir / filename).write_text(content, encoding="utf-8-sig", newline="")
        with LOCK:
            JOBS[job_id]["download_url"] = (
                f"/api/csv/{quote(report)}/{kind}/{quote(name)}"
            )
        _progress(
            job_id,
            completed=total,
            phase="done",
            message="Clean CSV ready",
            event=f"CSV ready: {filename}",
        )
    else:
        _progress(
            job_id,
            current=None,
            phase="csv",
            message="Integrating JSON analyses into CSV datasets…",
            event="Building report CSV database",
        )
        _run_command(job_id, "Integrated CSV conversion", rebuild_database(report))
        _progress(
            job_id,
            completed=total,
            phase="done",
            message="All CSV datasets ready",
            event="CSV integration finished",
        )
