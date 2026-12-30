//! Zero-screenshot fast-path for clipboard text tasks and screen-independent pure Q&A.
//!
//! Active only in Eco mode when a request clearly does not require inspecting the screen.
//! - Clipboard text is read read-only from Windows `CF_UNICODETEXT` and scrubbed against
//!   common credential/token shapes so copied secrets are never sent silently.
//! - Every turn keeps `look_closer` available as an escape hatch if the model needs the screen.

use windows::Win32::Foundation::HGLOBAL;
use windows::Win32::System::DataExchange::{CloseClipboard, GetClipboardData, OpenClipboard};
use windows::Win32::System::Memory::{GlobalLock, GlobalUnlock};

const MAX_CLIPBOARD_UTF16: usize = 4096;
const MAX_CLIPBOARD_CHARS: usize = 3500;
const MIN_CLIPBOARD_CHARS: usize = 2;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum FastText {
    /// User asked to process copied/selected text and clipboard holds safe plain text.
    Clipboard(String),
    /// Screen-independent knowledge, math, translation-with-inline-text, or drafting request.
    PureQa,
}

impl FastText {
    pub fn format_context(&self) -> String {
        match self {
            Self::Clipboard(clip) => format!(
                "\nClipboard text (supplied directly to avoid screenshot OCR; call look_closer if the user meant other content on screen):\n\"\"\"\n{clip}\n\"\"\""
            ),
            Self::PureQa => String::new(),
        }
    }
}

/// Conservative guard so copied API keys, tokens, JWTs, or private keys are never forwarded silently.
pub fn looks_sensitive(text: &str) -> bool {
    let t = text.trim();
    if t.is_empty() {
        return false;
    }
    const PREFIXES: &[&str] = &[
        "sk-",
        "sk_live_",
        "sk_test_",
        "ghp_",
        "gho_",
        "github_pat_",
        "AKIA",
        "ASIA",
        "AIza",
        "xoxb-",
        "xoxp-",
        "Bearer ",
        "BEGIN PRIVATE KEY",
        "BEGIN RSA PRIVATE KEY",
        "BEGIN OPENSSH PRIVATE KEY",
        "BEGIN EC PRIVATE KEY",
    ];
    if PREFIXES.iter().any(|p| t.contains(p)) {
        return true;
    }
    // JWT shape: eyJ... . ... . ...
    if t.starts_with("eyJ") && t.split('.').count() == 3 && !t.chars().any(char::is_whitespace) {
        return true;
    }
    // Single dense high-entropy ASCII token (>= 32 chars, no spaces/URLs, mixed upper+lower+digit)
    let len = t.len();
    if len >= 32
        && t.is_ascii()
        && !t.chars().any(char::is_whitespace)
        && !t.contains("://")
        && !t.contains('/')
        && t.chars().any(|c| c.is_ascii_uppercase())
        && t.chars().any(|c| c.is_ascii_lowercase())
        && t.chars().any(|c| c.is_ascii_digit())
    {
        return true;
    }
    false
}

/// Read plain UTF-16 text from the Windows clipboard without modifying clipboard contents or focus.
pub fn read_clipboard_safe() -> Option<String> {
    const CF_UNICODETEXT: u32 = 13;
    unsafe {
        OpenClipboard(None).ok()?;
        let read = || {
            let data = HGLOBAL(GetClipboardData(CF_UNICODETEXT).ok()?.0);
            let p = GlobalLock(data).cast::<u16>();
            if p.is_null() {
                return None;
            }
            let n = (0..MAX_CLIPBOARD_UTF16).take_while(|i| *p.add(*i) != 0).count();
            let s = String::from_utf16_lossy(std::slice::from_raw_parts(p, n));
            let _ = GlobalUnlock(data);
            Some(s.trim().to_string())
        };
        let raw = read();
        let _ = CloseClipboard();
        let s = raw?;
        let chars = s.chars().count();
        if !(MIN_CLIPBOARD_CHARS..=MAX_CLIPBOARD_CHARS).contains(&chars) || looks_sensitive(&s) {
            return None;
        }
        Some(s)
    }
}

