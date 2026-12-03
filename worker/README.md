# Worker (Go + River)

Long-running jobs, queued by the API in the same transaction as the change that needs them
(River on Postgres, so there is no extra broker).

| Job | Queued by | Does |
| --- | --- | --- |
| `evaluate_session` | `POST /sessions/{id}/finish`, `/evaluation/retry` | Sends the audio to the audio service, merges the candidate's words with the interviewer's turns, and asks Claude for the rubric evaluation (structured JSON). Every strength or improvement is checked against a real candidate turn. Under 60 s of speech it saves an "insufficient" result without calling the LLM. After the 4th failed attempt the session goes to `failed` and the user can retry. |
| `purge_user_files` | `DELETE /me` | Deletes `users/{id}/` from storage. |
| `sweep_stale_sessions` | every 20 s | Pauses sessions with no heartbeat for 60 s. The clock stops at the last heartbeat. A session that never connected goes back to `ready` and releases its reserved minutes. |

## Run

```sh
go run ./cmd/worker migrate   # River tables; run before the API enqueues
go run ./cmd/worker
```

| Env | Default |
| --- | --- |
| `DATABASE_URL` | `postgres://cracker:cracker@localhost:5432/cracker` (the API's `postgresql+psycopg://` form also works) |
| `AUDIO_URL` | `http://localhost:8090` |
| `STORAGE_DIR` | `./data` (same folder as the API) |
| `LLM_PROVIDER` | `fake` (deterministic evaluation, no key); `anthropic` for Claude |
| `ANTHROPIC_API_KEY` | required with `LLM_PROVIDER=anthropic` |
| `EVAL_MODEL` | `claude-sonnet-5-5` |
| `HEARTBEAT_TIMEOUT_SECONDS` | `60` |

With Claude, server-side refusal fallbacks are on (`fallbacks: "default"`), so a classifier refusal is
answered by the fallback model in the same call instead of failing the evaluation.
Token usage is written to `usage_records` on every attempt, including failed ones.
