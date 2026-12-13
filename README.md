# TEIP • Tunisia Energy Intelligence

TEIP turns STEG annual reports into a searchable library of figures and tables. Upload a PDF, inspect the rendered pages, select a chart or table, and export the result. The included example uses fictional values.

**Local workflow** — Page rendering, text recovery, Tesseract OCR, manual selection, PNGs, table CSV previews and reading existing analysis JSON all work without an API key.

**Optional external workflow** — Extract CSV and Extract all CSV use a vision model through OpenRouter. These operations may transmit selected images, report identifiers, titles and table text to external providers and may incur charges. Only enable them for material you are authorized to share. Review extracted numbers against the source before using them.

## Run locally

Install Docker Desktop or Docker Engine with Compose v2 and BuildKit. Unzip the project and open a terminal in the folder containing `compose.yaml`.

### Build from source

```sh
docker compose up --build -d --wait
docker compose ps
```

Open [the visual library](http://127.0.0.1:8765). The first build needs access to Docker Hub, Debian package repositories and PyPI. The image includes Python 3.11, PyMuPDF, FastAPI and Tesseract with English, French and Arabic data. No separate Node server, database installation or GPU is required.

### Load the supplied Linux amd64 image

Put the image archive beside the unzipped `energy` folder. From inside `energy` run

```sh
docker load -i ../teip-energy-amd64.tar.gz
docker compose up -d --no-build --pull never --wait
```

The tag is `teip-energy:local`. On ARM machines, build from source for native performance. The source and image are separate downloads. Uploaded documents live in a volume outside the image.

### Try the example

1. Select **+ New PDF → Upload PDF** and choose `examples/Rapport_Annuel_steg_2099_fr.pdf`.
2. Select **Upload & prepare**, wait for 1/1 pages, then select **Open Inspector**.
3. Choose **Table** and drag around the four ruled rows, including the headers. Leave out the title. Confirm the suggested title and choose **Parse & save**.
4. Choose **Download CSV** under saved files. The expected total is 200 GWh for 2098 and 240 GWh for 2099. If the columns look wrong, select just outside the outer grid lines and retry.
5. Choose **Figure**, select the two horizontal bars with their labels, save and download the PNG. Return to **Visual library** to see both items. Use **Extract CSV** only if you have configured OpenRouter.

Use the exact case-sensitive filename pattern `Rapport_Annuel_steg_YYYY_fr.pdf` with a year from 1900 to 2099. The upload limit is 150 MiB. A repeated name returns HTTP 409. Reopen the existing report in **New PDF**. The 2099 example is synthetic and should be excluded from real analyses.

## Configuration and data

Compose works with no configuration. To customize, copy `.env.example` to `.env`, edit it locally, then run `docker compose up -d`. Keep keys out of source control. Compose reads the file automatically. For native runs, set variables in the shell before starting Python.

| Variable | Default | Purpose |
| --- | --- | --- |
| TEIP_PORT | 8765 | Compose host port, bound to 127.0.0.1 |
| OPENROUTER_API_KEY | empty | Enables external vision requests. The default model is google/gemma-4-31b-it. Availability and pricing depend on the provider. |
| TEIP_DATA_DIR | /data in Docker, ./data natively | Root for source documents and generated files |
| TEIP_REPORTS_DIR | DATA_ROOT/reports | Optional input path override |
| TEIP_PARSED_DIR | DATA_ROOT/reports_parsed | Optional output path override |

The last three variables are Python settings. To override them in Compose, add them to the service environment and mount writable storage at the corresponding container paths. Keep input and output separate. To migrate existing reports, copy the original `reports` and `reports_parsed` trees under the same data root, retaining each report ID and its subdirectories. For a native run you can point the two overrides at the existing folders.

```text
/data/
  reports/<report>.pdf
  reports_parsed/<report>/
    pages/                            rendered pages
    text/                             Markdown and raw layout
    metadata/                         report summary, regions, quality and selected_objects.json
    figures_filtered/
      charts_for_extraction/          selected figures
      vlm_analysis/                   per-image JSON and all_figures.json
    tables/                           image crops and local CSV previews
      vlm_analysis/                   model outputs and all_tables.json
    visual_csv_exports/               individual model-derived CSV files
    database/                         report datasets
```

The named volume `energy-data` survives recreation and normal shutdown. Back up before changing a report or rebuilding a dataset. Wait for jobs to finish before copying.

```sh
docker compose logs -f energy
# In another terminal, copy the data to the host
docker compose cp energy:/data ./teip-backup
docker compose down
```

Avoid `docker compose down -v` unless you intend to delete the volume and all its reports. Job progress is held in memory and resets on restart. Keep one application process and worker. The service has no authentication and is designed for trusted local use. Do not expose the port publicly.

## Architecture

The dashboard and inspector share one FastAPI process and one origin. The browser uses HTTP. Python services coordinate work, and the file catalogue supplies the persistent records. The parser and analysis modules can be used independently of FastAPI.

| Location | Responsibility |
| --- | --- |
| frontend/ | Dashboard HTML, CSS, request helper, event handlers and progress panels |
| frontend/inspector/ | Page viewer, selection geometry, rotation, title editor and integrated controls |
| backend/app.py | Constructs the web application, registers routers, translates application errors and mounts report inspectors |
| backend/api/ | Uploads, library downloads, job endpoints and inspector request validation |
| backend/services/ | Background job lifecycle, per-report exclusion, progress, cancellation and export orchestration |
| backend/report_catalogue/ | Report discovery, visual lookup, metadata, search and analysis matching |
| backend/page_parser/ | Rendering, headings, text recovery, table extraction and saved selection operations |
| backend/analysis/ | Model clients, OCR layout, batch commands, shared CSV writer, report and cross-report converters |
| backend/config.py | Portable paths and environment settings |
| tests/ | Synthetic PDFs, API flow, table geometry, mocked analysis, cache reuse and CSV checks |

The original dashboard is now composed in `backend/app.py`. The previous `pipeline` package maps to `backend.page_parser`. The root scripts and duplicate batch analyzer are consolidated under `backend.analysis`. Use module commands from the project root. The original launchers `run_app.py` and `main.py` remain available.

### Processing rules

- Preparation renders page PNGs, recovers text and records geometry. Complete page artifacts are reused. A canceled first parse can remove its newly created output directory. Existing report directories are preserved.
- The inspector stores normalized coordinates and a selection manifest. Unrotated tables use native PDF extraction first. Rotated or unsupported tables fall back to OCR. A failed structured extraction can leave a warning or unstructured lines in the CSV.
- For vision analysis, table layout groups OCR words by baseline and horizontal alignment. The analyzer sends the resulting evidence with the crop. Successful cached results can be reused. Individual downloads match the selected image to successful JSON.
- A single extraction produces a visual CSV. Batch extraction also rebuilds the report database. Preserve original JSON for audit and later conversion. Check OCR, decimal separators, hierarchy and units against the PDF.

## API quick reference

[Interactive API documentation](http://127.0.0.1:8765/docs) covers the dashboard. Each prepared inspector has its own documentation at `/parse_visuals/{report}/docs`.

| Method | Path | Result |
| --- | --- | --- |
| GET | /health | Service status |
| GET | /api/reports | PDF availability, parse state and counts |
| POST | /api/upload | Multipart field file, returns report and job |
| GET | /api/visuals?kind=table&q=production | Filtered items with image and CSV URLs |
| GET | /api/pdf/{report} | Source PDF |
| POST | /api/jobs/prepare/{report} | Queue preparation |
| GET | /api/jobs/{jid} | Status, events, percentage and logs |
| POST | /api/jobs/{jid}/cancel | Request cancellation of preparation |
| POST | /api/jobs/extract-one/{report}/{kind}/{name} | Analyze one saved image |
| POST | /api/jobs/extract-all/{report} | Analyze all saved visuals |
| GET | /api/csv/{report}/{kind}/{name} | Download CSV from successful analysis |

```sh
curl -fsS http://127.0.0.1:8765/health
curl -fsS http://127.0.0.1:8765/api/reports
# Use this instead of uploading through the UI on a fresh volume
curl -F file=@examples/Rapport_Annuel_steg_2099_fr.pdf http://127.0.0.1:8765/api/upload
```

Poll the returned job ID until success, error or canceled. Inspector API paths start with `/parse_visuals/{report}/api`. GET `/info`, `/page/1`, `/text/1` and `/objects` retrieve report content. POST `/save` accepts a one-based page, kind, rotation in 90-degree increments and normalized box coordinates.

```json
{"page":1,"kind":"table","rotation":0,"box":{"x0":0.07,"y0":0.264,"x1":0.935,"y1":0.473}}
```

## Development and testing

Run the test suite in a disposable container with isolated temporary reports and mocked provider requests.

```sh
docker build --target test -t teip-energy:test .
docker run --rm teip-energy:test
```

For native development, install Python 3.11 and Tesseract with the language packs above. Make sure `tesseract --list-langs` works.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-test.txt
python -m pytest -q
python run_app.py --reload
```

On Windows PowerShell use `.venv\\Scripts\\Activate.ps1` to activate the environment. To use only the inspector, stop the dashboard or choose another port.

```sh
python main.py Rapport_Annuel_steg_2099_fr --reports-dir examples --port 8766 --no-browser
```

Open http://127.0.0.1:8766. Use `--force-reparse` to regenerate cached pages and `--ocr-languages fra+eng+ara` to select languages. The integrated dashboard uses French and English.

### Batch utilities

After saving a table, list the eligible files without sending requests.

```sh
docker compose exec energy python -m backend.analysis.analyze_tables Rapport_Annuel_steg_2099_fr --dry-run
docker compose exec energy python -m backend.analysis.analyze_figures --help
docker compose exec energy python -m backend.analysis.all_json_to_csv --help
```

For local conversions with existing JSON, run from the source root and replace the input paths.

```sh
python -m backend.analysis.visual_csv_figures chart.json --output chart.csv
python -m backend.analysis.visual_csv_tables table.json --output table.csv
python -m backend.analysis.all_json_to_csv --root data/reports_parsed --output data/database --dry-run
python -m backend.analysis.cleaned_dataset data/database
```

Remove `--dry-run` to create the combined database before cleaning it. The cleaned view uses year, criteria, value, unit and source. The retained merge and price-index utilities target historical reports. Inspect their defaults with `--help` before use.

## Troubleshooting

- **Port conflict** — Set TEIP_PORT to 8766 in .env and reopen the corresponding URL.
- **No reports** — Check the PDF naming convention, storage paths and volume. A new volume starts empty.
- **CSV unavailable** — Open the saved table in the inspector for the local preview. Dashboard CSV downloads require a matching successful analysis. Check job logs for key, quota or model errors.
- **Slow parsing** — Large scans take longer and consume disk space for rendered PNGs. Inspect the job events and available storage. Retry preparation to reuse completed pages.
- **Restricted package registry** — Load the supplied image or use a trusted CA bundle with the optional BuildKit secret via `docker build --secret id=pip_ca,src=/path/to/ca-bundle.crt -t teip-energy:local .` followed by `docker compose up --no-build -d`.
