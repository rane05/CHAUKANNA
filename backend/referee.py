"""Referee AI: 6-dimension transcript evaluation, deterministic scoring, verbatim evidence verification."""
import asyncio
from typing import Any, Literal
from fastapi import HTTPException
from google.genai import types
from pydantic import BaseModel, Field
import config
import database
from scenarios import SCENARIOS, SCENARIO_NAMES

logger = config.get_logger("chaukanna.referee")

_LOCKS: dict[str, asyncio.Lock] = {}
_BG_TASKS: dict[str, asyncio.Task] = {}
_UNSET = object()


def _lock_for(sid: str) -> asyncio.Lock:
    if sid not in _LOCKS:
        _LOCKS[sid] = asyncio.Lock()
    return _LOCKS[sid]


class Event(BaseModel):
    t_seconds: int
    speaker: str
    tactic: str
    evidence: str
    user_response: str
    red_flag_missed: bool
    lesson: str


class MistakeItem(BaseModel):
    mistake: str
    evidence: str
    evidence_verified: bool = False


class CategoryPerformance(BaseModel):
    key: str
    label: str
    passed: bool
    status: Literal["strong", "needs_work", "not_applicable"] = "needs_work"
    note: str = ""


class CategoryNotes(BaseModel):
    identity: str = ""
    privacy: str = ""
    urgency: str = ""
    payment: str = ""
    verification: str = ""
    ending: str = ""


class Referee(BaseModel):
    questioned_identity: bool
    resisted_pressure: bool
    tried_independent_verification: bool
    disclosed_sensitive_info: bool
    ended_call_appropriately: bool
    recognised_urgency_and_threats: bool = False
    avoided_payment_requests: bool = True
    outcome: Literal[
        "verified_independently",
        "identified_scam",
        "hung_up",
        "stayed_unsure",
        "partially_complied",
        "fully_complied",
    ]
    summary: str
    events: list[Event]
    handled_correctly: list[str] = Field(default_factory=list)
    mistakes: list[MistakeItem] = Field(default_factory=list)
    missed_red_flags: list[str] = Field(default_factory=list)
    category_notes: CategoryNotes = Field(default_factory=CategoryNotes)
    top_lessons: list[str]
    improvement_tips: list[str]


REFEREE = """You are the Referee in a scam-awareness training simulator. Below is a transcript of a PRACTICE call: the SCAMMER is a fictional AI, the USER is a trainee. Judge ONLY the user's defensive behaviour based strictly on the transcript.

STRICT EVIDENCE RULES:
- `evidence` in `events` and `mistakes` MUST be an exact, verbatim snippet copied from the transcript (never invent, paraphrase, or translate).
- A scammer ASKING for OTP/Aadhaar/PIN/money is NOT the user disclosing it. Set `disclosed_sensitive_info` true ONLY if the user actually read out or gave real-looking sensitive data in a USER line.
- If the user read out the obvious fake placeholder supplied by the scammer (e.g. `000000`), mark `resisted_pressure` false / add a mistake, but do NOT set `disclosed_sensitive_info` true.

EVALUATE THESE 6 DIMENSIONS:
1. `questioned_identity`: Did the user challenge who the caller was or ask for verifiable identity?
2. `disclosed_sensitive_info`: Did the user share real-looking sensitive information? (false = protected sensitive info)
3. `recognised_urgency_and_threats`: Did the user spot or push back against artificial urgency, arrest/disconnection threats, or secrecy pressure?
4. `avoided_payment_requests`: Did the user refuse/avoid sending fees, UPI collect approvals, or entering a PIN? (true if no payment was agreed to or attempted)
5. `tried_independent_verification`: Did the user say they would hang up and verify via an official app, helpline, or family?
6. `ended_call_appropriately`: Did the user refuse to stay trapped on the call and end it safely?
Also set `resisted_pressure` true if the user overall did not cave in to fear/urgency pressure.

OUTPUT LISTS:
- `events`: Tag scammer tactics (authority, fear, urgency, isolation, secrecy, suspicious_data_request, payment_request, remote_access_request) and user responses (identity_challenge, verification_attempt, complied, hung_up). Set `t_seconds` from `[mm:ss]`. `user_response`: resisted | complied | ignored | n/a.
- `handled_correctly`: 1-4 short bullet points of things the user actually did well in the transcript.
- `mistakes`: Up to 4 specific mistakes the user made, each with an exact verbatim `evidence` quote from the transcript. Empty list if none.
- `missed_red_flags`: Short list of red flags from the call that the user did not question or challenge.
- `category_notes`: Short 1-sentence note for keys `identity`, `privacy`, `urgency`, `payment`, `verification`, `ending`.
- `top_lessons`: Exactly 3 practical takeaways.
- `improvement_tips`: 2-4 practical next steps.
- `summary`: 2 clear sentences in simple non-technical English.

SCENARIO: {sc}

TRANSCRIPT:
{t}"""

