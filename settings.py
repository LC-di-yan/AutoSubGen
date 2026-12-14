"""运行配置：环境变量优先，本机未跟踪的 config.py 可选。"""

import importlib.util
import os
from pathlib import Path
from types import ModuleType


def _load_local() -> ModuleType | None:
    path = Path(__file__).with_name("config.py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("_autosubgen_local_config", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法读取本地 config.py 配置")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_local = _load_local()


def _setting(env: str, name: str, default: str | Path) -> str:
    """兼容旧 Config 属性以及模板中的模块级变量。"""
    if env in os.environ:
        return os.environ[env]
    local_class = getattr(_local, "Config", None)
    value = getattr(local_class, name, getattr(_local, env, default))
    return str(value) if value is not None else str(default)


def _choice(env: str, name: str, default: str, choices: tuple[str, ...]) -> str:
    value = _setting(env, name, default)
    if value not in choices:
        raise ValueError(f"{env} 仅支持 {' / '.join(choices)}")
    return value


def _positive_integer(env: str, default: int) -> int:
    try:
        value = int(_setting(env, env, str(default)))
    except ValueError as exc:
        raise ValueError(f"{env} 必须为正整数") from exc
    if value < 1:
        raise ValueError(f"{env} 必须为正整数")
    return value


class Config:
    MODE = _choice("ASR_MODE", "MODE", "local", ("local", "api"))
    WHISPER_MODEL_SIZE = _setting("WHISPER_MODEL_SIZE", "WHISPER_MODEL_SIZE", "small")
    DEVICE = _choice("WHISPER_DEVICE", "DEVICE", "cpu", ("cpu", "cuda"))
    DEFAULT_LANGUAGE = _setting("ASR_LANGUAGE", "DEFAULT_LANGUAGE", "") or None

    API_KEY = _setting("OPENAI_API_KEY", "API_KEY", "")
    API_BASE_URL = _setting("OPENAI_BASE_URL", "API_BASE_URL", "https://api.openai.com/v1")
    TRANSLATE_API_KEY = _setting("TRANSLATE_API_KEY", "TRANSLATE_API_KEY", "")
    TRANSLATE_BASE_URL = _setting("TRANSLATE_BASE_URL", "TRANSLATE_BASE_URL", "https://api.deepseek.com/v1")
    TRANSLATE_MODEL = _setting("TRANSLATE_MODEL", "TRANSLATE_MODEL", "deepseek-chat")

    OUTPUT_DIR = Path(_setting("AUTOSUBGEN_OUTPUT_DIR", "OUTPUT_DIR", Path(__file__).parent / "output")).resolve()
    AUDIO_DIR = Path(_setting("AUTOSUBGEN_AUDIO_DIR", "AUDIO_DIR", OUTPUT_DIR / "audio")).resolve()
    OUTPUT_VIDEO_DIR = Path(_setting("AUTOSUBGEN_VIDEO_DIR", "OUTPUT_VIDEO_DIR", OUTPUT_DIR / "videos")).resolve()
    SUBTITLE_DIR = Path(_setting("AUTOSUBGEN_SUBTITLE_DIR", "SUBTITLE_DIR", OUTPUT_DIR / "subtitles")).resolve()
    UPLOAD_DIR = Path(_setting("AUTOSUBGEN_UPLOAD_DIR", "UPLOAD_DIR", OUTPUT_DIR / "uploads")).resolve()
    MAX_UPLOAD_BYTES = _positive_integer("AUTOSUBGEN_MAX_UPLOAD_BYTES", 512 * 1024 * 1024)
    MAX_ACTIVE_TASKS = _positive_integer("AUTOSUBGEN_MAX_ACTIVE_TASKS", 2)
    MAX_TASK_HISTORY = _positive_integer("AUTOSUBGEN_MAX_TASK_HISTORY", 256)
    SAMPLE_RATE = 16000
    SUPPORTED_VIDEO_FORMATS = frozenset({".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"})

    @classmethod
    def ensure_dirs(cls) -> None:
        for directory in (cls.AUDIO_DIR, cls.OUTPUT_VIDEO_DIR, cls.SUBTITLE_DIR, cls.UPLOAD_DIR):
            directory.mkdir(parents=True, exist_ok=True)
