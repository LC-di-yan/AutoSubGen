# AutoSubGen 端到端优化计划与验收账本

## 起点（2026-12-12）
- Windows，Python 3.12.8、Node 24.14.1；`main` 跟踪 `origin/main`，起点 `b01d327`，22 个跟踪文件，初始状态干净。项目是从源码运行的 Python CLI / FastAPI 单机服务，原生 JS 页面；核心是 FFprobe → FFmpeg → Whisper 或云端 ASR → 可选翻译 → libass 烧录。
- 构建基线：无打包或前端构建脚本；`python -m compileall -q main.py core utils web config.example.py`、`node --check web/static/js/app.js` 均退出 0。两项只检查语法。CLI `python main.py --help`、Web `python -m web.app` 均退出 1（缺少 config 模块）。
- 原无类型、Lint 或测试配置。`python -m mypy --explicit-package-bases main.py core utils web`：15 个源文件中 8 个文件共 13 错；`python -m ruff check --no-cache . --statistics`：21 项（11 个未用 import、10 个无插值 f-string）；`python -m pytest -q`：0 项、退出 5。全量使用已安装依赖，未将外部包的内部实现当作项目代码。初始 PATH 没有 ffmpeg / ffprobe，未发现默认模型缓存。
- 当前无证据支持 ASR 算法提速百分比；验收使用可复测的上限、产物、调用次数和退出码，而不是估算性能。

## 精确审计与决策（现状位置 → 根因 → 方案 → 验收）
|等级 / 维度|位置与根因|改动方案与验收标准|
|---|---|---|
|P0 启动/架构|`main.py:main`、`web/app.py` 及 `utils/file_utils.py` 依赖被忽略的 `config.Config`，`config.example.py` 却只给出四个常量|提供可跟踪的默认配置入口，保留私有 config.py 可选覆盖与环境变量，区分 ASR 与翻译配置；无私密文件即可启动，提供隔离测试。|
|P0 正确性/数据安全|`core/api_recognizer.py:ApiRecognizer._ensure_file_size` 写同名 MP3；`core/subtitle_burner.py:SubtitleBurner.burn` 写同名 ASS、直写成品；`main.py:process_video` 使用可预测 WAV；`web/app.py:run_pipeline` 仅识别成功才清 WAV|任务私有临时空间；压缩复核大小；视频仅成功后原子替换。失败/并行不动已有文件、无半成品。|
|P0 状态一致性|`main.py:process_video/main` 捕获错误后正常返回，调用方恒计成功；`utils/file_utils.py:find_video_files` 把后缀匹配的目录也加入批次|异常走批次统一出口，继续其他文件，有失败返回非零；以真实 CLI / 混合批次回归验收。|
|P0 Web 边界|`web/app.py:upload_video/download_video/main` 将无界上传读入内存、无限新建线程、直接拼接下载路径、默认监听所有网卡；`web/static/js/app.js:showResult` 将动态字段插入 HTML|限请求体/文件大小、分块写、有界准入、清理回滚、输入验证、只下载登记完成的普通文件并匹配 MIME；默认仅本机；结果仅作为文本；HTTP 和 DOM 测试验收。不将此单机工具改造成公网多租户服务。|
|P1 媒体正确性|`SubtitleBurner._write_ass` 用像素计算但不写 PlayRes；`core/models.py:_seconds_to_* / _generate_ass` 浮点截断、多行破坏事件；`SubtitleGenerator.save` 传多点基名给 with_suffix|统一时间量化和 ASS 文本处理、写实际画布、避免多点命名冲突。分秒进位/多行、分辨率、多点名称及真实 libass 渲染测试。|
|P1 媒体健壮性|`core/video_processor.py:VideoInfo._load` 取最后一条流，元数据解析脆弱；`AudioExtractor.extract/get_audio_duration` 忽略部分探针异常；FFmpeg 正常进度也进捕获缓冲|匹配主媒体流并正确处理旋转、未知时长/帧率和工具故障；安静子进程、可诊断失败，测试多轨/无效文件。|
|P1 模型与翻译|`core/speech_recognizer.py:SpeechRecognizer._load_model/transcribe` 并发共享模型无同步；`core/translator.py:Translator.translate/_parse_response` 单次请求、忽略编号、补空截断；`SubtitleResult.translate` 用同一凭据体系|受控缓存和推理，避免重复下载/加载；分批且校验编号完整唯一，全部成功再写回；翻译使用独立配置。假后端测峰值并发、乱序、缺失与失败不写回。|
|P1 交互|`web/static/js/app.js:handleFile/pollStatus/resetResult` 仅凭 MIME 判片，轮询重叠，重选后旧响应可覆盖新任务|按支持的扩展名检查，单飞轮询、明确忙态/重试生命周期、展示服务端错误；用前端行为测试验收。|
|P2 工程与文档|`requirements.txt` 无开发门禁，`README.md` 与 API 默认端点、模型缓存及启动配置不一致|建立源码构建、类型、Lint、Python/JS 测试的一条命令；补充分支契约与运行边界，实跑 CLI、Web 和真实媒体。|

