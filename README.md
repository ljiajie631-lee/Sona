# Sona

面向 Windows 11 的轻量级 **AI 桌面语音助手与陶瓷灵动岛**——本地离线中英流式语音识别 + 原生 Rust 视觉桌面操控。

> **致谢与借鉴声明（Attribution & Acknowledgements）**
> 本项目基于并借鉴了 **[Lenfaa/SayHand](https://github.com/Lenfaa/SayHand)**（v0.3.0，作者 **Lenfaa**，MIT License）的原生 Rust Windows 视觉操控内核与非独占虚拟指针架构，谨向原作者 **Lenfaa** 致谢。完整上游许可与第三方组件出处见 [LICENSE](LICENSE)、[sayhand_core/LICENSE](sayhand_core/LICENSE)、[SOURCES.md](SOURCES.md) 及 `notices/` 目录。

---

## 预览

### 原创暖白陶瓷灵动岛（无缝延展 + 真实音量驱动 9 态动效）
<p align="center">
  <img src="docs/images/sona-ceramic-morph.png" width="820" alt="Sona 陶瓷本体无缝延展灵动岛与多态对比">
</p>

<p align="center">
  <img src="docs/images/sona-9states.png" width="820" alt="Sona 原生 Rust 渲染 9 态动效总览">
</p>

### 原创暖白单色设置页（非对称构图 + 实时悬浮窗缩放）
<p align="center">
  <img src="docs/images/sona-settings.png" width="380" alt="Sona 原创暖白单色设置界面">
</p>

> 可直接在浏览器打开 [SonaMotion.html](SonaMotion.html) 体验交互式 9 态动效与浏览器真实麦克风音量律动预览。

---

## 核心特性

- **陶瓷本体无缝延展灵动岛**：待机时是暖白陶釉方块与三根焦橙立体音柱；点击或聆听时，陶瓷本体向右平滑延展为一整块暖白灵动岛，左侧保留雕刻圆形凹碗与音柱，支持实时语音字幕、当前步骤显示、一键停止打断、鼠标移开自动收缩、物理拖拽四边磁吸（记住停靠位置）以及闲置贴边半透明隐藏。
- **真实麦克风音量驱动的 9 态动效**：待机微呼吸、悬停放大 + 阴影、点击按压回弹、**聆听态暖橙整岛背光与三杠随真实音量跳动**、思考态惯性加减速旋转、执行态灵动岛步骤条、成功翡翠绿对勾变形、失败轻晃红晕、回复语音节奏律动。
- **极简原创设置界面**：左实体图标 + 右叠放双模型的非对称单色暖白排版，标题栏与画布无缝融合；左侧橘黄进度条支持 **60%–120% 60fps 实时缩放顶部悬浮窗**并自动保存，无需重启。
- **本地离线语音听写**：内置本地 HTTP 离线 ASR 服务（`ui/local_asr_server.py`），支持 X-ASR 中英流式、Whisper Base 多语、Silero VAD 与 Vosk 中文轻量模型，音频本地转写、不上传原始录音。
- **原生 Rust 视觉桌面操控**：继承自 SayHand 的独立虚拟指针（不抢鼠标、用户动键鼠即让权）、局部像素复核、精确点击放大、OpenAI / ChatGPT 订阅 / DeepSeek / 自定义兼容 API 支持，以及 Windows DPAPI 本地加密凭据存储。

---

## 相比上游 SayHand 的主要改动

| 模块 | 来自 [Lenfaa/SayHand](https://github.com/Lenfaa/SayHand)（MIT） | Sona 的原创与扩展 |
| --- | --- | --- |
| 桌面视觉与操控内核 | 纯视觉规划、非独占虚拟指针（`pointer_lease`）、键鼠钩子、多模型适配、DPAPI 凭据存储 | 接入真实麦克风音量原子通道（`AudioEv::Level`）、任务结果事件（`Success`/`Error`/`Reply`）与实时流式字幕字段 |
| 悬浮交互与动效 | 顶栏悬浮小球基础框架与无边框输入框 | 暖白陶瓷三杠视觉体系、陶瓷本体无缝延展灵动岛、SDF 程序化 3D 音柱与绿勾变形、9 态动效、整岛背光、物理拖拽四边磁吸、闲置自动贴边与空输入自动收缩 |
| 设置界面 | WebView2 离线设置框架与桥接协议 | 原创非对称暖白单色 UI、DWM 暖白无缝标题栏、实时双向 `60%–120%` 悬浮窗缩放滑块与持久化 |
| 离线语音与工具链 | 外部/云端语音听写接口 | 本地离线 X-ASR / Whisper / Vosk ASR 服务与健康守护（`ui/sonadesk_native.py`）、一键原生编译部署脚本（`tools/build_native.py`）与 [SonaMotion.html](SonaMotion.html) 预览页 |

---

## 从源码构建与运行

### 环境要求
- Windows 10 (2004+) 或 Windows 11 (x64)，内置 WebView2 Runtime
- Rust 工具链（`rustc >= 1.85`，Rust 2024 edition）
- Visual Studio 2022 Build Tools（MSVC + Windows SDK `rc.exe`）
- CMake 与 NASM（用于编解码器原生依赖）
- Python 3.11+（用于构建脚本、本地离线 ASR 服务与回归测试）

### 编译与启动
```powershell
# 一键编译原生 Rust 内核、部署到 sayhand_bin/sayhand.exe 并重启验证
python tools/build_native.py

# 仅编译（不部署、不重启）
python tools/build_native.py --build-only

# 运行原生 Rust 核心单元测试
python tools/build_native.py --test
```

> 本仓库不包含编译后的 `.exe` 二进制文件、离线语音模型权重或个人 API 凭据。离线语音模型下载地址与校验和详见 [SOURCES.md](SOURCES.md)。

---

## 致谢与开源许可

- **[Lenfaa/SayHand](https://github.com/Lenfaa/SayHand)**（MIT License，Copyright (c) 2026 Lenfaa）—— 原生 Rust 视觉桌面操控内核、虚拟指针机制与基础交互架构灵感来源。
- **[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)**（Apache-2.0）、**[Gilgamesh-J/X-ASR](https://github.com/Gilgamesh-J/X-ASR)**、**[openai/whisper](https://github.com/openai/whisper)**（MIT）、**[snakers4/silero-vad](https://github.com/snakers4/silero-vad)**（MIT）、**[alphacep/vosk-api](https://github.com/alphacep/vosk-api)** —— 本地离线语音识别与 VAD 组件。
- **[skevy/wobble](https://github.com/skevy/wobble)**（MIT，Copyright 2017 Adam Miskiewicz）—— 弹簧物理参考。

本项目采用 **MIT License** 开源，详见 [LICENSE](LICENSE) 与 [SOURCES.md](SOURCES.md)。
