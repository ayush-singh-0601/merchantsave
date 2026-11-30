import asyncio
import json
import math
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select

from .config import Settings, get_settings
from .conversation import Conversation
from .db import Database
from .models import (Action, CallEvent, CallSession, ContactPreference,
                     LatencyEvent, Merchant, new_id, now)
from .policy_engine import digest, event, profile
from .schemas import AgentEvent, AgentObservation, CreateSession, EndInput, MetricInput, SpokenConfirmation
from .seed import seed


def event_json(e):
    return {"id": e.id, "timestamp": e.timestamp, "type": e.event_type, "actor": e.actor,
            "payload": e.payload, "correlation_id": e.correlation_id}


def session_json(db, session, include_events=True):
    return {"id": session.id, "merchant_id": session.merchant_id, "device_id": session.device_id,
            "merchant": profile(db, session.merchant_id), "mode": session.mode, "language": session.language,
            "state": session.state, "outcome": session.outcome, "reason": session.reason,
            "verified": session.verified, "consent": session.consent,
            "offers_presented": session.offers_presented, "pending": session.pending, "revision": session.revision,
            "started_at": session.started_at, "ended_at": session.ended_at,
            "handoff_summary": session.context.get("handoff_summary"),
            "events": [event_json(e) for e in db.scalars(select(CallEvent).where(CallEvent.session_id == session.id)
                       .order_by(CallEvent.id))] if include_events else []}


def aggregate_metrics(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row.metric_name, []).append(row.value_ms)
    aggregate = {}
    for name, values in groups.items():
        values.sort()
        def percentile(p):
            position = (len(values) - 1) * p
            left, right = math.floor(position), math.ceil(position)
            return round(values[left] + (values[right] - values[left]) * (position - left), 2)
        aggregate[name] = {"count": len(values), "p50": percentile(0.5), "p95": percentile(0.95),
                           "max": round(max(values), 2)}
    return {"aggregates": aggregate, "samples": [
        {"id": r.id, "turn_id": r.turn_id, "metric_name": r.metric_name, "value_ms": round(r.value_ms, 2),
         "measurement_method": r.measurement_method, "timestamp": r.timestamp} for r in rows]}


