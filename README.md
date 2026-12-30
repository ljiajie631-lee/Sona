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

自动学习默认开启，可在此页暂停。通过输入框或按键说话试试下面几句话。

1. 「以后幻灯片都用蓝色背景」可生成一条自动偏好。字体、字号、行距、背景色、主题色和回复语言支持同范围修订。手动修改过的条目不会再被自动覆盖。
2. 「帮我制作毕业答辩演示文稿」可建立任务，并通过本地概念匹配找回幻灯片偏好。也可以手动新建、补充进度，或在本机预览 Codex 的 memories_v2 摘要，逐条导入。
3. 「继续做答辩幻灯片」可重新匹配任务。接近并列时不自动选中，可补充具体项目名。恢复的是文字背景，不会自动恢复窗口或重放操作。
4. 「刷新」可查看来源与操作反馈。点击后画面无变化至少两次且不少于有变化的次数时，下次提示模型核对目标。失败或跳过至少两次时提示复核操作条件。画面变化不能证明任务成功。

自动学习采用本地规则，从持续偏好表述和有明确工作对象的请求中筛选，不读取后台对话。检索使用中英文概念词组和相邻双字重合度，不依赖云端向量接口。未覆盖的同义表达可能漏召回，近似项目也可能错配。最多 4 条匹配或通用偏好、当前任务的最近 6 条事件和操作反馈可发给所选模型。每条最多 500 字，自动进度截取前 240 字，长期记忆共约 1500 字。敏感词过滤不保证识别全部秘密，请勿输入敏感内容。

暂停自动学习会取消当前任务，保留已有记忆的检索。手动选择任务后仍可记录进度。清进度也会重置任务经验，清空本页会暂停自动学习。原有自定义指令及最近记录独立管理，删除本页数据不会撤回已发送的上下文。

### 开发说明

原生模块 `src/continuity.rs` 用 Windows DPAPI 加密保存 `continuity.v1.bin`，兼容旧记录。进程内串行读改写，先加密再替换，解密或版本校验失败时拒绝覆盖。仅支持单实例写入。

`src/recall.rs` 负责筛选、检索、任务分配和经验建议。`src/kept.rs` 在任务结束或中断时按本轮步骤统计反馈，排除私密、用户手动和标记步骤。经验只累计计数，不存点击坐标和输入内容。后续可扩充 Evidence 的结果核验和用户纠正信号。任何历史数据都不能授予执行权限。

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
