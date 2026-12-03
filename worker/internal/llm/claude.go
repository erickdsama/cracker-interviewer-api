package llm

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/anthropics/anthropic-sdk-go/v2"
	"github.com/anthropics/anthropic-sdk-go/v2/option"
)

// Claude calls the Messages API with structured output (output_config.format = json_schema).
// Server-side fallbacks are on, so a classifier refusal is re-served by the default fallback
// model inside the same call instead of failing the evaluation.
type Claude struct {
	client anthropic.Client
	model  string
}

func NewClaude(apiKey, model string) *Claude {
	opts := []option.RequestOption{}
	if apiKey != "" {
		opts = append(opts, option.WithAPIKey(apiKey))
	}
	return &Claude{client: anthropic.NewClient(opts...), model: model}
}

func (c *Claude) Name() string { return "anthropic" }

func (c *Claude) Complete(ctx context.Context, req Request) (*Response, error) {
	resp, err := c.client.Beta.Messages.New(ctx, anthropic.BetaMessageNewParams{
		Model:     anthropic.Model(c.model),
		MaxTokens: 16000,
		Betas:     []anthropic.AnthropicBeta{anthropic.AnthropicBetaServerSideFallback2026_07_01},
		Fallbacks: anthropic.BetaFallbacksParamOfDefault(),
		System:    []anthropic.BetaTextBlockParam{{Text: req.System}},
		Messages: []anthropic.BetaMessageParam{
			anthropic.NewBetaUserMessage(anthropic.NewBetaTextBlock(req.User)),
		},
		OutputConfig: anthropic.BetaOutputConfigParam{
			Effort: anthropic.BetaOutputConfigEffortMedium,
			Format: anthropic.BetaJSONOutputFormatParam{Schema: req.Schema},
		},
	})
	if err != nil {
		var apiErr *anthropic.Error
		if errors.As(err, &apiErr) {
			return nil, fmt.Errorf("claude %d: %w", apiErr.StatusCode, err)
		}
		return nil, fmt.Errorf("claude: %w", err)
	}
	usage := Usage{Provider: "anthropic", Model: string(resp.Model), InputTokens: resp.Usage.InputTokens, OutputTokens: resp.Usage.OutputTokens}
	switch resp.StopReason {
	case anthropic.BetaStopReasonRefusal:
		return &Response{Usage: usage}, fmt.Errorf("claude refused the evaluation")
	case anthropic.BetaStopReasonMaxTokens:
		return &Response{Usage: usage}, fmt.Errorf("claude output truncated at max_tokens")
	}
	for _, block := range resp.Content {
		if t, ok := block.AsAny().(anthropic.BetaTextBlock); ok {
			if !json.Valid([]byte(t.Text)) {
				return &Response{Usage: usage}, fmt.Errorf("claude returned invalid JSON")
			}
			return &Response{JSON: json.RawMessage(t.Text), Usage: usage}, nil
		}
	}
	return &Response{Usage: usage}, fmt.Errorf("claude returned no text block")
}
