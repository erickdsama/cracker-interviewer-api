package sandbox

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"time"
)

// Handler is the internal HTTP API the Python API calls to run a candidate's code.
// Not exposed to browsers: the API checks ownership, limits and records the run.
func Handler(ex Executor, log *slog.Logger, maxConcurrent int) http.Handler {
	sem := make(chan struct{}, maxConcurrent)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"ok":true}`))
	})
	mux.HandleFunc("POST /v1/run", func(w http.ResponseWriter, r *http.Request) {
		var req Request
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 512<<10)).Decode(&req); err != nil {
			writeErr(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		select {
		case sem <- struct{}{}:
			defer func() { <-sem }()
		case <-time.After(10 * time.Second):
			writeErr(w, http.StatusServiceUnavailable, "sandbox_busy", "Too many runs at once, try again")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 40*time.Second)
		defer cancel()
		res, err := Run(ctx, ex, req)
		if errors.Is(err, ErrUnavailable) {
			log.Error("sandbox unavailable", "err", err)
			writeErr(w, http.StatusServiceUnavailable, "sandbox_unavailable", "The code sandbox is not available")
			return
		}
		if err != nil {
			writeErr(w, http.StatusUnprocessableEntity, "bad_program", err.Error())
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(res)
	})
	return mux
}

func writeErr(w http.ResponseWriter, status int, code, msg string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]string{"code": code, "message": msg})
}
