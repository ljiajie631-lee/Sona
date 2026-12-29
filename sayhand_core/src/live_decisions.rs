//! Match Live decisions to the words they covered, without waiting for earlier decisions.
use std::collections::VecDeque;

const KEPT: usize = 128;

#[derive(Default)]
pub(super) struct Order {
    transcripts: VecDeque<Transcript>,
    sequence: u64,
    applied: u64,
    identified: bool,
}

struct Transcript {
    event: String,
    sequence: u64,
    task: u64,
    end: Option<usize>,
}

impl Order {
    pub(super) fn contains(&self, event: &str) -> bool {
        self.transcripts.iter().any(|t| t.event == event)
    }

    pub(super) fn heard(&mut self, event: Option<String>, task: u64, end: Option<usize>) {
        let Some(event) = event.filter(|s| !s.is_empty()) else { return };
        self.identified = true;
        if event.len() > 256 { return }
        self.sequence += 1;
        self.transcripts.push_back(Transcript { event, sequence: self.sequence, task, end });
        if self.transcripts.len() > KEPT { self.transcripts.pop_front(); }
    }

    /// Missing IDs keep the old behavior only for a session that has never supplied transcript IDs.
    pub(super) fn covered(&self, source: Option<&str>, task: u64, current: usize) -> Option<usize> {
        match source {
            Some(id) => self.transcripts.iter()
                .find(|t| t.event == id && t.task == task && t.sequence > self.applied)
                .and_then(|t| t.end).filter(|end| *end <= current),
            None => (!self.identified).then_some(current),
        }
    }

    /// Keep discarded IDs as tombstones: neither a late decision nor a replay may rebind them.
    pub(super) fn forgot(&mut self, task: u64, end: usize) {
        for t in self.transcripts.iter_mut().filter(|t| t.task == task) {
            if t.end.is_some_and(|at| at > end) { t.end = None; }
        }
    }

    pub(super) fn applied(&mut self, source: Option<&str>) {
        if let Some(t) = source.and_then(|id| self.transcripts.iter().find(|t| t.event == id)) {
            self.applied = self.applied.max(t.sequence);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_newer_answer_supersedes_old_and_duplicate_answers() {
        let mut order = Order::default();
        order.heard(Some("a".into()), 1, Some(12));
        order.heard(Some("b".into()), 1, Some(30));
        assert_eq!(order.covered(Some("b"), 1, 30), Some(30));
        order.applied(Some("b"));
        assert_eq!(order.covered(Some("a"), 1, 30), None);
        assert_eq!(order.covered(Some("b"), 1, 30), None);
    }

    #[test]
    fn merged_decisions_skip_missing_older_ones_and_only_cover_their_source() {
        let mut order = Order::default();
        for (id, end) in [("a", 12), ("b", 30), ("c", 50)] { order.heard(Some(id.into()), 1, Some(end)); }
        assert_eq!(order.covered(Some("a"), 1, 50), Some(12));
        order.applied(Some("a"));
        assert_eq!(order.covered(Some("c"), 1, 50), Some(50));
        order.applied(Some("c"));
        assert_eq!(order.covered(Some("b"), 1, 50), None);
    }

    #[test]
    fn unknown_missing_and_previous_task_sources_cannot_judge_current_words() {
        let mut order = Order::default();
        assert_eq!(order.covered(None, 1, 10), Some(10));
        order.heard(Some("a".into()), 1, Some(12));
        assert_eq!(order.covered(None, 1, 12), None);
        assert_eq!(order.covered(Some("unknown"), 1, 12), None);
        assert_eq!(order.covered(Some("a"), 2, 12), None);
        assert_eq!(Order::default().covered(Some("a"), 1, 12), None, "a new session forgets old IDs");
    }

    #[test]
    fn transcript_history_is_bounded_and_expired_sources_are_not_rebound() {
        let mut order = Order::default();
        for i in 0..KEPT + 20 { order.heard(Some(i.to_string()), 1, Some(i + 1)); }
        assert_eq!(order.transcripts.len(), KEPT);
        assert_eq!(order.covered(Some("0"), 1, 200), None);
        assert!(order.covered(Some(&(KEPT + 19).to_string()), 1, 200).is_some());
    }
}
