//! What the user sees of us while the interface is there: a ball in the middle of the upper edge with our pointer set into it, and beside it
//! what is going on. When there is something to do the pointer flies out, leaves a gap, and comes back into it when that is over.
//! Both windows let clicks through and are left out of captures. The mouse hook finds out whether the user means one of the buttons;
//! only while no work can go on, and there is no hook, the ball takes the clicks itself.
//! All sizes are in units: pixels at 100 % scaling.
use crate::annotate::{Draw, Measure, Rgb};
use crate::annotate_window::{D2, Dib};
use crate::overlay::{Bar, Pointer, Press, StopButton, display, scaling};
use crate::trouble::Trouble;
use crate::type_box::{self, Room, Said, Sizes, TypeBox};
use crate::ui::{self, Face, Front, Outcome, t};
use anyhow::{Context, Result};
use std::cell::Cell;
use std::path::PathBuf;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::time::{Duration, Instant};
use windows::Win32::Foundation::*;
use windows::Win32::Graphics::Dwm::DwmFlush;
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::Input::KeyboardAndMouse::{GetAsyncKeyState, VK_LBUTTON};
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{PCWSTR, w};

/// Height of the white strip, and how far below the edge it is.
const HIGH: f32 = 44.0;
const TOP: f32 = 12.0;
/// The button that opens the microphone, in the lower right corner while the user types.
const MIC: f32 = 30.0;
/// The little cross that sends the ball away: how large it is, and where from the upper right corner of the strip, or of the ball alone.
const CROSS: f32 = 20.0;
const CROSS_AT: (f32, f32) = (-3.0, 1.0);
const CROSS_ALONE: f32 = 3.0;
/// The picture of the ball: side, and where it is in the strip. `MID`: the middle of the ball in it, `TIP`: the tip of the pointer.
const FRAME: f32 = 54.0;
#[allow(dead_code)]
const LEFT: f32 = -4.0;
#[allow(dead_code)]
const MID: f32 = 0.45;
const TIP: f32 = 0.36;
/// The picture of the pointer on its way, with the usual size of the pointer in the settings.
const FLYING: f32 = 48.0;
const USUAL: f32 = 20.0;
/// Every picture has so much free space around it.
const ROOM: f32 = 8.0;
/// Where the words begin, and how wide they and those below them may get.
const WORDS: f32 = 52.0;
const WIDE: f32 = 250.0;
const NOTE_WIDE: f32 = 300.0;
/// Corner radius of Sona's Morphing Ceramic Island (matches the squircle curvature of `ball-dish.png`).
const ISLAND_R: f32 = 10.5;
/// The strip while the user types, short and long; what is beside the text at the right; and how many lines there are before it scrolls.
const SHORT: f32 = 214.0;
const LONG: f32 = 392.0;
const SIDE: f32 = 45.0;
const ROWS: u32 = 5;
const FONT: f32 = 14.0;
/// Free space for the shadow.
const SHADOW: f32 = 44.0;
/// More of a text than this is not shown.
const NOTE_HIGH: f32 = 220.0;

const CERAMIC: Rgb = Rgb(237, 233, 225);
const CERAMIC_OFF: Rgb = Rgb(241, 240, 239);
const CERAMIC_LIGHT: Rgb = Rgb(250, 248, 243);
const INK: Rgb = Rgb(36, 33, 30);
const SOFT: Rgb = Rgb(224, 219, 209);
const DARK: Rgb = Rgb(44, 40, 36);
const WHITE: Rgb = Rgb(255, 255, 255);
const SUB: Rgb = Rgb(108, 102, 94);
const SHADE: Rgb = Rgb(36, 31, 26);
const SLATE: Rgb = Rgb(76, 70, 64);

#[derive(Clone, Copy, PartialEq)]
struct Palette {
    ceramic: Rgb,
    ceramic_off: Rgb,
    ceramic_light: Rgb,
    ink: Rgb,
    soft: Rgb,
    dark: Rgb,
    sub: Rgb,
    shade: Rgb,
    slate: Rgb,
    is_dark: bool,
}

impl Palette {
    fn for_theme(dark: bool) -> Self {
        if dark {
            Self {
                ceramic: Rgb(42, 39, 36),
                ceramic_off: Rgb(48, 45, 42),
                ceramic_light: Rgb(58, 54, 50),
                ink: Rgb(242, 238, 231),
                soft: Rgb(62, 57, 52),
                dark: Rgb(235, 229, 220),
                sub: Rgb(168, 160, 150),
                shade: Rgb(8, 7, 6),
                slate: Rgb(114, 108, 100),
                is_dark: true,
            }
        } else {
            Self {
                ceramic: CERAMIC,
                ceramic_off: CERAMIC_OFF,
                ceramic_light: CERAMIC_LIGHT,
                ink: INK,
                soft: SOFT,
                dark: DARK,
                sub: SUB,
                shade: SHADE,
                slate: SLATE,
                is_dark: false,
            }
        }
    }
}

/// True when a third-party foreground window covers its entire monitor (fullscreen video, presentation, or game).
fn fullscreen_active() -> bool {
    if cfg!(test) {
        return false;
    }
    unsafe {
        let fg = GetForegroundWindow();
        if fg.0.is_null() || IsIconic(fg).as_bool() || !IsWindowVisible(fg).as_bool() {
            return false;
        }
        let mut cls = [0u16; 64];
        let n = GetClassNameW(fg, &mut cls);
        if n > 0 {
            let name = String::from_utf16_lossy(&cls[..n as usize]);
            if matches!(name.as_str(), "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd")
                || name.starts_with("sayhand")
            {
                return false;
            }
        }
        let mut wr = RECT::default();
        if GetWindowRect(fg, &mut wr).is_err() {
            return false;
        }
        let mon = MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST);
        let mut mi = MONITORINFO { cbSize: size_of::<MONITORINFO>() as u32, ..Default::default() };
        if !GetMonitorInfoW(mon, &mut mi).as_bool() {
            return false;
        }
        let m = mi.rcMonitor;
        wr.left <= m.left && wr.top <= m.top && wr.right >= m.right && wr.bottom >= m.bottom
    }
}

/// How long a few words stay, and how to begin.
const TROUBLE_STAYS: Duration = Duration::from_secs(12);

fn reading_time(text: &str) -> Duration {
    static SPEED: std::sync::LazyLock<u64> = std::sync::LazyLock::new(|| {
        std::env::var("SONA_NOTICE_PERCENT").ok().and_then(|v| v.parse::<u64>().ok()).unwrap_or(100).clamp(50, 300)
    });
    reading_budget(text, *SPEED)
}

fn reading_budget(text: &str, percent: u64) -> Duration {
    let units: u64 = text.chars().take(600).map(|c| if c == '\n' { 8 } else if c.is_ascii() { 1 } else { 2 }).sum();
    let lower = text.to_ascii_lowercase();
    let important = ["失败", "错误", "无法", "截不到", "注意", "进度", "步骤", "请记住", "error", "failed", "warning"]
        .iter().any(|word| lower.contains(word));
    let floor = if important { 12000 } else if text.contains('\n') || units >= 80 { 10000 } else { 2500 };
    Duration::from_millis(((1400 + units * 90) * percent / 100).clamp(floor, 45000))
}

/// The button shows that it was pressed, then it says that it is over.
const PRESSED_FOR: Duration = Duration::from_millis(190);
const STOPPED_STAYS: Duration = Duration::from_millis(1600);
/// So long the pointer takes on its way home, and catches up on its way out: the work does not wait for it.
const HOME: f32 = 0.9;
const CATCH_UP: f32 = 0.24;
const TAP: f32 = 0.5;
/// So long the strip wobbles when it gets longer or higher under what is typed.
const WOBBLE: f32 = 0.5;
/// The light around the pointer: how far it goes from its middle, and its color.
const GLOW: f32 = 48.0;
const SHINE: Rgb = Rgb(118, 146, 255);
/// How long the ball flies out of the window to its place.
const ARRIVES: f32 = 0.9;
/// P1/P2 durations and geometry constants for Sona Dynamic Island states & interactions.
const SUCCESS_STAYS: Duration = Duration::from_millis(1700);
const ERROR_STAYS: Duration = Duration::from_millis(1500);
const ERROR_SHAKE_S: f32 = 0.55;
const TAP_BOUNCE_S: f32 = 0.34;
const AUTO_COLLAPSE_AFTER: Duration = Duration::from_millis(1800);
const AUTO_HIDE_IDLE: Duration = Duration::from_secs(24);
const EDGE_PAD: f32 = 12.0;
const BOTTOM_PAD: f32 = 56.0;
const PEEK_SHIFT: f32 = 16.0;
const DRAG_THRESHOLD: f32 = 6.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum DockEdge {
    Top,
    Left,
    Right,
    Bottom,
}

impl DockEdge {
    fn as_str(self) -> &'static str {
        match self {
            Self::Top => "top",
            Self::Left => "left",
            Self::Right => "right",
            Self::Bottom => "bottom",
        }
    }

    fn from_str(s: &str) -> Self {
        match s {
            "left" => Self::Left,
            "right" => Self::Right,
            "bottom" => Self::Bottom,
            _ => Self::Top,
        }
    }
}

fn island_pos_path() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE").map(|h| PathBuf::from(h).join(".sayhand").join("island_pos.json"))
}

fn load_dock_pos() -> (DockEdge, f32) {
    let Some(p) = island_pos_path() else { return (DockEdge::Top, 0.5) };
    let Ok(raw) = std::fs::read_to_string(p) else { return (DockEdge::Top, 0.5) };
    let Ok(v) = serde_json::from_str::<serde_json::Value>(&raw) else { return (DockEdge::Top, 0.5) };
    let edge = DockEdge::from_str(v["edge"].as_str().unwrap_or("top"));
    let ratio = v["ratio"].as_f64().unwrap_or(0.5).clamp(0.06, 0.94) as f32;
    (edge, ratio)
}

fn save_dock_pos(edge: DockEdge, ratio: f32) {
    let Some(p) = island_pos_path() else { return };
    if let Some(parent) = p.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let body = serde_json::json!({ "edge": edge.as_str(), "ratio": ratio.clamp(0.06, 0.94) }).to_string();
    let _ = std::fs::write(p, body);
}

/// Keep the newest recognized speech words visible inside the Dynamic Island.
fn live_caption(text: &str) -> String {
    let clean: String = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let chars: Vec<char> = clean.chars().collect();
    if chars.len() <= 22 {
        clean
    } else {
        format!("…{}", chars[chars.len() - 21..].iter().collect::<String>())
    }
}

/// Whether there is anything behind the ball.
#[derive(Clone, Debug, PartialEq)]
pub enum Engine {
    /// Nothing to work with yet: there is no ball.
    Off,
    Starting,
    On,
    /// It could not start: what to say, what the button beside it says, and why.
    Trouble { text: String, button: String, why: String },
}

/// What the user wants.
#[derive(Clone, Debug, PartialEq)]
pub enum Wish {
    Press(Press),
    /// The button beside this was pressed.
    Mend(Trouble),
    /// This was typed.
    Line(String),
}

// ---- what is shown ----

/// What stands at the right end.
#[derive(Clone, Debug, PartialEq)]
enum Right {
    Nothing,
    Stop,
    Answer,
    Mend(String),
}

/// What the ball does.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Pose {
    Rest,
    Hear,
    Think,
    /// Grey.
    Off,
}

#[derive(Clone, Debug, PartialEq)]
struct Look {
    text: String,
    note: String,
    right: Right,
    pose: Pose,
    /// There is a button that opens the microphone.
    mic: bool,
    typing: Option<Room>,
}

impl Look {
    fn ball(pose: Pose) -> Self {
        Self { text: String::new(), note: String::new(), right: Right::Nothing, pose, mic: false, typing: None }
    }

    fn words(text: &str, right: Right, pose: Pose) -> Self {
        Self { text: text.into(), right, ..Self::ball(pose) }
    }

    /// The ball stands alone, without anything white behind it.
    fn bare(&self) -> bool {
        self.text.is_empty() && self.note.is_empty() && self.typing.is_none()
    }
}

/// Everything the ball knows.
struct State {
    face: Face,
    engine: Engine,
    note: Option<(String, Instant)>,
    hint: Option<(String, Instant)>,
    trouble: Option<(Trouble, Instant)>,
    typing: Option<Room>,
    /// When the user stopped it, and what was to be seen then.
    stopped: Option<(Instant, Look)>,
    /// The user does not want to see it as long as nothing goes on.
    hidden: bool,
    /// Transient feedback state (success checkmark, error shake+red halo, reply rhythm).
    outcome: Option<(Outcome, Instant)>,
}

impl State {
    fn outcome_stays(o: Outcome) -> Duration {
        match o {
            Outcome::Success => SUCCESS_STAYS,
            Outcome::Error => ERROR_STAYS,
            Outcome::Reply(ms) => Duration::from_millis(ms.clamp(1200, 5000) as u64),
        }
    }

    fn active_outcome(&self, now: Instant) -> Option<(Outcome, f32, Duration)> {
        let (o, at) = self.outcome?;
        let dur = Self::outcome_stays(o);
        let el = now.saturating_duration_since(at);
        (el < dur).then_some((o, el.as_secs_f32() / dur.as_secs_f32(), el))
    }
    /// None: there is no ball.
    fn look(&self, now: Instant) -> Option<Look> {
        let fresh = |t: Instant, stays| now.saturating_duration_since(t) < stays;
        let f = &self.face;
        let mut look = match (&self.engine, &self.stopped) {
            (Engine::Off, _) => return None,
            (Engine::Trouble { text, button, why }, _) => return Some(Look { note: why.clone(), ..Look::words(text, Right::Mend(button.clone()), Pose::Off) }),
            _ if self.typing.is_some() => return Some(Look { typing: self.typing, mic: !f.typed_only && !f.mic, ..Look::ball(Pose::Rest) }),
            (_, Some((at, was))) if fresh(*at, PRESSED_FOR) => return Some(was.clone()),
            (_, Some((at, _))) if fresh(*at, STOPPED_STAYS) => return Some(Look::words(t("已停止", "Stopped"), Right::Nothing, Pose::Off)),
            (Engine::Starting, _) => Look::ball(Pose::Think),
            (Engine::On, _) => self.at_work(now),
        };
        if let Some((text, _)) = self.note.as_ref().filter(|n| look.note.is_empty() && look.right != Right::Answer && fresh(n.1, reading_time(&n.0))) {
            look.note = text.clone();
        }
        // whoever is listened to can see it, always
        (!self.hidden || !look.bare() || f.mic).then_some(look)
    }

    fn at_work(&self, now: Instant) -> Look {
        let f = &self.face;
        if let Some(q) = &f.question {
            return Look::words(q, Right::Answer, Pose::Rest);
        }
        if let Some((x, _)) = self.trouble.filter(|x| x.0.cure().is_some() || now.saturating_duration_since(x.1) < TROUBLE_STAYS) {
            return Look::words(&x.text(), if x.cure().is_some() { Right::Mend(x.button().into()) } else { Right::Nothing }, Pose::Off);
        }
        if f.lost {
            return Look::words(t("语音未连接", "Voice is offline"), Right::Mend(t("连接", "Connect").into()), Pose::Off);
        }
        if let Some(b) = f.bar.as_ref().filter(|b| b.stop || !f.live) {
            let pose = if f.hears { Pose::Hear } else if b.moves { Pose::Think } else { Pose::Rest };
            let live_words = ((f.mic || f.hears) && !f.live_text.is_empty()).then(|| live_caption(&f.live_text));
            let label = live_words.as_deref().unwrap_or_else(|| short(&b.text));
            return Look::words(label, if b.stop || f.mic { Right::Stop } else { Right::Nothing }, pose);
        }
        if let Some((text, _)) = self.hint.as_ref().filter(|h| now.saturating_duration_since(h.1) < reading_time(&h.0)) {
            return Look::words(text, Right::Nothing, Pose::Rest);
        }
        match (f.live, f.open, f.up) {
            (true, true, true) => {
                let live_words = (f.hears && !f.live_text.is_empty()).then(|| live_caption(&f.live_text));
                let label = live_words.as_deref().unwrap_or_else(|| t("聆听中", "Listening"));
                Look::words(label, Right::Stop, if f.hears { Pose::Hear } else { Pose::Rest })
            }
            (true, true, false) => Look::ball(Pose::Think),
            (_, false, _) => Look::ball(Pose::Off),
            _ if f.mic => {
                let live_words = (!f.live_text.is_empty()).then(|| live_caption(&f.live_text));
                let label = live_words.as_deref().unwrap_or_else(|| t("聆听中", "Listening"));
                Look::words(label, Right::Stop, Pose::Hear)
            }
            _ => Look::ball(if f.hears { Pose::Hear } else { Pose::Rest }),
        }
    }

    /// When the look changes without anybody saying anything.
    fn next(&self, now: Instant) -> Option<Duration> {
        let left = |since: Option<Instant>, stays: Duration| since.and_then(|s| (s + stays).checked_duration_since(now));
        let stopped = self.stopped.as_ref().map(|s| s.0);
        let outcome = self.outcome.and_then(|(o, at)| (at + Self::outcome_stays(o)).checked_duration_since(now));
        let expires = |n: &(String, Instant)| left(Some(n.1), reading_time(&n.0));
        let error = self.trouble.filter(|x| x.0.cure().is_none()).map(|x| x.1);
        [left(stopped, PRESSED_FOR), left(stopped, STOPPED_STAYS), self.note.as_ref().and_then(expires),
            left(error, TROUBLE_STAYS), self.hint.as_ref().and_then(expires), outcome].into_iter().flatten().min()
    }

    // Shift only live clocks. A later hover must never resurrect an expired notification.
    fn pause_reading(&mut self, from: Instant, now: Instant) {
        let shift = |at: &mut Instant, duration| {
            if from.saturating_duration_since(*at) < duration {
                *at = now - from.saturating_duration_since(*at);
            }
        };
        for (text, at) in [&mut self.note, &mut self.hint].into_iter().flatten() {
            shift(at, reading_time(text));
        }
        if let Some((_, at)) = &mut self.trouble {
            shift(at, TROUBLE_STAYS);
        }
    }

    fn dismiss_notice(&mut self, shown: &Look) -> bool {
        if self.face.question.is_some() || self.engine != Engine::On { return false; }
        if !shown.note.is_empty() {
            if self.note.as_ref().is_some_and(|n| n.0 == shown.note) { self.note = None; }
        } else if self.trouble.is_some_and(|x| x.0.text() == shown.text) {
            self.trouble = None;
        } else if self.hint.as_ref().is_some_and(|h| h.0 == shown.text) {
            self.hint = None;
        } else {
            return false;
        }
        true
    }

    fn told(&mut self, f: Front) {
        match f {
            Front::Face(face) => {
                let (old, now) = (&self.face, Instant::now());
                if face.mic && !old.mic || face.bar.is_some() && old.bar.is_none() || face.question.is_some() {
                    // it goes on already
                    self.stopped = None;
                } else if self.stopped.is_none() && !self.hidden && self.trouble.is_none() && old.live && old.open && !face.open && !face.lost {
                    // switched off in some other way than with the button
                    self.stopped = Some((now.checked_sub(PRESSED_FOR).unwrap_or(now), Look::ball(Pose::Off)));
                }
                if face.hears && !old.hears || face.bar.is_some() && old.bar.is_none() {
                    // they try it again
                    self.trouble = None;
                }
                self.face = face;
            }
            Front::Trouble(x) => {
                let now = Instant::now();
                if let (Some(new), Some((old, at))) = (x, self.trouble)
                    && new == old && (old.cure().is_some() || now.duration_since(at) < TROUBLE_STAYS)
                {
                    return;
                }
                if x.is_some() {
                    self.outcome = Some((Outcome::Error, now));
                }
                self.trouble = x.map(|x| (x, now));
            }
            Front::Note(text) => {
                let now = Instant::now();
                if self.note.as_ref().is_some_and(|n| n.0 == text && now.duration_since(n.1) < reading_time(&text)) {
                    return;
                }
                let ms = (text.chars().count() as u32 * 110).clamp(1600, 4200);
                if self.active_outcome(now).is_none() {
                    self.outcome = Some((Outcome::Reply(ms), now));
                }
                self.note = Some((text, now));
            }
            Front::Outcome(o) => self.outcome = Some((o, Instant::now())),
            Front::Zoom(_) | Front::Appearance => {}
        }
    }

    /// The user has pressed the button. That is to be seen at once, whatever the work still has to finish.
    fn stop(&mut self, now: Instant) {
        if self.stopped.as_ref().is_none_or(|s| now.saturating_duration_since(s.0) > STOPPED_STAYS)
            && let Some(was) = self.look(now)
        {
            self.stopped = Some((now, Look { pose: Pose::Off, ..was }));
        }
    }

    /// Nothing is being done that the user has to see, so the ball may go.
    fn idle(&self) -> bool {
        let f = &self.face;
        self.engine == Engine::On && f.question.is_none() && !f.bar.as_ref().is_some_and(|b| b.stop)
    }

    /// How far the button is with going in and coming out, 0 to 1.
    fn pushed(&self, now: Instant) -> Option<f32> {
        let (at, _) = self.stopped.as_ref()?;
        Some(now.saturating_duration_since(*at).as_secs_f32() / PRESSED_FOR.as_secs_f32()).filter(|p| *p < 1.0)
    }

    /// The ball gives a start when it is over.
    fn start(&self, now: Instant) -> f32 {
        let since = |at: &Instant| now.saturating_duration_since(*at).as_secs_f32() - PRESSED_FOR.as_secs_f32();
        // Compress, then settle with a smaller overshoot. Both endpoints have zero velocity.
        let Some((at, _)) = &self.stopped else { return 0.0 };
        let t = since(at) / 0.42;
        if !(0.0..1.0).contains(&t) { return 0.0; }
        let (phase, amplitude) = if t < 0.42 {
            (t / 0.42, 1.0)
        } else {
            ((t - 0.42) / 0.58, -0.34)
        };
        amplitude * (std::f32::consts::PI * phase).sin().powi(2)
    }
}

