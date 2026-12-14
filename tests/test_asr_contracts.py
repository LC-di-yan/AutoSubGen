"""离线验证语音和翻译接口契约，不访问模型仓库或云端服务。"""

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from openai import OpenAI

from core.api_recognizer import ApiRecognizer
from core.translator import Translator


@pytest.mark.parametrize("language,prompt", [(None, None), ("zh", "专有名词")])
def test_api_recognizer_verbose_response(
    tmp_path: Path, language: str | None, prompt: str | None,
) -> None:
    audio = tmp_path / "fixture.wav"
    audio.write_bytes(b"fixture audio")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        body = request.read()
        assert b"whisper-1" in body and b"verbose_json" in body
        assert b"fixture audio" in body
        for field, value in (("language", language), ("prompt", prompt)):
            assert (f'name="{field}"'.encode() in body) == bool(value)
            if value:
                assert value.encode() in body
        return httpx.Response(200, json={
            "text": "hello", "language": "en", "duration": 1.5,
            "segments": [{
                "id": 0, "seek": 0, "start": 0.5, "end": 1.5, "text": " hello ",
                "tokens": [], "temperature": 0, "avg_logprob": 0,
                "compression_ratio": 1.0, "no_speech_prob": 0.0,
            }],
        })

    with OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1",
                http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
        with patch("core.api_recognizer.OpenAI", return_value=client):
            recognizer = ApiRecognizer(api_key="fixture")
        result = recognizer.transcribe(audio, language=language, prompt=prompt)
    assert result.language == (language or "en")
    assert [(s.index, s.start_time, s.end_time, s.text) for s in result.segments] == [
        (1, 0.5, 1.5, "hello"),
    ]


def test_api_recognizer_accepts_absent_optional_segments(tmp_path: Path) -> None:
    audio = tmp_path / "silence.wav"
    audio.write_bytes(b"silence")
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"text": "", "duration": 1.0, "language": "en"})
    )
    with OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1",
                http_client=httpx.Client(transport=transport)) as client:
        with patch("core.api_recognizer.OpenAI", return_value=client):
            recognizer = ApiRecognizer(api_key="fixture")
        assert recognizer.transcribe(audio).segments == []


@pytest.mark.parametrize("null_choice", [False, True])
def test_translator_rejects_missing_content(null_choice: bool) -> None:
    with patch("core.translator.OpenAI") as factory:
        from unittest.mock import Mock

        completion = factory.return_value.chat.completions.create.return_value
        completion.choices = [Mock(message=Mock(content=None))] if null_choice else []
        translator = Translator(api_key="fixture")
        with pytest.raises(RuntimeError, match="未返回译文"):
            translator.translate(["hello"], "zh")


def test_local_model_result_contract(tmp_path: Path) -> None:
    from core.speech_recognizer import SpeechRecognizer

    audio = tmp_path / "local.wav"
    audio.touch()
    with patch.object(SpeechRecognizer, "_load_model") as load:
        load.return_value.transcribe.return_value = {
            "language": "en", "text": "hello",
            "segments": [{"id": 0, "start": 0, "end": 1.5, "text": " hello "}],
        }
        result = SpeechRecognizer().transcribe(audio, verbose=True)
        load.return_value.transcribe.assert_called_once_with(str(audio), verbose=True, language=None)
    assert result.language == "en"
    assert result.full_text == "hello"
    assert result.duration == 1.5
