"""Web 服务 - FastAPI 后端"""

import json
import logging
import sys
import time
import uuid
import threading
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Optional
from dataclasses import asdict, dataclass
from tempfile import TemporaryDirectory

# 直接运行 python web/app.py 时，项目根目录尚未进入模块搜索路径。
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import APIRouter, FastAPI, UploadFile, File, Form, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse
import uvicorn

from settings import Config
from utils.console import configure_console
from core.audio_extractor import AudioExtractor
from core.video_processor import VideoInfo
from core.subtitle_burner import SubtitleBurner
from core.subtitle_style import SubtitleStyle
from web.upload_limits import UploadRoute, UploadRuntime

# ── 数据模型 ──────────────────────────────────────────────────────────────

@dataclass
class TaskRecord:
    """后台任务记录"""
    task_id: str
    status: str = "pending"       # pending / processing / completed / failed
    progress: float = 0.0
    step: str = "等待处理"
    input_filename: str = ""
    output_filename: Optional[str] = None
    error: Optional[str] = None
    created_at: float = 0.0
    video_duration: float = 0.0
    video_resolution: str = ""
    language: str = ""
    subtitle_count: int = 0
    model_used: str = ""
    translate_to: str = ""            # 翻译目标语言
    translate_lang: str = ""          # 翻译语言显示名
    style: Optional[dict] = None      # 字幕样式配置

# ── 全局状态 ──────────────────────────────────────────────────────────────

_tasks: dict[str, TaskRecord] = {}
_tasks_lock = threading.Lock()

# 这里不能导入 whisper：合法性检查发生在模型加载前。
WHISPER_MODELS = frozenset(
    "tiny tiny.en base base.en small small.en medium medium.en large large-v1 "
    "large-v2 large-v3 large-v3-turbo turbo".split()
)
WHISPER_LANGUAGES = frozenset(
    "en zh de es ru ko fr ja pt tr pl ca nl ar sv it id hi fi vi he uk el ms cs ro da "
    "hu ta no th ur hr bg lt la mi ml cy sk te fa lv bn sr az sl kn et mk br eu is hy "
    "ne mn bs kk sq sw gl mr pa si km sn yo so af oc ka be tg sd gu am yi lo uz fo ht "
    "ps tk nn mt sa lb my bo tl mg as tt haw ln ha ba jw su yue".split()
)
VIDEO_TYPES = {
    ".mp4": "video/mp4", ".avi": "video/x-msvideo", ".mkv": "video/x-matroska",
    ".mov": "video/quicktime", ".wmv": "video/x-ms-wmv", ".flv": "video/x-flv",
    ".webm": "video/webm",
}
CHUNK_SIZE = 1024 * 1024
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """初始化运行目录和有界工作池，正常停机时等待已接受任务完成。"""
    configure_console()
    Config.ensure_dirs()
    runtime = UploadRuntime(Config.MAX_ACTIVE_TASKS)
    app.state.uploads = runtime
    try:
        yield
    finally:
        await run_in_threadpool(runtime.pool.shutdown, wait=True)


app = FastAPI(title="VideoSubtitle", version="1.0.0", lifespan=lifespan)
uploads = APIRouter(route_class=UploadRoute)


# ── 后台处理 ──────────────────────────────────────────────────────────────

def update_task(task_id: str, **kwargs):
    """线程安全地更新任务状态"""
    with _tasks_lock:
        task = _tasks[task_id]
        for k, v in kwargs.items():
            setattr(task, k, v)
        if kwargs.get("status") in ("completed", "failed"):
            # 按完成顺序淘汰，仅移除内存索引，不删除用户的成品。
            _tasks[task_id] = _tasks.pop(task_id)
            finished = [key for key, rec in _tasks.items() if rec.status in ("completed", "failed")]
            for key in finished[:-Config.MAX_TASK_HISTORY]:
                del _tasks[key]


