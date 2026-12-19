"""Chaukanna FastAPI application entrypoint, Scam Detective, Personal Scam Coach, and module re-exports."""
import os
from pathlib import Path
from typing import Literal
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import auth
import challenges
import config
import database
import director
import file_analysis
import live_session
import referee
import scam_detective
from scenarios import SCENARIOS, SCENARIO_NAMES

# Backward-compatible re-exports for tests/test_core.py and external imports
KEY = config.GEMINI_API_KEY
LIVE_MODELS = config.LIVE_MODELS
REF_MODELS = config.REF_MODELS
VOICE = config.VOICE
DB = config.DB_PATH
client = config.client
DIRECTOR = director.DIRECTOR
DIFF = director.DIFF
LANG = director.LANG
risky = director.risky
Event = referee.Event
Referee = referee.Referee
score = referee.score
belt = referee.belt
METHOD = referee.METHOD
verify_evidence = referee.verify_evidence
brief = referee.brief
mmss = referee.mmss
NAME = SCENARIO_NAMES


def db():
    """Return a SQLite connection (kept for test_core.py backward compatibility)."""
    if isinstance(database.repo, database.SQLiteRepository):
        database.repo._db_path_getter = lambda: os.getenv("DB_PATH") or DB
        return database.repo.connect()
    raise RuntimeError("Direct sqlite db() helper is only available with SQLite storage backend.")


logger = config.get_logger("chaukanna.app")
app = FastAPI(title="Chaukanna")


@app.middleware("http")
async def no_cache_frontend(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


app.include_router(challenges.router)

CATEGORY_TIPS = {
    "identity": ("Questioning caller identity", "Always ask for an official employee/badge ID and verify it independently before engaging.", "digital_arrest"),
    "privacy": ("Protecting personal information", "Never share OTPs, Aadhaar/PAN, card numbers, or PINs — not even to 'verify' your identity.", "bank_kyc"),
    "urgency": ("Resisting urgency & threats", "Scammers invent 1-hour or midnight deadlines so you panic. Slow down and pause the call.", "electricity_bill"),
    "payment": ("Avoiding suspicious payment requests", "Receiving money or fixing a bill never requires accepting a UPI collect request or paying a test fee.", "upi_refund"),
    "verification": ("Independent verification", "Say you will hang up and check your official app, bill portal, or helpline number yourself.", "bank_kyc"),
    "ending": ("Ending suspicious calls safely", "Disconnect firmly as soon as you spot pressure or secrecy instead of arguing on the line.", "digital_arrest"),
}


@app.get("/api/health")
def health():
    db_ok = False
    try:
        db_ok = database.repo.ping()
    except Exception as exc:
        config.log_event(logger, 40, "health_db_failed", error=type(exc).__name__)
    return {
        "ok": db_ok,
        "gemini_key_set": bool(config.GEMINI_API_KEY or client),
        "live_models": config.LIVE_MODELS,
        "referee_models": config.REF_MODELS,
        "storage_backend": config.STORAGE_BACKEND,
        "auth_mode": "firebase" if config.FIREBASE_WEB_CONFIG.get("apiKey") else "local_anonymous",
    }


@app.get("/healthz")
def healthz():
    try:
        ok = database.repo.ping()
    except Exception:
        ok = False
    return {"status": "ok" if ok else "degraded", "db": ok, "gemini_configured": bool(config.GEMINI_API_KEY or client)}


@app.get("/api/auth/config")
def auth_config():
    return {
        "firebase_enabled": bool(config.FIREBASE_WEB_CONFIG.get("apiKey") and config.FIREBASE_WEB_CONFIG.get("projectId")),
        "firebase": config.FIREBASE_WEB_CONFIG if config.FIREBASE_WEB_CONFIG.get("apiKey") else None,
    }


@app.post("/api/auth/anonymous")
def create_anonymous_session():
    uid, token = auth.issue_local_token()
    return {"uid": uid, "token": token, "provider": "local_anonymous", "is_anonymous": True}


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=6, max_length=100)


class LoginIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=1, max_length=100)


