// Package audio calls the Rust audio service (transcript + delivery metrics).
package audio

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"
)

type Segment struct {
	StartMs int64    `json:"start_ms"`
	Files   []string `json:"files"`
}

type Word struct {
	Text    string  `json:"text"`
	StartMs int64   `json:"start_ms"`
	EndMs   int64   `json:"end_ms"`
	Prob    float32 `json:"prob"`
}

type Pause struct {
	StartMs    int64 `json:"start_ms"`
	DurationMs int64 `json:"duration_ms"`
}

type Delivery struct {
	SpeakingMs   int64          `json:"speaking_ms"`
	Words        int            `json:"words"`
	WPM          float64        `json:"wpm"`
	LongPauses   []Pause        `json:"long_pauses"`
	Fillers      map[string]int `json:"fillers"`
	FillerTotal  int            `json:"filler_total"`
	FillerPerMin float64        `json:"filler_per_min"`
}

type Result struct {
	DurationMs  int64    `json:"duration_ms"`
	Words       []Word   `json:"words"`
	Metrics     Delivery `json:"metrics"`
	Waveform    []int    `json:"waveform"`
	Transcriber string   `json:"transcriber"`
}

type Client struct {
	BaseURL string
	HTTP    *http.Client
}

func New(baseURL string) *Client {
	// Whisper on CPU can take a few minutes for a 30-minute interview.
	return &Client{BaseURL: baseURL, HTTP: &http.Client{Timeout: 15 * time.Minute}}
}

func (c *Client) Analyze(ctx context.Context, language string, segments []Segment) (*Result, error) {
	body, _ := json.Marshal(map[string]any{"language": language, "segments": segments})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.BaseURL+"/v1/analyze", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return nil, fmt.Errorf("audio service: %w", err)
	}
	defer resp.Body.Close()
	data, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("audio service %d: %s", resp.StatusCode, string(data))
	}
	var r Result
	if err := json.Unmarshal(data, &r); err != nil {
		return nil, fmt.Errorf("audio service response: %w", err)
	}
	return &r, nil
}
