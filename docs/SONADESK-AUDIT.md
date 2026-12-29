# Sona 在 Skydive 不可用时能做什么

平台为本机 Windows 11 家庭版 10.0.26200，x64。以能否完成用户任务为准，没有使用 Skydive 内部实现，也没有在新电脑上对照安装。结论是可以完成本地口述草稿、确认后向独立 Codex 提问、查看反馈与中断。尚不能用一条统一链路完成观察任意桌面、自动操作和核验结果。

## 两个入口

| 项目 | 桌面“Sona.lnk” | 项目 SonaDesk-Codex.cmd |
|---|---|---|
| 启动 | 快捷方式指向 SonaDesk-0.2/SonaDesk.exe，Launcher.cs 通过 runtime/brain/python/pythonw.exe 运行 runtime/app.py | 使用系统 Python 运行 ui/feedback.py，依赖现有 PySide6，面板打开时不启动 Codex |
| 独立会话 | 旧版 bridge.py 调用 Freefall 规划器。它按规划回合开临时线程，不提供本面板的连续对话 | 用户显式启动临时只读线程，沿用商店版 Codex 登录。可连续提交、中断、结束。此前有真实短提示与中断记录，本轮使用模拟服务器 |
| 语音 | X-ASR、Whisper、Vosk 已实现。输入模式向已经绑定的前台窗口写字，其他模式可持续接听 | 本次接入 X-ASR 单句转写，只追加本面板草稿，点击发送才提交。WAV 识别实测，麦克风未实测 |
| 屏幕感知 | 选应用并确认后，由 Freefall 为分析或操控提供窗口帧和可访问性信息。此轮只审计代码 | 没有截图、读取外部控件或上传画面的路径。定位浮窗只用工作区几何和本进程窗口 |
| 电脑操控 | 原来已有后台执行。历史独立测试窗口验证过两个第三方规划器的输入和点击，不证明任意软件可用 | 不允许模型操作桌面。新增确认试验只存在于自建测试控件，生产面板未连接 |
| 可见反馈 | 灵动岛、托盘、控制台。自动隐藏默认开启 | 黑框显示本地转写、待确认、流式回复和错误，可拖动、关闭和恢复。不能自动识别其他应用空白处 |
| 中断与确认 | 文字任务逐次确认，语音在本轮接听首次共享前确认。stop_all 停麦并请求终止客户端。开发版的执行结果改进没有部署到此包 | 录音中点击取消或面板 Esc 丢弃本句，回复中请求 turn/interrupt，等待 interrupted。关闭黑框不会取消。用户需检查最终状态，终止进程不等于撤销 |

证据索引：旧版 R 指快捷方式旁的 runtime，F 指 R/brain/python/Lib/site-packages/freefall。开发源码 ui/app.py 是另一份，缺少同目录 voice.py、routes.py 等文件，不能把它或 ui/SonaDesk.exe 当成独立可分发包。ui/app.py:2407、2562 有新面板入口，R/app.py 没有。本项目 SonaDesk-Codex.cmd 才是此次可运行入口。原灵动岛保留，独立启动面板不会额外启动灵动岛。

## 首次打开与共享隐私

**不能承诺新用户会看到 Skydive 式系统弹窗。** 本次核查了文件、快捷方式、安装包元数据、已存在的历史测试和独立 Qt 窗口。没有清理首次使用状态、切换系统开关、运行真实桌面操控或抓取其他应用画面。