def create_app(settings: Settings | None = None, database: Database | None = None):
    settings = settings or get_settings()
    database = database or Database(settings.database_url)
    conversation = Conversation(settings)

    @asynccontextmanager
    async def lifespan(_):
        database.migrate()
        if settings.demo_mode:
            with database.transaction() as db:
                seed(db)
        yield
        database.engine.dispose()

    app = FastAPI(title="MerchantSave", version="0.1.0", lifespan=lifespan,
                  docs_url="/docs" if settings.app_env == "development" else None, redoc_url=None)
    app.state.database = database
    app.state.settings = settings
    app.state.worker_last_seen = 0.0

    @app.exception_handler(HTTPException)
    async def error_response(_, exc):
        return JSONResponse(status_code=exc.status_code, content={"error": {"message": exc.detail, "status": exc.status_code}})

    @app.middleware("http")
    async def origin_guard(request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in {settings.web_origin, "http://127.0.0.1:3000"}:
            return JSONResponse(status_code=403, content={"error": {"message": "Origin is not allowed"}})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def service(x_service_key: str = Header(default="")):
        if not settings.service_api_key or not secrets.compare_digest(x_service_key, settings.service_api_key):
            raise HTTPException(401, "Server authorization required")

    def agent(x_agent_key: str = Header(default=""), _=Depends(service)):
        if not settings.agent_api_key or not secrets.compare_digest(x_agent_key, settings.agent_api_key):
            raise HTTPException(401, "Voice-worker authorization required")

    def authorized_session(db, session_id, authorization):
        session = db.get(CallSession, session_id)
        if not session:
            raise HTTPException(404, "Session not found")
        token = authorization.removeprefix("Bearer ")
        if not secrets.compare_digest(session.token_hash, digest(token)):
            raise HTTPException(403, "This session requires its own access token")
        return session

    def worker_session(db, session_id):
        session = db.get(CallSession, session_id)
        if not session or session.mode != "voice":
            raise HTTPException(404, "Voice session not found")
        return session

    @app.get("/health")
    def health():
        return {"status": "ok", "demo": settings.demo_mode, "voice": settings.voice_readiness() | {
            "worker_online": time.monotonic() - app.state.worker_last_seen < 40},
            "limits": {"max_call_minutes": settings.max_call_minutes,
                       "max_daily_voice_minutes": settings.max_daily_voice_minutes}, "recording_enabled": False}

    @app.get("/api/merchants", dependencies=[Depends(service)])
    def merchants():
        with database.transaction() as db:
            return [profile(db, m.id) for m in db.scalars(select(Merchant).where(Merchant.fixture.is_(False)).order_by(Merchant.id))]

    @app.get("/api/merchants/{merchant_id}", dependencies=[Depends(service)])
    def get_merchant(merchant_id: str):
        with database.transaction() as db:
            return profile(db, merchant_id)

    @app.get("/api/merchants/{merchant_id}/offers", dependencies=[Depends(service)])
    def get_offers(merchant_id: str, reason: str = "price", device_id: str | None = None):
        with database.transaction() as db:
            merchant = profile(db, merchant_id)
            device_id = device_id or (merchant["devices"][0]["id"] if len(merchant["devices"]) == 1 else None)
            return []  # Retention has no financial offers or plan concessions.

    @app.post("/api/sessions", dependencies=[Depends(service)])
    def start_session(body: CreateSession):
        with database.transaction() as db:
            merchant = db.get(Merchant, body.merchant_id)
            if not merchant:
                raise HTTPException(404, "Merchant not found")
            pref = db.get(ContactPreference, merchant.id)
            if not merchant.contact_allowed or (pref and pref.do_not_call):
                raise HTTPException(403, "Merchant opted out: no new contact session is allowed")
            devices = profile(db, merchant.id)["devices"]
            device_id = body.device_id
            if device_id and device_id not in {d["id"] for d in devices}:
                raise HTTPException(422, "Device does not belong to the merchant")
            if not device_id and len(devices) == 1:
                device_id = devices[0]["id"]
            if body.mode == "voice":
                readiness = settings.voice_readiness()
                if not readiness["configured"]:
                    raise HTTPException(503, readiness["message"])
                if settings.require_call_consent and not body.media_consent:
                    raise HTTPException(403, "Explicit microphone/provider consent is required before a voice session")
                if time.monotonic() - app.state.worker_last_seen >= 40:
                    raise HTTPException(503, "Voice is temporarily unavailable. Please wait a moment and try again.")
                today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
                calls = list(db.scalars(select(CallSession).where(CallSession.mode == "voice", CallSession.started_at >= today)))
                used = sum((datetime.fromisoformat(c.ended_at or now()) - datetime.fromisoformat(c.started_at)).total_seconds() / 60 for c in calls)
                reserved = sum(settings.max_call_minutes for c in calls if not c.ended_at)
                if used + reserved + settings.max_call_minutes > settings.max_daily_voice_minutes:
                    raise HTTPException(429, "Daily voice allowance reached. Try again tomorrow.")
            token = secrets.token_urlsafe(32)
            session = CallSession(id=new_id("SESSION"), merchant_id=merchant.id, device_id=device_id,
                                  mode=body.mode, language=body.language, token_hash=digest(token), context={})
            db.add(session)
            db.flush()
            greeting = conversation.greeting(db, session)
            # Policy guidance is not a voice transcript. It is returned directly to the worker.
            session.context = {**session.context, "greeting": greeting["reply"]}
            if body.mode == "voice":
                event(db, session, "media_consent", "merchant", {"consented": body.media_consent,
                      "providers": ["LiveKit", "Gemini"], "recording_enabled": False})
            event(db, session, "status", "backend", {"status": "ready", "mode": body.mode, "is_demo": True})
            return {**session_json(db, session), "token": token}

    @app.get("/api/sessions/{session_id}", dependencies=[Depends(service)])
    def get_session(session_id: str, authorization: str = Header(default="")):
        with database.transaction() as db:
            return session_json(db, authorized_session(db, session_id, authorization))

    @app.post("/api/sessions/{session_id}/end", dependencies=[Depends(service)])
    async def end_session(session_id: str, body: EndInput, authorization: str = Header(default="")):
        with database.transaction() as db:
            session = authorized_session(db, session_id, authorization)
            if not session.ended_at:
                outcome = session.outcome or ("UNRESOLVED_TECHNICAL_ERROR" if body.reason == "provider_error" else "MERCHANT_UNAVAILABLE")
                conversation.finish(db, session, "Session ended.", outcome)
                event(db, session, "session_ended", "browser", {"reason": body.reason})
            result = session_json(db, session)
        if result["mode"] == "voice" and settings.voice_readiness()["configured"]:
            try:
                from livekit import api
                async with api.LiveKitAPI(settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret) as lk:
                    await lk.room.delete_room(api.DeleteRoomRequest(room=session_id))
            except Exception as error:
                # Media cleanup in the browser/worker still executes; do not claim provider cleanup succeeded.
                # The worker may already have deleted the room during normal disconnect.
                if getattr(error, "code", None) != "not_found":
                    with database.transaction() as db:
                        event(db, db.get(CallSession, session_id), "provider_error", "backend", {"message": "Room cleanup could not be verified"})
        return result

    @app.get("/api/sessions/{session_id}/metrics", dependencies=[Depends(service)])
    def metrics(session_id: str, authorization: str = Header(default="")):
        with database.transaction() as db:
            authorized_session(db, session_id, authorization)
            return aggregate_metrics(list(db.scalars(select(LatencyEvent).where(LatencyEvent.session_id == session_id))))

    @app.post("/api/sessions/{session_id}/metrics", dependencies=[Depends(service)])
    def add_metric(session_id: str, body: MetricInput, authorization: str = Header(default="")):
        with database.transaction() as db:
            session = authorized_session(db, session_id, authorization)
            if session.mode != "voice":
                raise HTTPException(422, "An active voice session is required for audio metrics")
            existing = db.scalar(select(LatencyEvent).where(LatencyEvent.session_id == session_id,
                                LatencyEvent.turn_id == body.turn_id, LatencyEvent.metric_name == body.metric_name))
            if not existing:
                db.add(LatencyEvent(session_id=session_id, **body.model_dump()))
            return {"status": "recorded", "client_reported": True}

    @app.get("/api/sessions/{session_id}/events", dependencies=[Depends(service)])
    async def stream_events(session_id: str, request: Request, after: int = 0, authorization: str = Header(default="")):
        with database.factory() as db:
            authorized_session(db, session_id, authorization)
        async def stream():
            cursor = after
            while not await request.is_disconnected():
                with database.factory() as db:
                    rows = list(db.scalars(select(CallEvent).where(CallEvent.session_id == session_id,
                                          CallEvent.id > cursor).order_by(CallEvent.id)))
                    ended = db.get(CallSession, session_id)
                    is_ended = not ended or bool(ended.ended_at)
                for row in rows:
                    cursor = row.id
                    yield f"id: {row.id}\ndata: {json.dumps(event_json(row), ensure_ascii=False)}\n\n"
                if is_ended:
                    yield "event: closed\ndata: {}\n\n"
                    break
                if not rows:
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.08)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.get("/api/outcomes", dependencies=[Depends(service)])
    def outcomes():
        with database.transaction() as db:
            sessions = list(db.scalars(select(CallSession).where(CallSession.mode == "voice").order_by(CallSession.started_at.desc()).limit(200)))
            counts = {}
            for s in sessions:
                if s.outcome:
                    counts[s.outcome] = counts.get(s.outcome, 0) + 1
            return {"sessions": [session_json(db, s, False) for s in sessions], "counts": counts,
                    "metrics": aggregate_metrics(list(db.scalars(select(LatencyEvent).join(CallSession).where(CallSession.mode == "voice"))))}

    @app.get("/api/outcomes/{session_id}/export", dependencies=[Depends(service)])
    def export(session_id: str):
        # Operator-only route via same-origin server proxy; session capabilities are for the call controls.
        with database.transaction() as db:
            session = db.get(CallSession, session_id)
            if not session:
                raise HTTPException(404, "Session not found")
            return {"is_demo": True, "session": session_json(db, session),
                    "actions": [a.result for a in db.scalars(select(Action).where(Action.session_id == session_id))],
                    "metrics": aggregate_metrics(list(db.scalars(select(LatencyEvent).where(LatencyEvent.session_id == session_id))))}

    @app.post("/api/sessions/{session_id}/voice", dependencies=[Depends(service)])
    async def voice_connection(session_id: str, authorization: str = Header(default="")):
        with database.transaction() as db:
            session = authorized_session(db, session_id, authorization)
            if session.mode != "voice" or session.ended_at:
                raise HTTPException(409, "An active voice session is required")
            dispatched = session.context.get("dispatched", False)
            if not dispatched:
                # Claim dispatch in the serialized transaction; browser remounts cannot spawn a second agent.
                session.context = {**session.context, "dispatched": True}
        try:
            from livekit import api
            if not dispatched:
                async with api.LiveKitAPI(settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret) as lk:
                    await lk.room.create_room(api.CreateRoomRequest(name=session_id, empty_timeout=60, max_participants=2))
                    await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
                        agent_name="merchantsave", room=session_id, metadata=json.dumps({"session_id": session_id})))
            token = api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret).with_identity(f"merchant-{session_id}") \
                .with_name("Demo merchant").with_ttl(timedelta(minutes=settings.max_call_minutes + 2)) \
                .with_grants(api.VideoGrants(room_join=True, room=session_id, can_publish=True,
                                             can_subscribe=True, can_publish_data=True)).to_jwt()
            return {"url": settings.livekit_public_url or settings.livekit_url,
                    "token": token, "room": session_id}
        except Exception:
            with database.transaction() as db:
                session = db.get(CallSession, session_id)
                conversation.finish(db, session, "Provider connection failed.", "UNRESOLVED_TECHNICAL_ERROR")
                event(db, session, "provider_error", "backend", {"message": "LiveKit dispatch failed; check credentials and worker"})
            raise HTTPException(503, "LiveKit connection failed. Check configuration; no live conversation was started.")

    @app.post("/internal/worker/heartbeat", dependencies=[Depends(agent)])
    def heartbeat():
        app.state.worker_last_seen = time.monotonic()
        return {"status": "ok"}

    @app.get("/internal/sessions/{session_id}", dependencies=[Depends(agent)])
    def worker_get(session_id: str):
        with database.transaction() as db:
            session = worker_session(db, session_id)
            return session_json(db, session) | {"greeting": session.context.get("greeting", "")}

    @app.post("/internal/sessions/{session_id}/observe", dependencies=[Depends(agent)])
    def observe(session_id: str, body: AgentObservation):
        with database.transaction() as db:
            session = worker_session(db, session_id)
            return conversation.process(db, session, body.text, body.turn_id)

    @app.post("/internal/sessions/{session_id}/delivery", dependencies=[Depends(agent)])
    def spoken_confirmation(session_id: str, body: SpokenConfirmation):
        with database.transaction() as db:
            session = worker_session(db, session_id)
            contract = conversation.delivery_contract(session)
            if not contract or body.kind != contract["kind"] or body.nonce != contract["nonce"]:
                return {"accepted": False, "reason": "superseded_confirmation"}
            latest = db.scalar(select(CallEvent).where(CallEvent.session_id == session_id,
                                CallEvent.event_type == "turn_completed").order_by(CallEvent.id.desc()))
            if not latest or latest.correlation_id != body.turn_id:
                return {"accepted": False, "reason": "superseded_turn"}
            session.context = {**session.context, "delivered_confirmation": body.model_dump()}
            event(db, session, "confirmation_spoken", "voice_agent", {"kind": body.kind,
                  "speech_id": body.speech_id, "turn_id": body.turn_id})
            return {"accepted": True}

    @app.post("/internal/sessions/{session_id}/events", dependencies=[Depends(agent)])
    def worker_event(session_id: str, body: AgentEvent):
        from .policy_engine import sanitize
        from .conversation import classify
        with database.transaction() as db:
            session = worker_session(db, session_id)
            payload = {k: sanitize(v) if isinstance(v, str) else v for k, v in body.payload.items()}
            if body.event_type == "reply_spoken":
                turn = db.scalar(select(CallEvent).where(CallEvent.session_id == session_id,
                    CallEvent.event_type == "turn_completed", CallEvent.correlation_id == body.payload.get("turn_id")))
                angle = ((turn.payload.get("retention") or {}).get("dialogue") or {}).get("angle") if turn else None
                spoken = session.context.get("retention_topics_delivered", [])
                if angle and angle not in spoken:
                    session.context = {**session.context, "retention_topics_delivered": [*spoken, angle]}
            if body.event_type in {"transcript", "transcript_partial"}:
                payload["source"] = "live_audio_transcription"
                payload["language"] = session.language
                if body.event_type == "transcript_partial" and classify(payload.get("text", "")) == "secret":
                    payload["text"] = "[sensitive content omitted]"
                if not settings.store_transcripts:
                    payload["text"] = "[transcript storage disabled]"
            event(db, session, body.event_type, "merchant" if body.event_type == "transcript_partial" else "voice_agent", payload)
            if body.event_type == "provider_error" and not session.ended_at:
                conversation.finish(db, session, "Voice provider failed.", "UNRESOLVED_TECHNICAL_ERROR")
            return {"status": "recorded"}

    @app.post("/internal/sessions/{session_id}/end", dependencies=[Depends(agent)])
    def worker_end(session_id: str, body: EndInput):
        with database.transaction() as db:
            session = worker_session(db, session_id)
            if not session.ended_at:
                conversation.finish(db, session, "Voice session ended.", session.outcome or (
                    "UNRESOLVED_TECHNICAL_ERROR" if body.reason == "provider_error" else "MERCHANT_UNAVAILABLE"))
                event(db, session, "session_ended", "voice_agent", {"reason": body.reason})
            return {"status": "ended"}

    @app.post("/internal/sessions/{session_id}/metrics", dependencies=[Depends(agent)])
    def worker_metric(session_id: str, body: MetricInput):
        with database.transaction() as db:
            worker_session(db, session_id)
            db.add(LatencyEvent(session_id=session_id, **body.model_dump()))
            return {"status": "recorded"}

    return app


app = create_app()
