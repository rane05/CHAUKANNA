"""Gemini Live WebSocket voice proxy with barge-in, safety interruption, and auto-Referee handoff."""
import asyncio
import json
import time
import uuid
from fastapi import HTTPException, WebSocket
from google.genai import types
import auth
import config
import database
import director
import referee
from scenarios import SCENARIOS

logger = config.get_logger("chaukanna.live")
_UNSET = object()


async def handle_call_ws(
    ws: WebSocket,
    lang: str = "hinglish",
    difficulty: str = "beginner",
    scenario: str = "digital_arrest",
    challenge: str = "",
    player: str = "",
    share: int = 0,
    token: str = "",
    gemini_client=_UNSET,
    repository: database.StorageRepository | None = None,
) -> None:
    await ws.accept()
    active_client = config.client if gemini_client is _UNSET else gemini_client
    repo = repository or database.repo

    if not active_client:
        await ws.send_json({"type": "error", "message": "Server has no GEMINI_API_KEY. Add it to .env and restart."})
        await ws.close()
        return

    ws_user = auth.get_ws_user(ws, token)
    rate_key = ws_user.uid if ws_user else (ws.client.host if ws.client else "unknown")
    try:
        auth.call_limiter.check(rate_key)
    except HTTPException as exc:
        await ws.send_json({"type": "error", "message": exc.detail})
        await ws.close()
        return

    custom_sc = None
    if scenario in SCENARIOS:
        sc_key = scenario
        sc_name = SCENARIOS[scenario]["name"]
    else:
        custom_sc = repo.get_custom_scenario(scenario)
        if custom_sc:
            sc_key = scenario
            sc_name = custom_sc["name"]
        else:
            sc_key = "digital_arrest"
            sc_name = SCENARIOS["digital_arrest"]["name"]

    lang_key = lang if lang in director.LANG else "hinglish"
    diff_key = difficulty if difficulty in director.DIFF else "beginner"

    sid = uuid.uuid4().hex[:12]
    t0 = time.time()
    segs: list[dict] = []
    cur = {"who": None, "text": "", "t": 0.0}
    stop = asyncio.Event()
    state = {"warned": False, "ending": False, "fatal_err": None, "model": None}

    def flush() -> None:
        if cur["text"].strip():
            segs.append({"speaker": cur["who"], "text": cur["text"].strip(), "t_seconds": round(max(0.0, cur["t"]), 1)})
        cur.update(who=None, text="")

    def add(who: str, text: str) -> None:
        if cur["who"] != who:
            flush()
            cur.update(who=who, t=time.time() - t0)
        cur["text"] += text

    user_name = (ws_user.name if ws_user and ws_user.name else "") or player.strip()[:40]
    voice_name = (custom_sc.get("voice") if custom_sc else SCENARIOS[sc_key].get("voice")) or config.VOICE
    cfg = director.build_live_config(
        sc_key,
        lang_key,
        diff_key,
        voice_name,
        custom_scenario=custom_sc,
        user_name=user_name,
    )
    cm = session = None
    err = None
    for model_name in config.LIVE_MODELS:
        try:
            cm = active_client.aio.live.connect(model=model_name, config=cfg)
            session = await cm.__aenter__()
            state["model"] = model_name
            break
        except Exception as exc:
            err = exc
            cm = None
            config.log_event(logger, 30, "live_connect_failed", sid=sid, model=model_name, error=type(exc).__name__)

    if session is None:
        await ws.send_json({"type": "error", "message": f"Could not open Gemini Live session: {str(err)[:200]}"})
        await ws.close()
        return

    t0 = time.time()
    config.log_event(logger, 20, "live_call_started", sid=sid, scenario=sc_key, lang=lang_key, difficulty=diff_key, model=state["model"])
    await ws.send_json({"type": "ready", "session_id": sid, "model": state["model"]})

    async def up() -> None:
        try:
            while not stop.is_set():
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    await session.send_realtime_input(
                        audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000")
                    )
                elif msg.get("text"):
                    payload = json.loads(msg["text"])
                    if payload.get("type") == "end":
                        state["ending"] = True
                        break
        except Exception as exc:
            config.log_event(logger, 30, "ws_upstream_closed", sid=sid, error=type(exc).__name__)
        finally:
            stop.set()

    async def later(sec: float) -> None:
        await asyncio.sleep(sec)
        stop.set()

    async def down() -> None:
        try:
            # Trigger the caller to speak first with an explicit turn_complete signal.
            greet_prompt = (
                f"[Call connected. Address the user naturally as {user_name}. Begin the call in character.]"
                if user_name
                else "[Call connected. Begin the call in character.]"
            )
            try:
                await session.send_client_content(
                    turns=[types.Content(role="user", parts=[types.Part(text=greet_prompt)])],
                    turn_complete=True,
                )
            except Exception:
                await session.send_realtime_input(text=greet_prompt)

            while not stop.is_set():
                got = False
                async for msg in session.receive():
                    got = True
                    sc = getattr(msg, "server_content", None)
                    if sc:
                        if getattr(sc, "interrupted", False):
                            await ws.send_json({"type": "interrupted"})
                        in_tr = getattr(sc, "input_transcription", None)
                        if in_tr and getattr(in_tr, "text", None):
                            t = in_tr.text
                            add("user", t)
                            await ws.send_json({"type": "t", "who": "user", "text": t})
                            if director.risky(cur["text"]) and not state["warned"]:
                                state["warned"] = True
                                await ws.send_json({"type": "warn"})
                                await session.send_realtime_input(
                                    text="[SYSTEM: the user may be sharing real sensitive numbers. Interrupt now, say this is a simulation, then call end_simulation.]"
                                )
                        out_tr = getattr(sc, "output_transcription", None)
                        if out_tr and getattr(out_tr, "text", None):
                            t = out_tr.text
                            add("scammer", t)
                            await ws.send_json({"type": "t", "who": "scammer", "text": t})
                        model_turn = getattr(sc, "model_turn", None)
                        if model_turn:
                            for p in model_turn.parts or []:
                                inline = getattr(p, "inline_data", None)
                                if inline and getattr(inline, "data", None):
                                    await ws.send_bytes(inline.data)
                    tool_call = getattr(msg, "tool_call", None)
                    if tool_call:
                        user_turn_count = sum(1 for x in segs if x.get("speaker") == "user") + (
                            1 if cur.get("who") == "user" and cur.get("text", "").strip() else 0
                        )
                        elapsed = time.time() - t0
                        allow_end = state["warned"] or (user_turn_count >= 4) or (elapsed >= 90)
                        if allow_end:
                            responses = [
                                types.FunctionResponse(id=fc.id, name=fc.name, response={"ok": True})
                                for fc in tool_call.function_calls
                            ]
                            await session.send_tool_response(function_responses=responses)
                            if not state["ending"]:
                                state["ending"] = True
                                asyncio.create_task(later(5))
                        else:
                            config.log_event(
                                logger,
                                20,
                                "live_early_end_blocked",
                                sid=sid,
                                user_turns=user_turn_count,
                                elapsed=round(elapsed, 1),
                            )
                            responses = [
                                types.FunctionResponse(
                                    id=fc.id,
                                    name=fc.name,
                                    response={
                                        "ok": False,
                                        "instruction": "Too early to end the call. Stay in character, continue conversing naturally, and counter their doubts.",
                                    },
                                )
                                for fc in tool_call.function_calls
                            ]
                            await session.send_tool_response(function_responses=responses)
                    if getattr(msg, "go_away", None):
                        config.log_event(logger, 30, "live_go_away", sid=sid)
                        if not state["ending"]:
                            state["ending"] = True
                            asyncio.create_task(later(3))
                if not got:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not state["ending"]:
                state["fatal_err"] = str(exc)[:200]
                config.log_event(logger, 40, "live_downstream_error", sid=sid, error=type(exc).__name__)
        finally:
            stop.set()

    tasks = [asyncio.create_task(fn()) for fn in (up, down)]
    await stop.wait()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    flush()
    dur = round(time.time() - t0, 1)
    try:
        await cm.__aexit__(None, None, None)
    except Exception:
        pass

    valid_challenge = None
    if challenge:
        ch = repo.get_challenge(challenge)
        if ch and (not ch.get("expires_at") or ch["expires_at"] > time.time()):
            valid_challenge = challenge

    user_turns = sum(1 for x in segs if x.get("speaker") == "user")
    initial_status = "pending" if user_turns >= 2 else "too_short"

    repo.save_session(
        {
            "id": sid,
            "created": time.time(),
            "scenario": sc_key,
            "scenario_name": sc_name,
            "lang": lang_key,
            "difficulty": diff_key,
            "duration": dur,
            "transcript": segs,
            "analysis": None,
            "challenge": valid_challenge,
            "player": player.strip()[:40] or None,
            "share": bool(share),
            "uid": ws_user.uid if ws_user else None,
            "analysis_status": initial_status,
        }
    )

    if initial_status == "pending":
        referee.schedule_background_analysis(sid, gemini_client=active_client, repository=repo)

    config.log_event(
        logger,
        20,
        "live_call_ended",
        sid=sid,
        duration=dur,
        segments=len(segs),
        status=initial_status,
        had_error=bool(state["fatal_err"]),
    )

    try:
        if state["fatal_err"] and not segs:
            await ws.send_json({"type": "error", "message": f"Live call interrupted: {state['fatal_err']}"})
        else:
            await ws.send_json(
                {
                    "type": "ended",
                    "session_id": sid,
                    "duration": dur,
                    "analysis_status": initial_status,
                    "warning": state["fatal_err"],
                }
            )
        await ws.close()
    except Exception:
        pass
