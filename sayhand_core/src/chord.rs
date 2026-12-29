//! Modifiers that are held together to talk, and nothing else with them: "ctrl+alt". The first one has already gone to the program in front
//! when the second one goes down. From then on that program is told that the first one was let go, and hears of neither of them, so what the
//! executor types meanwhile stays what it is. Whoever goes on to a whole shortcut, such as Ctrl+Alt+A, gets that one: everything is handed
//! back to the program in front.
use crate::input_hook::{GuardEv, REPEATS};
use crate::keys::{RIGHT_ALT, modifier};
use std::time::Instant;

/// A key that means nothing to anybody. An Alt, a Win or a Shift that goes up with nothing in between opens a menu, the start menu, or
/// changes the input method.
pub const NOTHING: u16 = 0xE8;

/// What becomes of one key event.
#[derive(Debug, Default, PartialEq)]
pub struct Step {
    pub evs: Vec<GuardEv>,
    /// Other programs do not hear of it.
    pub hide: bool,
    /// What they are told instead: a key, and whether it goes down.
    pub tell: Vec<(u16, bool)>,
}

pub struct Chord {
    want: u8,
    /// The modifiers that are really down: those the others know of, and those only we know of.
    seen: Vec<u16>,
    own: Vec<u16>,
    talking: bool,
    /// Something else was pressed along with them, so it is a shortcut until all of them are up.
    spoilt: bool,
    /// The right Alt is AltGr, and Windows adds a Ctrl to it.
    altgr: bool,
    last: Option<Instant>,
}

fn bits(keys: &[u16]) -> u8 {
    keys.iter().fold(0, |m, &k| m | modifier(k))
}

impl Chord {
    pub fn new(want: u8) -> Self {
        Self { want, seen: vec![], own: vec![], talking: false, spoilt: false, altgr: false, last: None }
    }

    /// The modifiers the others know of, with those they have just been told of.
    pub fn known(&self) -> u8 {
        bits(&self.seen)
    }

    /// While they are down one of them repeats many times a second. After a longer silence they are up, and nobody saw that: after
    /// Ctrl+Alt+Del, for one.
    fn gone(&mut self, now: Instant) -> Vec<GuardEv> {
        if self.own.is_empty() || self.last.is_some_and(|t| now - t < REPEATS) {
            return vec![];
        }
        self.own.clear();
        self.spoilt = false;
        std::mem::take(&mut self.talking).then_some(GuardEv::Talk(false)).into_iter().collect()
    }

    /// A button of the mouse belongs to what is held along with it.
    pub fn clicked(&mut self, now: Instant) -> Vec<GuardEv> {
        self.spoilt |= !self.seen.is_empty();
        self.gone(now)
    }

    /// The user has pressed a modifier or let go of it. `held`: those Windows says are down.
    pub fn modifier(&mut self, vk: u16, scan: u32, down: bool, held: u8, now: Instant) -> Step {
        if vk == 0xA2 && scan == 0x21D {
            self.altgr = down;
            return Step::default();
        }
        if vk == RIGHT_ALT && self.altgr {
            return Step::default();
        }
        // one whose release nobody saw, on the lock screen for one
        self.seen.retain(|&k| k == vk || held & modifier(k) != 0);
        if !down {
            return self.up(vk);
        }
        let mut evs = self.gone(now);
        if self.own.contains(&vk) {
            self.last = Some(now);
            return Step { evs, hide: true, tell: vec![] };
        }
        if self.seen.contains(&vk) {
            return Step { evs, ..Step::default() };
        }
        if !self.talking && !self.spoilt && bits(&self.seen) | bits(&self.own) | modifier(vk) == self.want {
            let mut tell = vec![];
            if self.seen.iter().any(|&k| modifier(k) != 1) {
                tell.extend([(NOTHING, true), (NOTHING, false)]);
            }
            tell.extend(self.seen.iter().rev().map(|&k| (k, false)));
            self.own.append(&mut self.seen);
            self.own.push(vk);
            (self.talking, self.last) = (true, Some(now));
            evs.push(GuardEv::Talk(true));
            return Step { evs, hide: true, tell };
        }
        if self.own.is_empty() {
            self.seen.push(vk);
            return Step { evs, ..Step::default() };
        }
        let s = self.hand_back(vk);
        self.seen.push(vk);
        s
    }

