//! Speech-to-text with word timestamps.
//!
//! `whisper` runs whisper.cpp locally (free, needs a ggml model file).
//! `fake` is for development without a model: it finds speech by energy and emits placeholder
//! words, so timing metrics and the pipeline work but the text is meaningless.

use std::sync::Arc;

use anyhow::{bail, Context, Result};
use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters};

use crate::decode::SAMPLE_RATE;
use crate::metrics::{TextSegment, Word};

pub trait Transcriber: Send + Sync {
    fn name(&self) -> &str;
    fn transcribe(&self, samples: &[f32], lang: &str) -> Result<(Vec<Word>, Vec<TextSegment>)>;
}

/// AUDIO_TRANSCRIBER=whisper|fake (default: whisper if WHISPER_MODEL exists, else fake).
pub fn from_env() -> Result<Arc<dyn Transcriber>> {
    let model = std::env::var("WHISPER_MODEL").unwrap_or_else(|_| "./models/ggml-small.bin".into());
    let kind = std::env::var("AUDIO_TRANSCRIBER").unwrap_or_default();
    match kind.as_str() {
        "fake" => Ok(Arc::new(FakeTranscriber)),
        "whisper" => Ok(Arc::new(WhisperTranscriber::load(&model)?)),
        "" if std::path::Path::new(&model).exists() => Ok(Arc::new(WhisperTranscriber::load(&model)?)),
        "" => {
            tracing::warn!(model, "Whisper model not found: using the fake transcriber (text is placeholder)");
            Ok(Arc::new(FakeTranscriber))
        }
        other => bail!("unknown AUDIO_TRANSCRIBER {other:?}"),
    }
}

pub struct WhisperTranscriber {
    ctx: WhisperContext,
    threads: i32,
}

impl WhisperTranscriber {
    pub fn load(path: &str) -> Result<Self> {
        let ctx = WhisperContext::new_with_params(path, WhisperContextParameters::default())
            .with_context(|| format!("loading Whisper model {path}"))?;
        let threads = std::thread::available_parallelism().map(|n| n.get() as i32).unwrap_or(4).min(8);
        Ok(Self { ctx, threads })
    }
}

/// Whisper tends to drop disfluencies; a prompt that contains them makes it keep them,
/// which we need for filler-word metrics.
fn initial_prompt(lang: &str) -> &'static str {
    match lang {
        "es" => "Eh, bueno, este... o sea, mmm, pues sí, la verdad es que, eh, lo hicimos así.",
        _ => "Um, so, uh... I mean, like, you know, we, um, basically built it like that.",
    }
}

impl Transcriber for WhisperTranscriber {
    fn name(&self) -> &str {
        "whisper"
    }

