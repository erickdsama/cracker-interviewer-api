// Package sandbox turns a candidate's function plus an exercise's test cases into one runnable
// program per language, runs it in Piston, and grades the results.
//
// Every harness prints the candidate's own output first, then one line
// "__CRACKER_RESULTS__<json>" with [{"i":0,"got":...}|{"i":0,"error":"..."}]. Grading happens
// here in Go, so the harnesses only need to call the function and serialise what it returns.
package sandbox

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

const Sentinel = "__CRACKER_RESULTS__"

// Supported parameter and return types, shared by every language.
var Types = map[string]bool{
	"int": true, "long": true, "double": true, "bool": true, "string": true,
	"int[]": true, "double[]": true, "bool[]": true, "string[]": true,
	"int[][]": true, "string[][]": true,
}

type Param struct {
	Name string `json:"name"`
	Type string `json:"type"`
}

type Signature struct {
	Name    string  `json:"name"` // camelCase; Python gets snake_case
	Params  []Param `json:"params"`
	Returns string  `json:"returns"`
}

type Case struct {
	Args     []json.RawMessage `json:"args"`
	Expected json.RawMessage   `json:"expected"`
}

var Languages = []string{"python", "javascript", "typescript", "java", "go"}

func (s Signature) Validate() error {
	if !regexp.MustCompile(`^[a-z][A-Za-z0-9]*$`).MatchString(s.Name) {
		return fmt.Errorf("bad function name %q", s.Name)
	}
	if !Types[s.Returns] {
		return fmt.Errorf("unsupported return type %q", s.Returns)
	}
	for _, p := range s.Params {
		if !Types[p.Type] {
			return fmt.Errorf("unsupported type %q", p.Type)
		}
	}
	return nil
}

func SnakeCase(s string) string {
	var b strings.Builder
	for i, r := range s {
		if unicode.IsUpper(r) {
			if i > 0 {
				b.WriteByte('_')
			}
			r = unicode.ToLower(r)
		}
		b.WriteRune(r)
	}
	return b.String()
}

// Program returns the files to run (entry file first).
func Program(lang, code string, sig Signature, cases []Case) ([]File, error) {
	if err := sig.Validate(); err != nil {
		return nil, err
	}
	switch lang {
	case "python":
		return []File{{Name: "main.py", Content: python(code, sig, cases)}}, nil
	case "javascript":
		return []File{{Name: "main.js", Content: javascript(code, sig, cases, false)}}, nil
	case "typescript":
		return []File{{Name: "main.ts", Content: javascript(code, sig, cases, true)}}, nil
	case "java":
		return javaProgram(code, sig, cases)
	case "go":
		return goProgram(code, sig, cases)
	}
	return nil, fmt.Errorf("unsupported language %q", lang)
}

type File struct {
	Name    string `json:"name"`
	Content string `json:"content"`
}

func argsJSON(cases []Case) string {
	all := make([][]json.RawMessage, len(cases))
	for i, c := range cases {
		all[i] = c.Args
	}
	b, _ := json.Marshal(all)
	return string(b)
}

func python(code string, sig Signature, cases []Case) string {
	return code + `

def __cracker_main():
    import json as _j
    _cases = _j.loads(` + strconv.Quote(argsJSON(cases)) + `)
    _res = []
    for _i, _a in enumerate(_cases):
        try:
            _res.append({"i": _i, "got": ` + SnakeCase(sig.Name) + `(*_a)})
        except Exception as _e:
            _res.append({"i": _i, "error": type(_e).__name__ + ": " + str(_e)})
    print("\n` + Sentinel + `" + _j.dumps(_res))

__cracker_main()
`
}

func javascript(code string, sig Signature, cases []Case, ts bool) string {
	anyT, fn := "", sig.Name
	if ts {
		anyT = ": any"
		fn = "(" + sig.Name + " as any)"
	}
	return code + `

;(() => {
  const cases` + anyT + ` = JSON.parse(` + strconv.Quote(argsJSON(cases)) + `);
  const res` + anyT + ` = [];
  cases.forEach((a` + anyT + `, i` + anyT + `) => {
    try {
      const got = ` + fn + `(...a);
      res.push({ i, got: got === undefined ? null : got });
    } catch (e` + anyT + `) {
      res.push({ i, error: String(e && e.stack ? e.stack.split("\n")[0] : e) });
    }
  });
  console.log("\n` + Sentinel + `" + JSON.stringify(res));
})();
`
}

// --- literals for typed languages ---