def run_pipeline(task_id: str, video_path: Path, language: Optional[str],
                 model_size: str, translate_to: str = "",
                 style_dict: Optional[dict] = None) -> str:
    """后台运行处理流水线"""
    # 0. 解析样式配置
    style = SubtitleStyle.from_dict(style_dict) if style_dict else SubtitleStyle()

    # 1. 读取视频信息
    update_task(task_id, status="processing", progress=5, step="读取视频信息")
    info = VideoInfo(video_path)
    update_task(task_id,
                video_duration=info.duration,
                video_resolution=f"{info.width}x{info.height}",
                progress=10)

    # 2. 提取音频
    update_task(task_id, step="提取音频中...", progress=15)
    audio_path = video_path.with_suffix(".wav")
    AudioExtractor.extract(video_path, audio_path)

    # 3. 语音识别
    from core.speech_recognizer import SpeechRecognizer
    update_task(task_id, step="语音识别中...", progress=25)
    recognizer = SpeechRecognizer(model_size=model_size, device=Config.DEVICE)
    result = recognizer.transcribe(audio_path, language=language)
    result.video_path = video_path
    result.fit_to_media(info.duration)

    # 清理临时音频
    if audio_path.exists():
        audio_path.unlink()

    if not result.segments:
        raise RuntimeError("未识别到有效字幕")

    # 繁体转简体
    result.to_simplified_chinese()

    # 3.5 翻译字幕（可选）
    if translate_to:
        update_task(task_id, step=f"翻译字幕中... ({translate_to})", progress=65)
        lang_name = result.translate(
            target_lang=translate_to,
            source_lang=result.language,
            api_key=Config.TRANSLATE_API_KEY,
            base_url=Config.TRANSLATE_BASE_URL,
            model=Config.TRANSLATE_MODEL,
        )
        update_task(task_id, translate_lang=lang_name)
        print(f"  🌍 字幕已翻译为: {lang_name}")

    update_task(task_id,
                progress=80,
                step="正在烧录字幕...",
                language=result.language,
                subtitle_count=len(result.segments),
                model_used=f"whisper-{model_size}")

    # 5. 烧录字幕
    output_filename = f"{task_id}_subtitled{video_path.suffix}"
    output_path = Config.OUTPUT_VIDEO_DIR / output_filename
    SubtitleBurner.burn(video_path, result.segments, output_path,
                        video_width=info.width, video_height=info.height,
                        style=style)

    return output_filename


def _run_job(runtime: UploadRuntime, work: TemporaryDirectory, task_id: str,
             path: Path, language: Optional[str], model: str,
             translate_to: str, style: Optional[dict]) -> None:
    try:
        with work:
            output = run_pipeline(task_id, path, language, model, translate_to, style)
        update_task(task_id, status="completed", progress=100, step="处理完成", output_filename=output)
    except Exception as exc:
        # 第三方错误可能含请求内容或凭据，不直接写日志或返回给浏览器。
        with _tasks_lock:
            step = _tasks[task_id].step.rstrip(".").removesuffix("中")
        logger.error("任务 %s 在 %s 阶段失败：%s", task_id, step, type(exc).__name__)
        update_task(task_id, status="failed", progress=0, error=f"{step}失败，请检查输入及服务配置")
    finally:
        runtime.slots.release()


# ── API 路由 ──────────────────────────────────────────────────────────────

@app.get("/api/tasks/{task_id}")
def get_task_status(task_id: str):
    """获取任务状态"""
    with _tasks_lock:
        task = _tasks.get(task_id)
        if not task:
            raise HTTPException(404, "任务不存在")
        snapshot = asdict(task)
    snapshot.pop("input_filename")
    return snapshot


