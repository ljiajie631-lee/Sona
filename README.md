# Sona

Windows 11 本地离线语音与桌面 AI 助手：本机离线中英流式语音识别 + 原生 Rust 视觉桌面操控。

> **致谢与来源**
> 本项目基于并借鉴了 **[Lenfaa/SayHand](https://github.com/Lenfaa/SayHand)**（v0.3.0，作者 **Lenfaa**，MIT License）的原生 Rust Windows 视觉操控内核与交互架构，特此向原作者致谢。完整许可与第三方出处见 [LICENSE](LICENSE)、[sayhand_core/LICENSE](sayhand_core/LICENSE)、[SOURCES.md](SOURCES.md) 及 `notices/`。

## 主要功能

- **原生桌面视觉操控**：继承自 SayHand 的纯视觉规划、非独占虚拟指针（用户操作键鼠即自动让权）、局部像素复核与精确点击。
- **本机离线语音听写**：内置本地 HTTP 离线 ASR 服务（`ui/local_asr_server.py`），支持 X-ASR 中英流式、Whisper Base 多语、Silero VAD 与 Vosk 中文轻量模型，启动自动异步预热并支持可热重载的本地热词纠偏表（`ui/asr_hotwords.json`），录音在本地完成转写，不上传原始音频。
- **多模型支持**：支持 OpenAI API、ChatGPT 订阅（独立 `Sona` 凭据隔离与设置内实时订阅模型切换）、DeepSeek API 及自定义 OpenAI / Anthropic 兼容接口，凭据通过 Windows DPAPI 本地加密保存。
- **省流模式与 Token 优化**：支持一键开启省流模式（关闭双发与抢跑、精简固定提示词与工具前缀约 68%–72%、零成本预建连、跳过纯回复复查与无意义后台小请求、缓存友好的分批历史截图裁剪、本机开始菜单 0-Token 秒开任意应用/网页搜索/自定义 `[macros]` 快捷宏与系统指令、原生 Windows UIA 深度控件树及剪贴板/纯问答 0 截图快通道、ChatGPT/OpenAI 快慢双模型自动路由 `gpt-6-luna` + 主力模型安全升级，以及可选独立定位模型），并在「省流与用量」中实时查看今日 Token、快模型路由次数、缓存命中率与估算费用。
- **顶栏悬浮交互与外观**：重构了陶瓷灵动岛与非对称单色设置页，支持浅色 / 暖炭深色 / 跟随 Windows 系统主题、实时悬浮窗缩放、待机透明度调节、空闲贴边半隐藏、全屏应用自动隐身、输入框 `↑/↓` 历史翻阅与近期任务一键重跑。

## 记忆与任务

在设置中打开「自定义指令 · 记忆与任务」，切换到「记忆与任务」。

1. 输入一条长期偏好，点「记住」。也可预览本机 Codex 的 memories_v2 摘要，逐条选取修订或直接导入。预览只在本地进行，不会同步后续变动。
2. 写下目标、相关文件和下一步，点「新建任务」。同一时刻只选中一个任务，重启后仍选中。输入框与按键说话的最终请求可写入进度，自动保存本轮结束或中断状态及完成步数。私密回复、截图和确认状态不会作为进度保存。需要保留具体成果时，输入内容后点「补充进度」。
3. 再次使用时可问「继续当前任务，先说说上次到哪了」。恢复的是文字背景，不会自行打开窗口或重放操作。切换工作前请暂停记录或设定另一个任务。点「刷新」可查看最近进度。
4. 支持修订、删除、清进度和清空本页记录。旧版自定义指令和最近记录独立管理，删除本页内容不会撤回已发给模型的上下文，也不会清除其他记录。

长期记忆和当前任务的最近 6 条事件会作为背景提供给所选模型。任务暂停后，长期记忆仍生效。每条最多 500 字，自动记录的请求截取前 240 字，长期记忆共约 1500 字。敏感词过滤只能拦截部分内容，请勿录入秘密。默认不创建任务，不自动导入。

### 开发说明

原生模块 `src/continuity.rs` 在用户数据目录保存 Windows DPAPI 加密的版本化文件 `continuity.v1.bin`。同进程读改写由互斥锁串行化，临时文件替换前先完成加密。无法解密或版本不支持时拒绝覆盖。仅支持单实例写入。

后续学习模块可从 `Vault::observe` 消费带时间和任务标识的请求、结束、中断与人工进度事件。结束状态仅表示本轮结束，不能作为成功标签。后续应单独引入用户纠错、结果核验和技能审批，删除任务时同步删除衍生记录。

## 提示停留与关闭

普通文字按中英文长度估算阅读时间，范围为 2.5 至 45 秒。多行或较长说明至少显示 10 秒，识别为错误或重要进度的文字至少显示 12 秒。悬停、拖动和输入期间暂停计时。移开鼠标后继续倒计时，点提示右上角的 × 可提前收起提示。没有提示时，× 仍沿用原来的悬浮球或输入框关闭行为。

带修复按钮的错误不会因超时消失。任务进度随任务状态更新，确认问题等待明确答复，其他话语不会被当作取消。要延长普通文字的阅读时间，可在启动 Sona 前设置环境变量 `SONA_NOTICE_PERCENT=150`。默认值为 100，范围为 50 至 300，调整后仍受上述时长上下限约束。

## 构建与运行

### 环境要求
- Windows 10 (2004+) 或 Windows 11 (x64)，内置 WebView2 Runtime
- Rust 工具链（`rustc >= 1.85`，Rust 2024 edition）
- Visual Studio 2022 Build Tools（MSVC + Windows SDK `rc.exe`）
- CMake、NASM、Python 3.11+

### 命令
```powershell
# 编译原生 Rust 内核、部署到 sayhand_bin/sayhand.exe 并重启验证
python tools/build_native.py

# 仅编译（不部署、不重启）
python tools/build_native.py --build-only

# 运行原生 Rust 单元测试
python tools/build_native.py --test
```

> 仓库不包含预编译 `.exe`、离线语音模型权重及个人凭据。离线语音模型下载地址与 SHA256 校验值见 [SOURCES.md](SOURCES.md)。

## 致谢与许可

- **[Lenfaa/SayHand](https://github.com/Lenfaa/SayHand)**（MIT License，Copyright (c) 2026 Lenfaa）
- **[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)**（Apache-2.0）、**[Gilgamesh-J/X-ASR](https://github.com/Gilgamesh-J/X-ASR)**、**[openai/whisper](https://github.com/openai/whisper)**（MIT）、**[snakers4/silero-vad](https://github.com/snakers4/silero-vad)**（MIT）、**[alphacep/vosk-api](https://github.com/alphacep/vosk-api)**

本项目遵循 **MIT License**，详见 [LICENSE](LICENSE)。
