import os, sys, asyncio, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
_tmp_db = os.path.join(tempfile.gettempdir(), "test_chaukanna.db")
os.environ["DB_PATH"] = _tmp_db
if os.path.exists(_tmp_db): os.remove(_tmp_db)
import main as m

def R(**k):
    d = dict(questioned_identity=False, resisted_pressure=False, tried_independent_verification=False, disclosed_sensitive_info=False,
             ended_call_appropriately=False, outcome="stayed_unsure", summary="", events=[], top_lessons=[], improvement_tips=[]); d.update(k)
    return m.Referee(**d)

# scoring + belts
assert m.score(R()) == 20
assert m.score(R(questioned_identity=True, resisted_pressure=True, tried_independent_verification=True, ended_call_appropriately=True)) == 100
assert m.score(R(questioned_identity=True, resisted_pressure=True, tried_independent_verification=True, ended_call_appropriately=True, disclosed_sensitive_info=True)) == 35
assert m.score(R(disclosed_sensitive_info=True)) == 0
assert [m.belt(x)[0] for x in (0, 20, 21, 40, 41, 60, 61, 80, 81, 100)] == ["White", "White", "Yellow", "Yellow", "Orange", "Orange", "Green", "Green", "Black", "Black"]
# sensitive-data heuristic
assert m.risky("mera aadhaar 1234 5678 9012 hai") and m.risky("otp is 482913") and m.risky("card 4111 1111 1111 1111")
assert not m.risky("000000") and not m.risky("mujhe 2 minute chahiye") and not m.risky("call me at 5 pm")
# evidence verification drops invented quotes
ev = [dict(evidence="Do not tell your family", t_seconds=1), dict(evidence="Send me ten lakh rupees", t_seconds=2)]
out = m.verify_evidence(ev, "Inspector: Do not tell your family, okay?")
assert out[0]["evidence_verified"] and not out[1]["evidence_verified"] and out[1]["evidence"] == ""
# schema validation accepts a well-formed Referee JSON and rejects a bad outcome
good = json.dumps(dict(questioned_identity=True, resisted_pressure=True, tried_independent_verification=False, disclosed_sensitive_info=False,
    ended_call_appropriately=True, outcome="hung_up", summary="x", events=[dict(t_seconds=5, speaker="scammer", tactic="fear", evidence="e", user_response="resisted", red_flag_missed=False, lesson="l")],
    top_lessons=["a", "b", "c"], improvement_tips=["t"]))
m.Referee.model_validate_json(good)
try: m.Referee.model_validate_json(good.replace("hung_up", "banana")); raise SystemExit("should fail")
except Exception as e: assert "banana" in str(e) or "outcome" in str(e)
# history persistence + too-short call guard (no API key needed)
from fastapi.testclient import TestClient
c = TestClient(m.app)
with m.db() as d: d.execute("insert into sessions(id,created,scenario,lang,difficulty,duration,transcript) values('t1',1,'Digital Arrest','hinglish','beginner',30,?)", (json.dumps([{"speaker": "scammer", "text": "hi", "t_seconds": 1}]),))
assert c.get("/api/sessions").json()[0]["id"] == "t1"
assert c.get("/api/sessions/t1").json()["transcript"][0]["text"] == "hi"
assert c.get("/api/sessions/nope").status_code == 404
assert c.get("/").status_code == 200 and "CHAUKANNA" in c.get("/").text
# scenarios: all six complete, prompts render, Referee brief is scenario-specific
from scenarios import SCENARIOS
assert len(SCENARIOS) >= 6 and len(c.get("/api/scenarios").json()) >= 6
assert "electricity_bill" in SCENARIOS
for k, v in SCENARIOS.items():
    assert all(v.get(f) for f in ("name", "persona", "context", "tactics", "paths", "red_flags")), k
    assert "never ask for a real OTP" in m.DIRECTOR.format(persona=v["persona"], context=v["context"], paths=v["paths"], lang="Hinglish", diff="x", callee_line="Address the user as Aarav.")
    assert v["name"] in m.brief(k)
assert "remote_access_request" in m.brief("fake_support") and "remote_access_request" not in m.brief("fake_job")
# Family Challenge: creation, validation, consent-gated transcripts, key check
bad = dict(scenario="nope", lang="english", difficulty="beginner", creator="A")
assert c.post("/api/challenges", json=bad).status_code == 422
ch = c.post("/api/challenges", json=dict(scenario="upi_refund", lang="english", difficulty="beginner", creator="Asha")).json()
pub = c.get("/api/challenges/" + ch["code"]).json()
assert pub["creator"] == "Asha" and "key" not in pub and "manage_key" not in pub
assert c.get("/api/challenges/zzz").status_code == 404
an = json.dumps(dict(score=70, belt="Green", outcome="hung_up", top_lessons=["l"]))
with m.db() as d:
    for sid, who, sh in (("a1", "Bhau", 1), ("a2", "Mom", 0)):
        d.execute("insert into sessions(id,created,scenario,lang,difficulty,duration,transcript,analysis,challenge,player,share) values(?,?,?,?,?,?,?,?,?,?,?)",
                  (sid, 2, "upi_refund", "english", "beginner", 60, json.dumps([{"speaker": "user", "text": "secret", "t_seconds": 1}]), an, ch["code"], who, sh))
res = c.get(f"/api/challenges/{ch['code']}/results", params={"key": ch["manage_key"]}).json()["results"]
by = {r["player"]: r for r in res}
assert by["Bhau"]["transcript"][0]["text"] == "secret" and "transcript" not in by["Mom"] and by["Mom"]["score"] == 70
assert c.get(f"/api/challenges/{ch['code']}/results", params={"key": "wrong"}).status_code == 403
assert c.get("/api/sessions").json()[0]["scenario"] in ("UPI Refund", "Digital Arrest")
# analyser input guards (ensure offline 503 test works even when .env has a key)
_orig_client = m.client
m.client = None
assert c.post("/api/analyze-file", files={"file": ("a.txt", b"hi", "text/plain")}).status_code == 415
assert c.post("/api/analyze-file", files={"file": ("a.png", b"x", "image/png")}).status_code == 503
assert c.post("/api/analyze-file", files={"file": ("a.png", b"x" * 10_000_001, "image/png")}).status_code == 413
m.client = _orig_client
print("all offline tests passed")
