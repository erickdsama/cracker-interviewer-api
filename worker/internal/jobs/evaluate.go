package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/riverqueue/river"

	"github.com/erickdsama/cracker-interviewer-api/worker/internal/audio"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/llm"
	"github.com/erickdsama/cracker-interviewer-api/worker/internal/store"
)

// Below this much candidate speech there is not enough to evaluate fairly.
const minSpeakingMs = 60_000

// Candidate words separated by more than this start a new turn.
const turnGapMs = 1_500

var languageNames = map[string]string{"es": "Spanish", "en": "English"}

var verdicts = []string{"strong_no_hire", "no_hire", "lean_no_hire", "lean_hire", "hire", "strong_hire"}

type EvaluateWorker struct {
	river.WorkerDefaults[EvaluateSessionArgs]
	Pool  *pgxpool.Pool
	Audio *audio.Client
	LLM   llm.Client
}

type sessionCtx struct {
	ID, UserID, Status, Language string
	DurationMin                  int
	StepType, StepTitle          string
	Instructions                 *string
	Company, Role, Level, JD     *string
	CV                           *string
	// Phase 3 workspace: exercise, final code, last test run, whiteboard as text.
	ExerciseTitle, ExerciseStatement *string
	CodeLanguage, Code, BoardText    *string
	LastRun                          []byte
	Runs                             *int
}

type Turn struct {
	Speaker string `json:"speaker"` // interviewer | candidate
	TMs     int64  `json:"t_ms"`
	EndMs   int64  `json:"end_ms"`
	Text    string `json:"text"`
}

type Transcript struct {
	DurationMs  int64        `json:"duration_ms"`
	Turns       []Turn       `json:"turns"`
	Words       []audio.Word `json:"words"`
	Waveform    []int        `json:"waveform"`
	Transcriber string       `json:"transcriber"`
}

type Dimension struct {
	Key           string `json:"key"`
	Score         int    `json:"score"`
	Justification string `json:"justification"`
}

type Point struct {
	TMs        int64  `json:"t_ms"`
	Quote      string `json:"quote"`
	Note       string `json:"note,omitempty"`
	Issue      string `json:"issue,omitempty"`
	Suggestion string `json:"suggestion,omitempty"`
}

type Content struct {
	Summary           string      `json:"summary"`
	Verdict           string      `json:"verdict"`
	Dimensions        []Dimension `json:"dimensions"`
	Strengths         []Point     `json:"strengths"`
	Improvements      []Point     `json:"improvements"`
	HiringManagerView string      `json:"hiring_manager_view"`
	NextFocus         []string    `json:"next_focus"`
}

func (w *EvaluateWorker) Work(ctx context.Context, job *river.Job[EvaluateSessionArgs]) error {
	err := w.evaluate(ctx, job.Args.SessionID, job.Attempt)
	if err != nil && job.Attempt >= job.MaxAttempts {
		// Last attempt: surface the failure to the user (they can retry; the audio is kept).
		if ferr := w.markFailed(ctx, job.Args.SessionID, err); ferr != nil {
			return errors.Join(err, ferr)
		}
	}
	return err
}