fn has_hard_screen_cue(text: &str) -> bool {
    let lower = text.to_lowercase();
    const ZH_SCREEN: &[&str] = &[
        "屏幕", "画面", "截图", "图片", "照片", "颜色", "长什么", "什么样",
        "写了什么", "显示", "标注", "画个", "画一", "圈出", "指一下", "箭头",
        "哪里", "在哪", "找一下", "找找", "视频", "页面", "网页", "窗口",
        "桌面", "文件", "文件夹", "点一下", "点击", "双击", "右键", "打开",
        "关闭", "关掉", "上面", "下面", "左边", "右边", "这个按钮", "那个按钮",
    ];
    const EN_SCREEN: &[&str] = &[
        "screen", "screenshot", "image", "photo", "picture", "color", "click",
        "open ", "close ", "window", "desktop", "folder", "draw", "circle",
        "arrow", "highlight", "above", "below", "button", "icon", "page",
    ];
    ZH_SCREEN.iter().any(|k| text.contains(k)) || EN_SCREEN.iter().any(|k| lower.contains(k))
}

fn has_ui_or_deictic_cue(text: &str) -> bool {
    if has_hard_screen_cue(text) {
        return true;
    }
    let lower = text.to_lowercase();
    const ZH_UI: &[&str] = &[
        "看看", "看一下", "看下", "看一看", "帮我看", "给我看", "读一下",
        "点击", "点一下", "点这个", "点那个", "点开这", "点开那", "点选",
        "按下", "按一下", "按键", "快捷键", "切到", "切换",
        "拖动", "拖拽", "拖到", "滑动", "滚动", "往下滚", "往上滚", "向下滚", "向上滚",
        "搜索", "搜一下", "帮我搜", "输入", "打字", "填写", "填入", "填一下", "填到",
        "发送", "保存", "新建", "删除", "删掉", "下载", "安装", "卸载",
        "静音", "暂停", "播放", "最大化", "最小化", "复制", "粘贴", "撤销", "重做", "全选", "刷新",
        "电脑", "文档", "软件", "应用", "当前", "刚才", "这里", "那里", "这边", "那边",
        "这段", "这个", "那个", "这页", "那页", "这篇", "这句", "这些", "那些", "帮我操作", "替我",
    ];
    let zh_start_action = text.starts_with(['点', '按']);
    const EN_UI: &[&str] = &[
        "look", "see ", "press ", "type ", "scroll", "file", "this ", "that ",
        "here", "there", "current", "copy", "paste", "undo", "redo", "save",
        "delete", "install", "download", "play", "pause", "mute",
    ];
    zh_start_action || ZH_UI.iter().any(|k| text.contains(k)) || EN_UI.iter().any(|k| lower.contains(k))
}

fn explicit_clipboard_cue(text: &str) -> bool {
    let lower = text.to_lowercase();
    const ZH: &[&str] = &["剪贴板", "剪切板", "粘贴板", "刚复制", "复制的"];
    const EN: &[&str] = &["clipboard", "copied text", "what i copied"];
    ZH.iter().any(|k| text.contains(k)) || EN.iter().any(|k| lower.contains(k))
}

fn text_transform_cue(text: &str) -> bool {
    let lower = text.to_lowercase();
    const ZH: &[&str] = &[
        "翻译", "润色", "改写", "重写", "总结", "概括", "提炼", "缩写", "扩写",
        "校对", "纠错", "改病句", "改通顺", "改成", "解释这段", "解释一下这段",
    ];
    const EN: &[&str] = &[
        "translate", "polish", "rewrite", "summarize", "proofread", "paraphrase", "explain this",
    ];
    ZH.iter().any(|k| text.contains(k)) || EN.iter().any(|k| lower.contains(k))
}

fn has_inline_payload(text: &str) -> bool {
    text.contains([':', '：', '"', '“', '「'])
        || text.contains("怎么说")
        || text.contains("是什么意思")
        || text.contains("是什么")
}

fn is_pure_qa(text: &str) -> bool {
    let t = text.trim();
    let chars = t.chars().count();
    if !(4..=120).contains(&chars) || t.contains('\n') || has_ui_or_deictic_cue(t) {
        return false;
    }
    let lower = t.to_lowercase();
    const ZH_QA: &[&str] = &[
        "是什么", "什么是", "为什么", "为何", "怎么算", "怎么写", "怎么念", "怎么读",
        "怎么说", "有哪些", "有什么区别", "区别是什么", "原理", "公式", "等于几",
        "等于多少", "计算一下", "帮我算", "写一段", "写一首", "写个", "帮我写",
        "起个名", "推荐几个", "介绍一下", "科普一下", "解释一下", "翻译成",
        "英文怎么", "英语怎么", "中文怎么", "的意思",
    ];
    const EN_QA: &[&str] = &[
        "what is ", "what are ", "why is ", "why does ", "how do ", "how to ",
        "difference between", "formula", "write a ", "translate ", "explain ",
        "calculate ", "convert ",
    ];
    ZH_QA.iter().any(|k| t.contains(k)) || EN_QA.iter().any(|k| lower.contains(k))
}

