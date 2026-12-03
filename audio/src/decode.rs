//! Decoding with ffmpeg: browsers record WebM/Opus (Chrome, Firefox) or MP4/AAC (Safari).
//! ffmpeg handles all of them; we ask for 16 kHz mono f32, which is what Whisper wants.

use std::io::Write;
use std::process::{Command, Stdio};

pub const SAMPLE_RATE: u32 = 16_000;

pub fn to_pcm16k(media: &[u8]) -> anyhow::Result<Vec<f32>> {
    let mut child = Command::new("ffmpeg")
        .args(["-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar"])
        .arg(SAMPLE_RATE.to_string())
        .arg("pipe:1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let mut stdin = child.stdin.take().expect("stdin");
    let input = media.to_vec();
    // Write on a thread so a large stdout can't deadlock against a full stdin pipe.
    let writer = std::thread::spawn(move || {
        let _ = stdin.write_all(&input);
    });
    let out = child.wait_with_output()?;
    let _ = writer.join();
    if !out.status.success() {
        anyhow::bail!("ffmpeg: {}", String::from_utf8_lossy(&out.stderr).trim());
    }
    Ok(out
        .stdout
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect())
}