func (w *EvaluateWorker) evaluate(ctx context.Context, sessionID string, attempt int) error {
	s, err := w.loadSession(ctx, sessionID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil // deleted meanwhile
	}
	if err != nil {
		return err
	}
	if s.Status != "evaluating" {
		return nil // stale job (already evaluated, or retried and finished)
	}
	if _, err := w.Pool.Exec(ctx, `UPDATE evaluations SET attempts = $2, updated_at = now() WHERE session_id = $1`, sessionID, attempt); err != nil {
		return err
	}

	segments, err := w.loadSegments(ctx, sessionID)
	if err != nil {
		return err
	}
	res := &audio.Result{Transcriber: "none", Metrics: audio.Delivery{Fillers: map[string]int{}}}
	if len(segments) > 0 {
		if res, err = w.Audio.Analyze(ctx, s.Language, segments); err != nil {
			return err
		}
	}
	interviewer, err := w.loadInterviewerTurns(ctx, sessionID)
	if err != nil {
		return err
	}
	tr := Transcript{
		DurationMs:  res.DurationMs,
		Turns:       mergeTurns(interviewer, res.Words),
		Words:       res.Words,
		Waveform:    res.Waveform,
		Transcriber: res.Transcriber,
	}

	promptID, body, rubric, err := w.loadEvaluatorPrompt(ctx)
	if err != nil {
		return err
	}
	dims := rubric.Content[s.StepType]
	if len(dims) == 0 {
		dims = rubric.Content["custom"]
	}

	if res.Metrics.SpeakingMs < minSpeakingMs {
		return w.save(ctx, s, saveArgs{promptID: promptID, rubricVersion: rubric.Version, tr: tr, delivery: res.Metrics, insufficient: true, transcriptionMs: res.DurationMs, transcriber: res.Transcriber})
	}

	turnTimes, quotes := candidateTurns(tr.Turns)
	cctx := llm.WithHints(ctx, llm.Hints{Dimensions: dims, TurnTimes: turnTimes, Quotes: quotes, Language: s.Language})
	resp, err := w.LLM.Complete(cctx, llm.Request{
		System: strings.ReplaceAll(body, "{language_name}", languageNames[s.Language]),
		User:   buildUserPrompt(s, dims, tr.Turns, res.Metrics),
		Schema: contentSchema(dims),
	})
	if resp != nil {
		// Tokens are spent even when the reply is unusable; record them either way.
		if uerr := w.recordLLMUsage(ctx, s, resp.Usage); uerr != nil {
			return errors.Join(err, uerr)
		}
	}
	if err != nil {
		return err
	}
	var c Content
	if err := json.Unmarshal(resp.JSON, &c); err != nil {
		return fmt.Errorf("evaluation JSON: %w", err)
	}
	overall, err := sanitize(&c, dims, tr.Turns)
	if err != nil {
		return err
	}
	return w.save(ctx, s, saveArgs{promptID: promptID, rubricVersion: rubric.Version, tr: tr, delivery: res.Metrics, content: &c, overall: &overall, transcriptionMs: res.DurationMs, transcriber: res.Transcriber})
}

func (w *EvaluateWorker) loadSession(ctx context.Context, id string) (*sessionCtx, error) {
	var s sessionCtx
	err := w.Pool.QueryRow(ctx, `
		SELECT s.id::text, s.user_id::text, s.status, s.language, s.duration_min,
		       st.type, st.title, st.instructions, p.company, p.role, p.level, p.jd_text,
		       (SELECT cv.text FROM cv_versions cv WHERE cv.process_id = p.id AND cv.is_active
		         ORDER BY cv.created_at DESC LIMIT 1),
		       COALESCE(ex.title->>s.language, ex.title->>'en'), COALESCE(ex.statement->>s.language, ex.statement->>'en'),
		       ws.language, ws.code, ws.board_text, ws.last_run, ws.runs
		FROM interview_sessions s
		JOIN steps st ON st.id = s.step_id
		JOIN processes p ON p.id = s.process_id
		LEFT JOIN exercises ex ON ex.id::text = s.config->>'exercise_id'
		LEFT JOIN session_workspaces ws ON ws.session_id = s.id
		WHERE s.id = $1`, id).Scan(
		&s.ID, &s.UserID, &s.Status, &s.Language, &s.DurationMin,
		&s.StepType, &s.StepTitle, &s.Instructions, &s.Company, &s.Role, &s.Level, &s.JD, &s.CV,
		&s.ExerciseTitle, &s.ExerciseStatement, &s.CodeLanguage, &s.Code, &s.BoardText, &s.LastRun, &s.Runs)
	if err != nil {
		return nil, err
	}
	return &s, nil
}

