package jobs

import (
	"testing"

	"github.com/erickdsama/cracker-interviewer-api/worker/internal/audio"
)

func TestMergeTurnsSplitsOnInterviewerAndGaps(t *testing.T) {
	interviewer := []Turn{{Speaker: "interviewer", TMs: 0, Text: "Tell me about you"}, {Speaker: "interviewer", TMs: 5000, Text: "Why?"}}
	words := []audio.Word{
		{Text: "I", StartMs: 2000, EndMs: 2100},
		{Text: "build", StartMs: 2100, EndMs: 2500},
		{Text: "APIs", StartMs: 2500, EndMs: 3000},
		{Text: "Because", StartMs: 6000, EndMs: 6400}, // after interviewer turn at 5000
		{Text: "later", StartMs: 9000, EndMs: 9300},   // gap > 1.5 s
	}
	got := mergeTurns(interviewer, words)
	want := []string{"interviewer:Tell me about you", "candidate:I build APIs", "interviewer:Why?", "candidate:Because", "candidate:later"}
	if len(got) != len(want) {
		t.Fatalf("got %d turns: %+v", len(got), got)
	}
	for i, w := range want {
		if g := got[i].Speaker + ":" + got[i].Text; g != w {
			t.Errorf("turn %d = %q, want %q", i, g, w)
		}
	}
}

func TestSanitize(t *testing.T) {
	turns := []Turn{{Speaker: "candidate", TMs: 2000, EndMs: 3000}, {Speaker: "candidate", TMs: 6000, EndMs: 9000}}
	c := Content{
		Verdict: "hire",
		Dimensions: []Dimension{
			{Key: "clarity", Score: 12}, {Key: "made_up", Score: 3}, {Key: "results", Score: 6}, {Key: "clarity", Score: 1},
		},
		Strengths:    []Point{{TMs: 7500}, {TMs: 60000}},
		Improvements: []Point{{TMs: 1500}},
	}
	overall, err := sanitize(&c, []string{"clarity", "results"}, turns)
	if err != nil {
		t.Fatal(err)
	}
	if overall != 8 {
		t.Errorf("overall = %v, want 8 (10 and 6)", overall)
	}
	if len(c.Strengths) != 1 || c.Strengths[0].TMs != 6000 {
		t.Errorf("strengths = %+v", c.Strengths)
	}
	if len(c.Improvements) != 1 || c.Improvements[0].TMs != 2000 {
		t.Errorf("improvements = %+v", c.Improvements)
	}
	c.Verdict = "maybe"
	if _, err := sanitize(&c, []string{"clarity"}, turns); err == nil {
		t.Error("expected invalid verdict error")
	}
}
