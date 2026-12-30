//! Fast, time-bounded Windows UI Automation (UIA) foreground control scanner.
//!
//! Runs on a dedicated persistent MTA worker thread so COM initialization happens once
//! and a stalled third-party app can never block the agent beyond `HARD_WAIT_MS`.
//! Produces exact interactive control coordinates mapped into the screenshot space so:
//! Eco can use named controls in place of screenshots. Unknown targets fall back to vision.
use crate::frame::Frame;
use std::collections::VecDeque;
use std::sync::{Mutex, OnceLock, mpsc};
use std::time::{Duration, Instant};
use windows::Win32::Foundation::{HWND, RECT};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoUninitialize};
use windows::Win32::UI::Accessibility::*;
use windows::Win32::UI::WindowsAndMessaging::{GetClassNameW, GetForegroundWindow, GetWindowTextW, GetWindowThreadProcessId};

/// Internal BFS walk budget inside the UIA worker thread.
const WALK_BUDGET_MS: u64 = 55;
/// Hard ceiling the caller waits for the UIA worker thread before moving on.
const HARD_WAIT_MS: u64 = 65;
const MAX_DEPTH: usize = 12;
const MAX_VISITED: usize = 340;
const MAX_CONTROLS: usize = 32;
const MAX_NAME_CHARS: usize = 36;
/// Minimum interactive controls required to trust UIA-only execution without a screenshot.
pub const RICH_THRESHOLD: usize = 4;

/// One interactive UIA control on the foreground window.
#[derive(Clone, Debug, PartialEq)]
pub struct Control {
    pub role: &'static str,
    pub name: String,
    /// Desktop virtual-screen coordinates `[left, top, right, bottom]`.
    pub rect: [i32; 4],
    pub focused: bool,
}

/// Snapshot of the foreground window's visible interactive UIA controls.
#[derive(Clone, Debug, Default)]
pub struct Snapshot {
    pub hwnd: isize,
    pub title: String,
    pub class: String,
    pub controls: Vec<Control>,
    pub ms: u64,
    pub capped: bool,
}

impl Snapshot {
    /// Bounding boxes of interactive controls mapped to the screenshot coordinate space `size`,
    /// restricted to the interior so adjacent controls never share a target area.
    pub fn boxes_in(&self, frame: &Frame, size: (u32, u32)) -> Vec<[i32; 4]> {
        self.controls
            .iter()
            .filter_map(|c| {
                let (x0, y0) = frame.from_desktop(c.rect[0] as f32, c.rect[1] as f32, size);
                let (x1, y1) = frame.from_desktop(c.rect[2] as f32, c.rect[3] as f32, size);
                let (l, t, r, b) = (x0.min(x1), y0.min(y1), x0.max(x1), y0.max(y1));
                let (dx,dy) = ((r-l)/4, (b-t)/4);
                (r >= 0 && b >= 0 && l < size.0 as i32 && t < size.1 as i32 && r > l && b > t && c.role != "Doc")
                    .then_some([l+dx, t+dy, r-dx, b-dy])
            })
            .collect()
    }

    /// Compact text block listing foreground window interactive controls in `size` coordinates.
    pub fn format_for(&self, frame: &Frame, size: (u32, u32)) -> String {
        if self.controls.is_empty() && self.title.is_empty() {
            return String::new();
        }
        let mut lines = Vec::with_capacity(self.controls.len() + 1);
        for c in &self.controls {
            let cx = (c.rect[0] as f32 + c.rect[2] as f32) * 0.5;
            let cy = (c.rect[1] as f32 + c.rect[3] as f32) * 0.5;
            let (sx, sy) = frame.from_desktop(cx, cy, size);
            if sx < 0 || sy < 0 || sx > size.0 as i32 || sy > size.1 as i32 {
                continue;
            }
            let focus = if c.focused { " [focused]" } else { "" };
            if c.name.is_empty() {
                lines.push(format!("- {} @ ({sx}, {sy}){focus}", c.role));
            } else {
                lines.push(format!("- {} \"{}\" @ ({sx}, {sy}){focus}", c.role, c.name));
            }
        }
        if lines.is_empty() {
            return if self.title.is_empty() { String::new() } else { format!("\nForeground window: \"{}\".", clip_clean(&self.title, 60)) };
        }
        let title = if self.title.is_empty() { self.class.as_str() } else { self.title.as_str() };
        format!(
            "\nForeground window UIA (\"{}\", {} controls, coordinates in {}x{} pixels):\n{}",
            clip_clean(title, 60),
            lines.len(),
            size.0,
            size.1,
            lines.join("\n")
        )
    }
}