func (w *EvaluateWorker) loadSegments(ctx context.Context, sessionID string) ([]audio.Segment, error) {
	rows, err := w.Pool.Query(ctx, `
		SELECT segment, segment_start_ms, file_key FROM audio_chunks
		WHERE session_id = $1 ORDER BY segment, seq`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []audio.Segment
	last := -1
	for rows.Next() {
		var seg int
		var start int64
		var key string
		if err := rows.Scan(&seg, &start, &key); err != nil {
			return nil, err
		}
		if seg != last {
			out = append(out, audio.Segment{StartMs: start})
			last = seg
		}
		out[len(out)-1].Files = append(out[len(out)-1].Files, key)
	}
	return out, rows.Err()
}

func (w *EvaluateWorker) loadInterviewerTurns(ctx context.Context, sessionID string) ([]Turn, error) {
	rows, err := w.Pool.Query(ctx, `
		SELECT coalesce(t_ms, 0), coalesce(payload->>'text', '') FROM session_events
		WHERE session_id = $1 AND type = 'interviewer_turn' ORDER BY id`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Turn
	for rows.Next() {
		var t Turn
		if err := rows.Scan(&t.TMs, &t.Text); err != nil {
			return nil, err
		}
		if t.Text = strings.TrimSpace(t.Text); t.Text != "" {
			t.Speaker, t.EndMs = "interviewer", t.TMs
			out = append(out, t)
		}
	}
	return out, rows.Err()
}

type rubricDef struct {
	Version int                 `json:"version"`
	Content map[string][]string `json:"content"`
}

func (w *EvaluateWorker) loadEvaluatorPrompt(ctx context.Context) (string, string, rubricDef, error) {
	var id, body string
	var raw []byte
	var r rubricDef
	err := w.Pool.QueryRow(ctx, `
		SELECT id::text, body, rubric FROM prompt_versions
		WHERE name = 'evaluator' ORDER BY version DESC LIMIT 1`).Scan(&id, &body, &raw)
	if err != nil {
		return "", "", r, fmt.Errorf("evaluator prompt: %w", err)
	}
	if err := json.Unmarshal(raw, &r); err != nil {
		return "", "", r, fmt.Errorf("rubric: %w", err)
	}
	return id, body, r, nil
}

// mergeTurns groups candidate words into turns and interleaves them with interviewer turns.
// A candidate turn also breaks when an interviewer turn starts between two words.
func mergeTurns(interviewer []Turn, words []audio.Word) []Turn {
	breaks := make([]int64, 0, len(interviewer))
	for _, t := range interviewer {
		breaks = append(breaks, t.TMs)
	}
	var cand []Turn
	bi := 0
	for _, wd := range words {
		crossed := false
		for bi < len(breaks) && breaks[bi] <= wd.StartMs {
			bi++
			crossed = true
		}
		n := len(cand)
		if n == 0 || crossed || wd.StartMs-cand[n-1].EndMs > turnGapMs {
			cand = append(cand, Turn{Speaker: "candidate", TMs: wd.StartMs, EndMs: wd.EndMs, Text: strings.TrimSpace(wd.Text)})
			continue
		}
		cand[n-1].Text += " " + strings.TrimSpace(wd.Text)
		cand[n-1].EndMs = wd.EndMs
	}
	all := append(append([]Turn{}, interviewer...), cand...)
	sort.SliceStable(all, func(i, j int) bool { return all[i].TMs < all[j].TMs })
	return all
}

func candidateTurns(turns []Turn) ([]int64, []string) {
	var ts []int64
	var qs []string
	for _, t := range turns {
		if t.Speaker == "candidate" {
			ts = append(ts, t.TMs)
			q := t.Text
			if words := strings.Fields(q); len(words) > 12 {
				q = strings.Join(words[:12], " ")
			}
			qs = append(qs, q)
		}
	}
	return ts, qs
}

func deref(p *string, fallback string) string {
	if p == nil || strings.TrimSpace(*p) == "" {
		return fallback
	}
	return *p
}

func clip(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n])
	}
	return s
}

func buildUserPrompt(s *sessionCtx, dims []string, turns []Turn, d audio.Delivery) string {
	var b strings.Builder
	fmt.Fprintf(&b, "<round type=%q level=%q title=%q planned_minutes=\"%d\"/>\n", s.StepType, deref(s.Level, "mid"), s.StepTitle, s.DurationMin)
	fmt.Fprintf(&b, "<rubric_dimensions>%s</rubric_dimensions>\n", strings.Join(dims, ", "))
	fmt.Fprintf(&b, "<company>%s</company>\n<role>%s</role>\n", deref(s.Company, "Not provided"), deref(s.Role, "Not provided"))
	fmt.Fprintf(&b, "<job_description>\n%s\n</job_description>\n", clip(deref(s.JD, "Not provided."), 8000))
	fmt.Fprintf(&b, "<candidate_cv>\n%s\n</candidate_cv>\n", clip(deref(s.CV, "Not provided."), 8000))
	if s.Instructions != nil && *s.Instructions != "" {
		fmt.Fprintf(&b, "<round_instructions>\n%s\n</round_instructions>\n", clip(*s.Instructions, 2000))
	}
	writeWorkspace(&b, s)
	b.WriteString("<transcript>\n")
	for _, t := range turns {
		fmt.Fprintf(&b, "[t_ms=%d] %s: %s\n", t.TMs, strings.ToUpper(t.Speaker), t.Text)
	}
	b.WriteString("</transcript>\n")
	metrics, _ := json.Marshal(d)
	fmt.Fprintf(&b, "<delivery_metrics>%s</delivery_metrics>\n", metrics)
	b.WriteString("Use only t_ms values that start a CANDIDATE line in the transcript.")
	return b.String()
}