1. R/app.py:2942–2969 创建 Desk。2191–2256 读取设置，建立托盘、热键、默认空闲隐藏的灵动岛，启动服务和语音预热。2536 与 1419–1443 枚举窗口供选应用，不等于采集画面。未见首次运行录屏向导。连接规划服务也不等于已经开始客户端取帧。
2. R/app.py:2620–2656 的“确认共享”是 Qt 应用内对话框，默认否，并提示可能共享同一应用多个窗口。语音接听见 2785–2829。普通语音输入模式见 2773 附近，直接走 island.insert，要求目标仍在前台，不走该共享任务。麦克风访问与屏幕访问分开。
3. R/app.py:1335–1353 只有执行任务时启动 freefall-windows.exe，参数含 --private 应用名、--text、--yes。dry-run 表示不执行规划动作，仍可能采集和发送内容。上游包 METADATA:573–578 说明 Windows CLI 的 --yes 代为接受首帧前的服务告知，可能记录在 ~/.freefall/client-consent.json；这是服务同意记录，不是截图文件或 Windows 权限。直接使用 R/control.py:62–75 也传 --yes，不能假定有 GUI 的二次确认。
4. F/server/session.py:547–589 处理 JPEG 帧。F/brain/loop.py:1768、1825 将帧送给规划适配器，F/providers/chatgpt.py:726–739、796、817–839 将图片作为内联数据提交给 Codex。应按窗口画面可能离开设备来告知用户。R/planner.py:139–149 的 Antigravity、DeepSeek Harness 分支提取文本上下文，忽略独立图像参数；不能据此说本地没有采集。控件文字本身也可能敏感。
5. 所查 Codex 适配器不把图片另存本地，使用临时线程。没有证据证明在所有配置下从不落盘或云端零留存。R/app.py:2964–2965 的 --preview 和 tests/live_codex.py 的 grab 是显式预览测试保存自身窗口。本次 docs/voice-*.png 同样仅为本程序控件截图。普通独立面板的 ui/codex_session.py:107–119 只提交文字，ui/feedback.py:12–27、106–113 只有位置计算。ui/dictation.py 子进程不连接 Codex。
6. Windows 可通过 [系统选择器](https://learn.microsoft.com/en-us/windows/uwp/audio-video-camera/screen-capture) 或 [窗口句柄互操作](https://learn.microsoft.com/en-us/windows/win32/api/windows.graphics.capture.interop/nf-windows-graphics-capture-interop-igraphicscaptureiteminterop-createforwindow) 建立捕获项。部分功能另有[系统访问请求](https://learn.microsoft.com/en-us/uwp/api/windows.graphics.capture.graphicscaptureaccess.requestaccessasync)。本机二进制内有 Windows.Graphics.Capture 字符串，无法由字符串判断具体调用和真实提示。未验证同学电脑的系统版本、策略、首次系统提示、指示边框和实际遮罩范围。

## 源码归属和复用边界

本地 README.md:11–36、SOURCES.md:3–20、LICENSE-Freefall.txt:1–12、R/brain/python/Lib/site-packages/freefall-0.3.0.dist-info/METADATA:2–6、94、522、573，以及 [Freefall 0.3.0 README](https://github.com/walidboulanouar/freefall/blob/v0.3.0/README.md) 和 [发布页](https://github.com/walidboulanouar/freefall/releases/tag/v0.3.0) 相互印证。Freefall contributors 以 MIT 发布独立替代项目，自述 Windows CLI 仍属实验版本。未发现 OpenAI 发布 Skydive 源码或将其授权给该项目的证据。没有证据证明逐项复刻或性能一致。工作目录没有独立上游 Git 历史可追溯，未重新核验 MSI 与源代码逐字节对应。Sona 是本地组合开发。Freefall 的 MIT 声明不覆盖全部 Sona 代码、模型、Qt 和其他依赖。

- 语音复用的是 R/voice.py:19–72、74–173，sounddevice/PortAudio、NumPy、sherpa-onnx、X-ASR。与旧源码 voice.py 哈希一致。此次使用其 listen 的 WAV 与麦克风分支，模型只读复用，当前仅验证 WAV。F/audio/local_speech.py 列有不同的可选模型与 onnx-asr 依赖，未另装。原 Whisper 含 Silero VAD，Vosk 为轻量备选，均未接入新面板。离线识别不消耗 Codex 额度。
- 推理复用 [Codex App Server](https://developers.openai.com/codex/app-server/) 的 stdio 协议。ui/codex_session.py:10–38、107–130、148–216、227–267 负责找商店版、临时只读线程、文字增量和中断。依赖本人可用登录、网络、模型和服务限额；Skydive 不可用不代表 Codex 也不可用，反过来也不保证有额度。未检查账单或创建凭据。
- 原控制链 R/bridge.py 校验商店身份与签名，F/providers/chatgpt.py 把规划命令交回 Freefall，实际执行依赖 Windows 客户端、brain、可访问性和目标可操作性。R/planner.py:28–61、93–149 的第三方规划依赖已登录 agy CLI 或 DeepSeek Harness 配置；它限制控件类型、编号和每轮最多六步，不提供逐项结果保证。它们各自消耗服务额度。旧版 Ollama 仅为本地文字问答。
- docs/TESTS.md 是旧记录。它证明特定 WinForms 输入框回读和按钮触发，不能把 ok=true 当成任意业务目标达成。tests/test_execution.py 在模拟进程上验证改进过的开发代码。未将该逻辑覆盖到已安装包。

## 安全推进顺序

1. 独立会话保留默认纯文字。首个可用候选只支持用户亲选的单个非敏感输入框；展示目标、将分享的具体信息、服务和时限，用户确认后才读。先在空白自建窗口验证只读预览和遮罩，明确无权限、最小化、窗口切换、不同缩放时的失败行为。禁止默认整屏回退。
2. 不解析普通模型回答执行命令。规划与执行分开，结构化动作先限制为单次纯文字填入，拒绝提交、回车、链接、密码、付款、删除、任意热键。控件文字视为不可信数据。显示实际待填文字，逐步确认；绑定进程、窗口、控件标识、版本与到期时间，执行前重新核对。
3. ui/local_trial.py 与 tests/test_local_trial.py 已在本地专用 Qt 输入框验证单次确认、取消、目标变化、过期、隐藏和回读不符不重试。只对该控件直接 setPlainText，未接入模型和系统输入，不能推断 Freefall 能完成同样动作。
4. 将来接入 Freefall 前需使停止同时撤销待确认动作、阻止后续步骤、结束客户端并等待退出，读回预期结果；不明确时显示结果未知并交给用户。单独验证实际进程中断和延迟回调。对外分享前再做新机首启、运行库定位、依赖许可和隐私说明核验。
