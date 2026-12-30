//! The names of the programs in the start menu, so that a model that only hears the user can say which of them to open.
use anyhow::{Context, Result};
use std::sync::OnceLock;
use windows::Win32::System::Com::{COINIT_APARTMENTTHREADED, CoInitializeEx, CoTaskMemFree, CoUninitialize};
use windows::Win32::UI::Shell::{
    BHID_EnumItems, FOLDERID_AppsFolder, IEnumShellItems, IShellItem, KF_FLAG_DEFAULT, SHGetKnownFolderItem, SIGDN, SIGDN_NORMALDISPLAY, SIGDN_PARENTRELATIVEPARSING,
};
use windows::core::PWSTR;

/// A question with choices takes 255 of them at most, and one of them is "none".
pub const MOST: usize = 254;

/// Read once at the start. It takes a few milliseconds up to a second, depending on how much is installed.
pub fn programs() -> Result<Vec<String>> {
    Ok(only_programs(load_entries()?))
}

fn load_entries() -> Result<Vec<(String, String)>> {
    // the shell wants a thread of its own kind, and ours are of another one
    let all = std::thread::spawn(|| unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()?;
        let all = entries();
        CoUninitialize();
        all
    });
    all.join().ok().context("读取开始菜单失败")?
}

/// Cached `(display_name, aumid_parsing_name)` of launchable Windows Start Menu apps.
fn installed_apps() -> &'static [(String, String)] {
    static CACHE: OnceLock<Vec<(String, String)>> = OnceLock::new();
    CACHE.get_or_init(|| load_entries().map(launchable_programs).unwrap_or_default())
}

fn launchable_programs(all: Vec<(String, String)>) -> Vec<(String, String)> {
    const PAPERS: [&str; 9] = [".html", ".htm", ".pdf", ".txt", ".chm", ".url", ".rtf", ".md", ".hlp"];
    const WORDS: [&str; 11] = ["uninstall", "卸载", "documentation", " docs", "manual", "readme", "release notes", "faq", " website", "用户手册", "帮助文档"];
    let mut out: Vec<(String, String)> = vec![];
    for (name, what) in all {
        let (name, what) = (name.trim(), what.trim());
        let (n, w) = (name.to_lowercase(), what.to_lowercase());
        let safe_id = !what.is_empty() && !what.contains(['"', ';', '|', '&', '\r', '\n', '%']);
        let program = safe_id && !w.starts_with("http") && !PAPERS.iter().any(|p| w.ends_with(p)) && !w.contains("unins") && !WORDS.iter().any(|p| n.contains(p));
        if program && !name.is_empty() && !out.iter().any(|o| o.0.eq_ignore_ascii_case(name)) {
            out.push((name.into(), what.into()));
        }
    }
    out.truncate(MOST);
    out
}

fn norm_app(s: &str) -> String {
    s.chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect()
}

fn alias_candidates(q: &str) -> Vec<&str> {
    match q {
        "微信" | "wechat" => vec!["微信", "wechat"],
        "chrome" | "谷歌" | "谷歌浏览器" | "googlechrome" => vec!["google chrome", "chrome"],
        "edge" | "微软浏览器" => vec!["microsoft edge", "edge"],
        "vscode" | "visualstudiocode" => vec!["visual studio code", "vscode"],
        "网易云" | "网易云音乐" => vec!["网易云音乐"],
        "qq音乐" => vec!["qq音乐"],
        "飞书" | "feishu" | "lark" => vec!["飞书", "lark"],
        "钉钉" | "dingtalk" => vec!["钉钉", "dingtalk"],
        "wps" => vec!["wps office", "wps"],
        "终端" | "terminal" => vec!["终端", "windows terminal", "terminal"],
        "steam" => vec!["steam"],
        "spotify" => vec!["spotify"],
        "微信开发者工具" => vec!["微信开发者工具"],
        _ => vec![q],
    }
}

/// Match a short single-app query unambiguously against `(display_name, aumid)` entries.
pub fn match_app<'a>(query: &str, apps: &'a [(String, String)]) -> Option<(&'a str, &'a str)> {
    let raw = query.trim();
    if raw.is_empty() || raw.chars().count() > 28 {
        return None;
    }
    let lower = raw.to_lowercase();
    if lower.contains("http") || lower.contains("://") || raw.contains(['\\', '/', ';', '&', '|', '?', '？', ',', '，', '。', '\n', '\r']) {
        return None;
    }
    if ["然后", "并且", "并", "再", "之后", " and ", " then "].iter().any(|c| lower.contains(c)) {
        return None;
    }
    let nq = norm_app(raw);
    if nq.is_empty() || (nq.is_ascii() && nq.len() < 2) {
        return None;
    }
    let cands: Vec<String> = alias_candidates(&nq).into_iter().map(norm_app).collect();
    // 1. Exact normalized match wins immediately
    for cand in &cands {
        if let Some((name, id)) = apps.iter().find(|(n, _)| norm_app(n) == *cand) {
            return Some((name.as_str(), id.as_str()));
        }
    }
    // 2. Unambiguous unique substring match (only if exactly one app matches)
    let mut hits: Vec<(&str, &str)> = vec![];
    for (name, id) in apps {
        let nn = norm_app(name);
        if cands.iter().any(|c| nn.contains(c.as_str())) {
            hits.push((name.as_str(), id.as_str()));
        }
    }
    (hits.len() == 1).then(|| hits[0])
}

