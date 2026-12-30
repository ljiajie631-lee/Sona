# Sona 更新约定

- 用户已选定橙色三杠旋转、暖橙色聆听光晕及可调大小。保留用户保存的尺寸。
- 每次应用更新验证通过后，自动重启本项目的 Sona，无需再次确认。只操作当前项目的进程，保留原版备份。不要重启电脑。
- 原生 Rust 改动须运行 python tools/build_native.py 重新编译部署，不要用原版资源打包覆盖新编译的内核；纯重启运行 python tools/build_native.py --restart-only（或 python tools/rebrand_kernel.py --restart-only）。
- 核对本项目新版进程和离线语音服务，展示这次变动的实际效果。图标更新同步维护 SonaMotion.html 并展示预览。明确区分预览、已部署和已实机验证的内容。重启或验证失败时如实说明。
- 用户可见的应用名称、托盘提示、窗口标题和文件属性统一为 Sona（不再使用“弦音”）。
- 每次改动验证通过并部署完成后，自动检查无敏感信息/密钥/个人路径，直接提交并推送到 GitHub 仓库（`origin/main`），无需再次确认。
