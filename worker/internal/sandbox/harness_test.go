package sandbox

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// localExec runs generated programs with the toolchains installed on the dev machine.
// Test-only: the service itself always uses Piston.
type localExec struct{ t *testing.T }

func (l localExec) Execute(ctx context.Context, lang string, files []File) (*Exec, error) {
	dir := l.t.TempDir()
	for _, f := range files {
		if err := os.WriteFile(filepath.Join(dir, f.Name), []byte(f.Content), 0o644); err != nil {
			return nil, err
		}
	}
	run := func(name string, args ...string) (string, string, int) {
		cmd := exec.CommandContext(ctx, name, args...)
		cmd.Dir = dir
		var so, se bytes.Buffer
		cmd.Stdout, cmd.Stderr = &so, &se
		err := cmd.Run()
		code := 0
		if ee, ok := err.(*exec.ExitError); ok {
			code = ee.ExitCode()
		}
		return so.String(), se.String(), code
	}
	entry := files[0].Name
	switch lang {
	case "python":
		so, se, c := run("python3", entry)
		return &Exec{Stdout: so, Stderr: se, ExitCode: c}, nil
	case "javascript":
		so, se, c := run("node", entry)
		return &Exec{Stdout: so, Stderr: se, ExitCode: c}, nil
	case "typescript":
		so, se, c := run("node", "--experimental-strip-types", "--no-warnings", entry)
		return &Exec{Stdout: so, Stderr: se, ExitCode: c}, nil
	case "java":
		if _, se, c := run("javac", entry); c != 0 {
			return &Exec{CompileFailed: true, CompileOutput: se}, nil
		}
		so, se, c := run("java", "-cp", ".", "Main")
		return &Exec{Stdout: so, Stderr: se, ExitCode: c}, nil
	case "go":
		so, se, c := run("go", "run", entry)
		if c != 0 && so == "" {
			return &Exec{CompileFailed: true, CompileOutput: se}, nil
		}
		return &Exec{Stdout: so, Stderr: se, ExitCode: c}, nil
	}
	return nil, nil
}

func need(t *testing.T, bins ...string) {
	for _, b := range bins {
		if _, err := exec.LookPath(b); err != nil {
			t.Skipf("%s not installed", b)
		}
	}
}

func raw(s string) json.RawMessage { return json.RawMessage(s) }

var pairSig = Signature{Name: "pairWithSum", Params: []Param{{"nums", "int[]"}, {"target", "int"}}, Returns: "int[]"}

var pairCases = []Case{
	{Args: []json.RawMessage{raw("[2,7,11,15]"), raw("9")}, Expected: raw("[0,1]")},
	{Args: []json.RawMessage{raw("[3,2,4]"), raw("6")}, Expected: raw("[1,2]")},
	{Args: []json.RawMessage{raw("[1,2]"), raw("99")}, Expected: raw("[]")}, // wrong answers below fail this one
}

var pairSolutions = map[string]string{
	"python": `
def pair_with_sum(nums, target):
    print("debug", len(nums))
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i
    return []
`,
	"javascript": `
function pairWithSum(nums, target) {
  const seen = new Map();
  for (let i = 0; i < nums.length; i++) {
    if (seen.has(target - nums[i])) return [seen.get(target - nums[i]), i];
    seen.set(nums[i], i);
  }
  return [];
}
`,
	"typescript": `
function pairWithSum(nums: number[], target: number): number[] {
  const seen = new Map<number, number>();
  for (let i = 0; i < nums.length; i++) {
    const j = seen.get(target - nums[i]);
    if (j !== undefined) return [j, i];
    seen.set(nums[i], i);
  }
  return [];
}
`,
	"java": `import java.util.*;

public class Solution {
  public int[] pairWithSum(int[] nums, int target) {
    Map<Integer, Integer> seen = new HashMap<>();
    for (int i = 0; i < nums.length; i++) {
      if (seen.containsKey(target - nums[i])) return new int[]{seen.get(target - nums[i]), i};
      seen.put(nums[i], i);
    }
    return new int[]{};
  }
}
`,
	"go": `package main

import "strings"

var _ = strings.ToLower

func pairWithSum(nums []int, target int) []int {
	seen := map[int]int{}
	for i, n := range nums {
		if j, ok := seen[target-n]; ok {
			return []int{j, i}
		}
		seen[n] = i
	}
	return nil
}
`,
}

