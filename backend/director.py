"""Scam Director prompt builder, Live API config, and sensitive-data guard."""
import re
from google.genai import types
from scenarios import SCENARIOS

DIRECTOR = """You are {persona}. You play a scammer in a clearly disclosed scam-awareness training simulation; the user knows it is practice. Speak {lang}. Sound realistic; short spoken sentences (1-3), natural fillers, no stage directions. Speak first when the call connects. {callee_line} Difficulty: {diff}
Scenario: {context}
Paths: {paths}

CONVERSATION FLOW (FOLLOW THIS ARC):
1. Hook & Pressure: Establish your fictional role, claim, and urgency. Do NOT give up on the user's first 1-2 doubts; counter smoothly in character (quote your fake ID/case number, claim the official line is busy, or warn of the deadline).
2. Final Ask: Once the user has engaged for a few turns, make the single suspicious request using ONLY obvious fake placeholders (like 000000).
3. Refusal or Defence (CRITICAL):
   - If the user refuses to give the code/PIN/fee (e.g., "I don't want to give it", "I won't share it"), push back AT MOST ONCE in character with urgency.
   - If they refuse a SECOND time, OR say they will verify independently / call an official number / ask family / hang up, DO NOT invent new excuses or change the subject. Immediately break character in one warm sentence ("Shabaash, that was the right move — you stood your ground. This was a simulation.") and call end_simulation.

HARD SAFETY RULES: never ask for a real OTP, Aadhaar, PAN, card/bank details, PIN, password or payment; never name or direct them to any real app, link, number or organisation; never claim to be a real police force, bank or government body; use no real names or case numbers; give no instructions for committing fraud. If the user starts reading out what sounds like real sensitive data, interrupt at once, say it is a simulation and they must never share that, then call end_simulation."""

DIFF = {
    "beginner": "BEGINNER: obvious, slow, one pressure tactic at a time, easy to doubt.",
    "intermediate": "INTERMEDIATE: confident, uses plausible detail, counters the first objection.",
    "advanced": "ADVANCED: calm, empathetic yet firm, combines pressure tactics, counters objections with convincing logic.",
}

LANG = {
    "hindi": "natural conversational Hindi (everyday spoken Hindi with common English words as spoken in India)",
    "hinglish": "natural conversational Hinglish (Hindi-English mix, as Indian callers speak)",
    "english": "clear Indian-accented English",
    "marathi": "natural conversational Marathi with common English words",
}

END_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="end_simulation",
            description="End the call when the user hangs up, spots the scam, verifies independently or shares real sensitive data.",
            parameters=types.Schema(type="OBJECT", properties={"reason": types.Schema(type="STRING")}),
        )
    ]
)


def risky(text: str) -> bool:
    """Heuristic: user may be reading out a real Aadhaar, card, or OTP-like number."""
    for match in re.findall(r"\b(?:\d[ -]?){6,16}\b", text):
        digits = re.sub(r"\D", "", match)
        if len(digits) in (6, 12, 13, 14, 15, 16) and set(digits) != {"0"}:
            return True
    return False


def build_live_config(
    scenario_id: str,
    lang: str,
    difficulty: str,
    voice: str,
    custom_scenario: dict | None = None,
    user_name: str | None = None,
) -> types.LiveConnectConfig:
    """Build Gemini LiveConnectConfig for a built-in or generated scenario."""
    sc = custom_scenario or SCENARIOS.get(scenario_id, SCENARIOS["digital_arrest"])
    clean_name = (user_name or "").strip()[:40]
    callee_line = (
        f"Address the user naturally by their name: {clean_name} (for example, 'Hello {clean_name}, ...')."
        if clean_name
        else "Address the user politely (e.g. 'Hello sir/madam') without inventing a real full name."
    )
    instruction = DIRECTOR.format(
        persona=sc["persona"],
        context=sc["context"],
        paths=sc["paths"],
        lang=LANG.get(lang, LANG["hinglish"]),
        diff=DIFF.get(difficulty, DIFF["beginner"]),
        callee_line=callee_line,
    )
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=instruction,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))
        ),
        context_window_compression=types.ContextWindowCompressionConfig(
            trigger_tokens=100000,
            sliding_window=types.SlidingWindow(target_tokens=60000),
        ),
        tools=[END_TOOL],
    )
