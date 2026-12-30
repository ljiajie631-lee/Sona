//! Where the user types: a field without a frame that lies exactly on the white strip beside the ball. It is an ordinary input field of
//! Windows, so that every input method works in it. It has the focus as long as it is there, and gives it back afterwards. It begins short,
//! gets long once most of that is used, and then gets one line more at a time; the strip around it follows.
use anyhow::{Context, Result};
use std::cell::{Cell, RefCell};
use std::rc::Rc;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicIsize, AtomicU32, Ordering};
use windows::Win32::Foundation::*;
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::Controls::{EM_GETFIRSTVISIBLELINE, EM_GETLINECOUNT, EM_LINESCROLL, EM_SETRECTNP};
use windows::Win32::UI::Input::KeyboardAndMouse::*;
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::w;

/// How many are open. What is typed into it is not the user taking over, and the work does not go on beside it.
static OPEN: AtomicU32 = AtomicU32::new(0);

pub fn is_open() -> bool {
    OPEN.load(Ordering::Relaxed) > 0
}

/// Whether the currently open input box has no text (used for mouse-away auto-collapse).
static EMPTY_TEXT: AtomicBool = AtomicBool::new(true);

pub fn is_empty() -> bool {
    EMPTY_TEXT.load(Ordering::Relaxed)
}
static WINDOW: AtomicIsize = AtomicIsize::new(0);
static MENU: AtomicBool = AtomicBool::new(false);
/// To that window: the user is back from the menu, or (0) has turned to something else there.
const BACK: u32 = WM_APP + 1;

/// The menu of the ball opens. It takes the focus, but what the user has typed so far stays where it is.
pub fn menu_opens() {
    MENU.store(true, Ordering::Relaxed);
}

/// The menu is gone. `menu`: the window that had the focus for it.
pub fn menu_closed(menu: HWND, picked: bool) {
    MENU.store(false, Ordering::Relaxed);
    let h = WINDOW.load(Ordering::Relaxed);
    if h != 0 {
        // whoever has closed it with a click on another program is there now
        let front = unsafe { GetForegroundWindow() };
        back(h, !picked && [menu.0 as isize, h].contains(&(front.0 as isize)));
    }
}

fn back(window: isize, yes: bool) {
    let _ = unsafe { PostMessageW(Some(HWND(window as *mut _)), BACK, WPARAM(yes as usize), LPARAM(0)) };
}

/// Whether what is seen there is a menu.
pub fn menu_at(x: i32, y: i32) -> bool {
    let mut name = [0u16; 16];
    let n = unsafe { GetClassNameW(WindowFromPoint(POINT { x, y }), &mut name) };
    String::from_utf16_lossy(&name[..n.max(0) as usize]) == "#32768"
}

/// The strip needs this long until there is room for the first letters.
const APPEARS_MS: u32 = 110;
const APPEAR: usize = 1;
/// So much of the short field may be used before it gets long, and so little of it has to be left before it gets short again.
const FULL: f32 = 0.67;
const EMPTY: f32 = 0.45;

/// How much room the text needs.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Room {
    pub long: bool,
    pub rows: u32,
    /// Height of one line in pixels.
    pub row: i32,
}

/// How wide the text is in pixels, short and long, and how many lines there are before it scrolls.
#[derive(Clone, Copy)]
pub struct Sizes {
    pub short: i32,
    pub long: i32,
    pub rows: u32,
}

impl Sizes {
    fn wide(&self, long: bool) -> i32 {
        if long { self.long } else { self.short }
    }

    /// Whether the text gets the long field. `widest`: its widest line, if nothing was wrapped.
    fn long(&self, widest: i32, several: bool, was: bool) -> bool {
        several || widest as f32 > self.short as f32 * if was { EMPTY } else { FULL }
    }
}

/// What is heard from it.
pub enum Said {
    Room(Room),
    /// Enter was pressed; or None: the user does not want it any more.
    Line(Option<String>),
}

