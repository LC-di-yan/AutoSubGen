"""视频处理 - 获取视频元信息"""

import json
import math
from fractions import Fraction
from pathlib import Path

from core.media_io import VIDEO_INPUT, run_media


def _number(value: object) -> float:
    try:
        number = float(str(value))
    except ValueError:
        return 0.0
    return number if math.isfinite(number) else 0.0


def _rate(value: object) -> float:
    try:
        rate = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError, OverflowError):
        return 0.0
    return max(0.0, rate)


class VideoInfo:
    """视频元信息"""

    def __init__(self, path: Path):
        self.path = path
        self.duration: float = 0.0
        self.width: int = 0
        self.height: int = 0
        self.fps: float = 0.0
        self.codec: str = ""
        self.audio_codec: str = ""
        self._load()

    def _load(self) -> None:
        """使用 ffprobe 读取视频元信息"""
        cmd = [
            "ffprobe", "-v", "error", *VIDEO_INPUT, "-print_format", "json",
            "-show_entries", "format=duration:stream=codec_type,width,height,codec_name,"
            "avg_frame_rate,r_frame_rate,duration:stream_disposition=attached_pic:"
            "stream_tags=rotate:stream_side_data=rotation",
            str(self.path.resolve()),
        ]
        raw = run_media(cmd, "读取视频信息", read_stdout=True)
        try:
            data = json.loads(raw)
            streams = data["streams"]
            # 与 FFmpeg 的 0:V:0 / 0:a:0 一致；封面是 attached_pic 视频流。
            video = next((s for s in streams if s["codec_type"] == "video"
                          and not s.get("disposition", {}).get("attached_pic")), None)
            if video is None:
                raise RuntimeError("未找到可处理的视频流（不含封面）")
            audio_codec = next((s.get("codec_name", "") for s in streams
                                if s["codec_type"] == "audio"), "")
            self.width = int(video["width"])
            self.height = int(video["height"])
            if min(self.width, self.height) <= 0:
                raise ValueError("分辨率无效")
            self.codec = video.get("codec_name", "")
            self.audio_codec = audio_codec
            self.duration = max(0.0, _number(data.get("format", {}).get("duration")))
            if not self.duration:
                self.duration = max(0.0, _number(video.get("duration")))
            self.fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
            rotation = next((s["rotation"] for s in video.get("side_data_list", [])
                             if "rotation" in s), video.get("tags", {}).get("rotate", 0))
            if round(_number(rotation)) % 180 == 90:
                self.width, self.height = self.height, self.width
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            raise RuntimeError("无法读取视频信息：FFprobe 返回的元信息无效") from exc

    def __repr__(self) -> str:
        return (
            f"VideoInfo({self.path.name})\n"
            f"  时长: {self.duration:.1f}s\n"
            f"  分辨率: {self.width}x{self.height}\n"
            f"  FPS: {self.fps:.2f}\n"
            f"  视频编码: {self.codec}\n"
            f"  音频编码: {self.audio_codec}"
        )
