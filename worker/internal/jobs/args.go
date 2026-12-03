package jobs

// Job kinds and JSON args must match api/app/queue.py.

type EvaluateSessionArgs struct {
	SessionID string `json:"session_id"`
}

func (EvaluateSessionArgs) Kind() string { return "evaluate_session" }

type PurgeUserFilesArgs struct {
	UserID string `json:"user_id"`
}

func (PurgeUserFilesArgs) Kind() string { return "purge_user_files" }

type SweepSessionsArgs struct{}

func (SweepSessionsArgs) Kind() string { return "sweep_stale_sessions" }
