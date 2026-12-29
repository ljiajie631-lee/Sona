# 0.2 验证记录

Windows x64，主屏 2880×1800，系统缩放 200%。测试使用单独创建的 WinForms 窗口，应用自行记录 Verify 按钮触发时的输入框值。测试没有向其他人发送消息。

| 测试 | 独立结果 |
| --- | --- |
| Antigravity CLI 1.6.0 | 新任务回显成功，Freefall 通过 agy 规划后记录 Clicked: AGY751 |
| DeepSeek Harness | 默认 headless 未启用桌面账号。用官方 --patch 启用账户认证后记录 Clicked: DSH365 |
| 界面切换 | 同一 Sona 进程先选 DeepSeek Harness，窗口记录 Clicked: SONA2208。再选 Antigravity，另一窗口记录 Clicked: SONA1208 |
| 灵动岛 | Qt 逻辑屏宽 1440，缩放 60% 时 x=652、y=0、宽 136，125% 时 x=579、y=0、宽 282，均固定居中 |
| 接听键 | 代入本机 Codex 窗口句柄，原窗口顶边 67 px，按钮顶边 78 px，按钮 140×50 px。其他应用标题栏尺寸、多个 DPI 的显示器未经全面测试 |
| 快捷键 | RegisterHotKey 注册成功，向 Sona 线程投递相应 WM_HOTKEY 消息后，麦克风进入在听状态，再次投递后关闭。未用实体键盘按键 |
| 回归 | 4 项既有单元测试通过。没有读取账单或核对服务商实际扣量 |

## 使用边界

Antigravity 和 DeepSeek Harness 发送的是窗口可访问性文本和当前任务，不支持按图片内容准确指向任意坐标。按编号输入和点击已验证。不要在敏感窗口中试用，也不要依赖模型执行结果作不可逆决策。

![接听按钮](button.png)

![在听](listening.png)

