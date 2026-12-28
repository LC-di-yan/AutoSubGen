"""纯文件工具函数的契约测试：不访问模型、外部服务或真实媒体。"""

from pathlib import Path

import pytest

from utils.file_utils import (
    find_video_files,
    format_duration,
    get_file_size,
    get_output_video_path,
)


def test_format_duration_breaks_down_hours_minutes_seconds() -> None:
    assert format_duration(0) == "0m00s"
    # 不足一秒的余数按截断处理，不进位。
    assert format_duration(59.9) == "0m59s"
    assert format_duration(60) == "1m00s"
    assert format_duration(65) == "1m05s"
    assert format_duration(3600) == "1h00m00s"
    assert format_duration(3661) == "1h01m01s"


def test_get_file_size_scales_by_unit(tmp_path: Path) -> None:
    target = tmp_path / "sample.bin"
    target.write_bytes(b"x" * 512)
    assert get_file_size(target) == "512.0 B"
    target.write_bytes(b"x" * 1024)
    assert get_file_size(target) == "1.0 KB"
    target.write_bytes(b"x" * 1024 * 1024)
    assert get_file_size(target) == "1.0 MB"


@pytest.mark.parametrize(("source", "expected"), [
    ("lecture.01.mp4", "lecture.01_subtitled.mp4"),
    ("视频片段.MKV", "视频片段_subtitled.MKV"),
    ("Lecture.01.MP4", "Lecture.01_subtitled.MP4"),
])
def test_output_video_path_keeps_stem_and_suffix(source: str, expected: str) -> None:
    assert get_output_video_path(Path(source)).name == expected


def test_find_video_files_skips_directories_and_unsupported(tmp_path: Path) -> None:
    (tmp_path / "clip.mp4").touch()
    (tmp_path / "clip.txt").touch()
    (tmp_path / "notes").mkdir()
    names = [item.name for item in find_video_files(str(tmp_path))]
    assert names == ["clip.mp4"]
    with pytest.raises(ValueError, match="不支持"):
        find_video_files(str(tmp_path / "clip.txt"))
