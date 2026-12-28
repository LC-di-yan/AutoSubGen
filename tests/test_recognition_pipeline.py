"""离线验证识别资源生命周期、翻译完整性和模型缓存。"""

import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from core.api_recognizer import ApiRecognizer
from core.models import SubtitleResult, SubtitleSegment
from core.translator import Translator


@pytest.mark.parametrize("outcome", ["ok", "tool_failure", "too_large", "api_failure"])
@pytest.mark.parametrize("extension", [".mp3", ".wav"])
def test_compression_isolated_and_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, extension: str,
) -> None:
    monkeypatch.setattr("core.api_recognizer._MAX_AUDIO_BYTES", 10)
    original = tmp_path / f"clip{extension}"
    adjacent = original.with_suffix(".mp3")
    adjacent.write_bytes(b"user mp3 file")
    original.write_bytes(b"the original audio")
    created: list[Path] = []

    def compress(cmd: list[str], **kwargs: object) -> None:
        output = Path(cmd[-1])
        assert output.parent != original.parent
        assert original != output != adjacent
        created.append(output)
        output.write_bytes(b"x" * (11 if outcome == "too_large" else 5))
        if outcome == "tool_failure":
            raise subprocess.CalledProcessError(1, cmd, stderr=b"fixture")

    monkeypatch.setattr("core.api_recognizer.subprocess.run", compress)
    with patch("core.api_recognizer.OpenAI") as factory:
        api = factory.return_value.audio.transcriptions.create
        api.return_value = SimpleNamespace(segments=[], language="en", duration=1.5)
        if outcome == "api_failure":
            api.side_effect = RuntimeError("fixture")
        recognizer = ApiRecognizer(api_key="fixture")
        if outcome == "ok":
            assert recognizer.transcribe(original).duration == 1.5
        else:
            with pytest.raises((ValueError, RuntimeError)):
                recognizer.transcribe(original)
        assert api.call_count == int(outcome in {"ok", "api_failure"})
    assert len(created) == 1 and not created[0].parent.exists()
    assert original.read_bytes() == b"the original audio"
    if adjacent != original:
        assert adjacent.read_bytes() == b"user mp3 file"


def _reply(content: str, reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(choices=[
        SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=reason),
    ])


def test_translation_batches_reorder_and_keep_each_byte_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Translator, "_MAX_BATCH_LINES", 2)
    monkeypatch.setattr(Translator, "_MAX_BATCH_BYTES", 18)
    with patch("core.translator.OpenAI") as factory:
        api = factory.return_value.chat.completions.create
        api.side_effect = [_reply("2、B\n1. A"), _reply("1. C"), _reply("1) D")]
        t = Translator(api_key="fixture", model="example-chat")
        assert t.translate(["a\nb", "b", "中文中文", "d"], "en") == ["A", "B", "C", "D"]
        batches = [call.kwargs["messages"][1]["content"] for call in api.call_args_list]
        assert batches == ["1. a b\n2. b", "1. 中文中文", "1. d"]
        assert all(len(batch.encode()) <= 18 for batch in batches)
        assert all(call.kwargs["model"] == "example-chat" for call in api.call_args_list)


@pytest.mark.parametrize("response", [
    _reply("2. 漏"), _reply("1. 甲\n1. 乙"), _reply("1. 甲\n3. 乙"),
    _reply("1. 甲\n说明"), _reply("1. 甲\n2. "), _reply("1. 甲\n2. 乙", "length"),
])
def test_late_batch_failure_does_not_change_subtitles(
    monkeypatch: pytest.MonkeyPatch, response: SimpleNamespace,
) -> None:
    monkeypatch.setattr(Translator, "_MAX_BATCH_LINES", 2)
    result = SubtitleResult(Path("fixture"), [
        SubtitleSegment(i, 0, 1, "text", "原译文") for i in range(1, 5)
    ])
    with patch("core.translator.OpenAI") as factory:
        api = factory.return_value.chat.completions.create
        api.side_effect = [_reply("1. A\n2. B"), response]
        with pytest.raises(RuntimeError):
            result.translate("en", api_key="fixture")
        assert api.call_count == 2
    assert [s.translated_text for s in result.segments] == ["原译文"] * 4


def test_reject_single_oversize_line_before_sending(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Translator, "_MAX_BATCH_BYTES", 20)
    with patch("core.translator.OpenAI") as factory:
        t = Translator(api_key="fixture")
        with pytest.raises(ValueError, match="第 2 条过长"):
            t.translate(["a", "汉" * 7], "en")
        factory.return_value.chat.completions.create.assert_not_called()