    fn up(&mut self, vk: u16) -> Step {
        let ours = self.own.contains(&vk);
        self.own.retain(|&k| k != vk);
        self.seen.retain(|&k| k != vk);
        if self.own.is_empty() && self.seen.is_empty() {
            self.spoilt = false;
        }
        let ends = ours && std::mem::take(&mut self.talking);
        Step { evs: ends.then_some(GuardEv::Talk(false)).into_iter().collect(), hide: ours, tell: vec![] }
    }

    /// The user has pressed any other key.
    pub fn other(&mut self, vk: u16, now: Instant) -> Step {
        let evs = self.clicked(now);
        if self.own.is_empty() { Step { evs, ..Step::default() } } else { self.hand_back(vk) }
    }

    /// It was the beginning of a shortcut that ends with this key: the others get all of it, in the order in which it was pressed.
    fn hand_back(&mut self, vk: u16) -> Step {
        let evs = std::mem::take(&mut self.talking).then_some(GuardEv::NoTalk).into_iter().collect();
        self.seen.append(&mut self.own);
        self.spoilt = true;
        let tell = self.seen.iter().chain([&vk]).map(|&k| (k, true)).collect();
        Step { evs, hide: true, tell }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    const CTRL: u16 = 0xA2;
    const ALT: u16 = 0xA4;
    const SHIFT: u16 = 0xA0;
    const WIN: u16 = 0x5B;
    const A: u16 = 0x41;

    /// A keyboard, and what the program in front knows of it.
    struct Desk {
        c: Chord,
        t: Instant,
        down: Vec<u16>,
        /// Everything that program has heard.
        heard: Vec<(u16, bool)>,
        evs: Vec<GuardEv>,
    }

    impl Desk {
        fn new(want: u8) -> Self {
            Self { c: Chord::new(want), t: Instant::now(), down: vec![], heard: vec![], evs: vec![] }
        }
        fn key(&mut self, vk: u16, down: bool) -> &mut Self {
            self.t += Duration::from_millis(40);
            let s = match () {
                _ if modifier(vk) != 0 => self.c.modifier(vk, 0, down, bits(&self.down), self.t),
                _ if down => self.c.other(vk, self.t),
                _ => Step::default(),
            };
            self.evs.extend(s.evs);
            for (k, d) in s.tell.into_iter().chain((!s.hide).then_some((vk, down))) {
                self.down.retain(|&h| h != k);
                self.down.extend(d.then_some(k));
                self.heard.push((k, d));
            }
            self
        }
        fn evs(&mut self) -> Vec<GuardEv> {
            std::mem::take(&mut self.evs)
        }
        fn heard(&mut self) -> Vec<(u16, bool)> {
            std::mem::take(&mut self.heard)
        }
    }

    #[test]
    fn while_both_are_down_nobody_else_knows_of_them() {
        for (a, b, want) in [(CTRL, ALT, 3), (ALT, CTRL, 3), (WIN, CTRL, 9), (SHIFT, ALT, 6), (ALT, SHIFT, 6)] {
            let mut d = Desk::new(want);
            d.key(a, true).key(a, true);
            assert!(d.evs().is_empty() && d.down == [a], "it may be the beginning of anything");
            d.key(b, true);
            assert_eq!((d.evs(), d.down.len()), (vec![GuardEv::Talk(true)], 0));
            let heard = d.heard();
            assert_eq!(heard.contains(&(NOTHING, true)), a != CTRL, "no menu, no start menu, no other input method");
            assert_eq!(heard.last(), Some(&(a, false)));
            for _ in 0..100 {
                d.key(b, true);
            }
            d.key(a, false);
            assert_eq!(d.evs(), [GuardEv::Talk(false)], "either of them ends it");
            d.key(b, false);
            assert!(d.evs().is_empty() && d.heard().is_empty() && d.c.own.is_empty(), "nobody hears of a release without a press");
            // and once more, without having let go of the first one
            d.key(a, true).key(b, true).key(b, false).key(b, true).key(b, false).key(a, false);
            assert_eq!(d.evs(), [GuardEv::Talk(true), GuardEv::Talk(false), GuardEv::Talk(true), GuardEv::Talk(false)]);
            assert!(d.down.is_empty() && d.c.seen.is_empty());
        }
    }

    #[test]
    fn a_shortcut_that_begins_like_it_still_works() {
        let mut d = Desk::new(3);
        d.key(CTRL, true).key(ALT, true).heard();
        d.key(A, true);
        assert_eq!(d.evs(), [GuardEv::Talk(true), GuardEv::NoTalk]);
        assert_eq!(d.heard(), [(CTRL, true), (ALT, true), (A, true)]);
        d.key(A, true).key(A, false).key(ALT, false);
        assert_eq!(d.heard(), [(A, true), (A, false), (ALT, false)], "from there on it is theirs");
        d.key(ALT, true);
        assert!(d.evs().is_empty(), "not before all of them were up");
        d.key(ALT, false).key(CTRL, false).key(CTRL, true).key(ALT, true);
        assert_eq!(d.evs(), [GuardEv::Talk(true)]);
        // one more modifier: the hotkey that starts a session, for one
        d.heard();
        d.key(SHIFT, true);
        assert_eq!((d.evs(), d.heard()), (vec![GuardEv::NoTalk], vec![(CTRL, true), (ALT, true), (SHIFT, true)]));
        assert_eq!(d.c.known(), 7);
    }

    #[test]
    fn what_is_no_such_combination_is_left_alone() {
        let mut d = Desk::new(3);
        // Ctrl+C, and only then Alt
        d.key(CTRL, true).key(A, true).key(A, false).key(ALT, true).key(ALT, false).key(CTRL, false);
        // the other order of a longer shortcut, and one of them alone
        d.key(CTRL, true).key(SHIFT, true).key(ALT, true).key(ALT, false).key(SHIFT, false).key(CTRL, false).key(ALT, true).key(ALT, false);
        // Ctrl and a click
        let t = d.key(CTRL, true).t;
        d.c.clicked(t);
        d.key(ALT, true).key(ALT, false).key(CTRL, false);
        assert!(d.evs().is_empty() && d.heard().iter().all(|k| k.0 != NOTHING) && d.down.is_empty());
        // AltGr is one key
        assert_eq!(d.c.modifier(CTRL, 0x21D, true, 0, d.t), Step::default());
        assert_eq!(d.c.modifier(RIGHT_ALT, 0, true, 1, d.t), Step::default());
        assert_eq!(d.c.modifier(CTRL, 0x21D, false, 3, d.t), Step::default());
        assert_eq!(d.c.modifier(RIGHT_ALT, 0, false, 2, d.t), Step::default());
        assert_eq!(d.c.modifier(ALT, 0, true, 0, d.t), Step::default());
    }

    #[test]
    fn a_release_that_nobody_saw_does_no_harm() {
        let mut d = Desk::new(3);
        d.key(CTRL, true).key(ALT, true).evs();
        d.t += Duration::from_secs(9);
        d.key(CTRL, true).key(ALT, true);
        assert_eq!(d.evs(), [GuardEv::Talk(false), GuardEv::Talk(true)], "both were pressed again");
        d.key(CTRL, false).key(ALT, false).evs();
        // the others know that Ctrl is up
        d.key(CTRL, true).down.clear();
        d.key(ALT, true);
        assert!(d.evs().is_empty());
    }
}
