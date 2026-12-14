import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from core import audio_extractor, subtitle_burner, video_processor
from core.audio_extractor import AudioExtractor
from core.media_io import run_media
from core.models import SubtitleResult, SubtitleSegment
from core.subtitle_burner import SubtitleBurner
from core.subtitle_generator import SubtitleGenerator
from core.video_processor import VideoInfo


def test_same_stem_concurrent_burns_use_private_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sentinel = Path("_tmp_sub_Film, '01'_.ass")
    sentinel.write_text("keep")
    video = Path("Film, '01'.mp4")
    video.touch()
    barrier = Barrier(2)

    def encode(cmd, action, *, cwd):
        staged = Path(cmd[-1])
        assert staged.parent == cwd
        assert cmd[cmd.index("-i") + 1] == str(video.resolve())
        assert cmd[cmd.index("-vf") + 1] == "ass=subs.ass"
        assert cmd.count("-map") == 2 and "0:V:0" in cmd and "0:a:0?" in cmd
        assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
        barrier.wait(timeout=5)
        staged.write_bytes((cwd / "subs.ass").read_bytes())

    monkeypatch.setattr(subtitle_burner, "run_media", encode)

    def burn(n):
        target = Path(f"out{n}.mp4")
        segment = SubtitleSegment(1, 0, 1, f"唯一字幕{n}")
        assert SubtitleBurner.burn(video, [segment], target, 720, 1280) == target
        return target.read_text(encoding="utf-8")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(burn, [1, 2])
    assert "唯一字幕1" in first and "唯一字幕2" not in first
    assert "唯一字幕2" in second and "唯一字幕1" not in second
    assert "PlayResX: 720\nPlayResY: 1280" in first
    assert sentinel.read_text() == "keep"
    assert not list(tmp_path.glob(".autosub-*"))


@pytest.mark.parametrize("producer", ["burn", "extract"])
@pytest.mark.parametrize("failure", ["tool", "empty"])
def test_failed_producers_do_not_publish_partial_files(tmp_path, monkeypatch, producer, failure):
    video = tmp_path / "video.mp4"
    target = tmp_path / ("result.wav" if producer == "extract" else "result.mp4")
    target.write_bytes(b"previous")

    def tool(cmd, action, **kwargs):
        staged = Path(cmd[-1])
        assert staged != target and staged.suffix == target.suffix
        if producer == "extract":
            assert cmd[cmd.index("-map") + 1] == "0:a:0"
        if failure == "tool":
            staged.write_bytes(b"partial")
            raise RuntimeError("tool failed")
        staged.touch()

    monkeypatch.setattr(audio_extractor if producer == "extract" else subtitle_burner,
                        "run_media", tool)
    with pytest.raises(RuntimeError):
        if producer == "extract":
            AudioExtractor.extract(video, target)
        else:
            SubtitleBurner.burn(video, [SubtitleSegment(1, 0, 1, "示例")], target, 1280, 720)
    assert target.read_bytes() == b"previous"
    assert set(tmp_path.iterdir()) == {target}


def test_export_preserves_dotted_basename_and_ass_literals(tmp_path):
    segment = SubtitleSegment(1, 1.005, 3599.9999, "第一行\r\n{原文}" + r"\N", "译文\n第二行")
    result = SubtitleResult(tmp_path / "lecture.01.mp4", [segment])
    paths = SubtitleGenerator.save(result, tmp_path / "lecture.01", {"srt", "vtt", "ass"})
    assert {p.name for p in paths.values()} == {"lecture.01.srt", "lecture.01.vtt", "lecture.01.ass"}
    assert "00:00:01,005 --> 01:00:00,000" in paths["srt"].read_text(encoding="utf-8")
    assert "00:00:01.005 --> 01:00:00.000" in paths["vtt"].read_text(encoding="utf-8")
    dialogue, = [line for line in paths["ass"].read_text(encoding="utf-8").splitlines()
                 if line.startswith("Dialogue:")]
    assert "0:00:01.01,1:00:00.00" in dialogue
    assert r"译文\N第二行\N第一行\N\{原文\}" in dialogue
    assert dialogue.endswith("\\\u2060N")
    assert result.save(tmp_path / "full.name.vtt", "srt").name == "full.name.srt"


def test_probe_uses_first_real_stream_and_display_rotation(tmp_path, monkeypatch):
    data = {
        "format": {"duration": "N/A"},
        "streams": [
            {"codec_type": "video", "disposition": {"attached_pic": 1}},
            {"codec_type": "audio", "codec_name": "aac"},
            {"codec_type": "video", "width": 1920, "height": 1080, "codec_name": "h264",
             "avg_frame_rate": "0/0", "r_frame_rate": "30000/1001", "duration": "2.5",
             "side_data_list": [{"rotation": -90}]},
            {"codec_type": "video", "width": 3840, "height": 2160},
            {"codec_type": "audio", "codec_name": "ac3"},
        ],
    }

    def probe(cmd, action, **kwargs):
        assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
        assert "-format_whitelist" in cmd
        return json.dumps(data)

    monkeypatch.setattr(video_processor, "run_media", probe)
    info = VideoInfo(tmp_path / "phone.mov")
    assert (info.width, info.height, info.codec, info.audio_codec) == (1080, 1920, "h264", "aac")
    assert info.fps == pytest.approx(30000 / 1001)
    assert info.duration == 2.5


@pytest.mark.parametrize("raw", ["not-json", "{}", '{"streams":[]}',
                                '{"streams":[{"codec_type":"video","disposition":{"attached_pic":1}}]}'])
def test_probe_reports_invalid_video(monkeypatch, raw):
    monkeypatch.setattr(video_processor, "run_media", lambda *a, **kw: raw)
    with pytest.raises(RuntimeError, match="视频"):
        VideoInfo(Path("input.mp4"))


@pytest.mark.parametrize("raw", ["", "N/A", "NaN", "-1", "inf"])
def test_audio_duration_rejects_invalid_values(monkeypatch, raw):
    monkeypatch.setattr(audio_extractor, "run_media", lambda *a, **kw: raw)
    with pytest.raises(RuntimeError, match="时长"):
        AudioExtractor.get_audio_duration(Path("speech.wav"))


def test_tool_error_shows_bounded_diagnostic_tail_and_missing_tool(tmp_path):
    script = "import sys; sys.stderr.buffer.write(b'x'*8192+b'\\xff diagnostic'); sys.exit(3)"
    with pytest.raises(RuntimeError, match="退出码 3") as caught:
        run_media([sys.executable, "-c", script], "测试工具")
    assert str(caught.value).endswith("diagnostic") and len(str(caught.value)) < 4200
    with pytest.raises(RuntimeError, match="找不到"):
        run_media([str(tmp_path / "absent")], "测试工具")
