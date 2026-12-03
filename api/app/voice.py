"""Voice providers behind one interface. The browser talks to the provider directly over WebRTC;
the API only mints a short-lived credential with the session configuration baked in.
The real API key never reaches the browser."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

import httpx

from .config import get_settings
from .errors import api_error


@dataclass
class VoiceCredential:
    provider: str
    model: str
    voice: str
    token: str
    expires_at: datetime
    # Where the browser posts its SDP offer.
    connect_url: str


class VoiceProvider(Protocol):
    def mint(self, *, instructions: str, language: str) -> VoiceCredential: ...


class OpenAIRealtime:
    CLIENT_SECRETS_URL = "https://api.openai.com/v1/realtime/client_secrets"
    CALLS_URL = "https://api.openai.com/v1/realtime/calls"

    def __init__(self, api_key: str, model: str, voice: str, silence_ms: int):
        self.api_key, self.model, self.voice, self.silence_ms = api_key, model, voice, silence_ms

    def mint(self, *, instructions: str, language: str) -> VoiceCredential:
        body = {
            "expires_after": {"anchor": "created_at", "seconds": 600},
            "session": {
                "type": "realtime",
                "model": self.model,
                "instructions": instructions,
                # Drop old turns instead of re-billing the whole history every turn.
                "truncation": {"type": "retention_ratio", "retention_ratio": 0.8},
                "audio": {
                    "input": {
                        "noise_reduction": {"type": "near_field"},
                        # server_vad with a long silence: semantic_vad interrupts on coughs and "aha".
                        "turn_detection": {"type": "server_vad", "silence_duration_ms": self.silence_ms},
                    },
                    "output": {"voice": self.voice},
                },
            },
        }
        try:
            r = httpx.post(
                self.CLIENT_SECRETS_URL,
                json=body,
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=15,
            )
        except httpx.HTTPError as e:
            raise api_error(503, "voice_unavailable", f"Voice provider unreachable: {e.__class__.__name__}")
        if r.status_code == 429:
            raise api_error(503, "voice_rate_limited", "Voice provider is rate limiting, try again shortly")
        if r.status_code >= 400:
            raise api_error(503, "voice_unavailable", f"Voice provider error {r.status_code}")
        data = r.json()
        expires = datetime.fromtimestamp(data.get("expires_at", 0), tz=timezone.utc)
        return VoiceCredential(
            provider="openai",
            model=self.model,
            voice=self.voice,
            token=data["value"],
            expires_at=expires,
            connect_url=f"{self.CALLS_URL}?model={self.model}",
        )


class FakeVoice:
    """For local development without keys: the frontend runs a scripted interviewer instead."""

    def mint(self, *, instructions: str, language: str) -> VoiceCredential:
        return VoiceCredential(
            provider="fake",
            model="fake",
            voice="browser",
            token="fake-token",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            connect_url="",
        )


def get_voice_provider() -> VoiceProvider:
    s = get_settings()
    if s.voice_provider == "openai":
        if not s.openai_api_key:
            raise api_error(503, "voice_not_configured", "OPENAI_API_KEY is not set")
        return OpenAIRealtime(s.openai_api_key, s.openai_realtime_model, s.openai_realtime_voice, s.vad_silence_ms)
    return FakeVoice()
