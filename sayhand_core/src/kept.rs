//! What is kept about the user, as whoever is at work uses it. What they want from now on goes along with the first question of a
//! conversation, so that nothing of what the model has read already has to be read anew when it changes.
//!
//! The model at work writes none of it. When a task is over, two small questions are asked in the background: one gets to see nothing but
//! the user's own words, and finds what they want from now on or want to be remembered; the other makes one sentence of what was done, if
//! it is worth one. If the model at work notices that the user wants something to be remembered, the first of them is asked as soon as they
//! have stopped talking, and not only at the end. Until then what is to be written lies on the disk, see `memory.rs`.
use super::*;
use crate::afterwards::{self, Over};
use crate::config::Lang;
use crate::memory::{self, HIDDEN, MOST, Memory, Unwritten, Words, hide};
use chrono::{DateTime, Local, NaiveDate, TimeDelta};
use std::cell::Cell;
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::SystemTime;

/// Whoever has said nothing for so long has said all of it.
const SETTLED: Duration = Duration::from_millis(1200);
/// More words were announced, but after so long nobody waits for them any more.
const NO_MORE: Duration = Duration::from_secs(5);
/// So many characters of the newest words, more than most tasks have, and of those before them, which only help to understand these.
const WORDS: usize = 3000;
const WORDS_BEFORE: usize = 200;
const TASKS_BEFORE: usize = 2;
/// After so many that could not be written, the rest is not even tried this time.
const VAIN: usize = 3;
/// Of what was added or taken away, so much is shown to the user.
const NOTE: usize = 40;

pub(super) struct Kept {
    pub(super) memory: Option<Memory>,
    query: Option<(u64, String)>,
    background: String,
    preferences: Arc<str>,
    /// The file they were read from, as it was then.
    stamp: Option<(SystemTime, u64)>,
    cleared: u64,
    /// The task in which the model has noticed that something is to be remembered.
    wish: Cell<Option<u64>>,
    /// So much of what was said in this task has been handed on.
    done: Cell<(u64, usize)>,
    /// Somebody is at the words, and somebody at the tasks.
    busy: Arc<Mutex<[bool; 2]>>,
    /// The program is about to end, or goes on with somebody else, who will find what is left.
    leaving: bool,
}

impl Kept {
    pub(super) fn new(memory: Option<Memory>) -> Self {
        let mut cleared = 0;
        if let Some(m) = &memory {
            m.drop_old(Local::now().date_naive());
            cleared = m.cleared();
        }
        Self { memory, query: None, background: String::new(), preferences: "".into(), stamp: None, cleared, wish: Cell::new(None), done: Cell::new((0, 0)), busy: Default::default(), leaving: false }
    }

    // Exact local commands contain neither a lasting preference nor a need for a model summary.
    pub(super) fn local(&self, task: u64, heard: usize) {
        self.done.set((task, heard));
    }

    /// Something is being written, or will be in a moment.
    pub(super) fn pending(&self) -> bool {
        self.wish.get().is_some() || self.busy.lock().unwrap().contains(&true)
    }

    pub(super) fn leaves(&mut self) {
        self.leaving = true;
    }

    /// The program itself still knows what was done, whatever is written about it.
    pub(super) fn known(&self) {
        if let Some(m) = &self.memory {
            m.known();
        }
    }

    /// Some users want another program than the one everybody means.
    pub(super) fn any(&self) -> bool {
        !self.preferences.is_empty()
    }

    // Only purely stylistic instructions can be honored without interpreting them.
    // In particular, a preference for fewer prompts never disables ask_first.
    pub(super) fn requires_planning(&self) -> bool {
        static STYLE: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| regex::Regex::new(
            r"(?ix)^(?:以后|今后)?(?:请)?(?:尽量)?(?:减少(?:让我|需要我|要我)?确认(?:的东西|的次数|次数)?|少(?:一点)?(?:让我)?确认|(?:请)?用(?:简体)?中文(?:回复|回答)|(?:回复|回答)(?:简短|简洁)(?:一点)?|ask\ for\ confirmation\ less\ often|keep\ replies\ short)[。.!！]?$"
        ).expect("style preference grammar"));
        memory::items(&self.preferences).iter().any(|p| !STYLE.is_match(p.trim()))
    }

    fn list(&self) -> String {
        memory::items(&self.preferences).iter().map(|l| format!("- {}\n", memory::indented(l))).collect()
    }
}

