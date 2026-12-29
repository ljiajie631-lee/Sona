# SayHand

**中文** | [English](README.en.md)

用语音操作 Windows 电脑。你说要做什么，模型看屏幕截图，替你操作鼠标和键盘，或者在屏幕上画出来教你做。

<p align="center">
  <img src="docs/images/ball-listening.png" width="170" alt="小球：聆听中">
  <img src="docs/images/ball-working.png" width="170" alt="小球：执行中">
  <img src="docs/images/ball-confirm.png" width="283" alt="小球：清空回收站？取消，确认">
</p>

- **话没说完就动手。** 听到够用的部分，就先打开程序、先开始搜索，后面的话对不上再改。
- **不抢鼠标。** 它有自己的指针，只在点击的一瞬间借用系统指针，用完归位。你一点鼠标、一按键它就停，你停手后它看一眼新画面再接着做。
- **不挑软件。** 只看截图、只发键鼠操作，不装浏览器插件，也不读取控件信息。
- **平时没有窗口。** 只有屏幕顶部一个小球，做事时旁边显示任务名称和停止按钮。

用 Rust 编写。支持 OpenAI（API Key 或 ChatGPT 订阅）和 DeepSeek，也可以填自己的 API。

SayHand 想一直保持轻量，不会加很多额外的功能；想要更多，欢迎 fork 一份，改成自己的。

