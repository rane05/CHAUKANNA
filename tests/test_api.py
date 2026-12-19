"""Automated REST API tests using a mocked Gemini client and isolated temporary SQLite DB."""
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import auth
import config
import main as m


@pytest.fixture()
def api_ctx(tmp_path, monkeypatch):
    db_file = str(tmp_path / "api_test.db")
    monkeypatch.setenv("DB_PATH", db_file)
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(config, "DB_PATH", db_file)
    auth.challenge_create_limiter.reset()
    auth.challenge_read_limiter.reset()
    auth.file_analysis_limiter.reset()
    auth.call_limiter.reset()
    yield TestClient(m.app)


def _mock_client(json_payload: dict):
    async def fake_generate_content(**kwargs):
        return SimpleNamespace(text=json.dumps(json_payload))

    return SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate_content)
        )
    )


def test_health_and_auth_endpoints(api_ctx):
    r1 = api_ctx.get("/api/health")
    assert r1.status_code == 200
    assert r1.json()["ok"] is True

    r2 = api_ctx.get("/healthz")
    assert r2.status_code == 200
    assert r2.json()["status"] == "ok"

    anon = api_ctx.post("/api/auth/anonymous")
    assert anon.status_code == 200
    tok = anon.json()["token"]
    assert tok.startswith("local.")

    me = api_ctx.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200
    assert me.json()["uid"] == anon.json()["uid"]
    assert me.json()["is_anonymous"] is True

    assert api_ctx.get("/api/auth/me").status_code == 401

    # Register + login account with user's name
    reg = api_ctx.post(
        "/api/auth/register",
        json={"name": "Pranav", "email": "pranav@example.com", "password": "secret123"},
    )
    assert reg.status_code == 200
    reg_body = reg.json()
    assert reg_body["name"] == "Pranav"
    assert reg_body["is_anonymous"] is False
    assert reg_body["token"].startswith("user.")

    # Duplicate email rejected
    assert api_ctx.post(
        "/api/auth/register",
        json={"name": "Pranav 2", "email": "pranav@example.com", "password": "secret123"},
    ).status_code == 409

    # Wrong password rejected, valid login works
    assert api_ctx.post("/api/auth/login", json={"email": "pranav@example.com", "password": "wrong"}).status_code == 401
    login = api_ctx.post("/api/auth/login", json={"email": "pranav@example.com", "password": "secret123"})
    assert login.status_code == 200
    utok = login.json()["token"]
    me_user = api_ctx.get("/api/auth/me", headers={"Authorization": f"Bearer {utok}"}).json()
    assert me_user["name"] == "Pranav" and me_user["is_anonymous"] is False


