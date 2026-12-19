"""Configuration, Gemini client initialization, and redacted structured logging."""
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
from google import genai

load_dotenv()

REDACTED_FIELDS = frozenset({"api_key", "key", "manage_key", "token", "id_token", "authorization", "transcript", "audio", "data"})


class RedactingJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON and never emits secrets, audio, or transcripts."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if k.lower() in REDACTED_FIELDS:
                    payload[k] = "[REDACTED]"
                else:
                    payload[k] = v
        if record.exc_info:
            payload["error_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(payload, default=str)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingJsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
        logger.propagate = False
    return logger


def log_event(logger: logging.Logger, level: int, msg: str, **fields: Any) -> None:
    logger.log(level, msg, extra={"fields": fields})


def _csv_env(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


GEMINI_API_KEY: str | None = os.getenv("GEMINI_API_KEY") or None
LIVE_MODELS: list[str] = _csv_env("LIVE_MODEL", "gemini-4-live,gemini-3.8-live")
REF_MODELS: list[str] = _csv_env("REFEREE_MODEL", "gemini-3.1-flash-lite,gemini-3.8-flash,gemini-4-hydrogen,gemini-4-neon")
VOICE: str = os.getenv("VOICE", "Charon")
DB_PATH: str = os.getenv("DB_PATH", "chaukanna.db")
STORAGE_BACKEND: str = os.getenv("STORAGE_BACKEND", "sqlite").strip().lower()
FIRESTORE_PROJECT: str | None = os.getenv("FIRESTORE_PROJECT") or os.getenv("FIREBASE_PROJECT_ID") or None
CHALLENGE_TTL_SECONDS: int = int(os.getenv("CHALLENGE_TTL_DAYS", "7")) * 86400
def _load_or_create_secret() -> str:
    env_secret = os.getenv("AUTH_SECRET")
    if env_secret:
        return env_secret
    secret_file = Path(__file__).resolve().parent.parent / ".chaukanna_secret"
    try:
        if secret_file.exists():
            val = secret_file.read_text(encoding="utf-8").strip()
            if val:
                return val
        val = secrets.token_hex(32)
        secret_file.write_text(val, encoding="utf-8")
        return val
    except Exception:
        return secrets.token_hex(32)


AUTH_SECRET: str = _load_or_create_secret()
FIREBASE_WEB_CONFIG: dict[str, str] = {
    k: v
    for k, v in {
        "apiKey": os.getenv("FIREBASE_API_KEY", ""),
        "authDomain": os.getenv("FIREBASE_AUTH_DOMAIN", ""),
        "projectId": os.getenv("FIREBASE_PROJECT_ID", ""),
    }.items()
    if v
}

client: genai.Client | None = (
    genai.Client(api_key=GEMINI_API_KEY, http_options={"api_version": "v1beta"}) if GEMINI_API_KEY else None
)
