//! Closed, single-intent commands. Never interpret user text as a path, URL or shell argument.
//! Native actions can only be constructed here; they are not model tools.
use crate::action::Action;
use crate::config::Lang;
use chrono::{Datelike, Local, Timelike};
use std::collections::BTreeMap;
use std::os::windows::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};
use windows::Win32::Media::Audio::{Endpoints::IAudioEndpointVolume, IMMDeviceEnumerator, MMDeviceEnumerator, eConsole, eRender};
use windows::Win32::System::Com::{CLSCTX_ALL, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoUninitialize};
use windows::Win32::System::Shutdown::LockWorkStation;
use windows::Win32::System::SystemInformation::GetSystemDirectoryW;
use windows::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};
use windows::core::PCWSTR;

#[derive(Clone, Debug, PartialEq)]
pub enum Native {
    App(&'static str),
    Installed(&'static str, &'static str),
    Site(&'static str),
    Search { engine: &'static str, query: String, url: String },
    Macro { name: String, steps: Vec<Native> },
    Volume(Level),
    Brightness(Level),
    Mute(bool),
    Lock,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Level {
    Set(u8),
    Change(i8),
}

fn level(s: &str, kind: &str) -> Option<Level> {
    let s = s.strip_prefix('把').unwrap_or(s).strip_prefix(kind)?;
    match s {
        "调高" | "调大" | "调高一点" | "调大一点" | "加一点" | "加" => Some(Level::Change(5)),
        "调低" | "调小" | "调低一点" | "调小一点" | "减一点" | "减" => Some(Level::Change(-5)),
        _ => {
            let n = ["调到", "设为", "设置为", "调至"].iter().find_map(|p| s.strip_prefix(p))?;
            let n = n.trim();
            let n = n.strip_suffix(['%', '％']).unwrap_or(n).trim_end();
            if n.is_empty() || n.len() > 3 || !n.bytes().all(|b| b.is_ascii_digit()) { return None }
            n.parse().ok().filter(|v| *v <= 100).map(Level::Set)
        }
    }
}

fn percent_encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len() * 2);
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else if b == b' ' {
            out.push('+');
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

fn web_search(original: &str) -> Option<Native> {
    let raw = original.trim().trim_end_matches(['。', '！', '!', '.']).trim();
    if raw.is_empty() || raw.chars().count() > 80 || raw.contains(['\n', '\r', ';', '|']) {
        return None;
    }
    let stripped = ["请帮我", "帮我", "请", "please ", "Please "]
        .iter()
        .find_map(|p| raw.strip_prefix(p))
        .unwrap_or(raw)
        .trim_start();
    // Never intercept compound commands or local/in-app search instructions.
    const REJECT: &[&str] = &[
        "然后", "并且", "再把", "再点", "再打开", "屏幕", "当前", "这个", "那个",
        "这里", "文件", "文件夹", "电脑里", "设置里", "微信里", "页面里", "网页里", "://",
    ];
    if REJECT.iter().any(|k| stripped.contains(k)) {
        return None;
    }
    let lower = stripped.to_ascii_lowercase();
    let prefixes: &[(&str, &str, &str)] = &[
        ("百度一下", "百度", "https://www.baidu.com/s?wd="),
        ("百度搜索", "百度", "https://www.baidu.com/s?wd="),
        ("用百度搜", "百度", "https://www.baidu.com/s?wd="),
        ("百度搜", "百度", "https://www.baidu.com/s?wd="),
        ("谷歌搜索", "Google", "https://www.google.com/search?q="),
        ("用谷歌搜", "Google", "https://www.google.com/search?q="),
        ("谷歌搜", "Google", "https://www.google.com/search?q="),
        ("google ", "Google", "https://www.google.com/search?q="),
        ("在github上搜", "GitHub", "https://github.com/search?q="),
        ("在github搜", "GitHub", "https://github.com/search?q="),
        ("github搜索", "GitHub", "https://github.com/search?q="),
        ("github搜", "GitHub", "https://github.com/search?q="),
        ("必应搜索", "Bing", "https://www.bing.com/search?q="),
        ("必应搜", "Bing", "https://www.bing.com/search?q="),
        ("bing ", "Bing", "https://www.bing.com/search?q="),
        ("网页搜索", "网页", "https://www.bing.com/search?q="),
        ("上网搜", "网页", "https://www.bing.com/search?q="),
        ("搜一下", "网页", "https://www.bing.com/search?q="),
        ("搜索", "网页", "https://www.bing.com/search?q="),
        ("search ", "Web", "https://www.bing.com/search?q="),
    ];
    let (prefix, engine, base) = prefixes.iter().find(|(p, _, _)| lower.starts_with(p))?;
    let query = stripped.get(prefix.len()..)?.trim().trim_start_matches([':', '：']).trim();
    if query.is_empty() || query.chars().count() > 64 || query.contains(['?', '？']) {
        return None;
    }
    let url = format!("{base}{}", percent_encode(query));
    Some(Native::Search { engine, query: query.into(), url })
}

pub fn parse(words: &str, ask_first: bool) -> Option<Action> {
    parse_with_macros(words, ask_first, &BTreeMap::new())
}

/// Zero-token instant local reply for pure clock/date queries (returns in <1ms without calling any LLM).
pub fn instant_reply(words: &str, lang: Lang) -> Option<String> {
    let s = words.trim().trim_end_matches(['。', '！', '!', '.', '？', '?']).trim().to_ascii_lowercase();
    if s.is_empty() || s.len() > 48 || s.contains(['\n', '\r']) {
        return None;
    }
    let s = ["请问", "请告诉我", "告诉我", "帮我看下", "帮我看看", "帮我查下", "现在"]
        .iter()
        .find_map(|p| s.strip_prefix(p))
        .unwrap_or(&s)
        .trim();
    let now = Local::now();
    let wd_zh = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"][now.weekday().num_days_from_monday() as usize];
    let wd_en = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][now.weekday().num_days_from_monday() as usize];
    match s {
        "几点" | "几点了" | "几点钟" | "什么时间" | "时间" | "几点钟了" | "what time is it" | "what's the time" | "current time" => Some(match lang {
            Lang::Zh => format!("现在是 {:02}:{:02}（{}月{}日 {}）", now.hour(), now.minute(), now.month(), now.day(), wd_zh),
            Lang::En => format!("It's {:02}:{:02} ({}, {}-{:02}-{:02})", now.hour(), now.minute(), wd_en, now.year(), now.month(), now.day()),
        }),
        "今天几号" | "今天几月几号" | "今天什么日子" | "今天日期" | "今天是几号" | "今天星期几" | "今天周几" | "今天礼拜几" | "星期几" | "周几"
        | "what date is today" | "what day is it" | "what day is today" | "today's date" => Some(match lang {
            Lang::Zh => format!("今天是 {}年{}月{}日 {}", now.year(), now.month(), now.day(), wd_zh),
            Lang::En => format!("Today is {}, {}-{:02}-{:02}", wd_en, now.year(), now.month(), now.day()),
        }),
        _ => None,
    }
}

/// Parse a closed, single-intent command, optionally expanding a user-defined `[macros]` entry
/// whose steps must all validate as safe non-recursive `Native` local actions (up to 6 steps).
pub fn parse_with_macros(words: &str, ask_first: bool, macros: &BTreeMap<String, Vec<String>>) -> Option<Action> {
    let s = words.trim().trim_end_matches(['。', '！', '!', '.']).trim_end().to_ascii_lowercase();
    if s.len() > 96 || s.contains(['\n','\r']) { return None }
    let s = ["请帮我", "帮我", "请", "please "].iter().find_map(|p| s.strip_prefix(p)).unwrap_or(&s).trim_start();
    if !macros.is_empty()
        && let Some((name, raw_steps)) = macros.iter().find(|(k, _)| k.trim().to_ascii_lowercase() == s)
        && !raw_steps.is_empty()
        && raw_steps.len() <= 6
    {
        let mut resolved = Vec::with_capacity(raw_steps.len());
        for step in raw_steps {
            match parse(step, ask_first) {
                Some(Action::Local(op)) if !matches!(op, Native::Macro { .. }) => resolved.push(op),
                _ => return None,
            }
        }
        return Some(Action::Local(Native::Macro { name: name.trim().into(), steps: resolved }));
    }
    let keys = match s {
        "复制" | "复制选中内容" | "copy" => "ctrl+c",
        "粘贴" | "paste" => "ctrl+v",
        "剪切" | "cut" => "ctrl+x",
        "全选" | "select all" => "ctrl+a",
        "撤销" | "undo" => "ctrl+z",
        "重做" | "redo" => "ctrl+y",
        "保存" | "save" if !ask_first => "ctrl+s",
        "关闭窗口" | "关掉窗口" | "关闭当前窗口" | "close window" if !ask_first => "alt+f4",
        "回车" | "按回车" | "press enter" if !ask_first => "enter",
        "新建标签页" | "新标签页" | "new tab" => "ctrl+t",
        "关闭标签页" | "关掉标签页" | "close tab" => "ctrl+w",
        "恢复标签页" | "重新打开标签页" | "reopen tab" => "ctrl+shift+t",
        "下一个标签页" | "切换标签页" | "next tab" => "ctrl+tab",
        "上一个标签页" | "previous tab" => "ctrl+shift+tab",
        "新建窗口" | "new window" => "ctrl+n",
        "无痕窗口" | "隐私窗口" | "incognito" => "ctrl+shift+n",
        "后退" | "返回上一页" | "上一页历史" | "go back" => "alt+left",
        "前进" | "下一页历史" | "go forward" => "alt+right",
        "地址栏" | "切到地址栏" | "focus address bar" => "ctrl+l",
        "页内查找" | "页面查找" | "find on page" => "ctrl+f",
        "刷新" | "刷新页面" | "refresh" => "f5",
        "全屏" | "退出全屏" | "切换全屏" | "fullscreen" => "f11",
        "放大页面" | "zoom in" => "ctrl+=",
        "缩小页面" | "zoom out" => "ctrl+-",
        "重置缩放" | "恢复默认大小" | "reset zoom" => "ctrl+0",
        "往下滚" | "向下滚" | "往下翻" | "往下翻页" | "下一页" | "page down" => "pagedown",
        "往上滚" | "向上滚" | "往上翻" | "往上翻页" | "上一页" | "page up" => "pageup",
        "回到顶部" | "滚到顶部" | "跳到顶部" | "scroll to top" => "ctrl+home",
        "滚到底部" | "跳到底部" | "到底部" | "scroll to bottom" => "ctrl+end",
        "重命名" | "rename" => "f2",
        "左分屏" | "窗口靠左" | "snap left" => "win+left",
        "右分屏" | "窗口靠右" | "snap right" => "win+right",
        "任务视图" | "多桌面" | "task view" => "win+tab",
        "切换输入法" | "换输入法" | "switch input" => "win+space",
        "剪贴板历史" | "打开剪贴板" | "clipboard history" => "win+v",
        "打开表情" | "表情面板" | "emoji" => "win+.",
        "通知中心" | "打开通知中心" | "notifications" => "win+n",
        "暂停" | "播放" | "暂停播放" | "播放暂停" | "play pause" => "media_play_pause",
        "下一首" | "下一曲" | "next track" => "media_next",
        "上一首" | "上一曲" | "previous track" => "media_prev",
        "切换窗口" | "切换应用" | "上一个窗口" | "switch window" => "alt+tab",
        "显示桌面" | "回到桌面" | "回桌面" | "show desktop" => "win+d",
        "最大化窗口" | "最大化当前窗口" => "win+up",
        "最小化窗口" | "最小化当前窗口" => "win+down",
        "截图" | "区域截图" | "打开截图工具" | "take a screenshot" => "win+shift+s",
        "打开资源管理器" | "打开文件资源管理器" | "open file explorer" => "win+e",
        "打开系统设置" | "打开windows设置" | "open settings" => "win+i",
        "打开任务管理器" | "open task manager" => "ctrl+shift+esc",
        _ => "",
    };
    if !keys.is_empty() { return Some(Action::Hotkey { keys: keys.into() }) }
    use Native::*;
    let op = match s {
        "打开记事本" | "启动记事本" | "打开notepad" | "open notepad" => App("notepad.exe"),
        "打开计算器" | "启动计算器" | "open calculator" => App("calc.exe"),
        "打开画图" | "open paint" => App("mspaint.exe"),
        "打开控制面板" | "open control panel" => App("control.exe"),
        "打开命令提示符" | "打开cmd" | "open cmd" => App("cmd.exe"),
        "打开github" | "打开 github" | "open github" => Site("https://github.com/"),
        "打开百度" => Site("https://www.baidu.com/"),
        "打开哔哩哔哩" | "打开b站" => Site("https://www.bilibili.com/"),
        "打开知乎" => Site("https://www.zhihu.com/"),
        "打开小红书" => Site("https://www.xiaohongshu.com/"),
        "打开抖音" => Site("https://www.douyin.com/"),
        "打开youtube" | "打开油管" | "open youtube" => Site("https://www.youtube.com/"),
        "打开gmail" | "open gmail" => Site("https://mail.google.com/"),
        "打开chatgpt" | "打开 chatgpt" | "open chatgpt" => Site("https://chatgpt.com/"),
        "打开claude" | "打开 claude" | "open claude" => Site("https://claude.ai/"),
        "打开gemini" | "打开 gemini" | "open gemini" => Site("https://gemini.google.com/"),
        "打开deepseek" | "打开 deepseek" | "open deepseek" => Site("https://chat.deepseek.com/"),
        "锁屏" | "锁定电脑" | "锁定屏幕" | "lock screen" => Lock,
        "静音" | "电脑静音" | "mute" => Mute(true),
        "取消静音" | "解除静音" | "unmute" => Mute(false),
        "调高音量" | "调大音量" | "声音大一点" | "volume up" => Volume(Level::Change(5)),
        "调低音量" | "调小音量" | "声音小一点" | "volume down" => Volume(Level::Change(-5)),
        "调高亮度" | "调亮屏幕" | "brightness up" => Brightness(Level::Change(5)),
        "调低亮度" | "调暗屏幕" | "brightness down" => Brightness(Level::Change(-5)),
        _ => {
            if let Some(op) = level(s, "音量").map(Volume).or_else(|| level(s, "亮度").map(Brightness)) {
                op
            } else if let Some(op) = web_search(words) {
                op
            } else if !cfg!(test)
                && let Some(app_q) = ["打开", "启动", "open ", "launch "].iter().find_map(|p| s.strip_prefix(p)).map(str::trim)
                && let Some((name, aumid)) = crate::start_menu::find_installed_static(app_q)
            {
                Installed(name, aumid)
            } else {
                return None;
            }
        }
    };
    Some(Action::Local(op))
}

fn system_dir() -> Option<std::path::PathBuf> {
    let mut buf = [0; 512];
    let n = unsafe { GetSystemDirectoryW(Some(&mut buf)) } as usize;
    (n > 0 && n < buf.len()).then(|| String::from_utf16_lossy(&buf[..n]).into())
}

fn audio(op: &Native) -> windows::core::Result<()> {
    unsafe {
        let init = CoInitializeEx(None, COINIT_MULTITHREADED);
        let result = (|| {
            let devices: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
            let volume: IAudioEndpointVolume = devices.GetDefaultAudioEndpoint(eRender, eConsole)?.Activate(CLSCTX_ALL, None)?;
            let val = match *op {
                Native::Mute(mute) => return volume.SetMute(mute, std::ptr::null()),
                Native::Volume(Level::Set(n)) => n as f32 / 100.0,
                Native::Volume(Level::Change(n)) => volume.GetMasterVolumeLevelScalar()? + n as f32 / 100.0,
                _ => unreachable!(),
            };
            volume.SetMasterVolumeLevelScalar(val.clamp(0., 1.), std::ptr::null())
        })();
        if init.is_ok() { CoUninitialize(); }
        result
    }
}

// WMI is available on many internal laptop panels. A missing provider is a local failure.
fn brightness(level: Level) -> Option<bool> {
    let (relative, value) = match level {
        Level::Change(n) => ("1", i32::from(n)),
        Level::Set(n) => ("0", i32::from(n)),
    };
    let script = r#"
$ErrorActionPreference = 'Stop'
$b = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -Filter 'Active=TRUE' | Select-Object -First 1
if (!$b) { exit 1 }
$m = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods | Where-Object { $_.InstanceName -eq $b.InstanceName } | Select-Object -First 1
$v = [int]$env:SONA_LEVEL
if ($env:SONA_RELATIVE -eq '1') { $v += $b.CurrentBrightness }
$r = Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{ Timeout=[uint32]0; Brightness=[byte][Math]::Max(0,[Math]::Min(100,$v)) }
if ($r.ReturnValue -ne 0) { exit 1 }
"#;
    let mut p = Command::new(system_dir()?.join(r"WindowsPowerShell\v1.0\powershell.exe"))
        .args(["-NoProfile", "-NonInteractive", "-Command", script])
        .env("SONA_RELATIVE", relative).env("SONA_LEVEL", value.to_string())
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .creation_flags(0x08000000).spawn().ok()?;
    let until = Instant::now() + Duration::from_secs(4);
    loop {
        if let Some(status) = p.try_wait().ok()? { return Some(status.success()) }
        if Instant::now() > until {
            let _ = p.kill();
            let _ = p.wait();
            return None;
        }
        std::thread::sleep(Duration::from_millis(25));
    }
}

impl Native {
    pub fn label(&self) -> String {
        match self {
            Self::App(name) | Self::Installed(name, _) => format!("打开 {name}"),
            Self::Site(url) => format!("打开 {url}"),
            Self::Search { engine, query, .. } => format!("{engine}搜索 {query}"),
            Self::Macro { name, .. } => format!("快捷宏 {name}"),
            Self::Lock => "锁屏".into(),
            Self::Brightness(_) => "调节亮度".into(),
            Self::Volume(_) => "调节音量".into(),
            Self::Mute(true) => "静音".into(),
            Self::Mute(false) => "取消静音".into(),
        }
    }

    pub fn execute(&self) -> bool {
        match self {
            Self::App(name) => system_dir().is_some_and(|dir| Command::new(dir.join(name)).spawn().is_ok()),
            Self::Installed(_, aumid) => {
                let target = format!("shell:AppsFolder\\{aumid}");
                let wide: Vec<_> = target.encode_utf16().chain([0]).collect();
                unsafe { ShellExecuteW(None, None, PCWSTR(wide.as_ptr()), None, None, SW_SHOWNORMAL).0 as isize > 32 }
            }
            Self::Site(url) => {
                let wide: Vec<_> = url.encode_utf16().chain([0]).collect();
                unsafe { ShellExecuteW(None, None, PCWSTR(wide.as_ptr()), None, None, SW_SHOWNORMAL).0 as isize > 32 }
            }
            Self::Search { url, .. } => {
                if !url.starts_with("https://") {
                    return false;
                }
                let wide: Vec<_> = url.encode_utf16().chain([0]).collect();
                unsafe { ShellExecuteW(None, None, PCWSTR(wide.as_ptr()), None, None, SW_SHOWNORMAL).0 as isize > 32 }
            }
            Self::Macro { steps, .. } => {
                let mut ok = !steps.is_empty();
                for (i, step) in steps.iter().enumerate() {
                    if i > 0 {
                        std::thread::sleep(Duration::from_millis(120));
                    }
                    ok &= step.execute();
                }
                ok
            }
            Self::Lock => unsafe { LockWorkStation().is_ok() },
            Self::Brightness(v) => brightness(*v) == Some(true),
            Self::Mute(_) | Self::Volume(_) => audio(self).is_ok(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_only_no_shell_or_compound_intents() {
        for text in ["别打开记事本", "打开记事本然后复制", "打开计算器？", "复制并发送", "打开https://example.org", "打开记事本\n锁屏", "保存", "按回车", "音量调到101", "亮度调到-2", "把亮度调到50;exit", "在设置里搜索字体", "搜索文件", "百度一下Rust然后复制"] {
            assert_eq!(parse(text, true), None, "{text}");
        }
        for text in ["请帮我打开记事本。", "复制", "切换窗口", "打开 GitHub", "截图", "Lock screen", "音量调低一点", "取消静音", "新建标签页", "关闭标签页", "左分屏", "下一首", "刷新页面", "往下翻", "回到顶部", "切到地址栏", "打开知乎", "打开Gemini", "剪贴板历史"] {
            assert!(parse(text, true).is_some(), "{text}");
        }
        assert_eq!(parse("按回车", false), Some(Action::Hotkey { keys: "enter".into() }));
        assert!(instant_reply("现在几点了？", Lang::Zh).is_some_and(|r| r.contains("现在是")));
        assert!(instant_reply("今天星期几", Lang::Zh).is_some_and(|r| r.contains("星期")));
        assert!(instant_reply("what time is it?", Lang::En).is_some_and(|r| r.starts_with("It's ")));
        assert_eq!(instant_reply("帮我查一下北京明天几点下雨", Lang::Zh), None);
        assert_eq!(parse("关闭窗口", true), None, "respects ask_first");
        assert_eq!(parse("关闭窗口", false), Some(Action::Hotkey { keys: "alt+f4".into() }));
        assert_eq!(parse("把亮度调到45%", true), Some(Action::Local(Native::Brightness(Level::Set(45)))));
        assert_eq!(parse("把音量设为0", true), Some(Action::Local(Native::Volume(Level::Set(0)))));
        assert_eq!(
            parse("帮我百度一下 Rust 异步", true),
            Some(Action::Local(Native::Search {
                engine: "百度",
                query: "Rust 异步".into(),
                url: "https://www.baidu.com/s?wd=Rust+%E5%BC%82%E6%AD%A5".into(),
            }))
        );
        assert_eq!(
            parse("GitHub搜 SayHand", true),
            Some(Action::Local(Native::Search {
                engine: "GitHub",
                query: "SayHand".into(),
                url: "https://github.com/search?q=SayHand".into(),
            }))
        );
        let mut macros = BTreeMap::new();
        macros.insert("工作模式".into(), vec!["打开记事本".into(), "音量调到30%".into()]);
        macros.insert("不安全宏".into(), vec!["打开https://evil.example".into()]);
        assert_eq!(
            parse_with_macros("帮我工作模式。", true, &macros),
            Some(Action::Local(Native::Macro {
                name: "工作模式".into(),
                steps: vec![Native::App("notepad.exe"), Native::Volume(Level::Set(30))],
            }))
        );
        assert_eq!(parse_with_macros("不安全宏", true, &macros), None);
        assert!(Action::from_fields("local", &Default::default()).is_none());
    }
}
