"""Authentication (Account login, Firebase ID tokens, and local anonymous fallback) and rate limiting."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from fastapi import HTTPException, Request, WebSocket
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
import config

logger = config.get_logger("chaukanna.auth")
_GOOGLE_REQ = google_requests.Request()


@dataclass(frozen=True)
class AuthUser:
    uid: str
    provider: str
    is_anonymous: bool
    email: str | None = None
    name: str | None = None


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def issue_user_token(uid: str, name: str, email: str) -> str:
    payload = json.dumps({"uid": uid, "name": name, "email": email, "iat": int(time.time())}, separators=(",", ":"))
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(config.AUTH_SECRET.encode(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"user.{b64}.{sig}"


def verify_user_token(token: str) -> AuthUser | None:
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "user":
        return None
    _, b64, sig = parts
    expected = hmac.new(config.AUTH_SECRET.encode(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        return AuthUser(
            uid=data["uid"],
            provider="password",
            is_anonymous=False,
            email=data.get("email"),
            name=data.get("name"),
        )
    except Exception:
        return None


def issue_local_token(uid: str | None = None) -> tuple[str, str]:
    """Create a signed local anonymous session token when Firebase Auth is not configured."""
    user_id = uid or f"anon_{secrets.token_hex(12)}"
    sig = hmac.new(config.AUTH_SECRET.encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]
    return user_id, f"local.{user_id}.{sig}"


def verify_local_token(token: str) -> AuthUser | None:
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "local":
        return None
    _, uid, sig = parts
    expected = hmac.new(config.AUTH_SECRET.encode(), uid.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        return None
    return AuthUser(uid=uid, provider="local_anonymous", is_anonymous=True)


def verify_firebase_token(token: str) -> AuthUser | None:
    project_id = config.FIRESTORE_PROJECT or config.FIREBASE_WEB_CONFIG.get("projectId")
    if not project_id:
        return None
    try:
        claims = google_id_token.verify_firebase_token(token, _GOOGLE_REQ, audience=project_id)
    except Exception as exc:
        config.log_event(logger, 30, "firebase_token_invalid", error=type(exc).__name__)
        return None
    firebase_meta = claims.get("firebase", {})
    sign_in_provider = firebase_meta.get("sign_in_provider", "firebase")
    return AuthUser(
        uid=claims["sub"],
        provider=sign_in_provider,
        is_anonymous=(sign_in_provider == "anonymous"),
        email=claims.get("email"),
        name=claims.get("name"),
    )


def verify_token_string(token: str | None) -> AuthUser | None:
    if not token:
        return None
    if token.startswith("user."):
        return verify_user_token(token)
    if token.startswith("local."):
        return verify_local_token(token)
    return verify_firebase_token(token)


def extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-chaukanna-token") or None


def get_optional_user(request: Request) -> AuthUser | None:
    token = extract_bearer(request)
    return verify_token_string(token)


def get_required_user(request: Request) -> AuthUser:
    token = extract_bearer(request)
    if not token:
        raise HTTPException(401, "Authentication required.")
    user = verify_token_string(token)
    if not user:
        raise HTTPException(401, "Invalid or expired session token.")
    return user


def get_ws_user(ws: WebSocket, token_param: str = "") -> AuthUser | None:
    token = token_param or ws.headers.get("x-chaukanna-token") or None
    if not token:
        auth = ws.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    return verify_token_string(token)


class RateLimiter:
    """In-memory sliding-window rate limiter per client key."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self._hits[key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            raise HTTPException(429, "Too many requests. Please wait a moment and try again.")
        q.append(now)

    def reset(self) -> None:
        self._hits.clear()


challenge_create_limiter = RateLimiter(max_requests=15, window_seconds=3600)
challenge_read_limiter = RateLimiter(max_requests=120, window_seconds=60)
file_analysis_limiter = RateLimiter(max_requests=20, window_seconds=3600)
call_limiter = RateLimiter(max_requests=30, window_seconds=3600)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
