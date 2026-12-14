"""媒体工具调用与同文件系统上的原子发布。"""

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile


def run_media(cmd: list[str], action: str, *, cwd: Path | None = None,
              read_stdout: bool = False) -> str:
    """正常转码不收集输出；出错时只读取诊断末尾，避免缓冲长日志。"""
    with TemporaryFile() as diagnostics:
        try:
            result = subprocess.run(
                cmd, cwd=cwd, stdin=subprocess.DEVNULL, stderr=diagnostics,
                stdout=subprocess.PIPE if read_stdout else subprocess.DEVNULL,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"{action}失败：找不到 {cmd[0]}，请安装 FFmpeg 并加入 PATH") from exc
        except OSError as exc:
            raise RuntimeError(f"{action}失败：无法启动 {cmd[0]}: {exc}") from exc
        if result.returncode:
            end = diagnostics.tell()
            diagnostics.seek(max(0, end - 4096))
            reason = diagnostics.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"{action}失败（{cmd[0]} 退出码 {result.returncode}）：{reason}")
    return (result.stdout or b"").decode("utf-8", errors="replace")


@contextmanager
def staged_output(target: Path, *, allow_empty: bool = False) -> Iterator[Path]:
    """独立工作目录与目标在同一卷，生产者成功且生成产物后才替换目标。"""
    with TemporaryDirectory(prefix=".autosub-", dir=target.absolute().parent) as work:
        staged = Path(work) / f"result{target.suffix}"
        yield staged
        if not staged.is_file() or (not allow_empty and not staged.stat().st_size):
            raise RuntimeError("未生成有效的输出文件")
        os.replace(staged, target)


# 使用固定映射，使探针、识别输入及字幕视频始终选择同一组媒体轨道。
VIDEO_MAP = "0:V:0"
AUDIO_MAP = "0:a:0"
FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-nostats", "-y"]
VIDEO_INPUT = ["-protocol_whitelist", "file", "-format_whitelist",
               "mov,mp4,m4a,3gp,3g2,mj2,avi,matroska,webm,asf,flv"]