/// True if a coordinate lies inside any verified UIA interactive control box.
pub fn hits_control(boxes: &[[i32; 4]], pt: (i32, i32)) -> bool {
    boxes.iter().any(|b| pt.0 >= b[0] && pt.0 <= b[2] && pt.1 >= b[1] && pt.1 <= b[3])
}

/// True if the user's request clearly asks to inspect visual content, read screen text/images,
/// or draw screen annotations — in which case a real screenshot must always be attached.
pub fn wants_vision(text: &str) -> bool {
    let lower = text.to_lowercase();
    const ZH_VISUAL: &[&str] = &[
        "看", "画面", "屏幕", "截图", "图片", "照片", "颜色", "长什么", "什么样",
        "写了什么", "显示", "读一下", "总结", "翻译", "标注", "画个", "画一",
        "圈出", "指一下", "箭头", "哪里", "在哪", "找一下", "找找", "视频", "页面内容",
    ];
    const EN_VISUAL: &[&str] = &[
        "look", "see ", "screenshot", "screen", "image", "photo", "picture", "color",
        "what is on", "what does", "read ", "summarize", "translate", "draw", "circle",
        "arrow", "highlight", "label", "where is", "find ",
    ];
    ZH_VISUAL.iter().any(|k| text.contains(k)) || EN_VISUAL.iter().any(|k| lower.contains(k))
}

/// True if the user's request is a direct app-launch or keyboard/window command that does not
/// require seeing the screen on turn 1.
pub fn is_pure_command(text: &str) -> bool {
    let t = text.trim();
    if t.is_empty() || t.chars().count() > 28 {
        return false;
    }
    let lower = t.to_lowercase();
    const ZH_PREFIX: &[&str] = &[
        "打开", "启动", "关闭", "关掉", "最小化", "最大化", "还原窗口", "回到桌面",
        "复制", "粘贴", "剪切", "撤销", "重做", "全选", "保存", "刷新", "回车",
        "按", "输入", "打字", "往上滚", "往下滚", "向上滚", "向下滚", "切到",
    ];
    const EN_PREFIX: &[&str] = &[
        "open ", "launch ", "close ", "minimize", "maximize", "copy", "paste",
        "undo", "redo", "select all", "save", "refresh", "press ", "type ", "scroll ",
    ];
    ZH_PREFIX.iter().any(|p| t.starts_with(p)) || EN_PREFIX.iter().any(|p| lower.starts_with(p))
}

/// Strip common polite spoken prefixes so UIA fast-path matches natural speech ("帮我点一下保存").
fn strip_polite_prefix(s: &str) -> &str {
    ["请帮我", "帮我", "麻烦帮我", "麻烦", "帮忙", "请", "please "]
        .iter()
        .find_map(|p| s.strip_prefix(p))
        .unwrap_or(s)
        .trim_start()
}

/// Fast zero-COM pre-check: can `user_text` possibly qualify for UIA 0-screenshot skipping?
/// Lets vision-only turns skip the synchronous 65ms COM UIA tree scan entirely when no second_look is needed.
pub fn might_skip_image(user_text: &str) -> bool {
    if wants_vision(user_text) {
        return false;
    }
    let raw = user_text.trim().to_lowercase();
    if raw.is_empty() || raw.chars().count() > 40 || raw.contains(['\n', '？', '?']) {
        return false;
    }
    let lower = strip_polite_prefix(&raw);
    const PREFIXES: &[&str] = &[
        "点", "点击", "点一下", "按一下", "双击", "右键", "选择", "选中", "勾选", "取消勾选",
        "打开", "切换到", "按", "全选", "复制", "粘贴", "撤销", "重做",
        "往下滚", "往上滚", "向下滚", "向上滚", "往下翻", "往上翻", "输入", "打字",
        "click ", "double click ", "right click ", "select ", "open ", "check ", "toggle ",
        "press ", "copy", "paste", "undo", "redo", "scroll down", "scroll up", "type ",
    ];
    PREFIXES.iter().any(|p| lower.starts_with(p))
}

