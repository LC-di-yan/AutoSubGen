"""字幕生成 - 保存字幕文件"""

from pathlib import Path

from core.models import SubtitleResult


class SubtitleGenerator:
    """字幕生成与保存"""

    @staticmethod
    def save(
        result: SubtitleResult,
        output_path: Path,
        formats: set[str] | None = None,
    ) -> dict[str, Path]:
        """
        保存字幕到文件

        Args:
            result:      字幕识别结果
            output_path: 输出文件路径（不含后缀）
            formats:     字幕格式集合，默认 {"srt", "vtt"}

        Returns:
            格式到路径的映射，如 {"srt": Path("output.srt"), "vtt": Path("output.vtt")}
        """
        if formats is None:
            formats = {"srt", "vtt"}

        unsupported = formats - {"srt", "vtt", "ass"}
        if unsupported:
            raise ValueError(f"不支持的字幕格式: {', '.join(sorted(unsupported))}")
        saved = {}
        for fmt in sorted(formats):
            # 这里接收基名，可能含多段点号；底层 save 接收的是文件路径。
            path = result.save(output_path.with_name(f"{output_path.name}.{fmt}"), fmt)
            saved[fmt] = path

        return saved

    @staticmethod
    def print_summary(saved_paths: dict[str, Path]):
        """打印字幕文件摘要"""
        print("  📄 已生成字幕文件:")
        for fmt, path in saved_paths.items():
            size = path.stat().st_size
            print(f"     {fmt.upper():>4}: {path} ({size / 1024:.1f} KB)")