/// The bar says it at more length, for those who read it in the terminal as well.
fn short(text: &str) -> &str {
    match text {
        "聆听中" => t("聆听中", "Listening"),
        "执行中" => t("执行中", "Working"),
        "正在转写" => t("识别中", "Transcribing"),
        "等待用户操作" => t("等待操作", "Your turn"),
        other => other,
    }
}

// ---- where everything is ----

/// In units from the top left corner of the strip.
#[derive(Clone, Debug, PartialEq)]
struct Layout {
    w: f32,
    h: f32,
    top: f32,
    text: String,
    text_w: f32,
    note: String,
    /// Left, top, width, height.
    note_at: [f32; 4],
    /// The button that opens the microphone, if there is one; and the middle of the little cross, whether or not that is to be seen.
    mic: Option<[f32; 4]>,
    cross: (f32, f32),
    /// What can be pressed, and what is written on it.
    buttons: Vec<(Press, [f32; 4], String)>,
}

/// `k`: pixels per unit; texts are measured as they will be drawn.
fn layout(l: &Look, m: &impl Measure, k: f32) -> Layout {
    if let Some(r) = &l.typing {
        let (w, h) = (if r.long { LONG } else { SHORT }, HIGH + (r.rows - 1) as f32 * r.row as f32 / k);
        let mic = l.mic.then_some([w - 7.0 - MIC, h - 7.0 - MIC, MIC, MIC]);
        return Layout { w, h, top: TOP, text: String::new(), text_w: 0.0, note: String::new(), note_at: [0.0; 4], mic, cross: (w + CROSS_AT.0, CROSS_AT.1), buttons: vec![] };
    }
    let wide = |s: &str| m.text(s, FONT * k, 1e4).0 / k;
    let (mut text, mut note) = (l.text.clone(), l.note.clone());
    // what the user has to agree to is never cut off
    if l.right == Right::Answer && wide(&text) > WIDE {
        note = std::mem::replace(&mut text, t("需要确认", "Please confirm").into());
    }
    if wide(&text) > WIDE {
        while !text.is_empty() && wide(&format!("{text}…")) > WIDE {
            text.pop();
        }
        text.push('…');
    }
    let text_w = if text.is_empty() { 0.0 } else { wide(&text) };
    let end = WORDS + text_w;
    let (yes, no) = (t("确认", "Yes"), t("取消", "No"));
    let mut buttons = vec![];
    let mut w = match &l.right {
        _ if text.is_empty() => HIGH,
        Right::Nothing => end + 18.0,
        Right::Stop => end + 50.0,
        Right::Answer => end + 14.0 + 54.0 + 6.0 + 54.0 + 6.0,
        Right::Mend(b) => end + 14.0 + wide(b) + 26.0 + 6.0,
    };
    let (mut h, mut note_at) = (HIGH, [0.0; 4]);
    if !note.is_empty() {
        let (nw, nh) = m.text(&note, FONT * k, NOTE_WIDE * k);
        let (nw, nh, y) = (nw / k, (nh / k).min(NOTE_HIGH), if text.is_empty() { 11.0 } else { 41.0 });
        w = w.max(WORDS + nw + 24.0);
        h = (y + nh + 11.0).max(HIGH);
        note_at = [WORDS, y, nw + 1.0, nh];
    }
    match &l.right {
        Right::Stop => buttons.push((Press::Stop, [w - HIGH, 0.0, HIGH, HIGH], String::new())),
        Right::Answer => {
            buttons.push((Press::Yes, [w - 60.0, 6.0, 54.0, 32.0], yes.into()));
            buttons.push((Press::No, [w - 120.0, 6.0, 54.0, 32.0], no.into()));
        }
        Right::Mend(b) => {
            let bw = wide(b) + 26.0;
            buttons.push((Press::Mend, [w - bw - 6.0, 6.0, bw, 32.0], b.clone()));
        }
        Right::Nothing => {}
    }
    let cross = (w + if l.bare() { CROSS_ALONE } else { CROSS_AT.0 }, CROSS_AT.1);
    Layout { w, h, top: TOP, text, text_w, note, note_at, mic: None, cross, buttons }
}

impl Layout {
    /// What can be pressed, on the desktop. While the user types the strip belongs to the box they type in. `cross`: it is to be seen.
    #[allow(dead_code)]
    fn areas(&self, screen: [i32; 4], k: f32, typing: bool, cross: bool) -> Vec<(Press, [i32; 4])> {
        let origin = (screen[0] as f32 + (screen[2] as f32 - self.w * k) / 2.0, screen[1] as f32 + self.top * k);
        self.areas_at(origin, screen, k, typing, cross)
    }

    fn areas_at(&self, (x, y): (f32, f32), screen: [i32; 4], k: f32, typing: bool, cross: bool) -> Vec<(Press, [i32; 4])> {
        let on = |[l, t, w, h]: [f32; 4]| [(x + l * k) as i32, ((y + t * k) as i32).max(screen[1]), (x + (l + w) * k).ceil() as i32, (y + (t + h) * k).ceil() as i32];
        let whole = (if typing { Press::Field } else { Press::Ball }, on([0.0, 0.0, self.w, self.h]));
        let half = CROSS / 2.0 + 2.0;
        let cross = cross.then(|| (Press::Hide, on([self.cross.0 - half, self.cross.1 - half, 2.0 * half, 2.0 * half])));
        // easier to hit than it looks
        let mic = self.mic.map(|[l, t, w, h]| (Press::Mic, on([l - 4.0, t - 4.0, w + 8.0, h + 8.0])));
        cross.into_iter().chain(mic).chain(self.buttons.iter().map(|(p, r, _)| (*p, on(*r)))).chain([whole]).collect()
    }
}

/// Where the text is to be seen, on the desktop, in a strip with its corner here (pixels) that is so large (units): between the ball and the
/// microphone. `row`: height of a line in pixels.
fn field((x, y): (f32, f32), (w, h): (f32, f32), row: i32, k: f32) -> [i32; 4] {
    let edge = (HIGH * k - row as f32) / 2.0;
    [x + WORDS * k, y + edge, x + (w - SIDE) * k, y + h * k - edge].map(|v| v.round() as i32)
}

// ---- movement ----

/// A curve as in CSS, from 0, 0 to 1, 1.
fn curve([x1, y1, x2, y2]: [f32; 4], x: f32) -> f32 {
    let at = |a: f32, b: f32, t: f32| 3.0 * a * t * (1.0 - t).powi(2) + 3.0 * b * t * t * (1.0 - t) + t.powi(3);
    let (mut lo, mut hi) = (0.0, 1.0);
    for _ in 0..18 {
        let mid = (lo + hi) / 2.0;
        if at(x1, x2, mid) < x { lo = mid } else { hi = mid }
    }
    at(y1, y2, (lo + hi) / 2.0)
}

const SPRING: [f32; 4] = [0.32, 1.25, 0.5, 1.0];
const EVEN: [f32; 4] = [0.45, 0.05, 0.25, 1.0];
const PLAIN: [f32; 4] = [0.25, 0.1, 0.25, 1.0];

/// So long a spring needs to come to rest.
const SWINGS: f32 = 0.62;

/// A spring that is let go, from 0 to 1 while `t` does the same: too far, back, and there.
fn swing(t: f32) -> f32 {
    let (soft, quick, s) = (0.52f32, 13.0, SWINGS * t);
    let d = quick * (1.0 - soft * soft).sqrt();
    let left = (-soft * quick * s).exp() * ((d * s).cos() + soft * quick / d * (d * s).sin());
    1.0 - left * (1.0 - t.powi(4))
}

#[derive(Clone, Copy)]
enum By {
    Curve([f32; 4]),
    Swing,
}

/// A number on its way to another.
struct Glide {
    from: f32,
    to: f32,
    since: Instant,
    secs: f32,
    by: By,
}

impl Glide {
    fn new(at: f32, secs: f32, by: [f32; 4]) -> Self {
        Self { from: at, to: at, since: Instant::now() - Duration::from_secs(9), secs, by: By::Curve(by) }
    }

    fn swinging(at: f32) -> Self {
        Self { by: By::Swing, ..Self::new(at, SWINGS, PLAIN) }
    }

    fn at(&self, now: Instant) -> f32 {
        let t = now.saturating_duration_since(self.since).as_secs_f32() / self.secs;
        if t >= 1.0 {
            return self.to;
        }
        let far = match self.by {
            By::Curve(c) => curve(c, t),
            By::Swing => swing(t),
        };
        self.from + (self.to - self.from) * far
    }

    fn go(&mut self, to: f32, now: Instant) {
        if to != self.to {
            (self.from, self.to, self.since) = (self.at(now), to, now);
        }
    }

    fn jump(&mut self, to: f32) {
        (self.from, self.to) = (to, to);
    }

    fn moves(&self, now: Instant) -> bool {
        self.from != self.to && now.saturating_duration_since(self.since).as_secs_f32() < self.secs
    }
}

// ---- drawing ----

/// Premultiplied BGRA.
#[derive(Clone)]
struct Picture {
    w: usize,
    h: usize,
    px: Vec<u8>,
}

impl Picture {
    fn new(w: usize, h: usize) -> Self {
        Self { w, h, px: vec![0; w * h * 4] }
    }

    /// One of the pictures that came with the program, so many pixels wide.
    fn read(png: &[u8], side: usize) -> Result<Self> {
        let mut im = image::load_from_memory(png)?.into_rgba32f();
        // edges stay clean only if colors count as much as they are solid
        for p in im.pixels_mut() {
            let a = p.0[3];
            p.0[..3].iter_mut().for_each(|c| *c *= a);
        }
        let im = image::imageops::resize(&im, side as u32, side as u32, image::imageops::FilterType::Lanczos3);
        let to = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
        let px = im.pixels().flat_map(|p| {
            let a = p.0[3].clamp(0.0, 1.0);
            [to(p.0[2].min(a)), to(p.0[1].min(a)), to(p.0[0].min(a)), to(a)]
        });
        Ok(Self { w: side, h: side, px: px.collect() })
    }

    /// Light that gets weaker towards its edge, which is `r` pixels from the middle. It makes the pointer easy to find on any background.
    fn glow(r: f32) -> Self {
        let side = (2.0 * r).ceil() as usize + 2;
        let (mut p, mid) = (Self::new(side, side), side as f32 / 2.0);
        for y in 0..side {
            for x in 0..side {
                let far = ((x as f32 + 0.5 - mid).hypot(y as f32 + 0.5 - mid) / r).min(1.0);
                let a = 0.6 * (1.0 - far * far).powi(2);
                p.over(y * side + x, [SHINE.2 as f32 * a, SHINE.1 as f32 * a, SHINE.0 as f32 * a, 255.0 * a]);
            }
        }
        p
    }

    /// Lay one pixel on top; `c` is premultiplied, 0 to 255.
    fn over(&mut self, i: usize, c: [f32; 4]) {
        let p = &mut self.px[i * 4..][..4];
        let rest = 1.0 - c[3] / 255.0;
        for (p, c) in p.iter_mut().zip(c) {
            *p = (c + *p as f32 * rest).round().min(255.0) as u8;
        }
    }

    /// A shape given by the distance of a point to its edge, negative inside.
    fn fill(&mut self, [x0, y0, x1, y1]: [f32; 4], color: Rgb, alpha: f32, away: impl Fn(f32, f32) -> f32) {
        let (xs, ys) = ((x0 - 1.0).max(0.0) as usize..((x1 + 2.0).max(0.0) as usize).min(self.w), (y0 - 1.0).max(0.0) as usize..((y1 + 2.0).max(0.0) as usize).min(self.h));
        for y in ys {
            for x in xs.clone() {
                let a = (0.5 - away(x as f32 + 0.5, y as f32 + 0.5)).clamp(0.0, 1.0) * alpha;
                if a > 0.0 {
                    self.over(y * self.w + x, [color.2 as f32 * a, color.1 as f32 * a, color.0 as f32 * a, 255.0 * a]);
                }
            }
        }
    }

    fn round(&mut self, r: [f32; 4], radius: f32, color: Rgb, alpha: f32) {
        self.fill([r[0], r[1], r[0] + r[2], r[1] + r[3]], color, alpha, |x, y| rounded(r, radius, x, y));
    }

    /// A line with round ends.
    fn line(&mut self, a: (f32, f32), b: (f32, f32), thick: f32, color: Rgb, alpha: f32) {
        let (r, d) = (thick / 2.0, (b.0 - a.0, b.1 - a.1));
        let around = [a.0.min(b.0) - r, a.1.min(b.1) - r, a.0.max(b.0) + r, a.1.max(b.1) + r];
        self.fill(around, color, alpha, |x, y| {
            let t = (((x - a.0) * d.0 + (y - a.1) * d.1) / (d.0 * d.0 + d.1 * d.1).max(1e-6)).clamp(0.0, 1.0);
            (x - a.0 - d.0 * t).hypot(y - a.1 - d.1 * t) - r
        });
    }

    /// Another picture on top, `side` pixels wide with its corner at `at`. `mask`: how much of it may be seen at each pixel.
    fn stamp(&mut self, p: &Picture, at: (f32, f32), side: f32, alpha: f32, mask: Option<&[u8]>) {
        self.stamp_rotated(p, at, side, alpha, mask, 0.0);
    }

    // Rotate only the relief inside the circular recess. Keep the case and its shadow fixed.
    fn stamp_rotated(&mut self, p: &Picture, at: (f32, f32), side: f32, alpha: f32, mask: Option<&[u8]>, angle: f32) {
        let (sin, cos) = angle.sin_cos();
        if alpha <= 0.0 || side < 1.0 {
            return;
        }
        let (step, tall) = (p.w as f32 / side, side * p.h as f32 / p.w as f32);
        let get = |x: i32, y: i32, c: usize| if x < 0 || y < 0 || x >= p.w as i32 || y >= p.h as i32 { 0.0 } else { p.px[(y as usize * p.w + x as usize) * 4 + c] as f32 };
        for y in at.1.floor().max(0.0) as usize..((at.1 + tall).ceil().max(0.0) as usize).min(self.h) {
            for x in at.0.floor().max(0.0) as usize..((at.0 + side).ceil().max(0.0) as usize).min(self.w) {
                let (u, v) = ((x as f32 + 0.5 - at.0) * step - 0.5, (y as f32 + 0.5 - at.1) * step - 0.5);
                let (u, v) = if angle != 0.0 {
                    let center = (p.w as f32 - 1.0) * 0.5;
                    let (dx, dy) = (u - center, v - center);
                    if dx * dx + dy * dy < (p.w as f32 * 0.24).powi(2) {
                        (center + cos * dx + sin * dy, center - sin * dx + cos * dy)
                    } else { (u, v) }
                } else { (u, v) };
                let (i, j, fu, fv) = (u.floor() as i32, v.floor() as i32, u - u.floor(), v - v.floor());
                let k = alpha * mask.map_or(1.0, |m| m[y * self.w + x] as f32 / 255.0);
                let c = std::array::from_fn(|c| ((get(i, j, c) * (1.0 - fu) + get(i + 1, j, c) * fu) * (1.0 - fv) + (get(i, j + 1, c) * (1.0 - fu) + get(i + 1, j + 1, c) * fu) * fv) * k);
                self.over(y * self.w + x, c);
            }
        }
    }

    /// Composite another equal-sized premultiplied picture directly on top of `self`.
    fn blend_over(&mut self, src: &Picture) {
        debug_assert_eq!(self.px.len(), src.px.len());
        for (dst, sp) in self.px.chunks_exact_mut(4).zip(src.px.chunks_exact(4)) {
            let sa = sp[3];
            if sa == 0 {
                continue;
            }
            if sa == 255 {
                dst.copy_from_slice(sp);
                continue;
            }
            let rest = 1.0 - sa as f32 / 255.0;
            for (d, &s) in dst.iter_mut().zip(sp) {
                *d = (s as f32 + *d as f32 * rest).round().min(255.0) as u8;
            }
        }
    }

    /// Seamless Morphing Ceramic stamp: at `morph = 0.0` draws the complete Direction B ceramic squircle tile;
    /// as `morph -> 1.0` smoothly dissolves the outer square bezel into the continuous Ceramic Island slab while
    /// keeping the sculpted recessed circular bowl 100% crisp and color-matched (`lift_rgb`) to the island interior.
    fn stamp_ceramic_morph(&mut self, p: &Picture, at: (f32, f32), side: f32, alpha: f32, morph: f32, lift_rgb: [f32; 3]) {
        if alpha <= 0.0 || side < 1.0 {
            return;
        }
        let m = morph.clamp(0.0, 1.0);
        if m <= 0.001 {
            self.stamp(p, at, side, alpha, None);
            return;
        }
        let (step, tall) = (p.w as f32 / side, side * p.h as f32 / p.w as f32);
        let center = (p.w as f32 - 1.0) * 0.5;
        let inv_w = 1.0 / p.w as f32;
        let get = |x: i32, y: i32, c: usize| if x < 0 || y < 0 || x >= p.w as i32 || y >= p.h as i32 { 0.0 } else { p.px[(y as usize * p.w + x as usize) * 4 + c] as f32 };
        let x0 = at.0.floor().max(0.0) as usize;
        let y0 = at.1.floor().max(0.0) as usize;
        let x1 = ((at.0 + side).ceil().max(0.0) as usize).min(self.w);
        let y1 = ((at.1 + tall).ceil().max(0.0) as usize).min(self.h);
        for y in y0..y1 {
            let v = (y as f32 + 0.5 - at.1) * step - 0.5;
            let dy = (v - center) * inv_w;
            for x in x0..x1 {
                let u = (x as f32 + 0.5 - at.0) * step - 0.5;
                let dx = (u - center) * inv_w;
                let rn = dx.hypot(dy);
                // Keep carved circular bowl (`rn <= 0.308`) crisp; feather smoothly across flat bezel (`0.308..0.344`)
                let bowl_mask = if rn <= 0.308 {
                    1.0
                } else if rn >= 0.344 {
                    0.0
                } else {
                    let t = (0.344 - rn) / (0.344 - 0.308);
                    t * t * (3.0 - 2.0 * t)
                };
                let k = alpha * (1.0 - m * (1.0 - bowl_mask));
                if k <= 0.002 {
                    continue;
                }
                let (i, j, fu, fv) = (u.floor() as i32, v.floor() as i32, u - u.floor(), v - v.floor());
                let mut c = std::array::from_fn(|ch| ((get(i, j, ch) * (1.0 - fu) + get(i + 1, j, ch) * fu) * (1.0 - fv) + (get(i, j + 1, ch) * (1.0 - fu) + get(i + 1, j + 1, ch) * fu) * fv) * k);
                // Subtle warm glaze lift near the bowl lip so its outer bezel matches `CERAMIC` pixel-for-pixel
                let a_norm = (c[3] / 255.0).clamp(0.0, 1.0);
                if a_norm > 0.002 {
                    let lip = ((rn - 0.25) / 0.075).clamp(0.0, 1.0) * m;
                    let lift_w = (0.35 + 0.65 * lip) * m * a_norm;
                    c[0] = (c[0] + lift_rgb[2] * lift_w).clamp(0.0, c[3]);
                    c[1] = (c[1] + lift_rgb[1] * lift_w).clamp(0.0, c[3]);
                    c[2] = (c[2] + lift_rgb[0] * lift_w).clamp(0.0, c[3]);
                }
                self.over(y * self.w + x, c);
            }
        }
    }

    /// Soft radial squircle/rounded-rect aura around either the standalone ceramic icon or the full expanded Ceramic Island.
    fn draw_soft_halo_rect(&mut self, rect: [f32; 4], corner_r: f32, spread: f32, color: Rgb, alpha: f32) {
        if alpha <= 0.002 || spread <= 0.5 {
            return;
        }
        let x0 = (rect[0] - spread - 2.0).max(0.0) as usize;
        let y0 = (rect[1] - spread - 2.0).max(0.0) as usize;
        let x1 = ((rect[0] + rect[2] + spread + 2.0).ceil() as usize).min(self.w);
        let y1 = ((rect[1] + rect[3] + spread + 2.0).ceil() as usize).min(self.h);
        for y in y0..y1 {
            for x in x0..x1 {
                let d = rounded(rect, corner_r, x as f32 + 0.5, y as f32 + 0.5);
                if d < spread {
                    let t = (1.0 - (d.max(0.0) / spread)).clamp(0.0, 1.0);
                    let a = t * t * alpha;
                    if a > 0.002 {
                        self.over(y * self.w + x, [color.2 as f32 * a, color.1 as f32 * a, color.0 as f32 * a, 255.0 * a]);
                    }
                }
            }
        }
    }

    /// Enhanced warm contact shadow when hovered (adapts smoothly to bare tile or full Ceramic Island).
    fn draw_hover_shadow_rect(&mut self, rect: [f32; 4], corner_r: f32, down: f32, blur: f32, alpha: f32) {
        if alpha <= 0.002 {
            return;
        }
        let srect = [rect[0], rect[1] + down, rect[2], rect[3]];
        let x0 = (srect[0] - blur - 2.0).max(0.0) as usize;
        let y0 = (srect[1] - blur - 2.0).max(0.0) as usize;
        let x1 = ((srect[0] + srect[2] + blur + 2.0).ceil() as usize).min(self.w);
        let y1 = ((srect[1] + srect[3] + blur + 2.0).ceil() as usize).min(self.h);
        for y in y0..y1 {
            for x in x0..x1 {
                let d = rounded(srect, corner_r, x as f32 + 0.5, y as f32 + 0.5);
                if d < blur {
                    let t = (1.0 - (d.max(0.0) / blur)).clamp(0.0, 1.0);
                    let a = t * t * alpha;
                    if a > 0.002 {
                        self.over(y * self.w + x, [SHADE.2 as f32 * a, SHADE.1 as f32 * a, SHADE.0 as f32 * a, 255.0 * a]);
                    }
                }
            }
        }
    }

