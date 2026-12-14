"""API 语音识别 - 基于 OpenAI Whisper API（兼容任何 OpenAI 接口服务）"""

import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional, TypedDict

from openai import APIError, OpenAI

from core.models import SubtitleResult, SubtitleSegment

# Leave room for the multipart envelope under the service's 25 MB limit.
_MAX_AUDIO_BYTES = 24_000_000


class _TranscriptionHints(TypedDict, total=False):
    language: str
    prompt: str


class ApiRecognizer:
    """
    基于 API 的语音识别

    使用 OpenAI Whisper API 或任何兼容接口（如 API 代理、国产模型服务）。
    环境变量:
      OPENAI_API_KEY   - API 密钥（必填）
      OPENAI_BASE_URL  - 自定义接口地址（可选，默认 https://api.openai.com/v1）
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL")

        if not self.api_key:
            raise ValueError(
                "未设置 API Key\n"
                "  方式: export OPENAI_API_KEY=sk-xxx  (或 set OPENAI_API_KEY=sk-xxx)"
            )

        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)

    def transcribe(
        self,
        audio_path: Path,
        language: Optional[str] = None,
        prompt: Optional[str] = None,
    ) -> SubtitleResult:
        """
        通过 API 转录音频

        Args:
            audio_path: 音频文件路径
            language:   语言代码 (None=自动检测, "zh", "en" 等)
            prompt:     提示词，帮助模型识别特定术语

        Returns:
            SubtitleResult
        """
        start = time.perf_counter()

        if not audio_path.is_file():
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        with self._ensure_file_size(audio_path) as upload_path, upload_path.open("rb") as f:
            hints: _TranscriptionHints = {}
            if language:
                hints["language"] = language
            if prompt:
                hints["prompt"] = prompt
            print("  🌐 发送到 API 进行识别...")
            try:
                response = self.client.audio.transcriptions.create(
                    model="whisper-1", file=f, response_format="verbose_json", **hints
                )
            except APIError as exc:
                # 兼容服务返回的原始错误正文可能包含请求凭据。
                raise RuntimeError(f"语音识别 API 调用失败（{type(exc).__name__}）") from exc

        elapsed = time.perf_counter() - start

        # 解析结果
        segments: list[SubtitleSegment] = []
        for seg in response.segments or []:
            text = seg.text.strip()
            if text:
                segments.append(SubtitleSegment(
                    index=len(segments) + 1,
                    start_time=seg.start,
                    end_time=seg.end,
                    text=text,
                ))

        detected_lang = language or response.language or ""
        audio_duration = response.duration
        speed_ratio = audio_duration / elapsed if elapsed > 0 else 0

        print(f"  ✅ 识别完成 | 语言: {detected_lang} | "
              f"耗时: {elapsed:.1f}s | "
              f"实时率: {speed_ratio:.1f}x | "
              f"字幕条数: {len(segments)}")

        return SubtitleResult(
            video_path=audio_path,
            segments=segments,
            language=detected_lang,
            duration=audio_duration,
            model_used="whisper-1 (API)",
            processing_time=elapsed,
        )

    @contextmanager
    def _ensure_file_size(self, audio_path: Path) -> Iterator[Path]:
        """超限时创建本次调用专用的 MP3；所有退出路径均回收它。"""
        if audio_path.stat().st_size <= _MAX_AUDIO_BYTES:
            yield audio_path
            return

        print("  ⚡ 音频文件超过安全上传上限，正在压缩...")
        with TemporaryDirectory(prefix="autosubgen-asr-") as tmp:
            compressed = Path(tmp) / "audio.mp3"
            cmd = [
                "ffmpeg", "-nostdin", "-v", "error", "-i", str(audio_path),
                "-acodec", "libmp3lame", "-ar", "16000", "-ac", "1", "-b:a", "64k",
                str(compressed),
            ]
            try:
                subprocess.run(cmd, capture_output=True, check=True)
            except FileNotFoundError as exc:
                raise RuntimeError("无法压缩音频：未找到 ffmpeg") from exc
            except subprocess.CalledProcessError as exc:
                detail = (exc.stderr or b"").decode(errors="replace").strip()[-1000:]
                raise RuntimeError(f"音频压缩失败：{detail}") from exc
            if not compressed.is_file() or compressed.stat().st_size == 0:
                raise RuntimeError("音频压缩未生成有效文件")
            if compressed.stat().st_size > _MAX_AUDIO_BYTES:
                raise ValueError("音频压缩后仍超过安全上传上限，请分段处理或使用本地识别")
            yield compressed
