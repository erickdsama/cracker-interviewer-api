package llm

import (
	"context"
	"encoding/json"
)

// Fake returns a deterministic evaluation for development and tests (no API key needed).
// It reads Hints from the request so its timestamps point at real candidate turns.
type Fake struct{}

// Hints carries what the fake needs; the real provider ignores it.
type Hints struct {
	Dimensions []string
	TurnTimes  []int64
	Quotes     []string
	Language   string
}

type hintsKey struct{}

func WithHints(ctx context.Context, h Hints) context.Context {
	return context.WithValue(ctx, hintsKey{}, h)
}

func (Fake) Name() string { return "fake" }

func (Fake) Complete(ctx context.Context, _ Request) (*Response, error) {
	h, _ := ctx.Value(hintsKey{}).(Hints)
	es := h.Language == "es"
	pick := func(i int) (int64, string) {
		if len(h.TurnTimes) == 0 {
			return 0, ""
		}
		i = i % len(h.TurnTimes)
		return h.TurnTimes[i], h.Quotes[i]
	}
	txt := func(esText, enText string) string {
		if es {
			return esText
		}
		return enText
	}
	dims := []map[string]any{}
	for i, d := range h.Dimensions {
		dims = append(dims, map[string]any{"key": d, "score": 5 + i%3, "justification": txt("Evaluación simulada.", "Simulated evaluation.")})
	}
	t0, q0 := pick(0)
	t1, q1 := pick(1)
	out := map[string]any{
		"summary":             txt("Evaluación simulada (modo desarrollo, sin LLM).", "Simulated evaluation (development mode, no LLM)."),
		"verdict":             "lean_hire",
		"dimensions":          dims,
		"strengths":           []map[string]any{{"t_ms": t0, "quote": q0, "note": txt("Respuesta directa.", "Direct answer.")}},
		"improvements":        []map[string]any{{"t_ms": t1, "quote": q1, "issue": txt("Faltan resultados medibles.", "Missing measurable results."), "suggestion": txt("Cierra con un número.", "Close with a number.")}},
		"hiring_manager_view": txt("Necesito ver más impacto concreto.", "I need to see more concrete impact."),
		"next_focus":          []string{txt("Estructura STAR", "STAR structure")},
	}
	b, _ := json.Marshal(out)
	return &Response{JSON: b, Usage: Usage{Provider: "fake", Model: "fake"}}, nil
}
