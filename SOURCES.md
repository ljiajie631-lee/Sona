# 源码与资源出处

此文件记录 **Sona**（基于 0.3.0 原生内核）所借鉴和使用的上游项目、文件归属及开源许可。本项目基于 MIT License 发布，同时完整保留所有上游与第三方项目的版权和许可声明。

## 致谢与核心借鉴

- **[Lenfaa/SayHand v0.3.0](https://github.com/Lenfaa/SayHand)**（作者：**Lenfaa**，MIT License，Copyright (c) 2026 Lenfaa，完整许可见 `notices/sayhand-LICENSE.txt` 与 `sayhand_core/LICENSE`）：Sona 的 Windows 原生 Rust 视觉桌面操控内核（`sayhand_core/`）、非独占虚拟指针（`pointer_lease`）、局部像素复核、精确点击与 WebView2 设置桥接均基于并借鉴自 SayHand。Sona 在其基础上独立重塑了暖白陶瓷三杠品牌视觉、陶瓷本体无缝延展灵动岛、真实麦克风音量驱动的 9 态动效、原创非对称暖白单色设置页、实时悬浮窗缩放、Token 省流架构及本地离线语音接入。
- **[Pranjal2041/FlashCUA](https://github.com/Pranjal2041/FlashCUA)**（作者：**Pranjal Aggarwal & Sean Welleck，CMU L3 Lab**，Apache-2.0 License）：Sona 的 Windows 高精度可等待定时器短休眠（`CREATE_WAITABLE_TIMER_HIGH_RESOLUTION`）、原子化 UTF-16 代理对 `SendInput` 键入、长文本流式边生成边打字（Streaming `type_text`）及客户端历史截图紧缩策略参考并借鉴了 FlashCUA 的实时桌面操控设计思路（全部由 Sona 用 Rust 独立实现）。

## 文件归属

- `tools/build_native.py`、`SonaMotion.html`、`sayhand_core/assets/ball-dish*.png`、`sayhand_core/assets/settings.html`、`sayhand_core/src/ball.rs`、`sayhand_core/src/uia.rs`、`sayhand_core/src/local.rs`、`sayhand_core/src/start_menu.rs`、`sayhand_core/src/text_fast.rs`、`sayhand_core/src/grounding.rs`，以及 `ui/` 下离线 ASR 与启动脚本为 Sona 独立编写或重制。
- `sayhand_core/` 其余原生 Rust 视觉规划与桌面操控内核源自 **[Lenfaa/SayHand v0.3.0](https://github.com/Lenfaa/SayHand/releases/tag/v0.3.0)**（MIT，Copyright (c) 2026 Lenfaa）。

## 离线语音识别模型

本机离线语音权重不包含在仓库中，需按需下载放置于 `SONADESK_RUNTIME` 所指目录。模型归属和推理引擎如下：

| 模块 | 上游与下载 | 用途 |
| --- | --- | --- |
| sherpa-onnx 2.0.4 | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)，Apache-2.0 | ONNX 本机推理 |
| X-ASR | [模型项目](https://github.com/Gilgamesh-J/X-ASR) · [量化包](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05.tar.bz2) | 中英 480 ms 流式识别（`xasr/`） |
| Whisper Base | [openai/whisper](https://github.com/openai/whisper)，MIT · [ONNX 权重包](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-base.tar.bz2) | 多语离线识别（`whisper/`） |
| Silero VAD | [snakers4/silero-vad](https://github.com/snakers4/silero-vad)，MIT · [ONNX](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx) | 说话停顿检测（`whisper/silero_vad.onnx`） |
| Vosk 0.3.45 | [alphacep/vosk-api](https://github.com/alphacep/vosk-api) · [中文小模型](https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip) | 轻量中文备选（`vosk-model-small-cn-0.22/`） |
| 录音与信号处理 | [python-sounddevice](https://github.com/spatialaudio/python-sounddevice)、[PortAudio](https://github.com/PortAudio/portaudio)、[NumPy](https://github.com/numpy/numpy) | 声卡输入与重采样 |

SHA256 校验值：

```text
fa5f63d618e5a01526e275a358bb7772e403f84808a4769fba52cffd8160bf74  X-ASR 压缩包
911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de  Whisper Base 压缩包
9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6  silero_vad.onnx
3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba  Vosk 中文压缩包
```

## 运行时

- Windows 10/11 原生 Direct2D / Win32 / WebView2（系统内置）。
- [CPython](https://github.com/python/cpython) 3.11+（仅使用标准库运行本地离线 ASR HTTP/WebSocket 服务，已移除旧版 PySide6/Qt 依赖）。完整第三方许可文本位于 `notices/` 目录。

## Windows 安装包

`runtime/voice.py` 连接本地语音服务和识别模型，通过 [OpenCC Python](https://github.com/yichen0831/opencc-python) 的 t2s 字典统一简体中文（Apache-2.0）。模型权重来自上文所列的发布地址。安装包含 [Python 3.12.10 Windows 嵌入版](https://www.python.org/downloads/release/python-31210/)，构建使用 [Inno Setup](https://jrsoftware.org/isinfo.php)。资源 URL、版本和 SHA-256 记录在 `packaging/downloads.json` 与 `packaging/requirements-win64.txt`。组件许可随程序保存在 `notices/`、`runtime/python/` 和各 Python 包的元数据目录中。
