package sandbox

import (
	"context"
	"encoding/json"
	"os"
	"testing"
)

// Every exercise in the bank: its reference solution passes its own tests through the harness,
// and its test values turn into valid literals for every language.
func TestExerciseBank(t *testing.T) {
	need(t, "python3")
	data, err := os.ReadFile("../../../api/app/exercises/coding.json")
	if err != nil {
		t.Skip("exercise bank not found:", err)
	}
	var bank []struct {
		Slug      string    `json:"slug"`
		Signature Signature `json:"signature"`
		Compare   string    `json:"compare"`
		Tests     []struct {
			Args     []json.RawMessage `json:"args"`
			Expected json.RawMessage   `json:"expected"`
		} `json:"tests"`
		Reference map[string]string `json:"reference"`
	}
	if err := json.Unmarshal(data, &bank); err != nil {
		t.Fatal(err)
	}
	for _, ex := range bank {
		t.Run(ex.Slug, func(t *testing.T) {
			cases := make([]Case, len(ex.Tests))
			for i, c := range ex.Tests {
				cases[i] = Case{Args: c.Args, Expected: c.Expected}
			}
			for _, lang := range Languages {
				if _, err := Program(lang, "", ex.Signature, cases); err != nil {
					t.Fatalf("%s: %v", lang, err)
				}
			}
			res, err := Run(context.Background(), localExec{t}, Request{Language: "python", Code: ex.Reference["python"], Signature: ex.Signature, Tests: cases, Compare: ex.Compare})
			if err != nil {
				t.Fatal(err)
			}
			if res.Status != "passed" {
				t.Fatalf("%+v", res)
			}
		})
	}
}