    /// Procedural warm-charcoal dark ceramic squircle tile + sculpted recessed circular dish
    /// matching Sona's Direction B geometry in dark mode (`morph`: 0 = standalone tile, 1 = merged into dark island).
    fn draw_dark_ceramic_tile(&mut self, mid: (f32, f32), draw_side: f32, grey: f32, morph: f32) {
        let half = draw_side * 0.386;
        let rect = [mid.0 - half, mid.1 - half, half * 2.0, half * 2.0];
        let cr = half * 0.48;
        let dish_r = draw_side * 0.258;
        let g = grey.clamp(0.0, 1.0);
        let tile_a = (1.0 - morph).clamp(0.0, 1.0);
        let base_r = 42.0 + 6.0 * g;
        let base_g = 39.0 + 6.0 * g;
        let base_b = 36.0 + 6.0 * g;
        let x0 = ((rect[0] - 4.0).floor() as isize).clamp(0, self.w as isize) as usize;
        let y0 = ((rect[1] - 4.0).floor() as isize).clamp(0, self.h as isize) as usize;
        let x1 = ((rect[0] + rect[2] + 4.0).ceil() as isize).clamp(0, self.w as isize) as usize;
        let y1 = ((rect[1] + rect[3] + 4.0).ceil() as isize).clamp(0, self.h as isize) as usize;
        for y in y0..y1 {
            let fy = y as f32 + 0.5;
            for x in x0..x1 {
                let fx = x as f32 + 0.5;
                let dx = fx - mid.0;
                let dy = fy - mid.1;
                let dist = dx.hypot(dy);
                let in_dish = (dish_r + 1.5 - dist).clamp(0.0, 1.0);
                let d_sq = rounded(rect, cr, fx, fy);
                let in_sq = (0.5 - d_sq).clamp(0.0, 1.0);
                if in_sq <= 0.0 {
                    continue;
                }
                let alpha = if in_dish > 0.0 {
                    (in_dish + tile_a * (1.0 - in_dish)) * in_sq
                } else {
                    tile_a * in_sq
                };
                if alpha <= 0.002 {
                    continue;
                }
                let (mut r, mut gr, mut b) = (base_r, base_g, base_b);
                if tile_a > 0.01 && d_sq > -4.0 {
                    let edge = ((-d_sq).max(0.0) / 4.0).clamp(0.0, 1.0);
                    let bevel = (1.0 - edge) * (1.0 - edge);
                    let light = (-dx - dy) / (half * 2.0);
                    let delta = (14.0 * light - 4.0) * bevel * tile_a;
                    r += delta;
                    gr += delta;
                    b += delta;
                }
                if in_dish > 0.0 {
                    // Sculpted recessed circular bowl: darker top-left wall, warm subtle rim catchlight bottom-right
                    let nr = (dist / dish_r).clamp(0.0, 1.0);
                    let dir = (dx + dy) / (dish_r * 1.414);
                    let bowl = -11.0 * (1.0 - nr * nr * 0.45) + 12.0 * dir * nr * nr;
                    r += bowl * in_dish;
                    gr += bowl * in_dish;
                    b += bowl * 0.96 * in_dish;
                }
                let i = (y * self.w + x) * 4;
                let a = alpha.clamp(0.0, 1.0);
                let sr = r.clamp(0.0, 255.0);
                let sg = gr.clamp(0.0, 255.0);
                let sb = b.clamp(0.0, 255.0);
                let inv = 1.0 - a;
                self.px[i] = (sb * a + self.px[i] as f32 * inv).round().clamp(0.0, 255.0) as u8;
                self.px[i + 1] = (sg * a + self.px[i + 1] as f32 * inv).round().clamp(0.0, 255.0) as u8;
                self.px[i + 2] = (sr * a + self.px[i + 2] as f32 * inv).round().clamp(0.0, 255.0) as u8;
                self.px[i + 3] = ((a + (self.px[i + 3] as f32 / 255.0) * inv) * 255.0).round().clamp(0.0, 255.0) as u8;
            }
        }
    }

    /// Sona's signature 3 anodized burnt-orange 3D acoustic pill bars rendered inside the recessed ceramic dish.
    /// `heights` are normalized bar heights (at rest: `[0.188, 0.367, 0.250]`). Supports smooth inertial rotation and voice-reactive bounce.
    fn draw_sona_bars(&mut self, (cx, cy): (f32, f32), unit: f32, heights: [f32; 3], angle: f32, grey: f32, alpha: f32) {
        if alpha <= 0.005 || unit < 4.0 {
            return;
        }
        let dish_r = unit * 0.255;
        let bound = dish_r + 3.0;
        let x0 = (cx - bound).max(0.0) as usize;
        let y0 = (cy - bound).max(0.0) as usize;
        let x1 = ((cx + bound).ceil() as usize).min(self.w);
        let y1 = ((cy + bound).ceil() as usize).min(self.h);
        let (sin, cos) = angle.sin_cos();
        let half_w = unit * 0.047;
        let offsets = [-0.127 * unit, 0.0, 0.127 * unit];
        let max_hh = |ox: f32| -> f32 {
            // Keep bars neatly inside the recessed dish even at peak volume
            let r_lim = (unit * 0.218).max(half_w + 1.0);
            ((r_lim * r_lim - ox * ox).max(0.0)).sqrt().max(half_w)
        };
        let half_hs = [
            (heights[0] * 0.5 * unit).clamp(half_w, max_hh(offsets[0])),
            (heights[1] * 0.5 * unit).clamp(half_w, max_hh(offsets[1])),
            (heights[2] * 0.5 * unit).clamp(half_w, max_hh(offsets[2])),
        ];
        let sh_dx = unit * 0.011;
        let sh_dy = unit * 0.015;
        let sh_blur = (unit * 0.022).max(1.2);
        let lerp = |a: f32, b: f32, t: f32| a + (b - a) * t;
        let g_mix = grey.clamp(0.0, 1.0);

        for y in y0..y1 {
            let py = y as f32 + 0.5 - cy;
            for x in x0..x1 {
                let px = x as f32 + 0.5 - cx;
                if px * px + py * py > dish_r * dish_r {
                    continue;
                }
                // Rotate into bar-local space
                let lx = cos * px + sin * py;
                let ly = -sin * px + cos * py;
                // Cast shadow (light from top-left in world space, transformed to local space)
                let slx = cos * (px - sh_dx) + sin * (py - sh_dy);
                let sly = -sin * (px - sh_dx) + cos * (py - sh_dy);

                let mut d_bar = f32::MAX;
                let mut best_u = 0.0f32;
                let mut best_v = 0.0f32;
                let mut d_sh = f32::MAX;
                for i in 0..3 {
                    let ox = offsets[i];
                    let hh = half_hs[i];
                    let seg_y = (hh - half_w).max(0.0);
                    let dx = lx - ox;
                    let cy_clamped = ly.clamp(-seg_y, seg_y);
                    let d = dx.hypot(ly - cy_clamped) - half_w;
                    if d < d_bar {
                        d_bar = d;
                        best_u = (dx / half_w).clamp(-1.0, 1.0);
                        best_v = (ly / hh.max(1.0)).clamp(-1.0, 1.0);
                    }
                    let sdx = slx - ox;
                    let scy = sly.clamp(-seg_y, seg_y);
                    let ds = sdx.hypot(sly - scy) - half_w;
                    if ds < d_sh {
                        d_sh = ds;
                    }
                }
                // Draw soft recessed cast shadow first
                if d_sh < sh_blur {
                    let sa = ((1.0 - (d_sh.max(0.0) / sh_blur)).clamp(0.0, 1.0)).powi(2) * 0.24 * alpha;
                    if sa > 0.002 {
                        self.over(y * self.w + x, [52.0 * sa, 64.0 * sa, 82.0 * sa, 255.0 * sa]);
                    }
                }
                // Draw metallic 3D anodized burnt-orange pill bar
                let cov = (0.5 - d_bar).clamp(0.0, 1.0) * alpha;
                if cov > 0.002 {
                    // Cylindrical shading across width + vertical top highlight + edge bevel
                    let cyl = (1.0 - best_u * best_u).max(0.0).sqrt();
                    let spec = ((1.0 - (best_u + 0.34).powi(2) * 2.1).max(0.0) * (1.0 - (best_v + 0.45).powi(2) * 0.45).max(0.0)).powf(1.6);
                    let shade = (0.48 + 0.42 * cyl - 0.16 * best_u - 0.08 * best_v).clamp(0.25, 1.15);
                    let mut r = (226.0 * shade + 56.0 * spec).clamp(0.0, 255.0);
                    let mut g = (94.0 * shade + 64.0 * spec).clamp(0.0, 255.0);
                    let mut b = (58.0 * shade + 54.0 * spec).clamp(0.0, 255.0);
                    // Crisp inner rim dark edge
                    if d_bar > -1.35 {
                        let rim = ((d_bar + 1.35) / 1.35).clamp(0.0, 1.0) * 0.22;
                        r *= 1.0 - rim;
                        g *= 1.0 - rim;
                        b *= 1.0 - rim;
                    }
                    if g_mix > 0.001 {
                        let lum = (0.299 * r + 0.587 * g + 0.114 * b) * 0.96;
                        r = lerp(r, lum, g_mix);
                        g = lerp(g, lum, g_mix);
                        b = lerp(b, lum, g_mix);
                    }
                    self.over(y * self.w + x, [b * cov, g * cov, r * cov, 255.0 * cov]);
                }
            }
        }
    }

    /// Emerald-green 3D checkmark morphed inside the ceramic dish on task success.
    fn draw_success_check(&mut self, (cx, cy): (f32, f32), unit: f32, progress: f32, alpha: f32) {
        if alpha <= 0.005 || progress <= 0.01 {
            return;
        }
        let p0 = (cx - 0.145 * unit, cy + 0.005 * unit);
        let p1 = (cx - 0.032 * unit, cy + 0.118 * unit);
        let p2 = (cx + 0.160 * unit, cy - 0.105 * unit);
        let thick = (unit * 0.072).max(2.4);
        let sh = (unit * 0.010, unit * 0.014);
        let t1 = (progress / 0.42).clamp(0.0, 1.0);
        let q1 = (p0.0 + (p1.0 - p0.0) * t1, p0.1 + (p1.1 - p0.1) * t1);
        let green = Rgb(34, 197, 94);
        let hi = Rgb(134, 239, 172);
        // Subtle shadow + vivid emerald stroke + inner specular highlight
        self.line((p0.0 + sh.0, p0.1 + sh.1), (q1.0 + sh.0, q1.1 + sh.1), thick, Rgb(22, 92, 54), 0.24 * alpha);
        self.line(p0, q1, thick, green, alpha);
        self.line((p0.0 - 0.6, p0.1 - 0.8), (q1.0 - 0.6, q1.1 - 0.8), thick * 0.36, hi, 0.38 * alpha);
        if progress > 0.42 {
            let t2 = ((progress - 0.42) / 0.58).clamp(0.0, 1.0);
            let q2 = (p1.0 + (p2.0 - p1.0) * t2, p1.1 + (p2.1 - p1.1) * t2);
            self.line((p1.0 + sh.0, p1.1 + sh.1), (q2.0 + sh.0, q2.1 + sh.1), thick, Rgb(22, 92, 54), 0.24 * alpha);
            self.line(p1, q2, thick, green, alpha);
            self.line((p1.0 - 0.6, p1.1 - 0.8), (q2.0 - 0.6, q2.1 - 0.8), thick * 0.36, hi, 0.38 * alpha);
        }
    }
}

/// Distance to the edge of a rectangle with round corners (left, top, width, height), negative inside.
fn rounded([l, t, w, h]: [f32; 4], r: f32, x: f32, y: f32) -> f32 {
    let r = r.min(w / 2.0).min(h / 2.0);
    let (qx, qy) = ((x - l - w / 2.0).abs() - w / 2.0 + r, (y - t - h / 2.0).abs() - h / 2.0 + r);
    qx.max(0.0).hypot(qy.max(0.0)) + qx.max(qy).min(0.0) - r
}

/// Sona's Morphing Ceramic Island slab with 3D porcelain rim bevel, warm stone contour, and soft ambient shadow.
/// `r`: left, top, width, height in pixels. Interior (`d <= -3*k`) is strictly uniform `pal.ceramic` so Win32 Edit & D2 text sit seamlessly.
fn strip(w: usize, h: usize, r: [f32; 4], k: f32, alpha: f32, grey: f32, pal: Palette) -> (Picture, Vec<u8>) {
    let (mut p, mut mask) = (Picture::new(w, h), vec![0; w * h]);
    if alpha <= 0.0 {
        return (p, mask);
    }
    let rad = (ISLAND_R * k).min(r[2] * 0.5).min(r[3] * 0.5);
    let g = grey.clamp(0.0, 1.0);
    let lerp = |a: u8, b: u8| a as f32 + (b as f32 - a as f32) * g;
    let base_r = lerp(pal.ceramic.0, pal.ceramic_off.0);
    let base_g = lerp(pal.ceramic.1, pal.ceramic_off.1);
    let base_b = lerp(pal.ceramic.2, pal.ceramic_off.2);
    let rim_depth = 3.0 * k;
    let side_span = 4.8 * k;
    // how dark a blurred edge is at this distance from it
    let soft = |d: f32, blur: f32| 1.0 / (1.0 + (1.7 * d / (blur / 2.0 * k)).exp());
    for y in 0..h {
        let fy = y as f32 + 0.5;
        let dt = (fy - r[1]).max(0.0);
        let db = (r[1] + r[3] - fy).max(0.0);
        let t_prox = 1.0 - (dt / side_span).clamp(0.0, 1.0);
        let b_prox = 1.0 - (db / side_span).clamp(0.0, 1.0);
        for x in 0..w {
            let fx = x as f32 + 0.5;
            let d = rounded(r, rad, fx, fy);
            let cover = (0.5 - d).clamp(0.0, 1.0);
            let (mut sr, mut sg, mut sb) = (base_r, base_g, base_b);
            if cover > 0.0 && d > -rim_depth {
                let dl = (fx - r[0]).max(0.0);
                let dr = (r[0] + r[2] - fx).max(0.0);
                let tl = t_prox.max(0.75 * (1.0 - (dl / side_span).clamp(0.0, 1.0)));
                let br = b_prox.max(0.75 * (1.0 - (dr / side_span).clamp(0.0, 1.0)));
                let edge = ((-d).max(0.0) / rim_depth).clamp(0.0, 1.0);
                let bevel = (1.0 - edge) * (1.0 - edge);
                let spec = (1.0 - ((d + 0.85 * k).abs() / (0.75 * k)).clamp(0.0, 1.0)) * tl;
                let delta = if pal.is_dark {
                    (12.0 * tl - 10.0 * br) * bevel + 5.0 * spec
                } else {
                    (14.0 * tl - 13.0 * br) * bevel + 6.5 * spec
                };
                sr = (base_r + delta).clamp(0.0, 255.0);
                sg = (base_g + delta).clamp(0.0, 255.0);
                sb = (base_b + delta * 0.94).clamp(0.0, 255.0);
            }
            let dark = if cover >= 1.0 {
                0.0
            } else {
                // Delicate outer hairline + soft grounded ambient shadow
                let near = (if pal.is_dark { 0.28 } else { 0.14 }) * (0.5 - d + 0.55 * k).clamp(0.0, 1.0);
                let low = (if pal.is_dark { 0.22 } else { 0.11 }) * soft(rounded(r, rad, fx, fy - 2.0 * k), 5.5);
                let far = (if pal.is_dark { 0.34 } else { 0.18 }) * soft(rounded(r, rad, fx, fy - 9.0 * k), 26.0);
                1.0 - (1.0 - near) * (1.0 - low) * (1.0 - far)
            };
            let i = y * w + x;
            let under = dark * (1.0 - cover);
            let ch = |body: f32, sh: u8| ((body * cover + sh as f32 * under) * alpha).round().clamp(0.0, 255.0) as u8;
            p.px[i * 4..][..4].copy_from_slice(&[ch(sb, pal.shade.2), ch(sg, pal.shade.1), ch(sr, pal.shade.0), ((cover + under) * alpha * 255.0).round().clamp(0.0, 255.0) as u8]);
            mask[i] = (cover * alpha * 255.0).round() as u8;
        }
    }
    (p, mask)
}

/// The pictures that came with the program, for one scaling.
struct Pictures {
    zoom: f32,
    #[allow(dead_code)]
    ball: Picture,
    dish: Picture,
    #[allow(dead_code)]
    light: Picture,
    pen: Picture,
    #[allow(dead_code)]
    ball_off: Picture,
    dish_off: Picture,
    pen_off: Picture,
    fly: Picture,
    glow: Picture,
}

impl Pictures {
    fn new(dpi_k: f32, flying: f32) -> Result<Self> {
        let side = |u: f32| (u * dpi_k).round() as usize;
        // Pre-decode dish assets at 1.48x so live floating-window zoom up to 120% stays crisp with zero re-decode during drag.
        let (home, away) = (side((FRAME + 2.0 * ROOM) * 1.48), side(flying * (1.0 + 2.0 * ROOM / FLYING)));
        Ok(Self {
            zoom: ui::ICON_ZOOM_DEFAULT as f32 / 100.0,
            light: Picture::read(include_bytes!("../assets/light.png"), home)?,
            ball: Picture::read(include_bytes!("../assets/ball.png"), home)?,
            dish: Picture::read(include_bytes!("../assets/ball-dish.png"), home)?,
            pen: Picture::read(include_bytes!("../assets/pen.png"), home)?,
            ball_off: Picture::read(include_bytes!("../assets/ball-off.png"), home)?,
            dish_off: Picture::read(include_bytes!("../assets/ball-dish-off.png"), home)?,
            pen_off: Picture::read(include_bytes!("../assets/pen-off.png"), home)?,
            fly: Picture::read(include_bytes!("../assets/fly.png"), away)?,
            glow: Picture::glow(GLOW * flying / FLYING * dpi_k),
        })
    }
}

/// Words as a picture. Drawn on white, where they will stand, or on the color of the button.
fn words(d2: &mut D2, text: &str, w: f32, h: f32, color: Rgb, k: f32, center: bool, on: Rgb) -> Result<Picture> {
    let area = [0.0, 0.0, (w * k).ceil().max(1.0), (h * k).ceil().max(1.0)];
    let l = d2.layer(&[Draw::Text { area, text: text.into(), font: FONT * k, pad: (0.0, 0.0), center, color, plate: Some(on), alpha: 1.0 }], area)?;
    Ok(Picture { w: l.w as usize, h: l.h as usize, px: l.px })
}

// ---- windows ----

thread_local! {
    /// Where the user has pressed, while the ball takes clicks itself, and whether with the right button.
    static PRESSED: Cell<Option<(i32, i32, bool)>> = const { Cell::new(None) };
}

extern "system" fn proc(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    match m {
        WM_LBUTTONDOWN | WM_RBUTTONUP => {
            if m == WM_LBUTTONDOWN {
                ui::set_lbutton_down(true);
            }
            let mut p = POINT { x: l.0 as i16 as i32, y: (l.0 >> 16) as i16 as i32 };
            if unsafe { ClientToScreen(h, &mut p) }.as_bool() {
                PRESSED.set(Some((p.x, p.y, m == WM_RBUTTONUP)));
            }
            LRESULT(0)
        }
        WM_LBUTTONUP => {
            ui::set_lbutton_down(false);
            LRESULT(0)
        }
        WM_MOUSEACTIVATE => LRESULT(MA_NOACTIVATE as isize),
        _ => unsafe { DefWindowProcW(h, m, w, l) },
    }
}

/// A window that shows a picture of ours, and nothing where that is clear.
struct Glass {
    hwnd: HWND,
    dib: Option<Dib>,
    shown: bool,
    takes: bool,
}

impl Glass {
    fn new(class: PCWSTR) -> Result<Self> {
        unsafe {
            let module = GetModuleHandleW(None)?;
            // registering twice is harmless
            RegisterClassW(&WNDCLASSW { lpfnWndProc: Some(proc), hInstance: module.into(), lpszClassName: class, hCursor: LoadCursorW(None, IDC_ARROW)?, ..Default::default() });
            let ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW;
            let hwnd = CreateWindowExW(ex, class, w!("Sona"), WS_POPUP, 0, 0, 0, 0, None, None, Some(module.into()), None)?;
            // refused on old versions of Windows; then it would only be a small thing in our screenshots
            let _ = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE);
            Ok(Self { hwnd, dib: None, shown: false, takes: false })
        }
    }

    /// Whether clicks stop here.
    fn take_clicks(&mut self, yes: bool) {
        if std::mem::replace(&mut self.takes, yes) != yes {
            unsafe {
                let ex = GetWindowLongW(self.hwnd, GWL_EXSTYLE);
                SetWindowLongW(self.hwnd, GWL_EXSTYLE, if yes { ex & !(WS_EX_TRANSPARENT.0 as i32) } else { ex | WS_EX_TRANSPARENT.0 as i32 });
            }
        }
    }

    fn show(&mut self, p: &Picture, at: (i32, i32), alpha: f32) -> Result<()> {
        let (w, h) = (p.w as i32, p.h as i32);
        if self.dib.as_ref().is_none_or(|d| d.w < w || d.h < h) {
            let old = self.dib.as_ref().map_or((0, 0), |d| (d.w, d.h));
            self.dib = Some(Dib::new(old.0.max((w + 127) / 128 * 128), old.1.max((h + 127) / 128 * 128))?);
        }
        let dib = self.dib.as_ref().expect("made above");
        let blend = BLENDFUNCTION { BlendOp: AC_SRC_OVER as u8, BlendFlags: 0, SourceConstantAlpha: (255.0 * alpha.clamp(0.0, 1.0)) as u8, AlphaFormat: AC_SRC_ALPHA as u8 };
        unsafe {
            for (y, row) in p.px.chunks_exact(p.w * 4).enumerate() {
                std::ptr::copy_nonoverlapping(row.as_ptr(), dib.bits.add(y * dib.w as usize * 4), row.len());
            }
            UpdateLayeredWindow(self.hwnd, None, Some(&POINT { x: at.0, y: at.1 }), Some(&SIZE { cx: w, cy: h }), Some(dib.dc), Some(&POINT::default()), COLORREF(0), Some(&blend), ULW_ALPHA)?;
            if !std::mem::replace(&mut self.shown, true) {
                SetWindowPos(self.hwnd, Some(HWND_TOPMOST), 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)?;
            }
        }
        Ok(())
    }

    fn shift(&self, at: (i32, i32)) {
        let _ = unsafe { SetWindowPos(self.hwnd, None, at.0, at.1, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE) };
    }

    fn hide(&mut self) {
        if std::mem::take(&mut self.shown) {
            let _ = unsafe { ShowWindow(self.hwnd, SW_HIDE) };
        }
    }
}

