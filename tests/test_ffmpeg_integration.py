"""真实媒体集成：除语音识别外不替换 FFmpeg/ffprobe/libass 或文件系统。"""

from pathlib import Path
import subprocess
import wave

from core.audio_extractor import AudioExtractor
from core.models import SubtitleSegment
from core.subtitle_burner import SubtitleBurner
from core.video_processor import VideoInfo


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *args],
        capture_output=True, check=True,
    ).stdout


def test_real_media_extract_and_burn_visible_subtitles(tmp_path: Path) -> None:
    source = tmp_path / "演示, sample.01's [clip].mp4"
    target = tmp_path / "成品.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=1",
            "-f", "lavfi", "-i", "sine=frequency=400:duration=1",
            "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(source))
    metadata = VideoInfo(source)
    assert (metadata.width, metadata.height) == (320, 180)
    assert 0.9 <= metadata.duration <= 1.2

    audio = AudioExtractor.extract(source, tmp_path / "audio.wav")
    with wave.open(str(audio), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
        assert wav.getnframes() >= 15000

    SubtitleBurner.burn(source, [SubtitleSegment(1, 0, 1, "Visible subtitle")],
                        target, metadata.width, metadata.height)
    assert VideoInfo(target).audio_codec == "aac"
    frame = _ffmpeg("-ss", "0.5", "-i", str(target), "-frames:v", "1",
                    "-pix_fmt", "gray", "-f", "rawvideo", "-")
    assert len(frame) == 320 * 180
    # 纯黑源视频：应当只有画面下半部存在字幕的亮像素，不能只验证文件非空。
    assert max(frame[:320 * 90]) < 32
    assert sum(p > 120 for p in frame[320 * 90:]) > 15


def test_cli_end_to_end_with_compatible_asr_server(tmp_path: Path) -> None:
    """可复跑的 CLI 成功路径：仅远端付费服务换成本机 HTTP 测试服务器。"""
    import json
    import os
    import sys
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    class AsrHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            assert self.path == "/v1/audio/transcriptions"
            body = self.rfile.read(int(self.headers["Content-Length"]))
            assert b"RIFF" in body and b"verbose_json" in body
            payload = json.dumps({
                "text": "歡迎", "language": "zh", "duration": 1,
                "segments": [{"id": 0, "start": 0.125, "end": 0.875, "text": "歡迎",
                              "seek": 0, "tokens": [], "temperature": 0, "avg_logprob": 0,
                              "compression_ratio": 1, "no_speech_prob": 0}],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    source = tmp_path / "lecture.01.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=1",
            "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "mpeg4", "-c:a", "aac",
            "-shortest", str(source))
    output = tmp_path / "artifacts"
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOSUBGEN_")}
    # 逐一覆盖子目录，避免私有旧配置里显式指定的目录被用于测试写入。
    for key, child in (("OUTPUT", ""), ("UPLOAD", "uploads"), ("AUDIO", "audio"),
                       ("SUBTITLE", "subtitles"), ("VIDEO", "videos")):
        env[f"AUTOSUBGEN_{key}_DIR"] = str(output / child)
    with ThreadingHTTPServer(("127.0.0.1", 0), AsrHandler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            cli = Path(__file__).resolve().parents[1] / "main.py"
            done = subprocess.run(
                [sys.executable, str(cli), str(source), "--mode", "api", "--keep-subs"],
                env={**env, "PYTHONUTF8": "1",
                     "OPENAI_API_KEY": "local-fixture", "NO_PROXY": "127.0.0.1",
                     "OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1"},
                cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=45,
            )
        finally:
            server.shutdown()
            worker.join()
    assert done.returncode == 0, done.stdout + done.stderr
    assert VideoInfo(output / "videos/lecture.01_subtitled.mp4").width == 320
    for ext, timecode in (("srt", "00:00:00,125"), ("vtt", "00:00:00.125")):
        content = (output / f"subtitles/lecture.01.{ext}").read_text(encoding="utf-8")
        assert timecode in content and "欢迎" in content
    assert not list((output / "audio").iterdir())
