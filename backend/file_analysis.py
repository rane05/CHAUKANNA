"""Screenshot and voice-note analyser (read-only analysis, never opens links or stores files)."""
from typing import Literal
from fastapi import HTTPException, UploadFile
from google.genai import types
from pydantic import BaseModel
import config

logger = config.get_logger("chaukanna.file_analysis")


class FileAnalysis(BaseModel):
    verdict: Literal["likely_scam", "suspicious", "unclear", "likely_legitimate"]
    confidence: Literal["low", "medium", "high"]
    summary: str
    red_flags: list[str]
    what_to_verify: list[str]
    safe_next_steps: list[str]
    uncertainty: str


FILE_PROMPT = (
    "You help ordinary people in India judge a suspicious message (screenshot of SMS, WhatsApp or email, or a voice note). "
    "Read/listen carefully and ONLY use what is in the material. Never open, visit or trust any link or number in it. "
    "Do not call something a scam without clear evidence: if the image/audio is blank, unreadable, blurry, or contains no visible/audible scam indicators, "
    "you MUST set verdict to 'unclear' and confidence to 'low', and explain what is missing. "
    "Quote red flags from the material itself; do not invent details. List what the user can verify through official channels they look up themselves, "
    "and safe next steps (do not click, do not reply, report at cybercrime.gov.in or call 1930 in India if money was lost). "
    "Always fill 'uncertainty' with honest limits of this analysis. Write in simple English."
)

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
_UNSET = object()


async def analyze_uploaded_file(file: UploadFile, gemini_client=_UNSET) -> dict:
    """Validate uploaded screenshot/audio and analyse it via Gemini without storing or opening links."""
    raw_mime = file.content_type or ""
    mime = raw_mime.replace("audio/x-m4a", "audio/mp4")
    if mime not in OK_MIME and raw_mime not in OK_MIME:
        raise HTTPException(415, "Upload a PNG/JPG/WebP screenshot or an MP3/WAV/OGG/M4A voice note.")
    data = await file.read()
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "File is larger than 10 MB.")
    active_client = config.client if gemini_client is _UNSET else gemini_client
    if not active_client:
        raise HTTPException(503, "Server has no GEMINI_API_KEY.")

    err = None
    for model_name in config.REF_MODELS:
        try:
            resp = await active_client.aio.models.generate_content(
                model=model_name,
                contents=[types.Part.from_bytes(data=data, mime_type=mime), FILE_PROMPT],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=FileAnalysis,
                    temperature=0.2,
                ),
            )
            parsed = FileAnalysis.model_validate_json(resp.text).model_dump()
            config.log_event(logger, 20, "file_analysis_ok", model=model_name, mime=mime, size=len(data), verdict=parsed["verdict"])
            return parsed
        except Exception as exc:
            err = exc
            config.log_event(logger, 30, "file_analysis_model_failed", model=model_name, error=type(exc).__name__)
    raise HTTPException(502, f"Analysis failed: {str(err)[:200]}")