## 顺序路线与门禁
同一阶段可按模块并行，阶段间严格串行。每阶段结束先跑源码编译/JS 语法、mypy、Ruff、全部测试，再勾选与记录命令结果。保持既有 CLI 选项、公共路由、正常响应字段；不覆盖本机配置、不调用付费服务、不清理用户数据、不提交或推送。

- [x] Phase 1 — 恢复公共配置、CLI 失败契约，补工程门禁与基线类型/静态修复。验收：双入口加载，失败退出码、默认/覆盖配置与批处理测试；全套门禁首次全绿。
- [x] Phase 2 — 数据完整性与服务边界：媒体临时文件/原子产物、时间与字幕、模型并发/翻译、上传/任务/下载。验收：临时目录与异常、有效/拒绝请求、资源上限、字幕/模型不变量、全套门禁。
- [x] Phase 3 — 前端生命周期和文档，关键链路与全局终验。验收：JS 行为、全量门禁、真实 FFmpeg 合成素材→字幕视频、CLI 与 HTTP 冒烟，核对 diff 与工作区；真实 ASR 优先用可信缓存/校验权重，无外部服务条件时说明替代证据。

## 验证账本
基线如上。所有阶段证据在通过相应门禁后追加。

### Phase 1 验收
- 文件：`settings.py`、`config.example.py`、`main.py`、`utils/file_utils.py`、`web/app.py`、`core/{audio_extractor,api_recognizer,speech_recognizer,models,translator}.py`，其余原有 Ruff 告警作机械修正；`typings/{opencc,whisper}/__init__.pyi` 描述第三方实际使用接口，不忽略导入错误。`pyproject.toml`、`requirements-dev.txt`、`scripts/check.py`、`.gitignore` 以及 `tests/test_{cli,settings,asr_contracts,web_startup}.py` 建立门禁。
- 实跑 `python scripts/check.py`：Python 编译、Node 语法通过；mypy **16 个文件 0 错**，Ruff 全绿，pytest **17 passed**（20.55s）。单独 `python main.py --help` 正常显示用法，导入 Web 得到 VideoSubtitle、10 路由。正确计数覆盖全成/混合/全败和 CLI 子进程非零退出。
- 决策：保留私有配置文件而不要求复制模板；环境变量优先。源码交付项目用字节码编译作为构建门，不凭空增加 wheel 或 JS 打包流程。CLI 的私有 WAV 生命周期与错误传播必须一起修，故提前于第二阶段完成该部分。

### 实施中补充的证据
- Phase 2 真实 FFmpeg 红灯回归：合成有效视频，文件名含逗号、单引号和中文，原 `SubtitleBurner.burn` 报 “No such filter”，集成用例失败。修复后同一测试还将检查画面下半部真实亮像素，而非只检查产物存在。媒体输入仅需本地视频，限制解复用格式与协议，避免将其他资源当成视频解析。
- Phase 3 增补 Windows 输出边界：在本机以 `PYTHONIOENCODING=gbk:strict` 运行不存在输入路径的 CLI，本应得到可读错误，实际 `main.py:main` 打印装饰符时抛 UnicodeEncodeError。将只调整入口处理不可编码字符的策略，不强制改变输出编码，并加入子进程回归。

### Phase 2 验收
- 媒体：`core/{media_io,subtitle_format,audio_extractor,video_processor,subtitle_burner,subtitle_generator,models}.py` 和 `main.py`。固定安全滤镜文件名、私有工作目录、同卷原子发布；取首个非封面视频/首个音轨，按显示旋转计算画布，限制本地媒体协议及容器。多点基名保留，批次中同基名不同容器的独立字幕分目录。字幕时间按格式一次量化。
- 识别：`core/{api_recognizer,speech_recognizer,translator,models}.py`。API 上传前限 24,000,000 字节并复核压缩产物；单进程单个缓存模型、加载/推理互斥；翻译每批最多 32 行/4,000 UTF-8 字节，完整校验后按编号写回。语音/翻译凭据互不借用。
- 服务：`web/{app,upload_limits}.py`、`core/subtitle_style.py`、`requirements.txt`。默认 2 个在途名额，接收请求体前准入，文件上限 512 MiB，multipart 总量另留 64 KiB；落盘每块最多 1 MiB，解析器可使用磁盘 spool。默认保留 256 个终态索引，不删除用户成品。上传跨站拒绝、既有下载路由校验归属、监听回环；worker 对客户端不暴露异常正文。
- 回归：新增 `tests/test_{media,ffmpeg_integration,recognition_pipeline,web_upload}.py`，扩充 CLI/Web 测试。原特殊文件名烧录红灯已转绿，真实帧亮像素断言通过；实际 CLI 经本机 HTTP ASR 测试服务、繁简转换和真实 FFmpeg 生成 MP4/SRT/VTT。断流、超限、失败回滚、翻译响应错序、模型并发和原文件保全均有自动化断言。
- 真实 CPU Whisper 冒烟还发现 8.2 秒视频产生到 10 秒的字幕；增加 `SubtitleResult.fit_to_media` 并在 CLI/Web 统一限界。以校验过 SHA-256 的官方 `tiny.en`、合成语音（非用户素材）实际跑 CPU/CUDA；CUDA 复测字幕为 **00:00:00,000 → 00:00:08,200**，识别出合成句子，输出 H.264 + AAC。
- 工程：去掉未直接使用的 ffmpeg-python/tqdm 声明（FFmpeg 是外部程序，Whisper 自带所需传递依赖），更新 multipart/框架下限；`python -m pip install --dry-run -r requirements-dev.txt` 可解析。阶段处理中 mypy 指出上传协程签名错误；已修正 override，并将 scripts 与 tests 一并纳入。最终 `python scripts/check.py`：编译与 JS 语法通过、**28** 个 Python 文件类型零错、Ruff 全绿、**83 passed**（33.75s）。

