"""字幕时间量化和 ASS 序列化。"""

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from core.models import SubtitleSegment


def timestamp(seconds: float, fmt: Literal["ass", "srt", "vtt"]) -> str:
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("字幕时间必须是非负有限数")
    scale = 100 if fmt == "ass" else 1000
    ticks = int((Decimal(str(seconds)) * scale).to_integral_value(rounding=ROUND_HALF_UP))
    total_seconds, fraction = divmod(ticks, scale)
    minutes, secs = divmod(total_seconds, 60)
    hours, mins = divmod(minutes, 60)
    if fmt == "ass":
        return f"{hours}:{mins:02d}:{secs:02d}.{fraction:02d}"
    sep = "," if fmt == "srt" else "."
    return f"{hours:02d}:{mins:02d}:{secs:02d}{sep}{fraction:03d}"


def _ass_text(value: str) -> str:
    # ASS 没有通用的反斜线转义；在原文反斜线后加不可见的 word joiner，
    # 保留字面外观，同时避免 \N、\h 等在 libass 中被当作控制字符。
    value = value.replace("\\", "\\\u2060").replace("{", r"\{").replace("}", r"\}")
    return r"\N".join(value.splitlines())


def render_ass(segments: list["SubtitleSegment"], style_line: str,
               width: int, height: int) -> str:
    lines = [
        "[Script Info]", "Title: Video Subtitles", "ScriptType: v4.00+",
        f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style_line, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for seg in segments:
        text = _ass_text(seg.text)
        if seg.translated_text:
            text = _ass_text(seg.translated_text) + r"\N" + text
        lines.append(f"Dialogue: 0,{timestamp(seg.start_time, 'ass')},"
                     f"{timestamp(seg.end_time, 'ass')},Default,,0,0,0,,{text}")
    return "\n".join(lines)
