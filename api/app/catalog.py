"""Step types, presets and localized titles. Data, not logic, so adding a type is one entry."""

STEP_TYPES: dict[str, dict] = {
    "screening": {"es": "Screening con reclutamiento", "en": "Recruiter screening", "default_min": 15, "spoken": True},
    "behavioral": {"es": "Entrevista conductual", "en": "Behavioral interview", "default_min": 30, "spoken": True},
    "technical_discussion": {"es": "Discusión técnica", "en": "Technical discussion", "default_min": 15, "spoken": True},
    "coding": {"es": "Coding", "en": "Coding", "default_min": 30, "spoken": False},
    "system_design": {"es": "System design", "en": "System design", "default_min": 30, "spoken": False},
    "infra": {"es": "Infraestructura y arquitectura", "en": "Infrastructure and architecture", "default_min": 30, "spoken": False},
    "negotiation": {"es": "Negociación de oferta", "en": "Offer negotiation", "default_min": 15, "spoken": True},
    "custom": {"es": "Ronda libre", "en": "Custom round", "default_min": 15, "spoken": True},
}

DURATIONS = (5, 15, 30)
LEVELS = ("junior", "mid", "senior", "staff", "principal", "manager")
LANGUAGES = ("es", "en")

PRESETS: dict[str, list[str]] = {
    "full": ["screening", "behavioral", "coding", "system_design"],
    "technical_only": ["coding", "system_design", "technical_discussion"],
    "spoken_only": ["screening", "behavioral", "technical_discussion", "negotiation"],
}


def step_title(step_type: str, language: str) -> str:
    return STEP_TYPES[step_type][language if language in LANGUAGES else "es"]
