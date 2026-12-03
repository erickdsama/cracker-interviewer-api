package sandbox

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"sort"
	"strings"
	"time"
)

// Executor runs files and returns raw output. Piston in production; tests can plug in a local one.
type Executor interface {
	Execute(ctx context.Context, lang string, files []File) (*Exec, error)
}

type Exec struct {
	CompileOutput string
	CompileFailed bool
	Stdout        string
	Stderr        string
	ExitCode      int
	Signal        string // e.g. SIGKILL on timeout / memory
	TimedOut      bool
}

type Request struct {
	Language  string    `json:"language"`
	Code      string    `json:"code"`
	Signature Signature `json:"signature"`
	Tests     []Case    `json:"tests"`
	Compare   string    `json:"compare"` // exact | unordered
}

type TestResult struct {
	Index  int             `json:"index"`
	Passed bool            `json:"passed"`
	Got    json.RawMessage `json:"got,omitempty"`
	Error  string          `json:"error,omitempty"`
}

type Result struct {
	Status     string       `json:"status"` // passed | failed | compile_error | runtime_error | timeout
	Passed     int          `json:"passed"`
	Total      int          `json:"total"`
	Tests      []TestResult `json:"tests"`
	Stdout     string       `json:"stdout"`
	Stderr     string       `json:"stderr"`
	DurationMs int64        `json:"duration_ms"`
}

const maxOutput = 8_000

func clip(s string) string {
	if len(s) > maxOutput {
		return s[:maxOutput] + "\n…"
	}
	return s
}

func Run(ctx context.Context, ex Executor, req Request) (*Result, error) {
	if len(req.Code) > 100_000 {
		return nil, errors.New("code too large")
	}
	files, err := Program(req.Language, req.Code, req.Signature, req.Tests)
	if err != nil {
		return nil, err
	}
	start := time.Now()
	out, err := ex.Execute(ctx, req.Language, files)
	if err != nil {
		return nil, err
	}
	res := &Result{Total: len(req.Tests), Tests: []TestResult{}, DurationMs: time.Since(start).Milliseconds()}
	if out.CompileFailed {
		res.Status, res.Stderr = "compile_error", clip(out.CompileOutput)
		return res, nil
	}
	stdout, payload, found := strings.Cut(out.Stdout, "\n"+Sentinel)
	if !found {
		stdout, payload, found = strings.Cut(out.Stdout, Sentinel)
	}
	res.Stdout, res.Stderr = clip(stdout), clip(out.Stderr)
	if !found {
		res.Status = "runtime_error"
		if out.TimedOut || out.Signal == "SIGKILL" {
			res.Status = "timeout"
		}
		return res, nil
	}
	var raw []struct {
		I     int             `json:"i"`
		Got   json.RawMessage `json:"got"`
		Error string          `json:"error"`
	}
	if err := json.Unmarshal([]byte(strings.TrimSpace(payload)), &raw); err != nil {
		res.Status = "runtime_error"
		res.Stderr = clip(res.Stderr + "\ncould not read results: " + err.Error())
		return res, nil
	}
	for _, r := range raw {
		if r.I < 0 || r.I >= len(req.Tests) {
			continue
		}
		tr := TestResult{Index: r.I, Got: r.Got, Error: r.Error}
		if r.Error == "" {
			tr.Passed = Equal(req.Tests[r.I].Expected, r.Got, req.Signature.Returns, req.Compare)
		}
		if tr.Passed {
			res.Passed++
		}
		res.Tests = append(res.Tests, tr)
	}
	res.Status = "failed"
	if res.Passed == res.Total {
		res.Status = "passed"
	}
	return res, nil
}

// Equal compares JSON values: numbers with a tolerance for doubles, null equal to [],
// and with compare=unordered the top-level list order is ignored.
func Equal(expected, got json.RawMessage, returns, compare string) bool {
	var e, g any
	if json.Unmarshal(expected, &e) != nil || json.Unmarshal(got, &g) != nil {
		return false
	}
	if compare == "unordered" {
		e, g = sortTop(e), sortTop(g)
	}
	return deepEqual(e, g, strings.HasPrefix(returns, "double"))
}

func sortTop(v any) any {
	list, ok := v.([]any)
	if !ok {
		return v
	}
	keys := make([]string, len(list))
	idx := make([]int, len(list))
	for i, x := range list {
		b, _ := json.Marshal(normalize(x))
		keys[i], idx[i] = string(b), i
	}
	sort.SliceStable(idx, func(a, b int) bool { return keys[idx[a]] < keys[idx[b]] })
	out := make([]any, len(list))
	for i, j := range idx {
		out[i] = list[j]
	}
	return out
}

func normalize(v any) any {
	if v == nil {
		return []any{}
	}
	return v
}

func deepEqual(a, b any, approx bool) bool {
	if a == nil {
		a = []any{}
	}
	if b == nil {
		b = []any{}
	}
	switch x := a.(type) {
	case float64:
		y, ok := b.(float64)
		if !ok {
			return false
		}
		if approx {
			return math.Abs(x-y) <= 1e-6*math.Max(1, math.Abs(x))
		}
		return x == y
	case []any:
		y, ok := b.([]any)
		if !ok || len(x) != len(y) {
			return false
		}
		for i := range x {
			if !deepEqual(x[i], y[i], approx) {
				return false
			}
		}
		return true
	default:
		return a == b
	}
}

// Piston (github.com/engineer-man/piston) executes code in isolated, resource-limited jobs.
type Piston struct {
	URL  string
	HTTP *http.Client
}

func NewPiston(url string) *Piston {
	return &Piston{URL: strings.TrimRight(url, "/"), HTTP: &http.Client{Timeout: 30 * time.Second}}
}

func (p *Piston) Execute(ctx context.Context, lang string, files []File) (*Exec, error) {
	body, _ := json.Marshal(map[string]any{
		"language":             lang,
		"version":              "*",
		"files":                files,
		"compile_timeout":      10_000,
		"run_timeout":          4_000,
		"compile_memory_limit": -1,
		"run_memory_limit":     256 * 1024 * 1024,
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, p.URL+"/api/v2/execute", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := p.HTTP.Do(req)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	defer resp.Body.Close()
	data, _ := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("%w: piston %d: %s", ErrUnavailable, resp.StatusCode, string(data))
	}
	var r struct {
		Compile *struct {
			Output string  `json:"output"`
			Code   *int    `json:"code"`
			Signal *string `json:"signal"`
		} `json:"compile"`
		Run struct {
			Stdout string  `json:"stdout"`
			Stderr string  `json:"stderr"`
			Code   *int    `json:"code"`
			Signal *string `json:"signal"`
		} `json:"run"`
	}
	if err := json.Unmarshal(data, &r); err != nil {
		return nil, fmt.Errorf("piston response: %w", err)
	}
	ex := &Exec{Stdout: r.Run.Stdout, Stderr: r.Run.Stderr}
	if r.Compile != nil && r.Compile.Code != nil && *r.Compile.Code != 0 {
		ex.CompileFailed, ex.CompileOutput = true, r.Compile.Output
	}
	if r.Run.Code != nil {
		ex.ExitCode = *r.Run.Code
	}
	if r.Run.Signal != nil {
		ex.Signal = *r.Run.Signal
		ex.TimedOut = ex.Signal == "SIGKILL"
	}
	return ex, nil
}

var ErrUnavailable = errors.New("sandbox unavailable")
