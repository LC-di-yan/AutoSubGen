"""语音识别 - 基于 OpenAI Whisper 的本地语音转文字"""

import os
import time
from pathlib import Path
from threading import Lock
from typing import Optional

import whisper

from core.models import SubtitleResult, SubtitleSegment

class SpeechRecognizer:
    """
    单进程共享一个 Whisper 模型。推理会向模型注册临时钩子，不可并发调用。
    磁盘检查点的下载、校验和缓存交由 openai-whisper 处理。
    """

    _inference_lock = Lock()
    _model_cache: dict[tuple[str, str, Path], whisper.Whisper] = {}

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
    ):
        self.model_size = model_size
        self.device = device
        # 兼容原有调用参数；openai-whisper 不提供 int8 推理后端。
        self.compute_type = compute_type

    def _load_model(self) -> whisper.Whisper:
        """调用端持有 _inference_lock，确保切换模型时没有在途推理。"""
        cache_dir = Path(os.getenv("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "whisper"
        key = (self.model_size, self.device, cache_dir)
        if key in self._model_cache:
            return self._model_cache[key]

        if self.model_size not in whisper.available_models():
            raise ValueError(
                f"未知模型: {self.model_size}。可用: {whisper.available_models()}"
            )

        # 先释放旧实例，再加载可能占用数 GB 的新模型；不动磁盘上的检查点。
        self._model_cache.clear()
        print(f"  📦 加载 Whisper 模型 '{self.model_size}'...")
        try:
            model = whisper.load_model(self.model_size, device=self.device)
        except Exception as e:
            raise RuntimeError(
                f"模型下载/加载失败: {e}\n请检查网络、设备和缓存目录 {cache_dir}。"
                "首次运行需要联网下载 openai-whisper 的原版检查点，"
                "缓存完整后可离线使用。"
            ) from e

        self._model_cache[key] = model
        return self._model_cache[key]

    def transcribe(
        self,
        audio_path: Path,
        language: Optional[str] = None,
        verbose: bool = False,
    ) -> SubtitleResult:
        """
        转录音频文件为字幕

        Args:
            audio_path: 音频文件路径 (WAV 16kHz mono)
            language:   语言代码 (None=自动检测, "zh"=中文, "en"=英文)
            verbose:    是否显示 Whisper 详细输出

        Returns:
            SubtitleResult 包含所有识别结果

        Raises:
            RuntimeError: 识别过程出错
        """
        start_time = time.perf_counter()

        if not audio_path.is_file():
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        with self._inference_lock:
            print("  🎤 开始语音识别...")
            result = self._load_model().transcribe(
                str(audio_path), verbose=verbose, language=language or None
            )

        elapsed = time.perf_counter() - start_time

        # 构建结果
        segments: list[SubtitleSegment] = []
        for seg in result["segments"]:
            text = seg["text"].strip()
            if not text:
                continue
            segments.append(SubtitleSegment(
                index=len(segments) + 1,
                start_time=seg["start"],
                end_time=seg["end"],
                text=text,
            ))

        detected_lang = result["language"]
        audio_duration = segments[-1].end_time if segments else 0.0

        subtitle_result = SubtitleResult(
            video_path=audio_path,
            segments=segments,
            language=detected_lang,
            duration=audio_duration,
            model_used=self.model_size,
            processing_time=elapsed,
        )

        # 显示识别统计
        speed_ratio = audio_duration / elapsed if elapsed > 0 else 0
        print(f"  ✅ 识别完成 | 语言: {detected_lang} | "
              f"耗时: {elapsed:.1f}s | "
              f"实时率: {speed_ratio:.1f}x | "
              f"字幕条数: {len(segments)}")

        return subtitle_result

    @staticmethod
    def available_models() -> list[str]:
        """获取可用模型列表"""
        return whisper.available_models()