@app.post("/api/auth/register")
def register_user(body: RegisterIn):
    import time, uuid
    clean_name = body.name.strip()
    clean_email = body.email.strip().lower()
    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise HTTPException(422, "Enter a valid email address.")
    if len(clean_name) < 2:
        raise HTTPException(422, "Enter your name (at least 2 characters).")
    if database.repo.get_user_by_email(clean_email):
        raise HTTPException(409, "An account with this email already exists. Please sign in.")
    uid = f"usr_{uuid.uuid4().hex[:12]}"
    database.repo.create_user(
        {
            "id": uid,
            "name": clean_name,
            "email": clean_email,
            "password_hash": auth.hash_password(body.password),
            "created": time.time(),
        }
    )
    token = auth.issue_user_token(uid, clean_name, clean_email)
    return {"uid": uid, "name": clean_name, "email": clean_email, "token": token, "provider": "password", "is_anonymous": False}


@app.post("/api/auth/login")
def login_user(body: LoginIn):
    clean_email = body.email.strip().lower()
    user = database.repo.get_user_by_email(clean_email)
    if not user or not auth.verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Invalid email or password.")
    token = auth.issue_user_token(user["id"], user["name"], user["email"])
    return {"uid": user["id"], "name": user["name"], "email": user["email"], "token": token, "provider": "password", "is_anonymous": False}


@app.get("/api/auth/me")
def whoami(user: auth.AuthUser = Depends(auth.get_required_user)):
    return {
        "uid": user.uid,
        "provider": user.provider,
        "is_anonymous": user.is_anonymous,
        "name": user.name,
        "email": user.email,
    }


@app.get("/api/scenarios")
def scenarios():
    return [
        {
            "id": k,
            "name": v["name"],
            "blurb": v["blurb"],
            "caller_name": v["caller_name"],
            "caller_org": v["caller_org"],
            "tactics": v["tactics"],
        }
        for k, v in SCENARIOS.items()
    ]


@app.get("/api/scenarios/{scenario_id}")
def get_scenario(scenario_id: str):
    if scenario_id in SCENARIOS:
        v = SCENARIOS[scenario_id]
        return {"id": scenario_id, "name": v["name"], "blurb": v["blurb"], "caller_name": v["caller_name"], "caller_org": v["caller_org"], "tactics": v["tactics"], "is_custom": False}
    cs = database.repo.get_custom_scenario(scenario_id)
    if not cs:
        raise HTTPException(404, "Scenario not found")
    return {**cs, "is_custom": True}


@app.websocket("/ws/call")
async def call_ws(
    ws: WebSocket,
    lang: str = "hinglish",
    difficulty: str = "beginner",
    scenario: str = "digital_arrest",
    challenge: str = "",
    player: str = "",
    share: int = 0,
    token: str = "",
):
    await live_session.handle_call_ws(
        ws=ws,
        lang=lang,
        difficulty=difficulty,
        scenario=scenario,
        challenge=challenge,
        player=player,
        share=share,
        token=token,
        gemini_client=client,
        repository=database.repo,
    )


def _session_summary(r: dict) -> dict:
    a = r.get("analysis")
    skey = r["scenario"]
    sname = r.get("scenario_name") or SCENARIO_NAMES.get(skey)
    if not sname and str(skey).startswith("custom_"):
        cs = database.repo.get_custom_scenario(skey)
        sname = cs["name"] if cs else "Custom Practice Scenario"
    return {
        "id": r["id"],
        "created": r["created"],
        "scenario": sname or skey,
        "skey": skey,
        "lang": r["lang"],
        "difficulty": r["difficulty"],
        "duration": r["duration"],
        "analysis_status": r.get("analysis_status", "completed" if a else "pending"),
        "score": a and a.get("score"),
        "belt": a and a.get("belt"),
        "outcome": a and a.get("outcome"),
    }


@app.get("/api/sessions")
def list_sessions(user: auth.AuthUser | None = Depends(auth.get_optional_user)):
    rows = database.repo.list_sessions(uid=user.uid if user else None)
    return [_session_summary(r) for r in rows]


@app.delete("/api/sessions")
def clear_sessions(user: auth.AuthUser = Depends(auth.get_required_user)):
    deleted = database.repo.delete_sessions(uid=user.uid)
    config.log_event(logger, 20, "sessions_cleared", deleted=deleted)
    return {"deleted": True, "sessions_deleted": deleted}


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    raw = database.repo.get_session(sid)
    if not raw:
        raise HTTPException(404, "Session not found")
    return referee.format_session_response(raw, repository=database.repo)


@app.post("/api/sessions/{sid}/analyze")
async def analyze_session(sid: str):
    return await referee.analyze_session(sid, gemini_client=client, repository=database.repo, raise_on_short=True)