/// Decide whether this turn can safely run through the zero-image UIA text fast-path.
pub fn should_skip_image(eco: bool, can_look_closer: bool, user_text: &str, snap: &Snapshot, allow_fast: bool) -> bool {
    if !eco || !can_look_closer || !allow_fast || wants_vision(user_text) {
        return false;
    }
    if snap.hwnd == 0 || snap.controls.is_empty() { return false; }
    let raw = user_text.trim().to_lowercase();
    let lower = strip_polite_prefix(&raw);
    let direct = [
        "点", "点击", "点一下", "按一下", "双击", "右键", "选择", "选中", "勾选", "取消勾选",
        "打开", "切换到", "click ", "double click ", "right click ", "select ", "open ", "check ", "toggle ", "press ",
    ]
    .iter()
    .any(|p| lower.starts_with(p));
    let named = direct && snap.controls.iter().any(|c| c.role != "Doc" && !c.name.is_empty() && lower.contains(&c.name.to_lowercase()));
    let keyboard = is_pure_command(lower) && ["按", "全选", "复制", "粘贴", "撤销", "重做", "press ", "copy", "paste", "undo", "redo"].iter().any(|p| lower.starts_with(p));
    let scroll = ["往下滚", "往上滚", "向下滚", "向上滚", "往下翻", "往上翻", "scroll down", "scroll up"].iter().any(|p| lower.starts_with(p));
    let focused_input = ["输入", "打字", "type "].iter().any(|p| lower.starts_with(p))
        && snap.controls.iter().any(|c| c.role == "Input" && c.focused);
    let standalone = matches!(lower, "打开记事本" | "打开计算器" | "open notepad" | "open calculator");
    raw.chars().count() <= 40 && !raw.contains(['\n', '？', '?']) &&
        ((snap.controls.len() >= RICH_THRESHOLD && named) || keyboard || scroll || focused_input || standalone)
}

fn clip_clean(s: &str, max_chars: usize) -> String {
    let collapsed: String = s.split_whitespace().collect::<Vec<_>>().join(" ");
    let mut out = String::new();
    for (i, ch) in collapsed.chars().enumerate() {
        if i >= max_chars {
            out.push('…');
            break;
        }
        out.push(if ch == '"' { '\'' } else { ch });
    }
    out
}

#[allow(non_upper_case_globals)]
fn role_name(ct: UIA_CONTROLTYPE_ID) -> Option<&'static str> {
    match ct {
        UIA_ButtonControlTypeId | UIA_SplitButtonControlTypeId => Some("Btn"),
        UIA_EditControlTypeId => Some("Input"),
        UIA_MenuItemControlTypeId => Some("Menu"),
        UIA_TabItemControlTypeId => Some("Tab"),
        UIA_ListItemControlTypeId => Some("Item"),
        UIA_TreeItemControlTypeId => Some("Tree"),
        UIA_CheckBoxControlTypeId => Some("Check"),
        UIA_RadioButtonControlTypeId => Some("Radio"),
        UIA_ComboBoxControlTypeId => Some("Combo"),
        UIA_HyperlinkControlTypeId => Some("Link"),
        UIA_SliderControlTypeId => Some("Slider"),

        _ => None,
    }
}

fn is_own_window(class: &str) -> bool {
    class.starts_with("sayhand ")
}

fn window_text(hwnd: HWND) -> String {
    let mut buf = [0u16; 256];
    let n = unsafe { GetWindowTextW(hwnd, &mut buf) };
    if n <= 0 { String::new() } else { String::from_utf16_lossy(&buf[..n as usize]) }
}

fn window_class(hwnd: HWND) -> String {
    let mut buf = [0u16; 128];
    let n = unsafe { GetClassNameW(hwnd, &mut buf) };
    if n <= 0 { String::new() } else { String::from_utf16_lossy(&buf[..n as usize]) }
}

struct Job {
    hwnd: isize,
    display: [i32; 4],
    reply: mpsc::Sender<Snapshot>,
}

struct Scanner {
    tx: mpsc::SyncSender<Job>,
    busy: Mutex<()>,
}

static SCANNER: OnceLock<Scanner> = OnceLock::new();

fn scanner() -> &'static Scanner {
    SCANNER.get_or_init(|| {
        let (tx, rx) = mpsc::sync_channel::<Job>(1);
        std::thread::Builder::new()
            .name("sona-uia".into())
            .spawn(move || worker_loop(rx))
            .expect("spawn sona-uia thread");
        Scanner { tx, busy: Mutex::new(()) }
    })
}

/// Scan the current foreground window's interactive UIA controls clipped to `display = [x, y, w, h]`.
/// Guaranteed to return within `HARD_WAIT_MS` (65ms) even if the target application hangs.
pub fn scan_foreground(display: [i32; 4]) -> Snapshot {
    let hwnd = unsafe { GetForegroundWindow() };
    scan_window(hwnd.0 as isize, display)
}

