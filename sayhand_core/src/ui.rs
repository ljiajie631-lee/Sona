//! Console output: ordinary lines, plus one live line at the bottom that ordinary lines never run into.
//! And what the ball at the top of the screen is told, if the program was started with its interface.
use crate::config::Lang;
use crate::overlay::Bar;
use crate::trouble::Trouble;
use std::io::{IsTerminal, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{LazyLock, Mutex, OnceLock};

static LIVE: Mutex<String> = Mutex::new(String::new());
static TERMINAL: LazyLock<bool> = LazyLock::new(|| std::io::stdout().is_terminal());

/// Console columns; Chinese characters and full-width punctuation take two.
fn columns(s: &str) -> usize {
    s.chars().map(|c| if (c as u32) < 0x1100 { 1 } else { 2 }).sum()
}

/// The end of a text that still fits into this many columns.
pub fn tail(s: &str, max: usize) -> String {
    let mut from = s.len();
    for (i, _) in s.char_indices().rev() {
        if columns(&s[i..]) > max {
            break;
        }
        from = i;
    }
    s[from..].into()
}

/// Old consoles have no escape codes, so the live line is wiped with spaces.
fn wipe(old: &str) -> String {
    if old.is_empty() { String::new() } else { format!("\r{}\r", " ".repeat(columns(old))) }
}

pub fn line(s: &str) {
    let live = LIVE.lock().unwrap();
    let mut out = std::io::stdout().lock();
    let _ = write!(out, "{}{s}\n{live}", wipe(&live));
    let _ = out.flush();
}

/// Replaces the live line; an empty text removes it. Does nothing when the output goes to a file.
pub fn live(s: String) {
    let mut live = LIVE.lock().unwrap();
    if !*TERMINAL || *live == s {
        return;
    }
    let mut out = std::io::stdout().lock();
    let _ = write!(out, "{}{s}", wipe(&live));
    let _ = out.flush();
    *live = s;
}

/// What there is to know about the work besides the bar. All of it is seen from the agent.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Face {
    pub bar: Option<Bar>,
    /// A session is there; and it has got so far that something can be said or typed.
    pub open: bool,
    pub up: bool,
    /// Nobody is to be listened to until the user says so: they have switched it off, or were away for long.
    pub off: bool,
    /// It listens all the time, not only while the key is held.
    pub live: bool,
    /// The user is talking.
    pub hears: bool,
    /// At this moment the microphone is open and what it hears is listened to.
    pub mic: bool,
    /// There is nobody who could write down what is said.
    pub typed_only: bool,
    /// What the user has to confirm.
    pub question: Option<String>,
    /// The connection is gone, and it waits before it tries again.
    pub lost: bool,
    /// Live partial speech transcript while the user is speaking.
    pub live_text: String,
    /// The display in use: x, y, width, height; and its scaling.
    pub place: Option<([i32; 4], f32)>,
}

/// Short transient feedback event for the floating icon (success check, error shake, reply rhythm).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Outcome {
    Success,
    Error,
    /// Assistant is replying for approximately this many milliseconds.
    Reply(u32),
}

static AUDIO_LEVEL: AtomicU32 = AtomicU32::new(0);
static REAL_LBUTTON: AtomicBool = AtomicBool::new(false);
static ICON_ZOOM_PCT: AtomicU32 = AtomicU32::new(0);

pub const ICON_ZOOM_MIN: u32 = 60;
pub const ICON_ZOOM_MAX: u32 = 120;
pub const ICON_ZOOM_DEFAULT: u32 = 82;

pub fn icon_size_path() -> Option<PathBuf> {
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        if let Some(parent) = dir.parent() {
            let p = parent.join("ui").join("icon-size.txt");
            if p.parent().is_some_and(|d| d.is_dir()) {
                return Some(p);
            }
        }
        let p = dir.join("ui").join("icon-size.txt");
        if p.parent().is_some_and(|d| d.is_dir()) {
            return Some(p);
        }
    }
    for cand in [PathBuf::from("../ui/icon-size.txt"), PathBuf::from("ui/icon-size.txt")] {
        if cand.parent().is_some_and(|d| d.is_dir()) {
            return Some(cand);
        }
    }
    None
}

fn load_icon_zoom_pct() -> u32 {
    if let Some(p) = icon_size_path()
        && let Ok(s) = std::fs::read_to_string(p)
        && let Ok(v) = s.trim().parse::<u32>()
    {
        return v.clamp(ICON_ZOOM_MIN, ICON_ZOOM_MAX);
    }
    ICON_ZOOM_DEFAULT
}

