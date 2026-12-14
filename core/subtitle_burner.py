"""字幕烧录 - 将字幕嵌入视频（硬编码），支持样式自定义"""

from pathlib import Path
from typing import Optional

from core.media_io import AUDIO_MAP, FFMPEG, VIDEO_INPUT, VIDEO_MAP, run_media, staged_output
from core.models import SubtitleSegment
from core.subtitle_format import render_ass
from core.subtitle_style import SubtitleStyle, hex_to_ass
from core.video_processor import VideoInfo


class SubtitleBurner:
    """将字幕烧录到视频中，支持自定义样式"""

    @classmethod
    def burn(
        cls,
        video_path: Path,
        segments: list[SubtitleSegment],
        output_path: Path,
        video_width: int | None = None,
        video_height: int | None = None,
        style: Optional[SubtitleStyle] = None,
    ) -> Path:
        if not segments:
            raise ValueError("字幕片段为空，无法烧录")
        if video_path.resolve() == output_path.resolve():
            raise ValueError("烧录输出路径不能与输入相同")
        if video_width is None or video_height is None:
            info = VideoInfo(video_path)
            video_width = info.width if video_width is None else video_width
            video_height = info.height if video_height is None else video_height
        if min(video_width, video_height) <= 0:
            raise ValueError("字幕画布尺寸必须为正整数")

        print("  🔥 正在烧录字幕到视频...")
        with staged_output(output_path) as staged:
            # 固定的相对滤镜文件名，防止 FFmpeg 重新解释路径中的冒号、引号、逗号等。
            ass_path = staged.parent / "subs.ass"
            cls._write_ass(ass_path, segments, style or SubtitleStyle(), video_width, video_height)
            run_media([
                *FFMPEG, *VIDEO_INPUT, "-i", str(video_path.resolve()),
                "-map", VIDEO_MAP, "-map", f"{AUDIO_MAP}?",
                "-vf", "ass=subs.ass", "-c:a", "copy", str(staged),
            ], "字幕烧录", cwd=staged.parent)
        return output_path

    @staticmethod
    def _write_ass(path: Path, segments: list[SubtitleSegment], style: SubtitleStyle,
                   width: int, height: int) -> None:
        primary = hex_to_ass(style.primary_color)
        outline = hex_to_ass(style.outline_color)
        bold = -1 if style.bold else 0
        font_size = max(10, min(48, int(height * style.font_size_ratio)))
        margin_v = max(20, height // 20)
        margin_h = width // 6
        style_line = (
            f"Style: Default,{style.font_name},{font_size},{primary},&H000000FF,{outline},"
            f"&H00000000,{bold},0,0,0,100,100,0,0,1,{style.outline_width},1,2,"
            f"{margin_h},{margin_h},{margin_v},1"
        )
        path.write_text(render_ass(segments, style_line, width, height), encoding="utf-8")
