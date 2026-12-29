# 源码与资源出处

此文件记录 **Sona**（基于 0.3.0 内核）所借鉴和使用的上游项目、文件归属及开源许可。本项目基于 MIT License 发布，同时完整保留所有上游与第三方项目的版权和许可声明。

## 致谢与核心借鉴

- **[Lenfaa/SayHand v0.3.0](https://github.com/Lenfaa/SayHand)**（作者：**Lenfaa**，MIT License，Copyright (c) 2026 Lenfaa，完整许可见 `notices/sayhand-LICENSE.txt` 与 `sayhand_core/LICENSE`）：Sona 的 Windows 原生 Rust 视觉桌面操控内核（`sayhand_core/`）、非独占虚拟指针（`pointer_lease`）、局部像素复核、精确点击与 WebView2 设置桥接均基于并借鉴自 SayHand。Sona 在其基础上独立重塑了暖白陶瓷三杠品牌视觉、陶瓷本体无缝延展灵动岛、真实麦克风音量驱动的 9 态动效、原创非对称暖白单色设置页、实时悬浮窗缩放及本地离线语音接入。

## 文件归属

- `tools/build_native.py`、`SonaMotion.html`、`sayhand_core/assets/ball-dish*.png`、`sayhand_core/assets/settings.html`（原创非对称单色重构）、`sayhand_core/src/ball.rs` 中的陶瓷灵动岛与 9 态程序化音柱渲染，以及 `ui/` 下离线 ASR 与桌面封装脚本为 Sona 项目编写或重制。
- `sayhand_core/` 其余原生 Rust 视觉规划与桌面操控内核源自 **[Lenfaa/SayHand v0.3.0](https://github.com/Lenfaa/SayHand/releases/tag/v0.3.0)**（MIT，Copyright (c) 2026 Lenfaa）。
- [OpenAI Codex](https://github.com/openai/codex)（用于独立文字/试验面板 `ui/codex_session.py`）和 [Ollama](https://github.com/ollama/ollama) 均使用目标电脑自己的安装。未打包账号、客户端或 Ollama 模型。

## 语音识别

模型存放在 Voice 参数所指目录的子目录。Python 包用 requirements.txt 中的版本。语音相关 wheel 放入 voicepkgs，Qt 相关 wheel 另放入 Qt 参数目录。模型归属和推理引擎分别列出。

| 模块 | 上游与下载 | 用途 |
| --- | --- | --- |
| sherpa-onnx 2.0.4 | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)，Apache-2.0 | ONNX 本机推理 |
| X-ASR | [模型项目](https://github.com/Gilgamesh-J/X-ASR) · [量化包](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05.tar.bz2) | 中英 480 ms 分块。xasr 目录放 encoder.int8.onnx、decoder.onnx、joiner.int8.onnx、tokens.txt |
| Whisper Base | [openai/whisper](https://github.com/openai/whisper)，MIT · [ONNX 权重包](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-base.tar.bz2) | whisper 目录放 base-encoder.int8.onnx、base-decoder.int8.onnx、base-tokens.txt。自动识别或手选语言，未对所有语种做准确率验证 |
| Silero VAD | [snakers4/silero-vad](https://github.com/snakers4/silero-vad)，MIT · [ONNX](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx) | whisper/silero_vad.onnx，检测说话停顿 |
| Vosk 0.3.45 | [alphacep/vosk-api](https://github.com/alphacep/vosk-api) · [模型清单](https://alphacephei.com/vosk/models) · [中文小模型](https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip) | vosk-model-small-cn-0.22 目录，中文备选 |
| 录音和信号处理 | [python-sounddevice](https://github.com/spatialaudio/python-sounddevice)、[PortAudio](https://github.com/PortAudio/portaudio)、[NumPy](https://github.com/numpy/numpy) | 声卡输入、采样数据转换 |

实测下载的档案 SHA256 如下。校验值用于复现本地构建，不等于数字签名。

~~~
fa5f63d618e5a01526e275a358bb7772e403f84808a4769fba52cffd8160bf74  X-ASR 压缩包
911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de  Whisper Base 压缩包
9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6  silero_vad.onnx
3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba  Vosk 中文压缩包
~~~

## 运行时

[Qt for Python / PySide6 Essentials](https://code.qt.io/cgit/pyside/pyside-setup.git/) 与 [Qt Base](https://code.qt.io/cgit/qt/qtbase.git/) 动态加载。按 LGPLv3 可替换对应动态库并为调试修改进行逆向工程。另使用 [CPython](https://github.com/python/cpython) 3.13 与 [Pillow](https://github.com/python-pillow/Pillow)（单窗口原生预演）。许可文本位于 `notices/` 目录。Windows 系统字体由系统提供。

## 0.3 内核迁移说明

- 已彻底移除工作区内的 Freefall 底层依赖（包括 `trial_freefall.py`、`LICENSE-Freefall.txt`、`docs/FREEFALL-TRIAL.md` 及 Freefall 运行库检查），统一由 `Lenfaa/SayHand v0.3.0` 原生 Rust 内核提供纯视觉截屏、非独占虚拟指针（`pointer_lease`）、点击前局部像素复核、局部放大精确点击与滚动跟随标注。
- 灵动岛为原创绘制，参考本机 Lyricify Lite 的顶部定位和可调缩放。无第三方歌词、图片、二进制或源代码复用。
- 弹性动效引擎 `spring.py` 移植自 [skevy/wobble](https://github.com/skevy/wobble)（MIT，Copyright 2017 Adam Miskiewicz，见 `notices/wobble-LICENSE.txt`），采用解析阻尼简谐振动模型（与 Apple Core Animation / SwiftUI 弹簧物理一致）。
