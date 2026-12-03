# Cracker interviewer: backend

| Folder | What | Stack |
| --- | --- | --- |
| [`api/`](api) | HTTP API: auth, processes, CV parsing, rounds, voice sessions, quotas, prompts | Python 3.12, FastAPI, SQLAlchemy 2, Alembic |
| [`worker/`](worker) | Long jobs: session evaluation, file purge, stale-session sweeper | Go, River on Postgres |
| [`audio/`](audio) | Transcript with word timestamps, pace, filler words, pauses, waveform | Rust, axum, whisper.cpp |

The web app is in [`cracker-interviewer`](https://github.com/erickdsama/cracker-interviewer).

## Run

```sh
cp .env.example .env
./audio/scripts/download-model.sh     # optional: real Whisper transcription (~470 MB)
docker compose up --build             # Postgres :5432, API :8000
```

Without keys it runs in development mode (scripted interviewer, simulated transcript if no Whisper model,
canned evaluation). See each folder's README for its settings.

## Tests

```sh
cd api && uv run pytest               # needs a Postgres database named cracker_test
cd worker && go test ./...
cd audio && cargo test
```