struct Inner {
    edit: HWND,
    letters: HFONT,
    hint: Vec<u16>,
    sizes: Sizes,
    on: Rc<dyn Fn(Said)>,
}

thread_local! {
    static BRUSH: Cell<HBRUSH> = const { Cell::new(HBRUSH(std::ptr::null_mut())) };
    static INNER: RefCell<Option<Rc<Inner>>> = const { RefCell::new(None) };
    static ROOM: Cell<Room> = const { Cell::new(Room { long: false, rows: 1, row: 0 }) };
    /// An input method shows its letters where the hint would be.
    static COMPOSES: Cell<bool> = const { Cell::new(false) };
    static BLANK: Cell<bool> = const { Cell::new(true) };
    /// What the input field of Windows does by itself.
    static USUAL: Cell<WNDPROC> = const { Cell::new(None) };
}

// the borrow is over before anything else is called: Windows calls back into this thread at any time
fn inner() -> Option<Rc<Inner>> {
    INNER.with_borrow(|i| i.clone())
}

const MAX_HISTORY: usize = 30;
static HISTORY: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn push_history(line: &str) {
    let s = line.trim();
    if s.is_empty() || crate::text_fast::looks_sensitive(s) {
        return;
    }
    if let Ok(mut h) = HISTORY.lock() {
        if h.last().map(String::as_str) != Some(s) {
            h.push(s.to_string());
            if h.len() > MAX_HISTORY {
                h.remove(0);
            }
        }
    }
}

#[derive(Default)]
struct HistoryCursor {
    idx: Option<usize>,
    draft: String,
}

impl HistoryCursor {
    fn up(&mut self, history: &[String], current: &str) -> Option<String> {
        if history.is_empty() {
            return None;
        }
        let next = match self.idx {
            None => {
                self.draft = current.to_string();
                history.len() - 1
            }
            Some(0) => 0,
            Some(i) => i - 1,
        };
        self.idx = Some(next);
        history.get(next).cloned()
    }

    fn down(&mut self, history: &[String]) -> Option<String> {
        let cur = self.idx?;
        if cur + 1 < history.len() {
            self.idx = Some(cur + 1);
            history.get(cur + 1).cloned()
        } else {
            self.idx = None;
            Some(std::mem::take(&mut self.draft))
        }
    }
}

/// Warm-ivory light & warm-charcoal dark ceramic colors matching Sona's Morphing Ceramic Island.
const CERAMIC_BG: COLORREF = COLORREF(0x00E1E9ED);
const CERAMIC_INK: COLORREF = COLORREF(0x001E2124);
const CERAMIC_HINT: COLORREF = COLORREF(0x007E8791);
const DARK_CERAMIC_BG: COLORREF = COLORREF(0x0024272A);
const DARK_CERAMIC_INK: COLORREF = COLORREF(0x00E7EEF2);
const DARK_CERAMIC_HINT: COLORREF = COLORREF(0x008C969E);

fn edit_colors() -> (COLORREF, COLORREF, COLORREF) {
    if crate::ui::appearance().dark {
        (DARK_CERAMIC_BG, DARK_CERAMIC_INK, DARK_CERAMIC_HINT)
    } else {
        (CERAMIC_BG, CERAMIC_INK, CERAMIC_HINT)
    }
}

