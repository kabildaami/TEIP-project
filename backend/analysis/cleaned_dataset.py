"""Convert a folder of extracted report CSVs to five-column clean CSVs.

Usage:
    python -m backend.analysis.cleaned_dataset
    python -m backend.analysis.cleaned_dataset path/to/dataset_folder
    python -m backend.analysis.cleaned_dataset path/to/dataset_folder --output path/to/dataset_clean

By default, the input folder is the user's reports_parsed/database folder and
the output folder is created inside it as ``dataset_clean``. The input
directory tree is mirrored in the output.
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path
from typing import Any

from backend.config import PARSED as DEFAULT_PARSED

OUTPUT_FIELDS = ["year", "criteria", "value", "unit", "source"]
VALUE_FIELDS = ("value", "numeric_value")


def clean_text(value: Any) -> str:
    """Collapse whitespace and remove surrounding spaces from a CSV value."""
    return " ".join(str(value or "").replace("\u00a0", " ").split()).strip()


def choose_year(row: dict[str, str]) -> str:
    """Return an explicit year or year range, leaving ambiguous dates blank."""
    year = clean_text(row.get("year"))
    if year:
        return year

    start = clean_text(row.get("period_start"))
    end = clean_text(row.get("period_end"))
    if start and end:
        return start if start == end else f"{start}-{end}"
    if start or end:
        return start or end

    basis = clean_text(row.get("year_basis"))
    match = re.fullmatch(r"change_between_(\d{4})_(\d{4})", basis)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
    return ""


def _unique_parts(candidates: list[Any]) -> list[str]:
    """Clean candidate labels and keep the first occurrence of each label."""
    parts: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        text = clean_text(candidate)
        key = text.casefold()
        if text and key not in seen:
            parts.append(text)
            seen.add(key)
    return parts


def make_criteria(row: dict[str, str]) -> str:
    """Combine indicator, hierarchy, category, and table-column labels."""
    row_path = clean_text(row.get("row_path"))
    path_parts = re.split(r"\s*(?:>|/|→)\s*", row_path) if row_path else []
    candidates = [
        row.get("indicator_name"),
        row.get("section"),
        row.get("series"),
        row.get("category"),
        *path_parts,
        row.get("row_label"),
    ]
    column_label = clean_text(row.get("column_label"))
    if column_label and column_label not in {
        clean_text(row.get("year")),
        clean_text(row.get("period_start")),
        clean_text(row.get("period_end")),
    }:
        candidates.append(column_label)
    column_kind = clean_text(row.get("column_kind"))
    if column_kind.casefold() not in {"", "year", "value"} and not column_label:
        candidates.append(column_kind)
    parts = _unique_parts(candidates)

    if not parts:
        parts = _unique_parts(
            [row.get("measure"), row.get("source_title"), row.get("indicator_id")]
        ) or ["Unlabeled observation"]

    # Retain an index's base year and flag shares whose year is unclear.
    base_year = clean_text(row.get("index_base_year")) or clean_text(
        row.get("base_year")
    )
    if base_year and not any(base_year in part for part in parts):
        parts.append(f"index base {base_year}")

    year_basis = clean_text(row.get("year_basis"))
    if year_basis == "share_year_ambiguous":
        parts.append("share year ambiguous")
    elif not choose_year(row):
        column_kind = clean_text(row.get("column_kind"))
        if column_kind in {"percentage_variation", "absolute_variation"}:
            parts.append(column_kind.replace("_", " "))

    role = clean_text(row.get("aggregation_role")).casefold()
    if role in {"total", "subtotal", "adjustment"} and not any(
        role in part.casefold() for part in parts
    ):
        parts.append(role.title())

    return " — ".join(parts)


def make_unit(row: dict[str, str]) -> str:
    """Normalize common aliases and leave generic or unknown units blank."""
    value = clean_text(row.get("unit")) or clean_text(row.get("unit_original"))
    if value.casefold() in {"", "null", "none", "nan", "other", "unit"}:
        return ""

    aliases = {
        "ktep": "ktep",
        "gwh": "GWh",
        "mw": "MW",
        "km": "km",
        "mdt": "MDT",
        "k tm": "kTM",
        "ktm": "kTM",
        "mn": "min",
        "nombre": "count",
        "personnes": "persons",
        "personnel": "persons",
    }
    return aliases.get(value.casefold(), value)


def make_source(
    row: dict[str, str], input_file: Path, source_metadata: dict[str, dict[str, str]]
) -> str:
    """Create a readable provenance label for a table or figure observation."""
    metadata = source_metadata.get(clean_text(row.get("source_id")), {})
    report = (
        clean_text(row.get("report")) or metadata.get("report", "") or input_file.stem
    )
    page = clean_text(row.get("page")) or metadata.get("page", "")
    source_type = (
        clean_text(row.get("source_type"))
        or metadata.get("source_type", "")
        or ("table" if "table" in str(input_file).casefold() else "")
    ).casefold()
    kind = "Figure" if source_type == "figure" else "Table"
    title = (
        clean_text(row.get("source_title"))
        or clean_text(row.get("title"))
        or metadata.get("title", "")
        or clean_text(row.get("indicator_name"))
        or input_file.stem
    )
    pieces = [report]
    if page:
        pieces.append(f"p. {page}")
    pieces.append(f"{kind}: {title}")
    return " | ".join(pieces)


def clean_row(
    row: dict[str, str],
    input_file: Path,
    source_metadata: dict[str, dict[str, str]],
) -> dict[str, str]:
    """Map one source record into the requested five-column schema."""
    value_field = next((field for field in VALUE_FIELDS if field in row), "")
    return {
        "year": choose_year(row),
        "criteria": make_criteria(row),
        "value": clean_text(row.get(value_field)) if value_field else "",
        "unit": make_unit(row),
        "source": make_source(row, input_file, source_metadata),
    }


def load_source_metadata(input_files: list[Path]) -> dict[str, dict[str, str]]:
    """Build source-title lookups from metadata and source registry CSVs."""
    metadata: dict[str, dict[str, str]] = {}
    for path in input_files:
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            headers = set(reader.fieldnames or [])
            if "source_id" not in headers or not (
                "title" in headers or "source_title" in headers
            ):
                continue
            for row in reader:
                source_id = clean_text(row.get("source_id"))
                if not source_id:
                    continue
                info = {
                    key: clean_text(row.get(key))
                    for key in (
                        "title",
                        "source_title",
                        "report",
                        "page",
                        "source_type",
                    )
                }
                current = metadata.setdefault(source_id, {})
                for key, value in info.items():
                    if value and not current.get(key):
                        current[key] = value
    return metadata


def clean_dataset(
    input_dir: Path, output_dir: Path | None = None
) -> tuple[int, int, Path, list[Path], int]:
    """Clean every CSV recursively and mirror its relative path in output_dir."""
    input_dir = input_dir.expanduser().resolve()
    if not input_dir.is_dir():
        raise NotADirectoryError(f"Input dataset folder does not exist: {input_dir}")

    if output_dir is None:
        output_dir = input_dir / "dataset_clean"
    output_dir = output_dir.expanduser().resolve()

    # The output may be inside the input, but cannot replace or contain it.
    if output_dir == input_dir or output_dir in input_dir.parents:
        raise ValueError("Output folder cannot be the input folder or contain it.")

    input_files = sorted(
        path
        for path in input_dir.rglob("*")
        if path.is_file()
        and path.suffix.casefold() == ".csv"
        and output_dir not in path.parents
    )
    if not input_files:
        raise FileNotFoundError(f"No CSV files found under: {input_dir}")

    processable_files: list[Path] = []
    skipped_files: list[Path] = []
    for input_file in input_files:
        with input_file.open("r", newline="", encoding="utf-8-sig") as source:
            headers = set(csv.DictReader(source).fieldnames or [])
        if any(field in headers for field in VALUE_FIELDS):
            processable_files.append(input_file)
        else:
            skipped_files.append(input_file)

    if not processable_files:
        raise ValueError(
            f"No CSV files with a value or numeric_value column were found under: {input_dir}"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    expected_outputs = {path.relative_to(input_dir) for path in processable_files}

    # Remove stale CSV outputs from earlier runs, leaving other files untouched.
    for existing in output_dir.rglob("*.csv"):
        if existing.relative_to(output_dir) not in expected_outputs:
            existing.unlink()

    source_metadata = load_source_metadata(input_files)
    total_rows = 0
    dropped_empty_values = 0
    for input_file in processable_files:
        relative_path = input_file.relative_to(input_dir)
        output_file = output_dir / relative_path
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with input_file.open("r", newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            rows = list(reader)

        with output_file.open("w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(
                target, fieldnames=OUTPUT_FIELDS, extrasaction="ignore"
            )
            writer.writeheader()
            for row in rows:
                output_row = clean_row(row, input_file, source_metadata)
                if not output_row["value"]:
                    dropped_empty_values += 1
                    continue
                writer.writerow(output_row)
                total_rows += 1

    return (
        len(processable_files),
        total_rows,
        output_dir,
        skipped_files,
        dropped_empty_values,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create five-column clean CSV copies of a dataset folder."
    )
    parser.add_argument(
        "input_folder",
        nargs="?",
        type=Path,
        default=DEFAULT_PARSED / "database",
        help="Folder containing source CSV files (default: reports_parsed/database)",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Output folder (default: dataset_clean inside the input folder)",
    )
    args = parser.parse_args()

    file_count, row_count, output_dir, skipped_files, dropped_values = clean_dataset(
        args.input_folder, args.output
    )
    print(f"Cleaned {file_count} CSV files and {row_count:,} rows.")
    print(
        f"Skipped {len(skipped_files)} metadata/quality CSV files without value columns."
    )
    print(f"Skipped {dropped_values:,} rows with blank values.")
    for path in skipped_files:
        print(f"  skipped: {path.relative_to(args.input_folder.resolve())}")
    print(f"Columns: {', '.join(OUTPUT_FIELDS)}")
    print(f"Output folder: {output_dir}")


if __name__ == "__main__":
    main()