def _compute_progress(uid: str | None) -> dict:
    rows = database.repo.list_sessions(uid=uid, limit=200)
    scored = [r for r in rows if r.get("analysis") and r["analysis"].get("score") is not None]
    trend = [
        {
            "id": r["id"],
            "created": r["created"],
            "scenario": _session_summary(r)["scenario"],
            "score": r["analysis"]["score"],
            "belt": r["analysis"]["belt"],
        }
        for r in reversed(scored[:20])
    ]
    scores = [x["score"] for x in trend]
    avg_score = round(sum(scores) / len(scores)) if scores else None
    best_score = max(scores) if scores else None
    latest_belt, latest_belt_label = referee.belt(scores[-1]) if scores else (None, None)
    best_belt, best_belt_label = referee.belt(best_score) if best_score is not None else (None, None)

    by_scenario = {}
    for k, meta in SCENARIOS.items():
        matching = [r for r in rows if r["scenario"] == k or r["scenario"] == meta["name"]]
        sc_scores = [r["analysis"]["score"] for r in matching if r.get("analysis") and r["analysis"].get("score") is not None]
        last = matching[0] if matching else None
        by_scenario[k] = {
            "id": k,
            "name": meta["name"],
            "attempts": len(matching),
            "scored_attempts": len(sc_scores),
            "best_score": max(sc_scores) if sc_scores else None,
            "latest_score": sc_scores[0] if sc_scores else None,
            "latest_belt": referee.belt(sc_scores[0])[0] if sc_scores else None,
            "last_practiced": last["created"] if last else None,
        }

    # Aggregate 6-category weaknesses from scored sessions
    cat_totals = {k: {"passed": 0, "total": 0} for k in CATEGORY_TIPS}
    for r in scored:
        a = r["analysis"]
        cats = a.get("category_scores")
        if cats:
            for c in cats:
                ck = c.get("key")
                if ck in cat_totals:
                    cat_totals[ck]["total"] += 1
                    if c.get("passed"):
                        cat_totals[ck]["passed"] += 1
        else:
            # Backfill from legacy 5-boolean analysis objects
            mapping = {
                "identity": bool(a.get("questioned_identity")),
                "privacy": not bool(a.get("disclosed_sensitive_info")),
                "urgency": bool(a.get("resisted_pressure")),
                "verification": bool(a.get("tried_independent_verification")),
                "ending": bool(a.get("ended_call_appropriately")),
            }
            for ck, passed in mapping.items():
                cat_totals[ck]["total"] += 1
                if passed:
                    cat_totals[ck]["passed"] += 1

    category_averages = []
    weaknesses = []
    strengths = []
    for ck, (title, tip, rec_sc) in CATEGORY_TIPS.items():
        tot = cat_totals[ck]["total"]
        pas = cat_totals[ck]["passed"]
        pct = round((pas / tot) * 100) if tot else None
        category_averages.append({"key": ck, "label": title, "attempts": tot, "passed": pas, "pass_rate": pct})
        if tot > 0 and pct is not None and pct >= 70:
            strengths.append(
                {
                    "key": ck,
                    "title": title,
                    "passed_count": pas,
                    "total_count": tot,
                    "pass_rate": pct,
                }
            )
        if tot > 0 and pas < tot:
            missed_count = tot - pas
            weaknesses.append(
                {
                    "key": ck,
                    "title": title,
                    "missed_count": missed_count,
                    "total_count": tot,
                    "pass_rate": pct,
                    "coaching_tip": tip,
                    "recommended_scenario": rec_sc,
                }
            )
    strengths.sort(key=lambda s: (-s["pass_rate"], -s["passed_count"]))
    weaknesses.sort(key=lambda w: (w["pass_rate"], -w["missed_count"]))

    suggestions = []
    # Recommend targeting top recurring weakness first
    if weaknesses:
        w = weaknesses[0]
        rec_id = w["recommended_scenario"]
        suggestions.append(
            {
                "scenario": rec_id,
                "name": SCENARIOS[rec_id]["name"],
                "reason": f"Focus area: {w['title']} (succeeded in {w['pass_rate']}% of calls).",
                "recommended_difficulty": "beginner" if (avg_score or 0) < 60 else "intermediate",
            }
        )

    unplayed = [v for v in by_scenario.values() if v["attempts"] == 0]
    for item in unplayed:
        if len(suggestions) >= 3:
            break
        if any(s["scenario"] == item["id"] for s in suggestions):
            continue
        suggestions.append(
            {
                "scenario": item["id"],
                "name": item["name"],
                "reason": "New scenario — practise spotting this scam pattern before meeting it in real life.",
                "recommended_difficulty": "beginner",
            }
        )

    played_scored = sorted(
        [v for v in by_scenario.values() if v["best_score"] is not None],
        key=lambda x: x["best_score"],
    )
    for item in played_scored:
        if len(suggestions) >= 3:
            break
        if any(s["scenario"] == item["id"] for s in suggestions):
            continue
        if item["best_score"] < 85:
            suggestions.append(
                {
                    "scenario": item["id"],
                    "name": item["name"],
                    "reason": f"Your best training score here is {item['best_score']}/100 — repeat to sharpen instincts.",
                    "recommended_difficulty": "intermediate" if item["best_score"] >= 55 else "beginner",
                }
            )

    if not suggestions:
        suggestions.append(
            {
                "scenario": "digital_arrest",
                "name": SCENARIOS["digital_arrest"]["name"],
                "reason": "All core scenarios mastered — challenge yourself on Advanced difficulty.",
                "recommended_difficulty": "advanced",
            }
        )

    return {
        "total_calls": len(rows),
        "scored_calls": len(scored),
        "avg_score": avg_score,
        "best_score": best_score,
        "latest_belt": latest_belt,
        "latest_belt_label": latest_belt_label,
        "best_belt": best_belt,
        "best_belt_label": best_belt_label,
        "score_disclaimer": "Training indicators only — scores reflect practice habits, not validated real-world fraud-risk predictions.",
        "trend": trend,
        "by_scenario": list(by_scenario.values()),
        "category_averages": category_averages,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "suggestions": suggestions,
        "recent_sessions": [_session_summary(r) for r in rows[:30]],
    }


