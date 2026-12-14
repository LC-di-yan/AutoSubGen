"""从仓库根或其他目录运行完整工程门禁。"""

import os
from pathlib import Path
from shutil import which
import subprocess
import sys


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    python = sys.executable
    missing = [name for name in ("node", "ffmpeg", "ffprobe") if which(name) is None]
    if missing:
        print("缺少门禁所需命令：" + "、".join(missing) + "。请按 README 安装并加入 PATH。", file=sys.stderr)
        return 2
    checks = [
        [python, "-m", "compileall", "-q", "main.py", "settings.py", "config.example.py",
         "core", "utils", "web", "scripts", "tests"],
        ["node", "--check", "web/static/js/app.js"],
        [python, "-m", "mypy"],
        [python, "-m", "ruff", "check", "."],
        [python, "-m", "pytest", "-q"],
    ]
    for command in checks:
        print("+", *command, flush=True)
        result = subprocess.run(command, cwd=root, env={**os.environ, "PYTHONUTF8": "1"})
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