def test_mocked_referee_scoring_evidence_and_retention(api_ctx, monkeypatch):
    tok = api_ctx.post("/api/auth/anonymous").json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}
    uid = api_ctx.get("/api/auth/me", headers=headers).json()["uid"]

    # Disable transcript retention for this user
    put_res = api_ctx.put(
        "/api/settings",
        headers=headers,
        json={"default_lang": "english", "default_difficulty": "intermediate", "retain_transcripts": False, "retention_days": 7},
    )
    assert put_res.status_code == 200
    assert put_res.json()["retain_transcripts"] is False

    # Insert a session owned by this user with 2 user turns
    tr = [
        {"speaker": "scammer", "text": "Stay on the line now", "t_seconds": 1.0},
        {"speaker": "user", "text": "Who are you? Give badge ID", "t_seconds": 4.0},
        {"speaker": "user", "text": "I will call the bank myself", "t_seconds": 10.0},
    ]
    with m.db() as conn:
        conn.execute(
            "insert into sessions(id,created,scenario,lang,difficulty,duration,transcript,uid,analysis_status) values(?,?,?,?,?,?,?,?,?)",
            ("s_ref_1", time.time(), "bank_kyc", "english", "intermediate", 25.0, json.dumps(tr), uid, "pending"),
        )

    fake_ref = {
        "questioned_identity": True,
        "resisted_pressure": True,
        "tried_independent_verification": True,
        "disclosed_sensitive_info": False,
        "ended_call_appropriately": True,
        "outcome": "verified_independently",
        "summary": "User questioned the caller and verified independently.",
        "events": [
            {
                "t_seconds": 1,
                "speaker": "scammer",
                "tactic": "urgency",
                "evidence": "Stay on the line now",
                "user_response": "resisted",
                "red_flag_missed": False,
                "lesson": "Urgency is a common pressure tactic.",
            },
            {
                "t_seconds": 5,
                "speaker": "scammer",
                "tactic": "fear",
                "evidence": "THIS QUOTE WAS HALLUCINATED",
                "user_response": "resisted",
                "red_flag_missed": False,
                "lesson": "Do not panic.",
            },
        ],
        "top_lessons": ["Ask for ID", "Hang up", "Call official number"],
        "improvement_tips": ["Keep doing this", "Share with family"],
    }
    monkeypatch.setattr(m, "client", _mock_client(fake_ref))

    res = api_ctx.post("/api/sessions/s_ref_1/analyze", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["score"] == 100
    assert body["belt"] == "Black"
    assert body["events"][0]["evidence"] == "Stay on the line now"
    assert body["events"][0]["evidence_verified"] is True
    assert body["events"][1]["evidence"] == ""
    assert body["events"][1]["evidence_verified"] is False

    # Because retain_transcripts=False, stored transcript should now be wiped
    sess = api_ctx.get("/api/sessions/s_ref_1", headers=headers).json()
    assert sess["transcript"] == []

    # Dashboard should reflect the scored session and suggestions
    dash = api_ctx.get("/api/dashboard", headers=headers).json()
    assert dash["total_calls"] == 1
    assert dash["best_score"] == 100
    assert dash["best_belt"] == "Black"
    assert len(dash["suggestions"]) >= 1


def test_mocked_file_analyser(api_ctx, monkeypatch):
    fake_analysis = {
        "verdict": "likely_scam",
        "confidence": "high",
        "summary": "Fake KYC suspension threat.",
        "red_flags": ["Urgent 2-hour deadline", "Suspicious short link"],
        "what_to_verify": ["Check official bank app directly"],
        "safe_next_steps": ["Do not click the link", "Block sender"],
        "uncertainty": "Only screenshot text was visible; sender metadata not verified.",
    }
    monkeypatch.setattr(m, "client", _mock_client(fake_analysis))
    res = api_ctx.post("/api/analyze-file", files={"file": ("msg.png", b"fake-png-bytes", "image/png")})
    assert res.status_code == 200
    assert res.json()["verdict"] == "likely_scam"


def test_scam_detective_and_scam_to_simulation_journey(api_ctx, monkeypatch):
    import scam_detective
    tok = api_ctx.post("/api/auth/anonymous").json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    det_payload = {
        "risk_level": "high",
        "confidence": "high",
        "scam_category": "electricity_bill",
        "summary": "Warning signs of an electricity disconnection scam.",
        "suspicious_statements": [
            {"quote": "power will be disconnected tonight at 9.30 PM", "why_concerning": "Creates fear and artificial urgency."}
        ],
        "manipulation_techniques": [
            {"technique": "Artificial urgency", "explanation": "Pressures you to act immediately without checking."}
        ],
        "what_to_verify": ["Check your official electricity board app directly."],
        "safe_next_steps": ["Do not click unknown links or pay verification fees."],
        "uncertainty": "AI check cannot verify sender headers.",
        "sanitized_theme": "Threatens power disconnection tonight unless a token fee is paid via +91-9876543210 or https://bad.link",
    }
    monkeypatch.setattr(m, "client", _mock_client(det_payload))

    # Paste suspicious message text to Scam Detective
    det_res = api_ctx.post(
        "/api/detective/analyze",
        headers=headers,
        data={"text": "Dear user your power will be disconnected tonight at 9.30 PM. Call +91-9876543210"},
    )
    assert det_res.status_code == 200
    det_body = det_res.json()
    assert det_body["risk_level"] == "high"
    assert "9876543210" not in det_body["sanitized_theme"]
    assert "https://bad.link" not in det_body["sanitized_theme"]

    # Guard: rejecting empty detective call
    assert api_ctx.post("/api/detective/analyze", headers=headers).status_code == 422

    # Generate personalized scenario without PII
    gen_payload = {
        "name": "Late Night Power Cutoff",
        "blurb": "Caller threatens immediate electricity disconnection.",
        "caller_name": "Ramesh Verma",
        "caller_org": "MetroGrid Power (fictional)",
        "persona": "\"Ramesh Verma\" from the FICTIONAL \"MetroGrid Power\"",
        "context": "Threaten power cutoff unless dummy code 000000 is confirmed.",
        "tactics": ["authority", "fear", "urgency"],
        "paths": "Ask for fake consumer code 000000.",
        "red_flags": "Nighttime disconnection threat; refusal to let you verify.",
    }
    monkeypatch.setattr(m, "client", _mock_client(gen_payload))
    gen_res = api_ctx.post(
        "/api/detective/generate-scenario",
        headers=headers,
        json={
            "scam_category": det_body["scam_category"],
            "techniques": [t["technique"] for t in det_body["manipulation_techniques"]],
            "sanitized_theme": det_body["sanitized_theme"],
        },
    )
    assert gen_res.status_code == 200
    sc_id = gen_res.json()["id"]
    assert sc_id.startswith("custom_")
    assert api_ctx.get(f"/api/scenarios/{sc_id}").status_code == 200

    # Clear saved session history via DELETE /api/sessions
    uid = api_ctx.get("/api/auth/me", headers=headers).json()["uid"]
    with m.db() as conn:
        conn.execute(
            "insert into sessions(id,created,scenario,scenario_name,lang,difficulty,duration,transcript,uid,analysis_status) values(?,?,?,?,?,?,?,?,?,?)",
            ("s_hist_1", time.time(), sc_id, "Late Night Power Cutoff", "hinglish", "beginner", 30.0, "[]", uid, "too_short"),
        )
    assert len(api_ctx.get("/api/sessions", headers=headers).json()) == 1
    assert api_ctx.delete("/api/sessions", headers=headers).json()["sessions_deleted"] == 1
    assert api_ctx.get("/api/sessions", headers=headers).json() == []


def test_family_challenge_expiry_delete_and_delete_my_data(api_ctx):
    tok = api_ctx.post("/api/auth/anonymous").json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    created = api_ctx.post(
        "/api/challenges",
        headers=headers,
        json={"scenario": "digital_arrest", "lang": "hinglish", "difficulty": "beginner", "creator": "Pranav"},
    )
    assert created.status_code == 200
    code = created.json()["code"]

    # Creator can list & view results using auth token without manage_key
    mine = api_ctx.get("/api/challenges", headers=headers).json()
    assert len(mine) == 1 and mine[0]["code"] == code

    res = api_ctx.get(f"/api/challenges/{code}/results", headers=headers)
    assert res.status_code == 200

    # Expire challenge manually and verify 410 Gone
    with m.db() as conn:
        conn.execute("update challenges set expires_at=? where code=?", (time.time() - 10, code))
    assert api_ctx.get(f"/api/challenges/{code}").status_code == 410

    # Creator can delete challenge
    del_res = api_ctx.delete(f"/api/challenges/{code}", headers=headers)
    assert del_res.status_code == 200
    assert api_ctx.get(f"/api/challenges/{code}").status_code == 404

    # Create another challenge and verify Delete All My Data wipes everything
    api_ctx.post(
        "/api/challenges",
        headers=headers,
        json={"scenario": "upi_refund", "lang": "english", "difficulty": "beginner", "creator": "Pranav"},
    )
    wipe = api_ctx.delete("/api/account/data", headers=headers)
    assert wipe.status_code == 200
    assert wipe.json()["challenges_deleted"] == 1
    assert api_ctx.get("/api/challenges", headers=headers).json() == []
