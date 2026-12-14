import runpy
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock

from fastapi.testclient import TestClient

from settings import Config
from web import app as web_app


def test_import_defers_directory_creation(tmp_path, monkeypatch):
    entry = tmp_path / "app.py"
    copyfile(web_app.__file__, entry)
    ensure_dirs = Mock()
    monkeypatch.setattr(Config, "ensure_dirs", ensure_dirs)

    runpy.run_path(str(entry), run_name="startup_probe")

    ensure_dirs.assert_not_called()
    assert not (tmp_path / "uploads").exists()


def test_startup_initializes_dirs_and_serves_page(tmp_path: Path, monkeypatch):
    for attr in ("UPLOAD_DIR", "AUDIO_DIR", "OUTPUT_VIDEO_DIR", "SUBTITLE_DIR"):
        monkeypatch.setattr(Config, attr, tmp_path / attr)
    monkeypatch.chdir(tmp_path)

    with TestClient(web_app.app) as client:
        assert Config.UPLOAD_DIR.is_dir()
        assert 'id="fileInput"' in client.get("/").text
        for url, mime in [("/app.js", "application/javascript"), ("/style.css", "text/css")]:
            response = client.get(url)
            assert response.status_code == 200
            assert mime in response.headers["content-type"]
