// Worker for long-running jobs (River on Postgres): session evaluation, file purge, and the
// sweeper that pauses sessions whose client disappeared.
//
//	worker migrate   apply River's tables (run before the API enqueues anything)
//	worker runner    run the code sandbox gateway (internal HTTP, in front of Piston)
//	worker           run the job processor
package main

import (
	"context"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverpgxv5"
	"github.com/riverqueue/river/rivermigrate"

	"github.com/erickdsama/cracker-interviewer-api/worker/internal/audio"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/jobs"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/llm"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/sandbox"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/store"
)

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func main() {
	log := slog.New(slog.NewTextHandler(os.Stdout, nil))
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if len(os.Args) > 1 && os.Args[1] == "runner" {
		addr := env("RUNNER_BIND", ":8092")
		srv := &http.Server{Addr: addr, Handler: sandbox.Handler(sandbox.NewPiston(env("PISTON_URL", "http://localhost:2000")), log, 4)}
		go func() { <-ctx.Done(); _ = srv.Shutdown(context.Background()) }()
		log.Info("runner listening", "addr", addr)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Error("runner", "err", err)
			os.Exit(1)
		}
		return
	}

	// Same DATABASE_URL as the API; strip SQLAlchemy's driver suffix if present.
	dsn := strings.Replace(env("DATABASE_URL", "postgres://cracker:cracker@localhost:5432/cracker"), "postgresql+psycopg://", "postgres://", 1)
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		log.Error("db", "err", err)
		os.Exit(1)
	}
	defer pool.Close()

	if err := migrate(ctx, pool, log); err != nil {
		log.Error("river migrate", "err", err)
		os.Exit(1)
	}
	if len(os.Args) > 1 && os.Args[1] == "migrate" {
		return
	}

	var model llm.Client = llm.Fake{}
	if env("LLM_PROVIDER", "fake") == "anthropic" {
		model = llm.NewClaude(os.Getenv("ANTHROPIC_API_KEY"), env("EVAL_MODEL", "claude-sonnet-5-5"))
	}
	hbSecs, _ := strconv.Atoi(env("HEARTBEAT_TIMEOUT_SECONDS", "60"))

	workers := river.NewWorkers()
	river.AddWorker(workers, &jobs.EvaluateWorker{Pool: pool, Audio: audio.New(env("AUDIO_URL", "http://localhost:8090")), LLM: model})
	river.AddWorker(workers, &jobs.PurgeWorker{Files: store.Files{Root: env("STORAGE_DIR", "./data")}})
	river.AddWorker(workers, &jobs.SweepWorker{Pool: pool, HeartbeatTimeout: time.Duration(hbSecs) * time.Second})

	client, err := river.NewClient(riverpgxv5.New(pool), &river.Config{
		Queues: map[string]river.QueueConfig{river.QueueDefault: {MaxWorkers: 4}},
		PeriodicJobs: []*river.PeriodicJob{
			river.NewPeriodicJob(river.PeriodicInterval(20*time.Second),
				func() (river.JobArgs, *river.InsertOpts) {
					return jobs.SweepSessionsArgs{}, &river.InsertOpts{MaxAttempts: 1}
				},
				&river.PeriodicJobOpts{RunOnStart: true}),
		},
		Workers: workers,
		Logger:  log,
	})
	if err != nil {
		log.Error("river client", "err", err)
		os.Exit(1)
	}
	log.Info("worker starting", "llm", model.Name())
	if err := client.Start(ctx); err != nil {
		log.Error("river start", "err", err)
		os.Exit(1)
	}
	<-ctx.Done()
	shutdown, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	_ = client.Stop(shutdown)
}

func migrate(ctx context.Context, pool *pgxpool.Pool, log *slog.Logger) error {
	m, err := rivermigrate.New(riverpgxv5.New(pool), nil)
	if err != nil {
		return err
	}
	res, err := m.Migrate(ctx, rivermigrate.DirectionUp, nil)
	if err != nil {
		return err
	}
	for _, v := range res.Versions {
		log.Info("river migration applied", "version", v.Version)
	}
	return nil
}
