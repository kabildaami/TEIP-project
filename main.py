from backend.api.inspector import make_app

"""TEIP report-based manual PDF inspector. Run: python main.py Rapport_Annuel_steg_2015_fr"""
import argparse
import threading
import webbrowser
from pathlib import Path

import uvicorn

from backend.page_parser.config import DEFAULT_PARSED, DEFAULT_REPORTS, Settings
from backend.page_parser.report_parser import parse_report


def main():
    parser = argparse.ArgumentParser(
        description="Text-first manual chart/table report inspector"
    )
    parser.add_argument(
        "report", nargs="?", help="PDF name or stem, e.g. Rapport_Annuel_steg_2015_fr"
    )
    parser.add_argument("--reports-dir", default=str(DEFAULT_REPORTS))
    parser.add_argument("--output-dir", default=str(DEFAULT_PARSED))
    parser.add_argument("--render-dpi", type=int, default=160)
    parser.add_argument("--ocr-dpi", type=int, default=300)
    parser.add_argument("--ocr-languages", default="fra+eng+ara")
    parser.add_argument("--force-reparse", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    report = (args.report or input("Enter PDF report name: ")).strip().strip('"')
    root = Path(args.reports_dir).expanduser()
    output = Path(args.output_dir).expanduser()
    pdf = root / (report if report.lower().endswith(".pdf") else report + ".pdf")
    if not pdf.is_file():
        parser.error(f"PDF not found: {pdf}")
    output.mkdir(parents=True, exist_ok=True)
    out = output / pdf.stem
    settings = Settings(
        reports_dir=root,
        parsed_dir=output,
        render_dpi=args.render_dpi,
        ocr_dpi=args.ocr_dpi,
        ocr_languages=args.ocr_languages,
    )
    print(f"Parsing every page of {pdf.name}...", flush=True)
    parse_report(pdf, out, settings, force=args.force_reparse)
    print(f"Pages, text, metadata: {out}", flush=True)
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Open browser: {url} (Ctrl+C to stop server)", flush=True)
    uvicorn.run(
        make_app(pdf, out),
        host="127.0.0.1",
        port=args.port,
        log_level="info",
        access_log=True,
    )


if __name__ == "__main__":
    main()