unsafe extern "system" fn proc(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    unsafe {
        match m {
            WM_CTLCOLOREDIT => {
                let dc = HDC(w.0 as *mut _);
                let (bg, ink, _) = edit_colors();
                SetTextColor(dc, ink);
                SetBkColor(dc, bg);
                LRESULT(BRUSH.get().0 as isize)
            }
            WM_ERASEBKGND => {
                let dc = HDC(w.0 as *mut _);
                let mut rc = RECT::default();
                let _ = GetClientRect(h, &mut rc);
                FillRect(dc, &rc, BRUSH.get());
                LRESULT(1)
            }
            // before it is drawn anew
            WM_COMMAND if (w.0 >> 16) as u32 == EN_UPDATE => {
                if let Some(i) = inner() {
                    fit(&i);
                }
                LRESULT(0)
            }
            WM_TIMER if w.0 == APPEAR => {
                let _ = KillTimer(Some(h), APPEAR);
                let _ = SetLayeredWindowAttributes(h, COLORREF(0), 255, LWA_ALPHA);
                LRESULT(0)
            }
            WM_ACTIVATE if w.0 as u32 & 0xFFFF == WA_INACTIVE && MENU.load(Ordering::Relaxed) => LRESULT(0),
            BACK => {
                match inner() {
                    Some(i) if w.0 != 0 && (SetForegroundWindow(h).as_bool() || GetForegroundWindow() == h) => drop(SetFocus(Some(i.edit))),
                    _ => PostQuitMessage(0),
                }
                LRESULT(0)
            }
            // the user has turned to something else
            WM_ACTIVATE if w.0 as u32 & 0xFFFF == WA_INACTIVE => {
                PostQuitMessage(0);
                LRESULT(0)
            }
            _ => DefWindowProcW(h, m, w, l),
        }
    }
}

/// The input field, with a hint as long as it is empty. Windows has one of its own only for a single line.
unsafe extern "system" fn edit_proc(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    unsafe {
        match m {
            WM_IME_STARTCOMPOSITION | WM_IME_ENDCOMPOSITION => {
                COMPOSES.set(m == WM_IME_STARTCOMPOSITION);
                let _ = InvalidateRect(Some(h), None, true);
            }
            WM_MOUSEWHEEL => {
                let lines = if (w.0 >> 16) as i16 > 0 { -1 } else { 1 };
                SendMessageW(h, EM_LINESCROLL, None, Some(LPARAM(lines)));
                return LRESULT(0);
            }
            _ => {}
        }
        let r = CallWindowProcW(USUAL.get(), h, m, w, l);
        if m == WM_PAINT
            && !COMPOSES.get()
            && GetWindowTextLengthW(h) == 0
            && let Some(i) = inner()
        {
            let _ = HideCaret(Some(h));
            let dc = GetDC(Some(h));
            let before = SelectObject(dc, i.letters.into());
            SetTextColor(dc, edit_colors().2);
            SetBkMode(dc, TRANSPARENT);
            let _ = TextOutW(dc, 0, 0, &i.hint);
            SelectObject(dc, before);
            ReleaseDC(Some(h), dc);
            let _ = ShowCaret(Some(h));
        }
        r
    }
}

unsafe fn text(edit: HWND) -> String {
    unsafe {
        let mut b = vec![0u16; GetWindowTextLengthW(edit) as usize + 1];
        let n = GetWindowTextW(edit, &mut b);
        String::from_utf16_lossy(&b[..n as usize]).replace("\r\n", "\n")
    }
}

/// Give the text the room it needs now, and say so if that is not what it had.
unsafe fn fit(i: &Inner) {
    unsafe {
        let (now, was) = (text(i.edit), ROOM.get());
        EMPTY_TEXT.store(now.trim().is_empty(), Ordering::Relaxed);
        if BLANK.replace(now.is_empty()) != now.is_empty() {
            let _ = InvalidateRect(Some(i.edit), None, true);
        }
        let dc = GetDC(Some(i.edit));
        let before = SelectObject(dc, i.letters.into());
        let wide = |line: &str| {
            let (line, mut s) = (line.encode_utf16().collect::<Vec<_>>(), SIZE::default());
            if !line.is_empty() {
                let _ = GetTextExtentPoint32W(dc, &line, &mut s);
            }
            s.cx
        };
        let widest = now.split('\n').map(wide).max().unwrap_or(0);
        SelectObject(dc, before);
        ReleaseDC(Some(i.edit), dc);
        let long = i.sizes.long(widest, now.contains('\n'), was.long);
        // how many lines there are depends on how wide it is
        if long != was.long {
            place(i, Room { long, ..was });
        }
        let lines = SendMessageW(i.edit, EM_GETLINECOUNT, None, None).0 as u32;
        let room = Room { long, rows: lines.clamp(1, i.sizes.rows), row: was.row };
        if room != was {
            ROOM.set(room);
            place(i, room);
            (i.on)(Said::Room(room));
        }
        // it had scrolled before there was room for the new line
        let first = SendMessageW(i.edit, EM_GETFIRSTVISIBLELINE, None, None).0;
        if lines <= room.rows && first > 0 {
            SendMessageW(i.edit, EM_LINESCROLL, None, Some(LPARAM(-first)));
        }
    }
}

