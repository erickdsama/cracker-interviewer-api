//! Delivery metrics computed from word timestamps: pace, filler words, long pauses, waveform.

use std::collections::BTreeMap;

use serde::Serialize;

/// Gaps between words in this range count as a long pause. Longer gaps are usually the
/// interviewer talking (we only record the candidate's mic), so they are not counted.
pub const PAUSE_MIN_MS: u64 = 2_000;
pub const PAUSE_MAX_MS: u64 = 12_000;
/// A gap longer than this splits "speaking time" (the candidate stopped answering).
const TURN_GAP_MS: u64 = 3_000;

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct Word {
    pub text: String,
    pub start_ms: u64,
    pub end_ms: u64,
    pub prob: f32,
}

impl Word {
    pub fn offset(mut self, ms: u64) -> Self {
        self.start_ms += ms;
        self.end_ms += ms;
        self
    }
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct TextSegment {
    pub text: String,
    pub start_ms: u64,
    pub end_ms: u64,
}

impl TextSegment {
    pub fn offset(mut self, ms: u64) -> Self {
        self.start_ms += ms;
        self.end_ms += ms;
        self
    }
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct Pause {
    pub start_ms: u64,
    pub duration_ms: u64,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct Delivery {
    /// Time the candidate was actually answering (word runs without gaps > 3 s).
    pub speaking_ms: u64,
    pub words: usize,
    pub wpm: f32,
    pub long_pauses: Vec<Pause>,
    pub fillers: BTreeMap<String, usize>,
    pub filler_total: usize,
    pub filler_per_min: f32,
}

fn single_fillers(lang: &str) -> &'static [&'static str] {
    match lang {
        "es" => &["eh", "em", "este", "ehh", "mmm", "mm", "pues", "osea", "bueno"],
        _ => &["um", "uh", "umm", "uhh", "er", "erm", "hmm", "mm", "like", "basically", "actually"],
    }
}

fn double_fillers(lang: &str) -> &'static [(&'static str, &'static str)] {
    match lang {
        "es" => &[("o", "sea"), ("es", "decir"), ("a", "ver")],
        _ => &[("you", "know"), ("i", "mean"), ("kind", "of"), ("sort", "of")],
    }
}

fn normalize(w: &str) -> String {
    w.trim()
        .trim_matches(|c: char| !c.is_alphanumeric())
        .to_lowercase()
}

pub fn delivery(words: &[Word], lang: &str) -> Delivery {
    let mut speaking_ms = 0u64;
    let mut long_pauses = Vec::new();
    let mut run_start: Option<u64> = None;
    let mut prev_end = 0u64;
    for w in words {
        match run_start {
            None => run_start = Some(w.start_ms),
            Some(rs) => {
                let gap = w.start_ms.saturating_sub(prev_end);
                if (PAUSE_MIN_MS..=PAUSE_MAX_MS).contains(&gap) {
                    long_pauses.push(Pause { start_ms: prev_end, duration_ms: gap });
                }
                if gap > TURN_GAP_MS {
                    speaking_ms += prev_end.saturating_sub(rs);
                    run_start = Some(w.start_ms);
                }
            }
        }
        prev_end = prev_end.max(w.end_ms);
    }
    if let Some(rs) = run_start {
        speaking_ms += prev_end.saturating_sub(rs);
    }

    let norm: Vec<String> = words.iter().map(|w| normalize(&w.text)).collect();
    let mut fillers: BTreeMap<String, usize> = BTreeMap::new();
    let singles = single_fillers(lang);
    let doubles = double_fillers(lang);
    let mut i = 0;
    while i < norm.len() {
        if i + 1 < norm.len() {
            if let Some((a, b)) = doubles.iter().find(|(a, b)| norm[i] == *a && norm[i + 1] == *b) {
                *fillers.entry(format!("{a} {b}")).or_default() += 1;
                i += 2;
                continue;
            }
        }
        if singles.contains(&norm[i].as_str()) {
            *fillers.entry(norm[i].clone()).or_default() += 1;
        }
        i += 1;
    }
    let filler_total = fillers.values().sum();
    let counted = norm.iter().filter(|w| !w.is_empty()).count();
    let minutes = speaking_ms as f32 / 60_000.0;
    let per_min = |n: usize| if minutes > 0.0 { (n as f32 / minutes * 10.0).round() / 10.0 } else { 0.0 };
    Delivery {
        speaking_ms,
        words: counted,
        wpm: per_min(counted),
        long_pauses,
        fillers,
        filler_total,
        filler_per_min: per_min(filler_total),
    }
}

/// One peak per 100 ms bucket over the whole timeline (0-255). Gaps between segments stay 0.
pub fn waveform(timeline: &[(u64, Vec<f32>)], duration_ms: u64) -> Vec<u8> {
    const BUCKET_MS: u64 = 100;
    let n = duration_ms.div_ceil(BUCKET_MS) as usize;
    let mut peaks = vec![0f32; n];
    let per_bucket = (crate::decode::SAMPLE_RATE as u64 * BUCKET_MS / 1000) as usize;
    for (start_ms, samples) in timeline {
        let first = (*start_ms / BUCKET_MS) as usize;
        for (k, chunk) in samples.chunks(per_bucket).enumerate() {
            let idx = first + k;
            if idx >= n {
                break;
            }
            let peak = chunk.iter().fold(0f32, |m, s| m.max(s.abs()));
            peaks[idx] = peaks[idx].max(peak);
        }
    }
    peaks.into_iter().map(|p| (p.clamp(0.0, 1.0) * 255.0).round() as u8).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(text: &str, start: u64, end: u64) -> Word {
        Word { text: text.into(), start_ms: start, end_ms: end, prob: 0.9 }
    }

    #[test]
    fn counts_fillers_pauses_and_pace() {
        let words = vec![
            w("Um,", 0, 300),
            w("I", 400, 500),
            w("built", 500, 900),
            w("you", 1000, 1200),
            w("know", 1200, 1500),
            // 2.5 s pause: counted, still the same answer
            w("the", 4000, 4200),
            w("API.", 4200, 6000),
            // 20 s gap: interviewer speaking, not a pause
            w("Uh", 26000, 26300),
            w("yes", 26300, 27000),
        ];
        let d = delivery(&words, "en");
        assert_eq!(d.long_pauses, vec![Pause { start_ms: 1500, duration_ms: 2500 }]);
        assert_eq!(d.speaking_ms, 6000 + 1000);
        assert_eq!(d.fillers.get("um"), Some(&1));
        assert_eq!(d.fillers.get("uh"), Some(&1));
        assert_eq!(d.fillers.get("you know"), Some(&1));
        assert_eq!(d.filler_total, 3);
        assert_eq!(d.words, 9);
        assert!((d.wpm - 77.1).abs() < 0.2, "wpm {}", d.wpm);
    }

    #[test]
    fn spanish_fillers() {
        let words = vec![w("Eh,", 0, 200), w("o", 300, 400), w("sea,", 400, 600), w("este", 700, 900)];
        let d = delivery(&words, "es");
        assert_eq!(d.fillers.get("o sea"), Some(&1));
        assert_eq!(d.fillers.get("eh"), Some(&1));
        assert_eq!(d.fillers.get("este"), Some(&1));
    }

    #[test]
    fn empty_input() {
        let d = delivery(&[], "en");
        assert_eq!(d.speaking_ms, 0);
        assert_eq!(d.wpm, 0.0);
        assert!(waveform(&[], 0).is_empty());
    }

    #[test]
    fn waveform_places_segments_on_timeline() {
        let sr = crate::decode::SAMPLE_RATE as usize;
        let seg = vec![0.5f32; sr / 10]; // 100 ms at half level
        let wf = waveform(&[(0, seg.clone()), (300, seg)], 400);
        assert_eq!(wf, vec![128, 0, 0, 128]);
    }
}
