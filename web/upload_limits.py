"""上传路由的入口边界：在解析 multipart 前取得处理名额并限制请求体。"""

import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException
from starlette.types import Message

from settings import Config


class UploadRuntime:
    def __init__(self, capacity: int) -> None:
        self.slots = threading.BoundedSemaphore(capacity)
        self.pool = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="subtitle")


class UploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[object, object, Response]]:
        handle = super().get_route_handler()

        async def limited(request: Request) -> Response:
            origin = request.headers.get("origin")
            if (request.headers.get("sec-fetch-site") == "cross-site" or
                    (origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}")):
                raise HTTPException(403, "不接受跨站上传")
            if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
                raise HTTPException(415, "请使用 multipart/form-data 上传")

            # 文件限额之外只为边界、文件名及少量样式/语言字段预留空间。
            max_body = Config.MAX_UPLOAD_BYTES + 64 * 1024
            length = request.headers.get("content-length")
            if length is not None:
                if not length.isascii() or not length.isdigit() or len(length) > 20:
                    raise HTTPException(400, "无效的请求长度")
                if int(length) > max_body:
                    raise HTTPException(413, "上传内容超过大小限制")

            runtime: UploadRuntime = request.app.state.uploads
            if not runtime.slots.acquire(blocking=False):
                raise HTTPException(429, "服务正忙，请稍后重试", headers={"Retry-After": "2"})
            received = 0

            async def receive() -> Message:
                nonlocal received
                message = await request.receive()
                if message["type"] == "http.disconnect":
                    raise MultiPartException("上传已中断")
                received += len(message.get("body", b""))
                if received > max_body:
                    # 走解析器的异常清理分支，关闭已打开的临时表单文件。
                    raise MultiPartException("上传内容超过大小限制")
                return message

            # 保留 FastAPI 的 File/Form 校验和 OpenAPI 描述；复用限额内已解析的表单。
            bounded = Request(request.scope, receive=receive)
            request.state.submitted = False
            try:
                try:
                    form = await bounded.form(max_files=1, max_fields=4, max_part_size=8192)
                except ValueError as exc:
                    raise HTTPException(400, "无法解析 multipart 表单") from exc
                try:
                    return await handle(bounded)
                finally:
                    await form.close()
            except StarletteHTTPException as exc:
                if received > max_body:
                    raise HTTPException(413, "上传内容超过大小限制") from exc
                raise
            finally:
                if not request.state.submitted:
                    runtime.slots.release()

        return limited
