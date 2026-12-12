# ruff: noqa: F811
import io
import zipfile

import pytest
from test_integration import api, setup  # noqa: F401

BASE = "/api/admin/integration/documentation"


def test_documentation_contains_only_single_file_contract(api):
    client, _, _, _ = api
    response = client.get(BASE)
    assert response.status_code == 200
    doc = response.json()
    assert doc["path"] == "/files"
    assert {item["language"] for item in doc["examples"]} == {"Python", "Java"}
    assert "YOUR_TOKEN" in str(doc)
    assert "/examinations" not in str(doc)
    assert "Idempotency-Key" not in str(doc)
    assert "examination_code" in str(doc)
    client.cookies.clear()
    assert client.get(BASE).status_code == 401
    assert client.get(BASE + "/file?format=pdf").status_code == 401


@pytest.mark.parametrize("fmt", ["docx", "pdf"])
def test_documentation_download_is_readable_and_safe(api, fmt):
    client, _, _, _ = api
    response = client.get(BASE + "/file", params={"format": fmt})
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    if fmt == "docx":
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            xml = archive.read("word/document.xml").decode()
        assert "获取 EDF/BDF 文件" in xml
        assert "YOUR_TOKEN" in xml
        assert "Python" in xml and "Java" in xml
        assert "/examinations" not in xml
    else:
        assert response.content.startswith(b"%PDF-")
        assert len(response.content) > 4000


def test_pdf_embeds_chinese_font_for_offline_readers():
    from eeg_backend.application.integration_documentation import documentation, render_pdf

    data = render_pdf(documentation('https://YOUR_SERVER_HOST:8765/integration/v1'))
    assert b'/FontFile2' in data