unsafe fn place(i: &Inner, r: Room) {
    let (w, h) = (i.sizes.wide(r.long), r.rows as i32 * r.row);
    unsafe {
        let _ = SetWindowPos(i.edit, None, 0, 0, w, h, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
        // no margins
        let all = RECT { left: 0, top: 0, right: w, bottom: h };
        SendMessageW(i.edit, EM_SETRECTNP, None, Some(LPARAM(&raw const all as isize)));
    }
}

/// The open field. It goes when this goes.
pub struct TypeBox {
    thread: u32,
    window: isize,
    at: Cell<[i32; 4]>,
}

impl TypeBox {
    /// The user has pressed beside the text: they are still here.
    pub fn focus(&self) {
        back(self.window, true);
    }

    /// What is to be seen of it now: x0, y0, x1, y1 on the desktop.
    pub fn show(&self, area: [i32; 4]) {
        if self.at.replace(area) != area {
            let [x0, y0, x1, y1] = area;
            // it belongs to another thread, and nobody waits for that one
            let _ = unsafe { SetWindowPos(HWND(self.window as *mut _), None, x0, y0, (x1 - x0).max(1), (y1 - y0).max(1), SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS) };
        }
    }
}

impl Drop for TypeBox {
    fn drop(&mut self) {
        let _ = unsafe { PostThreadMessageW(self.thread, WM_QUIT, WPARAM(0), LPARAM(0)) };
    }
}

/// `at`: its top left corner on the desktop. `font`: in pixels. `hint` is there until something is typed.
pub fn open(at: (i32, i32), sizes: Sizes, font: f32, hint: &str, on: impl Fn(Said) + Send + 'static) -> Result<(TypeBox, Room)> {
    let (tx, rx) = std::sync::mpsc::channel();
    let hint = hint.encode_utf16().collect();
    std::thread::spawn(move || {
        let before = unsafe { GetForegroundWindow() };
        let on: Rc<dyn Fn(Said)> = Rc::new(on);
        let made = unsafe { make(at, sizes, font, hint, on.clone()) };
        let ok = made.as_ref().map(|h| (TypeBox { thread: unsafe { GetCurrentThreadId() }, window: h.0 as isize, at: Cell::default() }, ROOM.get())).map_err(|e| anyhow::anyhow!("{e:#}"));
        if made.is_ok() {
            EMPTY_TEXT.store(true, Ordering::Relaxed);
            OPEN.fetch_add(1, Ordering::Relaxed);
        }
        let _ = tx.send(ok);
        let (Ok(hwnd), Some(i)) = (made, inner()) else { return };
        WINDOW.store(hwnd.0 as isize, Ordering::Relaxed);
        let line = unsafe {
            // only now, when the ball does not wait for us any more: where Windows refuses the focus, it takes two seconds to say so
            focus(hwnd, i.edit);
            serve(i.edit)
        };
        unsafe {
            // only if nobody else has taken it in the meantime
            if GetForegroundWindow() == hwnd && !before.is_invalid() {
                let _ = SetForegroundWindow(before);
            }
            INNER.set(None);
            // another one may be open by now
            let _ = WINDOW.compare_exchange(hwnd.0 as isize, 0, Ordering::Relaxed, Ordering::Relaxed);
            let _ = DestroyWindow(hwnd);
            let _ = DeleteObject(i.letters.into());
            let _ = DeleteObject(BRUSH.take().into());
        }
        EMPTY_TEXT.store(true, Ordering::Relaxed);
        OPEN.fetch_sub(1, Ordering::Relaxed);
        on(Said::Line(line));
    });
    rx.recv().context("输入框的线程退出")?
}

unsafe fn make((x, y): (i32, i32), sizes: Sizes, font: f32, hint: Vec<u16>, on: Rc<dyn Fn(Said)>) -> Result<HWND> {
    unsafe {
        let module = GetModuleHandleW(None)?;
        let class = w!("sayhand line");
        BRUSH.set(CreateSolidBrush(edit_colors().0));
        // registering twice is harmless
        RegisterClassW(&WNDCLASSW { lpfnWndProc: Some(proc), hInstance: module.into(), lpszClassName: class, hbrBackground: HBRUSH(std::ptr::null_mut()), hCursor: LoadCursorW(None, IDC_IBEAM)?, ..Default::default() });
        let letters = CreateFontW(-(font.round() as i32), 0, 0, 0, FW_NORMAL.0 as i32, 0, 0, 0, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, 0, w!("Microsoft YaHei UI"));
        let row = {
            let (dc, mut m) = (GetDC(None), TEXTMETRICW::default());
            let before = SelectObject(dc, letters.into());
            let _ = GetTextMetricsW(dc, &mut m);
            SelectObject(dc, before);
            ReleaseDC(None, dc);
            m.tmHeight.max(1)
        };
        let ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED;
        let hwnd = CreateWindowExW(ex, class, w!("Sona"), WS_POPUP | WS_CLIPCHILDREN, x, y, sizes.short, row, None, None, Some(module.into()), None)?;
        // the model never sees what is only for us
        let _ = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE);
        SetLayeredWindowAttributes(hwnd, COLORREF(0), 0, LWA_ALPHA)?;
        let style = WS_CHILD | WS_VISIBLE | WINDOW_STYLE((ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN) as u32);
        let edit = CreateWindowExW(WINDOW_EX_STYLE(0), w!("EDIT"), None, style, 0, 0, sizes.short, row, Some(hwnd), None, Some(module.into()), None)?;
        SendMessageW(edit, WM_SETFONT, Some(WPARAM(letters.0 as usize)), Some(LPARAM(0)));
        let usual = SetWindowLongPtrW(edit, GWLP_WNDPROC, edit_proc as *const () as isize);
        USUAL.set(std::mem::transmute::<isize, WNDPROC>(usual));
        let i = Rc::new(Inner { edit, letters, hint, sizes, on });
        ROOM.set(Room { long: false, rows: 1, row });
        place(&i, ROOM.get());
        INNER.set(Some(i));
        let _ = ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        SetTimer(Some(hwnd), APPEAR, APPEARS_MS, None);
        Ok(hwnd)
    }
}