func literal(lang, typ string, raw json.RawMessage) (string, error) {
	var v any
	dec := json.NewDecoder(strings.NewReader(string(raw)))
	dec.UseNumber()
	if err := dec.Decode(&v); err != nil {
		return "", err
	}
	return lit(lang, typ, v)
}

func lit(lang, typ string, v any) (string, error) {
	if strings.HasSuffix(typ, "[]") {
		elem := strings.TrimSuffix(typ, "[]")
		items, ok := v.([]any)
		if !ok {
			return "", fmt.Errorf("expected array for %s", typ)
		}
		parts := make([]string, len(items))
		for i, it := range items {
			s, err := lit(lang, elem, it)
			if err != nil {
				return "", err
			}
			if lang == "java" && strings.HasSuffix(elem, "[]") {
				s = strings.TrimPrefix(s, "new "+javaType(elem))
			}
			if lang == "go" && strings.HasSuffix(elem, "[]") {
				s = strings.TrimPrefix(s, goType(elem))
			}
			parts[i] = s
		}
		if lang == "java" {
			return "new " + javaType(typ) + "{" + strings.Join(parts, ", ") + "}", nil
		}
		return goType(typ) + "{" + strings.Join(parts, ", ") + "}", nil
	}
	switch typ {
	case "int", "long", "double":
		n, ok := v.(json.Number)
		if !ok {
			return "", fmt.Errorf("expected number for %s", typ)
		}
		s := n.String()
		switch {
		case typ == "long" && lang == "java":
			return s + "L", nil
		case typ == "long" && lang == "go":
			return "int64(" + s + ")", nil
		case typ == "double" && !strings.ContainsAny(s, ".eE"):
			return s + ".0", nil
		}
		return s, nil
	case "bool":
		b, ok := v.(bool)
		if !ok {
			return "", fmt.Errorf("expected bool")
		}
		return strconv.FormatBool(b), nil
	case "string":
		s, ok := v.(string)
		if !ok {
			return "", fmt.Errorf("expected string")
		}
		return quoteC(s), nil
	}
	return "", fmt.Errorf("unsupported type %q", typ)
}

// quoteC produces a string literal valid in both Java and Go (ASCII, \uXXXX escapes).
func quoteC(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"' || r == '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\r':
			b.WriteString(`\r`)
		case r < 0x20 || r > 0x7e:
			if r > 0xffff {
				hi, lo := utf16Surrogates(r)
				fmt.Fprintf(&b, `\u%04x\u%04x`, hi, lo)
			} else {
				fmt.Fprintf(&b, `\u%04x`, r)
			}
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte('"')
	return b.String()
}

func utf16Surrogates(r rune) (rune, rune) {
	r -= 0x10000
	return 0xd800 + (r>>10)&0x3ff, 0xdc00 + r&0x3ff
}

func javaType(t string) string {
	base := strings.TrimRight(t, "[]")
	dims := strings.Repeat("[]", strings.Count(t, "[]"))
	m := map[string]string{"int": "int", "long": "long", "double": "double", "bool": "boolean", "string": "String"}
	return m[base] + dims
}

func goType(t string) string {
	base := strings.TrimRight(t, "[]")
	dims := strings.Repeat("[]", strings.Count(t, "[]"))
	m := map[string]string{"int": "int", "long": "int64", "double": "float64", "bool": "bool", "string": "string"}
	return dims + m[base]
}

func callArgs(lang string, sig Signature, c Case) (string, error) {
	if len(c.Args) != len(sig.Params) {
		return "", fmt.Errorf("case has %d args, signature has %d", len(c.Args), len(sig.Params))
	}
	parts := make([]string, len(c.Args))
	for i, a := range c.Args {
		s, err := literal(lang, sig.Params[i].Type, a)
		if err != nil {
			return "", fmt.Errorf("arg %d: %w", i, err)
		}
		parts[i] = s
	}
	return strings.Join(parts, ", "), nil
}

var javaPublicSolution = regexp.MustCompile(`(?m)^(\s*)public\s+(final\s+)?class\s+Solution\b`)

