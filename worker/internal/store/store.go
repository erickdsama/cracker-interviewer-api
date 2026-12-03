// Package store holds the small amount of shared plumbing the jobs need: the DB pool and the
// local file storage (mirror of the API's LocalStorage; R2 comes in phase 5).
package store

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"

	"github.com/jackc/pgx/v5"
)

var uuidRe = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

type Files struct{ Root string }

// DeleteUser removes every file of a user (users/{id}/...).
func (f Files) DeleteUser(userID string) error {
	if !uuidRe.MatchString(userID) {
		return fmt.Errorf("bad user id %q", userID)
	}
	return os.RemoveAll(filepath.Join(f.Root, "users", userID))
}

// StateEvent mirrors the API's session_state.transition() log entry.
func StateEvent(ctx context.Context, tx pgx.Tx, sessionID string, tMs int64, from, to, reason string) error {
	payload, _ := json.Marshal(map[string]any{"from": from, "to": to, "reason": reason})
	_, err := tx.Exec(ctx,
		`INSERT INTO session_events (session_id, type, t_ms, payload) VALUES ($1, 'state', $2, $3)`,
		sessionID, tMs, payload)
	return err
}

func Usage(ctx context.Context, tx pgx.Tx, userID, sessionID, provider, kind string, qty float64) error {
	if qty <= 0 {
		return nil
	}
	_, err := tx.Exec(ctx,
		`INSERT INTO usage_records (user_id, session_id, provider, kind, quantity) VALUES ($1, $2, $3, $4, $5)`,
		userID, sessionID, provider, kind, qty)
	return err
}