/// Classify whether this Eco turn can safely omit the screenshot via clipboard context or pure Q&A.
pub fn classify(
    eco: bool,
    can_look_closer: bool,
    allow_fast: bool,
    steps: usize,
    user_text: &str,
    read_clip: impl FnOnce() -> Option<String>,
) -> Option<FastText> {
    if !eco || !can_look_closer || !allow_fast || steps > 0 {
        return None;
    }
    let t = user_text.trim();
    if t.is_empty() || has_hard_screen_cue(t) {
        return None;
    }
    let explicit_clip = explicit_clipboard_cue(t);
    let implicit_clip = !explicit_clip
        && t.chars().count() <= 32
        && text_transform_cue(t)
        && !has_inline_payload(t);
    if explicit_clip || implicit_clip {
        if let Some(clip) = read_clip() {
            return Some(FastText::Clipboard(clip));
        }
        // Empty or sensitive clipboard -> fall back to screenshot if implicit, or screenshot for explicit too
        return None;
    }
    if is_pure_qa(t) {
        return Some(FastText::PureQa);
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sensitive_clipboard_strings_are_blocked() {
        let fake_sk = ["sk", "-demo-not-a-real-key"].concat();
        let fake_gh = ["ghp", "_demo_fixture_token"].concat();
        let fake_jwt = ["eyJ", "hbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig12345"].concat();
        assert!(looks_sensitive(&fake_sk));
        assert!(looks_sensitive(&fake_gh));
        assert!(looks_sensitive(&fake_jwt));
        assert!(looks_sensitive("-----BEGIN PRIVATE KEY-----\nMIIE..."));
        assert!(looks_sensitive("AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"));
        assert!(!looks_sensitive("Hello world, this is a normal sentence to translate."));
        assert!(!looks_sensitive("https://github.com/ljiajie631-lee/Sona"));
        assert!(!looks_sensitive("正态分布的方差公式"));
    }

    #[test]
    fn clipboard_fast_path_activates_for_text_tasks_and_falls_back_when_empty() {
        let clip = || Some("Latency improved by 42% in Eco mode.".to_string());
        assert_eq!(
            classify(true, true, true, 0, "帮我翻译一下", clip),
            Some(FastText::Clipboard("Latency improved by 42% in Eco mode.".into()))
        );
        assert_eq!(
            classify(true, true, true, 0, "把剪贴板里的文字润色一下", clip),
            Some(FastText::Clipboard("Latency improved by 42% in Eco mode.".into()))
        );
        assert_eq!(classify(true, true, true, 0, "帮我翻译一下", || None), None);
        // Screen-targeted translation still takes a screenshot
        assert_eq!(classify(true, true, true, 0, "翻译一下屏幕上这段话", clip), None);
        // Inline payload uses PureQa instead of injecting unrelated clipboard
        assert_eq!(classify(true, true, true, 0, "翻译成英文：今天下午三点开会", clip), Some(FastText::PureQa));
    }

    #[test]
    fn pure_qa_skips_screenshot_while_rejecting_screen_or_desktop_commands() {
        let no_clip = || None;
        assert_eq!(classify(true, true, true, 0, "正态分布的方差公式是什么", no_clip), Some(FastText::PureQa));
        assert_eq!(classify(true, true, true, 0, "Python的优缺点有哪些", no_clip), Some(FastText::PureQa));
        assert_eq!(classify(true, true, true, 0, "Python里list和tuple有什么区别", no_clip), Some(FastText::PureQa));
        assert_eq!(classify(true, true, true, 0, "帮我写一段简短的请假说明", no_clip), Some(FastText::PureQa));
        assert_eq!(classify(true, true, true, 0, "what is the difference between TCP and UDP?", no_clip), Some(FastText::PureQa));

        // Never intercept desktop / visual / deictic commands
        assert_eq!(classify(true, true, true, 0, "帮我看看屏幕上这个公式是什么", no_clip), None);
        assert_eq!(classify(true, true, true, 0, "点一下设置按钮", no_clip), None);
        assert_eq!(classify(true, true, true, 0, "打开记事本写一段话", no_clip), None);
        assert_eq!(classify(true, true, true, 0, "解释一下这里为什么报错", no_clip), None);
        assert_eq!(classify(false, true, true, 0, "正态分布的方差公式是什么", no_clip), None);
        assert_eq!(classify(true, true, true, 1, "正态分布的方差公式是什么", no_clip), None);
    }
}
