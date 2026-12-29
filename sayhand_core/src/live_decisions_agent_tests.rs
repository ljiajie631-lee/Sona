//! Source coverage must survive discarded text without rebinding to the next words.
use super::*;

fn retained_prefix_and_discarded_tail(name: &str) -> (Rig, String, usize) {
    let mut r = rig(name);
    r.a.cfg.model.quick = false;
    live_heard(&mut r, "prefix", "保留的请求");
    let prefix = r.a.task.heard.clone();
    r.a.task.meant = prefix.len();
    live_heard(&mut r, "discarded", "，旧词");
    let discarded_end = r.a.task.heard.len();
    r.a.forget_talk();
    assert_eq!(r.a.task.heard, prefix);
    (r, prefix, discarded_end)
}

#[tokio::test]
async fn live_decisions_discarded_tail_cannot_judge_equal_or_longer_replacement_words() {
    for (name, words) in [("live-source-forgot-equal", "，新词"), ("live-source-forgot-longer", "，新的后续请求")] {
        let (mut r, prefix, discarded_end) = retained_prefix_and_discarded_tail(name);
        live_heard(&mut r, "new", words);
        let current = r.a.task.heard.clone();
        assert_eq!(current, prefix + words);
        if name.ends_with("equal") {
            assert_eq!(current.len(), discarded_end, "exercise the equal-byte-length case");
        } else {
            assert!(current.len() > discarded_end, "exercise a new tail beyond the discarded source");
        }
        let (counter, judged) = (r.a.counter, r.a.task.judged);
        live_decided(&mut r, "discarded", 0.99, 0.98);
        assert_eq!((r.a.counter, r.a.task.judged), (counter, judged));
        assert_eq!(r.a.task.addressed, 0.0);
        assert_eq!(r.a.task.heard, current);
        assert!(r.a.flights.is_empty() && r.presses().is_empty());

        live_decided(&mut r, "new", 0.99, 0.98);
        assert_eq!(r.a.task.judged, current.len(), "the valid new source still covers its words");
        assert!(r.asked().is_some(), "discarding an old source must not block new instructions");
    }
}

#[tokio::test]
async fn live_decisions_discarded_ids_remain_tombstones_for_transcript_replays() {
    let (mut r, prefix, _) = retained_prefix_and_discarded_tail("live-source-forgot-replay");
    live_heard(&mut r, "discarded", "，旧词");
    assert_eq!(r.a.task.heard, prefix, "a discarded event must not append itself again");
    live_decided(&mut r, "discarded", 0.99, 0.98);
    assert_eq!(r.a.task.judged, 0);
    assert!(r.a.flights.is_empty() && r.presses().is_empty());
}

#[tokio::test]
async fn live_decisions_identified_empty_transcripts_disable_unsourced_legacy_decisions() {
    let mut r = rig("live-source-empty-transcript");
    r.a.cfg.model.quick = false;
    r.a.on_heard("等待明确的新指令", 0);
    let heard = r.a.task.heard.clone();
    live_heard(&mut r, "empty-transcript", "");
    assert_eq!(r.a.task.heard, heard);

    live_decided(&mut r, "empty-transcript", 0.99, 0.98);
    r.a.on_listen(ListenEv::Decision { source: None, addressed: 0.99, actionable: 0.98, think: true });
    assert_eq!(r.a.task.addressed, 0.0);
    assert_eq!(r.a.task.judged, 0);
    assert!(r.a.flights.is_empty() && r.presses().is_empty());
}

#[tokio::test]
async fn live_decisions_identified_ignored_transcripts_cannot_authorize_or_replay_after_deafness() {
    let mut r = rig("live-source-deaf-transcript");
    r.a.cfg.model.quick = false;
    r.a.on_heard("等待明确的新指令", 0);
    let heard = r.a.task.heard.clone();
    r.a.deaf_until = Instant::now() + Duration::from_secs(1);
    live_heard(&mut r, "ignored-transcript", "打开记事本");
    assert_eq!(r.a.task.heard, heard, "speech during deaf_until is ignored");

    r.a.deaf_until = Instant::now() - Duration::from_secs(1);
    live_heard(&mut r, "ignored-transcript", "打开记事本");
    assert_eq!(r.a.task.heard, heard, "the same ignored event stays discarded after deaf_until");
    live_decided(&mut r, "ignored-transcript", 0.99, 0.98);
    r.a.on_listen(ListenEv::Decision { source: None, addressed: 0.99, actionable: 0.98, think: true });
    assert_eq!(r.a.task.addressed, 0.0);
    assert_eq!(r.a.task.judged, 0);
    assert!(r.a.flights.is_empty() && r.presses().is_empty());
}
