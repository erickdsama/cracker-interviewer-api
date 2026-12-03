package jobs

import (
	"strings"
	"testing"
)

func TestWriteWorkspace(t *testing.T) {
	title, stmt, lang, code, board := "Pair", "Find two numbers", "go", "func pairWithSum() {}", "LB -> API"
	runs := 3
	s := &sessionCtx{ExerciseTitle: &title, ExerciseStatement: &stmt, CodeLanguage: &lang, Code: &code, BoardText: &board, Runs: &runs,
		LastRun: []byte(`{"status":"failed","passed":2,"total":3,"tests":[{"passed":true},{"passed":true},{"passed":false,"hidden":true}]}`)}
	var b strings.Builder
	writeWorkspace(&b, s)
	out := b.String()
	for _, want := range []string{`<exercise title="Pair">`, `<final_code language="go">`, `passed="2" total="3" hidden_failed="1" runs_in_session="3"`, "<whiteboard>"} {
		if !strings.Contains(out, want) {
			t.Fatalf("missing %q in %s", want, out)
		}
	}
	b.Reset()
	writeWorkspace(&b, &sessionCtx{Code: &code})
	if !strings.Contains(b.String(), "never ran the tests") {
		t.Fatal(b.String())
	}
}
