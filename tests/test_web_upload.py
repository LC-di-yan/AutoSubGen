"""在隔离目录内检验 HTTP 契约，无需模型、外部服务或真实视频。"""

import asyncio
import json
import threading
import time
from pathlib import Path
from tempfile import SpooledTemporaryFile
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette import formparsers

from settings import Config
from web import app as service


@pytest.fixture
def client(tmp_path, monkeypatch):
    for attr in ("AUDIO_DIR", "UPLOAD_DIR", "SUBTITLE_DIR", "OUTPUT_VIDEO_DIR"):
        monkeypatch.setattr(Config, attr, tmp_path / attr)
    monkeypatch.setattr(Config, "MAX_ACTIVE_TASKS", 1)
    monkeypatch.setattr(Config, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(Config, "MAX_TASK_HISTORY", 1)
    monkeypatch.setattr(service, "_tasks", {})
    with TestClient(service.app) as test_client:
        yield test_client


def upload(client, data=None, *, name="clip.webm", body=b"fixture", headers=None):
    return client.post("/api/upload", files={"file": (name, body)}, data=data, headers=headers)


def wait_terminal(client, response):
    assert response.status_code == 200, response.text
    task_id = response.json()["task_id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        task = client.get(f"/api/tasks/{task_id}").json()
        if task["status"] in ("completed", "failed"):
            return task
        time.sleep(0.01)
    pytest.fail("任务未结束")


@pytest.mark.parametrize(("name", "data", "body", "status"), [
    ("clip.txt", {}, b"ok", 400),
    ("clip.mp4", {"model": "unknown"}, b"ok", 400),
    ("clip.mp4", {"language": "unknown"}, b"ok", 400),
    ("clip.mp4", {"translate_to": "unknown"}, b"ok", 400),
    ("clip.mp4", {"style": "[]"}, b"ok", 400),
    ("clip.mp4", {"style": '{"outline_width":true}'}, b"ok", 400),
    ("clip.mp4", {"style": '{"bold":1}'}, b"ok", 400),
    ("clip.mp4", {"style": '{"primary_color":"white"}'}, b"ok", 400),
    ("clip.mp4", {"style": '{"font_size_ratio":0}'}, b"ok", 400),
    ("clip.mp4", {"style": '{"font_name":"family,name"}'}, b"ok", 400),
    ("clip.mp4", {"style": '{"extra":"custom"}'}, b"ok", 400),
    ("clip.mp4", {}, b"", 400),
    ("clip.mp4", {}, b"x" * 1025, 413),
])
def test_invalid_upload_does_not_leave_files_tasks_or_slots(client, name, data, body, status):
    assert upload(client, data, name=name, body=body).status_code == status
    assert service._tasks == {}
    assert not list(Config.UPLOAD_DIR.iterdir())
    assert service.app.state.uploads.slots.acquire(blocking=False)
    service.app.state.uploads.slots.release()


@pytest.mark.parametrize("headers", [{"Origin": "https://example.invalid"}, {"Sec-Fetch-Site": "cross-site"}])
def test_cross_site_form_not_accepted(client, headers):
    assert upload(client, headers=headers).status_code == 403
    assert service._tasks == {}


def test_upload_without_declared_length_limits_stream_and_closes_spool(client, monkeypatch):
    spools = []

    def spool(*args, **kwargs):
        spools.append(SpooledTemporaryFile(*args, **kwargs))
        return spools[-1]

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", spool)
    # 由 HTTPX 构造普通 multipart 消息，只改变传输分块方式。
    form = httpx.Request("POST", "/", files={"file": ("clip.mov", b"x" * 96_000)})
    tail_consumed = False

    async def chunks():
        nonlocal tail_consumed
        assert isinstance(form.stream, httpx.SyncByteStream)
        for part in form.stream:
            for start in range(0, len(part), 4096):
                yield part[start:start + 4096]
        tail_consumed = True

    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.app),
                                     base_url="http://testserver") as http:
            return await http.post("/api/upload", content=chunks(),
                                   headers={"Content-Type": form.headers["Content-Type"]})

    assert asyncio.run(send()).status_code == 413
    assert not tail_consumed
    assert spools and all(file.closed for file in spools)
    assert service._tasks == {}
    assert not list(Config.UPLOAD_DIR.iterdir())


