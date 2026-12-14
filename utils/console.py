"""命令行和 Web 进程的终端输出兼容。"""

import io
import sys


def configure_console() -> None:
    """保留重定向编码；旧代码页无法表示的字符不应中断任务。"""
    stream = sys.stdout
    if isinstance(stream, io.TextIOWrapper) and stream.errors == "strict":
        stream.reconfigure(errors="backslashreplace")
