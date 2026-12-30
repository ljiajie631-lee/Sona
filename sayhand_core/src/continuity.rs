use super::Memory;
use crate::wincrypt::{seal, unseal};
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    fs,
    sync::{LazyLock, Mutex},
};

#[path = "recall.rs"]
mod recall;
#[path = "teaching.rs"]
pub(crate) mod teaching;
pub(crate) use recall::Evidence;
static LOCK: Mutex<()> = Mutex::new(());
const FILE: &str = "continuity.v1.bin";
#[derive(Default, Serialize, Deserialize)]
struct Vault {
    #[serde(default)]
    manual: bool,
    #[serde(default)]
    recent: Option<u64>,
    version: u8,
    next: u64,
    active: Option<u64>,
    entries: Vec<Entry>,
    #[serde(default)]
    skills: Vec<teaching::Skill>,
}
#[derive(Serialize, Deserialize)]
struct Entry {
    id: u64,
    source: String,
    text: String,
    updated: String,
    task: bool,
    #[serde(default)]
    evidence: Evidence,
    events: Vec<Event>,
}
// Only observed lifecycle data. Future evaluators can consume events without
// granting them an execution capability or treating replies as verified results.
#[derive(Serialize, Deserialize)]
struct Event {
    at: String,
    phase: Phase,
    detail: String,
    steps: usize,
}
#[derive(Serialize, Deserialize, Clone, Copy, PartialEq)]
pub(crate) enum Phase {
    Request,
    Ended,
    Progress,
    Interrupted,
}
fn now() -> String {
    chrono::Local::now().format("%Y-%m-%d %H:%M:%S").to_string()
}
fn safe(s: &str) -> bool {
    static PRIVATE: LazyLock<regex::Regex> = LazyLock::new(|| {
        regex::Regex::new(
        r"(?i)密码|口令|验证码|密钥|令牌|私钥|身份证|银行卡|pass(word|wd|phrase)|secret|token|cookie|authorization|bearer|api[ _-]?key|private key|sk-|gh[pousr]_|github_pat_|[a-z0-9_/-]{32,}|[0-9]{6,}|://[^/ ]+@"
    ).unwrap()
    });
    !s.trim().is_empty()
        && s.chars().count() <= 500
        && !s.contains(char::is_control)
        && !PRIVATE.is_match(s)
}
impl Vault {
    fn change(&mut self, op: &str, id: u64, s: &str) -> Result<()> {
        let s = s.trim();
        if matches!(op, "select" | "mode" | "erase" | "delete" | "task") {
            self.recent = None;
        }
        match op {
            "note" | "codex" | "task" | "edit" => {
                ensure!(
                    safe(s),
                    "请输入 1–500 字单行内容，避免凭据、长数字或敏感信息"
                );
                ensure!(
                    !self
                        .entries
                        .iter()
                        .any(|e| e.text == s && (op != "edit" || e.id != id)),
                    "已有相同内容"
                );
                if op == "edit" {
                    let e = self
                        .entries
                        .iter_mut()
                        .find(|e| e.id == id)
                        .context("条目已删除")?;
                    e.text = s.into();
                    e.updated = now();
                    if !e.source.contains("修订") {
                        e.source += " · 已修订"
                    }
                } else {
                    ensure!(self.entries.len() < 80, "最多 80 条，请先整理");
                    self.next += 1;
                    self.entries.push(Entry {
                        id: self.next,
                        source: if op == "codex" {
                            "Codex 摘要"
                        } else {
                            "手动"
                        }
                        .into(),
                        text: s.into(),
                        updated: now(),
                        task: op == "task",
                        evidence: Evidence::default(),
                        events: vec![],
                    });
                    if op == "task" {
                        self.active = Some(self.next)
                    }
                }
                ensure!(
                    self.entries
                        .iter()
                        .filter(|e| !e.task)
                        .map(|e| e.text.chars().count() + 10)
                        .sum::<usize>()
                        <= 1500,
                    "长期记忆总量超出 1500 字预算，请精简"
                );
            }
            "progress" => {
                ensure!(safe(s), "请填写 1–500 字非敏感进度");
                ensure!(
                    self.observe(
                        id,
                        Event {
                            at: now(),
                            phase: Phase::Progress,
                            detail: s.into(),
                            steps: 0
                        }
                    ),
                    "当前任务已变化，请刷新"
                );
            }
            "mode" => {
                self.manual = id != 0;
                if self.manual {
                    self.active = None
                }
            }
            "select" => {
                ensure!(
                    id == 0 || self.entries.iter().any(|e| e.task && e.id == id),
                    "任务不存在"
                );
                if id == 0 {
                    self.manual = true
                }
                self.active = (id != 0).then_some(id)
            }
            "delete" => {
                self.entries.retain(|e| e.id != id);
                if self.active == Some(id) {
                    self.active = None
                }
            }
            "erase" => {
                self.manual = true;
                self.entries.clear();
                self.skills.clear();
                self.active = None
            }
            "reset" => {
                let e = self
                    .entries
                    .iter_mut()
                    .find(|e| e.id == id && e.task)
                    .context("任务不存在")?;
                e.events.clear();
                e.evidence = Evidence::default();
            }
            _ => anyhow::bail!("未知操作"),
        }
        Ok(())
    }
    fn observe(&mut self, id: u64, event: Event) -> bool {
        let Some(e) = self
            .entries
            .iter_mut()
            .find(|e| e.task && e.id == id && Some(id) == self.active)
        else {
            return false;
        };
        if !safe(&event.detail) {
            return false;
        }
        e.updated = event.at.clone();
        e.events.push(event);
        if e.events.len() > 6 {
            e.events.remove(0);
        }
        true
    }
}
impl Memory {
    fn vault(&self, update: impl FnOnce(&mut Vault) -> Result<bool>) -> Result<Vault> {
        let _guard = LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let path = self.dir.join(FILE);
        let mut v: Vault = match fs::read(&path) {
            Ok(bytes) => serde_json::from_slice(&unseal(&bytes)?)?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Vault {
                version: 1,
                ..Default::default()
            },
            Err(e) => return Err(e.into()),
        };
        ensure!(v.version == 1, "不支持的记忆版本");
        if update(&mut v)? {
            fs::create_dir_all(&self.dir)?;
            let tmp = path.with_extension("tmp");
            fs::write(&tmp, seal(&serde_json::to_vec(&v)?)?)?;
            fs::rename(tmp, path)?;
        }
        Ok(v)
    }
    pub(crate) fn panel(&self, op: &str, id: u64, s: &str) -> Result<Value> {
        if matches!(op, "teach" | "correct" | "runSkill") {
            self.skill_command(op, s)?;
        }
        if op == "stopSkill" {
            teaching::cancel();
        }
        let v = self.vault(|v| {
            if op == "deleteSkill" {
                ensure!(!teaching::busy(), "请先停止示范或回放");
                v.skills.retain(|x| x.name != s);
                return Ok(true);
            }
            if op == "erase" {
                teaching::cancel();
            }
            if matches!(op, "list" | "teach" | "correct" | "runSkill" | "stopSkill") {
                return Ok(false);
            }
            v.change(op, id, s)?;
            Ok(true)
        })?;
        Ok(json!({"say":"vault","op":op,"data":v,"busy":teaching::busy()}))
    }
    #[cfg(test)]
    fn background(&self) -> String {
        self.recall("")
    }
    pub(crate) fn recall(&self, query: &str) -> String {
        self.vault(|_| Ok(false))
            .map(|v| v.retrieve(query))
            .unwrap_or_default()
    }
    pub(crate) fn checkpoint(
        &self,
        bound: Option<u64>,
        phase: Phase,
        text: &str,
        steps: usize,
    ) -> Result<Option<u64>> {
        self.record_turn(bound, phase, text, steps, &Evidence::default())
    }
    pub(crate) fn record_turn(
        &self,
        bound: Option<u64>,
        phase: Phase,
        text: &str,
        steps: usize,
        evidence: &Evidence,
    ) -> Result<Option<u64>> {
        let detail = text.split_whitespace().collect::<Vec<_>>().join(" ");
        let mut saved = None;
        self.vault(|v| {
            let (dirty, record) = if phase == Phase::Request {
                v.route(&detail)
            } else {
                (false, true)
            };
            if !record {
                return Ok(dirty);
            }
            let Some(id) = v.active else { return Ok(dirty) };
            if phase != Phase::Request && bound != Some(id) {
                return Ok(false);
            }
            if phase != Phase::Request
                && !v
                    .entries
                    .iter()
                    .any(|e| e.id == id && e.events.iter().any(|x| x.phase == Phase::Request))
            {
                return Ok(false);
            }
            if !safe(&detail) {
                return Ok(false);
            }
            let changed = v.observe(
                id,
                Event {
                    at: now(),
                    phase,
                    detail: detail.chars().take(240).collect(),
                    steps,
                },
            );
            if changed {
                if !v.manual && phase != Phase::Request {
                    if let Some(e) = v.entries.iter_mut().find(|e| e.id == id) {
                        e.evidence.merge(evidence);
                    }
                }
                saved = Some(id)
            }
            Ok(changed)
        })?;
        Ok(saved)
    }
}
pub(crate) fn preview() -> Result<Value> {
    let path = std::path::PathBuf::from(std::env::var_os("USERPROFILE").context("用户目录不可用")?)
        .join(".codex/memories_v2/memory_summary.md");
    ensure!(fs::metadata(&path)?.len() < 2_000_000, "摘要过大");
    let lines: Vec<_> = fs::read_to_string(path)?
        .lines()
        .map(|s| s.trim().trim_start_matches("- ").trim())
        .filter(|s| safe(s) && !s.starts_with('#') && !s.contains("rollout_summaries/"))
        .take(100)
        .map(String::from)
        .collect();
    Ok(json!({"say":"candidates","lines":lines}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restart_switch_and_forget() -> Result<()> {
        let dir = std::env::temp_dir().join(format!(
            "sona-vault-{:x}",
            u64::from_le_bytes(crate::wincrypt::random())
        ));
        let db = Memory::at(&dir, 0);
        assert!(
            db.checkpoint(None, Phase::Request, "无当前任务", 0)?
                .is_none()
        );
        assert!(!dir.exists());
        db.panel("codex", 0, "偏好蓝色")?;
        assert!(db.panel("note", 0, "偏好蓝色").is_err());
        db.panel("edit", 1, "偏好橙色")?;
        db.panel("task", 0, "复查实验报告")?;
        for n in 0..8 {
            assert_eq!(
                db.checkpoint(None, Phase::Request, &format!("步骤{n}"), 0)?,
                Some(2)
            );
        }
        let bytes = fs::read(dir.join(FILE))?;
        assert!(!String::from_utf8_lossy(&bytes).contains("偏好橙色"));
        let db = Memory::at(&dir, 0);
        let c = db.background();
        assert!(
            c.contains("偏好橙色")
                && !c.contains("偏好蓝色")
                && c.contains("步骤7")
                && !c.contains("步骤1")
        );
        db.panel("progress", 2, "下一步核对标题")?;
        assert!(db.background().contains("下一步核对标题"));
        db.panel("task", 0, "另一任务")?;
        assert!(db.panel("progress", 2, "写错任务").is_err());
        assert_eq!(db.checkpoint(Some(2), Phase::Ended, "迟到回复", 1)?, None);
        assert!(!db.background().contains("步骤7"));
        db.panel("select", 2, "")?;
        db.panel("reset", 2, "")?;
        assert!(!db.background().contains("步骤7"));
        db.panel("delete", 2, "")?;
        assert!(!db.background().contains("实验报告"));
        db.panel("erase", 0, "")?;
        assert!(db.background().is_empty());
        fs::write(dir.join(FILE), b"damaged")?;
        assert!(db.panel("task", 0, "不能覆盖").is_err());
        assert_eq!(fs::read(dir.join(FILE))?, b"damaged");
        fs::remove_file(dir.join(FILE))?;
        fs::remove_dir(dir)?;
        Ok(())
    }
    #[test]
    fn reject_private_or_unbounded_entries() {
        for s in [
            "密码示例",
            "Bearer abc",
            "验证码",
            "a\nb",
            "api_key=example",
            "",
        ] {
            assert!(!safe(s));
        }
        assert!(!safe(&"长".repeat(501)));
        assert!(safe("继续第 3 章复习"));
    }
}
