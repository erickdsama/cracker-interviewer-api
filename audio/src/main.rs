//! Audio service: turns the candidate's recorded microphone chunks into a timestamped transcript
//! and delivery metrics (pace, filler words, long pauses) plus a waveform for the replay player.
//!
//! Stateless. Called by the Go worker over internal HTTP; reads files from the shared storage dir.

mod decode;
mod metrics;
mod transcribe;

use std::{net::SocketAddr, path::PathBuf, sync::Arc};

use axum::{
    extract::State,
    http::StatusCode,
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use serde::{Deserialize, Serialize};

use crate::transcribe::Transcriber;

#[derive(Clone)]
struct AppState {
    storage_dir: PathBuf,
    transcriber: Arc<dyn Transcriber>,
}

#[derive(Deserialize)]
pub struct AnalyzeRequest {
    /// "es" or "en"
    pub language: String,
    /// One entry per recording segment (each reconnection starts a new one).
    pub segments: Vec<SegmentIn>,
}

#[derive(Deserialize)]
pub struct SegmentIn {
    /// Active interview time (ms) when this segment started.
    pub start_ms: u64,
    /// Storage keys of the chunks, in order. Concatenated they form one media file.
    pub files: Vec<String>,
}

#[derive(Serialize)]
pub struct AnalyzeResponse {
    pub duration_ms: u64,
    pub words: Vec<metrics::Word>,
    pub segments: Vec<metrics::TextSegment>,
    pub metrics: metrics::Delivery,
    /// Peak level per 100 ms of timeline, 0-255.
    pub waveform: Vec<u8>,
    pub transcriber: String,
}

struct ApiError(StatusCode, String, String);

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (self.0, Json(serde_json::json!({"code": self.1, "message": self.2}))).into_response()
    }
}

async fn health(State(st): State<AppState>) -> Json<serde_json::Value> {
    Json(serde_json::json!({"ok": true, "transcriber": st.transcriber.name()}))
}

async fn analyze(
    State(st): State<AppState>,
    Json(req): Json<AnalyzeRequest>,
) -> Result<Json<AnalyzeResponse>, ApiError> {
    if req.language != "es" && req.language != "en" {
        return Err(ApiError(StatusCode::UNPROCESSABLE_ENTITY, "bad_language".into(), req.language));
    }
    let st2 = st.clone();
    // CPU-heavy: decode + transcription run off the async runtime.
    let res = tokio::task::spawn_blocking(move || run_analysis(&st2, req))
        .await
        .map_err(|e| ApiError(StatusCode::INTERNAL_SERVER_ERROR, "panic".into(), e.to_string()))?;
    res.map(Json)
}

fn run_analysis(st: &AppState, req: AnalyzeRequest) -> Result<AnalyzeResponse, ApiError> {
    let mut words = Vec::new();
    let mut segments = Vec::new();
    let mut timeline: Vec<(u64, Vec<f32>)> = Vec::new();
    for seg in &req.segments {
        let mut media = Vec::new();
        for key in &seg.files {
            let path = safe_join(&st.storage_dir, key)
                .ok_or_else(|| ApiError(StatusCode::BAD_REQUEST, "bad_key".into(), key.clone()))?;
            let bytes = std::fs::read(&path)
                .map_err(|e| ApiError(StatusCode::NOT_FOUND, "missing_file".into(), format!("{key}: {e}")))?;
            media.extend_from_slice(&bytes);
        }
        if media.is_empty() {
            continue;
        }
        let samples = decode::to_pcm16k(&media)
            .map_err(|e| ApiError(StatusCode::UNPROCESSABLE_ENTITY, "decode_failed".into(), e.to_string()))?;
        let (w, s) = st
            .transcriber
            .transcribe(&samples, &req.language)
            .map_err(|e| ApiError(StatusCode::SERVICE_UNAVAILABLE, "transcribe_failed".into(), e.to_string()))?;
        words.extend(w.into_iter().map(|x| x.offset(seg.start_ms)));
        segments.extend(s.into_iter().map(|x| x.offset(seg.start_ms)));
        timeline.push((seg.start_ms, samples));
    }
    let duration_ms = timeline
        .iter()
        .map(|(start, s)| start + (s.len() as u64 * 1000 / decode::SAMPLE_RATE as u64))
        .max()
        .unwrap_or(0);
    let delivery = metrics::delivery(&words, &req.language);
    let waveform = metrics::waveform(&timeline, duration_ms);
    Ok(AnalyzeResponse {
        duration_ms,
        words,
        segments,
        metrics: delivery,
        waveform,
        transcriber: st.transcriber.name().to_string(),
    })
}

/// Joins a storage key under the root, refusing anything that escapes it.
fn safe_join(root: &PathBuf, key: &str) -> Option<PathBuf> {
    if key.is_empty() || key.starts_with('/') || key.split('/').any(|p| p == ".." || p.is_empty()) {
        return None;
    }
    Some(root.join(key))
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt().with_env_filter(
        tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "info".into()),
    ).init();
    let storage_dir = PathBuf::from(std::env::var("STORAGE_DIR").unwrap_or_else(|_| "./data".into()));
    let transcriber = transcribe::from_env()?;
    tracing::info!(transcriber = transcriber.name(), "audio service starting");
    let state = AppState { storage_dir, transcriber };
    let app = Router::new()
        .route("/health", get(health))
        .route("/v1/analyze", post(analyze))
        .with_state(state);
    let addr: SocketAddr = std::env::var("BIND").unwrap_or_else(|_| "0.0.0.0:8090".into()).parse()?;
    let listener = tokio::net::TcpListener::bind(addr).await?;
    axum::serve(listener, app).await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn safe_join_rejects_escapes() {
        let root = PathBuf::from("/data");
        assert!(safe_join(&root, "users/a/x.webm").is_some());
        assert!(safe_join(&root, "../etc/passwd").is_none());
        assert!(safe_join(&root, "/etc/passwd").is_none());
        assert!(safe_join(&root, "users//x").is_none());
    }
}