unsafe fn focus(hwnd: HWND, edit: HWND) {
    unsafe {
        // Windows gives the focus only to whoever has had the last input
        SendInput(&[INPUT { r#type: INPUT_MOUSE, ..Default::default() }], size_of::<INPUT>() as i32);
        let _ = SetForegroundWindow(hwnd);
        let _ = SetFocus(Some(edit));
    }
}

unsafe fn set_edit_text(edit: HWND, value: &str) {
    let wide: Vec<u16> = value.replace('\n', "\r\n").encode_utf16().chain([0]).collect();
    let len = wide.len().saturating_sub(1);
    unsafe {
        let _ = SetWindowTextW(edit, windows::core::PCWSTR(wide.as_ptr()));
        const EM_SETSEL: u32 = 0x00B1;
        SendMessageW(edit, EM_SETSEL, Some(WPARAM(len)), Some(LPARAM(len as isize)));
        if let Some(i) = inner() {
            fit(&i);
        }
    }
}

unsafe fn caret_line_bounds(edit: HWND) -> (bool, bool) {
    const EM_GETSEL: u32 = 0x00B0;
    const EM_LINEFROMCHAR: u32 = 0x00C9;
    unsafe {
        let mut start = 0u32;
        let mut end = 0u32;
        SendMessageW(edit, EM_GETSEL, Some(WPARAM(&mut start as *mut u32 as usize)), Some(LPARAM(&mut end as *mut u32 as isize)));
        let line = SendMessageW(edit, EM_LINEFROMCHAR, Some(WPARAM(start as usize)), None).0 as isize;
        let total = SendMessageW(edit, EM_GETLINECOUNT, None, None).0.max(1) as isize;
        (line <= 0, line + 1 >= total)
    }
}

/// Until Enter or Esc is pressed, or the window is told to go. Enter together with Shift begins a new line.
/// Up/Down arrows cycle recent submitted commands when on the first/last line.
unsafe fn serve(edit: HWND) -> Option<String> {
    let mut m = MSG::default();
    let mut cursor = HistoryCursor::default();
    unsafe {
        while GetMessageW(&mut m, None, 0, 0).as_bool() {
            // while an input method is at work it gets these keys, and they come under another name
            if m.message == WM_KEYDOWN && m.hwnd == edit {
                let no_mods = GetKeyState(VK_SHIFT.0 as i32) >= 0 && GetKeyState(VK_CONTROL.0 as i32) >= 0 && GetKeyState(VK_MENU.0 as i32) >= 0;
                match VIRTUAL_KEY(m.wParam.0 as u16) {
                    VK_ESCAPE => return None,
                    VK_RETURN if GetKeyState(VK_SHIFT.0 as i32) >= 0 => {
                        let line = text(edit).trim().to_string();
                        if !line.is_empty() {
                            push_history(&line);
                            return Some(line);
                        }
                        continue;
                    }
                    VK_UP if no_mods && caret_line_bounds(edit).0 => {
                        let cur = text(edit);
                        let next = HISTORY.lock().ok().and_then(|h| cursor.up(&h, &cur));
                        if let Some(val) = next {
                            set_edit_text(edit, &val);
                            continue;
                        }
                    }
                    VK_DOWN if no_mods && caret_line_bounds(edit).1 => {
                        let next = HISTORY.lock().ok().and_then(|h| cursor.down(&h));
                        if let Some(val) = next {
                            set_edit_text(edit, &val);
                            continue;
                        }
                    }
                    _ => {}
                }
            }
            let _ = TranslateMessage(&m);
            DispatchMessageW(&m);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn it_gets_long_in_time_and_does_not_flutter() {
        let s = Sizes { short: 112, long: 290, rows: 5 };
        assert!(!s.long(74, false, false) && s.long(76, false, false), "two thirds");
        assert!(s.long(60, false, true) && !s.long(49, false, true), "taking one letter back changes nothing");
        assert!(s.long(10, true, false), "two lines are never narrow");
        assert_eq!((s.wide(false), s.wide(true)), (112, 290));
    }

    #[test]
    fn history_cursor_cycles_up_and_restores_draft_on_down() {
        let hist = vec!["打开微信".into(), "音量调到30%".into()];
        let mut c = HistoryCursor::default();
        assert_eq!(c.down(&hist), None);
        assert_eq!(c.up(&hist, "草稿").as_deref(), Some("音量调到30%"));
        assert_eq!(c.up(&hist, "音量调到30%").as_deref(), Some("打开微信"));
        assert_eq!(c.up(&hist, "打开微信").as_deref(), Some("打开微信"));
        assert_eq!(c.down(&hist).as_deref(), Some("音量调到30%"));
        assert_eq!(c.down(&hist).as_deref(), Some("草稿"));
        assert_eq!(c.down(&hist), None);
    }
}