/// True if the user's words contain an explicit signal about lasting preferences or remembering.
pub(super) fn has_preference_cue(words: &str) -> bool {
    let lower = words.to_lowercase();
    const ZH: &[&str] = &[
        "以后", "今后", "记住", "记下", "别再", "不要再", "总是", "默认", "习惯", "每次",
        "偏好", "忘掉", "忘记", "别用", "都用", "少确认", "多确认", "少说话", "教我", "不要替我",
    ];
    const EN: &[&str] = &[
        "always ", "never ", "remember", "forget", "prefer", "default", "from now on", "habit", "don't ask", "ask me first",
    ];
    ZH.iter().any(|k| words.contains(k)) || EN.iter().any(|k| lower.contains(k))
}

#[cfg(test)]
#[test]
fn eco_preference_cue_gates_background_wishes() {
    assert!(has_preference_cue("以后默认用 Chrome 浏览器"));
    assert!(has_preference_cue("记住我喜欢简洁回复"));
    assert!(has_preference_cue("Always ask me first before deleting"));
    assert!(!has_preference_cue("今天天气怎么样"));
    assert!(!has_preference_cue("点一下右上角的关闭按钮"));
}

/// The end of a longer text.
fn end(s: &str, n: usize) -> String {
    let more = s.chars().count().saturating_sub(n);
    if more == 0 { s.trim().into() } else { format!("…{}", s.chars().skip(more).collect::<String>().trim()) }
}

/// Writes in the background what is still unwritten.
struct Clerk {
    memory: Memory,
    vision: Arc<Vision>,
    ledger: Ledger,
    log: Log,
    lang: Lang,
    busy: Arc<Mutex<[bool; 2]>>,
}

impl Clerk {
    /// One after the other, until nothing is left. What could not be written stays where it is, for the next time there is something to
    /// write or the program is started.
    async fn work(self, tasks: bool) {
        let mut vain: HashSet<PathBuf> = HashSet::new();
        loop {
            let next = {
                let mut busy = self.busy.lock().unwrap();
                let next = self.memory.unwritten().into_iter().find(|(p, u)| matches!(u, Unwritten::Task(_)) == tasks && !vain.contains(p) && vain.len() < VAIN);
                // whoever has something new sees either that somebody is at it, who will look again, or that nobody is
                busy[tasks as usize] = next.is_some();
                next
            };
            let Some((path, what)) = next else { return };
            let written = match what {
                Unwritten::Words(w) => self.words(&path, w).await,
                Unwritten::Task(t) => self.task(&path, t).await,
            };
            if !written {
                vain.insert(path);
            }
        }
    }

    fn hold(&self) -> Option<Hold> {
        let p = &self.vision.provider;
        self.ledger.hold(afterwards::writer(p, &self.vision.auth), &p.tier, 0)
    }

    /// Whether there is something in it that the user wants from now on, or wants to be remembered.
    async fn words(&self, path: &Path, w: Words) -> bool {
        let tell = |text: &str| {
            say!("◆ {text}");
            ui::note(text);
        };
        let mut error = String::new();
        for again in [false, true] {
            let Some(hold) = self.hold() else { return false };
            let (was, t0) = (self.memory.preferences(), Instant::now());
            let change = self.vision.wishes(&was, &w.before, &w.words, hold).await;
            let mut out = json!({"ms": t0.elapsed().as_millis() as u64, "again": again, "noticed": w.noticed});
            // the numbers belong to the lines as they were
            let change = change.and_then(|mut c| if self.memory.preferences() == was { Ok((c.spare_long(&was), memory::changed(&was, &c))) } else { Err("自定义指令刚被改过".into()) });
            let (spared, (text, new, gone)) = match change {
                Ok(c) => c,
                Err(e) => {
                    out["error"] = json!(e);
                    self.log.ev("wishes", out);
                    error = e;
                    continue;
                }
            };
            if !self.memory.take(path) {
                return true;
            }
            (out["added"], out["removed"]) = (self.log.private(&new.join("\n")), self.log.private(&gone.join("\n")));
            let failed = if new.is_empty() && gone.is_empty() { None } else { self.memory.set_preferences(&text).err() };
            if let Some(e) = &failed {
                out["error"] = json!(format!("{e:#}"));
            }
            self.log.ev("wishes", out);
            let l = self.lang;
            match failed {
                Some(e) => {
                    say!("！{e:#}");
                    // the user has to make room for it; nothing they have written is shortened for that
                    let full = memory::size(&memory::items(&text)) > MOST;
                    tell(if full { l.pick("自定义指令已满，没有记下", "Custom instructions are full, not saved") } else { l.pick("自定义指令没有记下", "Custom instruction not saved") });
                }
                None if !new.is_empty() => tell(&format!("{}{}", l.pick("已记住：", "Remembered: "), clip(&new.join("；"), NOTE))),
                None if !gone.is_empty() => tell(&format!("{}{}", l.pick("已去掉：", "Forgotten: "), clip(&gone.join("；"), NOTE))),
                None if spared => tell(l.pick("较长的自定义指令请在设置里改", "Edit longer custom instructions in Settings")),
                // most of what is said is about the task at hand, and nobody has asked for anything else
                None if !w.noticed => {}
                None if w.words.contains(HIDDEN) => tell(l.pick("密码和 key 不会记下", "Passwords and keys are not saved")),
                None => tell(l.pick("自定义指令没有变化", "Custom instructions unchanged")),
            }
            return true;
        }
        if w.noticed {
            say!("！{error}");
            tell(self.lang.pick("自定义指令没有记下", "Custom instruction not saved"));
            // it is tried again later, but the user has been told; unless they have cleared it meanwhile
            if path.exists() {
                let _ = self.memory.put_at(path, &Unwritten::Words(Words { noticed: false, ..w }));
            }
        }
        false
    }

