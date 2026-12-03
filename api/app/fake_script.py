"""Scripted questions for the fake voice provider, so the whole flow (recording, timer, pause,
evaluation) can be exercised locally without a voice API key. The browser speaks them with
the Web Speech API."""

SCRIPTS = {
    "es": {
        "default": [
            "Hola, gracias por tu tiempo. Empecemos: cuéntame brevemente sobre ti y tu experiencia más reciente.",
            "¿Qué te atrae de este puesto y de esta empresa?",
            "Háblame de un proyecto del que estés orgulloso. ¿Cuál fue tu papel exacto?",
            "¿Qué harías distinto si lo hicieras otra vez?",
            "Gracias, con esto cerramos. ¡Buen trabajo!",
        ],
        "behavioral": [
            "Hola, en esta ronda veremos situaciones pasadas. Cuéntame de una vez que tuviste un conflicto con alguien del equipo.",
            "¿Qué hiciste tú específicamente y cuál fue el resultado?",
            "Ahora cuéntame de un error importante que cometiste y qué aprendiste.",
            "Gracias, con esto cerramos. ¡Buen trabajo!",
        ],
    },
    "en": {
        "default": [
            "Hi, thanks for your time. Let's start: tell me briefly about yourself and your most recent role.",
            "What attracts you to this role and this company?",
            "Tell me about a project you're proud of. What exactly was your part?",
            "What would you do differently next time?",
            "Thanks, that's all for today. Good job!",
        ],
        "behavioral": [
            "Hi, this round is about past situations. Tell me about a time you had a conflict with a teammate.",
            "What did you do specifically, and what was the result?",
            "Now tell me about a significant mistake you made and what you learned.",
            "Thanks, that's all for today. Good job!",
        ],
    },
}


def script_for(step_type: str, language: str) -> list[str]:
    lang = SCRIPTS.get(language, SCRIPTS["es"])
    return lang.get(step_type, lang["default"])