fn scan_window(hwnd: isize, display: [i32; 4]) -> Snapshot {
    let sc = scanner();
    let Ok(_guard) = sc.busy.try_lock() else {
        return Snapshot::default();
    };
    let (rtx, rrx) = mpsc::channel();
    if sc.tx.try_send(Job { hwnd, display, reply: rtx }).is_err() {
        return Snapshot::default();
    }
    rrx.recv_timeout(Duration::from_millis(HARD_WAIT_MS)).unwrap_or_default()
}

fn worker_loop(rx: mpsc::Receiver<Job>) {
    unsafe {
        let com_ok = CoInitializeEx(None, COINIT_MULTITHREADED).is_ok();
        let uia: Option<(IUIAutomation, IUIAutomationTreeWalker, IUIAutomationCacheRequest)> = (|| {
            let auto: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).ok()?;
            let walker = auto.ControlViewWalker().ok()?;
            let cache = auto.CreateCacheRequest().ok()?;
            for prop in [
                UIA_NamePropertyId,
                UIA_ControlTypePropertyId,
                UIA_BoundingRectanglePropertyId,
                UIA_IsEnabledPropertyId,
                UIA_IsPasswordPropertyId,
                UIA_IsOffscreenPropertyId,
                UIA_HasKeyboardFocusPropertyId,
                UIA_ProcessIdPropertyId,
            ] {
                let _ = cache.AddProperty(prop);
            }
            Some((auto, walker, cache))
        })();

        while let Ok(job) = rx.recv() {
            let snap = match &uia {
                Some((auto, walker, cache)) => scan_once(auto, walker, cache, HWND(job.hwnd as *mut _), job.display),
                None => Snapshot::default(),
            };
            let _ = job.reply.send(snap);
        }

        drop(uia);
        if com_ok {
            CoUninitialize();
        }
    }
}

unsafe fn try_push_control(
    el: &IUIAutomationElement,
    dx0: i32,
    dy0: i32,
    dx1: i32,
    dy1: i32,
    controls: &mut Vec<Control>,
) {
    let offscreen = unsafe { el.CachedIsOffscreen() }.map(|b| b.as_bool()).unwrap_or(false);
    let enabled = unsafe { el.CachedIsEnabled() }.map(|b| b.as_bool()).unwrap_or(true);
    let password = unsafe { el.CachedIsPassword() }.map(|b| b.as_bool()).unwrap_or(true);
    if offscreen || !enabled || password {
        return;
    }
    let Ok(ct) = (unsafe { el.CachedControlType() }) else { return };
    let focused = unsafe { el.CachedHasKeyboardFocus() }.map(|b| b.as_bool()).unwrap_or(false);
    let role = role_name(ct).or_else(|| (focused && ct == UIA_DocumentControlTypeId).then_some("Input"));
    let Some(role) = role else { return };
    let Ok(r) = (unsafe { el.CachedBoundingRectangle() }) else { return };
    if !rect_visible(r, dx0, dy0, dx1, dy1) {
        return;
    }
    let raw_name = unsafe { el.CachedName() }.map(|b| String::from_utf16_lossy(&b)).unwrap_or_default();
    let name = clip_clean(&raw_name, MAX_NAME_CHARS);
    if name.is_empty() && !(role == "Input" && focused) {
        return;
    }
    let rect = [r.left.max(dx0), r.top.max(dy0), r.right.min(dx1), r.bottom.min(dy1)];
    let dup = controls.iter().any(|c| {
        c.role == role
            && c.name == name
            && (c.rect[0] - rect[0]).abs() <= 6
            && (c.rect[1] - rect[1]).abs() <= 6
    });
    if !dup {
        controls.push(Control { role, name, rect, focused });
    }
}