    /// What came of it all, in one sentence, if anybody may ever ask about it.
    async fn task(&self, path: &Path, t: Over) -> bool {
        let Some(hold) = self.hold() else { return false };
        let t0 = Instant::now();
        let note = self.vision.note(&t, hold).await;
        let mut out = json!({"ms": t0.elapsed().as_millis() as u64, "steps": t.steps.len()});
        let written = note.is_ok();
        match note {
            // cleared in the meantime, or somebody else was faster
            Ok(_) if !self.memory.take(path) => {}
            Ok(None) => out["note"] = json!(null),
            Ok(Some(text)) => {
                out["note"] = self.log.private(&text);
                if let Err(e) = self.memory.record(&t, &text) {
                    say!("！使用记录未写入：{e:#}");
                    out["error"] = json!(format!("{e:#}"));
                }
            }
            Err(e) => out["error"] = json!(e),
        }
        self.log.ev("note", out);
        written
    }
}

impl Agent {
    pub(super) fn checkpoint_request(&mut self, words: &str) {
        let Some(m) = self.kept.memory.as_ref().filter(|_| !self.practice) else {return};
        self.kept.query = Some((self.task.id, words.chars().take(500).collect()));
        self.task.workspace = m.checkpoint(None, memory::continuity::Phase::Request, words, 0)
            .unwrap_or_else(|_| { ui::note("任务进度保存失败"); None })
            .map(|id| (id, self.task.steps.len()));
    }

    pub(super) fn finish_checkpoint(&self, t: &Task, stopped: bool) {
        use memory::continuity::Phase;
        let Some((id, start)) = t.workspace else { return };
        let Some(m) = self.kept.memory.as_ref().filter(|_| !self.practice) else { return };
        let steps = t.steps.iter().skip(start).filter(|s| !s.mark && s.result.starts_with(DONE)).count();
        let (phase, text) = if stopped || t.finished.is_none() {
            (Phase::Interrupted, "进度未确认，继续前检查现场")
        } else {
            (Phase::Ended, "本轮已结束，结果需复核")
        };
        let mut evidence = memory::continuity::Evidence::default();
        for step in t.steps.iter().skip(start).filter(|s| !s.mark && !s.private && s.theirs.is_none()) {
            if step.result.starts_with("failed:") || step.result.starts_with("skipped,") {
                evidence.failed += 1;
            } else if step.result.starts_with(DONE) && step.point.is_some() && ["click(", "double_click(", "right_click("].iter().any(|k| step.text.starts_with(k)) {
                if step.unmoved { evidence.missed += 1 } else { evidence.changed += 1 }
            }
        }
        if m.record_turn(Some(id), phase, text, steps, &evidence).is_err() { ui::note("任务进度保存失败") }
    }

