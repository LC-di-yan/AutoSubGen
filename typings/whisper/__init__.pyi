"""The subset of openai-whisper used by AutoSubGen."""

from typing import TypedDict

class _Segment(TypedDict):
    id: int
    start: float
    end: float
    text: str

class _Transcription(TypedDict):
    text: str
    segments: list[_Segment]
    language: str

class Whisper:
    def transcribe(
        self, audio: str, *, verbose: bool | None = ..., language: str | None = ...
    ) -> _Transcription: ...

def available_models() -> list[str]: ...
def load_model(name: str, device: str | None = ...) -> Whisper: ...
