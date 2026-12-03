package jobs

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/riverqueue/river"

	"github.com/erickdsama/cracker-interviewer-api/worker/internal/store"
)

// PurgeWorker deletes a user's files after the account row is gone (DELETE /me).
type PurgeWorker struct {
	river.WorkerDefaults[PurgeUserFilesArgs]
	Files store.Files
}

func (w *PurgeWorker) Work(ctx context.Context, job *river.Job[PurgeUserFilesArgs]) error {
	return w.Files.DeleteUser(job.Args.UserID)
}

// SweepWorker pauses sessions whose client stopped sending heartbeats (tab closed, phone
// locked, network gone). The clock stops at the last heartbeat, so dead time is never charged.
type SweepWorker struct {
	river.WorkerDefaults[SweepSessionsArgs]
	Pool             *pgxpool.Pool
	HeartbeatTimeout time.Duration
}

func (w *SweepWorker) Work(ctx context.Context, _ *river.Job[SweepSessionsArgs]) error {
	_, err := SweepStale(ctx, w.Pool, w.HeartbeatTimeout)
	return err
}

// SweepStale returns how many sessions it changed.
func SweepStale(ctx context.Context, pool *pgxpool.Pool, timeout time.Duration) (int, error) {
	n := 0
	err := pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `
			SELECT id::text, status, elapsed_ms,
			       CASE WHEN status = 'live' AND live_since IS NOT NULL
			            THEN greatest(0, (extract(epoch FROM coalesce(last_heartbeat_at, live_since) - live_since) * 1000)::bigint)
			            ELSE 0 END
			FROM interview_sessions
			WHERE status IN ('live', 'connecting')
			  AND coalesce(last_heartbeat_at, live_since, created_at) < now() - make_interval(secs => $1)
			FOR UPDATE SKIP LOCKED`, timeout.Seconds())
		if err != nil {
			return err
		}
		type stale struct {
			id, status    string
			elapsed, live int64
		}
		var list []stale
		for rows.Next() {
			var s stale
			if err := rows.Scan(&s.id, &s.status, &s.elapsed, &s.live); err != nil {
				return err
			}
			list = append(list, s)
		}
		if err := rows.Err(); err != nil {
			return err
		}
		for _, s := range list {
			elapsed := s.elapsed + s.live
			to := "paused"
			if s.status == "connecting" && elapsed == 0 {
				to = "ready" // never connected: give the reserved minutes back
			}
			if _, err := tx.Exec(ctx, `
				UPDATE interview_sessions
				SET status = $2::varchar, elapsed_ms = $3, live_since = NULL, active_client_id = NULL,
				    pause_reason = CASE WHEN $2::varchar = 'paused' THEN 'heartbeat_lost' ELSE pause_reason END,
				    reserved_minutes = CASE WHEN $2::varchar = 'ready' THEN 0 ELSE reserved_minutes END
				WHERE id = $1`, s.id, to, elapsed); err != nil {
				return err
			}
			if err := store.StateEvent(ctx, tx, s.id, elapsed, s.status, to, "heartbeat_lost"); err != nil {
				return err
			}
			n++
		}
		return nil
	})
	return n, err
}