// writeWorkspace adds what the candidate built: the exercise, the final code with its last
// test run, and the whiteboard as text. Hidden test inputs never reach the model or the browser.
func writeWorkspace(b *strings.Builder, s *sessionCtx) {
	if s.ExerciseTitle != nil {
		fmt.Fprintf(b, "<exercise title=%q>\n%s\n</exercise>\n", *s.ExerciseTitle, clip(deref(s.ExerciseStatement, ""), 4000))
	}
	if s.Code != nil && strings.TrimSpace(*s.Code) != "" {
		fmt.Fprintf(b, "<final_code language=%q>\n%s\n</final_code>\n", deref(s.CodeLanguage, ""), clip(*s.Code, 20000))
	}
	if len(s.LastRun) > 0 {
		var run struct {
			Status string `json:"status"`
			Passed int    `json:"passed"`
			Total  int    `json:"total"`
			Stderr string `json:"stderr"`
			Tests  []struct {
				Passed bool   `json:"passed"`
				Hidden bool   `json:"hidden"`
				Error  string `json:"error"`
			} `json:"tests"`
		}
		if json.Unmarshal(s.LastRun, &run) == nil {
			hiddenFailed := 0
			for _, t := range run.Tests {
				if t.Hidden && !t.Passed {
					hiddenFailed++
				}
			}
			runs := 0
			if s.Runs != nil {
				runs = *s.Runs
			}
			fmt.Fprintf(b, "<last_test_run status=%q passed=\"%d\" total=\"%d\" hidden_failed=\"%d\" runs_in_session=\"%d\">%s</last_test_run>\n",
				run.Status, run.Passed, run.Total, hiddenFailed, runs, clip(run.Stderr, 1500))
		}
	} else if s.Code != nil && strings.TrimSpace(*s.Code) != "" {
		b.WriteString("<last_test_run>The candidate never ran the tests.</last_test_run>\n")
	}
	if s.BoardText != nil && strings.TrimSpace(*s.BoardText) != "" {
		fmt.Fprintf(b, "<whiteboard>\n%s\n</whiteboard>\n", clip(*s.BoardText, 8000))
	}
}

func contentSchema(dims []string) map[string]any {
	str := map[string]any{"type": "string"}
	point := func(extra ...string) map[string]any {
		props := map[string]any{"t_ms": map[string]any{"type": "integer"}, "quote": str}
		req := []string{"t_ms", "quote"}
		for _, e := range extra {
			props[e] = str
			req = append(req, e)
		}
		return map[string]any{"type": "object", "properties": props, "required": req, "additionalProperties": false}
	}
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"summary": str,
			"verdict": map[string]any{"type": "string", "enum": verdicts},
			"dimensions": map[string]any{"type": "array", "items": map[string]any{
				"type": "object",
				"properties": map[string]any{
					"key":           map[string]any{"type": "string", "enum": dims},
					"score":         map[string]any{"type": "integer"},
					"justification": str,
				},
				"required":             []string{"key", "score", "justification"},
				"additionalProperties": false,
			}},
			"strengths":           map[string]any{"type": "array", "items": point("note")},
			"improvements":        map[string]any{"type": "array", "items": point("issue", "suggestion")},
			"hiring_manager_view": str,
			"next_focus":          map[string]any{"type": "array", "items": str},
		},
		"required":             []string{"summary", "verdict", "dimensions", "strengths", "improvements", "hiring_manager_view", "next_focus"},
		"additionalProperties": false,
	}
}

// sanitize enforces what the schema cannot: known dimensions with scores 1-10, and every point
// anchored to a real candidate turn (snapped to the turn start; dropped if nothing is close).
func sanitize(c *Content, dims []string, turns []Turn) (float64, error) {
	known := map[string]bool{}
	for _, d := range dims {
		known[d] = true
	}
	seen := map[string]bool{}
	var kept []Dimension
	sum := 0
	for _, d := range c.Dimensions {
		if !known[d.Key] || seen[d.Key] {
			continue
		}
		seen[d.Key] = true
		d.Score = max(1, min(10, d.Score))
		sum += d.Score
		kept = append(kept, d)
	}
	if len(kept) == 0 {
		return 0, fmt.Errorf("evaluation has no valid rubric dimensions")
	}
	c.Dimensions = kept
	valid := false
	for _, v := range verdicts {
		valid = valid || v == c.Verdict
	}
	if !valid {
		return 0, fmt.Errorf("invalid verdict %q", c.Verdict)
	}
	var cand []Turn
	for _, t := range turns {
		if t.Speaker == "candidate" {
			cand = append(cand, t)
		}
	}
	anchor := func(ps []Point) []Point {
		out := ps[:0]
		for _, p := range ps {
			if t, ok := snap(cand, p.TMs); ok {
				p.TMs = t
				out = append(out, p)
			}
		}
		return out
	}
	c.Strengths = anchor(c.Strengths)
	c.Improvements = anchor(c.Improvements)
	return math.Round(float64(sum)/float64(len(kept))*10) / 10, nil
}

