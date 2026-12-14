# AutoSubGen 视频字幕生成器

把本地视频中的语音识别为字幕，直接烧录到画面底部。Web 界面适合逐个上传、调样式和预览；命令行适合批处理和导出 SRT/VTT。默认使用本地 Whisper，中文识别结果会转为简体；这不是将其他语言翻译成中文。

## 安装与启动

1. 准备 Python **3.11 或更高版本**，推荐使用虚拟环境。在项目根目录运行：
   ```sh
   python -m pip install -r requirements.txt
   ```
2. 安装 [FFmpeg](https://ffmpeg.org/download.html)，将 `ffmpeg`、`ffprobe` 加入 PATH。运行 `ffmpeg -version`、`ffprobe -version` 确认命令可用；`ffmpeg -filters` 中应有 **ass** 滤镜（libass）。烧录中文需要系统中有覆盖相应字形的字体。
3. 启动 Web 服务：
   ```sh
   python -m web.app
   ```
   打开 [本机页面](http://127.0.0.1:8000)，选择视频、模型与识别语言即可开始。页面使用原生 JavaScript，无需 Node 或前端构建。可调整字幕样式，或在配置独立翻译服务后选择目标语言，烧录「译文在上、原文在下」的双语字幕。浏览器不支持播放某些容器或编码时，可下载后本地播放。

**首次使用本地模型需要下载权重**，仓库不含权重。要提前准备默认的 `small` 模型，可在之后运行服务的同一用户、同一环境中执行：

```sh
python -c "import whisper; whisper.load_model('small', device='cpu')"
```

使用的是 `openai-whisper` 的原版检查点，而非 Hugging Face Transformers 权重。默认缓存为用户目录下的 `.cache/whisper`；设置 `XDG_CACHE_HOME` 时改为其下的 `whisper` 子目录。依赖已安装、对应模型缓存完整且未启用云服务时，本地识别可离线运行。预热其他模型时将命令中的模型名替换为实际使用的名称。

## 命令行

```sh
python main.py "lecture.01.mp4" --language zh --keep-subs
python main.py "./videos" --model small
python main.py "video.mp4" --device cuda
python main.py "video.mp4" --mode api
python main.py --help
```

- 默认 `--mode local --model small --device cpu`，语言自动检测。`--device cuda` 需要可用的 NVIDIA CUDA 环境及支持 CUDA 的 PyTorch。Web 识别始终使用本地模型，云端 ASR 是 CLI 的选项。
- 支持 MP4、AVI、MKV、MOV、WMV、FLV、WebM。目录只处理当前层的文件，不递归。提取首条音轨识别，字幕烧进首条非封面视频流；不会保留全部备选轨道。已知片长时，字幕裁到有效时间范围；未知片长不设结束上界。没有有效字幕则任务失败。
- 全部成功返回 **0**；输入错误或任一文件处理失败返回非零。批次不会因单个视频失败而放弃后续文件，结束时给出成功/失败计数。

### 成品在哪里？

默认输出根目录是项目下的 `output/`，可用 `AUTOSUBGEN_OUTPUT_DIR` 更换。以 `lecture.01.mp4` 为例：

| 入口 | 输出 |
|---|---|
| CLI | `videos/lecture.01_subtitled.mp4`；加 `--keep-subs` 后另有 `subtitles/lecture.01.srt` 和 `subtitles/lecture.01.vtt` |
| Web | `videos/<任务 ID>_subtitled.<原扩展名>`；在页面下载烧录后的视频 |

同一 CLI 批次若同时有 `clip.mp4` 与 `clip.mkv`，独立字幕分别写入 `subtitles/clip.mp4/`、`subtitles/clip.mkv/`，不会互相覆盖。**不同次 CLI 运行**不建立历史版本；成功后会替换同一输出路径的旧成品。要保留多个版本，请更换输出目录。

## 选择云服务（可选）

运行前设置环境变量即可，**本地识别不需要密钥或配置文件**。也可将 `config.example.py` 复制为本机专用的 `config.py`，按模板填写。环境变量优先；不要将密钥提交到仓库。

| 功能 | 配置 | 送往服务的内容 |
|---|---|---|
| CLI 云端识别（`--mode api` 或 `ASR_MODE=api`） | `OPENAI_API_KEY`；`OPENAI_BASE_URL` 默认 `https://api.openai.com/v1`。服务须支持 `whisper-1` 的音频转写及带分段时间戳的 `verbose_json` 响应。 | 提取后的音频 |
| Web 字幕翻译 | `TRANSLATE_API_KEY`；`TRANSLATE_BASE_URL` 默认 `https://api.deepseek.com/v1`，`TRANSLATE_MODEL` 默认 `deepseek-chat`。使用兼容的聊天接口，与识别配置独立。 | 待翻译的字幕文本 |

仅对信任的服务启用相应功能，第三方可能收费。CLI 云端识别以 **24,000,000 字节**为单次安全上传上限：WAV 超过时尝试转为 MP3，仍超限则停止，不会自动分片上传；请先分段或改用本地识别。

## Web 限制与任务生命周期

这是**本机、单进程**工具，默认仅监听 `127.0.0.1:8000`。没有账号认证、用户隔离或持久任务队列；拒绝跨站上传不等于鉴权，请勿直接对公网开放，也不要以多 worker 方式共享任务。

- `POST /api/upload` 接收一个 multipart 视频文件。默认单文件上限 **512 MiB**（`AUTOSUBGEN_MAX_UPLOAD_BYTES`，单位字节）；请求体只额外预留 64 KiB 表单开销，超限返回 **413**。
- 上传及处理共用 **2** 个并发名额（`AUTOSUBGEN_MAX_ACTIVE_TASKS`）；满员返回 **429**，不排无界队列。后台步骤可交错，本地模型推理在同一进程内串行；页面百分比表示阶段，不是剩余时间估算。
- `GET /api/tasks/{task_id}` 查询状态；`GET /api/download/{filename}` 仅允许下载当前进程登记为已完成的成品。默认只保留最近 **256** 条完成或失败记录（`AUTOSUBGEN_MAX_TASK_HISTORY`）。记录淘汰或进程重启后对应链接失效；磁盘成品不会因此删除，需自行归档或清理。

## 开发验证

除上述运行环境外，安装 Node.js（用于 JavaScript 语法检查）及开发依赖。从项目根目录执行：

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/check.py
```

若使用已安装的 Google Chrome，可跳过 Chromium 下载，先设置 `AUTOSUBGEN_BROWSER_CHANNEL=chrome`（PowerShell：`$env:AUTOSUBGEN_BROWSER_CHANNEL = "chrome"`）。门禁覆盖源码编译、静态检查、自动化测试及真实媒体处理，不需提供云服务密钥。优化依据、分阶段验收与外部依赖边界见[优化与验收记录](OPTIMIZATION_PLAN.md)。

如要进一步验证真实模型和浏览器下载链路，可使用一段有清晰语音的 H.264/AAC MP4（英语示例）：

```sh
python scripts/smoke_web.py "speech.mp4" --model tiny.en
```

该命令启动临时的本机服务，用真实浏览器上传、等待预览、下载并比对 SHA-256；退出后清理本次产物。首次使用指定模型可能下载权重。常规门禁不下载模型，也不调用付费 API。
