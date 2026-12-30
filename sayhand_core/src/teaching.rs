//! Explicit demonstrations. Never persist pointer coordinates, keystrokes, screenshots or window titles.
use super::*;
use crate::{ui, uia};
use std::{
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        mpsc::{self, SyncSender},
    },
    thread,
    time::{Duration, Instant},
};
use windows::Win32::{
    Foundation::{HWND, POINT},
    System::Com::*,
    UI::{Accessibility::*, WindowsAndMessaging::*},
};

#[derive(Clone, Serialize, Deserialize)]
pub(super) struct Skill {
    pub(super) name: String,
    app: [u8; 32],
    steps: Vec<Action>,
    runs: u32,
    revision: u32,
}
#[derive(Clone, Serialize, Deserialize)]
struct Action {
    role: String,
    label: String,
    before: [u8; 32],
    after: [u8; 32],
}
type State = [u8; 32];

fn allowed(role: &str, s: &str) -> bool {
    if !safe(s) || s.chars().count() > 32 || s.contains(['@', '/', '\\', '…']) {
        return false;
    }
    let s = s.to_lowercase();
    if [
        "删除", "发送", "付款", "授权", "购买", "提交", "清空", "退出", "登录", "密码", "隐私",
        "确认", "重置", "卸载", "支付", "安装", "账户", "账号", "发布", "转账", "下载", "运行",
        "上传", "delete", "send", "submit", "pay", "buy", "remove", "account", "password",
        "install", "confirm", "reset", "sign in", "transfer",
    ]
    .iter()
    .any(|x| s.contains(x))
    {
        return false;
    }
    role == "Tab"
        || (role == "Btn"
            && [
                "主页",
                "首页",
                "设置",
                "外观",
                "显示",
                "查看",
                "预览",
                "详细信息",
                "详情",
                "关于",
                "帮助",
                "返回",
                "后退",
                "前进",
                "上一页",
                "下一页",
                "展开",
                "折叠",
                "更多",
                "菜单",
                "导航",
                "刷新",
                "放大",
                "缩小",
                "历史记录",
                "工具",
                "选项",
                "筛选",
                "排序",
                "列表",
                "视图",
                "概览",
                "常规",
                "主题",
                "home",
                "settings",
                "appearance",
                "display",
                "view",
                "preview",
                "details",
                "about",
                "help",
                "back",
                "forward",
                "previous page",
                "next page",
                "expand",
                "collapse",
                "more",
                "menu",
                "navigation",
                "refresh",
                "zoom in",
                "zoom out",
                "history",
                "tools",
                "options",
                "filter",
                "sort",
                "list",
                "overview",
                "general",
                "themes",
            ]
            .contains(&s.as_str()))
}
fn state(s: &uia::Snapshot) -> Result<State> {
    ensure!(!s.capped && !s.controls.is_empty(), "控件列表不完整");
    let mut labels: Vec<_> = s
        .controls
        .iter()
        .filter(|c| c.role != "Input" && !c.name.is_empty())
        .map(|c| (c.role, c.name.as_str()))
        .collect();
    ensure!(!labels.is_empty(), "没有可复核的控件");
    labels.sort_unstable();
    Ok(crate::wincrypt::sha256(&serde_json::to_vec(&labels)?))
}
fn unique<'a>(s: &'a uia::Snapshot, role: &str, name: &str) -> Result<&'a uia::Control> {
    ensure!(allowed(role, name), "只支持安全导航按钮和标签页");
    let mut targets = s
        .controls
        .iter()
        .filter(|c| c.role == role && c.name == name);
    let first = targets.next().context("找不到示范控件")?;
    ensure!(targets.next().is_none(), "存在同名控件");
    Ok(first)
}
fn learn(steps: &mut Vec<Action>, s: &uia::Snapshot, x: i32, y: i32, after: State) -> Result<()> {
    let before = state(s)?;
    ensure!(before != after, "未观察到页面变化");
    let mut hits = s.controls.iter().filter(|c| {
        let [l, t, r, b] = c.rect;
        x >= l && x < r && y >= t && y < b
    });
    let target = hits.next().context("点击位置没有可识别控件")?;
    ensure!(hits.next().is_none(), "控件重叠");
    unique(s, target.role, &target.name)?;
    ensure!(
        steps.last().is_none_or(|a| a.after == before),
        "出现未示范的页面变化"
    );
    // Returning to an earlier state removes the detour, including the back action.
    if let Some(i) = steps.iter().position(|a| a.before == after) {
        steps.truncate(i);
        return Ok(());
    }
    ensure!(steps.len() < 16, "示范超过 16 步");
    steps.push(Action {
        role: target.role.into(),
        label: target.name.clone(),
        before,
        after,
    });
    Ok(())
}
fn validate(steps: &[Action]) -> Result<()> {
    ensure!((1..=16).contains(&steps.len()), "没有形成有效流程");
    ensure!(
        steps
            .iter()
            .all(|a| allowed(&a.role, &a.label) && a.before != a.after)
            && steps.windows(2).all(|p| p[0].after == p[1].before),
        "流程验证未通过"
    );
    Ok(())
}
static ARMED: AtomicBool = AtomicBool::new(false);
static AGENT_BUSY: AtomicBool = AtomicBool::new(false);
pub(crate) fn set_agent_busy(busy: bool) {
    AGENT_BUSY.store(busy, Ordering::Release);
}
pub(crate) fn agent_busy() -> bool {
    AGENT_BUSY.load(Ordering::Acquire)
}
pub(crate) fn takeover() {
    if ARMED.load(Ordering::Acquire) {
        cancel()
    }
}
struct ComGuard(bool);
impl ComGuard {
    fn init() -> Result<Self> {
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        ensure!(hr.is_ok(), "COM 初始化失败: {hr:?}");
        Ok(Self(true))
    }
}
impl Drop for ComGuard {
    fn drop(&mut self) {
        if self.0 {
            unsafe { CoUninitialize() };
        }
    }
}
fn clean_name(s: &str) -> String {
    s.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .replace('"', "'")
}
static BUSY: AtomicBool = AtomicBool::new(false);
static CANCEL_GEN: AtomicU64 = AtomicU64::new(0);
static CLICKS: Mutex<Option<SyncSender<(i32, i32)>>> = Mutex::new(None);
pub(crate) fn busy() -> bool {
    BUSY.load(Ordering::Acquire)
}
pub(crate) fn cancel() {
    CANCEL_GEN.fetch_add(1, Ordering::AcqRel);
}
fn cancel_gen() -> u64 {
    CANCEL_GEN.load(Ordering::Acquire)
}
fn canceled(epoch: u64) -> bool {
    CANCEL_GEN.load(Ordering::Acquire) != epoch
}
pub(crate) fn click(x: i32, y: i32) {
    if !busy() || !ARMED.load(Ordering::Acquire) {
        return;
    }
    if let Ok(tx) = CLICKS.try_lock()
        && let Some(tx) = tx.as_ref()
        && tx.try_send((x, y)).is_ok()
    {
        return;
    }
    cancel()
}
struct Guard;
impl Drop for Guard {
    fn drop(&mut self) {
        *CLICKS.lock().unwrap() = None;
        ARMED.store(false, Ordering::Release);
        BUSY.store(false, Ordering::Release);
    }
}
fn foreground() -> HWND {
    unsafe { GetForegroundWindow() }
}
fn check(h: HWND, epoch: u64) -> Result<()> {
    ensure!(!canceled(epoch), "用户已接管");
    ensure!(foreground() == h, "目标窗口已切换");
    Ok(())
}
fn identity(h: HWND) -> Result<State> {
    let path = crate::input::program_of(h);
    ensure!(
        !path.is_empty() && !path.ends_with(r"\sayhand.exe") && !path.ends_with(r"\sona.exe"),
        "请先切换到目标应用"
    );
    let mut buf = [0u16; 128];
    let n = unsafe { GetClassNameW(h, &mut buf) };
    ensure!(n > 0, "窗口类型不可用");
    Ok(crate::wincrypt::sha256(
        format!("{path}|{}", String::from_utf16_lossy(&buf[..n as usize])).as_bytes(),
    ))
}
fn snapshot(h: HWND, epoch: u64) -> Result<uia::Snapshot> {
    check(h, epoch)?;
    let s = uia::scan_foreground([-65536, -65536, 131072, 131072]);
    ensure!(s.hwnd == h.0 as isize, "无法读取目标窗口");
    state(&s)?;
    check(h, epoch)?;
    Ok(s)
}
fn settle(h: HWND, previous: Option<State>, epoch: u64) -> Result<uia::Snapshot> {
    let start = Instant::now();
    let mut last = None;
    while start.elapsed() < Duration::from_secs(3) {
        check(h, epoch)?;
        if let Ok(s) = snapshot(h, epoch) {
            let key = state(&s)?;
            if Some(key) != previous && last == Some(key) {
                return Ok(s);
            }
            last = Some(key);
        } else {
            last = None
        }
        thread::sleep(Duration::from_millis(120));
    }
    anyhow::bail!("没有可验证的稳定页面变化")
}
fn demonstrate(h: HWND, name: String, app: State, epoch: u64) -> Result<Skill> {
    let (tx, rx) = mpsc::sync_channel(1);
    let mut page = settle(h, None, epoch)?;
    *CLICKS.lock().unwrap() = Some(tx);
    check(h, epoch)?;
    ARMED.store(true, Ordering::Release);
    ui::note("开始示范 · 逐步点击，停 5 秒自动生成，Esc 取消");
    let start = Instant::now();
    let mut idle = Instant::now();
    let mut steps = vec![];
    loop {
        check(h, epoch)?;
        ensure!(start.elapsed() < Duration::from_secs(120), "示范超时");
        if let Ok((x, y)) = rx.recv_timeout(Duration::from_millis(60)) {
            let next = settle(h, Some(state(&page)?), epoch)?;
            ensure!(rx.try_recv().is_err(), "点击太快，请等待页面稳定");
            learn(&mut steps, &page, x, y, state(&next)?)?;
            page = next;
            idle = Instant::now();
            ui::note(&format!("已识别 {} 步 · 可继续点击", steps.len()));
        } else if !steps.is_empty() && idle.elapsed() > Duration::from_secs(5) {
            break;
        }
    }
    // Any subsequent click during final verification counts as takeover.
    *CLICKS.lock().unwrap() = None;
    validate(&steps)?;
    ensure!(
        state(&settle(h, None, epoch)?)? == steps.last().unwrap().after,
        "结束页已变化"
    );
    Ok(Skill {
        name,
        app,
        steps,
        runs: 0,
        revision: 1,
    })
}
fn invoke(auto: &IUIAutomation, h: HWND, c: &uia::Control, epoch: u64) -> Result<()> {
    let [l, t, r, b] = c.rect;
    let pt = POINT {
        x: (l + r) / 2,
        y: (t + b) / 2,
    };
    unsafe {
        let e = auto.ElementFromPoint(pt)?;
        let mut pid = 0;
        GetWindowThreadProcessId(h, Some(&mut pid));
        ensure!(
            pid != 0
                && e.CurrentProcessId()? == pid as i32
                && !e.CurrentIsPassword()?.as_bool()
                && e.CurrentIsEnabled()?.as_bool()
                && !e.CurrentIsOffscreen()?.as_bool(),
            "控件已不可用"
        );
        ensure!(
            clean_name(&String::from_utf16_lossy(&e.CurrentName()?)) == c.name
                && allowed(c.role, &c.name),
            "控件名称变化"
        );
        let ty = e.CurrentControlType()?;
        if c.role == "Btn" && ty == UIA_ButtonControlTypeId {
            let p: IUIAutomationInvokePattern = e.GetCurrentPatternAs(UIA_InvokePatternId)?;
            check(h, epoch)?;
            p.Invoke()?;
        } else if c.role == "Tab" && ty == UIA_TabItemControlTypeId {
            let p: IUIAutomationSelectionItemPattern =
                e.GetCurrentPatternAs(UIA_SelectionItemPatternId)?;
            check(h, epoch)?;
            p.Select()?;
        } else {
            anyhow::bail!("控件类型变化")
        }
    }
    Ok(())
}
fn replay(h: HWND, skill: &Skill, epoch: u64) -> Result<()> {
    validate(&skill.steps)?;
    ensure!(identity(h)? == skill.app, "应用与示范不一致");
    let _com = ComGuard::init()?;
    let auto: IUIAutomation =
        unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)? };
    let mut page = settle(h, None, epoch)?;
    for (i, a) in skill.steps.iter().enumerate() {
        ensure!(state(&page)? == a.before, "第 {} 步起始页不匹配", i + 1);
        let c = unique(&page, &a.role, &a.label)?;
        invoke(&auto, h, c, epoch).context("无法安全调用控件")?;
        page = settle(h, Some(a.before), epoch)?;
        ensure!(state(&page)? == a.after, "第 {} 步结果不符，已停止", i + 1);
    }
    Ok(())
}