/// Look up an installed Start Menu app on this PC for zero-token local launching.
pub fn find_installed_static(query: &str) -> Option<(&'static str, &'static str)> {
    match_app(query, installed_apps())
}

/// Everything in the start menu: what it is called, and what it stands for.
unsafe fn entries() -> Result<Vec<(String, String)>> {
    unsafe {
        let folder: IShellItem = SHGetKnownFolderItem(&FOLDERID_AppsFolder, KF_FLAG_DEFAULT, None)?;
        let list: IEnumShellItems = folder.BindToHandler(None, &BHID_EnumItems)?;
        let (mut out, mut next) = (vec![], [None]);
        // at the end it says "false", which is no error, and gives nothing
        while list.Next(&mut next, None).is_ok() {
            let Some(item) = next[0].take() else { break };
            out.push((name(&item, SIGDN_NORMALDISPLAY)?, name(&item, SIGDN_PARENTRELATIVEPARSING).unwrap_or_default()));
        }
        Ok(out)
    }
}

unsafe fn name(item: &IShellItem, kind: SIGDN) -> Result<String> {
    unsafe {
        let p: PWSTR = item.GetDisplayName(kind)?;
        let s = p.to_string();
        CoTaskMemFree(Some(p.0 as _));
        Ok(s?)
    }
}

/// Without what nobody asks for by voice: web pages, papers, and what removes a program. Each name once, for one has to be enough to find it.
fn only_programs(all: Vec<(String, String)>) -> Vec<String> {
    const PAPERS: [&str; 9] = [".html", ".htm", ".pdf", ".txt", ".chm", ".url", ".rtf", ".md", ".hlp"];
    const WORDS: [&str; 11] = ["uninstall", "卸载", "documentation", " docs", "manual", "readme", "release notes", "faq", " website", "用户手册", "帮助文档"];
    let mut out: Vec<String> = vec![];
    for (name, what) in all {
        let (name, n, w) = (name.trim(), name.to_lowercase(), what.to_lowercase());
        let program = !w.starts_with("http") && !PAPERS.iter().any(|p| w.ends_with(p)) && !w.contains("unins") && !WORDS.iter().any(|p| n.contains(p));
        if program && !name.is_empty() && !out.iter().any(|o| o.eq_ignore_ascii_case(name)) {
            out.push(name.into());
        }
    }
    out.truncate(MOST);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn papers_and_uninstallers_are_no_programs() {
        let e = |n: &str, w: &str| (n.to_string(), w.to_string());
        let all = vec![
            e("记事本", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"), e("Google Chrome", "Chrome"), e("ChatGPT", "a"), e("ChatGPT ", "b"), e("Counter-Strike 2", "steam://rungameid/730"),
            e("获取帮助", "Microsoft.GetHelp_8wekyb3d8bbwe!App"), e("Node.js website", "https://nodejs.org/"), e("ReadMe", "{7C5A40EF}\\Afterburner\\Doc\\ReadMe.pdf"),
            e("卸载某输入法", "x"), e("三角洲行动", "{6D8}\\launcher.exe"), e("Uninstall Telegram", "unins000.exe"), e("用户手册 (PDF, English)", "a.pdf"),
        ];
        assert_eq!(only_programs(all), ["记事本", "Google Chrome", "ChatGPT", "Counter-Strike 2", "获取帮助", "三角洲行动"]);
        assert_eq!(only_programs((0..400).map(|i| e(&format!("程序 {i}"), "x")).collect()).len(), MOST);
    }

    #[test]
    fn match_app_resolves_aliases_and_rejects_ambiguous_or_compound_queries() {
        let apps = vec![
            ("Google Chrome".into(), "ChromeAUMID".into()),
            ("Microsoft Edge".into(), "MSEdge".into()),
            ("Visual Studio Code".into(), "VSCode".into()),
            ("微信".into(), "WeChatAUMID".into()),
            ("WPS Office".into(), "WPSAUMID".into()),
            ("Word".into(), "WordAUMID".into()),
            ("WordPad".into(), "WordPadAUMID".into()),
        ];
        assert_eq!(match_app("chrome", &apps), Some(("Google Chrome", "ChromeAUMID")));
        assert_eq!(match_app("VS Code", &apps), Some(("Visual Studio Code", "VSCode")));
        assert_eq!(match_app("微信", &apps), Some(("微信", "WeChatAUMID")));
        assert_eq!(match_app("WPS", &apps), Some(("WPS Office", "WPSAUMID")));
        // Exact beats prefix ("Word" matches "Word", not ambiguous with "WordPad")
        assert_eq!(match_app("Word", &apps), Some(("Word", "WordAUMID")));
        // Ambiguous or unsafe queries return None
        assert_eq!(match_app("Wor", &apps), None);
        assert_eq!(match_app("微信然后发消息", &apps), None);
        assert_eq!(match_app("https://example.com", &apps), None);
    }

    #[test]
    fn this_pc_has_some() {
        let all = programs().unwrap();
        // how many, not which ones: that is nobody's business
        println!("{} programs", all.len());
        assert!(!all.is_empty() && all.len() <= MOST);
    }
}