/// Saved floating window zoom percentage (`60..=120`, default `82`), shared live between Settings and the floating Dynamic Island.
pub fn icon_zoom_pct() -> u32 {
    let cur = ICON_ZOOM_PCT.load(Ordering::Relaxed);
    if cur != 0 {
        return cur.clamp(ICON_ZOOM_MIN, ICON_ZOOM_MAX);
    }
    let loaded = load_icon_zoom_pct();
    let _ = ICON_ZOOM_PCT.compare_exchange(0, loaded, Ordering::Relaxed, Ordering::Relaxed);
    ICON_ZOOM_PCT.load(Ordering::Relaxed).clamp(ICON_ZOOM_MIN, ICON_ZOOM_MAX)
}

/// Update floating window zoom percentage immediately; persists to `ui/icon-size.txt` when `save` is true.
pub fn set_icon_zoom_pct(pct: u32, save: bool) -> u32 {
    let v = pct.clamp(ICON_ZOOM_MIN, ICON_ZOOM_MAX);
    ICON_ZOOM_PCT.store(v, Ordering::Relaxed);
    if save && let Some(p) = icon_size_path() {
        let _ = std::fs::write(p, v.to_string());
    }
    v
}

/// Latest normalized real microphone loudness (`0.0..=1.0`), updated lock-free from the audio callback.
pub fn set_audio_level(v: f32) {
    AUDIO_LEVEL.store(v.clamp(0.0, 1.0).to_bits(), Ordering::Relaxed);
}

pub fn audio_level() -> f32 {
    f32::from_bits(AUDIO_LEVEL.load(Ordering::Relaxed))
}

/// Physical left mouse button state tracked directly in WH_MOUSE_LL before click swallowing,
/// so Dynamic Island click-vs-drag works reliably even when the mouse hook intercepts LBUTTONDOWN.
pub fn set_lbutton_down(down: bool) {
    REAL_LBUTTON.store(down, Ordering::Relaxed);
}

pub fn lbutton_down() -> bool {
    REAL_LBUTTON.load(Ordering::Relaxed)
}

impl Face {
    /// It listens without a key being held, or will as soon as the connection is there again.
    pub fn listens(&self) -> bool {
        self.live && (self.open || self.lost)
    }
}

pub enum Front {
    Face(Face),
    /// A few words for the user. They go away by themselves.
    Note(String),
    /// Something is wrong that the user can do something about; None: not any more.
    Trouble(Option<Trouble>),
    /// Transient visual feedback for the Dynamic Island emblem.
    Outcome(Outcome),
    /// Live floating window scale percentage (`60..=120`) changed from Settings.
    Zoom(u32),
}

static ENGLISH: AtomicBool = AtomicBool::new(false);

/// The language of everything the interface says from now on.
pub fn speak(lang: Lang) {
    ENGLISH.store(lang == Lang::En, Ordering::Relaxed);
}

/// The one of the two that the user reads.
pub fn t<T>(zh: T, en: T) -> T {
    if ENGLISH.load(Ordering::Relaxed) { en } else { zh }
}

type Told = Box<dyn Fn(Front) + Send + Sync>;

static FRONT: OnceLock<Told> = OnceLock::new();

/// From now on there is an interface that wants to know.
pub fn set_front(f: impl Fn(Front) + Send + Sync + 'static) {
    let _ = FRONT.set(Box::new(f));
}

pub fn has_front() -> bool {
    FRONT.get().is_some()
}

/// Nothing happens without an interface.
pub fn front(f: Front) {
    if let Some(tell) = FRONT.get() {
        tell(f);
    }
}

pub fn note(text: &str) {
    front(Front::Note(text.into()));
}

#[macro_export]
macro_rules! say {
    ($($t:tt)*) => { $crate::ui::line(&format!($($t)*)) };
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn widths() {
        assert_eq!(columns("ab 打开"), 7);
        assert_eq!(tail("打开记事本", 6), "记事本");
        assert_eq!(tail("ab", 6), "ab");
        assert_eq!(wipe("打a"), "\r   \r");
        let prev = icon_zoom_pct();
        assert_eq!(set_icon_zoom_pct(40, false), ICON_ZOOM_MIN);
        assert_eq!(set_icon_zoom_pct(180, false), ICON_ZOOM_MAX);
        assert_eq!(set_icon_zoom_pct(96, false), 96);
        assert_eq!(icon_zoom_pct(), 96);
        set_icon_zoom_pct(prev, false);
    }
}