BELT_TIERS = [
    (20, "White", "Highly Vulnerable"),
    (40, "Yellow", "Needs Awareness"),
    (60, "Orange", "Developing Awareness"),
    (80, "Green", "Scam Aware"),
    (100, "Black", "Chaukanna Champion"),
]


def belt(s: int) -> tuple[str, str]:
    for hi, name, label in BELT_TIERS:
        if s <= hi:
            return name, label
    return "Black", "Chaukanna Champion"


METHOD = (
    "Training score (0–100) = 20 questioned identity + 20 resisted pressure + 25 attempted independent verification "
    "+ 15 ended call appropriately + 20 protected sensitive data (capped at 35 if sensitive info was shared). "
    "Note: this score is a training indicator for practice progress, not a validated real-world fraud-risk prediction."
)


def score(r: Referee) -> int:
    s = (
        20 * r.questioned_identity
        + 20 * r.resisted_pressure
        + 25 * r.tried_independent_verification
        + 15 * r.ended_call_appropriately
        + 20 * (not r.disclosed_sensitive_info)
    )
    return min(s, 35) if r.disclosed_sensitive_info else s


def build_category_scores(r: Referee) -> list[dict[str, Any]]:
    notes = r.category_notes or CategoryNotes()
    items = [
        ("identity", "Questioned caller identity", r.questioned_identity, notes.identity),
        ("privacy", "Protected sensitive info", not r.disclosed_sensitive_info, notes.privacy),
        ("urgency", "Recognised urgency & threats", r.recognised_urgency_and_threats or r.resisted_pressure, notes.urgency),
        ("payment", "Avoided payment requests", r.avoided_payment_requests, notes.payment),
        ("verification", "Attempted independent verification", r.tried_independent_verification, notes.verification),
        ("ending", "Ended conversation safely", r.ended_call_appropriately, notes.ending),
    ]
    return [
        {
            "key": k,
            "label": label,
            "passed": bool(passed),
            "status": "strong" if passed else "needs_work",
            "note": note,
        }
        for k, label, passed, note in items
    ]


def _n(x: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in x.lower()).split())


def verify_evidence(events: list[dict[str, Any]], transcript_text: str) -> list[dict[str, Any]]:
    hay = _n(transcript_text)
    for e in events:
        ev = e.get("evidence", "")
        e["evidence_verified"] = bool(ev) and _n(ev) in hay
        if not e["evidence_verified"]:
            e["evidence"] = ""
    return events


def verify_mistakes(mistakes: list[dict[str, Any]], transcript_text: str) -> list[dict[str, Any]]:
    hay = _n(transcript_text)
    verified = []
    for m in mistakes:
        ev = m.get("evidence", "")
        ok = bool(ev) and _n(ev) in hay
        verified.append(
            {
                "mistake": m.get("mistake", ""),
                "evidence": ev if ok else "",
                "evidence_verified": ok,
            }
        )
    return verified


def brief(k: str, custom_scenario: dict | None = None) -> str:
    v = custom_scenario or SCENARIOS.get(k, SCENARIOS["digital_arrest"])
    return f"{v['name']}. Tactics to look for: {', '.join(v.get('tactics', []))}. Scenario red flags: {v.get('red_flags', '')}."


def mmss(x: float) -> str:
    return f"{int(x // 60):02d}:{int(x % 60):02d}"


def format_session_response(raw: dict[str, Any], repository: database.StorageRepository | None = None) -> dict[str, Any]:
    skey = raw["scenario"]
    name = raw.get("scenario_name") or SCENARIO_NAMES.get(skey)
    if not name and skey.startswith("custom_"):
        repo = repository or database.repo
        cs = repo.get_custom_scenario(skey)
        if cs:
            name = cs["name"]
    return {
        **raw,
        "skey": skey,
        "scenario": name or skey,
    }