@app.get("/api/dashboard")
def get_dashboard(user: auth.AuthUser | None = Depends(auth.get_optional_user)):
    return _compute_progress(user.uid if user else None)


@app.get("/api/progress")
def get_progress(user: auth.AuthUser | None = Depends(auth.get_optional_user)):
    return _compute_progress(user.uid if user else None)


class SettingsIn(BaseModel):
    default_lang: Literal["hindi", "hinglish", "english", "marathi"] = "hinglish"
    default_difficulty: Literal["beginner", "intermediate", "advanced"] = "beginner"
    retain_transcripts: bool = True
    retention_days: int = Field(default=30, ge=0, le=365)


@app.get("/api/settings")
def get_settings(user: auth.AuthUser = Depends(auth.get_required_user)):
    return database.repo.get_settings(user.uid)


@app.put("/api/settings")
def update_settings(body: SettingsIn, user: auth.AuthUser = Depends(auth.get_required_user)):
    return database.repo.save_settings(user.uid, body.model_dump())


@app.delete("/api/account/data")
def delete_my_data(user: auth.AuthUser = Depends(auth.get_required_user)):
    summary = database.repo.delete_user_data(user.uid)
    config.log_event(logger, 20, "user_data_deleted", **summary)
    return {"deleted": True, **summary}


@app.post("/api/analyze-file")
async def analyze_file(file: UploadFile, request: Request, user: auth.AuthUser | None = Depends(auth.get_optional_user)):
    auth.file_analysis_limiter.check(user.uid if user else auth.client_ip(request))
    return await file_analysis.analyze_uploaded_file(file, gemini_client=client)


@app.post("/api/detective/analyze")
async def detective_analyze(
    request: Request,
    file: UploadFile | None = File(default=None),
    text: str = Form(default=""),
    user: auth.AuthUser | None = Depends(auth.get_optional_user),
):
    auth.file_analysis_limiter.check(user.uid if user else auth.client_ip(request))
    return await scam_detective.analyze_suspicious_content(file=file, text=text, gemini_client=client)


class GenerateScenarioIn(BaseModel):
    scam_category: str = "other"
    techniques: list[str] = Field(default_factory=list)
    sanitized_theme: str = ""


@app.post("/api/detective/generate-scenario")
async def detective_generate_scenario(
    body: GenerateScenarioIn,
    request: Request,
    user: auth.AuthUser | None = Depends(auth.get_optional_user),
):
    auth.file_analysis_limiter.check(user.uid if user else auth.client_ip(request))
    return await scam_detective.generate_practice_scenario(
        scam_category=body.scam_category,
        techniques=body.techniques,
        sanitized_theme=body.sanitized_theme,
        uid=user.uid if user else None,
        gemini_client=client,
        repository=database.repo,
    )


app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True),
    name="web",
)