impl Drop for Glass {
    fn drop(&mut self) {
        let _ = unsafe { DestroyWindow(self.hwnd) };
    }
}

// ---- the pointer ----

/// Our pointer while it is not in the ball.
struct Flight {
    glass: Glass,
    /// Where the work has it.
    at: Option<(i32, i32)>,
    /// When it left the ball, and how far from there the work began.
    off: (Instant, (f32, f32)),
    /// On its way home: since when, and from where.
    leaving: Option<(Instant, (f32, f32))>,
    tapped: Option<Instant>,
    busy: Instant,
    stays: bool,
    /// So long after the last thing it did it goes home by itself, unless a task is going on.
    rest: Duration,
    size: f32,
    /// What was drawn last: scaling and whether it was plain.
    plain: Option<f32>,
}

impl Flight {
    fn new(size: f32, rest: Duration) -> Result<Self> {
        let now = Instant::now();
        // the window with our marks goes right under the one of this class
        Ok(Self { glass: Glass::new(w!("sayhand pointer"))?, at: None, off: (now, (0.0, 0.0)), leaving: None, tapped: None, busy: now, stays: false, rest, size, plain: None })
    }

    /// It is not in the ball.
    fn out(&self) -> bool {
        self.at.is_some()
    }

    /// `home`: where its tip is while it is in the ball, on the desktop.
    fn go(&mut self, x: i32, y: i32, home: (f32, f32)) {
        let now = Instant::now();
        self.busy = now;
        if self.at.is_none() || self.leaving.is_some() {
            let from = self.leaving.take().map_or(home, |l| self.on_the_way(l, home, now).0);
            self.off = (now, (from.0 - x as f32, from.1 - y as f32));
        }
        self.at = Some((x, y));
    }

    fn on_the_way(&self, (since, from): (Instant, (f32, f32)), home: (f32, f32), now: Instant) -> ((f32, f32), f32) {
        let t = (now.saturating_duration_since(since).as_secs_f32() / HOME).min(1.0);
        let s = curve(EVEN, t);
        ((from.0 + (home.0 - from.0) * s, from.1 + (home.1 - from.1) * s), t)
    }

    /// Where it is seen, and how far along on its way home.
    fn seen(&self, home: (f32, f32), now: Instant) -> Option<((f32, f32), f32)> {
        let at = self.at?;
        if let Some(l) = self.leaving {
            return Some(self.on_the_way(l, home, now));
        }
        let left = 1.0 - curve([0.2, 0.7, 0.3, 1.0], (now.saturating_duration_since(self.off.0).as_secs_f32() / CATCH_UP).min(1.0));
        Some(((at.0 as f32 + self.off.1.0 * left, at.1 as f32 + self.off.1.1 * left), 0.0))
    }

    fn moves(&self, now: Instant) -> bool {
        self.at.is_some() && (self.leaving.is_some() || self.tapped.is_some() || now.saturating_duration_since(self.off.0).as_secs_f32() < CATCH_UP)
    }

    fn leave(&mut self, home: (f32, f32), now: Instant) {
        if self.leaving.is_none() && let Some((at, _)) = self.seen(home, now) {
            self.leaving = Some((now, at));
        }
    }

    /// Show it where it is now. True: it has arrived in the ball.
    fn draw(&mut self, pics: &Pictures, k: f32, home: (f32, f32), now: Instant) -> bool {
        if self.leaving.is_none() && !self.stays && self.at.is_some() && now.saturating_duration_since(self.busy) > self.rest {
            self.leave(home, now);
        }
        let Some((at, t)) = self.seen(home, now) else { return false };
        if t >= 1.0 {
            self.glass.hide();
            (self.at, self.leaving, self.tapped, self.plain) = (None, None, None, None);
            return true;
        }
        let tap = self.tapped.map(|t| now.saturating_duration_since(t).as_secs_f32() / TAP).filter(|t| *t < 1.0);
        if tap.is_none() {
            self.tapped = None;
        }
        let (side, light) = (pics.fly.w as f32, pics.glow.w as f32);
        // the light goes beyond the picture of the pointer
        let more = ((light - side) / 2.0).max(0.0).ceil();
        // it grows into the size it has in the ball
        let grown = 1.0 + (FRAME / self.size - 1.0) * t;
        let press = tap.map_or(1.0, |t| if t < 0.4 { 0.9 } else { 1.0 });
        let unit = side / (self.size + 2.0 * ROOM * self.size / FLYING);
        let tip = (ROOM / FLYING + TIP) * self.size * unit;
        let whole = (side * (FRAME / self.size).max(1.0) + 2.0 * more).ceil() as usize + 2;
        let corner = ((at.0 - tip * grown - more).floor(), (at.1 - tip * grown - more).floor());
        let place = (corner.0 as i32, corner.1 as i32);
        if tap.is_none() && t == 0.0 && self.plain == Some(k) && self.glass.shown {
            self.glass.shift(place);
            return false;
        }
        let mut p = Picture::new(whole, whole);
        let hot = if t == 0.0 { ((tip * grown).ceil() + more, (tip * grown).ceil() + more) } else { (at.0 - corner.0, at.1 - corner.1) };
        // it goes out on the way home
        let mid = (hot.0 + (side / 2.0 - tip) * grown, hot.1 + (side / 2.0 - tip) * grown);
        p.stamp(&pics.glow, (mid.0 - light / 2.0, mid.1 - light / 2.0), light, 1.0 - t, None);
        if let Some(t) = tap {
            let r = 24.0 * self.size / FLYING * unit * (0.25 + 0.75 * curve(PLAIN, t));
            p.fill([hot.0 - r, hot.1 - r, hot.0 + r, hot.1 + r], INK, 0.45 * (1.0 - t), |x, y| (x - hot.0).hypot(y - hot.1) - r);
        }
        let s = grown * press;
        p.stamp(&pics.fly, (hot.0 - tip * s, hot.1 - tip * s), side * s, 1.0, None);
        let _ = self.glass.show(&p, place, 1.0);
        self.plain = (tap.is_none() && t == 0.0).then_some(k);
        false
    }
}

// ---- all of it together ----

enum Cmd {
    At(i32, i32),
    Press,
    Stay,
    Leave,
    Told(Front),
    Engine(Engine),
    /// Size of the pointer, and after how long it goes home.
    Pointer(u32, Duration),
    Hint(String),
    Pressed(Press),
    /// What the user types needs so much room, and what they have typed.
    Room(Room),
    Typed(Option<String>),
    Hide(bool),
    /// It comes from here on the desktop, so large: middle and side of its picture.
    From((f32, f32), f32),
    Quit,
}

/// The ball. It is there until `quit`.
#[derive(Clone)]
pub struct Ball(Sender<Cmd>);

impl Pointer for Ball {
    fn at(&self, x: i32, y: i32) {
        let _ = self.0.send(Cmd::At(x, y));
    }
    fn press(&self) {
        let _ = self.0.send(Cmd::Press);
    }
    fn stay(&self) {
        let _ = self.0.send(Cmd::Stay);
    }
    fn leave(&self) {
        let _ = self.0.send(Cmd::Leave);
    }
    // it is told more than this by the face
    fn bar(&self, _: Option<Bar>) {}
}

impl Ball {
    /// `buttons`: where the hook finds out what can be pressed. `wish` hears what the user wants.
    pub fn start(buttons: StopButton, wish: impl Fn(Wish) + Send + 'static) -> Result<Self> {
        let ((tx, rx), (up_tx, up)) = (channel(), channel());
        let own = tx.clone();
        std::thread::spawn(move || match Stage::new(buttons, own, Box::new(wish)) {
            Ok(s) => {
                let _ = up_tx.send(Ok(()));
                s.serve(rx)
            }
            Err(e) => drop(up_tx.send(Err(e))),
        });
        up.recv().context("小球的线程退出")??;
        Ok(Self(tx))
    }

    pub fn told(&self, f: Front) {
        let _ = self.0.send(Cmd::Told(f));
    }

    pub fn engine(&self, e: Engine) {
        let _ = self.0.send(Cmd::Engine(e));
    }

    pub fn pointer(&self, size: u32, rest: Duration) {
        let _ = self.0.send(Cmd::Pointer(size, rest));
    }

    /// How to begin, for a moment.
    pub fn hint(&self, text: &str) {
        let _ = self.0.send(Cmd::Hint(text.into()));
    }

    /// The hook has found out that the user means this.
    pub fn pressed(&self, p: Press) {
        let _ = self.0.send(Cmd::Pressed(p));
    }

    /// Only while nothing goes on; it comes out whenever somebody is listened to.
    pub fn hide(&self, yes: bool) {
        let _ = self.0.send(Cmd::Hide(yes));
    }

    /// Fly to the place at the top from a window that shows it large: middle and side of the picture there, in pixels.
    pub fn from(&self, mid: (f32, f32), side: f32) {
        let _ = self.0.send(Cmd::From(mid, side));
    }

    pub fn quit(&self) {
        let _ = self.0.send(Cmd::Quit);
    }
}

struct Drag {
    start_cursor: (i32, i32),
    start_pos: (f32, f32),
    moved: bool,
}

struct Stage {
    own: Sender<Cmd>,
    wish: Box<dyn Fn(Wish)>,
    buttons: StopButton,
    d2: D2,
    glass: Glass,
    flight: Flight,
    state: State,
    screen: [i32; 4],
    /// Raw monitor DPI scale (pixels per logical unit at 100%).
    dpi_k: f32,
    /// Effective floating-island scale (`dpi_k * zoom_pct / 82.0`), updated live by Settings slider.
    k: f32,
    zoom_pct: u32,
    last_zoom_at: Option<Instant>,
    pictures: Pictures,
    look: Option<Look>,
    layout: Layout,
    // what moves
    wide: Glide,
    high: Glide,
    top: Glide,
    /// Horizontal/vertical docked anchor (in logical units relative to screen origin).
    dock: DockEdge,
    dock_ratio: f32,
    pos_x: Glide,
    pos_y: Glide,
    /// Smooth hover (+8% scale + shadow) and idle edge-peek auto-hide glides.
    hover_g: Glide,
    peek_g: Glide,
    /// Click press-bounce timestamp, drag state, idle / mouse-away timers.
    tap_at: Option<Instant>,
    drag: Option<Drag>,
    last_active: Instant,
    away_since: Option<Instant>,
    /// Inertial 3-bar spin physics + smoothed real mic volume.
    spin_angle: f32,
    spin_vel: f32,
    level_smooth: f32,
    last_frame: Instant,
    /// How white the strip is, how grey the ball, how much of the words is to be seen.
    white: Glide,
    grey: Glide,
    ink: Glide,
    /// How much the ball breathes, and in how many seconds in or out.
    stir: Glide,
    breath: f32,
    out: bool,
    born: Instant,
    /// What was drawn last is what is to be seen as long as nothing changes.
    rests: bool,
    dark: bool,
    last_alpha: f32,
    fs_hidden: bool,
    last_fs_check: Instant,
    /// The strip as it was drawn last, and for what.
    strip: Option<([f32; 8], Picture, Vec<u8>)>,
    /// The words as pictures: text, note, and those on the buttons.
    drawn: Vec<(Picture, [f32; 2])>,
    typing: Option<TypeBox>,
    /// The mouse is on it, so the little cross is there; and how much of that is to be seen.
    over: bool,
    cross: Glide,
    /// When the strip got longer (or higher) under what is typed.
    wobbled: Option<(Instant, bool)>,
    /// The buttons were there before the words changed, so they do not come anew with them.
    steady: bool,
    /// On its way from a window: since when, from where, how large, and what is drawn meanwhile.
    comes: Option<(Instant, (f32, f32), f32, Picture)>,
}

impl Stage {
    fn dock_coords(screen: [i32; 4], k: f32, dock: DockEdge, ratio: f32, w: f32, h: f32) -> (f32, f32) {
        let sw = screen[2] as f32 / k;
        let sh = screen[3] as f32 / k;
        let cx_max = (sw - w - EDGE_PAD).max(EDGE_PAD);
        let cy_max = (sh - h - BOTTOM_PAD).max(TOP);
        match dock {
            DockEdge::Top => (((sw - w) * ratio).clamp(EDGE_PAD, cx_max), TOP),
            DockEdge::Bottom => (((sw - w) * ratio).clamp(EDGE_PAD, cx_max), cy_max),
            DockEdge::Left => (EDGE_PAD, ((sh - h) * ratio).clamp(TOP, cy_max)),
            DockEdge::Right => (cx_max, ((sh - h) * ratio).clamp(TOP, cy_max)),
        }
    }

    fn new(buttons: StopButton, own: Sender<Cmd>, wish: Box<dyn Fn(Wish)>) -> Result<Self> {
        let [x0, y0, x1, y1] = display((0, 0));
        let dpi_k = scaling((0, 0));
        let zoom_pct = ui::icon_zoom_pct();
        let k = dpi_k * (zoom_pct as f32 / ui::ICON_ZOOM_DEFAULT as f32);
        let screen = [x0, y0, x1 - x0, y1 - y0];
        let state = State { face: Face::default(), engine: Engine::Off, note: None, hint: None, trouble: None, typing: None, stopped: None, hidden: false, outcome: None };
        let d2 = D2::new()?;
        let layout = layout(&Look::ball(Pose::Rest), &d2, k);
        let (dock, dock_ratio) = load_dock_pos();
        let (dx, dy) = Self::dock_coords(screen, k, dock, dock_ratio, HIGH, HIGH);
        let now = Instant::now();
        Ok(Self {
            own,
            wish,
            buttons,
            d2,
            glass: Glass::new(w!("sayhand ball"))?,
            flight: Flight::new(FLYING, Duration::from_secs(4))?,
            state,
            screen,
            dpi_k,
            k,
            zoom_pct,
            last_zoom_at: None,
            pictures: Pictures::new(dpi_k, FLYING)?,
            look: None,
            layout,
            wide: Glide::swinging(HIGH),
            high: Glide::swinging(HIGH),
            top: Glide::new(-HIGH - 8.0, 0.42, SPRING),
            dock,
            dock_ratio,
            pos_x: Glide::swinging(dx),
            pos_y: Glide::swinging(dy),
            hover_g: Glide::new(0.0, 0.18, SPRING),
            peek_g: Glide::new(0.0, 0.38, PLAIN),
            tap_at: None,
            drag: None,
            last_active: now,
            away_since: None,
            spin_angle: 0.0,
            spin_vel: 0.0,
            level_smooth: 0.0,
            last_frame: now,
            white: Glide::new(0.0, 0.24, PLAIN),
            grey: Glide::new(0.0, 0.3, PLAIN),
            ink: Glide::new(0.0, 0.3, PLAIN),
            stir: Glide::new(0.0, 0.3, PLAIN),
            breath: 0.8,
            out: false,
            born: now,
            rests: true,
            dark: ui::appearance().dark,
            last_alpha: 1.0,
            fs_hidden: false,
            last_fs_check: now,
            strip: None,
            drawn: vec![],
            typing: None,
            over: false,
            cross: Glide::swinging(0.0),
            wobbled: None,
            steady: false,
            comes: None,
        })
    }

    fn serve(mut self, rx: Receiver<Cmd>) {
        let mut previous = Instant::now();
        loop {
            let now = Instant::now();
            let (quick, lively) = (self.hurries(now), self.moves(now));
            let idle_breathe = self.idle_breathing(now);
            // 60fps for active springs/drag/listening/thinking/outcomes, gentle ~25fps for awake idle breathing, low-CPU sleep when tucked/hidden.
            let wait = if quick || !self.rests {
                Duration::ZERO
            } else if lively {
                Duration::from_millis(16)
            } else if idle_breathe {
                Duration::from_millis(40)
            } else {
                self.state.next(now).unwrap_or(Duration::MAX).min(Duration::from_millis(if self.flight.out() || self.glass.takes { 60 } else if self.glass.shown { 90 } else { 250 }))
            };
            let mut next = match rx.recv_timeout(wait) {
                Ok(c) => Some(c),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => return,
            };
            while let Some(c) = next {
                if matches!(c, Cmd::Quit) {
                    return;
                }
                self.on(c);
                next = rx.try_recv().ok();
            }
            let mut m = MSG::default();
            while unsafe { PeekMessageW(&mut m, None, 0, 0, PM_REMOVE) }.as_bool() {
                unsafe { DispatchMessageW(&m) };
            }
            if let Some((x, y, right)) = PRESSED.take() {
                match self.buttons.at(x, y) {
                    Some(p) => self.on(Cmd::Pressed(if right { Press::Menu } else { p })),
                    // only its shadow is there
                    None if !right => self.stop_typing(),
                    None => {}
                }
            }
            self.poll_drag();
            let live_pct = ui::icon_zoom_pct();
            if live_pct != self.zoom_pct {
                self.apply_zoom(live_pct, Instant::now());
            }
            let live_dark = ui::appearance().dark;
            if live_dark != self.dark {
                self.dark = live_dark;
                self.strip = None;
                let cur = self.layout.clone();
                self.drawn = self.write(&cur).unwrap_or_default();
                self.rests = false;
            }
            let was_over = self.over;
            self.hover();
            let tick = Instant::now();
            if was_over || self.over || self.drag.is_some() || self.state.typing.is_some() || self.state.face.question.is_some() {
                self.state.pause_reading(previous, tick);
            }
            previous = tick;
            self.settle();
            self.update_idle_and_collapse();
            self.draw();
            if quick || lively {
                // one picture for each the screen shows
                if unsafe { DwmFlush() }.is_err() {
                    std::thread::sleep(Duration::from_millis(16));
                }
            }
        }
    }

    fn tap_scale(&self, now: Instant) -> f32 {
        let Some(at) = self.tap_at else { return 1.0 };
        let t = now.saturating_duration_since(at).as_secs_f32() / TAP_BOUNCE_S;
        if !(0.0..1.0).contains(&t) {
            return 1.0;
        }
        if t < 0.22 {
            // Crisp press down to 0.90
            let u = t / 0.22;
            1.0 - 0.10 * (u * std::f32::consts::FRAC_PI_2).sin()
        } else if t < 0.60 {
            // Spring overshoot up to 1.045
            let u = (t - 0.22) / 0.38;
            0.90 + 0.145 * (1.0 - (1.0 - u).powi(2))
        } else {
            // Smooth settle to 1.00
            let u = (t - 0.60) / 0.40;
            1.045 - 0.045 * (u * u * (3.0 - 2.0 * u))
        }
    }

    fn idle_breathing(&self, now: Instant) -> bool {
        self.glass.shown
            && self.look.as_ref().is_some_and(|l| l.pose == Pose::Rest)
            && self.peek_g.at(now) < 0.5
    }

    /// Something is on its way from one place to another.
    fn hurries(&self, now: Instant) -> bool {
        [&self.wide, &self.high, &self.top, &self.pos_x, &self.pos_y, &self.hover_g, &self.peek_g, &self.white, &self.grey, &self.ink, &self.stir, &self.cross].iter().any(|g| g.moves(now))
            || self.flight.moves(now)
            || self.comes.is_some()
            || self.drag.is_some()
            || self.last_zoom_at.is_some_and(|at| now.saturating_duration_since(at) < Duration::from_millis(260))
            || self.tap_at.is_some_and(|at| now.saturating_duration_since(at).as_secs_f32() < TAP_BOUNCE_S)
            || self.state.active_outcome(now).is_some()
            || self.wobble(now) != (0.0, 0.0)
            || self.state.pushed(now).is_some()
            || self.state.stopped.as_ref().is_some_and(|(at, _)| now.saturating_duration_since(*at) < PRESSED_FOR + Duration::from_millis(420))
    }

    fn moves(&self, now: Instant) -> bool {
        self.hurries(now)
            || self.spin_vel.abs() > 0.04
            || self.spin_angle.rem_euclid(std::f32::consts::TAU).min(std::f32::consts::TAU - self.spin_angle.rem_euclid(std::f32::consts::TAU)) > 0.015
            || self.look.as_ref().is_some_and(|l| matches!(l.pose, Pose::Hear | Pose::Think))
    }

    fn poll_drag(&mut self) {
        let Some(mut d) = self.drag.take() else { return };
        let now = Instant::now();
        self.last_active = now;
        let down = ui::lbutton_down() || unsafe { GetAsyncKeyState(VK_LBUTTON.0 as i32) } < 0;
        let mut p = POINT::default();
        let got = unsafe { GetCursorPos(&mut p) }.is_ok();
        if down && got {
            let dx_px = (p.x - d.start_cursor.0) as f32;
            let dy_px = (p.y - d.start_cursor.1) as f32;
            if !d.moved && dx_px.hypot(dy_px) >= DRAG_THRESHOLD * self.k {
                d.moved = true;
            }
            if d.moved {
                let sw = self.screen[2] as f32 / self.k;
                let sh = self.screen[3] as f32 / self.k;
                let w = self.wide.at(now).max(HIGH);
                let h = self.high.at(now).max(HIGH);
                let nx = (d.start_pos.0 + dx_px / self.k).clamp(EDGE_PAD, (sw - w - EDGE_PAD).max(EDGE_PAD));
                let ny = (d.start_pos.1 + dy_px / self.k).clamp(TOP, (sh - h - BOTTOM_PAD).max(TOP));
                self.pos_x.jump(nx);
                self.pos_y.jump(ny);
                self.top.jump(ny);
                self.peek_g.jump(0.0);
                self.rests = false;
                self.touchable();
            }
            self.drag = Some(d);
            return;
        }
        // Mouse released!
        if !d.moved {
            // Normal click -> smoothly expand typing Dynamic Island!
            self.type_now();
        } else {
            // Drag ended -> Magnetic edge snap!
            let sw = self.screen[2] as f32 / self.k;
            let sh = self.screen[3] as f32 / self.k;
            let w = self.wide.at(now).max(HIGH);
            let h = self.high.at(now).max(HIGH);
            let x = self.pos_x.at(now);
            let y = self.pos_y.at(now);
            let d_top = (y - TOP).max(0.0);
            let d_bot = (sh - BOTTOM_PAD - (y + h)).max(0.0);
            let d_left = (x - EDGE_PAD).max(0.0);
            let d_right = (sw - EDGE_PAD - (x + w)).max(0.0);
            // Slight preference for Top edge when close to it
            let edge = if d_top <= d_left + 16.0 && d_top <= d_right + 16.0 && d_top <= d_bot {
                DockEdge::Top
            } else if d_left <= d_right && d_left <= d_bot {
                DockEdge::Left
            } else if d_right <= d_bot {
                DockEdge::Right
            } else {
                DockEdge::Bottom
            };
            let ratio = match edge {
                DockEdge::Top | DockEdge::Bottom => {
                    let denom = (sw - w).max(1.0);
                    let r = (x / denom).clamp(0.06, 0.94);
                    // Snap neatly to exact horizontal center when within 4% of center
                    if (r - 0.5).abs() < 0.04 { 0.5 } else { r }
                }
                DockEdge::Left | DockEdge::Right => {
                    let denom = (sh - h).max(1.0);
                    (y / denom).clamp(0.06, 0.94)
                }
            };
            self.dock = edge;
            self.dock_ratio = ratio;
            let (tx, ty) = Self::dock_coords(self.screen, self.k, edge, ratio, w, h);
            self.pos_x.go(tx, now);
            self.pos_y.go(ty, now);
            self.top.go(ty, now);
            save_dock_pos(edge, ratio);
            self.rests = false;
            self.touchable();
        }
    }