> [!WARNING]
> 语言模型会实际操作你的电脑，可能看错、点错。屏幕截图和你说的话会发给你选择的模型服务商。请先阅读[安全](#安全)和[隐私](#隐私)。

## 简单教程

1. **下载。** 打开[下载页](https://github.com/Lenfaa/SayHand/releases/latest)，点名字以 `windows-x64.zip` 结尾的文件。
2. **解压。** 右键点下载好的文件，选“全部解压缩”。
3. **打开。** 在解压出来的文件夹里双击 `sayhand.exe`。如果出现“Windows 已保护你的电脑”，先确认是从上面的链接下载的，再点“更多信息”“仍要运行”。程序没有代码签名，所以会有这个提示。
4. **选操作模型。** 它看屏幕、动鼠标。推荐 OpenAI 或 DeepSeek，点其中一个，再填 API Key，做法见下面。
5. **选听写模型。** 它把你说的话变成文字。填了 API Key 就会自动选好，不出现这一步。
6. **选麦克风和说话方式。** 不确定就直接点“继续”。
7. **说第一句话。** 按住 `F8`，说“打开记事本”，然后松开。
8. **想停就停。** 连按两次 `Esc`，或点小球旁边的方块。

第 4 到第 6 步都可以跳过，以后在设置里改。

| 选操作模型 | 填 API Key | 选说话方式 | 完成 |
|:---:|:---:|:---:|:---:|
| <img src="docs/images/account-zh.png" width="200" alt="操作模型：推荐 OpenAI API 和 DeepSeek API，下面是 ChatGPT 订阅和自定义 API"> | <img src="docs/images/key-zh.png" width="200" alt="API Key 输入框，旁边是粘贴，下面是获取 API Key 和连接"> | <img src="docs/images/talk-zh.png" width="200" alt="说话方式：按住说话或持续聆听，快捷键 F8"> | <img src="docs/images/ready-zh.png" width="200" alt="按住 F8 说话"> |

### 怎么填 API Key

API Key 是服务商给你的一长串字，相当于通行证，不要发给别人。

1. 点 OpenAI 或 DeepSeek。
2. 点“获取 API Key”，在打开的网页里登录，新建一个 Key 并复制。
3. 回到 SayHand，点“粘贴”，再点“连接”。

API Key 按用量收费，账户里要有余额。DeepSeek 便宜得多，适合短而明确的事，例如打开程序、查资料、改设置。复杂或精细的工作建议用 GPT，也就是选 OpenAI。

### 用 ChatGPT 订阅

有 ChatGPT Plus 或 Pro，也可以用订阅来操作。

1. 选操作模型时，点“ChatGPT 订阅”。
2. 在打开的网页里登录。
3. 订阅不含听写，所以再选一个听写模型，填它的 API Key。只想打字，就点“先不设置，用打字”。

<p align="center">
  <img src="docs/images/hearing-zh.png" width="200" alt="听写模型：OpenAI API、DeepSeek API、自定义 API，或者先不设置，用打字">
</p>

### 操作和听写分开选

两个模型可以来自不同的服务商，例如用 GPT 操作，用 DeepSeek 听写。

想换的时候：

1. 在小球上点右键，点“设置”。
2. 点“操作模型”或“听写模型”。
3. 点上面的 GPT、DeepSeek 或“自定义”。

### 填自己的 API

1. 打开设置，点“操作模型”，再点“自定义”。
2. 填服务商给你的地址和 API Key。
3. 在“模型名”里选一个能看图的模型。列表没有出来，就自己填名字。
4. 点“测试”，等它说可以用。
5. 点“使用”。

| 填地址和 Key | 有多个服务商时 |
|:---:|:---:|
| <img src="docs/images/own-zh.png" width="200" alt="添加服务商：地址、API Key、模型名、名称，下面是测试"> | <img src="docs/images/services-zh.png" width="200" alt="自定义：两个示例服务，每个旁边有编辑，下面是添加、响应速度和精确点击"> |

想再加一个服务商，就点“添加”。以后点列表里的哪一个，就换成哪一个，不用重新填 Key。要改或删除，点它旁边的“编辑”。

听写也能用自己的 API：在“听写模型”里照样填；已经加过的服务商，只要再选一个听写用的模型。真正连过的服务商还很少，见[已知限制](#已知限制)。

用 Gemini 时，地址填 Google 的 OpenAI 兼容地址 `https://generativelanguage.googleapis.com/v1beta/openai/`，不支持 Gemini 的原生格式。这个地址还没有真正连过。

**系统要求：** Windows 10 2004 或更高版本、Windows 11，x64。设置窗口需要 [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)，Windows 11 自带。只在 Windows 11 上开发和测试过。

## 日常使用

平时只有屏幕顶部的小球：

| 小球 | 意思 |
|:---:|---|
| <img src="docs/images/ball-idle.png" width="50" alt="只有小球"> | 空闲。左键点它可以打字，右键可以打开设置 |
| <img src="docs/images/ball-listening.png" width="170" alt="聆听中"> | 正在听你说 |
| <img src="docs/images/ball-working.png" width="170" alt="执行中"> | 正在操作电脑，任务有名称时显示名称。点方块停止 |
| <img src="docs/images/ball-confirm.png" width="283" alt="清空回收站？取消，确认"> | 需要你决定。点按钮，或说“确认”“不要” |

| 想做什么 | 怎么做 |
|---|---|
| 说话 | 按住 `F8`。可以换成右 `Ctrl`、鼠标侧键、`Ctrl+Alt` 等，也可以改成“持续聆听”，不用按键 |
| 打字 | 点屏幕顶部的小球 |
| 停下 | 连按两次 `Esc`，点停止按钮，或说“停”（按键说话时要按着键说） |
| 暂停、继续 | `Ctrl+Alt+Shift+F9` |
| 自己接手 | 直接动鼠标点击或按键，它会先停下。你停手后，它看一眼新画面，再决定接着做还是等着 |
| 确认发送、删除、付款 | 说“确认”或“不要”，或点小球旁的按钮 |
| 让它记住习惯 | 直接说，例如“以后少说话”；或在设置的“自定义指令”里写 |
| 打开设置 | 在小球或任务栏图标上点右键 |

<p align="center">
  <img src="docs/images/settings-zh.png" width="300" alt="设置窗口：操作模型、听写模型、说话方式、快捷键、麦克风、鼠标移动速度、自定义指令、语言">
</p>

设置里有两种速度：

- **响应速度**，在“操作模型”里：模型多快回答。“快速”更快，也会多用订阅额度、费用或 token。GPT 账户不支持快速时，会自动用“普通”，并在那里写明。
- **鼠标移动速度**：指针走得多快。

用 DeepSeek 或自己的 API 时，“操作模型”里还有一个**精确点击**开关，默认关。点击经常不准时再打开：每次点击前先放大确认位置，每次通常慢约 1 秒，服务商慢的时候最多 3.5 秒。

设置窗口只有常用的几项。其余的在 `settings.toml` 里，[设置说明](defaults/设置说明.md)逐项解释。不想自己改，就在设置窗口点“让 AI 帮你改”，把复制的内容发给能读写本机文件的 AI，再说你想要的效果。

## 几个关键做法

程序只截图、只发送键鼠输入。什么时候询问、执行和停止，都由 [agent.rs](src/agent.rs) 里的一个事件循环决定。想了解细节，直接看代码；源文件开头大多有一段说明。

- **一次回答写多步，边收边执行。** 一步收完整就执行，不等后面的步骤写完。[action.rs](src/action.rs)、[vision.rs](src/vision.rs)
- **点击前再核对一次画面。** 前台窗口或目标周围一小块和截图时不同，就不点，带着新截图重新问。[executor.rs](src/executor.rs)
- **短暂借用系统指针。** 等你的鼠标停下才点击，点完移回原处，你在这期间的移动会补上。[pointer_lease.rs](src/pointer_lease.rs)
- **话没说完就问模型。** 提示词要求它先做能撤回的步骤；听到“不对”“算了”，立刻作废还没做的。[write_along.rs](src/write_along.rs)、[phrases.rs](src/phrases.rs)
- **做事期间，每句话都交给执行任务的模型。** 空闲时才先判断是不是对助手说的。[listener.rs](src/listener.rs)、[open_mic.rs](src/open_mic.rs)
- **能查看刚才一闪而过的内容。** 屏幕上变过的小块在内存里最长保留 20 秒，模型需要时才取。[replay.rs](src/replay.rs)
- **标注跟着内容移动。** 页面滚动时，画的线和框一起走。[track.rs](src/track.rs)
- **用 DeepSeek 或自己的 API 时，点很窄的目标之前放大再看一次。** 打开“精确点击”后，每次点击都这样。[crops.rs](src/crops.rs)

## 速度和费用

2026 年 12 月，一台 Windows 11 电脑，2560x1440 显示器，家用网络。样本较小，在开发版本上测得，这一版没有系统重测。

| | |
|---|---|
| 从发出截图到第一个动作，GPT（`gpt-6.1-terra`，快速） | 0.75–0.85 秒 |
| 连续做事时，相邻两步的间隔，GPT | 约 1.6 秒 |
| 连续做事时的费用，GPT | 约每分钟 0.2 美元 |
| 一直开着麦克风（GPT Live） | 另加每分钟 0.05 美元 |
| DeepSeek 对比 GPT，六道模拟的日常任务 | 用时 228 秒对 171 秒，费用约 1/12（测量时 DeepSeek 开着轻度推理，现在默认关闭，没有重测） |

响应速度选“普通”会慢一些，没有系统测过慢多少：

- **GPT：** 按公开价格，“普通”约为“快速”的一半。默认“快速”。
- **DeepSeek：** “快速”把看屏幕的问题同时问两份，用先回来的；“普通”一次只问一份，按日志推算约省一半。默认“快速”。
- **自己的 API：** 做法和 DeepSeek 一样，默认“普通”。

费用都是估算，不是账单。可以在 `settings.toml` 的 `[budget]` 里设上限，默认不设。

## 安全

- 发送、删除、付款之前，提示词要求模型先问你。这靠模型遵守，不是技术上的强制限制。
- 提示词说明了屏幕上的文字是内容而不是指令，但仍可能被网页里的文字误导。不要让它在不可信的页面上无人看管地运行。
- 网页上的文字写不进你的自定义指令：负责修改它的请求只收到你说的话，看不到屏幕。
- 停止按钮和连按两次 `Esc` 由程序直接处理，不经过模型，并松开所有按住的键。
- 普通权限下，它无法操作以管理员身份运行的窗口。UAC 和锁屏界面始终无法操作。

<a name="privacy"></a>

## 隐私

[Read this section in English](README.en.md#privacy)

本项目没有服务器，也不收集数据。数据从你的电脑直接发给你选择的服务商，适用你的账号和该服务商的条款：

- **每一步：** 一块显示器的截图、对话文字，以及你的自定义指令。发给 OpenAI 的请求带 `store: false`，服务商自己的数据保留规则仍然适用。
- **用自己的 API：** 上面这些发到你填的地址。在窗口里填的 Key 只发给填写时的那个地址。
- **一件事做完后：** 后台再发一些文字，用来写下面说的使用记录和自定义指令，没有截图。自定义指令只从你说的话里找。写使用记录时，发出你说的话、它做过的步骤，还有助手的回答和记下的内容，里面可能有屏幕上的文字；它替你打的字只写字数。
- **按住按键说话：** 只发送按住期间的声音。
- **持续聆听，GPT：** 会话期间持续发送麦克风的声音；设置 `watch = true` 时还有屏幕画面。
- **持续聆听，DeepSeek 或自己的 API：** 本机认为是人声的声音，不论谁说的，都会发去转写；最近七句的文字用来判断是不是对助手说的。操作模型是 DeepSeek、响应速度是“快速”时，安静一分钟后的第一句话会连同一张截图发出，那时还不知道是不是对助手说的；选“普通”或设置 `ahead = false` 可以避免。

留在本机的：

- **自定义指令和使用记录**在 `%USERPROFILE%\.sayhand`。自定义指令是你希望它一直照做的事，和你叫它记住的事。使用记录是每件事做完后由模型写的一句话，小事不记，也不留你的原话、截图和输入的文字，7 天后删除；你问起以前的事时，模型才会读取。写这句话要用的文字在写好之前放在同一个文件夹里（例如正好断网），写好就删。像密码、key、卡号的内容不写入，靠格式识别，不能保证全部认出。
- **日志**默认只记录语音和输入文字的长度，不记录内容。程序崩溃时，还会记下时间、版本号、出错的代码位置和原因，同样不含这些内容。截图不写入磁盘。
- **key 和登录凭据**用 Windows 的 DPAPI 按当前账号加密，不写入 `settings.toml` 和日志。

## 已知限制

- 听不到电脑里播放的声音，只接收麦克风。
- **自己的 API 只真正连过 OpenAI 和 DeepSeek 的地址。** 千问（阿里云百炼）、豆包、Kimi、智谱、Gemini、Claude、OpenRouter、硅基流动、Ollama 等都没有实际连过，只按公开文档编写，用模拟的服务测试过。能不能用，以“测试”的结果为准。
- “账户不支持快速”也只用模拟的服务测试过。
- DeepSeek 点小目标时仍会点到旁边，长任务明显不如 GPT。经常点不准时，可以打开“精确点击”。
- 点击前的核对只看目标附近，不能保证不误点。
- 用“持续聆听”时，旁人的话偶尔会被当成命令。
- 查看刚才的内容适合静止画面上的小提示。背景一直在动时（例如动态壁纸），刚关掉的窗口可能只找回一部分或找不到，还可能误报没有东西出现过；窗口很大时，小字可能看不清。
- 同一时间只看一块显示器，可以切换。
- 4K 显示器使用 100% 缩放时，GPT 较难看清小字。
- 受保护的内容（DRM 视频、部分密码管理器）在截图中是黑的。
- 用语音停止和确认支持中文和英文，其他语言请用按钮或快捷键。“不对”“算了”这类改口只有中文能立即识别，其他语言要等模型的下一次回答。
- 界面有中文和英文，命令行的帮助和大部分提示词只有中文。说话可以用任何语言。
- 部分双显卡笔记本用不了平时的截屏方式，会自动换成较慢的一种，每秒最多 10 张。还没有在有这个问题的电脑上试过。
- 远程桌面和虚拟机里可能无法截屏。
- 没有 x86 和 ARM64 版本。

## 更多

<details>
<summary><b>命令行</b></summary>

`sayhand.com` 和 `sayhand.exe` 放在一起时，可以在终端里使用：

```powershell
.\sayhand check           # 检查 key、麦克风、显示器，不联网
.\sayhand run             # 演练，只输出将要执行的动作，不操作电脑
.\sayhand run --execute   # 实际操作
.\sayhand mic             # 测量每个麦克风的音量
.\sayhand prompt          # 输出实际发送的提示词
.\sayhand guide           # 再看一遍第一次使用时的引导
.\sayhand restore         # 恢复默认的设置和提示词，改过的文件移到 backup-<时间>\
```

`sayhand --help` 列出全部命令。双击打开时会实际操作电脑。

</details>

<details>
<summary><b>key 从哪里读取</b></summary>

按以下顺序查找：

1. 设置窗口里填的 key，保存在 `%USERPROFILE%\.sayhand\<变量名>.dat`。在那里断开后，下面几处的同名 key 也不再使用
2. 环境变量 `OPENAI_API_KEY` 或 `DEEPSEEK_API_KEY`，名称可用 `key_env` 修改。自己的 API 是 `SAYHAND_KEY_<编号大写>`，编号见[设置说明](defaults/设置说明.md)
3. 注册表中的用户环境变量，刚设置的变量不用重开终端
4. `settings.toml` 旁边的 `.env` 文件，格式见 [.env.example](.env.example)

`settings.toml` 不接受 key。

</details>

<details>
<summary><b>自己的 API 支持什么</b></summary>

- **操作模型：** OpenAI Responses、OpenAI Chat Completions 和 Anthropic Messages 三种格式，不支持其他格式。模型要能看图。
- **听写模型：** 上传录音的转写接口、能听声音的对话模型，以及 OpenAI 和阿里云百炼的实时接口。
- **不用选格式。** 点“测试”时程序自己试出来，记在本机，换了地址或模型才重新试。测试会发几次真实请求，用掉一点额度。里面只有程序自带的图和 Windows 朗读的一句话，没有你的屏幕。
- 服务商可以加很多个，每个用自己的 Key。写在文件里的方法见[设置说明](defaults/设置说明.md)的“自己的服务”。

</details>

<details>
<summary><b>ChatGPT 订阅的细节</b></summary>

使用 OpenAI 的 [Sign in with ChatGPT](https://developers.openai.com/siwc)，官方允许开源项目和在本机运行的个人项目使用。该功能是预览版，支持 Plus 和 Pro。

要换账号或工作区，打开设置，点“操作模型”，再点“ChatGPT 订阅”右边的“更换”。如果退出后浏览器提示“此账户无法访问此应用”，回到 SayHand 的登录页点“换个账号”，再在新打开的页面中登录。

请求计入你自己的订阅，可查看[用量](https://chatgpt.com/settings/usage)。同样的截图请求，中位数比 API Key 慢 0.36 秒（12 对）。额度用完时会话结束，程序不会自行改用付费的 API Key。须遵守 OpenAI 的[条款](https://openai.com/policies/sign-in-with-chatgpt-terms/)，例如只能用自己的账号，不能共用或转售。

</details>

<details>
<summary><b>自己编译</b></summary>

- Rust stable，MSVC 工具链，edition 2024（使用 1.100.1 编译）
- Visual Studio 2022 生成工具，勾选“使用 C++ 的桌面开发”
- CMake，需在 `PATH` 中，用于编译 libopus
- 可选：NASM，需在 `PATH` 中，可加快 H.264 编码

```powershell
cargo build --release
```

产物是 `target\release\sayhand.exe` 和 `terminal.exe`。把 `sayhand.exe` 复制到单独的文件夹，设置、提示词和日志都放在它旁边。要在终端里使用，把 `terminal.exe` 改名为 `sayhand.com` 放在一起。

运行测试（全部离线，用本地程序模拟 API、用静态图片模拟桌面；少数会计时，不要加 `--release`）：

```powershell
$env:RUST_TEST_THREADS = 4; cargo test
```

发布二进制文件时，用 `python tools/third_party.py THIRD-PARTY-LICENSES.txt` 生成依赖的许可证文本并一并附上。Rust 会把依赖的源码路径写进 exe，其中包含 Windows 用户名，请把 `CARGO_HOME` 设到用户目录之外。

</details>

<details>
<summary><b>交给 agent 安装</b></summary>

把下面这段粘贴给能在本机执行命令的 agent：

```text
在我的 Windows 电脑上安装并配置 SayHand（https://github.com/Lenfaa/SayHand）。
1. 阅读 README.md 和 defaults/设置说明.md。
2. 下载最新的 release，解压到单独的文件夹，在那里运行 .\sayhand check。
   没有 release 就检查 Rust（MSVC）、VS 2022 生成工具（C++）和 CMake，告诉我缺什么，再用 cargo build --release 编译。
3. 不要让我把 key 发到对话里。让我双击 sayhand.exe，在“操作模型”和“听写模型”里自己填。
4. 麦克风不对时，运行 .\sayhand mic，然后设置 [audio] microphone。
5. 要先看看它会怎么做，用 .\sayhand run 演练。只有我明确要求时才加 --execute。
```

</details>

## 作者

SayHand 由 [Lenfaa（冷饭）](https://github.com/Lenfaa) 设计和开发。

## 许可证

[MIT](LICENSE)。本项目与 OpenAI、DeepSeek 无关联，也未获其认可。产品名称归各自所有者。