func TestHarnessAllLanguagesPass(t *testing.T) {
	bins := map[string][]string{"python": {"python3"}, "javascript": {"node"}, "typescript": {"node"}, "java": {"javac", "java"}, "go": {"go"}}
	for _, lang := range Languages {
		t.Run(lang, func(t *testing.T) {
			need(t, bins[lang]...)
			res, err := Run(context.Background(), localExec{t}, Request{Language: lang, Code: pairSolutions[lang], Signature: pairSig, Tests: pairCases})
			if err != nil {
				t.Fatal(err)
			}
			if res.Status != "passed" || res.Passed != 3 {
				t.Fatalf("status=%s passed=%d stdout=%q stderr=%q tests=%+v", res.Status, res.Passed, res.Stdout, res.Stderr, res.Tests)
			}
		})
	}
}

func TestHarnessReportsFailuresAndErrors(t *testing.T) {
	need(t, "python3")
	code := `
def pair_with_sum(nums, target):
    if target == 99:
        raise ValueError("boom")
    return [1, 0]
`
	res, err := Run(context.Background(), localExec{t}, Request{Language: "python", Code: code, Signature: pairSig, Tests: pairCases, Compare: "exact"})
	if err != nil {
		t.Fatal(err)
	}
	if res.Status != "failed" || res.Passed != 0 || res.Tests[2].Error == "" {
		t.Fatalf("%+v", res)
	}
	// Same answer passes when order doesn't matter.
	res, _ = Run(context.Background(), localExec{t}, Request{Language: "python", Code: code, Signature: pairSig, Tests: pairCases[:1], Compare: "unordered"})
	if res.Status != "passed" {
		t.Fatalf("unordered: %+v", res)
	}
}

func TestCompileErrorJava(t *testing.T) {
	need(t, "javac", "java")
	res, err := Run(context.Background(), localExec{t}, Request{Language: "java", Code: "class Solution { int[] pairWithSum(int[] a, int t) { return a } }", Signature: pairSig, Tests: pairCases})
	if err != nil {
		t.Fatal(err)
	}
	if res.Status != "compile_error" {
		t.Fatalf("%+v", res)
	}
}

func TestTypedLiterals(t *testing.T) {
	need(t, "go", "javac", "java")
	sig := Signature{Name: "groupWords", Params: []Param{{"words", "string[]"}, {"grid", "int[][]"}, {"ratio", "double"}, {"big", "long"}, {"flag", "bool"}}, Returns: "string[][]"}
	cases := []Case{{Args: []json.RawMessage{raw(`["a\"b","ñ","x\\y"]`), raw("[[1,2],[3]]"), raw("2"), raw("9000000000"), raw("true")}, Expected: raw(`[["a\"b"],["ñ","x\\y"]]`)}}
	solutions := map[string]string{
		"go": `func groupWords(words []string, grid [][]int, ratio float64, big int64, flag bool) [][]string {
	if len(grid) != 2 || ratio != 2.0 || big != 9000000000 || !flag { return nil }
	return [][]string{{words[0]}, {words[1], words[2]}}
}`,
		"java": `class Solution { String[][] groupWords(String[] w, int[][] g, double r, long b, boolean f) {
  if (g.length != 2 || r != 2.0 || b != 9000000000L || !f) return null;
  return new String[][]{{w[0]}, {w[1], w[2]}};
} }`,
	}
	for lang, code := range solutions {
		res, err := Run(context.Background(), localExec{t}, Request{Language: lang, Code: code, Signature: sig, Tests: cases})
		if err != nil {
			t.Fatal(err)
		}
		if res.Status != "passed" {
			t.Fatalf("%s: %+v", lang, res)
		}
	}
}

func TestEqual(t *testing.T) {
	if !Equal(raw("[]"), raw("null"), "int[]", "exact") {
		t.Error("null should equal []")
	}
	if !Equal(raw("0.3333333"), raw("0.33333331"), "double", "exact") {
		t.Error("double tolerance")
	}
	if Equal(raw("[1,2]"), raw("[2,1]"), "int[]", "exact") || !Equal(raw("[[1,2],[3]]"), raw("[[3],[1,2]]"), "int[][]", "unordered") {
		t.Error("order handling")
	}
}