    fn update_idle_and_collapse(&mut self) {
        let now = Instant::now();
        // 1. Mouse-away auto-collapse for empty typing box
        if self.typing.is_some() {
            if self.over || !type_box::is_empty() {
                self.away_since = None;
                self.last_active = now;
            } else {
                let since = *self.away_since.get_or_insert(now);
                if now.saturating_duration_since(since) >= AUTO_COLLAPSE_AFTER {
                    self.away_since = None;
                    self.stop_typing();
                }
            }
        } else {
            self.away_since = None;
        }
        // 2. Fullscreen auto-hide & smart edge auto-tuck when completely idle
        let app_cfg = ui::appearance();
        let busy_now = self.over
            || self.drag.is_some()
            || self.typing.is_some()
            || self.state.active_outcome(now).is_some()
            || !self.state.idle()
            || self.look.as_ref().is_some_and(|l| !l.bare() || matches!(l.pose, Pose::Hear | Pose::Think));
        if app_cfg.fullscreen_hide && !busy_now {
            if now.saturating_duration_since(self.last_fs_check) >= Duration::from_millis(500) {
                self.last_fs_check = now;
                let fs = fullscreen_active();
                if fs != self.fs_hidden {
                    self.fs_hidden = fs;
                    if fs {
                        self.glass.hide();
                    } else {
                        self.rests = false;
                    }
                }
            }
            if self.fs_hidden {
                return;
            }
        } else if self.fs_hidden {
            self.fs_hidden = false;
            self.rests = false;
        }
        if busy_now || !app_cfg.auto_hide {
            if busy_now {
                self.last_active = now;
            }
            if self.peek_g.to != 0.0 {
                self.peek_g.go(0.0, now);
                self.rests = false;
            }
            return;
        }
        // Wake immediately if cursor approaches near the tucked icon / edge
        let mut p = POINT::default();
        if unsafe { GetCursorPos(&mut p) }.is_ok() {
            let ((lx, ly), (w, h)) = self.place_raw(now);
            let pad = 42.0 * self.k;
            if (p.x as f32) >= lx - pad && (p.x as f32) <= lx + w * self.k + pad
                && (p.y as f32) >= ly - pad && (p.y as f32) <= ly + h * self.k + pad
            {
                self.last_active = now;
                if self.peek_g.to != 0.0 {
                    self.peek_g.go(0.0, now);
                    self.rests = false;
                }
                return;
            }
        }
        if self.glass.shown && now.saturating_duration_since(self.last_active) >= AUTO_HIDE_IDLE {
            if self.peek_g.to != 1.0 {
                self.peek_g.go(1.0, now);
                self.rests = false;
            }
        }
    }

    fn on(&mut self, c: Cmd) {
        let now = Instant::now();
        match c {
            Cmd::At(x, y) => {
                self.last_active = now;
                self.flight.go(x, y, self.home(now));
            }
            Cmd::Press => (self.flight.busy, self.flight.tapped) = (now, Some(now)),
            Cmd::Stay => {
                self.flight.stays = true;
                // it turns round
                if self.flight.leaving.is_some() && let Some((x, y)) = self.flight.at {
                    self.flight.go(x, y, self.home(now));
                }
            }
            Cmd::Leave => {
                self.flight.stays = false;
                self.flight.leave(self.home(now), now);
            }
            Cmd::Told(f) => {
                self.last_active = now;
                if let Front::Zoom(pct) = f {
                    self.apply_zoom(pct, now);
                    return;
                }
                if matches!(f, Front::Appearance) {
                    let live_dark = ui::appearance().dark;
                    if live_dark != self.dark {
                        self.dark = live_dark;
                        self.strip = None;
                        let cur = self.layout.clone();
                        self.drawn = self.write(&cur).unwrap_or_default();
                    }
                    self.rests = false;
                    return;
                }
                if let Front::Face(Face { place: Some((screen, k)), .. }) = &f {
                    self.move_to(*screen, *k);
                }
                // whoever says something about itself is there
                if matches!(f, Front::Face(_)) && self.state.engine == Engine::Starting {
                    self.state.engine = Engine::On;
                }
                self.state.told(f);
                self.rests = false;
            }
            Cmd::Engine(e) => {
                self.last_active = now;
                if e != Engine::On {
                    self.state.face = Face::default();
                    self.flight.stays = false;
                    self.flight.leave(self.home(now), now);
                }
                self.state.engine = e;
            }
            Cmd::Pointer(size, rest) => {
                self.flight.rest = rest;
                let flying = FLYING * size as f32 / USUAL;
                if flying != self.flight.size && let Ok(p) = Pictures::new(self.k, flying) {
                    (self.pictures, self.flight.size, self.flight.plain) = (p, flying, None);
                }
            }
            Cmd::Hint(text) => {
                self.last_active = now;
                if !self.state.hint.as_ref().is_some_and(|h| h.0 == text && now.duration_since(h.1) < reading_time(&text)) {
                    self.state.hint = Some((text, now));
                }
            }
            Cmd::Pressed(Press::Ball) => {
                self.last_active = now;
                self.tap_at = Some(now);
                self.rests = false;
                // If left mouse button is still down, start click-vs-drag gesture; otherwise open typing immediately (e.g. unit tests)
                let down = ui::lbutton_down() || unsafe { GetAsyncKeyState(VK_LBUTTON.0 as i32) } < 0;
                let mut pt = POINT::default();
                if down && self.state.typing.is_none() && unsafe { GetCursorPos(&mut pt) }.is_ok() {
                    self.drag = Some(Drag {
                        start_cursor: (pt.x, pt.y),
                        start_pos: (self.pos_x.at(now), self.pos_y.at(now)),
                        moved: false,
                    });
                } else {
                    self.type_now();
                }
            }
            Cmd::Pressed(Press::Field) => {
                self.last_active = now;
                if let Some(b) = &self.typing {
                    b.focus();
                }
            }
            Cmd::Pressed(Press::Stop) => {
                self.last_active = now;
                self.tap_at = Some(now);
                self.stop_typing();
                self.state.stop(now);
                self.flight.stays = false;
                self.flight.leave(self.home(now), now);
            }
            Cmd::Hide(yes) => {
                self.state.hidden = yes;
                if yes {
                    self.state.stopped = None;
                }
            }
            Cmd::From(mid, side) => {
                self.last_active = now;
                // as large as it is there, so that nobody sees a difference
                let read = |png: &[u8]| Picture::read(png, side.round() as usize);
                if let (Ok(mut p), Ok(pen)) = (read(include_bytes!("../assets/ball.png")), read(include_bytes!("../assets/pen.png"))) {
                    let side = p.w as f32;
                    p.stamp(&pen, (0.0, 0.0), side, 1.0, None);
                    self.comes = Some((now, mid, side, p));
                }
            }
            // the one who works opens it
            Cmd::Pressed(Press::Mic) => {
                self.last_active = now;
                self.tap_at = Some(now);
                self.stop_typing();
            }
            Cmd::Pressed(Press::Hide) if self.state.typing.is_some() => self.stop_typing(),
            Cmd::Pressed(Press::Hide) => {
                let closed = self.look.as_ref().is_some_and(|l| self.state.dismiss_notice(l));
                if !closed && self.state.idle() {
                    (self.wish)(Wish::Press(Press::Hide));
                }
            }
            Cmd::Pressed(p) => {
                self.last_active = now;
                let what = self.state.trouble.filter(|_| p == Press::Mend && self.state.engine == Engine::On);
                if what.is_some() {
                    self.state.trouble = None;
                }
                (self.wish)(what.map_or(Wish::Press(p), |x| Wish::Mend(x.0)));
            }
            Cmd::Room(r) => {
                self.last_active = now;
                if let Some(was) = self.state.typing.replace(r) {
                    self.wobbled = Some((now, r.long != was.long));
                } else {
                    self.state.typing = None;
                }
            }
            Cmd::Typed(line) => {
                self.last_active = now;
                self.stop_typing();
                if let Some(line) = line {
                    (self.wish)(Wish::Line(line));
                }
            }
            Cmd::Quit => {}
        }
    }

    fn type_now(&mut self) {
        if self.state.typing.is_some() || self.state.engine != Engine::On {
            return;
        }
        let now = Instant::now();
        self.last_active = now;
        self.peek_g.go(0.0, now);
        let own = self.own.clone();
        let hint = if self.state.face.live && self.state.face.mic { t("说话或输入", "Talk or type") } else { t("输入", "Type") };
        let (k, wide) = (self.k, self.screen[2] as f32 / self.k - 24.0);
        let sizes = Sizes { short: ((SHORT - WORDS - SIDE) * k) as i32, long: ((LONG.min(wide) - WORDS - SIDE) * k) as i32, rows: ROWS };
        let (dx, dy) = Self::dock_coords(self.screen, k, self.dock, self.dock_ratio, SHORT, HIGH);
        let at = (self.screen[0] + ((dx + WORDS) * k).round() as i32, self.screen[1] + ((dy + 12.0) * k).round() as i32);
        let said = move |s| {
            let _ = own.send(match s {
                Said::Room(r) => Cmd::Room(r),
                Said::Line(l) => Cmd::Typed(l),
            });
        };
        match type_box::open(at, sizes, FONT * k, hint, said) {
            Ok((b, room)) => (self.typing, self.state.typing) = (Some(b), Some(room)),
            Err(e) => self.state.told(Front::Note(format!("{e:#}"))),
        }
    }

    fn stop_typing(&mut self) {
        (self.typing, self.state.typing, self.away_since) = (None, None, None);
    }

    /// Apply a live floating-window size percentage (`60..=120`) immediately at 60fps with zero PNG re-decode.
    fn apply_zoom(&mut self, pct: u32, now: Instant) {
        let pct = pct.clamp(ui::ICON_ZOOM_MIN, ui::ICON_ZOOM_MAX);
        if pct == self.zoom_pct {
            return;
        }
        self.zoom_pct = pct;
        self.k = self.dpi_k * (pct as f32 / ui::ICON_ZOOM_DEFAULT as f32);
        self.last_active = now;
        self.last_zoom_at = Some(now);
        self.peek_g.go(0.0, now);
        if let Some(look) = self.look.clone() {
            let l = layout(&look, &self.d2, self.k);
            self.drawn = self.write(&l).unwrap_or_default();
            self.wide.jump(l.w);
            self.high.jump(l.h);
            self.layout = l;
        }
        let (dx, dy) = Self::dock_coords(self.screen, self.k, self.dock, self.dock_ratio, self.layout.w, self.layout.h);
        self.pos_x.jump(dx);
        self.pos_y.jump(dy);
        self.top.jump(dy);
        self.strip = None;
        self.rests = false;
        self.touchable();
    }

    /// Onto another display, or one that has changed.
    fn move_to(&mut self, screen: [i32; 4], dpi_k: f32) {
        if screen == self.screen && dpi_k == self.dpi_k {
            return;
        }
        self.stop_typing();
        if dpi_k != self.dpi_k {
            let Ok(p) = Pictures::new(dpi_k, self.flight.size) else { return };
            (self.pictures, self.dpi_k, self.flight.plain) = (p, dpi_k, None);
        }
        self.k = self.dpi_k * (self.zoom_pct as f32 / ui::ICON_ZOOM_DEFAULT as f32);
        self.screen = screen;
        let (dx, dy) = Self::dock_coords(screen, self.k, self.dock, self.dock_ratio, self.layout.w, self.layout.h);
        self.pos_x.jump(dx);
        self.pos_y.jump(dy);
        self.top.jump(dy);
        (self.strip, self.look) = (None, None);
    }

    /// Un-peeked screen corner and logical size of the Dynamic Island.
    fn place_raw(&self, now: Instant) -> ((f32, f32), (f32, f32)) {
        let (w, h) = (self.wide.at(now).max(HIGH), self.high.at(now).max(HIGH));
        let x = if self.drag.is_some() || self.pos_x.moves(now) {
            self.pos_x.at(now)
        } else {
            Self::dock_coords(self.screen, self.k, self.dock, self.dock_ratio, w, h).0
        };
        let y = if self.drag.is_some() || self.pos_y.moves(now) {
            self.pos_y.at(now)
        } else if self.dock == DockEdge::Top {
            self.top.at(now)
        } else {
            Self::dock_coords(self.screen, self.k, self.dock, self.dock_ratio, w, h).1
        };
        ((self.screen[0] as f32 + x * self.k, self.screen[1] as f32 + y * self.k), (w, h))
    }

    /// Where the corner of the strip is on the desktop now (including idle edge-peek offset), and how large it is in units.
    fn place(&self, now: Instant) -> ((f32, f32), (f32, f32)) {
        let ((mut lx, mut ly), (w, h)) = self.place_raw(now);
        let peek = self.peek_g.at(now).clamp(0.0, 1.0);
        if peek > 0.001 {
            let shift = PEEK_SHIFT * peek * self.k;
            match self.dock {
                DockEdge::Top => ly -= shift,
                DockEdge::Bottom => ly += shift,
                DockEdge::Left => lx -= shift,
                DockEdge::Right => lx += shift,
            }
        }
        ((lx, ly), (w, h))
    }

    /// How much the strip is squeezed from above and below, and from the sides.
    fn wobble(&self, now: Instant) -> (f32, f32) {
        let Some((since, longer)) = self.wobbled else { return (0.0, 0.0) };
        let t = now.saturating_duration_since(since).as_secs_f32() / WOBBLE;
        let d = if t < 1.0 { 1.5 * (std::f32::consts::TAU * t).sin() * (1.0 - t) } else { 0.0 };
        if longer { (d, 0.0) } else { (0.0, d) }
    }

    /// Hover scale (+8%) & close-cross visibility while the mouse is on the Dynamic Island.
    fn hover(&mut self) {
        let now = Instant::now();
        let may = self.look.is_some() && self.comes.is_none();
        let mut p = POINT::default();
        let (origin, _) = self.place(now);
        let over = may
            && unsafe { GetCursorPos(&mut p) }.is_ok()
            && self.layout.areas_at(origin, self.screen, self.k, false, true).iter().any(|(_, [x0, y0, x1, y1])| (*x0..*x1).contains(&p.x) && (*y0..*y1).contains(&p.y));
        if over != std::mem::replace(&mut self.over, over) {
            let show_cross = over && self.can_close();
            self.cross.go(if show_cross { 1.0 } else { 0.0 }, now);
            self.hover_g.go(if over { 1.0 } else { 0.0 }, now);
            if over {
                self.last_active = now;
                self.peek_g.go(0.0, now);
            }
            self.rests = false;
            self.touchable();
        }
    }

    fn can_close(&self) -> bool {
        self.state.typing.is_some() || self.state.idle() && !self.state.face.lost
            || self.state.engine == Engine::On && self.state.face.question.is_none()
                && self.look.as_ref().is_some_and(|l| !l.note.is_empty())
    }

    /// Tell the hook where the buttons are.
    fn touchable(&self) {
        let Some(look) = &self.look else { return self.buttons.set_all(vec![]) };
        let (origin, _) = self.place(Instant::now());
        self.buttons.set_all(self.layout.areas_at(origin, self.screen, self.k, look.typing.is_some(), self.over && self.can_close()));
    }

    /// Where the tip of the pointer is while it is in the ball.
    fn home(&self, now: Instant) -> (f32, f32) {
        let ((lx, ly), _) = self.place(now);
        (lx + HIGH / 2.0 * self.k, ly + HIGH / 2.0 * self.k)
    }

    /// Find out what is to be seen now, and set in motion what is different.
    fn settle(&mut self) {
        let now = Instant::now();
        // it is not in two places
        let Some(look) = self.state.look(now).filter(|_| self.comes.is_none()) else {
            if self.look.take().is_some() {
                self.stop_typing();
                self.glass.hide();
                self.top.jump(-HIGH - 8.0);
                self.over = false;
                self.cross.jump(0.0);
                self.hover_g.jump(0.0);
                self.peek_g.jump(0.0);
                self.touchable();
            }
            return;
        };
        // the hook finds out what is pressed, but it is only there while the work is; and while the user types it leaves the strip alone, so
        // what is pressed beside the text would go through to the window behind
        self.glass.take_clicks(self.state.engine != Engine::On || look.typing.is_some());
        if self.look.as_ref() == Some(&look) {
            return;
        }
        let l = layout(&look, &self.d2, self.k);
        let same_words = self.look.is_some() && (&l.text, &l.note, &l.buttons) == (&self.layout.text, &self.layout.note, &self.layout.buttons);
        self.wide.go(l.w, now);
        self.high.go(l.h, now);
        let (tx, ty) = Self::dock_coords(self.screen, self.k, self.dock, self.dock_ratio, l.w, l.h);
        if self.drag.is_none() {
            self.pos_x.go(tx, now);
            self.pos_y.go(ty, now);
            self.top.go(ty, now);
        }
        self.white.go(if look.bare() { 0.0 } else { 1.0 }, now);
        self.grey.go(if look.pose == Pose::Off { 1.0 } else { 0.0 }, now);
        self.stir.go(if matches!(look.pose, Pose::Hear | Pose::Think) { 1.0 } else { 0.0 }, now);
        if !look.bare() || matches!(look.pose, Pose::Hear | Pose::Think) {
            self.last_active = now;
            self.peek_g.go(0.0, now);
        }
        match look.pose {
            Pose::Hear => self.breath = 0.52,
            Pose::Think => self.breath = 0.8,
            _ => {}
        }
        if !same_words {
            self.drawn = self.write(&l).unwrap_or_default();
            self.ink.jump(0.0);
            self.ink.go(1.0, now);
        }
        let kinds = |l: &Layout| (l.mic.is_some(), l.buttons.iter().map(|b| b.0).collect::<Vec<_>>());
        self.steady = self.look.as_ref().is_some_and(|was| was.typing.is_some() == look.typing.is_some()) && kinds(&l) == kinds(&self.layout);
        (self.layout, self.look) = (l, Some(look));
        self.cross.go(if self.over && self.can_close() { 1.0 } else { 0.0 }, now);
        (self.strip, self.rests) = (None, false);
        self.touchable();
    }

    /// The words of this layout as pictures, and where they go in units.
    fn write(&mut self, l: &Layout) -> Result<Vec<(Picture, [f32; 2])>> {
        let pal = Palette::for_theme(self.dark);
        let (k, mut all) = (self.k, vec![]);
        let line = self.d2.text("字", FONT * k, 1e4).1 / k;
        if !l.text.is_empty() {
            all.push((words(&mut self.d2, &l.text, l.text_w + 1.0, line, pal.ink, k, false, pal.ceramic)?, [WORDS, (HIGH - line) / 2.0]));
        }
        if !l.note.is_empty() {
            let [x, y, w, h] = l.note_at;
            all.push((words(&mut self.d2, &l.note, w, h, if l.text.is_empty() { pal.ink } else { pal.sub }, k, false, pal.ceramic)?, [x, y]));
        }
        for (p, [x, y, w, h], text) in l.buttons.iter().filter(|b| !b.2.is_empty()) {
            let (color, on) = if *p == Press::No {
                (pal.ink, pal.soft)
            } else if pal.is_dark {
                (pal.ceramic, pal.dark)
            } else {
                (pal.ceramic_light, pal.dark)
            };
            all.push((words(&mut self.d2, text, w - 16.0, line, color, k, true, on)?, [x + 8.0, y + (h - line) / 2.0]));
        }
        Ok(all)
    }

    fn draw(&mut self) {
        let now = Instant::now();
        if self.fs_hidden || self.arrive(now) {
            return;
        }
        let home = self.home(now);
        let back = self.flight.draw(&self.pictures, self.dpi_k, home, now);
        let was = std::mem::replace(&mut self.out, self.flight.out());
        let (rested, moving, breathing) = (self.rests, self.moves(now), self.idle_breathing(now));
        self.rests = !moving;
        let Some(look) = self.look.clone() else { return };
        if let (Some(b), Some(r)) = (&self.typing, &look.typing) {
            let (corner, size) = self.place(now);
            b.show(field(corner, size, r.row, self.k));
        }
        let app_cfg = ui::appearance();
        let active = self.over || self.drag.is_some() || self.typing.is_some() || !look.bare() || matches!(look.pose, Pose::Hear | Pose::Think) || self.state.active_outcome(now).is_some();
        let base_alpha = if active { 1.0 } else { (app_cfg.idle_opacity as f32 / 100.0).clamp(0.4, 1.0) };
        let alpha = (base_alpha * (1.0 - 0.30 * self.peek_g.at(now).clamp(0.0, 1.0))).clamp(0.28, 1.0);
        let alpha_changed = (alpha - self.last_alpha).abs() > 0.005;
        if rested && !moving && !breathing && !back && was == self.out && !alpha_changed {
            return;
        }
        self.last_alpha = alpha;
        let (p, at) = self.picture(&look, now);
        let _ = self.glass.show(&p, at, alpha);
    }