unsafe fn scan_once(auto: &IUIAutomation, walker: &IUIAutomationTreeWalker, cache: &IUIAutomationCacheRequest, hwnd: HWND, display: [i32; 4]) -> Snapshot {
    let t0 = Instant::now();
    let deadline = t0 + Duration::from_millis(WALK_BUDGET_MS);
    if hwnd.0.is_null() {
        return Snapshot::default();
    }
    let class = window_class(hwnd);
    if is_own_window(&class) {
        return Snapshot::default();
    }
    let title = window_text(hwnd);
    let Ok(root) = (unsafe { auto.ElementFromHandleBuildCache(hwnd, cache) }) else {
        return Snapshot { hwnd: hwnd.0 as isize, title, class, ms: t0.elapsed().as_millis() as u64, ..Snapshot::default() };
    };

    let (dx0, dy0, dx1, dy1) = (display[0], display[1], display[0] + display[2], display[1] + display[3]);
    let mut controls: Vec<Control> = Vec::with_capacity(MAX_CONTROLS);
    let mut queue: VecDeque<(IUIAutomationElement, usize)> = VecDeque::new();

    // Focused-element anchor: penetrates deep browser/Electron DOM trees (depth 12–25) in ~1–3ms.
    let mut win_pid = 0u32;
    let _ = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut win_pid)) };
    if win_pid != 0
        && let Ok(focused_el) = unsafe { auto.GetFocusedElementBuildCache(cache) }
        && unsafe { focused_el.CachedProcessId() }.ok() == Some(win_pid as i32)
    {
        unsafe { try_push_control(&focused_el, dx0, dy0, dx1, dy1, &mut controls) };
        let mut anchor = focused_el;
        for _ in 0..2 {
            if let Ok(parent) = unsafe { walker.GetParentElementBuildCache(&anchor, cache) }
                && unsafe { parent.CachedProcessId() }.ok() == Some(win_pid as i32)
            {
                anchor = parent;
            } else {
                break;
            }
        }
        queue.push_back((anchor, 1));
    }

    queue.push_back((root, 0));
    let mut visited = 0usize;
    let mut capped = false;

    while let Some((el, depth)) = queue.pop_front() {
        if Instant::now() >= deadline || visited >= MAX_VISITED || controls.len() >= MAX_CONTROLS {
            capped = true;
            break;
        }
        visited += 1;

        if depth > 0 {
            unsafe { try_push_control(&el, dx0, dy0, dx1, dy1, &mut controls) };
        }

        if depth < MAX_DEPTH {
            let mut child = unsafe { walker.GetFirstChildElementBuildCache(&el, cache) }.ok();
            while let Some(c) = child {
                if Instant::now() >= deadline || visited + queue.len() >= MAX_VISITED {
                    capped = true;
                    break;
                }
                let next = unsafe { walker.GetNextSiblingElementBuildCache(&c, cache) }.ok();
                queue.push_back((c, depth + 1));
                child = next;
            }
        }
    }

    Snapshot {
        hwnd: hwnd.0 as isize,
        title,
        class,
        controls,
        ms: t0.elapsed().as_millis() as u64,
        capped,
    }
}