    fn transcribe(&self, samples: &[f32], lang: &str) -> Result<(Vec<Word>, Vec<TextSegment>)> {
        let mut state = self.ctx.create_state().context("whisper state")?;
        let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
        params.set_n_threads(self.threads);
        params.set_language(Some(lang));
        params.set_token_timestamps(true);
        params.set_initial_prompt(initial_prompt(lang));
        params.set_suppress_blank(true);
        params.set_print_progress(false);
        params.set_print_realtime(false);
        params.set_print_special(false);
        params.set_print_timestamps(false);
        state.full(params, samples).context("whisper full")?;

        let eot = self.ctx.token_eot();
        let mut words: Vec<Word> = Vec::new();
        let mut segments = Vec::new();
        for seg in state.as_iter() {
            let text = seg.to_str_lossy().map(|s| s.trim().to_string()).unwrap_or_default();
            // Whisper timestamps are in centiseconds.
            let (s0, s1) = (seg.start_timestamp().max(0) as u64 * 10, seg.end_timestamp().max(0) as u64 * 10);
            if !text.is_empty() {
                segments.push(TextSegment { text, start_ms: s0, end_ms: s1 });
            }
            let mut current: Option<(Word, f32, u32)> = None;
            for i in 0..seg.n_tokens() {
                let Some(tok) = seg.get_token(i) else { continue };
                if tok.token_id() >= eot {
                    continue; // special / timestamp tokens
                }
                let piece = tok.to_str_lossy().map(|c| c.into_owned()).unwrap_or_default();
                if piece.is_empty() {
                    continue;
                }
                let d = tok.token_data();
                let (t0, t1) = (d.t0.max(0) as u64 * 10, d.t1.max(0) as u64 * 10);
                let starts_word = piece.starts_with(' ') || current.is_none();
                if starts_word {
                    if let Some((w, p, n)) = current.take() {
                        words.push(Word { prob: p / n as f32, ..w });
                    }
                    current = Some((
                        Word { text: piece.trim_start().to_string(), start_ms: t0, end_ms: t1, prob: 0.0 },
                        d.p,
                        1,
                    ));
                } else if let Some((w, p, n)) = current.as_mut() {
                    w.text.push_str(&piece);
                    w.end_ms = w.end_ms.max(t1);
                    *p += d.p;
                    *n += 1;
                }
            }
            if let Some((w, p, n)) = current.take() {
                words.push(Word { prob: p / n as f32, ..w });
            }
        }
        words.retain(|w| !w.text.trim().is_empty());
        Ok((words, segments))
    }
}

pub struct FakeTranscriber;

impl Transcriber for FakeTranscriber {
    fn name(&self) -> &str {
        "fake"
    }

    fn transcribe(&self, samples: &[f32], _lang: &str) -> Result<(Vec<Word>, Vec<TextSegment>)> {
        // 50 ms frames; a frame is "voiced" if its RMS is above a fixed threshold.
        // Every 300 ms of voiced audio becomes one placeholder word.
        const FRAME_MS: u64 = 50;
        const WORD_MS: u64 = 300;
        let frame = (SAMPLE_RATE as u64 * FRAME_MS / 1000) as usize;
        let mut words = Vec::new();
        let mut run: Option<u64> = None;
        let emit = |start: u64, end: u64, words: &mut Vec<Word>| {
            let mut t = start;
            while t < end {
                let e = (t + WORD_MS).min(end);
                words.push(Word { text: "palabra".into(), start_ms: t, end_ms: e, prob: 0.0 });
                t = e;
            }
        };
        let n = samples.len().div_ceil(frame);
        for (i, chunk) in samples.chunks(frame).enumerate() {
            let rms = (chunk.iter().map(|s| s * s).sum::<f32>() / chunk.len() as f32).sqrt();
            let t = i as u64 * FRAME_MS;
            let voiced = rms > 0.02;
            match (voiced, run) {
                (true, None) => run = Some(t),
                (false, Some(s)) => {
                    emit(s, t, &mut words);
                    run = None;
                }
                _ => {}
            }
        }
        if let Some(s) = run {
            emit(s, n as u64 * FRAME_MS, &mut words);
        }
        let segments = if words.is_empty() {
            vec![]
        } else {
            vec![TextSegment {
                text: format!("[transcripción simulada: {} palabras]", words.len()),
                start_ms: words[0].start_ms,
                end_ms: words.last().unwrap().end_ms,
            }]
        };
        Ok((words, segments))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fake_finds_voiced_regions() {
        let sr = SAMPLE_RATE as usize;
        let mut s = vec![0f32; sr]; // 1 s silence
        s.extend((0..sr).map(|i| 0.3 * ((i as f32) * 0.05).sin())); // 1 s tone
        s.extend(vec![0f32; sr / 2]);
        let (w, seg) = FakeTranscriber.transcribe(&s, "en").unwrap();
        assert_eq!(w.first().unwrap().start_ms, 1000);
        assert_eq!(w.last().unwrap().end_ms, 2000);
        assert_eq!(w.len(), 4);
        assert_eq!(seg.len(), 1);
    }
}