    /// The ball on its way from a window to its place. False: it is there.
    fn arrive(&mut self, now: Instant) -> bool {
        let Some((since, from, side, p)) = &self.comes else { return false };
        let k = self.k;
        let t = now.saturating_duration_since(*since).as_secs_f32() / ARRIVES;
        let (dx, dy) = Self::dock_coords(self.screen, k, self.dock, self.dock_ratio, HIGH, HIGH);
        let to = (self.screen[0] as f32 + (dx + HIGH / 2.0) * k, self.screen[1] as f32 + (dy + HIGH / 2.0) * k);
        if t >= 1.0 {
            self.comes = None;
            // right where it has come to
            self.top.jump(dy);
            self.pos_x.jump(dx);
            self.pos_y.jump(dy);
            self.wide.jump(HIGH);
            return false;
        }
        let e = curve([0.5, 0.0, 0.16, 1.0], t);
        let size = side + ((FRAME + 2.0 * ROOM) * k * self.pictures.zoom - side) * e;
        let half = size * 0.5;
        let at = (from.0 + (to.0 - from.0) * e - half, from.1 + (to.1 - from.1) * e - half);
        let corner = (at.0.floor(), at.1.floor());
        let mut out = Picture::new(size.ceil() as usize + 2, size.ceil() as usize + 2);
        out.stamp(p, (at.0 - corner.0, at.1 - corner.1), size, 1.0, None);
        let _ = self.glass.show(&out, (corner.0 as i32, corner.1 as i32), 1.0);
        true
    }

    /// The Dynamic Island with 9-state 3-bar motion, real-volume glow, concentric icon alignment, and controls.
    fn picture(&mut self, look: &Look, now: Instant) -> (Picture, (i32, i32)) {
        let k = self.k;
        let dt = now.saturating_duration_since(self.last_frame).as_secs_f32().clamp(0.001, 0.08);
        self.last_frame = now;
        let elapsed = now.saturating_duration_since(self.born).as_secs_f32();

        // Real microphone volume envelope (fast attack, smooth decay)
        let raw_lvl = if look.pose == Pose::Hear { ui::audio_level() } else { 0.0 };
        let coeff = if raw_lvl > self.level_smooth { 1.0 - (-dt * 24.0).exp() } else { 1.0 - (-dt * 8.5).exp() };
        self.level_smooth += (raw_lvl - self.level_smooth) * coeff;

        // Inertial 3-bar rotation physics for Thinking state (accelerates with momentum swell, glides smoothly back upright on exit)
        if look.pose == Pose::Think {
            let momentum = 1.0 + 0.42 * (std::f32::consts::TAU * elapsed / 1.15).sin();
            let target_vel = (std::f32::consts::TAU / 1.55) * momentum;
            self.spin_vel += (target_vel - self.spin_vel) * (1.0 - (-dt * 6.5).exp());
            self.spin_angle = (self.spin_angle + self.spin_vel * dt).rem_euclid(std::f32::consts::TAU);
        } else {
            // Smoothly coast & settle back to nearest upright 0 / TAU
            let rem = self.spin_angle.rem_euclid(std::f32::consts::TAU);
            if rem > 0.008 && rem < std::f32::consts::TAU - 0.008 {
                let target_vel = if self.spin_vel > 0.35 {
                    let left = std::f32::consts::TAU - rem;
                    (left * 5.2).clamp(0.8, 5.0)
                } else {
                    let signed = if rem > std::f32::consts::PI { std::f32::consts::TAU - rem } else { -rem };
                    signed * 7.5
                };
                self.spin_vel += (target_vel - self.spin_vel) * (1.0 - (-dt * 10.0).exp());
                let prev = self.spin_angle;
                self.spin_angle += self.spin_vel * dt;
                if prev < std::f32::consts::TAU && self.spin_angle >= std::f32::consts::TAU {
                    self.spin_angle = 0.0;
                    self.spin_vel = 0.0;
                } else {
                    self.spin_angle = self.spin_angle.rem_euclid(std::f32::consts::TAU);
                }
            } else {
                self.spin_angle = 0.0;
                self.spin_vel *= (1.0 - dt * 14.0).max(0.0);
                if self.spin_vel.abs() < 0.02 {
                    self.spin_vel = 0.0;
                }
            }
        }

        let ((left, top_px), (w, h)) = self.place(now);
        let (white, grey, ink) = (self.white.at(now).clamp(0.0, 1.0), self.grey.at(now).clamp(0.0, 1.0), self.ink.at(now).clamp(0.0, 1.0));
        let outcome = self.state.active_outcome(now);
        let hover_t = self.hover_g.at(now).clamp(0.0, 1.0);
        let tap_s = self.tap_scale(now);
        let stir = if self.out && look.pose == Pose::Think { 0.0 } else { self.stir.at(now) };

        // Error horizontal damped micro-shake (applies smoothly to standalone tile or whole expanded Ceramic Island)
        let shake_x = match outcome {
            Some((Outcome::Error, _, el)) if el.as_secs_f32() < ERROR_SHAKE_S => {
                let u = el.as_secs_f32() / ERROR_SHAKE_S;
                (5.0 * std::f32::consts::PI * u).sin() * (1.0 - u) * 4.5 * k
            }
            _ => 0.0,
        };

        // Generous SHADOW padding on all 4 sides so glow, hover shadow, and side/bottom docks never clip
        let corner = ((left - SHADOW * k).floor(), (top_px - SHADOW * k).floor());
        let size = (((w + 2.0 * SHADOW) * k).ceil() as usize + 1, ((h + 2.0 * SHADOW) * k).ceil() as usize + 1);
        let (x, y) = (left - corner.0 + shake_x, top_px - corner.1);
        let (flat, thin) = self.wobble(now);
        let slab_rect = [x + thin * k, y + flat * k, (w - 2.0 * thin) * k, (h - 2.0 * flat) * k];
        let slab_cr = (ISLAND_R * k).min(slab_rect[2] * 0.5).min(slab_rect[3] * 0.5);
        let pal = Palette::for_theme(self.dark);
        let grey_q = (grey * 20.0).round() / 20.0;
        let key = [size.0 as f32, size.1 as f32, slab_rect[0], slab_rect[1], slab_rect[2], white, grey_q, if self.dark { 1.0 } else { 0.0 }];
        if self.strip.as_ref().is_none_or(|s| s.0 != key || self.high.moves(now) || self.wobbled.is_some()) {
            let (p, mask) = strip(size.0, size.1, slab_rect, k, white, grey_q, pal);
            self.strip = Some((key, p, mask));
        }

        // Emblem geometry: scales 1:1 with `self.k` so standalone tile and expanded Ceramic Island stay seamlessly aligned at every zoom (`60..=120%`).
        let idle_amp = if look.pose == Pose::Rest && self.peek_g.at(now) < 0.5 && outcome.is_none() { 0.014 * (1.0 - 0.65 * white) } else { 0.0 };
        let breathe = 1.0
            + idle_amp * (std::f32::consts::TAU * elapsed / 3.8).sin()
            + 0.024 * stir * (std::f32::consts::PI * elapsed / self.breath).sin() * (1.0 - 0.65 * white)
            + 0.032 * self.level_smooth * (1.0 - 0.72 * white)
            - 0.07 * self.state.start(now);
        let base_zoom = self.pictures.zoom;
        let hover_scale = 1.0 + 0.08 * hover_t * (1.0 - white);
        let tap_emblem = 1.0 + (tap_s - 1.0) * (1.0 - 0.65 * white);
        let size_s = base_zoom * breathe * hover_scale * tap_emblem;
        let draw_side = (FRAME + 2.0 * ROOM) * k * size_s;

        // Concentric center on the 44dp Ceramic Island left cap (0.0px offset!)
        let mid = (x + HIGH / 2.0 * k, y + HIGH / 2.0 * k);
        let mut at = (mid.0 - draw_side * 0.5, mid.1 - draw_side * 0.5);
        if (size_s - base_zoom).abs() < 0.001 && shake_x == 0.0 {
            at = (at.0.round(), at.1.round());
        }
        let tile_half = draw_side * 0.386;
        let bare_rect = [mid.0 - tile_half, mid.1 - tile_half, tile_half * 2.0, tile_half * 2.0];
        let bare_cr = tile_half * 0.48;
        let halo_rect = if white <= 0.01 {
            bare_rect
        } else if white >= 0.99 {
            slab_rect
        } else {
            let mix = |a: f32, b: f32| a + (b - a) * white;
            [mix(bare_rect[0], slab_rect[0]), mix(bare_rect[1], slab_rect[1]), mix(bare_rect[2], slab_rect[2]), mix(bare_rect[3], slab_rect[3])]
        };
        let halo_cr = bare_cr + (slab_cr - bare_cr) * white;

        // ---- Layer 1: Ambient hover elevation & state backlighting BEHIND the ceramic surface ----
        let mut p = Picture::new(size.0, size.1);
        if hover_t > 0.01 {
            let sh_a = (0.22 - 0.07 * white) * hover_t;
            p.draw_hover_shadow_rect(halo_rect, halo_cr, 3.8 * k * hover_t, 12.0 * k, sh_a);
        }
        if look.pose == Pose::Hear {
            let ambient = 0.5 - 0.5 * (std::f32::consts::TAU * elapsed / 1.6).cos();
            let energy = (0.18 + 0.82 * self.level_smooth).max(0.18 + 0.14 * ambient);
            let spread = (9.0 + 14.0 * energy) * k;
            p.draw_soft_halo_rect(halo_rect, halo_cr, spread, Rgb(255, 128, 46), 0.30 + 0.42 * energy);
            // Outer dynamic orange ripple ring driven by real microphone volume
            let ring_phase = (elapsed / 1.35).fract();
            let grow = (2.0 + (11.0 + 10.0 * self.level_smooth) * ring_phase) * k;
            let ring_a = (1.0 - ring_phase).powf(1.5) * (0.28 + 0.48 * self.level_smooth);
            let rrect = [halo_rect[0] - grow, halo_rect[1] - grow, halo_rect[2] + 2.0 * grow, halo_rect[3] + 2.0 * grow];
            let rcr = (halo_cr + grow * 0.72).min(rrect[2] * 0.5).min(rrect[3] * 0.5);
            let thick = (1.4 + 0.8 * self.level_smooth) * k;
            p.fill([rrect[0] - thick - 2.0, rrect[1] - thick - 2.0, rrect[0] + rrect[2] + thick + 2.0, rrect[1] + rrect[3] + thick + 2.0], Rgb(255, 134, 52), ring_a, |px, py| rounded(rrect, rcr, px, py).abs() - thick * 0.5);
        } else if let Some((Outcome::Error, frac, _)) = outcome {
            let fade = (1.0 - frac).powf(0.7);
            p.draw_soft_halo_rect(halo_rect, halo_cr, 13.0 * k, Rgb(239, 68, 68), 0.52 * fade);
        } else if let Some((Outcome::Success, frac, _)) = outcome {
            let env = if frac < 0.2 { frac / 0.2 } else if frac > 0.78 { (1.0 - frac) / 0.22 } else { 1.0 };
            p.draw_soft_halo_rect(halo_rect, halo_cr, 12.0 * k, Rgb(34, 197, 94), 0.42 * env);
        } else if let Some((Outcome::Reply(_), frac, _)) = outcome {
            let env = if frac < 0.12 { frac / 0.12 } else if frac > 0.85 { (1.0 - frac) / 0.15 } else { 1.0 };
            let beat = 0.5 + 0.5 * (elapsed * 7.5).sin();
            p.draw_soft_halo_rect(halo_rect, halo_cr, (8.0 + 4.0 * beat) * k, Rgb(255, 146, 68), 0.24 * env);
        }

        // ---- Layer 2: Continuous Morphing Warm-Ivory Ceramic Island slab + controls & text ----
        let (_, base, mask) = self.strip.as_ref().expect("made above");
        if white > 0.002 {
            p.blend_over(base);
        }
        // what is at the right end moves along with it
        let shift = w - self.layout.w;
        let there = if self.steady { white } else { white * ink };
        for (press, [bx, by, bw, bh], text) in &self.layout.buttons {
            let (bx, by, bw, bh) = (x + (bx + shift) * k, y + by * k, bw * k, bh * k);
            if text.is_empty() {
                let (cx, cy) = (bx + bw / 2.0, by + bh / 2.0);
                // it goes in when it is pressed, and turns dark
                let pushed = self.state.pushed(now);
                let (r, s) = if pushed.is_some() { (10.5 * k, 3.6 * k) } else { (12.0 * k, 4.0 * k) };
                if let Some(t) = pushed {
                    let wave = (12.0 + 8.0 * curve(PLAIN, t)) * k;
                    p.fill([cx - wave - k, cy - wave - k, cx + wave + k, cy + wave + k], pal.ink, 0.4 * (1.0 - t), |x, y| ((x - cx).hypot(y - cy) - wave).abs() - 0.8 * k);
                }
                p.round([cx - r, cy - r, 2.0 * r, 2.0 * r], r, if pushed.is_some() { pal.dark } else { pal.soft }, there);
                p.round([cx - s, cy - s, 2.0 * s, 2.0 * s], 1.6 * k, if pushed.is_some() { if pal.is_dark { pal.ceramic } else { pal.ceramic_light } } else { pal.ink }, there);
            } else {
                p.round([bx, by, bw, bh], bh / 2.0, if *press == Press::No { pal.soft } else { pal.dark }, white * ink);
            }
        }
        if let Some([mx, my, side_m, _]) = self.layout.mic {
            let mid_m = (x + (mx + shift + side_m / 2.0) * k, y + (my + h - self.layout.h + side_m / 2.0) * k);
            let r = side_m / 2.0 * k;
            p.round([mid_m.0 - r, mid_m.1 - r, 2.0 * r, 2.0 * r], r, pal.soft, there);
            sign(&mut p, mid_m, side_m / 33.0 * k, pal.ink, there);
        }
        let fixed = self.layout.buttons.iter().filter(|b| !b.2.is_empty()).count();
        let from = self.drawn.len().saturating_sub(fixed);
        for (i, (t, [tx, ty])) in self.drawn.iter().enumerate() {
            let tx = if i >= from { tx + shift } else { *tx };
            p.stamp(t, ((x + tx * k).round(), (y + ty * k).round()), t.w as f32, ink, Some(mask));
        }

        // ---- Layer 3: Sculpted recessed circular ceramic bowl (seamless single-piece morph with slab!) ----
        let pics = &self.pictures;
        if pal.is_dark {
            p.draw_dark_ceramic_tile(mid, draw_side, grey, white);
        } else {
            p.stamp_ceramic_morph(&pics.dish, at, draw_side, 1.0, white, [7.0, 7.0, 8.0]);
            if grey > 0.005 {
                p.stamp_ceramic_morph(&pics.dish_off, at, draw_side, grey, white, [-3.0, -3.0, -4.0]);
            }
        }

        // 4) Signature 3 anodized burnt-orange acoustic bars OR emerald checkmark morph!
        let base_h = [0.188f32, 0.367, 0.250];
        let mut bar_alpha = 1.0f32;
        let mut check_progress = 0.0f32;
        let mut check_alpha = 0.0f32;
        let heights = if let Some((Outcome::Success, frac, _)) = outcome {
            if frac < 0.20 {
                let u = frac / 0.20;
                bar_alpha = 1.0 - u;
                check_progress = u * 0.55;
                check_alpha = u;
                base_h.map(|v| v * (1.0 - 0.35 * u))
            } else if frac < 0.78 {
                bar_alpha = 0.0;
                check_progress = ((frac - 0.20) / 0.18 * 0.45 + 0.55).clamp(0.0, 1.0);
                check_alpha = 1.0;
                base_h
            } else {
                let u = (frac - 0.78) / 0.22;
                bar_alpha = u;
                check_progress = 1.0;
                check_alpha = 1.0 - u;
                base_h.map(|v| v * (0.65 + 0.35 * u))
            }
        } else if look.pose == Pose::Hear {
            // Real microphone volume drives all 3 bars with distinct acoustic phases!
            let v = self.level_smooth;
            let w0 = 0.5 + 0.5 * (elapsed * 13.5 + 0.4).sin();
            let w1 = 0.5 + 0.5 * (elapsed * 16.0 + 1.9).sin();
            let w2 = 0.5 + 0.5 * (elapsed * 12.2 + 3.4).sin();
            let floor = 0.045 * (0.5 + 0.5 * (elapsed * 5.2).sin());
            [
                0.155 + floor + v * (0.16 + 0.11 * w0),
                0.245 + floor + v * (0.14 + 0.10 * w1),
                0.185 + floor + v * (0.15 + 0.11 * w2),
            ]
        } else if let Some((Outcome::Reply(_), frac, _)) = outcome {
            // Smooth speech-playback cadence rhythm
            let env = if frac < 0.1 { frac / 0.1 } else if frac > 0.85 { (1.0 - frac) / 0.15 } else { 1.0 };
            let cadence = 0.5 + 0.5 * (elapsed * 5.2).sin() * (elapsed * 2.1).cos();
            let m0 = (0.5 + 0.5 * (elapsed * 9.0).sin()) * cadence;
            let m1 = (0.5 + 0.5 * (elapsed * 9.0 + 1.3).sin()) * cadence;
            let m2 = (0.5 + 0.5 * (elapsed * 9.0 + 2.6).sin()) * cadence;
            [
                base_h[0] + 0.11 * env * m0,
                base_h[1] * (0.86 + 0.20 * env * m1),
                base_h[2] + 0.10 * env * m2,
            ]
        } else {
            // Subtle breathing micro-life on center bar when idle
            let b = 1.0 + idle_amp * 1.4 * (std::f32::consts::TAU * elapsed / 3.8).sin();
            [base_h[0], base_h[1] * b, base_h[2]]
        };

        if bar_alpha > 0.01 {
            p.draw_sona_bars(mid, draw_side, heights, self.spin_angle, grey, bar_alpha);
        }
        if check_alpha > 0.01 {
            p.draw_success_check(mid, draw_side, check_progress, check_alpha);
        }
        if !self.out {
            p.stamp(&pics.pen, at, draw_side, 1.0, None);
            if grey > 0.005 {
                p.stamp(&pics.pen_off, at, draw_side, grey, None);
            }
        }
        let cross = self.cross.at(now);
        if cross > 0.01 {
            let (cx, cy) = (x + (self.layout.cross.0 + shift) * k, y + self.layout.cross.1 * k);
            let (alpha, s) = (cross.clamp(0.0, 1.0), (0.5 + 0.5 * cross) * k);
            let disc = |p: &mut Picture, r: f32, color, alpha, down: f32| p.round([cx - r, cy - r + down, 2.0 * r, 2.0 * r], r, color, alpha);
            disc(&mut p, CROSS / 2.0 * s + 2.5 * k, pal.shade, 0.1 * alpha, 1.2 * k);
            disc(&mut p, CROSS / 2.0 * s + 1.5 * k, pal.ceramic_light, alpha, 0.0);
            disc(&mut p, CROSS / 2.0 * s, pal.slate, alpha, 0.0);
            let d = 3.0 * s;
            p.line((cx - d, cy - d), (cx + d, cy + d), 1.6 * s, WHITE, alpha);
            p.line((cx + d, cy - d), (cx - d, cy + d), 1.6 * s, WHITE, alpha);
        }
        (p, (corner.0 as i32, corner.1 as i32))
    }
}

