"""Analyze STEG figures with OpenRouter and resume successful cached results."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import PARSED as DEFAULT_PARSED

DEFAULT_ROOT = DEFAULT_PARSED
DEFAULT_REPORT = "Rapport_Annuel_steg_2015_fr"
DEFAULT_MODEL = "google/gemma-4-31b-it"
API_URL = "https://openrouter.ai/api/v1/chat/completions"
SCHEMA_VERSION = "teip.chart_vision.test.v2"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

SYSTEM_PROMPT = """You are a careful scientific-document analyst interpreting one energy-report figure.
Respond using exactly one JSON object only. Do not use markdown. Do not fabricate values.
Record all visual facts that are legible. Distinguish observed text/values from interpretation.
If a value is not explicitly visible, either omit it or mark it null and explain the uncertainty.
The source image is the primary evidence. The filename-derived title is only context.
"""

USER_PROMPT = """Analyze this single figure from a STEG energy report.

Context:
- report: {report}
- title_from_filename: {title}

Return exactly one JSON object with these keys (you may add useful subfields, but keep these top-level keys):
{{
  "title": "actual figure title or best descriptive title",
  "figure_type": "line_chart | bar_chart | stacked_bar_chart | area_chart | stacked_area_chart | pie_chart | scatter_plot | map | infographic | diagram | table_like_figure | photograph | other",
  "language": "language(s) visible in labels",
  "description": "factual visual description",
  "subject": "main KPI or topic",
  "x_axis": {{"label": null, "unit": null, "categories_or_range": null, "scale": null}},
  "y_axis": {{"label": null, "unit": null, "range": null, "scale": null}},
  "legend": [{{"label": "series name", "color": null, "description": null}}],
  "time_period": {{"start": null, "end": null, "granularity": null}},
  "units": [],
  "data_points": [{{"series": null, "category_or_time": null, "value": null, "unit": null, "value_kind": "explicit_label | estimated_from_graph", "notes": null}}],
  "visible_text": [],
  "trends": [],
  "key_observations": [],
  "comparisons": [],
  "uncertainties": [],
  "data_extraction_feasibility": "high | medium | low | not_applicable",
  "confidence": "high | medium | low"
}}

