import json
import time

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from backend.api import uploads
from backend.app import app
from backend.report_catalogue import store
from backend.services import jobs

REPORT = "Rapport_Annuel_steg_2024_fr"


@pytest.fixture
def client(tmp_path, monkeypatch):
    for module in (uploads, store, jobs):
        monkeypatch.setattr(module, "REPORTS", tmp_path / "reports")
    for module in (store, jobs):
        monkeypatch.setattr(module, "PARSED", tmp_path / "parsed")
    with TestClient(app) as c:
        yield c


def test_invalid_upload(client):
    for name in ("other.pdf", REPORT + ".pdf"):
        assert (
            client.post("/api/upload", files={"file": (name, b"invalid")}).status_code
            == 400
        )
    assert client.get("/api/reports").json() == []
    assert client.get("/api/jobs/missing").status_code == 404
    assert client.get("/api/pdf/bad").status_code == 400


def test_dashboard(client):
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((60, 70), "ENERGY PRODUCTION", fontsize=18)
        page.draw_rect((100, 150, 200, 300), fill=(0, 0.4, 0.5))
        files = {"file": (REPORT + ".pdf", doc.tobytes())}
    result = client.post("/api/upload", files=files).json()
    jid = result["job"]["id"]
    for _ in range(200):
        state = client.get("/api/jobs/" + jid).json()
        if state["status"] not in ("pending", "running"):
            break
        time.sleep(0.05)
    assert state["status"] == "success", state
    assert client.post("/api/upload", files=files).status_code == 409
    assert client.get("/api/reports").json()[0]["parsed"]
    url = "/parse_visuals/" + REPORT
    assert client.get(url + "/api/info").json()["page_count"] == 1
    assert REPORT in client.get(url).text
    assert client.get("/assets/inspector/app.js").status_code == 200
    saved = client.post(
        url + "/api/save",
        json={
            "page": 1,
            "kind": "figure",
            "box": {"x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.5},
        },
    )
    assert saved.status_code == 200, saved.text
    item = client.get("/api/visuals").json()["items"][0]
    assert client.get(item["url"]).headers["content-type"] == "image/png"
    assert client.get(item["csv_url"]).status_code == 404
    cache = store.output_path(REPORT) / "figures_filtered" / "vlm_analysis"
    cache.mkdir()
    record = {
        "status": "success",
        "source_image": item["name"],
        "analysis": {"data_points": [{"year": 2024, "value": 123, "unit": "GWh"}]},
    }
    (cache / "all_figures.json").write_text(json.dumps([record]))
    assert "123" in client.get(item["csv_url"]).text