/// A microphone, 11 units wide and 17 high.
fn sign(p: &mut Picture, (cx, cy): (f32, f32), k: f32, color: Rgb, alpha: f32) {
    let (half, line) = (3.0 * k, 0.7 * k);
    let head = [cx - half, cy - 8.0 * k, 2.0 * half, 10.0 * k];
    p.fill([head[0] - k, head[1] - k, head[0] + head[2] + k, head[1] + head[3] + k], color, alpha, |x, y| rounded(head, half, x, y).abs() - line);
    let (r, y) = (5.5 * k, cy - 0.5 * k);
    p.fill([cx - r - k, y - k, cx + r + k, y + r + k], color, alpha, |px, py| ((px - cx).hypot(py - y) - r).abs().max(y - py) - line);
    p.line((cx, y + r), (cx, y + r + 3.0 * k), 2.0 * line, color, alpha);
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every character as wide as the letters are high.
    struct Even;

    impl Measure for Even {
        fn text(&self, text: &str, font: f32, max_w: f32) -> (f32, f32) {
            let w = text.chars().count() as f32 * font;
            (w.min(max_w), (w / max_w).ceil().max(1.0) * font * 1.6)
        }
    }

    fn state(face: Face) -> State {
        State { face, engine: Engine::On, note: None, hint: None, trouble: None, typing: None, stopped: None, hidden: false, outcome: None }
    }

    fn bar(text: &str, stop: bool, moves: bool) -> Option<Bar> {
        Some(Bar { text: text.into(), stop, moves, screen: [0, 0, 1920, 1080], scale: 1.0 })
    }

    fn look(face: Face) -> Look {
        state(face).look(Instant::now()).unwrap()
    }

    #[test]
    fn each_state_has_its_look() {
        let live = Face { live: true, open: true, up: true, mic: true, ..Default::default() };
        assert_eq!(look(live.clone()), Look::words("聆听中", Right::Stop, Pose::Rest), "and no button for the microphone");
        assert_eq!(look(Face { hears: true, ..live.clone() }).pose, Pose::Hear);
        assert!(look(Face { up: false, mic: false, ..live.clone() }).bare(), "still connecting");
        assert_eq!(look(Face { open: false, up: false, mic: false, ..live.clone() }), Look::ball(Pose::Off), "switched off");
        let l = look(Face { open: true, up: true, ..Default::default() });
        assert!(l.bare() && l.pose == Pose::Rest, "with a key to talk there is only the ball");
        let l = look(Face { open: true, up: true, hears: true, mic: true, ..Default::default() });
        assert_eq!((l.text.as_str(), &l.right, l.pose), ("聆听中", &Right::Stop, Pose::Hear), "until the key is held");
        let types = |face: Face| State { typing: Some(Room { long: false, rows: 1, row: 19 }), ..state(face) }.look(Instant::now()).unwrap().mic;
        assert!(types(Face { mic: false, ..live.clone() }) && !types(live.clone()), "while they type the microphone can be opened, if it is not open");
        assert!(!types(Face { typed_only: true, open: true, up: true, ..Default::default() }), "and if there is somebody who writes down what is said");
        assert_eq!(look(Face::default()), Look::ball(Pose::Off), "and it is grey while that is paused");
        let l = look(Face { bar: bar("执行中", true, true), ..live.clone() });
        assert_eq!((l.text.as_str(), &l.right, l.pose), ("执行中", &Right::Stop, Pose::Think));
        let l = look(Face { bar: bar("比较显卡价格", true, false), ..live.clone() });
        assert!(l.text == "比较显卡价格" && l.pose == Pose::Rest && l.note.is_empty(), "while the user does something themselves the task stays, and nobody complains");
        assert_eq!(look(Face { bar: bar("正在转写", false, true), up: true, open: true, ..Default::default() }).text, "识别中");
        let l = look(Face { question: Some("发送给王明？".into()), bar: bar("执行中", true, false), ..live.clone() });
        assert_eq!((l.text.as_str(), l.right), ("发送给王明？", Right::Answer));
        assert_eq!(look(Face { lost: true, open: false, up: false, mic: false, ..live }).right, Right::Mend("连接".into()));
    }

    #[test]
    fn notes_go_away_by_themselves_and_the_end_of_a_task_says_nothing() {
        let now = Instant::now();
        let work = |face: Face| Face { bar: bar("整理照片", true, true), ..face };
        for (face, after) in [(Face { open: true, up: true, ..Default::default() }, Look::ball(Pose::Rest)), (Face { live: true, open: true, up: true, mic: true, ..Default::default() }, Look::words("聆听中", Right::Stop, Pose::Rest))] {
            let mut s = state(work(face.clone()));
            s.told(Front::Face(face));
            assert_eq!(s.look(now), Some(after));
        }
        let mut s = state(Face { open: true, up: true, ..Default::default() });
        s.told(Front::Note("麦克风已静音".into()));
        assert_eq!(s.look(now).unwrap().note, "麦克风已静音");
        assert!(s.next(now).is_some_and(|d| d <= reading_time("麦克风已静音") + Duration::from_millis(50)));
        assert!(s.look(now + reading_time("麦克风已静音") * 2).unwrap().bare());
        s.engine = Engine::Off;
        assert_eq!(s.look(now), None);
    }

    #[test]
    fn whoever_is_listened_to_sees_the_ball() {
        let now = Instant::now();
        let live = Face { live: true, open: true, up: true, mic: true, ..Default::default() };
        let mut s = State { hidden: true, ..state(live.clone()) };
        assert!(s.look(now).is_some_and(|l| l.text == "聆听中") && s.idle());
        s.told(Front::Face(Face { open: false, up: false, mic: false, ..live.clone() }));
        assert_eq!(s.look(Instant::now()), None, "it is gone as soon as nobody listens, and says nothing about it");
        s.told(Front::Face(Face { bar: bar("查资料", true, true), ..live }));
        assert!(s.look(now).is_some() && !s.idle(), "and there while something is done");
    }

    #[test]
    fn a_trouble_can_be_mended_and_goes_with_the_next_words() {
        use crate::config::Api;
        let now = Instant::now();
        let mut s = state(Face { open: true, up: true, ..Default::default() });
        s.told(Front::Trouble(Some(Trouble::Money(Api::DeepSeek))));
        let l = s.look(now).unwrap();
        assert_eq!((l.text.as_str(), l.right, l.pose), ("DeepSeek 余额不足", Right::Mend("充值".into()), Pose::Off));
        assert!(s.next(now).is_some());
        s.told(Front::Face(Face { open: true, up: true, hears: true, mic: true, ..Default::default() }));
        assert_eq!(s.look(now).unwrap().text, "聆听中");
        s.told(Front::Trouble(Some(Trouble::Budget)));
        assert_eq!(s.look(now).unwrap().right, Right::Nothing, "nothing to press");
        assert!(s.look(now + TROUBLE_STAYS * 2).unwrap().text != Trouble::Budget.text());
    }

    #[test]
    fn notice_lifetime_and_close() {
        assert_eq!(reading_budget("完成", 100), Duration::from_millis(2500));
        assert!(reading_budget("操作失败", 100) >= TROUBLE_STAYS);
        assert_eq!(reading_budget(&"长".repeat(500), 300), Duration::from_secs(45));
        let mut s = state(Face::default());
        s.told(Front::Note("完成".into()));
        let start = s.note.as_ref().unwrap().1;
        s.told(Front::Note("完成".into()));
        assert_eq!(s.note.as_ref().unwrap().1, start);
        let later = start + Duration::from_secs(120);
        s.pause_reading(start + Duration::from_secs(1), later);
        let shown = s.look(later).unwrap();
        assert_eq!(shown.note, "完成");
        assert!(s.look(later + reading_time("完成")).unwrap().bare());
        s.face.question = Some("确认？".into());
        assert!(!s.dismiss_notice(&shown));
        assert_eq!(s.look(later).unwrap().right, Right::Answer);
        s.face.question = None;
        assert!(s.dismiss_notice(&shown));
        assert!(s.look(later).unwrap().bare() && !s.hidden);
        s.told(Front::Trouble(Some(Trouble::Money(crate::config::Api::DeepSeek))));
        assert!(matches!(s.look(later).unwrap().right, Right::Mend(_)));
        assert!(s.dismiss_notice(&s.look(later).unwrap()));
        assert!(s.trouble.is_none());
        s.hint = Some(("提示".into(), start));
        s.pause_reading(later, later + Duration::from_secs(5));
        assert!(s.look(later).unwrap().bare());
        s.face.bar = bar("等待用户操作", true, false);
        assert_eq!(s.look(later).unwrap().right, Right::Stop);
    }

    #[test]
    fn a_question_is_never_cut_off() {
        let long = "把这封有三个附件的邮件发送给王明、李雷和韩梅梅，并抄送给整个部门";
        let l = layout(&Look::words(long, Right::Answer, Pose::Rest), &Even, 1.0);
        assert_eq!((l.text.as_str(), l.note.as_str()), ("需要确认", long));
        assert!(l.h > HIGH && l.note_at[2] <= NOTE_WIDE + 1.0);
        let l = layout(&Look::words(long, Right::Stop, Pose::Rest), &Even, 1.0);
        assert!(l.text.ends_with('…') && l.text_w <= WIDE && l.note.is_empty());
    }

    #[test]
    fn buttons_are_where_they_are_drawn() {
        for k in [1.0, 1.5] {
            let screen = [1920, 0, 2560, 1440];
            let l = layout(&Look::words("发送？", Right::Answer, Pose::Rest), &Even, k);
            let b = StopButton::default();
            b.set_all(l.areas(screen, k, false, false));
            let (left, mid) = (1920.0 + (2560.0 - l.w * k) / 2.0, ((TOP + HIGH / 2.0) * k) as i32);
            let at = |u: f32| b.at((left + u * k) as i32, mid);
            assert_eq!(at(20.0), Some(Press::Ball));
            assert_eq!(at(l.w - 30.0), Some(Press::Yes));
            assert_eq!(at(l.w - 90.0), Some(Press::No));
            assert_eq!((at(-4.0), at(l.w + 4.0)), (None, None));
            assert_eq!(b.at((left + 20.0 * k) as i32, ((TOP + HIGH) * k) as i32 + 3), None, "what is below belongs to other programs");
        }
        // the little cross is at the upper right corner, above the button that stops everything
        let l = layout(&Look::words("聆听中", Right::Stop, Pose::Rest), &Even, 1.0);
        let areas = l.areas([0, 0, 1920, 1080], 1.0, false, true);
        assert_eq!(areas.iter().map(|a| a.0).collect::<Vec<_>>(), [Press::Hide, Press::Stop, Press::Ball]);
        let corner = |a: &[(Press, [i32; 4])]| (a[0].1[2] - a.last().unwrap().1[2], a[0].1[1] - a.last().unwrap().1[1]);
        assert!(areas[1].1[2] == areas[2].1[2] && areas[0].1[0] < areas[1].1[2] && corner(&areas).0 > 0);
        let listens = corner(&areas);
        // where the user types lies inside the strip, and beside the microphone, however much they have typed
        for (long, rows) in [(false, 1), (true, 1), (true, 5)] {
            let l = layout(&Look { typing: Some(Room { long, rows, row: 19 }), mic: true, ..Look::ball(Pose::Rest) }, &Even, 1.0);
            assert_eq!(corner(&l.areas([0, 0, 1920, 1080], 1.0, true, true)), listens, "in the same place while they type");
            let areas = l.areas([0, 0, 1920, 1080], 1.0, true, false);
            let f = field((960.0 - l.w / 2.0, TOP), (l.w, l.h), 19, 1.0);
            assert!(areas[0].0 == Press::Mic && f[2] <= areas[0].1[0]);
            assert!(areas[1].0 == Press::Field && f[0] > areas[1].1[0] && f[1] > areas[1].1[1] && f[3] < areas[1].1[3]);
            assert!((f[3] - f[1] - 19 * rows as i32).abs() <= 1, "every line is to be seen: {f:?}");
        }
    }

    #[test]
    fn curves_begin_and_end_where_they_should() {
        for c in [SPRING, EVEN, PLAIN] {
            assert!(curve(c, 0.0).abs() < 0.01 && (curve(c, 1.0) - 1.0).abs() < 0.01);
        }
        assert!((1..100).any(|i| curve(SPRING, i as f32 / 100.0) > 1.005), "it swings a little too far");
        assert!(swing(0.0).abs() < 0.001 && (swing(1.0) - 1.0).abs() < 0.001);
        let most = (1..100).map(|i| swing(i as f32 / 100.0)).fold(0.0, f32::max);
        assert!((1.08..1.25).contains(&most), "a spring: {most}");
        let mut g = Glide::new(44.0, 0.4, PLAIN);
        let now = Instant::now();
        assert!(!g.moves(now));
        g.go(200.0, now);
        assert!(g.moves(now) && g.at(now) < 45.0 && g.at(now + Duration::from_secs(1)) == 200.0);
    }

    #[test]
    fn the_strip_is_white_with_a_soft_shadow() {
        let light = Palette::for_theme(false);
        let (p, mask) = strip(200, 130, [40.0, 12.0, 120.0, 44.0], 1.0, 1.0, 0.0, light);
        let px = |x: usize, y: usize| &p.px[(y * 200 + x) * 4..][..4];
        assert_eq!((px(100, 34), mask[34 * 200 + 100]), (&[CERAMIC.2, CERAMIC.1, CERAMIC.0, 255][..], 255));
        // Top porcelain glaze rim is subtly brighter than flat interior
        assert!(px(100, 13)[2] > CERAMIC.0, "top glaze highlight present");
        let (near, far) = (px(100, 60)[3], px(100, 95)[3]);
        assert!((20..110).contains(&near) && far < near && px(3, 3)[3] < 8, "{near} {far}");
        assert!(strip(20, 20, [0.0, 0.0, 20.0, 20.0], 1.0, 0.0, 0.0, light).0.px.iter().all(|v| *v == 0));
        // Dark charcoal ceramic interior matches dark palette
        let dark = Palette::for_theme(true);
        let (dp, _) = strip(200, 130, [40.0, 12.0, 120.0, 44.0], 1.0, 1.0, 0.0, dark);
        let dpx = &dp.px[(34 * 200 + 100) * 4..][..4];
        assert_eq!(dpx, &[dark.ceramic.2, dark.ceramic.1, dark.ceramic.0, 255]);
    }

    #[test]
    fn the_pictures_are_there_and_clean() {
        let p = Pictures::new(1.0, FLYING).unwrap();
        for (name, pic) in [("ball", &p.ball), ("dish", &p.dish), ("light", &p.light), ("pen", &p.pen), ("ball off", &p.ball_off), ("dish off", &p.dish_off), ("pen off", &p.pen_off), ("fly", &p.fly)] {
            assert!(pic.px.as_chunks::<4>().0.iter().all(|c| c[..3].iter().all(|v| *v <= c[3])), "{name} is premultiplied");
        }
        for (name, pic) in [("ball", &p.ball), ("dish", &p.dish), ("fly", &p.fly)] {
            assert!(pic.px.as_chunks::<4>().0.iter().any(|c| c[3] == 255), "{name} has solid pixels");
        }
        for (name, pic) in [("ball off", &p.ball_off), ("dish off", &p.dish_off)] {
            assert!(pic.px.as_chunks::<4>().0.iter().any(|c| c[3] >= 160), "{name} has visible paused pixels");
        }
    }

    #[test]
    fn sona_p1_p2_live_transcript_outcomes_and_docking() {
        let now = Instant::now();
        // 1. Real-time streaming voice transcript appears in Dynamic Island
        let mut s = state(Face { open: true, up: true, mic: true, hears: true, live_text: "帮我打开记事本写一段待办清单".into(), ..Default::default() });
        let l = s.look(now).unwrap();
        assert_eq!(l.pose, Pose::Hear);
        assert!(l.text.contains("帮我打开记事本"), "live text shown: {}", l.text);
        // 2. Outcomes (Success, Error, Reply) activate & expire cleanly
        s.told(Front::Outcome(Outcome::Success));
        assert!(matches!(s.active_outcome(now), Some((Outcome::Success, _, _))));
        assert!(s.active_outcome(now + SUCCESS_STAYS + Duration::from_millis(20)).is_none());
        s.told(Front::Outcome(Outcome::Error));
        assert!(matches!(s.active_outcome(now), Some((Outcome::Error, _, _))));
        s.told(Front::Outcome(Outcome::Reply(2200)));
        assert!(matches!(s.active_outcome(now), Some((Outcome::Reply(2200), _, _))));
        // 3. Real audio level & hardware button lock-free atomics
        ui::set_audio_level(0.73);
        assert!((ui::audio_level() - 0.73).abs() < 1e-4);
        ui::set_audio_level(0.0);
        ui::set_lbutton_down(true);
        assert!(ui::lbutton_down());
        ui::set_lbutton_down(false);
        // 4. Dock coordinates stay cleanly within screen for all 4 edges & expanded width
        let screen = [0, 0, 2880, 1800];
        for edge in [DockEdge::Top, DockEdge::Left, DockEdge::Right, DockEdge::Bottom] {
            let (x, y) = Stage::dock_coords(screen, 2.0, edge, 0.5, SHORT, HIGH);
            assert!(x >= EDGE_PAD - 0.1 && x + SHORT <= 1440.0 - EDGE_PAD + 0.1, "{edge:?}: x={x}");
            assert!(y >= TOP - 0.1 && y + HIGH <= 900.0 - BOTTOM_PAD + 0.1, "{edge:?}: y={y}");
        }
        // 5. Live zoom scales `Stage.k` proportionally without losing dock bounds
        let mut st = Stage::new(StopButton::default(), channel().0, Box::new(|_| {})).unwrap();
        st.move_to(screen, 2.0);
        st.apply_zoom(100, now);
        assert!((st.k - 2.0 * (100.0 / 82.0)).abs() < 1e-3);
        st.apply_zoom(64, now);
        assert!((st.k - 2.0 * (64.0 / 82.0)).abs() < 1e-3);
    }

    #[test]
    #[ignore]
    fn render_sona_9states_sheet() {
        let out_path = std::env::var("SONA_9STATES_OUT").unwrap_or_else(|_| "target/sona_9states.png".into());
        let k = 2.0f32;
        let cw = 960u32;
        let ch = 220u32;
        let live = Face { live: true, open: true, up: true, mic: true, ..Default::default() };
        let mut s = Stage::new(StopButton::default(), channel().0, Box::new(|_| {})).unwrap();
        s.dock = DockEdge::Top;
        s.dock_ratio = 0.5;
        s.move_to([0, 0, cw as i32, ch as i32], k);

        let mut rows: Vec<(String, Picture, (i32, i32))> = vec![];
        let mut snap = |s: &mut Stage, label: &str, now: Instant| {
            let look = s.look.clone().unwrap();
            let (p, at) = s.picture(&look, now);
            rows.push((label.into(), p, at));
        };

        // Helper to settle look immediately
        let apply = |s: &mut Stage, face: Face, typing: Option<Room>, outcome: Option<(Outcome, Instant)>| {
            s.state.engine = Engine::On;
            s.state.face = face;
            s.state.typing = typing;
            s.state.outcome = outcome;
            s.state.note = None;
            s.state.trouble = None;
            s.peek_g.jump(0.0);
            s.hover_g.jump(0.0);
            s.tap_at = None;
            s.settle();
            let l = s.layout.clone();
            s.wide.jump(l.w);
            s.high.jump(l.h);
            let (dx, dy) = Stage::dock_coords(s.screen, s.k, s.dock, s.dock_ratio, l.w, l.h);
            s.pos_x.jump(dx);
            s.pos_y.jump(dy);
            s.top.jump(dy);
            s.white.jump(if s.look.as_ref().unwrap().bare() { 0.0 } else { 1.0 });
            s.grey.jump(0.0);
            s.ink.jump(1.0);
            s.strip = None;
        };

        let now = Instant::now();
        // 1. Idle
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, None);
        s.spin_angle = 0.0; s.spin_vel = 0.0; ui::set_audio_level(0.0);
        snap(&mut s, "1. Idle", now);

        // 2. Hover (+8% scale + shadow)
        s.hover_g.jump(1.0);
        snap(&mut s, "2. Hover +8%", now);
        s.hover_g.jump(0.0);

        // 3. Click / Expanded Typing Dynamic Island
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, Some(Room { long: false, rows: 1, row: 38 }), None);
        s.tap_at = Some(now - Duration::from_millis(140));
        snap(&mut s, "3. Click + Typing Island", now);
        s.tap_at = None;

        // 4. Listening (Real Mic Volume 0.82 + Live Streaming Transcript!)
        apply(&mut s, Face { open: true, up: true, mic: true, hears: true, live_text: "帮我打开日历看看明天安排".into(), ..Default::default() }, None, None);
        ui::set_audio_level(0.82);
        s.level_smooth = 0.82;
        snap(&mut s, "4. Listening (Real Vol + Live Text)", now + Duration::from_millis(320));
        ui::set_audio_level(0.0);
        s.level_smooth = 0.0;

        // 5. Thinking (Inertial 3-bar spin)
        apply(&mut s, Face { bar: bar("正在思考", true, true), ..live.clone() }, None, None);
        s.spin_angle = 0.72; s.spin_vel = 4.2;
        snap(&mut s, "5. Thinking (Inertial Spin)", now + Duration::from_millis(450));
        s.spin_angle = 0.0; s.spin_vel = 0.0;

        // 6. Executing (Dynamic Island step + Stop button)
        apply(&mut s, Face { bar: bar("整理日程 · 点击明天的事项", true, true), ..live.clone() }, None, None);
        s.spin_angle = 1.45; s.spin_vel = 4.5;
        snap(&mut s, "6. Executing (Step + Stop)", now + Duration::from_millis(620));
        s.spin_angle = 0.0; s.spin_vel = 0.0;

        // 7. Success (Emerald Green Checkmark morph!)
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, Some((Outcome::Success, now - Duration::from_millis(650))));
        snap(&mut s, "7. Success (Green Check)", now);

        // 8. Error (Micro-shake + Red Halo!)
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, Some((Outcome::Error, now - Duration::from_millis(120))));
        snap(&mut s, "8. Error (Shake + Red Halo)", now);

        // 9. Replying (Speech Cadence Rhythm!)
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, Some((Outcome::Reply(2600), now - Duration::from_millis(500))));
        s.state.note = Some(("明天上午 10 点有项目评审会。".into(), now));
        s.settle();
        let l = s.layout.clone();
        s.wide.jump(l.w); s.high.jump(l.h);
        let (dx, dy) = Stage::dock_coords(s.screen, s.k, s.dock, s.dock_ratio, l.w, l.h);
        s.pos_x.jump(dx); s.pos_y.jump(dy); s.top.jump(dy);
        s.white.jump(1.0); s.ink.jump(1.0); s.strip = None;
        snap(&mut s, "9. Replying (Rhythm)", now + Duration::from_millis(400));

        // Compose crisp dark-mode showcase sheet (3x3 grid!)
        let cols = 3u32;
        let nrows = 3u32;
        let cell_w = cw;
        let cell_h = ch;
        let mut img = image::RgbImage::from_pixel(cell_w * cols, cell_h * nrows, image::Rgb([24, 29, 40]));
        for (idx, (_, p, at)) in rows.iter().enumerate() {
            let gx = (idx as u32 % cols) * cell_w;
            let gy = (idx as u32 / cols) * cell_h;
            // Alternate subtle dark slate cards
            let bg = if idx % 2 == 0 { [26.0, 31.0, 44.0] } else { [32.0, 38.0, 52.0] };
            for y in 0..cell_h {
                for x in 0..cell_w {
                    let (px, py) = (x as i32 - at.0, y as i32 - at.1 - 36);
                    let c: [u8; 4] = if px >= 0 && py >= 0 && px < p.w as i32 && py < p.h as i32 {
                        p.px[(py as usize * p.w + px as usize) * 4..][..4].try_into().unwrap()
                    } else {
                        [0, 0, 0, 0]
                    };
                    let rest = 1.0 - c[3] as f32 / 255.0;
                    let to = |i: usize, b: f32| (c[i] as f32 + b * rest).round().min(255.0) as u8;
                    img.put_pixel(gx + x, gy + y, image::Rgb([to(2, bg[0]), to(1, bg[1]), to(0, bg[2])]));
                }
            }
        }
        img.save(&out_path).unwrap();
    }

    #[test]
    #[ignore]
    fn render_sona_ceramic_morph_proof() {
        let out_path = std::env::var("SONA_MORPH_OUT").unwrap_or_else(|_| "target/sona_ceramic_morph.png".into());
        let k = 2.0f32;
        let cw = 960u32;
        let ch = 220u32;
        let live = Face { live: true, open: true, up: true, mic: true, ..Default::default() };
        let mut s = Stage::new(StopButton::default(), channel().0, Box::new(|_| {})).unwrap();
        s.dock = DockEdge::Top;
        s.dock_ratio = 0.5;
        s.move_to([0, 0, cw as i32, ch as i32], k);

        let apply = |s: &mut Stage, face: Face, typing: Option<Room>, note: Option<&str>, outcome: Option<(Outcome, Instant)>| {
            s.state.engine = Engine::On;
            s.state.face = face;
            s.state.typing = typing;
            s.state.outcome = outcome;
            s.state.note = note.map(|n| (n.into(), Instant::now()));
            s.state.trouble = None;
            s.peek_g.jump(0.0);
            s.hover_g.jump(0.0);
            s.tap_at = None;
            s.settle();
            let l = s.layout.clone();
            s.wide.jump(l.w);
            s.high.jump(l.h);
            let (dx, dy) = Stage::dock_coords(s.screen, s.k, s.dock, s.dock_ratio, l.w, l.h);
            s.pos_x.jump(dx);
            s.pos_y.jump(dy);
            s.top.jump(dy);
            s.white.jump(if s.look.as_ref().unwrap().bare() { 0.0 } else { 1.0 });
            s.grey.jump(0.0);
            s.ink.jump(1.0);
            s.strip = None;
        };

        let now = Instant::now();
        // 1. Bare Idle
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, None, None);
        s.spin_angle = 0.0; ui::set_audio_level(0.0); s.level_smooth = 0.0;
        let (p_idle, at_idle) = s.picture(&s.look.clone().unwrap(), now);

        // 2. Expanded Typing Island (light bg + macro crop!)
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, Some(Room { long: false, rows: 1, row: 38 }), None, None);
        let (p_type, _at_type) = s.picture(&s.look.clone().unwrap(), now);

        // 3. Listening with Real Mic Volume + Live Transcript (whole-island orange halo!)
        apply(&mut s, Face { open: true, up: true, mic: true, hears: true, live_text: "帮我打开日历看看明天安排".into(), ..Default::default() }, None, None, None);
        ui::set_audio_level(0.82); s.level_smooth = 0.82;
        let (p_hear, at_hear) = s.picture(&s.look.clone().unwrap(), now + Duration::from_millis(320));
        ui::set_audio_level(0.0); s.level_smooth = 0.0;

        // 4. Executing Step + Stop button
        apply(&mut s, Face { bar: bar("整理日程 · 点击明天的事项", true, true), ..live.clone() }, None, None, None);
        s.spin_angle = 1.25;
        let (p_exec, at_exec) = s.picture(&s.look.clone().unwrap(), now + Duration::from_millis(500));
        s.spin_angle = 0.0;

        // 5. Replying Note
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, None, Some("明天上午 10 点有项目评审会。"), Some((Outcome::Reply(2600), now - Duration::from_millis(400))));
        let (p_reply, at_reply) = s.picture(&s.look.clone().unwrap(), now + Duration::from_millis(400));

        // 6. Multi-line typing (2 rows)
        apply(&mut s, Face { open: true, up: true, ..Default::default() }, Some(Room { long: true, rows: 2, row: 38 }), None, None);
        let (p_multi, at_multi) = s.picture(&s.look.clone().unwrap(), now);

        // Compose 2x3 verification grid: Row 0 & Row 1 on warm light desktop (#F4F2EE like user's screenshot), Row 2 on dark desktop (#1E2330)
        // Cell (0,1) is a 3x macro close-up of the left cap of p_type directly matching user's uploaded screenshot!
        let mut img = image::RgbImage::from_pixel(cw * 2, ch * 3, image::Rgb([244, 242, 238]));
        let light = [244.0, 242.0, 238.0];
        let dark = [30.0, 35.0, 48.0];
        let blit = |img: &mut image::RgbImage, gx: u32, gy: u32, p: &Picture, at: (i32, i32), bg: [f32; 3]| {
            for y in 0..ch {
                for x in 0..cw {
                    let (px, py) = (x as i32 - at.0, y as i32 - at.1 - 36);
                    let c: [u8; 4] = if px >= 0 && py >= 0 && px < p.w as i32 && py < p.h as i32 {
                        p.px[(py as usize * p.w + px as usize) * 4..][..4].try_into().unwrap()
                    } else {
                        [0, 0, 0, 0]
                    };
                    let rest = 1.0 - c[3] as f32 / 255.0;
                    let to = |i: usize, b: f32| (c[i] as f32 + b * rest).round().min(255.0) as u8;
                    img.put_pixel(gx + x, gy + y, image::Rgb([to(2, bg[0]), to(1, bg[1]), to(0, bg[2])]));
                }
            }
        };
        blit(&mut img, 0, 0, &p_idle, at_idle, light);
        // Macro 2x zoom crop of the left cap of Typing Island on light bg
        {
            let gx = cw;
            let gy = 0u32;
            let origin_x = (SHADOW * k - 24.0) as i32;
            let origin_y = (SHADOW * k - 22.0) as i32;
            for y in 0..ch {
                for x in 0..cw {
                    let sx = origin_x + (x as f32 / 1.8) as i32;
                    let sy = origin_y + (y as f32 / 1.8) as i32;
                    let c: [u8; 4] = if sx >= 0 && sy >= 0 && sx < p_type.w as i32 && sy < p_type.h as i32 {
                        p_type.px[(sy as usize * p_type.w + sx as usize) * 4..][..4].try_into().unwrap()
                    } else {
                        [0, 0, 0, 0]
                    };
                    let rest = 1.0 - c[3] as f32 / 255.0;
                    let to = |i: usize, b: f32| (c[i] as f32 + b * rest).round().min(255.0) as u8;
                    img.put_pixel(gx + x, gy + y, image::Rgb([to(2, light[0]), to(1, light[1]), to(0, light[2])]));
                }
            }
        }
        blit(&mut img, 0, ch, &p_hear, at_hear, light);
        blit(&mut img, cw, ch, &p_exec, at_exec, light);
        blit(&mut img, 0, ch * 2, &p_reply, at_reply, dark);
        blit(&mut img, cw, ch * 2, &p_multi, at_multi, dark);
        img.save(&out_path).unwrap();
    }

    /// Every state on a light and a dark desktop, to look at: target/ball-<scaling>.png
    #[test]
    #[ignore]
    fn every_state_as_a_picture() {
        std::thread::spawn(|| {
            unsafe {
                use windows::Win32::System::StationsAndDesktops::*;
                let d = CreateDesktopW(w!("sayhand-ball-look"), None, None, DESKTOP_CONTROL_FLAGS(0), GENERIC_ALL.0, None).unwrap();
                SetThreadDesktop(d).unwrap();
            }
            let live = Face { live: true, open: true, up: true, mic: true, ..Default::default() };
            let held = Face { open: true, up: true, ..Default::default() };
            let faces = [
                ("listens", live.clone()),
                ("hears", Face { hears: true, ..live.clone() }),
                ("writes", Face { bar: bar("正在转写", false, true), ..held.clone() }),
                ("works", Face { bar: bar("执行中", true, true), ..live.clone() }),
                ("task", Face { bar: bar("查找决策模型排行榜", true, true), ..live.clone() }),
                ("taken over", Face { bar: bar("查找决策模型排行榜", true, false), ..live.clone() }),
                ("waits", Face { bar: bar("等待用户操作", true, false), ..live.clone() }),
                ("asks", Face { question: Some("清空回收站？".into()), ..live.clone() }),
                ("asks at length", Face { question: Some("把这封有三个附件的邮件发送给王明、李雷和韩梅梅，并抄送给整个部门".into()), ..live.clone() }),
                ("lost", Face { open: false, up: false, lost: true, ..live.clone() }),
                ("off", Face { open: false, up: false, ..live.clone() }),
                ("with a key", held.clone()),
                ("paused with a key", Face::default()),
            ];
            for k in [1.0f32, 1.5, 2.0] {
                let mut s = Stage::new(StopButton::default(), channel().0, Box::new(|_| {})).unwrap();
                s.move_to([0, 0, (460.0 * k) as i32, (110.0 * k) as i32], k);
                let (cw, ch) = ((460.0 * k) as u32, (110.0 * k) as u32);
                let mut all = image::RgbImage::new(cw * 2, ch * (faces.len() as u32 + 7));
                let mut row = 0;
                let mut take = |s: &mut Stage| {
                    s.settle();
                    std::thread::sleep(Duration::from_millis(520));
                    s.settle();
                    let look = s.look.clone().unwrap();
                    let (p, at) = s.picture(&look, Instant::now());
                    for (column, back) in [[238.0, 241.0, 245.0], [34.0, 40.0, 52.0]].into_iter().enumerate() {
                        for y in 0..ch {
                            for x in 0..cw {
                                let (px, py) = (x as i32 - at.0, y as i32 - at.1);
                                let c = if px >= 0 && py >= 0 && px < p.w as i32 && py < p.h as i32 { p.px[(py as usize * p.w + px as usize) * 4..][..4].try_into().unwrap() } else { [0u8; 4] };
                                let rest = 1.0 - c[3] as f32 / 255.0;
                                let to = |i: usize, b: f32| (c[i] as f32 + b * rest).round().min(255.0) as u8;
                                all.put_pixel(column as u32 * cw + x, row * ch + y, image::Rgb([to(2, back[0]), to(1, back[1]), to(0, back[2])]));
                            }
                        }
                    }
                    row += 1;
                };
                for (_, face) in &faces {
                    s.on(Cmd::Engine(Engine::Starting));
                    s.on(Cmd::Told(Front::Face(face.clone())));
                    if face.bar.as_ref().is_some_and(|b| b.moves) {
                        s.on(Cmd::At(10, 100));
                    }
                    s.out = s.flight.out();
                    take(&mut s);
                    s.flight.at = None;
                    s.out = false;
                }
                s.on(Cmd::Told(Front::Face(live.clone())));
                s.on(Cmd::Told(Front::Note("找到 3 个排行榜，都打开了。".into())));
                take(&mut s);
                s.state.note = None;
                s.on(Cmd::Engine(Engine::Trouble { text: "未能启动".into(), button: "重试".into(), why: "未找到麦克风".into() }));
                take(&mut s);
                s.state.engine = Engine::On;
                s.over = true;
                s.cross.jump(1.0);
                s.state.face = live.clone();
                take(&mut s);
                s.state.face = Face { open: false, up: false, mic: false, ..live.clone() };
                s.state.typing = Some(Room { long: false, rows: 1, row: (19.0 * k) as i32 });
                take(&mut s);
                s.state.typing = Some(Room { long: true, rows: 2, row: (19.0 * k) as i32 });
                take(&mut s);
                s.state.typing = None;
                take(&mut s);
                s.state.trouble = Some((Trouble::Money(crate::config::Api::DeepSeek), Instant::now()));
                take(&mut s);
                all.save(format!("target/ball-{k}.png")).unwrap();
            }
        })
        .join()
        .unwrap();
    }

    /// With real windows, so it has to be started on a desktop of its own; it does nothing on the one the user sees. There Windows refuses the
    /// focus, and takes two seconds each time.
    #[test]
    #[ignore]
    fn what_is_typed_beside_the_ball_arrives() {
        use windows::Win32::System::StationsAndDesktops::*;
        use windows::Win32::System::Threading::GetCurrentThreadId;
        use windows::Win32::UI::WindowsAndMessaging::*;
        let mut name = [0u16; 64];
        unsafe {
            let d = GetThreadDesktop(GetCurrentThreadId()).unwrap();
            GetUserObjectInformationW(HANDLE(d.0), UOI_NAME, Some(name.as_mut_ptr().cast()), 128, None).unwrap();
        }
        assert!(!String::from_utf16_lossy(&name).starts_with("Default"), "not where the user is");
        let (tx, rx) = channel();
        let ball = Ball::start(StopButton::default(), move |w| drop(tx.send(w))).unwrap();
        ball.engine(Engine::Starting);
        ball.told(Front::Face(Face { live: true, open: true, up: true, ..Default::default() }));
        let until = |f: &dyn Fn() -> Option<HWND>| {
            (0..100).find_map(|_| {
                std::thread::sleep(Duration::from_millis(50));
                f()
            })
        };
        let line = || unsafe { FindWindowExW(FindWindowW(w!("sayhand line"), None).ok(), None, w!("EDIT"), None) }.ok();
        let send = |e, m, c: usize| unsafe { PostMessageW(Some(e), m, WPARAM(c), LPARAM(1)) }.unwrap();
        for said in ["打开计算器", "OK, 123", "一", "二", "三"] {
            ball.pressed(Press::Ball);
            let e = until(&line).expect("the line opens");
            assert!(until(&|| crate::type_box::is_open().then(HWND::default)).is_some());
            for c in said.encode_utf16() {
                send(e, WM_CHAR, c as usize);
            }
            send(e, WM_KEYDOWN, 0x0D);
            assert!(matches!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), Wish::Line(l) if l == said));
            assert!(until(&|| line().map_or(Some(HWND::default()), |_| None)).is_some(), "and closes");
        }
        // a long text gets more room, and then one line more at a time
        ball.pressed(Press::Ball);
        let e = until(&line).unwrap();
        let size = |e| unsafe {
            let mut r = RECT::default();
            GetClientRect(e, &mut r).unwrap();
            (r.right, r.bottom)
        };
        let short = size(e);
        let typed = |n: usize| {
            let there = || unsafe { SendMessageW(e, WM_GETTEXTLENGTH, None, None) }.0 as usize;
            let all = there() + n;
            (0..n).for_each(|_| send(e, WM_CHAR, '字' as usize));
            // the two seconds for the focus come first
            assert!(until(&|| (there() == all).then(HWND::default)).is_some());
            std::thread::sleep(Duration::from_millis(400));
            size(e)
        };
        assert_eq!(typed(3), short);
        let long = typed(8);
        assert!(long.0 > 2 * short.0 && long.1 == short.1, "{short:?} {long:?}");
        assert_eq!(typed(20), (long.0, 2 * long.1));
        assert_eq!(typed(200), (long.0, ROWS as i32 * long.1), "after that it scrolls");
        send(e, WM_KEYDOWN, 0x0D);
        assert!(matches!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), Wish::Line(l) if l.chars().count() == 231));
        assert!(until(&|| line().map_or(Some(HWND::default()), |_| None)).is_some());
        // Esc says nothing
        ball.pressed(Press::Ball);
        let e = until(&line).unwrap();
        send(e, WM_CHAR, 'x' as usize);
        send(e, WM_KEYDOWN, 0x1B);
        assert!(until(&|| (line().is_none() && !crate::type_box::is_open()).then(HWND::default)).is_some());
        assert!(rx.try_recv().is_err());
        ball.quit();
    }

    /// While the user types, a press on the ball or the edge of the strip went through to the window behind: the menu of the desktop opened, and
    /// the line was gone. Also with real windows on a desktop of its own.
    #[test]
    #[ignore]
    fn what_is_pressed_beside_the_line_stays_with_us() {
        use windows::Win32::System::StationsAndDesktops::*;
        use windows::Win32::System::Threading::GetCurrentThreadId;
        use windows::Win32::UI::WindowsAndMessaging::*;
        let mut name = [0u16; 64];
        unsafe {
            let d = GetThreadDesktop(GetCurrentThreadId()).unwrap();
            GetUserObjectInformationW(HANDLE(d.0), UOI_NAME, Some(name.as_mut_ptr().cast()), 128, None).unwrap();
        }
        assert!(!String::from_utf16_lossy(&name).starts_with("Default"), "not where the user is");
        let ((tx, rx), buttons) = (channel(), StopButton::default());
        let ball = Ball::start(buttons.clone(), move |w| drop(tx.send(w))).unwrap();
        ball.engine(Engine::Starting);
        ball.told(Front::Face(Face { live: true, open: true, up: true, ..Default::default() }));
        let wait = || std::thread::sleep(Duration::from_millis(1200));
        wait();
        let glass = unsafe { FindWindowW(w!("sayhand ball"), None) }.unwrap();
        let through = || unsafe { GetWindowLongW(glass, GWL_EXSTYLE) } as u32 & WS_EX_TRANSPARENT.0 != 0;
        let edit = || unsafe { FindWindowExW(FindWindowW(w!("sayhand line"), None).ok(), None, w!("EDIT"), None) }.ok();
        let rect = |h| unsafe {
            let mut r = RECT::default();
            GetWindowRect(h, &mut r).unwrap();
            r
        };
        let post = |h, m, c: usize, x: i32, y: i32| unsafe { PostMessageW(Some(h), m, WPARAM(c), LPARAM((y << 16 | x & 0xFFFF) as isize)) }.unwrap();
        // a press at this place of the desktop, on the window that gets it there
        let press = |x: i32, y: i32, right: bool| {
            let (h, mut p) = (unsafe { WindowFromPoint(POINT { x, y }) }, POINT { x, y });
            let _ = unsafe { ScreenToClient(h, &mut p) };
            for m in if right { [WM_RBUTTONDOWN, WM_RBUTTONUP] } else { [WM_LBUTTONDOWN, WM_LBUTTONUP] } {
                post(h, m, 0, p.x, p.y);
            }
            h
        };
        assert!(through() && buttons.at(rect(glass).left, 0).is_none(), "else the hook is all there is");
        ball.pressed(Press::Ball);
        wait();
        let (e, k) = (edit().expect("the line opens"), rect(glass));
        let r = rect(e);
        let mid = (r.top + r.bottom) / 2;
        assert!(!through() && crate::type_box::is_open());
        for c in "写到一半".encode_utf16() {
            post(e, WM_CHAR, c as usize, 1, 0);
        }
        // the ball at the left, and the edge above and below the text
        let edge = (r.left - 25, mid);
        assert!(k.left < edge.0 && buttons.at(edge.0, edge.1) == Some(Press::Field));
        for (x, y) in [edge, (r.left + 20, r.top - 5), (r.left + 20, r.bottom + 5)] {
            assert_eq!(press(x, y, true), glass, "nothing behind it gets the press");
            assert!(matches!(rx.recv_timeout(Duration::from_secs(3)).unwrap(), Wish::Press(Press::Menu)));
        }
        // the menu takes the focus, and the line waits for it
        let line = unsafe { FindWindowW(w!("sayhand line"), None) }.unwrap();
        let typed = || {
            let mut b = [0u16; 32];
            let n = unsafe { SendMessageW(e, WM_GETTEXT, Some(WPARAM(32)), Some(LPARAM(b.as_mut_ptr() as isize))) }.0;
            String::from_utf16_lossy(&b[..n as usize])
        };
        crate::type_box::menu_opens();
        post(line, WM_ACTIVATE, WA_INACTIVE as usize, 0, 0);
        wait();
        assert!(edit() == Some(e) && typed() == "写到一半");
        // in the text itself Windows opens its own, with everything one expects there
        assert_eq!(press(r.left + 10, mid, true), e);
        wait();
        let menu = unsafe { FindWindowW(w!("#32768"), None) }.expect("the menu of the field");
        let names: Vec<String> = unsafe {
            let m = HMENU(SendMessageW(menu, 0x01E1, None, None).0 as *mut _);
            let name = |i| {
                let mut b = [0u16; 64];
                let n = GetMenuStringW(m, i, Some(&mut b), MF_BYPOSITION);
                String::from_utf16_lossy(&b[..n as usize])
            };
            (0..GetMenuItemCount(Some(m)) as u32).map(name).collect()
        };
        println!("{names:?}");
        assert!(names.iter().any(|n| n.contains("&P")), "paste: {names:?}");
        let at = rect(menu);
        assert!(crate::type_box::menu_at(at.left + 20, at.bottom - 10) && !crate::type_box::menu_at(edge.0, edge.1));
        post(e, WM_CANCELMODE, 0, 0, 0);
        wait();
        // something was picked in ours: the user goes there
        crate::type_box::menu_closed(HWND::default(), true);
        wait();
        assert!(edit().is_none() && !crate::type_box::is_open() && through());
        assert!(rx.try_recv().is_err(), "and what was half written is not sent");
        ball.quit();
    }

    #[test]
    fn the_pointer_leaves_the_ball_and_comes_back() {
        std::thread::spawn(|| unsafe {
            use windows::Win32::System::StationsAndDesktops::*;
            let d = CreateDesktopW(w!("sayhand-ball-test"), None, None, DESKTOP_CONTROL_FLAGS(0), GENERIC_ALL.0, None).unwrap();
            SetThreadDesktop(d).unwrap();
            let mut f = Flight::new(FLYING, Duration::from_secs(4)).unwrap();
            let pics = Pictures::new(1.0, FLYING).unwrap();
            let (home, now) = ((960.0, 30.0), Instant::now());
            assert!(!f.out());
            // it may stay for long, so nobody's clicks end on it, and the model does not see it
            let ex = GetWindowLongW(f.glass.hwnd, GWL_EXSTYLE) as u32;
            assert!(ex & WS_EX_TRANSPARENT.0 != 0 && ex & WS_EX_NOACTIVATE.0 != 0);
            let mut a = 0;
            GetWindowDisplayAffinity(f.glass.hwnd, &mut a).unwrap();
            assert_eq!(a, WDA_EXCLUDEFROMCAPTURE.0);
            f.go(500, 600, home);
            let (at, _) = f.seen(home, f.off.0).unwrap();
            assert!((at.0 - home.0).hypot(at.1 - home.1) < 1.0, "it comes out of the ball: {at:?}");
            assert_eq!(f.seen(home, now + Duration::from_secs(1)).unwrap().0, (500.0, 600.0), "and is where the work is soon after");
            f.stays = true;
            assert!(!f.draw(&pics, 1.0, home, now + Duration::from_secs(60)) && f.leaving.is_none(), "as long as the task goes on it stays");
            f.stays = false;
            assert!(!f.draw(&pics, 1.0, home, now + Duration::from_secs(61)) && f.leaving.is_some());
            assert!(f.draw(&pics, 1.0, home, now + Duration::from_secs(63)) && !f.out());
        })
        .join()
        .unwrap();
    }
}
