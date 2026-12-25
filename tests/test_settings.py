"""通过独立解释器验证初次运行和可选私有配置，不读取开发机的配置。"""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


def read_config(tmp_path: Path, local: str = "", **values: str) -> list[str]:
    shutil.copy(Path(__file__).resolve().parents[1] / "settings.py", tmp_path)
    if local:
        (tmp_path / "config.py").write_text(local, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("ASR_", "OPENAI_", "WHISPER_", "TRANSLATE_", "AUTOSUBGEN_", "PYTHONPATH")
    )}
    r = subprocess.run(
        [sys.executable, "-c", "from settings import Config as C; "
         "print(C.MODE, C.API_BASE_URL, C.TRANSLATE_BASE_URL, sep='\\n'); "
         "assert not C.OUTPUT_DIR.exists(); C.ensure_dirs(); assert C.SUBTITLE_DIR.is_dir()"],
        cwd=tmp_path, env={**env, **values}, check=True, capture_output=True, text=True,
    )
    return r.stdout.splitlines()


def test_fresh_checkout_works_without_credentials(tmp_path):
    assert read_config(tmp_path) == ["local", "https://api.openai.com/v1", "https://api.deepseek.com/v1"]


def test_legacy_class_and_module_constants_with_env_precedence(tmp_path):
    local = ("class Config:\n    MODE = 'api'\n    API_BASE_URL = 'https://legacy.invalid'\n"
             "TRANSLATE_BASE_URL = 'https://translator.invalid'\n")
    assert read_config(tmp_path, local, OPENAI_BASE_URL="https://asr.invalid") == [
        "api", "https://asr.invalid", "https://translator.invalid",
    ]


def read_invalid(tmp_path: Path, **values: str) -> subprocess.CompletedProcess:
    shutil.copy(Path(__file__).resolve().parents[1] / "settings.py", tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("ASR_", "OPENAI_", "WHISPER_", "TRANSLATE_", "AUTOSUBGEN_", "PYTHONPATH")
    )}
    return subprocess.run(
        [sys.executable, "-c", "from settings import Config as C; print(C.MODE)"],
        cwd=tmp_path, env={**env, **values}, check=False, capture_output=True, text=True,
    )


@pytest.mark.parametrize(("env_var", "value", "hint"), [
    ("ASR_MODE", "wat", "仅支持"),
    ("AUTOSUBGEN_MAX_ACTIVE_TASKS", "0", "正整数"),
    ("AUTOSUBGEN_MAX_UPLOAD_BYTES", "many", "正整数"),
])
def test_invalid_env_values_rejected_before_startup(tmp_path, env_var, value, hint):
    result = read_invalid(tmp_path, **{env_var: value})
    assert result.returncode != 0
    assert hint in result.stderr