Rules:
- Prefer explicit labels over visual estimation.
- Do not infer exact unlabeled values from a curve or area.
- If some values are printed directly on the figure, extract them.
- If the image is not a standard chart, still describe it accurately.
- Return JSON only.
"""


PRICE_INDEX_CONTEXT = """
SPECIALIZED INSTRUCTIONS FOR MULTI-SERIES PRICE-INDEX LINE CHARTS:
This image contains three colored lines (blue, green, red), spanning 2000–2015.
The values are index points, with base 2000 = 100, NOT prices in dinars and NOT percentages.
Match each value to the correct year AND correct line by following the marker and line color.
Do not use values from adjacent colored series. Preserve exact French legend names.
For every visible label, capture series, year, numeric value, unit='index',
value_kind='explicit_label'; omit year/series combinations with no printed value,
or set value to null and explain in notes. Do not hallucinate values.
Keep the SAME JSON keys and data_points schema as the generic chart prompt.
Reduce unnecessary prose to leave room for all values.
"""


def is_price_index_chart(title: str) -> bool:
    t = title.casefold()
    return ("indice" in t or "indices" in t) and ("prix" in t or "price" in t)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_title(stem: str, report: str) -> str:
    pattern = re.escape(report)
    text = re.sub(rf"^{pattern}_p\d+_(?:fig(?:ure)?|chart)\d+_?", "", stem, flags=re.I)
    text = re.sub(r"^p\d+_(?:fig(?:ure)?|chart)\d+_?", "", text, flags=re.I)
    return text.replace("_", " ").strip() or stem


def extract_page(stem: str) -> int | None:
    match = re.search(r"(?:^|_)p(\d{1,5})(?:_|$)", stem, flags=re.I)
    return int(match.group(1)) if match else None


def get_api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parent / ".env"):
        if not candidate.is_file():
            continue
        for line in candidate.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(
                r"\s*(?:export\s+)?OPENROUTER_API_KEY\s*=\s*(.+?)\s*$", line
            )
            if match:
                value = match.group(1).strip().strip("\"'")
                if value:
                    return value
    return ""


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def parse_json_from_model(content: Any) -> dict[str, Any] | None:
    if isinstance(content, dict):
        return content
    if isinstance(content, list):
        text = "\n".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in content
        ).strip()
    else:
        text = str(content).strip()
    if not text:
        return None
    if text.lower().startswith("user safety:"):
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def classify_exception_message(message: str) -> str:
    lower = message.lower()
    if "http 429" in lower or "rate-limit" in lower or "rate limited" in lower:
        return "rate_limited"
    if "timeout" in lower:
        return "timeout"
    if "http 5" in lower:
        return "server_error"
    if "connection issue" in lower:
        return "connection_error"
    return "error"


def is_success_result(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return payload.get("status") == "success" and isinstance(
        payload.get("analysis"), dict
    )


def build_payload(
    image_path: Path, report: str, title: str, model: str, max_tokens: int | None = None
) -> bytes:
    media_type = mimetypes.guess_type(image_path.name)[0] or "image/png"
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    specialized = is_price_index_chart(title)
    prompt = USER_PROMPT.format(report=report, title=title)
    if specialized:
        prompt += "\n" + PRICE_INDEX_CONTEXT
    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": max_tokens
        if max_tokens is not None
        else (8500 if specialized else 3500),
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{encoded}"},
                    },
                ],
            },
        ],
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def call_openrouter(
    image_path: Path,
    api_key: str,
    report: str,
    title: str,
    model: str,
    timeout: int,
    retries: int,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    body = build_payload(image_path, report, title, model, max_tokens=max_tokens)
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        request = urllib.request.Request(
            API_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://localhost/teip",
                "X-Title": "TEIP Gemma Chart Analyzer",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")[:5000]
            last_error = RuntimeError(f"HTTP {exc.code}: {details}")
            if exc.code not in (429, 500, 502, 503, 504) or attempt >= retries:
                raise last_error
            retry_after = 0.0
            try:
                retry_after = float(exc.headers.get("Retry-After", "0"))
            except (TypeError, ValueError):
                retry_after = 0.0
            time.sleep(
                max(retry_after, min(2 ** (attempt + 1), 60)) + random.uniform(0, 0.5)
            )
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = RuntimeError(f"Connection issue: {exc}")
            if attempt >= retries:
                raise last_error
            time.sleep(min(2 ** (attempt + 1), 60))
    raise last_error or RuntimeError("Unknown API error")


def load_existing_records(output_dir: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(output_dir.glob("*.json")):
        if path.name in {"all_figures.json", "errors.json", "run_summary.json"}:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (
            isinstance(payload, dict)
            and payload.get("schema_version") == SCHEMA_VERSION
        ):
            records.append(payload)
    return records


def gather_images(input_dir: Path) -> list[Path]:
    return sorted(
        [
            path
            for path in input_dir.iterdir()
            if path.is_file() and path.suffix.lower() in EXTENSIONS
        ],
        key=lambda p: p.name.lower(),
    )


def analyze(args: argparse.Namespace) -> int:
    report = args.report or DEFAULT_REPORT
    input_dir = (
        Path(args.input)
        if args.input
        else Path(args.root) / report / "figures_filtered" / "charts_for_extraction"
    )
    output_dir = Path(args.output) if args.output else input_dir.parent / "vlm_analysis"

    if not input_dir.is_dir():
        print(f"ERROR: figures folder not found: {input_dir}", file=sys.stderr)
        return 2

    api_key = get_api_key()
    if not args.dry_run and not api_key:
        print(
            "ERROR: OPENROUTER_API_KEY not found in environment or .env",
            file=sys.stderr,
        )
        return 2

    all_images = gather_images(input_dir)
    candidate_images = all_images
    if args.files:
        requested = set(args.files)
        missing = sorted(requested - {p.name for p in all_images})
        if missing:
            print(
                f"ERROR: Exact requested filenames not present: {missing}",
                file=sys.stderr,
            )
            return 2
        candidate_images = [p for p in all_images if p.name in requested]

    if args.limit and args.limit > 0:
        candidate_images = candidate_images[: args.limit]

    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Input directory: {input_dir}")
    print(f"Output directory: {output_dir}")
    print(f"Model: {args.model}")
    print(f"Figures discovered: {len(all_images)}")
    print(f"Figures eligible this run: {len(candidate_images)}")

    if args.dry_run:
        for image in candidate_images:
            print(f"  WOULD ANALYZE: {image.name}")
        return 0

    success_count = 0
    unstructured_count = 0
    resume_skipped_count = 0
    failed_count = 0
    errors: list[dict[str, Any]] = []

    for index, image in enumerate(candidate_images, start=1):
        result_path = output_dir / f"{image.stem}.json"
        if (
            result_path.exists()
            and not args.overwrite
            and is_success_result(result_path)
        ):
            print(
                f"[{index}/{len(candidate_images)}] SKIP success already exists: {image.name}"
            )
            resume_skipped_count += 1
            continue

        print(f"[{index}/{len(candidate_images)}] ANALYZE: {image.name}", flush=True)
        title_from_filename = clean_title(image.stem, report)
        started = time.time()

        try:
            response = call_openrouter(
                image_path=image,
                api_key=api_key,
                report=report,
                title=title_from_filename,
                model=args.model,
                timeout=args.timeout,
                retries=args.retries,
                max_tokens=args.max_tokens,
            )
            elapsed = round(time.time() - started, 2)
            choices = response.get("choices") or []
            if not choices:
                raise ValueError(f"Response missing choices: {str(response)[:700]}")

            content = choices[0].get("message", {}).get("content", "")
            parsed = parse_json_from_model(content)

            record = {
                "schema_version": SCHEMA_VERSION,
                "report": report,
                "source_image": image.name,
                "source_image_path": str(image),
                "page": extract_page(image.stem),
                "title_from_filename": title_from_filename,
                "model_requested": args.model,
                "model_used": response.get("model"),
                "analyzed_at": utc_now(),
                "status": "success" if parsed is not None else "unstructured_response",
                "analysis": parsed,
                "raw_model_response": None if parsed is not None else content,
                "usage": response.get("usage"),
                "error": None,
                "duration_seconds": elapsed,
            }
            atomic_json(result_path, record)

            if parsed is not None:
                success_count += 1
                print("  OK: structured JSON saved")
            else:
                unstructured_count += 1
                print("  WARNING: unstructured response saved for review")

        except Exception as exc:
            elapsed = round(time.time() - started, 2)
            message = str(exc)
            status = classify_exception_message(message)
            failed_count += 1
            error_record = {
                "schema_version": SCHEMA_VERSION,
                "report": report,
                "source_image": image.name,
                "source_image_path": str(image),
                "page": extract_page(image.stem),
                "title_from_filename": title_from_filename,
                "model_requested": args.model,
                "model_used": None,
                "analyzed_at": utc_now(),
                "status": status,
                "analysis": None,
                "raw_model_response": None,
                "usage": None,
                "error": message,
                "duration_seconds": elapsed,
            }
            atomic_json(result_path, error_record)
            errors.append(
                {
                    "image": image.name,
                    "status": status,
                    "error": message,
                    "at": utc_now(),
                }
            )
            print(f"  ERROR [{status}]: {message[:500]}", file=sys.stderr)
            atomic_json(output_dir / "errors.json", errors)
            if status == "rate_limited" and args.stop_on_429:
                print(
                    "Stopping after rate limit. Rerun later to resume.", file=sys.stderr
                )
                break

        if args.delay > 0:
            time.sleep(args.delay)

    all_records = load_existing_records(output_dir)
    combined_path = output_dir / "all_figures.json"
    by_name = {r.get("source_image"): r for r in all_records if isinstance(r, dict)}
    if combined_path.exists():
        try:
            old = json.loads(combined_path.read_text(encoding="utf-8"))
            if isinstance(old, list):
                for old_record in old:
                    if (
                        isinstance(old_record, dict)
                        and old_record.get("source_image") not in by_name
                    ):
                        by_name[old_record["source_image"]] = old_record
        except (OSError, ValueError):
            pass
    all_records = sorted(by_name.values(), key=lambda r: r.get("source_image", ""))
    atomic_json(output_dir / "all_figures.json", all_records)
    summary = {
        "report": report,
        "image_directory": str(input_dir),
        "output_directory": str(output_dir),
        "model_requested": args.model,
        "total_discovered": len(all_images),
        "eligible_after_hard_skip": len(candidate_images),
        "successful_this_run": success_count,
        "unstructured_this_run": unstructured_count,
        "resume_skipped_successes": resume_skipped_count,
        "failed_this_run": failed_count,
        "json_files_available": len(all_records),
        "generated_at": utc_now(),
    }
    atomic_json(output_dir / "run_summary.json", summary)

    print("\nDone.")
    print(f"  Success this run: {success_count}")
    print(f"  Unstructured this run: {unstructured_count}")
    print(f"  Resume-skipped successful files: {resume_skipped_count}")
    print(f"  Failed this run: {failed_count}")
    print(f"  Combined JSON: {output_dir / 'all_figures.json'}")
    return 0 if failed_count == 0 else 1


def process_image(
    image: Path,
    report: str,
    output: Path | None,
    api_key: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = 8500,
    retries: int = 1,
    expected_years=None,
) -> dict[str, Any]:
    started = time.monotonic()
    title = clean_title(image.stem, report)
    response = call_openrouter(
        image,
        api_key,
        report,
        title,
        model,
        timeout=240,
        retries=retries,
        max_tokens=max_tokens,
    )
    choices = response.get("choices") or []
    if not choices:
        raise ValueError("OpenRouter returned no completion choice")
    content = choices[0].get("message", {}).get("content", "")
    parsed = parse_json_from_model(content)
    error = None
    if not isinstance(parsed, dict):
        error = (
            "Model response was not a complete JSON object (possibly output truncated)"
        )
    elif expected_years is not None:
        pts = parsed.get("data_points")
        expected = {str(y) for y in expected_years}
        if not isinstance(pts, list):
            error = "Missing data_points list"
        else:
            series = {str(p.get("series")) for p in pts if isinstance(p, dict)}
            got = {
                (str(p.get("series")), str(p.get("category_or_time")))
                for p in pts
                if isinstance(p, dict)
            }
            if len(series) != 3 or any(
                (s, y) not in got for s in series for y in expected
            ):
                error = f"Expected three series with each year {min(expected)}–{max(expected)} (null is allowed)"
            elif any(
                p.get("value") is not None
                and not isinstance(p.get("value"), (float, int))
                for p in pts
                if isinstance(p, dict)
            ):
                error = "Non-numeric values in data_points"
    result = {
        "schema_version": SCHEMA_VERSION,
        "report": report,
        "source_image": image.name,
        "source_image_path": str(image),
        "page": extract_page(image.stem),
        "title_from_filename": title,
        "model_requested": model,
        "model_used": response.get("model"),
        "analyzed_at": utc_now(),
        "status": "success" if not error else "unstructured_response",
        "analysis": parsed if not error else None,
        "raw_model_response": content if error else None,
        "usage": response.get("usage"),
        "error": error,
        "duration_seconds": round(time.monotonic() - started, 2),
    }
    if output is not None:
        atomic_json(output, result)
    return result


# Backward-compatible names used by the targeted reanalysis wrapper.
MODEL = DEFAULT_MODEL
key_from_env = get_api_key
dump = atomic_json


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze the remaining TEIP chart images with OpenRouter Gemma 4 31B."
    )
    parser.add_argument(
        "report",
        nargs="?",
        default=DEFAULT_REPORT,
        help="Report folder name under reports_parsed",
    )
    parser.add_argument(
        "--root", default=str(DEFAULT_ROOT), help="reports_parsed root path"
    )
    parser.add_argument("--input", help="Override figures input folder")
    parser.add_argument("--output", help="Override output JSON folder")
    parser.add_argument(
        "--files", nargs="+", help="Analyze only these exact image filenames"
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Response limit; default 3500 or 8500 for price-index charts",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"OpenRouter model (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional limit for test runs; 0 means all eligible figures",
    )
    parser.add_argument(
        "--delay", type=float, default=2.0, help="Seconds between API calls"
    )
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout seconds")
    parser.add_argument(
        "--retries", type=int, default=2, help="Retries for temporary failures"
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite even successful existing JSON files",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be analyzed without API calls",
    )
    parser.add_argument(
        "--stop-on-429",
        action="store_true",
        default=True,
        help="Stop after upstream rate limit is hit",
    )
    args = parser.parse_args()
    return analyze(args)


if __name__ == "__main__":
    raise SystemExit(main())
