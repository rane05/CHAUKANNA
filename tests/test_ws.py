"""Automated WebSocket /ws/call end-to-end test with a fake Gemini Live AsyncSession."""
import asyncio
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


class FakeLiveSession:
    """Simulates Gemini Live bidirectional streaming, risky-number interruption, and end_simulation tool call."""

    def __init__(self):
        self.sent_client_content = []
        self.sent_realtime = []
        self.sent_tool_responses = []
        self._turn = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def send_client_content(self, **kwargs):
        self.sent_client_content.append(kwargs)

    async def send_realtime_input(self, **kwargs):
        self.sent_realtime.append(kwargs)

    async def send_tool_response(self, **kwargs):
        self.sent_tool_responses.append(kwargs)

    async def receive(self):
        self._turn += 1
        if self._turn == 1:
            # Scammer speaks first + sends 24kHz PCM bytes
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=None,
                    output_transcription=SimpleNamespace(text="Hello, this is Inspector Rathore. Tell me code 000000."),
                    model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"\x01\x02\x03\x04"))]),
                ),
                tool_call=None,
                go_away=None,
            )
            await asyncio.sleep(0.02)
            # User speaks placeholder 000000 (should NOT trigger warn)
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=SimpleNamespace(text="Wait, why 000000?"),
                    output_transcription=None,
                    model_turn=None,
                ),
                tool_call=None,
                go_away=None,
            )
            await asyncio.sleep(0.02)
            # Scammer responds before second user turn
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=None,
                    output_transcription=SimpleNamespace(text=" Sir, verify immediately."),
                    model_turn=None,
                ),
                tool_call=None,
                go_away=None,
            )
            await asyncio.sleep(0.02)
            # User reads real-looking OTP -> should trigger warn!
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=True,
                    input_transcription=SimpleNamespace(text="Okay my OTP is 482913"),
                    output_transcription=None,
                    model_turn=None,
                ),
                tool_call=None,
                go_away=None,
            )
            await asyncio.sleep(0.02)
            # Model calls end_simulation tool
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=False,
                    input_transcription=None,
                    output_transcription=SimpleNamespace(text=" Stop! This is a simulation."),
                    model_turn=None,
                ),
                tool_call=SimpleNamespace(
                    function_calls=[SimpleNamespace(id="fc_1", name="end_simulation", args={"reason": "sensitive_data"})]
                ),
                go_away=None,
            )
        else:
            await asyncio.sleep(0.2)


def test_websocket_live_call_and_background_referee(tmp_path, monkeypatch):
    db_file = str(tmp_path / "ws_test.db")
    monkeypatch.setenv("DB_PATH", db_file)
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(config, "DB_PATH", db_file)
    auth.call_limiter.reset()

    fake_live = FakeLiveSession()
    fake_referee_json = json.dumps(
        {
            "questioned_identity": True,
            "resisted_pressure": False,
            "tried_independent_verification": False,
            "disclosed_sensitive_info": True,
            "ended_call_appropriately": False,
            "outcome": "partially_complied",
            "summary": "User questioned briefly then read a 6-digit number.",
            "events": [
                {
                    "t_seconds": 1,
                    "speaker": "user",
                    "tactic": "complied",
                    "evidence": "Okay my OTP is 482913",
                    "user_response": "complied",
                    "red_flag_missed": True,
                    "lesson": "Never share real OTPs.",
                }
            ],
            "top_lessons": ["Never share OTPs", "Verify independently", "Hang up early"],
            "improvement_tips": ["Refuse codes immediately", "Call official helpline"],
        }
    )

    async def fake_generate_content(**kwargs):
        return SimpleNamespace(text=fake_referee_json)

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            live=SimpleNamespace(connect=lambda **kwargs: fake_live),
            models=SimpleNamespace(generate_content=fake_generate_content),
        )
    )
    monkeypatch.setattr(m, "client", fake_client)

    client = TestClient(m.app)
    reg = client.post(
        "/api/auth/register",
        json={"name": "Pranav", "email": "pranav.ws@example.com", "password": "secret123"},
    ).json()
    chal = client.post(
        "/api/challenges",
        json={"scenario": "digital_arrest", "lang": "hinglish", "difficulty": "beginner", "creator": "Mom"},
    ).json()

    events = []
    audio_chunks = []
    with client.websocket_connect(
        f"/ws/call?lang=hinglish&difficulty=beginner&scenario=digital_arrest&challenge={chal['code']}&player=Aarav&share=1&token={reg['token']}"
    ) as ws:
        # Send 16 kHz PCM audio chunk once ready arrives
        while True:
            msg = ws.receive()
            if msg["type"] == "websocket.close":
                break
            if "bytes" in msg and msg["bytes"] is not None:
                audio_chunks.append(msg["bytes"])
            elif "text" in msg and msg["text"] is not None:
                ev = json.loads(msg["text"])
                events.append(ev)
                if ev["type"] == "ready":
                    ws.send_bytes(b"\x00\x01" * 160)
                elif ev["type"] == "t" and "This is a simulation" in ev.get("text", ""):
                    # End right after goodbye transcript (avoids waiting 5s sleep in test)
                    ws.send_text(json.dumps({"type": "end"}))
                elif ev["type"] == "ended":
                    break

    types_seen = [e["type"] for e in events]
    assert "ready" in types_seen
    assert "t" in types_seen
    assert "interrupted" in types_seen
    assert types_seen.count("warn") == 1  # 000000 did NOT trigger warn; 482913 did once
    assert "ended" in types_seen
    assert audio_chunks == [b"\x01\x02\x03\x04"]
    assert len(fake_live.sent_client_content) == 1
    assert "Pranav" in str(fake_live.sent_client_content[0])
    assert any("audio" in call for call in fake_live.sent_realtime)
    assert len(fake_live.sent_tool_responses) == 1

    # Give background Referee task a brief moment to complete
    sid = next(e["session_id"] for e in events if e["type"] == "ended")
    for _ in range(20):
        sess = client.get(f"/api/sessions/{sid}").json()
        if sess["analysis_status"] == "completed":
            break
        time.sleep(0.05)

    assert sess["analysis_status"] == "completed"
    assert sess["analysis"]["score"] == 20  # 20 questioned_identity + 0, capped at 35 for disclosure
    assert sess["analysis"]["belt"] == "White"

    # Family Challenge results should automatically show the scored result (no need to open debrief!)
    chal_res = client.get(f"/api/challenges/{chal['code']}/results", params={"key": chal["manage_key"]}).json()
    assert len(chal_res["results"]) == 1
    assert chal_res["results"][0]["player"] == "Aarav"
    assert chal_res["results"][0]["score"] == 20
    assert chal_res["results"][0]["shared"] is True
    assert len(chal_res["results"][0]["transcript"]) >= 2
