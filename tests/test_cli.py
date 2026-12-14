import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import main as cli
from core.models import ProcessingTask, SubtitleResult


@pytest.mark.parametrize("failed_names", [set(), {"a.MP4"}, {"a.MP4", "b.mp4"}])
def test_batch_counts_failures_and_continues(tmp_path, monkeypatch, capsys, failed_names):
    names = ["a.MP4", "b.mp4"]
    for name in names:
        (tmp_path / name).touch()
    (tmp_path / "folder.mp4").mkdir()
    (tmp_path / "other.txt").touch()
    seen = []

    def process(task):
        name = task.video_path.name
        seen.append(name)
        if name in failed_names:
            raise RuntimeError("处理出错")

    monkeypatch.setattr(cli, "process_video", process)
    monkeypatch.setattr(cli.Config, "ensure_dirs", lambda: None)
    monkeypatch.setattr(sys, "argv", ["main.py", str(tmp_path)])
    assert cli.main() == (1 if failed_names else 0)
    assert seen == names
    assert f"成功: {2 - len(failed_names)} | 失败: {len(failed_names)}" in capsys.readouterr().out


@pytest.mark.parametrize("stage", ["extract", "recognize", "empty"])
def test_failed_jobs_propagate_and_clean_only_their_own_audio(tmp_path, monkeypatch, stage):
    audio_dir = tmp_path / "temp"
    audio_dir.mkdir()
    original = audio_dir / "sample.wav"
    original.write_bytes(b"original")
    outputs = []
    monkeypatch.setattr(cli.Config, "AUDIO_DIR", audio_dir)
    monkeypatch.setattr(cli, "VideoInfo", lambda _: SimpleNamespace(
        width=1280, height=720, duration=1, codec="h264"))

    def extract(video, output):
        outputs.append(output)
        output.write_bytes(b"partial" if stage == "extract" else b"audio")
        if stage == "extract":
            raise RuntimeError("extract")
        return output

    def transcribe(task, audio):
        assert audio.read_bytes() == b"audio"
        if stage == "recognize":
            raise RuntimeError("recognize")
        return SubtitleResult(task.video_path)

    monkeypatch.setattr(cli.AudioExtractor, "extract", extract)
    monkeypatch.setattr(cli, "_transcribe", transcribe)
    for suffix in (".mp4", ".mkv"):
        video = tmp_path / f"sample{suffix}"
        video.touch()
        with pytest.raises(RuntimeError, match="未识别到有效字幕" if stage == "empty" else stage):
            cli.process_video(ProcessingTask(video))
        assert list(audio_dir.iterdir()) == [original]
        assert original.read_bytes() == b"original"
    assert len(set(outputs)) == 2


def test_cli_entrypoint_exits_nonzero_for_missing_input(tmp_path):
    completed = subprocess.run(
        [sys.executable, str(Path(cli.__file__).resolve()), str(tmp_path / "missing.mp4")],
        cwd=tmp_path, capture_output=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False,
    )
    assert completed.returncode == 1
    assert "路径不存在" in completed.stdout


def test_keep_subs_disambiguates_same_stem_only_in_batch(tmp_path, monkeypatch):
    files = ["sample.01.mp4", "sample.01.mkv", "other.mp4"]
    for name in files:
        (tmp_path / name).touch()
    observed = {}
    subtitle_dir = tmp_path / "subtitles"
    monkeypatch.setattr(cli.Config, "SUBTITLE_DIR", subtitle_dir)
    monkeypatch.setattr(cli.Config, "ensure_dirs", lambda: None)
    monkeypatch.setattr(cli, "process_video", lambda task: observed.update(
        {task.video_path.name: task.output_dir}
    ))
    monkeypatch.setattr(sys, "argv", ["main.py", str(tmp_path), "--keep-subs"])
    assert cli.main() == 0
    assert observed == {name: (None if name == "other.mp4" else subtitle_dir / name)
                        for name in files}


def test_cli_error_is_readable_in_redirected_legacy_encoding(tmp_path):
    done = subprocess.run(
        [sys.executable, str(Path(cli.__file__).resolve()), str(tmp_path / "missing.mp4")],
        cwd=tmp_path, capture_output=True, encoding="gbk",
        env={**os.environ, "PYTHONIOENCODING": "gbk:strict"}, check=False,
    )
    assert done.returncode == 1 and "路径不存在" in done.stdout
    assert not done.stderr
