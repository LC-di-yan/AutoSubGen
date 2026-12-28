"""数据模型"""

from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from typing import Optional

from core.media_io import staged_output
from core.subtitle_format import render_ass, timestamp


def _valid_time(value: object) -> bool:
    """字幕时间戳必须是有限数值；None、布尔或非数值按无效时间丢弃。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


@dataclass
class SubtitleSegment:
    """单条字幕片段"""
    index: int
    start_time: float       # 开始时间（秒）
    end_time: float         # 结束时间（秒）
    text: str               # 原始字幕文本
    translated_text: str = ""  # 翻译后的文本（可选）

    def to_srt_block(self) -> str:
        return (
            f"{self.index}\n"
            f"{timestamp(self.start_time, 'srt')} --> {timestamp(self.end_time, 'srt')}\n"
            f"{self.text}\n"
        )

    def to_vtt_block(self) -> str:
        return (
            f"{timestamp(self.start_time, 'vtt')} --> {timestamp(self.end_time, 'vtt')}\n"
            f"{self.text}\n"
        )


@dataclass
class SubtitleResult:
    """完整的字幕结果"""
    video_path: Path
    segments: list[SubtitleSegment] = field(default_factory=list)
    language: str = ""
    duration: float = 0.0
    model_used: str = ""
    processing_time: float = 0.0

    @property
    def full_text(self) -> str:
        return "\n".join(seg.text for seg in self.segments)

    def fit_to_media(self, duration: float) -> None:
        """保留与媒体时间轴有正长度交集的字幕；未知片长时不设上界。"""
        known_duration = isfinite(duration) and duration > 0
        fitted: list[SubtitleSegment] = []
        for seg in self.segments:
            if not _valid_time(seg.start_time) or not _valid_time(seg.end_time):
                continue
            start = max(0.0, seg.start_time)
            end = min(duration, seg.end_time) if known_duration else seg.end_time
            if end <= start:
                continue
            seg.index = len(fitted) + 1
            seg.start_time, seg.end_time = start, end
            fitted.append(seg)
        self.segments = fitted
        if known_duration:
            self.duration = duration

    def to_srt(self) -> str:
        return "\n".join(seg.to_srt_block() for seg in self.segments)

    def to_vtt(self) -> str:
        return "WEBVTT\n\n" + "\n".join(seg.to_vtt_block() for seg in self.segments)

    def to_simplified_chinese(self) -> None:
        """将所有字幕文本转换为简体中文"""
        import opencc
        converter = opencc.OpenCC("t2s")
        for seg in self.segments:
            seg.text = converter.convert(seg.text)

    def translate(self, target_lang: str, source_lang: str = "",
                  api_key: str = "", base_url: str = "", model: str = "") -> str:
        """翻译所有字幕到目标语言，返回目标语言名称"""
        from core.translator import Translator, LANG_NAMES
        if not self.segments:
            return LANG_NAMES.get(target_lang, target_lang)
        t = Translator(api_key=api_key, base_url=base_url, model=model)
        texts = [seg.text for seg in self.segments]
        translated = t.translate(texts, target_lang, source_lang)
        if len(translated) != len(self.segments):
            raise RuntimeError("译文条数与字幕不符，未修改原字幕")
        for seg, trans in zip(self.segments, translated):
            seg.translated_text = trans
        return LANG_NAMES.get(target_lang, target_lang)

    def save(self, output_path: Path, fmt: str = "srt") -> Path:
        output_path = output_path.with_suffix(f".{fmt}")
        if fmt == "srt":
            content = self.to_srt()
        elif fmt == "vtt":
            content = self.to_vtt()
        elif fmt == "ass":
            content = render_ass(
                self.segments,
                "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
                "-1,0,0,0,100,100,0,0,3,0,0,2,20,20,30,1",
                384, 288,
            )
        else:
            raise ValueError(f"不支持的字幕格式: {fmt}")
        with staged_output(output_path, allow_empty=True) as staged:
            staged.write_text(content, encoding="utf-8")
        return output_path


@dataclass
class ProcessingTask:
    """处理任务"""
    video_path: Path
    mode: str = "local"                      # "api" or "local"
    language: Optional[str] = None
    model_size: str = "small"                # 仅 local 模式
    device: str = "cpu"                     # 仅 local 模式
    compute_type: str = "int8"              # 仅 local 模式
    keep_subtitles: bool = False            # 是否保留字幕文件
    output_dir: Optional[Path] = None