def test_active_upload_reserves_capacity_before_form_is_complete(client):
    form = httpx.Request("POST", "/", files={"file": ("unsupported.txt", b"fixture")})

    async def concurrent_uploads():
        waiting, resume = asyncio.Event(), asyncio.Event()

        async def slow_stream():
            assert isinstance(form.stream, httpx.SyncByteStream)
            parts = iter(form.stream)
            yield next(parts)
            waiting.set()
            await resume.wait()
            for part in parts:
                yield part

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.app),
                                     base_url="http://testserver") as http:
            first = asyncio.create_task(http.post("/api/upload", content=slow_stream(),
                                        headers={"Content-Type": form.headers["Content-Type"]}))
            try:
                await asyncio.wait_for(waiting.wait(), timeout=3)
                busy = await http.post("/api/upload", files={"file": ("clip.webm", b"fixture")})
                assert busy.status_code == 429
            finally:
                resume.set()
                rejected = await first
            assert rejected.status_code == 400

    asyncio.run(concurrent_uploads())
    assert upload(client, name="unsupported.txt").status_code == 400
    assert not service._tasks


def test_incomplete_form_releases_slot(client):
    response = client.post("/api/upload", content=b"unfinished",
                           headers={"Content-Type": "multipart/form-data"})
    assert response.status_code == 400
    assert upload(client, name="unsupported.txt").status_code == 400


def test_early_admission_and_published_download(client, monkeypatch):
    started = threading.Event()
    finish = threading.Event()

    def process(task_id, path, language, model, translate_to, style):
        assert path.read_bytes() == b"fixture"
        assert language == "en" and model == "tiny.en"
        assert style == {"font_name": "自定义字体 A"}
        started.set()
        assert finish.wait(5)
        name = f"{task_id}_subtitled.webm"
        (Config.OUTPUT_VIDEO_DIR / name).write_bytes(b"result")
        return name

    monkeypatch.setattr(service, "run_pipeline", process)
    reply = upload(client, {"model": "tiny.en", "language": "en",
                            "style": json.dumps({"font_name": "自定义字体 A"})},
                   headers={"Origin": "http://testserver"})
    assert reply.status_code == 200
    assert started.wait(3)
    name = reply.json()["task_id"] + "_subtitled.webm"
    try:
        assert client.get("/api/download/" + name).status_code == 404
        with monkeypatch.context() as patch:
            def unexpected(*args, **kwargs):
                pytest.fail("忙时不应解析表单")
            patch.setattr(formparsers.MultiPartParser, "parse", unexpected)
            assert upload(client).status_code == 429
    finally:
        finish.set()
    task = wait_terminal(client, reply)
    assert task["status"] == "completed" and task["output_filename"] == name
    assert not list(Config.UPLOAD_DIR.iterdir())
    downloaded = client.get("/api/download/" + name)
    assert downloaded.status_code == 200 and downloaded.content == b"result"
    assert downloaded.headers["content-type"] == "video/webm"
    other = Config.OUTPUT_VIDEO_DIR / "other.mp4"
    other.touch()
    assert client.get("/api/download/" + other.name).status_code == 404

    monkeypatch.setattr(service, "run_pipeline", lambda *_: "unused")
    assert wait_terminal(client, upload(client))["status"] == "completed"
    assert client.get("/api/tasks/" + task["task_id"]).status_code == 404
    assert client.get("/api/download/" + name).status_code == 404
    assert (Config.OUTPUT_VIDEO_DIR / name).is_file()


def test_audio_failure_is_cleaned_and_exception_not_exposed(client, monkeypatch):
    monkeypatch.setattr(service, "VideoInfo", lambda _: SimpleNamespace(width=80, height=60, duration=1))

    def fail(video: Path, audio: Path):
        audio.write_bytes(b"partial")
        raise RuntimeError("fixture-provider-detail")

    monkeypatch.setattr(service.AudioExtractor, "extract", fail)
    status = wait_terminal(client, upload(client))
    assert status["status"] == "failed"
    assert "提取音频" in status["error"] and "fixture-provider-detail" not in status["error"]
    assert not list(Config.UPLOAD_DIR.iterdir())
    assert not list(Config.OUTPUT_VIDEO_DIR.iterdir())


def test_submit_failure_rolls_back_upload_and_record(client, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("executor closed")

    monkeypatch.setattr(service.app.state.uploads.pool, "submit", unavailable)
    assert upload(client).status_code == 503
    assert upload(client).status_code == 503
    assert not list(Config.UPLOAD_DIR.iterdir()) and not service._tasks
