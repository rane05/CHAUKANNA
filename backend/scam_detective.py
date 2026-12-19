"""Scam Detective (multimodal screenshot/audio + text analysis) and Scam-to-Simulation scenario generator."""
import re
import time
import uuid
from typing import Literal
from fastapi import HTTPException, UploadFile
from google.genai import types
from pydantic import BaseModel
import config
import database

logger = config.get_logger("chaukanna.detective")

OK_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "audio/mpeg",
    "audio/wav",
    "audio/x-wav",
    "audio/ogg",
    "audio/mp4",
    "audio/aac",
    "audio/flac",
    "audio/x-m4a",
}
MAX_FILE_BYTES = 10_000_000
MAX_TEXT_CHARS = 8_000
_UNSET = object()


class SuspiciousStatement(BaseModel):
    quote: str
    why_concerning: str


class ManipulationTechnique(BaseModel):
    technique: str
    explanation: str


class DetectiveResult(BaseModel):
    risk_level: Literal["low", "medium", "high", "insufficient_information"]
    confidence: Literal["low", "medium", "high"]
    scam_category: Literal[
        "digital_arrest",
        "bank_kyc",
        "upi_refund",
        "fake_job",
        "electricity_bill",
        "fake_support",
        "other",
    ]
    summary: str
    suspicious_statements: list[SuspiciousStatement]
    manipulation_techniques: list[ManipulationTechnique]
    what_to_verify: list[str]
    safe_next_steps: list[str]
    uncertainty: str
    sanitized_theme: str


class GeneratedScenario(BaseModel):
    name: str
    blurb: str
    caller_name: str
    caller_gender: Literal["female", "male"] = "male"
    caller_org: str
    persona: str
    context: str
    tactics: list[str]
    paths: str
    red_flags: str


DETECTIVE_PROMPT = (
    "You are Chaukanna Scam Detective, helping everyday people in India inspect a suspicious SMS, WhatsApp message, email, screenshot, or voice note.\n"
    "STRICT SAFETY & ACCURACY RULES:\n"
    "1. Read/listen ONLY to what is actually present in the provided image/audio/text. Never open, click, visit, or trust any link or phone number in it.\n"
    "2. NEVER claim a message is definitely safe or definitely fraudulent based solely on AI analysis. Always frame it as warning signs and risk level.\n"
    "3. If the image is blank/unreadable, audio is silent/unclear, or text has too little information to judge, set risk_level='insufficient_information' and confidence='low'.\n"
    "4. Quote exact suspicious statements verbatim from the message/image/audio in `suspicious_statements` with simple non-technical explanations of why each is concerning. If none are found, return an empty list.\n"
    "5. Explain `manipulation_techniques` in plain, everyday language (e.g. 'Artificial urgency', 'Fear of disconnection or arrest', 'Fake authority', 'Too-good-to-be-true pay').\n"
    "6. Provide practical `what_to_verify` steps (e.g., check the official bank app directly, call the number printed on the back of your card) and `safe_next_steps` (do not click links, do not reply or share OTP/PIN, report cyber fraud on 1930 or cybercrime.gov.in).\n"
    "7. In `sanitized_theme`, describe the scam pattern in 1-2 generic sentences with ZERO personal names, phone numbers, email addresses, URLs, UPI IDs, or bank/ID numbers.\n"
    "8. Always fill `uncertainty` honestly (AI checks cannot verify sender registration or network headers).\n"
    "Write in clear, simple English."
)

SCENARIO_GEN_PROMPT = (
    "Create a FICTIONAL voice-call scam awareness training scenario inspired by the scam category and manipulation techniques below.\n"
    "HARD SAFETY RULES:\n"
    "- Every person, organisation, agency, app, and case/ticket number MUST be 100% fictional.\n"
    "- NEVER include any real personal names, phone numbers, emails, URLs, UPI IDs, Aadhaar, PAN, or bank details.\n"
    "- NEVER name real police forces, real banks, real payment apps, or real government agencies.\n"
    "- Use ONLY obvious fake placeholders like 000000 or 0000 0000 0000 for any final simulated ask.\n"
    "- Keep `name` short (2-4 words), `blurb` 1 sentence, `caller_name` a fictional Indian name, `caller_org` clearly marked `(fictional)`.\n"
    "- `tactics` must use tags from: authority, fear, urgency, isolation, secrecy, suspicious_data_request, payment_request, remote_access_request.\n\n"
    "CATEGORY: {category}\n"
    "TECHNIQUES: {techniques}\n"
    "THEME (already anonymized): {theme}"
)


def scrub_pii(text: str) -> str:
    """Deterministically strip phone numbers, long digit strings, URLs, emails, and UPI handles."""
    if not text:
        return ""
    cleaned = re.sub(r"https?://\S+|www\.\S+", "[link removed]", text, flags=re.I)
    cleaned = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "[email removed]", cleaned)
    cleaned = re.sub(r"\b[\w.+-]+@[a-zA-Z]{2,}\b", "[upi id removed]", cleaned)
    cleaned = re.sub(r"(?:\+?\d[\d\s-]{7,16}\d)", "[number removed]", cleaned)
    return cleaned.strip()