fn rect_visible(r: RECT, dx0: i32, dy0: i32, dx1: i32, dy1: i32) -> bool {
    let (w, h) = (r.right - r.left, r.bottom - r.top);
    w >= 6 && h >= 4 && r.right > dx0 && r.left < dx1 && r.bottom > dy0 && r.top < dy1
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_snap(n: usize) -> Snapshot {
        Snapshot {
            hwnd: 1,
            title: "设置".into(),
            class: "ApplicationFrameWindow".into(),
            controls: (0..n)
                .map(|i| Control {
                    role: if i == 0 { "Input" } else { "Btn" },
                    name: format!("控件{i}"),
                    rect: [100 + i as i32 * 100, 100, 180 + i as i32 * 100, 140],
                    focused: i == 0,
                })
                .collect(),
            ms: 12,
            capped: false,
        }
    }

    #[test]
    fn fast_path_routing_respects_visual_cues_and_uia_richness() {
        let mut rich = sample_snap(6);
        rich.controls[1].name = "设置".into();
        let sparse = sample_snap(1);

        assert!(should_skip_image(true, true, "点一下设置", &rich, true));
        assert!(should_skip_image(true, true, "帮我点一下设置", &rich, true));
        assert!(should_skip_image(true, true, "请帮我输入 hello world", &rich, true));
        assert!(might_skip_image("帮我点一下设置"));
        assert!(!might_skip_image("分析这份报告"));
        assert!(!might_skip_image("看看屏幕上写了什么"));
        assert!(should_skip_image(true, true, "打开记事本", &sparse, true));
        assert!(should_skip_image(true, true, "按 Ctrl+S 保存", &sparse, true));
        assert!(should_skip_image(true, true, "输入 hello world", &rich, true));
        assert!(should_skip_image(true, true, "往下滚一点", &sparse, true));

        // Visual queries ALWAYS send screenshots even on rich UIA windows
        assert!(!should_skip_image(true, true, "帮我看看屏幕上写了什么", &rich, true));
        assert!(!should_skip_image(true, true, "把这个按钮圈出来", &rich, true));
        assert!(!should_skip_image(true, true, "what color is the icon?", &rich, true));

        assert!(!should_skip_image(true, true, "打开记事本", &Snapshot::default(), true));
        assert!(!should_skip_image(true, true, "点击导出", &rich, true));
        assert!(!should_skip_image(true, true, "分析这份报告", &rich, true));
        // Non-eco, sparse non-command, or fallback turns always attach screenshots
        assert!(!should_skip_image(false, true, "点一下设置", &rich, true));
        assert!(!should_skip_image(true, false, "点一下设置", &rich, true));
        assert!(!should_skip_image(true, true, "点一下这个", &sparse, true));
        assert!(!should_skip_image(true, true, "点一下设置", &rich, false));
    }

    #[test]
    fn formatting_and_hit_boxes_map_to_screenshot_coordinates() {
        // 2880x1800 frame downscaled to 768x480
        let frame = Frame::new(2880, 1800, vec![0; 2880 * 1800 * 4]);
        let snap = Snapshot {
            hwnd: 42,
            title: "记事本".into(),
            class: "Notepad".into(),
            controls: vec![Control { role: "Btn", name: "保存".into(), rect: [1400, 860, 1480, 940], focused: false }],
            ms: 9,
            capped: false,
        };
        let text = snap.format_for(&frame, (768, 480));
        assert!(text.contains("Foreground window UIA (\"记事本\", 1 controls, coordinates in 768x480 pixels):"), "{text}");
        assert!(text.contains("- Btn \"保存\" @ (384, 240)"), "{text}");

        let boxes = snap.boxes_in(&frame, (768, 480));
        assert_eq!(boxes.len(), 1);
        assert!(hits_control(&boxes, (384, 240)));
        assert!(!hits_control(&boxes, (50, 50)));
    }

    // Run on an interactive desktop. Only this test window and its own buttons are accessed.
    #[test]
    #[ignore = "requires an interactive Windows desktop"]
    fn native_buttons_are_read_and_routed_without_clicking() {
        use windows::Win32::UI::WindowsAndMessaging::*;
        use windows::core::w;
        let (tx, rx) = mpsc::channel();
        let (stop, done) = mpsc::channel();
        let window = std::thread::spawn(move || unsafe {
            let hwnd = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, w!("STATIC"), w!("Sona"), WS_POPUP | WS_VISIBLE, 100, 100, 360, 54, None,None,None,None).unwrap();
            for (i, label) in [w!("Alpha"),w!("Beta"),w!("Gamma"),w!("Delta")].into_iter().enumerate() {
                CreateWindowExW(Default::default(), w!("BUTTON"),label, WS_CHILD | WS_VISIBLE, 8 + 86*i as i32, 8, 80, 38,Some(hwnd),None,None,None).unwrap();
            }
            tx.send(hwnd.0 as isize).unwrap();
            let start = Instant::now();
            while done.try_recv().is_err() && start.elapsed() < Duration::from_secs(2) {
                let mut m = MSG::default();
                while PeekMessageW(&mut m, None, 0, 0, PM_REMOVE).as_bool() {
                    DispatchMessageW(&m);
                }
                let _ = MsgWaitForMultipleObjects(None, false, 15, QS_ALLINPUT);
            }
            let _ = DestroyWindow(hwnd);
        });
        let id = rx.recv_timeout(Duration::from_secs(2)).unwrap();
        let mut snap = Snapshot::default();
        for _ in 0..5 {
            snap = scan_window(id,[0,0,3840,2160]);
            if snap.controls.len() >= RICH_THRESHOLD { break; }
            std::thread::sleep(Duration::from_millis(20));
        }
        let _ = stop.send(());
        window.join().unwrap();
        println!("UIA native buttons={}, elapsed={}ms, capped={}", snap.controls.len(),snap.ms, snap.capped);
        assert!(should_skip_image(true, true, "click Gamma", &snap, true));
        assert!(!should_skip_image(true, true, "click Missing", &snap, true));
    }

    #[test]
    fn live_desktop_uia_scan_completes_within_budget() {
        let now = Instant::now();
        let snap = scan_foreground([0, 0, 2880, 1800]);
        println!("UIA foreground={}, elements={}, capped={}, elapsed={:?}",snap.hwnd!=0,snap.controls.len(),snap.capped,now.elapsed());
        assert!(snap.ms <= HARD_WAIT_MS + 40, "scan took {}ms", snap.ms);
    }
}
