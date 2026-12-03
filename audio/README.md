# Audio service (Rust)

Turns the candidate's recorded mic chunks into a timestamped transcript plus delivery metrics
(words per minute, filler words, long pauses) and a waveform for the replay player.
Stateless; called by the Go worker over internal HTTP, reads files from the shared storage dir.

## Run

```sh
./scripts/download-model.sh          # once: models/ggml-small.bin (~470 MB)
cargo run --release                  # listens on 0.0.0.0:8090
```

Without a model it falls back to a **fake transcriber** (finds speech by energy, placeholder text)
so the rest of the pipeline works. Force a mode with `AUDIO_TRANSCRIBER=whisper|fake`.

| Env | Default |
| --- | --- |
| `BIND` | `0.0.0.0:8090` |
| `STORAGE_DIR` | `./data` |
| `WHISPER_MODEL` | `./models/ggml-small.bin` |
| `AUDIO_TRANSCRIBER` | auto |

Needs `ffmpeg` on PATH; building needs `cmake` and `clang` (whisper.cpp).

## API

`POST /v1/analyze`

```json
{"language": "es", "segments": [{"start_ms": 0, "files": ["users/<id>/sessions/<id>/audio/000-00000.webm"]}]}
```

Each segment's chunk files are concatenated in order (MediaRecorder timeslices form one stream).
`start_ms` is the active interview time when that segment started; all returned times are on that timeline.

Response: `duration_ms`, `words[] {text,start_ms,end_ms,prob}`, `segments[] {text,start_ms,end_ms}`,
`metrics {speaking_ms, words, wpm, long_pauses[], fillers{}, filler_total, filler_per_min}`,
`waveform` (one 0-255 peak per 100 ms), `transcriber`.

Long pauses are gaps of 2-12 s between the candidate's words; longer gaps are assumed to be the interviewer talking.