func snap(cand []Turn, t int64) (int64, bool) {
	const tolerance = 3_000
	for _, c := range cand {
		if t >= c.TMs-tolerance && t <= c.EndMs+tolerance {
			return c.TMs, true
		}
	}
	return 0, false
}

type saveArgs struct {
	promptID        string
	rubricVersion   int
	tr              Transcript
	delivery        audio.Delivery
	content         *Content
	overall         *float64
	insufficient    bool
	transcriptionMs int64
	transcriber     string
}

func (w *EvaluateWorker) save(ctx context.Context, s *sessionCtx, a saveArgs) error {
	tr, _ := json.Marshal(a.tr)
	dl, _ := json.Marshal(a.delivery)
	var content []byte
	if a.content != nil {
		content, _ = json.Marshal(a.content)
	}
	return pgx.BeginFunc(ctx, w.Pool, func(tx pgx.Tx) error {
		var status string
		var elapsed int64
		if err := tx.QueryRow(ctx, `SELECT status, elapsed_ms FROM interview_sessions WHERE id = $1 FOR UPDATE`, s.ID).Scan(&status, &elapsed); err != nil {
			return err
		}
		if status != "evaluating" {
			return nil
		}
		if _, err := tx.Exec(ctx, `
			UPDATE evaluations SET status = 'done', error = NULL, prompt_version_id = $2, rubric_version = $3,
			       transcript = $4, delivery = $5, content = $6, overall_score = $7, insufficient = $8, updated_at = now()
			WHERE session_id = $1`,
			s.ID, a.promptID, a.rubricVersion, tr, dl, content, a.overall, a.insufficient); err != nil {
			return err
		}
		if a.transcriptionMs > 0 {
			provider := "whisper-local"
			if a.transcriber != "whisper" {
				provider = a.transcriber
			}
			mins := math.Round(float64(a.transcriptionMs)/60_000*1000) / 1000
			if err := store.Usage(ctx, tx, s.UserID, s.ID, provider, "transcription_minutes", mins); err != nil {
				return err
			}
		}
		if _, err := tx.Exec(ctx, `UPDATE interview_sessions SET status = 'evaluated' WHERE id = $1`, s.ID); err != nil {
			return err
		}
		return store.StateEvent(ctx, tx, s.ID, elapsed, "evaluating", "evaluated", "")
	})
}

func (w *EvaluateWorker) recordLLMUsage(ctx context.Context, s *sessionCtx, u llm.Usage) error {
	return pgx.BeginFunc(ctx, w.Pool, func(tx pgx.Tx) error {
		if err := store.Usage(ctx, tx, s.UserID, s.ID, u.Provider, "llm_input_tokens", float64(u.InputTokens)); err != nil {
			return err
		}
		return store.Usage(ctx, tx, s.UserID, s.ID, u.Provider, "llm_output_tokens", float64(u.OutputTokens))
	})
}

func (w *EvaluateWorker) markFailed(ctx context.Context, sessionID string, cause error) error {
	return pgx.BeginFunc(ctx, w.Pool, func(tx pgx.Tx) error {
		var status string
		var elapsed int64
		err := tx.QueryRow(ctx, `SELECT status, elapsed_ms FROM interview_sessions WHERE id = $1 FOR UPDATE`, sessionID).Scan(&status, &elapsed)
		if errors.Is(err, pgx.ErrNoRows) || (err == nil && status != "evaluating") {
			return nil
		}
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `UPDATE evaluations SET status = 'failed', error = $2, updated_at = now() WHERE session_id = $1`,
			sessionID, clip(cause.Error(), 2000)); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `UPDATE interview_sessions SET status = 'failed' WHERE id = $1`, sessionID); err != nil {
			return err
		}
		return store.StateEvent(ctx, tx, sessionID, elapsed, "evaluating", "failed", "evaluation_failed")
	})
}