def test_translate_never_uses_asr_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from settings import Config

    monkeypatch.setattr(Config, "TRANSLATE_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "asr-fixture")
    monkeypatch.setattr(Config, "API_KEY", "asr-fixture")
    with patch("core.translator.OpenAI") as factory:
        with pytest.raises(ValueError, match="TRANSLATE_API_KEY"):
            Translator()
        factory.assert_not_called()
        monkeypatch.setattr(Config, "TRANSLATE_API_KEY", "translation-fixture")
        monkeypatch.setattr(Config, "TRANSLATE_BASE_URL", "https://translation.invalid/v1")
        translator = Translator()
        factory.assert_called_once_with(
            api_key="translation-fixture", base_url="https://translation.invalid/v1",
        )
        assert translator.model == Config.TRANSLATE_MODEL


def test_shared_model_loads_once_and_never_overlaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.speech_recognizer import SpeechRecognizer

    audio = tmp_path / "source.wav"
    audio.touch()
    counts = {"active": 0, "peak": 0}
    guard = threading.Lock()
    start = threading.Barrier(3)

    def transcribe(*args: object, **kwargs: object) -> dict[str, object]:
        with guard:
            counts["active"] += 1
            counts["peak"] = max(counts["peak"], counts["active"])
        time.sleep(0.03)
        with guard:
            counts["active"] -= 1
        return {"language": "en", "segments": [
            {"id": 0, "start": 0, "end": 0.5, "text": " "},
            {"id": 1, "start": 0.5, "end": 1, "text": "hello"},
        ]}

    def load(*args: object, **kwargs: object) -> Mock:
        time.sleep(0.03)
        return Mock(transcribe=transcribe)

    def worker() -> SubtitleResult:
        start.wait(timeout=5)
        return SpeechRecognizer("base.en").transcribe(audio)

    monkeypatch.setattr(SpeechRecognizer, "_model_cache", {})
    with patch("whisper.load_model", side_effect=load) as loader, ThreadPoolExecutor(3) as pool:
        futures = [pool.submit(worker) for _ in range(3)]
        results = [f.result(timeout=8) for f in futures]
        loader.assert_called_once_with("base.en", device="cpu")
        assert counts == {"active": 0, "peak": 1}
        for result in results:
            assert [(s.index, s.text) for s in result.segments] == [(1, "hello")]
        SpeechRecognizer("tiny").transcribe(audio)
        assert len(SpeechRecognizer._model_cache) == 1
        SpeechRecognizer("base.en").transcribe(audio)
        assert loader.call_count == 3


def test_model_error_respects_xdg_and_preserves_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.speech_recognizer import SpeechRecognizer

    cache = tmp_path / "whisper"
    cache.mkdir()
    checkpoint = cache / "small.pt"
    checkpoint.write_bytes(b"existing")
    audio = tmp_path / "source.wav"
    audio.touch()
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setattr(SpeechRecognizer, "_model_cache", {})
    with patch("whisper.load_model", side_effect=RuntimeError("fixture")):
        with pytest.raises(RuntimeError) as error:
            SpeechRecognizer().transcribe(audio)
        assert str(cache) in str(error.value)
    assert checkpoint.read_bytes() == b"existing"


def test_fit_to_media_clips_whisper_padding_and_renumbers() -> None:
    result = SubtitleResult(Path("fixture"), [
        SubtitleSegment(3, -2, -1, "before"),
        SubtitleSegment(4, -1, 2, "intro"),
        SubtitleSegment(5, 2, 2, "zero"),
        SubtitleSegment(6, 3, 2, "reversed"),
        SubtitleSegment(7, 5, 10, "outro", "结尾"),
        SubtitleSegment(8, 8.2, 10, "after"),
        SubtitleSegment(9, float("nan"), 4, "nan"),
        SubtitleSegment(10, 1, float("inf"), "inf"),
    ], duration=10)
    result.fit_to_media(8.2)
    assert result.duration == 8.2
    assert result.segments == [
        SubtitleSegment(1, 0, 2, "intro"),
        SubtitleSegment(2, 5, 8.2, "outro", "结尾"),
    ]
    assert "00:00:08,200" in result.to_srt()


@pytest.mark.parametrize(("start", "end"), [
    (None, 1.0), (1.0, None), ("nan", 1.0), (1.0, "nan"),
    (True, 1.0), (1.0, False),
])
def test_fit_to_media_drops_non_numeric_time_segments(start: object, end: object) -> None:
    result = SubtitleResult(Path("fixture"), [
        SubtitleSegment(3, start, end, "invalid"),
        SubtitleSegment(4, 0.2, 0.8, "valid"),
    ], duration=5)
    result.fit_to_media(5.0)
    assert result.segments == [SubtitleSegment(1, 0.2, 0.8, "valid")]


@pytest.mark.parametrize("unknown", [0.0, -1.0, float("nan"), float("inf"), -float("inf")])
def test_fit_to_media_unknown_duration_has_no_upper_limit(unknown: float) -> None:
    result = SubtitleResult(Path("fixture"), [
        SubtitleSegment(7, -1, 30, "valid"),
        SubtitleSegment(8, 1, float("nan"), "invalid"),
    ], duration=20)
    result.fit_to_media(unknown)
    assert result.duration == 20
    assert result.segments == [SubtitleSegment(1, 0, 30, "valid")]
