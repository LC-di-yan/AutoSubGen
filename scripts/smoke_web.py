"""对本机 MP4 运行完整的浏览器 → Whisper → 硬字幕 → 下载冒烟。"""

import argparse
import hashlib
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from playwright.sync_api import sync_playwright
import uvicorn


def verify(video: Path, model: str, work: Path, timeout: int) -> None:
    # 必须在导入应用前设置；本次作业不写用户配置的上传、字幕或视频目录。
    for key, child in (("OUTPUT", ""), ("UPLOAD", "uploads"), ("AUDIO", "audio"),
                       ("SUBTITLE", "subtitles"), ("VIDEO", "videos")):
        os.environ[f"AUTOSUBGEN_{key}_DIR"] = str(work / child)
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from web.app import app
    from core.video_processor import VideoInfo

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", log_level="error"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        thread = Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            until = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= until:
                    raise RuntimeError("本机 Uvicorn 启动失败")
                time.sleep(0.05)
            with sync_playwright() as runner:
                browser = runner.chromium.launch(channel=os.getenv("AUTOSUBGEN_BROWSER_CHANNEL") or None)
                page = browser.new_page()
                page.goto(url)
                page.locator("#fileInput").set_input_files(video)
                page.locator("#modelSelect").select_option(model)
                page.locator("#startBtn").click()
                page.wait_for_function(
                    "() => ['#resultSection','#errorSection'].some("
                    "s => getComputedStyle(document.querySelector(s)).display !== 'none')",
                    timeout=timeout * 1000,
                )
                if page.locator("#errorSection").is_visible():
                    raise RuntimeError(page.locator("#errorMsg").inner_text())
                page.wait_for_function("document.querySelector('#resultVideo').videoWidth > 0",
                                       timeout=15000)
                href = page.locator("#downloadBtn").get_attribute("href")
                if not href:
                    raise RuntimeError("未生成下载链接")
                with page.expect_download() as event:
                    page.locator("#downloadBtn").click()
                downloaded = work / "download.mp4"
                event.value.save_as(downloaded)
                published = work / "videos" / event.value.suggested_filename
                with published.open("rb") as src, downloaded.open("rb") as dst:
                    if hashlib.file_digest(src, "sha256").digest() != hashlib.file_digest(dst, "sha256").digest():
                        raise RuntimeError("浏览器下载内容与成品不一致")
                info = VideoInfo(downloaded)
                print(f"浏览器预览和下载通过：{info.width}×{info.height}，{info.duration:.3f} 秒，"
                      f"{downloaded.stat().st_size} 字节，音频 {info.audio_codec}，SHA-256 一致")
                print(page.locator("#resultMeta").inner_text())
                browser.close()
            if list((work / "uploads").iterdir()) or list((work / "audio").iterdir()):
                raise RuntimeError("任务完成后仍有临时媒体文件")
        finally:
            server.should_exit = True
            thread.join()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, help="含可辨语音、浏览器可播放的 MP4")
    parser.add_argument("--model", default="tiny", help="页面下拉列表中的模型名，首次可能下载权重")
    parser.add_argument("--timeout", type=int, default=300, help="任务等待秒数")
    args = parser.parse_args()
    if not args.video.is_file() or args.video.suffix.lower() != ".mp4" or args.timeout <= 0:
        parser.error("请提供本地 MP4 文件以及正数等待时间")
    with TemporaryDirectory(prefix="autosubgen-browser-") as tmp:
        verify(args.video.resolve(), args.model, Path(tmp), args.timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