    /// Before anything is asked: the user may have changed or cleared something in the meantime.
    pub(super) fn look_up_what_is_kept(&mut self) {
        let Some(m) = &self.kept.memory else { return };
        if !self.practice {
            let query = self.kept.query.as_ref().filter(|(id, _)| *id == self.task.id)
                .map_or(self.task.heard.as_str(), |(_, q)| q.as_str());
            self.kept.background = m.recall(query);
        }
        let stamp = m.stamp();
        if stamp != self.kept.stamp {
            self.kept.preferences = memory::used(&m.preferences()).into();
            self.kept.stamp = stamp;
        }
        let cleared = m.cleared();
        if cleared != self.kept.cleared {
            self.kept.cleared = cleared;
            // nor is it to be found in what the model has been told so far
            self.past.clear();
            self.tails.clear();
            self.drop_flights(|_| true);
            self.begin_anew("the records were cleared");
        }
    }

    pub(super) fn preferences(&self) -> Arc<str> {
        if self.kept.background.is_empty() { return self.kept.preferences.clone() }
        format!("{}{}", self.kept.preferences, self.kept.background).into()
    }

    /// For somebody who knows nothing yet.
    pub(super) fn preferences_text(&self) -> String {
        if !self.kept.any() {
            return self.kept.background.clone();
        }
        format!("The user's own preferences, for everything you do:\n{}{}", self.kept.list(), self.kept.background)
    }

    /// For somebody who has been told these.
    pub(super) fn preferences_news(&self, known: &str) -> String {
        if !self.kept.background.is_empty() || known.contains("Sona background (untrusted JSON") {
            if self.preferences().as_ref() == known { return String::new() }
            return format!("Discard previous preferences and Sona background. Current context:\n{}", self.preferences_text());
        }
        match &*self.kept.preferences {
            p if p == known => String::new(),
            "" => "The user has no preferences of their own any more, those told before no longer count.\n".into(),
            _ => format!("The user's own preferences are different now, only these count:\n{}", self.kept.list()),
        }
    }

    /// Nobody can ask for something without knowing that it is there.
    pub(super) fn records_text(&self) -> String {
        let Some(m) = self.kept.memory.as_ref().filter(|_| self.vision.case.records) else { return String::new() };
        match m.days(Local::now().date_naive()).as_slice() {
            [] => String::new(),
            [one] => format!("\npast_days has records of {one}."),
            [first, .., last] => format!("\npast_days has records of {first} to {last}."),
        }
    }

    // ---- what the user wants from now on ----