func javaProgram(code string, sig Signature, cases []Case) ([]File, error) {
	code = javaPublicSolution.ReplaceAllString(code, "${1}${2}class Solution")
	var calls strings.Builder
	for i, c := range cases {
		args, err := callArgs("java", sig, c)
		if err != nil {
			return nil, fmt.Errorf("case %d: %w", i, err)
		}
		fmt.Fprintf(&calls, "    try { Object g = new Solution().%s(%s); out.append(sep).append(\"{\\\"i\\\":%d,\\\"got\\\":\").append(json(g)).append(\"}\"); }\n"+
			"    catch (Throwable e) { out.append(sep).append(\"{\\\"i\\\":%d,\\\"error\\\":\").append(json(e.toString())).append(\"}\"); }\n"+
			"    sep = \",\";\n", sig.Name, args, i, i)
	}
	src := code + `

public class Main {
  public static void main(String[] argv) {
    StringBuilder out = new StringBuilder("[");
    String sep = "";
` + calls.String() + `    System.out.flush();
    System.out.println("\n` + Sentinel + `" + out.append("]"));
  }

  static String json(Object o) {
    if (o == null) return "null";
    if (o instanceof String) {
      String s = (String) o;
      StringBuilder b = new StringBuilder("\"");
      for (int i = 0; i < s.length(); i++) {
        char c = s.charAt(i);
        if (c == '"' || c == '\\') b.append('\\').append(c);
        else if (c < 0x20 || c > 0x7e) b.append(String.format("\\u%04x", (int) c));
        else b.append(c);
      }
      return b.append('"').toString();
    }
    if (o instanceof Character) return json(String.valueOf(o));
    if (o instanceof Number || o instanceof Boolean) {
      if (o instanceof Double && (((Double) o).isNaN() || ((Double) o).isInfinite())) return "null";
      return String.valueOf(o);
    }
    if (o.getClass().isArray()) {
      StringBuilder b = new StringBuilder("[");
      int n = java.lang.reflect.Array.getLength(o);
      for (int i = 0; i < n; i++) { if (i > 0) b.append(','); b.append(json(java.lang.reflect.Array.get(o, i))); }
      return b.append(']').toString();
    }
    if (o instanceof Iterable) {
      StringBuilder b = new StringBuilder("[");
      boolean first = true;
      for (Object x : (Iterable<?>) o) { if (!first) b.append(','); first = false; b.append(json(x)); }
      return b.append(']').toString();
    }
    return json(o.toString());
  }
}
`
	return []File{{Name: "Main.java", Content: src}}, nil
}

var (
	goPackage     = regexp.MustCompile(`(?m)^\s*package\s+\w+\s*$`)
	goImportBlock = regexp.MustCompile(`(?ms)^\s*import\s*\((.*?)\)`)
	goImportLine  = regexp.MustCompile(`(?m)^\s*import\s+((?:[\w.]+\s+)?"[^"]+")\s*$`)
)

func goProgram(code string, sig Signature, cases []Case) ([]File, error) {
	imports := map[string]bool{`"encoding/json"`: true, `"fmt"`: true}
	for _, m := range goImportBlock.FindAllStringSubmatch(code, -1) {
		for _, line := range strings.Split(m[1], "\n") {
			if l := strings.TrimSpace(line); l != "" && !strings.HasPrefix(l, "//") {
				imports[l] = true
			}
		}
	}
	for _, m := range goImportLine.FindAllStringSubmatch(code, -1) {
		imports[strings.TrimSpace(m[1])] = true
	}
	body := goImportBlock.ReplaceAllString(code, "")
	body = goImportLine.ReplaceAllString(body, "")
	body = goPackage.ReplaceAllString(body, "")

	var calls strings.Builder
	for i, c := range cases {
		args, err := callArgs("go", sig, c)
		if err != nil {
			return nil, fmt.Errorf("case %d: %w", i, err)
		}
		fmt.Fprintf(&calls, "\tres = append(res, __crackerRun(%d, func() interface{} { return %s(%s) }))\n", i, sig.Name, args)
	}
	var imp strings.Builder
	for k := range imports {
		imp.WriteString("\t" + k + "\n")
	}
	// interface{} rather than any: Piston's Go package is 1.16.
	src := "package main\n\nimport (\n" + imp.String() + ")\n\nvar _ = json.Marshal\nvar _ = fmt.Sprint\n" + body + `

func __crackerRun(i int, f func() interface{}) (r map[string]interface{}) {
	defer func() {
		if e := recover(); e != nil {
			r = map[string]interface{}{"i": i, "error": fmt.Sprint(e)}
		}
	}()
	return map[string]interface{}{"i": i, "got": f()}
}

func main() {
	res := []map[string]interface{}{}
` + calls.String() + `	b, err := json.Marshal(res)
	if err != nil {
		b = []byte("[]")
	}
	fmt.Println("\n` + Sentinel + `" + string(b))
}
`
	return []File{{Name: "main.go", Content: src}}, nil
}