impl Memory {
    fn save_demo(&self, mut skill: Skill, correct: bool, run_epoch: Option<u64>) -> Result<()> {
        validate(&skill.steps)?;
        self.vault(|v| {
            if let Some(epoch) = run_epoch {
                ensure!(!canceled(epoch), "用户已接管");
            }
            if let Some(old) = v.skills.iter_mut().find(|x| x.name == skill.name) {
                ensure!(correct && old.app == skill.app, "同名技能已存在或应用不同");
                skill.revision = old.revision.saturating_add(1);
                skill.runs = 0;
                *old = skill;
            } else {
                ensure!(!correct && v.skills.len() < 32, "找不到待纠正技能或已满");
                v.skills.push(skill);
            }
            Ok(true)
        })?;
        Ok(())
    }
    fn execute_skill(&self, op: &str, name: &str, epoch: u64) -> Result<String> {
        let existing = self
            .vault(|_| Ok(false))?
            .skills
            .into_iter()
            .find(|x| x.name == name);
        ensure!(
            (op == "teach") == existing.is_none(),
            "技能名已存在或未找到，请检查名称"
        );
        ui::note("3 秒内切到示范应用的起始页 · Esc 取消");
        for _ in 0..30 {
            ensure!(!canceled(epoch), "用户已接管");
            thread::sleep(Duration::from_millis(100));
        }
        let h = foreground();
        check(h, epoch)?;
        let app = identity(h)?;
        if let Some(old) = &existing {
            ensure!(old.app == app, "请切换到示范应用")
        }
        if op == "runSkill" {
            let skill = existing.context("找不到技能")?;
            ARMED.store(true, Ordering::Release);
            replay(h, &skill, epoch)?;
            self.vault(|v| {
                ensure!(!canceled(epoch), "用户已接管");
                let s = v
                    .skills
                    .iter_mut()
                    .find(|s| s.name == name && s.revision == skill.revision)
                    .context("技能已变化")?;
                s.runs = s.runs.saturating_add(1);
                Ok(true)
            })?;
            Ok(format!(
                "技能「{name}」已完成，{} 步页面验证均通过",
                skill.steps.len()
            ))
        } else {
            let skill = demonstrate(h, name.into(), app, epoch)?;
            let n = skill.steps.len();
            check(h, epoch)?;
            self.save_demo(skill, op == "correct", Some(epoch))?;
            Ok(format!(
                "「{name}」已生成 {n} 步 · 页面校验通过，待首次回放"
            ))
        }
    }
    pub(crate) fn skill_command(&self, op: &str, name: &str) -> Result<()> {
        let name = name.trim();
        ensure!(
            matches!(op, "teach" | "correct" | "runSkill")
                && safe(name)
                && (2..=30).contains(&name.chars().count()),
            "技能名限 2–30 字"
        );
        ensure!(!agent_busy(), "请等当前操作结束并开启执行后再使用技能");
        let skills = self.vault(|_| Ok(false))?.skills;
        let exists = skills.iter().any(|x| x.name == name);
        if op == "teach" {
            ensure!(!exists, "同名技能已存在，请换个名称或使用纠正示范");
            ensure!(skills.len() < 32, "最多保存 32 个技能，请先清理");
        } else {
            ensure!(exists, "找不到该技能，请检查名称");
        }
        ensure!(
            BUSY.compare_exchange(false, true, Ordering::AcqRel, Ordering::Relaxed)
                .is_ok(),
            "请先结束当前示范或回放"
        );
        let epoch = cancel_gen();
        let (db, op, name, guard) = (self.clone(), op.to_owned(), name.to_owned(), Guard);
        thread::Builder::new()
            .name("sona-skill".into())
            .spawn(move || {
                let _guard = guard;
                match db.execute_skill(&op, &name, epoch) {
                    Ok(msg) => ui::note(&msg),
                    Err(e) => ui::note(&format!("技能已停止 · {e}")),
                }
            })?;
        Ok(())
    }
}
pub(crate) fn command(words: &str) -> Option<(&'static str, &str)> {
    let s = words.trim().trim_end_matches(['。', '！', '!']);
    for (prefix, op) in [
        ("教你技能", "teach"),
        ("纠正技能", "correct"),
        ("运行技能", "runSkill"),
        ("执行技能", "runSkill"),
    ] {
        if let Some(name) = s.strip_prefix(prefix) {
            return Some((op, name.trim_start_matches(['，', ',', '：', ':', ' '])));
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    fn page(name: &str) -> uia::Snapshot {
        uia::Snapshot {
            controls: vec![uia::Control {
                role: "Btn",
                name: name.into(),
                rect: [0, 0, 80, 50],
                focused: false,
            }],
            ..Default::default()
        }
    }
    #[test]
    fn detours_are_removed_and_unverified_actions_refused() -> Result<()> {
        let a = page("设置");
        let b = page("返回");
        let c = page("外观");
        let mut steps = vec![];
        learn(&mut steps, &a, 1, 1, state(&b)?)?;
        learn(&mut steps, &b, 1, 1, state(&a)?)?;
        assert!(steps.is_empty() && validate(&steps).is_err());
        learn(&mut steps, &a, 1, 1, state(&c)?)?;
        validate(&steps)?;
        assert!(learn(&mut steps, &c, 1, 1, state(&c)?).is_err());
        assert!(unique(&page("发送"), "Btn", "发送").is_err());
        let mut duplicate = page("设置");
        duplicate.controls.push(a.controls[0].clone());
        assert!(unique(&duplicate, "Btn", "设置").is_err());
        assert!(!allowed("Input", "设置") && !allowed("Tab", "购买"));
        assert_eq!(
            command("运行技能，检查外观。"),
            Some(("runSkill", "检查外观"))
        );
        assert!(command("不要运行技能检查外观").is_none());
        Ok(())
    }
    #[test]
    fn correction_is_atomic_and_resets_verification() -> Result<()> {
        let dir = std::env::temp_dir().join(format!(
            "sona-skill-{:x}",
            u64::from_le_bytes(crate::wincrypt::random())
        ));
        let db = Memory::at(&dir, 0);
        let mut skill = Skill {
            name: "外观导航".into(),
            app: [1; 32],
            steps: vec![],
            runs: 2,
            revision: 1,
        };
        learn(&mut skill.steps, &page("设置"), 5, 5, state(&page("外观"))?)?;
        db.save_demo(skill.clone(), false, None)?;
        assert!(db.save_demo(skill.clone(), false, None).is_err());
        skill.steps[0].label = "删除".into();
        assert!(db.save_demo(skill.clone(), true, None).is_err());
        assert_eq!(db.panel("list", 0, "")?["data"]["skills"][0]["runs"], 2);
        skill.steps[0].label = "预览".into();
        db.save_demo(skill.clone(), true, None)?;
        let data = db.panel("list", 0, "")?;
        assert_eq!(data["data"]["skills"][0]["revision"], 2);
        assert_eq!(data["data"]["skills"][0]["runs"], 0);
        assert_eq!(data["data"]["skills"][0]["steps"][0]["label"], "预览");
        // A late save after cancel/erase must be refused so erased skills cannot resurrect.
        let epoch = cancel_gen();
        cancel();
        assert!(db.save_demo(skill, true, Some(epoch)).is_err());
        // Agent busy guardrail must block skill_command identically for UI and voice.
        struct ResetBusy;
        impl Drop for ResetBusy {
            fn drop(&mut self) {
                set_agent_busy(false);
            }
        }
        set_agent_busy(true);
        let _reset = ResetBusy;
        assert!(db.skill_command("runSkill", "外观导航").is_err());
        drop(_reset);
        db.panel("deleteSkill", 0, "外观导航")?;
        assert!(db.vault(|_| Ok(false))?.skills.is_empty());
        fs::remove_file(dir.join(FILE))?;
        fs::remove_dir(dir)?;
        Ok(())
    }

    // Launch only with the isolated WinForms fixture. No global mouse injection.
    #[test]
    #[ignore]
    fn isolated_live_demo() -> Result<()> {
        let _ = unsafe {
            windows::Win32::UI::HiDpi::SetProcessDpiAwarenessContext(
                windows::Win32::UI::HiDpi::DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
            )
        };
        let pid = std::env::var("SONA_FIXTURE_PID")?.parse::<u32>()?;
        let h = foreground();
        let mut actual = 0;
        unsafe {
            GetWindowThreadProcessId(h, Some(&mut actual));
        }
        ensure!(pid == actual, "fixture not focused");
        let epoch = cancel_gen();
        ensure!(
            settle(h, None, epoch)?.title == "Sona Skill Fixture",
            "fixture title mismatch"
        );
        let app = identity(h)?;
        let handle = h.0 as isize;
        let _com = ComGuard::init()?;
        let auto: IUIAutomation =
            unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)? };
        let run_demo = |clicks: &[&str]| -> Result<Result<Skill>> {
            let g = cancel_gen();
            BUSY.store(true, Ordering::Release);
            let _guard = Guard;
            let worker = thread::spawn(move || {
                demonstrate(HWND(handle as *mut _), "示范导航".into(), app, g)
            });
            let wait = Instant::now();
            while !ARMED.load(Ordering::Acquire) {
                ensure!(
                    wait.elapsed() < Duration::from_secs(4),
                    "demonstrate did not arm"
                );
                thread::sleep(Duration::from_millis(40));
            }
            for &label in clicks {
                let page = settle(h, None, g)?;
                let c = unique(&page, "Btn", label)?;
                let [l, t, r, b] = c.rect;
                click((l + r) / 2, (t + b) / 2);
                invoke(&auto, h, c, g)?;
                if label != "Refresh" {
                    // Let worker's settle() finish without contending for uia::SCANNER's try_lock.
                    thread::sleep(Duration::from_millis(850));
                }
            }
            Ok(worker.join().unwrap())
        };
        let click_btn = |label: &str| -> Result<()> {
            let g = cancel_gen();
            let page = settle(h, None, g)?;
            let before = state(&page)?;
            let c = unique(&page, "Btn", label)?;
            invoke(&auto, h, c, g)?;
            settle(h, Some(before), g)?;
            Ok(())
        };

        // 1) Unchanged page must be refused on a real UIA window.
        let noop_err = run_demo(&["Refresh"])?.err().context("Refresh should fail")?;
        ensure!(
            noop_err.to_string().contains("没有可验证的稳定页面变化"),
            "unexpected noop error: {noop_err}"
        );
        println!("Refused unchanged page click on Refresh ({noop_err})");

        // 2) Demonstrate v1: Settings -> Appearance, persist, replay, and refuse wrong start.
        let dir = std::env::temp_dir().join(format!(
            "sona-live-skill-{:x}",
            u64::from_le_bytes(crate::wincrypt::random())
        ));
        let db = Memory::at(&dir, 0);
        let v1 = run_demo(&["Settings", "Appearance"])??;
        assert_eq!(v1.steps.len(), 2);
        assert_eq!(
            v1.steps.iter().map(|s| s.label.as_str()).collect::<Vec<_>>(),
            ["Settings", "Appearance"]
        );
        db.save_demo(v1.clone(), false, None)?;
        println!("Learned Settings -> Appearance");
        click_btn("Home")?;
        replay(h, &v1, cancel_gen())?;
        assert!(unique(&snapshot(h, cancel_gen())?, "Btn", "Home").is_ok());
        db.vault(|v| {
            v.skills[0].runs = 1;
            Ok(true)
        })?;
        assert!(replay(h, &v1, cancel_gen()).is_err());
        println!("Verified both transitions and refused wrong start");

        // 3) Live correction: demonstrate v2 (Appearance -> Home), verify runs resets to 0,
        //    old start page is refused, and replay executes the new path.
        click_btn("Home")?;
        click_btn("Settings")?;
        let v2 = run_demo(&["Appearance", "Home"])??;
        assert_eq!(
            v2.steps.iter().map(|s| s.label.as_str()).collect::<Vec<_>>(),
            ["Appearance", "Home"]
        );
        db.save_demo(v2, true, None)?;
        let saved = db.vault(|_| Ok(false))?.skills.remove(0);
        assert_eq!((saved.revision, saved.runs), (2, 0));
        // Currently on Settings (the old v1 start page): corrected v2 must refuse it.
        assert!(replay(h, &saved, cancel_gen()).is_err());
        click_btn("Settings")?;
        replay(h, &saved, cancel_gen())?;
        assert!(unique(&snapshot(h, cancel_gen())?, "Btn", "Settings").is_ok());
        println!("Corrected to v2 Appearance -> Home, reset runs=0, refused old start, and replayed new path");

        let _ = fs::remove_file(dir.join(FILE));
        let _ = fs::remove_dir(dir);
        Ok(())
    }
}
