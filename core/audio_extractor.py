"""音频提取 - 从视频中提取音频"""

import math
from pathlib import Path

from core.media_io import AUDIO_MAP, FFMPEG, VIDEO_INPUT, run_media, staged_output
from settings import Config


class AudioExtractor:
    """从视频文件中提取音频（WAV 格式, 16kHz 单声道）"""

    @staticmethod
    def extract(video_path: Path, output_path: Path) -> Path:
        """
        提取音频并保存为 WAV 文件

        Args:
            video_path:  输入视频路径
            output_path: 输出 WAV 路径

        Returns:
            输出 WAV 文件路径

        Raises:
            RuntimeError: FFmpeg 执行失败
        """
        if video_path.resolve() == output_path.resolve():
            raise ValueError("音频输出路径不能与输入相同")
        with staged_output(output_path) as staged:
            run_media([
                *FFMPEG, *VIDEO_INPUT, "-i", str(video_path.resolve()), "-map", AUDIO_MAP,
                "-acodec", "pcm_s16le", "-ar", str(Config.SAMPLE_RATE),
                "-ac", "1", "-f", "wav", str(staged),
            ], "音频提取")
        return output_path

    @staticmethod
    def get_audio_duration(audio_path: Path) -> float:
        """获取音频文件时长（秒）"""
        cmd = [
            "ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path.resolve()),
        ]
        raw = run_media(cmd, "获取音频时长", read_stdout=True)
        try:
            duration = float(raw.strip())
        except ValueError as exc:
            raise RuntimeError("无法确定音频时长") from exc
        if not math.isfinite(duration) or duration < 0:
            raise RuntimeError("音频时长无效")
        return duration
