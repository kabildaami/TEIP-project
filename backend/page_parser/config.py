from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.config import PARSED as DEFAULT_PARSED
from backend.config import REPORTS as DEFAULT_REPORTS

PARSER_VERSION = "2.1.0-span-ocr"


@dataclass
class Settings:
    reports_dir: Path = DEFAULT_REPORTS
    parsed_dir: Path = DEFAULT_PARSED
    render_dpi: int = 180
    figure_dpi: int = 250
    ocr_dpi: int = 300
    ocr_languages: str = "fra+eng+ara"

    def validate(self):
        if not self.reports_dir.is_dir():
            raise FileNotFoundError(
                f"Reports directory does not exist: {self.reports_dir}"
            )
        if self.parsed_dir.resolve() == self.reports_dir.resolve():
            raise ValueError("Source and output directories must differ")


def settings_from_args(args):
    return Settings(
        reports_dir=Path(args.reports_dir).expanduser().resolve()
        if args.reports_dir
        else DEFAULT_REPORTS,
        parsed_dir=Path(args.output_dir).expanduser().resolve()
        if args.output_dir
        else DEFAULT_PARSED,
        render_dpi=args.render_dpi,
        figure_dpi=args.figure_dpi,
        ocr_dpi=args.ocr_dpi,
        ocr_languages=args.ocr_languages,
    )