async def analyze_suspicious_content(
    file: UploadFile | None = None,
    text: str = "",
    gemini_client=_UNSET,
) -> dict:
    """Analyze a screenshot/voice note and/or pasted text without storing content or opening links."""
    clean_text = (text or "").strip()
    if len(clean_text) > MAX_TEXT_CHARS:
        raise HTTPException(413, f"Message text is too long (max {MAX_TEXT_CHARS} characters).")

    parts: list = []
    mime = None
    size = 0

    if file is not None and file.filename:
        raw_mime = file.content_type or ""
        mime = raw_mime.replace("audio/x-m4a", "audio/mp4")
        if mime not in OK_MIME and raw_mime not in OK_MIME:
            raise HTTPException(415, "Upload a PNG/JPG/WebP screenshot or an MP3/WAV/OGG/M4A voice note.")
        data = await file.read()
        size = len(data)
        if size > MAX_FILE_BYTES:
            raise HTTPException(413, "File is larger than 10 MB.")
        if size > 0:
            parts.append(types.Part.from_bytes(data=data, mime_type=mime))

    if clean_text:
        parts.append(f"SUSPICIOUS MESSAGE TEXT PROVIDED BY USER:\n{clean_text}")

    if not parts:
        raise HTTPException(422, "Upload a screenshot/voice note or paste the suspicious message text.")

    parts.append(DETECTIVE_PROMPT)

    active_client = config.client if gemini_client is _UNSET else gemini_client
    if not active_client:
        raise HTTPException(503, "Server has no GEMINI_API_KEY.")

    err = None
    for model_name in config.REF_MODELS:
        try:
            resp = await active_client.aio.models.generate_content(
                model=model_name,
                contents=parts,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DetectiveResult,
                    temperature=0.2,
                ),
            )
            parsed = DetectiveResult.model_validate_json(resp.text).model_dump()
            parsed["sanitized_theme"] = scrub_pii(parsed.get("sanitized_theme", ""))
            parsed["disclaimer"] = (
                "This is an AI warning-sign check, not a guarantee. Never assume a message is definitely safe or fraudulent from AI alone."
            )
            config.log_event(
                logger,
                20,
                "detective_ok",
                model=model_name,
                has_file=bool(mime),
                has_text=bool(clean_text),
                size=size,
                risk=parsed["risk_level"],
                category=parsed["scam_category"],
            )
            return parsed
        except Exception as exc:
            err = exc
            config.log_event(logger, 30, "detective_model_failed", model=model_name, error=type(exc).__name__)
    raise HTTPException(502, f"Scam Detective failed: {str(err)[:200]}")


async def generate_practice_scenario(
    scam_category: str,
    techniques: list[str],
    sanitized_theme: str,
    uid: str | None = None,
    gemini_client=_UNSET,
    repository: database.StorageRepository | None = None,
) -> dict:
    """Generate and persist a fictional, PII-free voice simulation scenario from Scam Detective output."""
    repo = repository or database.repo
    active_client = config.client if gemini_client is _UNSET else gemini_client
    if not active_client:
        raise HTTPException(503, "Server has no GEMINI_API_KEY.")

    safe_theme = scrub_pii(sanitized_theme)[:500] or f"A caller attempting a {scam_category.replace('_', ' ')} scam."
    safe_techs = [scrub_pii(t)[:80] for t in (techniques or []) if t.strip()][:6]
    prompt = SCENARIO_GEN_PROMPT.format(
        category=scam_category,
        techniques=", ".join(safe_techs) or "urgency, fake authority",
        theme=safe_theme,
    )

    err = None
    for model_name in config.REF_MODELS:
        try:
            resp = await active_client.aio.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=GeneratedScenario,
                    temperature=0.3,
                ),
            )
            gen = GeneratedScenario.model_validate_json(resp.text)
            scenario_id = f"custom_{uuid.uuid4().hex[:10]}"
            voice_name = "Aoede" if gen.caller_gender == "female" else "Charon"
            record = {
                "id": scenario_id,
                "uid": uid,
                "created": time.time(),
                "category": scam_category,
                "name": scrub_pii(gen.name)[:60] or "Custom Practice Scenario",
                "blurb": scrub_pii(gen.blurb)[:160],
                "caller_name": scrub_pii(gen.caller_name)[:50] or "Caller",
                "caller_gender": gen.caller_gender,
                "voice": voice_name,
                "caller_org": scrub_pii(gen.caller_org)[:80] or "Fictional Agency (fictional)",
                "persona": scrub_pii(gen.persona)[:160],
                "context": scrub_pii(gen.context)[:400],
                "tactics": gen.tactics[:6] or ["authority", "urgency"],
                "paths": scrub_pii(gen.paths)[:400],
                "red_flags": scrub_pii(gen.red_flags)[:250],
            }
            repo.save_custom_scenario(record)
            config.log_event(logger, 20, "scenario_generated", scenario_id=scenario_id, category=scam_category, model=model_name)
            return record
        except Exception as exc:
            err = exc
            config.log_event(logger, 30, "scenario_gen_failed", model=model_name, error=type(exc).__name__)
    raise HTTPException(502, f"Could not generate practice scenario: {str(err)[:200]}")