@uploads.post("/api/upload")
def upload_video(
    request: Request,
    file: UploadFile = File(...),
    language: Optional[str] = Form(None),
    model: str = Form("small"),
    translate_to: Optional[str] = Form(None),
    style: Optional[str] = Form(None),
):
    """在 FastAPI 的线程池中分块保存上传，不阻塞事件循环。"""
    filename = file.filename
    if not filename:
        raise HTTPException(400, "未提供文件名")
    ext = Path(filename).suffix.lower()
    if ext not in Config.SUPPORTED_VIDEO_FORMATS:
        raise HTTPException(400, "不支持的视频格式")
    if model not in WHISPER_MODELS:
        raise HTTPException(400, "不支持的识别模型")
    if language and language not in WHISPER_LANGUAGES:
        raise HTTPException(400, "不支持的识别语言")
    if translate_to:
        from core.translator import LANG_NAMES
        if translate_to not in LANG_NAMES:
            raise HTTPException(400, "不支持的翻译语言")
        if not Config.TRANSLATE_API_KEY:
            raise HTTPException(400, "未配置翻译服务")

    style_dict = None
    if style is not None:
        try:
            style_dict = json.loads(style)
            SubtitleStyle.from_dict(style_dict)
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, "字幕样式无效") from exc

    if file.size is not None and file.size > Config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "视频超过大小限制")
    task_id = uuid.uuid4().hex
    runtime: UploadRuntime = request.app.state.uploads
    try:
        work = TemporaryDirectory(dir=Config.UPLOAD_DIR, prefix=f"{task_id}-")
    except OSError as exc:
        raise HTTPException(503, "暂时无法创建上传目录") from exc
    try:
        upload_path = Path(work.name) / f"source{ext}"
        total = 0
        with upload_path.open("xb") as out:
            while chunk := file.file.read(CHUNK_SIZE):
                total += len(chunk)
                if total > Config.MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "视频超过大小限制")
                out.write(chunk)
        if total == 0:
            raise HTTPException(400, "视频文件为空")
        record = TaskRecord(task_id, created_at=time.time(), input_filename=filename,
                            style=style_dict, translate_to=translate_to or "")
        with _tasks_lock:
            _tasks[task_id] = record
        runtime.pool.submit(_run_job, runtime, work, task_id, upload_path, language,
                            model, translate_to or "", style_dict)
        request.state.submitted = True
    except Exception as exc:
        with _tasks_lock:
            _tasks.pop(task_id, None)
        work.cleanup()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(503, "暂时无法保存或启动任务") from exc
    return {"task_id": task_id, "filename": filename}


app.include_router(uploads)


@app.get("/api/download/{filename}")
def download_video(filename: str):
    """仅发布本进程登记的已完成任务成品。"""
    task_id = filename.partition("_")[0]
    with _tasks_lock:
        task = _tasks.get(task_id)
        if not task or task.status != "completed" or task.output_filename != filename:
            raise HTTPException(404, "文件不存在")
    root = Config.OUTPUT_VIDEO_DIR.resolve()
    path = root / filename
    if path.is_symlink() or path.resolve().parent != root or not path.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, media_type=VIDEO_TYPES[path.suffix.lower()], filename=filename)


# ── 页面路由 ──────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index():
    html_path = Path(__file__).parent / "templates" / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/app.js", response_class=HTMLResponse)
def app_js():
    js_path = Path(__file__).parent / "static" / "js" / "app.js"
    return HTMLResponse(js_path.read_text(encoding="utf-8"), media_type="application/javascript")


@app.get("/style.css", response_class=HTMLResponse)
def style_css():
    css_path = Path(__file__).parent / "static" / "css" / "style.css"
    return HTMLResponse(css_path.read_text(encoding="utf-8"), media_type="text/css")


# ── 启动 ──────────────────────────────────────────────────────────────────

def main() -> None:
    configure_console()
    print("\n  🌐 VideoSubtitle Web Service")
    print(f"  {'='*40}")
    print("  地址: http://localhost:8000")
    print(f"  上传目录: {Config.UPLOAD_DIR}")
    print(f"  输出目录: {Config.OUTPUT_VIDEO_DIR}")
    print(f"  {'='*40}\n")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
