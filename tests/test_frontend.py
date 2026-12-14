"""真实 Chromium 加载项目页面；只拦截 HTTP，不替换前端逻辑。"""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.async_api import Page, Route, async_playwright, expect


ROOT = Path(__file__).resolve().parents[1] / "web"
ORIGIN = "http://autosubgen.test"
TASK_ID = "4efc53b7879b4db8aaa3639a2974bfa5"
STATIC_FILES = {
    "/": (ROOT / "templates/index.html", "text/html; charset=utf-8"),
    "/app.js": (ROOT / "static/js/app.js", "text/javascript; charset=utf-8"),
    "/style.css": (ROOT / "static/css/style.css", "text/css; charset=utf-8"),
}


class App:
    def __init__(self, page: Page):
        self.page = page
        self.uploads: asyncio.Queue[Route] = asyncio.Queue()
        self.polls: asyncio.Queue[Route] = asyncio.Queue()
        self.upload_count = 0
        self.task_paths: list[str] = []

    async def handle(self, route: Route) -> None:
        request = route.request
        path = urlsplit(request.url).path
        if urlsplit(request.url).netloc != urlsplit(ORIGIN).netloc:
            await route.abort()
        elif path in STATIC_FILES:
            file, mime = STATIC_FILES[path]
            await route.fulfill(path=file, content_type=mime)
        elif path == "/api/upload" and request.method == "POST":
            self.upload_count += 1
            self.uploads.put_nowait(route)
        elif path.startswith("/api/tasks/") and request.method == "GET":
            self.task_paths.append(path)
            self.polls.put_nowait(route)
        else:
            # 本测试不解码视频；空响应也可同步已经发出的浏览器请求。
            await route.fulfill(status=204)

    async def select(self, name: str, mime: str = "") -> None:
        await self.page.locator("#fileInput").set_input_files({
            "name": name, "mimeType": mime, "buffer": b"fixture video",
        })

    async def start(self) -> Route:
        await self.page.locator("#startBtn").click()
        return await asyncio.wait_for(self.uploads.get(), 5)

    async def next_poll(self) -> Route:
        return await asyncio.wait_for(self.polls.get(), 5)

    async def try_drop_while_busy(self) -> None:
        await self.page.locator("#uploadZone").evaluate("""zone => {
          const transfer = new DataTransfer();
          transfer.items.add(new File(['another file'], 'replacement.mp4', {type:'video/mp4'}));
          zone.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer:transfer}));
        }""")


@asynccontextmanager
async def running_app() -> AsyncIterator[App]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel=os.getenv("AUTOSUBGEN_BROWSER_CHANNEL") or None, headless=True,
        )
        try:
            page = await browser.new_page()
            app = App(page)
            await page.route("**/*", app.handle)
            await page.clock.install()
            await page.goto(ORIGIN)
            yield app
        finally:
            await browser.close()


def test_browser_accepts_extension_keeps_busy_file_and_polls_single_flight() -> None:
    asyncio.run(_successful_task())


async def _successful_task() -> None:
    async with running_app() as app:
        page = app.page
        await app.select("session.MKV")  # 有效后缀，操作系统未提供 MIME。
        await expect(page.locator("#settingsSection")).to_be_visible()
        upload = await app.start()
        assert b'filename="session.MKV"' in (upload.request.post_data_buffer or b"")
        await expect(page.locator("#fileInput")).to_be_disabled()
        await app.try_drop_while_busy()
        await expect(page.locator(".upload-text")).to_contain_text("session.MKV")
        await upload.fulfill(json={"task_id": TASK_ID})

        slow = await app.next_poll()
        await app.try_drop_while_busy()
        await expect(page.locator(".upload-text")).to_contain_text("session.MKV")
        # 故意不回首个查询。推进多个轮询周期，不能积压另一个 GET。
        await page.clock.run_for(4000)
        await page.evaluate("() => fetch('/test-barrier')")
        assert len(app.task_paths) == 1
        await slow.fulfill(json={"status": "processing", "progress": 45, "step": "识别中"})
        await expect(page.locator("#progressPct")).to_have_text("45%")
        last = await app.next_poll()
        filename = "sample subtitled.mp4"
        await last.fulfill(json={
            "status": "completed", "progress": 100, "output_filename": filename,
            "video_duration": 8.2, "video_resolution": "320x180", "language": "en",
            "subtitle_count": 2, "model_used": "Tiny <Model>", "translate_lang": "中文 <CN>",
        })
        await expect(page.locator("#resultSection")).to_be_visible()
        meta = page.locator("#resultMeta")
        await expect(meta).to_contain_text("Tiny <Model>")
        await expect(meta).to_contain_text("中文 <CN>")
        assert await meta.locator("model, cn").count() == 0
        for selector, attr in (("#downloadBtn", "href"), ("#resultVideo", "src")):
            url = await page.locator(selector).get_attribute(attr)
            assert url and unquote(urlsplit(url).path) == f"/api/download/{filename}"
        assert app.task_paths == [f"/api/tasks/{TASK_ID}"] * 2 and app.upload_count == 1
        await page.locator("#newBtn").click()
        await expect(page.locator("#resultSection")).to_be_hidden()
        await expect(page.locator("#settingsSection")).to_be_hidden()
        await app.select("next.mov")
        await expect(page.locator("#startBtn")).to_be_enabled()


def test_browser_status_retry_recovers_existing_task_then_shows_task_failure() -> None:
    asyncio.run(_retry_status())


async def _retry_status() -> None:
    async with running_app() as app:
        page = app.page
        await app.select("first.mp4", "video/mp4")
        await (await app.start()).fulfill(json={"task_id": TASK_ID})
        await (await app.next_poll()).fulfill(status=503, json={"detail": "状态暂不可用"})
        await expect(page.locator("#errorSection")).to_be_visible()
        await page.locator("#retryBtn").click()
        retry = await app.next_poll()
        assert app.upload_count == 1
        await retry.fulfill(json={"status": "failed", "progress": 0, "error": "缺少音轨 <Audio>"})
        await expect(page.locator("#errorMsg")).to_contain_text("缺少音轨 <Audio>")
        assert await page.locator("#errorMsg audio").count() == 0
        await expect(page.locator("#resultSection")).to_be_hidden()
        await page.locator("#retryBtn").click()
        await expect(page.locator("#settingsSection")).to_be_visible()
        await page.clock.run_for(3000)
        await page.evaluate("() => fetch('/test-barrier')")
        assert app.upload_count == 1 and app.task_paths == [f"/api/tasks/{TASK_ID}"] * 2


def test_browser_rejects_wrong_extension_and_displays_upload_detail() -> None:
    asyncio.run(_upload_validation())


async def _upload_validation() -> None:
    async with running_app() as app:
        page = app.page
        await app.select("notes.txt", "video/mp4")  # 有视频 MIME 也不能绕过后缀限制。
        await expect(page.locator("#settingsSection")).to_be_hidden()
        assert app.upload_count == 0
        await app.select("valid.webm", "application/octet-stream")
        upload = await app.start()
        await upload.fulfill(status=413, json={"detail": "超过 512 MB <Limit>"})
        await expect(page.locator("#errorMsg")).to_contain_text("超过 512 MB <Limit>")
        await expect(page.locator("#progressSection")).to_be_hidden()
        assert app.upload_count == 1 and not app.task_paths
