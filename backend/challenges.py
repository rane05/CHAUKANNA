"""Family Challenge creation, expiry enforcement, deletion, and consent-gated results."""
import secrets
import time
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
import auth
import config
import database
import director
from scenarios import SCENARIOS, SCENARIO_NAMES

router = APIRouter(prefix="/api/challenges", tags=["challenges"])


class ChallengeIn(BaseModel):
    scenario: str
    lang: str
    difficulty: str
    creator: str = "A family member"
    expires_days: int = 7


def _load_valid_challenge(code: str, allow_expired: bool = False) -> dict:
    ch = database.repo.get_challenge(code)
    if not ch:
        raise HTTPException(404, "This challenge link is not valid.")
    expires_at = ch.get("expires_at")
    if not allow_expired and expires_at and time.time() > expires_at:
        raise HTTPException(410, "This Family Challenge invite has expired.")
    return ch


def _authorize_challenge_owner(ch: dict, user: auth.AuthUser | None, key: str) -> None:
    if user and ch.get("creator_uid") and secrets.compare_digest(user.uid, ch["creator_uid"]):
        return
    if key and secrets.compare_digest(key, ch["key"]):
        return
    raise HTTPException(403, "Wrong manage key or account owner mismatch.")


@router.post("")
def create_challenge(
    body: ChallengeIn,
    request: Request,
    user: auth.AuthUser | None = Depends(auth.get_optional_user),
):
    auth.challenge_create_limiter.check(user.uid if user else auth.client_ip(request))
    if body.scenario not in SCENARIOS or body.lang not in director.LANG or body.difficulty not in director.DIFF:
        raise HTTPException(422, "Invalid challenge settings")
    ttl_days = max(1, min(30, body.expires_days))
    now = time.time()
    code = secrets.token_urlsafe(6)
    key = secrets.token_urlsafe(16)
    expires_at = now + ttl_days * 86400
    database.repo.create_challenge(
        {
            "code": code,
            "key": key,
            "scenario": body.scenario,
            "lang": body.lang,
            "difficulty": body.difficulty,
            "creator": body.creator.strip()[:40] or "A family member",
            "created": now,
            "creator_uid": user.uid if user else None,
            "expires_at": expires_at,
        }
    )
    return {"code": code, "manage_key": key, "expires_at": expires_at}


@router.get("")
def list_my_challenges(user: auth.AuthUser = Depends(auth.get_required_user)):
    items = database.repo.list_challenges_by_creator(user.uid)
    now = time.time()
    return [
        {
            "code": c["code"],
            "scenario": c["scenario"],
            "scenario_name": SCENARIO_NAMES.get(c["scenario"], c["scenario"]),
            "lang": c["lang"],
            "difficulty": c["difficulty"],
            "creator": c["creator"],
            "created": c["created"],
            "expires_at": c.get("expires_at"),
            "expired": bool(c.get("expires_at") and now > c["expires_at"]),
        }
        for c in items
    ]


@router.get("/{code}")
def get_challenge(code: str, request: Request):
    auth.challenge_read_limiter.check(auth.client_ip(request))
    r = _load_valid_challenge(code, allow_expired=False)
    return {
        "code": code,
        "scenario": r["scenario"],
        "scenario_name": SCENARIO_NAMES[r["scenario"]],
        "lang": r["lang"],
        "difficulty": r["difficulty"],
        "creator": r["creator"],
        "expires_at": r.get("expires_at"),
    }


@router.get("/{code}/results")
def challenge_results(
    code: str,
    request: Request,
    key: str = "",
    user: auth.AuthUser | None = Depends(auth.get_optional_user),
):
    auth.challenge_read_limiter.check(user.uid if user else auth.client_ip(request))
    r = _load_valid_challenge(code, allow_expired=True)
    _authorize_challenge_owner(r, user, key)
    rows = database.repo.list_challenge_sessions(code)
    out = []
    for x in rows:
        a = x.get("analysis")
        item = {
            "player": x.get("player") or "Guest",
            "created": x["created"],
            "duration": x["duration"],
            "shared": bool(x.get("share")),
            "analysis_status": x.get("analysis_status", "completed" if a else "pending"),
            "score": a and a["score"],
            "belt": a and a["belt"],
            "outcome": a and a["outcome"],
        }
        if x.get("share"):
            item |= {
                "transcript": x.get("transcript", []),
                "top_lessons": a and a.get("top_lessons"),
            }
        out.append(item)
    return {
        "code": code,
        "scenario_name": SCENARIO_NAMES[r["scenario"]],
        "created": r["created"],
        "expires_at": r.get("expires_at"),
        "expired": bool(r.get("expires_at") and time.time() > r["expires_at"]),
        "results": out,
    }


@router.delete("/{code}")
def delete_challenge(
    code: str,
    key: str = "",
    user: auth.AuthUser | None = Depends(auth.get_optional_user),
):
    r = _load_valid_challenge(code, allow_expired=True)
    _authorize_challenge_owner(r, user, key)
    database.repo.delete_challenge(code)
    return {"deleted": True, "code": code}