### Phase 3 验收
- 文件：`web/static/js/app.js`、`web/templates/index.html`、`web/static/css/style.css`、`tests/test_frontend.py`；`utils/console.py`、`main.py`、`web/app.py`、`tests/test_cli.py`；`README.md`、`requirements-dev.txt`、`scripts/{check,smoke_web}.py` 等工程与验收文件。
- 保留页面 ID，上传/轮询时禁选新片；查询暂停保留原任务、不自动重传，处理完成可重置。串行查询带超时与身份检查，动态字段使用纯文本。移除联网字体，上传与样式面板可用键盘操作。Windows 重定向保留流编码，不可编码字符不再中断任务。
- 实跑 `python scripts/check.py`（当前进程 PATH 含 FFmpeg，`AUTOSUBGEN_BROWSER_CHANNEL=chrome`）：编译/JS 语法通过、mypy **31 文件 0 错**、Ruff 通过、**87 passed**（51.00s，无跳过）。其中真实 Chrome 的慢查询/重试测试只替换 HTTP 响应，不替换页面逻辑。
- 实跑 `python scripts/smoke_web.py <合成语音视频> --model tiny.en --timeout 120`：本机 Uvicorn + Chrome 158 上传→本地 CPU Whisper→libass→浏览器可见视频元数据→下载。**480×270、8.200 秒、AAC、68,144 字节、1 条英文字幕**，下载 SHA-256 与服务器成品一致，临时音视频已清空。另将新解析的 FastAPI 0.168.0 / Starlette 1.10.0 安装到独立临时目标，复跑 Web 路由/启动 **23 passed**（5.73s）。系统共享环境带有其他项目的依赖冲突提示，未升级或修理无关全局包。

## 最终验收：通过（3/3 阶段完成）
阶段勾选后独立重跑，日期 2026-12-12。

|终验命令 / 方法|实测结果|
|---|---|
|`python scripts/check.py`（将临时 FFmpeg 工具加入本进程 PATH，`AUTOSUBGEN_BROWSER_CHANNEL=chrome`）|Python 编译、Node 语法、mypy 31 个文件、Ruff 均通过；pytest **87 passed in 49.03s**，无失败或跳过。|
|`python main.py --help`；`python main.py <样片> --model tiny.en --language en --keep-subs`|退出 0；CPU 识别出预设英文语句，正确保留多点文件名；SRT 末尾 08,200、VTT/视频均存在，临时音频目录空。|
|`python -m web.app`|使用 Windows 传统输出编码启动，实际访问 127.0.0.1:8000 返回 HTTP 200 并含上传控件，测试进程已停止。|
|`python scripts/smoke_web.py <样片> --model tiny.en --timeout 120`|终验用独立解析的 Web 依赖、CUDA 和真实 Chrome 再跑；单条字幕、480×270、8.200 秒、AAC、68,144 字节，浏览器预览通过，下载 SHA-256 与成品一致。|
|`git diff --check`、`git diff --stat`、`git status --short --branch`、`git ls-files --others --exclude-standard`|无差异格式问题；仍在 main，19 个既有文件改动、21 个新增文件均为代码、类型声明、测试、配置或文档。无仓库内视频、模型、可执行文件、运行日志或私有配置进入交付；常见私钥/密钥标记、未实现占位及跳过指令检查无命中。未提交、推送或修改历史。|

**环境与限制。** 付费 ASR/翻译未使用真实密钥：ASR 用本机 HTTP 服务和真实 SDK，翻译用受控 SDK 响应验证错误、编号及写回；这不证明第三方账户额度或模型可用性。FFmpeg/ffprobe 6.0（含 libass）、样片及官方 tiny.en 权重仅用于隔离验证，没有修改系统 PATH 或写入用户默认 Whisper 缓存。批量移除测试缓存/临时验证目录的操作被本机策略拒绝，未绕过；仓库内仅保留 Git 忽略的标准 Python/Ruff/mypy/pytest 缓存，验证工具与样片在系统临时目录，不属于项目交付文件。日常安装及运行步骤见 README。该工具仍是无认证的本机单进程服务，输出磁盘空间需自行管理。