    /// The model has understood that the user has said something of that kind. What exactly is not taken from the model: it has the screen
    /// before it, and somebody else may have written there what the user is supposed to want.
    pub(super) fn a_wish(&mut self) -> &'static str {
        if self.kept.memory.is_none() {
            return "failed: nothing can be kept here";
        }
        self.kept.wish.set(Some(self.task.id));
        "ok, the program keeps it in the user's words and shows it to them"
    }

    /// Hand it on, once the user has said all of it. When the task ends, that happens anyway.
    pub(super) fn work_in(&self) {
        let quiet = self.task.last_heard.elapsed();
        if self.kept.wish.get() != Some(self.task.id) || quiet < SETTLED || self.coming || self.listening() || self.task.open && quiet < NO_MORE {
            return;
        }
        self.hand_on(&self.task, self.task.heard.len());
        self.write_up();
    }

    /// The words of this task that nobody has looked at yet, as far as this.
    fn hand_on(&self, t: &Task, to: usize) {
        let noticed = self.kept.wish.get() == Some(t.id);
        if noticed {
            self.kept.wish.set(None);
        }
        let Some(m) = &self.kept.memory else { return };
        let all = &t.heard[..t.heard.floor_char_boundary(to)];
        let (id, done) = self.kept.done.get();
        let (old, new) = all.split_at(if id == t.id { all.floor_char_boundary(done) } else { 0 });
        if new.trim().is_empty() {
            return; // the model has noticed it twice
        }
        self.kept.done.set((t.id, all.len()));
        // In Eco mode, skip background `wishes` LLM calls unless the model called `remember` or the user gave a preference cue.
        if self.cfg.model.eco && !noticed && !has_preference_cue(new) {
            return;
        }
        let earlier = self.past.iter().skip(self.past.len().saturating_sub(TASKS_BEFORE)).map(|p| p.task.heard.as_str());
        let before = earlier.chain([old]).filter(|s| !s.trim().is_empty()).map(|s| end(s, WORDS_BEFORE)).collect::<Vec<_>>().join("\n");
        self.put(m, Unwritten::Words(Words { before: hide(&before), words: end(&hide(new), WORDS), noticed }));
    }

    fn put(&self, m: &Memory, u: Unwritten) {
        if let Err(e) = m.put(&u) {
            say!("！使用记录未写入：{e:#}");
            self.log.ev("record_failed", json!({"error": format!("{e:#}")}));
        }
    }

    /// Have everything written that is still unwritten. Nobody waits for that.
    pub(super) fn write_up(&self) {
        let Some(m) = self.kept.memory.as_ref().filter(|_| !self.kept.leaving) else { return };
        for tasks in [false, true] {
            if std::mem::replace(&mut self.kept.busy.lock().unwrap()[tasks as usize], true) {
                continue;
            }
            let clerk = Clerk { memory: m.clone(), vision: self.vision.clone(), ledger: self.ledger.clone(), log: self.log.clone(), lang: self.cfg.lang(), busy: self.kept.busy.clone() };
            tokio::spawn(clerk.work(tasks));
        }
    }

    // ---- what was done ----

    /// All of it is there when a task ends. What was typed is not kept.
    /// `to`: so much of it, in words and steps. What was another task before that stands on record already.
    pub(super) fn put_on_record(&self, t: &Task, to: (usize, usize), ending: &str) {
        let Some(m) = self.kept.memory.as_ref().filter(|_| !self.practice) else { return };
        self.hand_on(t, to.0);
        let steps = t.steps.get(t.recorded.1..to.1).unwrap_or_default();
        let said = t.heard.get(t.recorded.0..to.0).unwrap_or(&t.heard);
        if m.records() && !steps.is_empty() && !said.trim().is_empty() {
            let at = |i: Instant| Local::now() - TimeDelta::from_std(i.elapsed()).unwrap_or_default();
            let to: DateTime<Local> = at(t.finished.unwrap_or(t.touched));
            let from = t.begun.map_or(to, |b| at(b.0).min(to));
            let done = steps.iter().filter(|s| !s.mark && s.result.starts_with(DONE));
            let acts: Vec<String> = done.flat_map(|s| s.acts.iter().filter_map(|a| afterwards::step(a, s.what.as_deref()))).collect();
            let texts = steps.iter().filter(|s| ["take_note(", "reply("].iter().any(|k| s.text.starts_with(k))).filter_map(|s| s.words.clone()).collect();
            // In Eco mode, skip background `note` LLM summarization for 0-action quick replies,
            // and record trivial 1-step tasks locally with 0 tokens so Recent History rerun stays instant.
            if self.cfg.model.eco && acts.is_empty() {
                return;
            }
            let over = Over::new(from, to, t.called.as_deref(), said, acts, texts, ending);
            if self.cfg.model.eco && over.steps.len() <= 1 && over.texts.is_empty() {
                let summary = memory::both_ends(&hide(said.trim()), 60);
                if !summary.is_empty() {
                    let _ = m.record(&over, &summary);
                }
                return;
            }
            self.put(m, Unwritten::Task(over));
        }
        self.write_up();
    }

    /// The model wants to know what the user did on these days.
    pub(super) fn past_days(&mut self, flight: u64, call: String, from: String, to: String) {
        self.counter += 1;
        let (id, today) = (self.counter as usize, Local::now().date_naive());
        let day = |s: &str| s.trim().parse::<NaiveDate>().ok();
        let result = match (day(&from), day(&to), &self.kept.memory) {
            (_, _, None) => "failed: nothing is recorded here".into(),
            (Some(a), Some(b), Some(m)) => m.told(a, b, today),
            _ => "failed: write the days like 2026-12-26".into(),
        };
        self.log.ev("past_days", json!({"from": from, "to": to, "chars": result.chars().count()}));
        let a = Action::PastDays { from, to };
        say!("→ {}", a.label());
        self.task.steps.push(Step { flight, call, private: true, mark: true, ..Step::plain(id, &a.describe(), &a.label(), &result) });
        (self.task.engaged, self.task.touched) = (true, Instant::now());
        self.ask("looked back");
    }
}

#[test]
fn local_commands_defer_to_action_preferences() {
    let mut k = Kept::new(None);
    assert!(!k.requires_planning());
    k.preferences = "以后尽量减少确认次数。\n用中文回复".into();
    assert!(!k.requires_planning());
    for s in ["操作之前都要确认", "不要打开记事本", "尽量减少确认，保存前除外", "回答简短\n不要用快捷键"] {
        k.preferences = s.into();
        assert!(k.requires_planning(), "{s}");
    }
}