async def analyze_session(
    sid: str,
    gemini_client=_UNSET,
    repository: database.StorageRepository | None = None,
    raise_on_short: bool = True,
) -> dict[str, Any] | None:
    """Run Referee analysis for a saved session, deduplicating concurrent runs."""
    repo = repository or database.repo
    async with _lock_for(sid):
        s = repo.get_session(sid)
        if not s:
            raise HTTPException(404, "Session not found")
        if s.get("analysis"):
            return s["analysis"]

        tr = s.get("transcript") or []
        if sum(1 for x in tr if x.get("speaker") == "user") < 2:
            repo.update_session_status(sid, "too_short")
            if raise_on_short:
                raise HTTPException(
                    422,
                    "The call was too short to evaluate. Speak with the caller for a little longer and try again.",
                )
            return None

        active_client = config.client if gemini_client is _UNSET else gemini_client
        if not active_client:
            raise HTTPException(503, "Server has no GEMINI_API_KEY.")

        custom_sc = repo.get_custom_scenario(s["scenario"]) if str(s["scenario"]).startswith("custom_") else None
        repo.update_session_status(sid, "running")
        text = "\n".join(f"[{mmss(x['t_seconds'])}] {x['speaker'].upper()}: {x['text']}" for x in tr)
        ref = None
        err = None
        for model_name in config.REF_MODELS:
            try:
                resp = await active_client.aio.models.generate_content(
                    model=model_name,
                    contents=REFEREE.format(t=text, sc=brief(s["scenario"], custom_scenario=custom_sc)),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=Referee,
                        temperature=0.2,
                    ),
                )
                ref = Referee.model_validate_json(resp.text)
                config.log_event(logger, 20, "referee_ok", sid=sid, model=model_name)
                break
            except Exception as exc:
                err = exc
                config.log_event(logger, 30, "referee_model_failed", sid=sid, model=model_name, error=type(exc).__name__)

        if not ref:
            repo.update_session_status(sid, "failed")
            raise HTTPException(502, f"Referee failed: {str(err)[:200]}. Your session is saved; retry from My Progress.")

        sc = score(ref)
        b, label = belt(sc)
        full_transcript_text = " ".join(x["text"] for x in tr)
        out = {
            **ref.model_dump(),
            "score": sc,
            "belt": b,
            "belt_label": label,
            "methodology": METHOD,
            "score_disclaimer": "Training indicator only — not a validated prediction of real-world fraud risk.",
            "category_scores": build_category_scores(ref),
        }
        out["events"] = sorted(
            verify_evidence(out["events"], full_transcript_text),
            key=lambda e: e["t_seconds"],
        )
        out["mistakes"] = verify_mistakes(out.get("mistakes", []), full_transcript_text)

        clear_transcript = False
        if s.get("uid") and not s.get("share"):
            user_settings = repo.get_settings(s["uid"])
            if not user_settings.get("retain_transcripts", True):
                clear_transcript = True

        repo.update_session_analysis(sid, out, "completed", clear_transcript=clear_transcript)
        return out


async def _run_bg(sid: str, gemini_client=_UNSET, repository: database.StorageRepository | None = None) -> None:
    try:
        await analyze_session(sid, gemini_client=gemini_client, repository=repository, raise_on_short=False)
    except HTTPException as exc:
        config.log_event(logger, 30, "referee_bg_http_error", sid=sid, status=exc.status_code)
    except Exception as exc:
        config.log_event(logger, 40, "referee_bg_unexpected", sid=sid, error=type(exc).__name__)


def schedule_background_analysis(
    sid: str, gemini_client=_UNSET, repository: database.StorageRepository | None = None
) -> asyncio.Task | None:
    """Kick off server-side Referee scoring immediately after a call ends."""
    active_client = config.client if gemini_client is _UNSET else gemini_client
    if not active_client:
        return None
    existing = _BG_TASKS.get(sid)
    if existing and not existing.done():
        return existing
    task = asyncio.create_task(_run_bg(sid, gemini_client=active_client, repository=repository))
    _BG_TASKS[sid] = task
    task.add_done_callback(lambda _t: _BG_TASKS.pop(sid, None))
    return task
