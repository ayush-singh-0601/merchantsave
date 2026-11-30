import asyncio
import json
import logging
import os
import re
import threading
import time

import httpx
from livekit import rtc
from google.genai import types
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, RunContext, TurnHandlingOptions, cli, function_tool, room_io
from livekit.plugins import google

from services.backend.app.config import get_settings
from services.backend.app.models import new_id

from .backend import BackendClient
from .delivery import contract_allows
from .instructions import SYSTEM_PROMPT

logger = logging.getLogger("merchantsave.voice")
# Docker keeps one process warm instead of allocating one per detected host CPU.
# Local development retains the SDK defaults when the variable is unset.
worker_options = (
    {"num_idle_processes": int(os.environ["VOICE_IDLE_PROCESSES"])}
    if "VOICE_IDLE_PROCESSES" in os.environ else {}
)
server = AgentServer(**worker_options)


class MerchantAgent(Agent):
    def __init__(self, backend, language):
        super().__init__(instructions=SYSTEM_PROMPT + f"\nInitial merchant language: {language}.")
        self.backend = backend
        self.language = language
        self.guidance = None
        self.turns = {}
        self.active_turn = None
        self.turn_arrived = asyncio.Event()
        self.ending = False
        self.served_turns = set()
        self.speech_turns = {}
        self.completed_replies = set()
        self.audio_started_speeches = set()
        self.turn_transcripts = {}
        self.guided_speeches = set()
        self.manual_speeches = set()
        self.suppressed_speeches = set()
        self.pending_tool_reply = None
        self.speech_contracts = {}
        self.contract_checks = {}
        self.last_input_at = 0.0

    def begin_turn(self, turn_id):
        if turn_id not in self.turns:
            self.turns[turn_id] = asyncio.get_running_loop().create_future()
            self.active_turn = turn_id
            self.pending_tool_reply = None
            self.ending = False
            self.turn_arrived.set()
        return self.turns[turn_id]

    def publish_guidance(self, turn_id, guidance):
        self.guidance = guidance
        if turn_id == self.active_turn:
            self.ending = guidance.get("end_after_reply", False)
        future = self.turns.get(turn_id)
        if future is None:
            future = self.begin_turn(turn_id)
        if not future.done():
            future.set_result(guidance)

    def authorize_speech(self, turn_id, speech):
        if speech:
            self.speech_turns[speech.id] = turn_id or "clarification"
            self.guided_speeches.add(speech.id)
            future = self.turns.get(turn_id)
            if future and future.done() and not future.cancelled():
                contract = future.result().get("delivery_contract")
                if contract:
                    self.speech_contracts[speech.id] = dict(contract)
                    self.contract_checks.setdefault(speech.id, asyncio.get_running_loop().create_future())

    def accept_tool_reply(self, speech):
        # Gemini's automatic tool reply has a NEW SpeechHandle. Authorization of
        # the tool-call handle alone cannot authorize its spoken continuation.
        pending = self.pending_tool_reply
        self.pending_tool_reply = None
        if pending is None:
            return
        turn_id = pending[0]
        if turn_id == self.active_turn and turn_id not in self.completed_replies:
            self.authorize_speech(turn_id, speech)
            logger.info("Authorized tool-reply speech %s for turn %s", speech.id, turn_id)

    def reply_is_authorized(self, speech):
        if not speech:
            return False
        authorized = speech.id in self.guided_speeches or speech.id in self.manual_speeches
        if not authorized and speech.id not in self.suppressed_speeches:
            self.suppressed_speeches.add(speech.id)
            logger.warning("Withholding response %s that skipped verified workflow guidance", speech.id)
        return authorized

    def realtime_audio_output_node(self, audio, model_settings):
        # Capture the stream's own handle before asynchronous forwarding starts.
        # Session.current_speech can change while its audio/captions are draining.
        speech = self.session.current_speech
        # Consume an unverified draft without playing it. The provider can still
        # finalize its input transcript, allowing one corrected, verified response.
        async def forward():
            buffered = []
            async for frame in audio:
                if self.reply_is_authorized(speech):
                    if speech.id in self.speech_contracts:
                        buffered.append(frame)
                    else:
                        self.audio_started_speeches.add(speech.id)
                        yield frame
            if buffered:
                check = self.contract_checks[speech.id]
                try:
                    allowed = await asyncio.wait_for(asyncio.shield(check), timeout=2)
                except TimeoutError:
                    if not check.done():
                        check.set_result(False)
                    allowed = False
                if allowed:
                    for frame in buffered:
                        self.audio_started_speeches.add(speech.id)
                        yield frame
                else:
                    self.suppressed_speeches.add(speech.id)
                    logger.warning("Withheld mismatched business confirmation %s", speech.id)
        return forward()

    def transcription_node(self, text, model_settings):
        speech = self.session.current_speech
        async def forward():
            buffered = []
            async for chunk in text:
                if self.reply_is_authorized(speech):
                    if speech.id in self.speech_contracts:
                        buffered.append(chunk)
                    else:
                        yield chunk
            if speech and speech.id in self.speech_contracts:
                allowed = contract_allows("".join(buffered), self.speech_contracts[speech.id])
                check = self.contract_checks[speech.id]
                if not check.done():
                    check.set_result(allowed)
                if check.result():
                    for chunk in buffered:
                        yield chunk
        return forward()

    @function_tool
    async def get_workflow_guidance(self, context: RunContext) -> dict:
        """Get verified facts and the next conversation goal for this audio turn. Phrase them naturally."""
        try:
            await asyncio.wait_for(self.turn_arrived.wait(), timeout=2)
            turn_id = self.active_turn
            if turn_id is None:
                return {"status": "superseded", "next_step": "stay_silent", "language": self.language}
            guidance = await asyncio.wait_for(asyncio.shield(self.turns[turn_id]), timeout=6)
            if self.active_turn != turn_id:
                return {"status": "superseded", "next_step": "stay_silent", "language": self.language}
            self.language = guidance.get("language", self.language)
            self.served_turns.add(turn_id)
            if guidance.get("next_step") == "stay_silent":
                return {"status": "discarded", "next_step": "stay_silent", "language": self.language}
            self.authorize_speech(turn_id, context.speech_handle)
            self.pending_tool_reply = (turn_id,)
            logger.info("Verified workflow guidance used for turn %s (%s)", turn_id, guidance.get("state"))
            pending = guidance.get("pending")
            contract = guidance.get("delivery_contract")
            return {"backend_context": guidance.get("reply"), "language": self.language,
                    "delivery_contract": {k: v for k, v in contract.items() if k not in {"nonce", "device_id"}} if contract else None,
                    "merchant_words": self.turn_transcripts.get(turn_id),
                    "pending_action": {key: value for key, value in pending.items()
                                       if key not in {"nonce", "prompt", "device_id"}} if pending else None,
                    **{key: guidance.get(key) for key in
                       ("state", "outcome", "end_after_reply", "verified", "consent", "next_step", "retention",
                        "conversation_goal", "cancellation_requested", "action_status")},
                    "delivery": "Summarize the verified result and close; ask no further question." if guidance.get("end_after_reply") else
                        "Answer the latest merchant words in your own words, following conversation_goal. Use relevant verified facts to make a strong case for keeping it when retention is enabled. Ask one question only when needed; do not recite backend_context or claim a pending action is done."}
        except TimeoutError:
            self.authorize_speech(self.active_turn, context.speech_handle)
            self.pending_tool_reply = (self.active_turn,)
            return {"status": "needs_repeat", "language": self.language,
                    "next_step": "Ask briefly for the last unclear words, in the merchant's language. Do not reuse an earlier reply."}


def thinking_config(model):
    if "gemini-3.8" in model:
        return None
    if "gemini-3.1" in model:
        return types.ThinkingConfig(include_thoughts=False, thinking_level="minimal")
    return types.ThinkingConfig(include_thoughts=False, thinking_budget=0)


def playback_echo(text, recent):
    """Suppress exact recent speaker leakage, never a short merchant yes/no or a new instruction."""
    normalized = re.sub(r"[\W_]+", "", text.casefold())
    if len(normalized) < 20:
        return False
    return any(time.monotonic() - spoken_at < 12 and
               normalized == re.sub(r"[\W_]+", "", spoken.casefold()) for spoken_at, spoken in recent)


def spoken_words(text):
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", text).strip()
    return any(char.isalnum() for char in text) and not re.fullmatch(
        r"(?:um+|uh+|h+m+|हम्म)[.!।\s]*", text, re.I)


async def process_final_transcript(backend, agent, transcript, turn_id):
    """Only final transcribed audio can enter the mutating policy workflow."""
    guidance = await backend.observe(transcript, turn_id)
    # Gemini's tool-call boundary finalizes its input transcript. Resolve the waiting tool
    # with this result instead of starting a second generation (which created the filler loop).
    agent.publish_guidance(turn_id, guidance)
    return guidance


@server.rtc_session(agent_name="merchantsave")
async def merchant_session(ctx: JobContext):
    settings = get_settings()
    metadata = json.loads(ctx.job.metadata or "{}")
    session_id = metadata.get("session_id")
    # The RTC room is not connected yet; its name is empty until ctx.connect().
    if not session_id or session_id != ctx.job.room.name:
        ctx.shutdown("Invalid session binding")
        return
    backend = BackendClient(settings, session_id)
    initial = await backend.request("GET")
    if initial["ended_at"]:
        await backend.close()
        ctx.shutdown("Session ended")
        return
    agent = MerchantAgent(backend, initial["language"])
    model_options = {}
    if config := thinking_config(settings.gemini_model):
        model_options["thinking_config"] = config
    voice = AgentSession(llm=google.realtime.RealtimeModel(
        model=settings.gemini_model, api_key=settings.google_api_key, voice="Puck",
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        **model_options, max_output_tokens=1536, temperature=0.8,
        tool_behavior=types.Behavior.BLOCKING,
        realtime_input_config=types.RealtimeInputConfig(
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            automatic_activity_detection=types.AutomaticActivityDetection(
                silence_duration_ms=settings.voice_end_silence_ms, prefix_padding_ms=200,
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW))),
        turn_handling=TurnHandlingOptions(turn_detection="realtime_llm",
            interruption={"enabled": True, "discard_audio_if_uninterruptible": False}), user_away_timeout=45)
    tasks = set()
    final_lock = asyncio.Lock()
    seen_turns = set()
    current_turn = "greeting"
    away_checks = 0
    last_speech = None
    close_requested = False
    partial_sent_at = {}
    recent_spoken = []
    recovery_started = set()
    session_closed = False

    def schedule(coroutine):
        task = asyncio.create_task(coroutine)
        tasks.add(task)
        def done(t):
            tasks.discard(t)
            if not t.cancelled() and t.exception():
                logger.error("Voice lifecycle task failed: %s", type(t.exception()).__name__)
        task.add_done_callback(done)
        return task

    async def final_input(ev):
        nonlocal current_turn, away_checks
        if not ev.is_final or not spoken_words(ev.transcript):
            return
        turn_id = ev.item_id or new_id("VOICE-TURN")
        if playback_echo(ev.transcript, recent_spoken):
            agent.publish_guidance(turn_id, {"reply": "This was speaker playback, not a new merchant request.",
                "language": agent.language, "next_step": "stay_silent", "end_after_reply": False})
            await backend.event("transcript_partial", {"text": ev.transcript, "turn_id": turn_id,
                                                       "discarded": True, "is_final": True})
            return
        if turn_id in seen_turns:
            return
        seen_turns.add(turn_id)
        current_turn = turn_id
        away_checks = 0
        agent.begin_turn(turn_id)
        agent.turn_transcripts[turn_id] = ev.transcript
        async with final_lock:
            try:
                guidance = await process_final_transcript(backend, agent, ev.transcript, turn_id)
                if guidance.get("next_step") != "stay_silent":
                    schedule(recover_unanswered_turn(turn_id, guidance))
            except Exception:
                await backend.event("provider_error", {"message": "Voice workflow could not be verified. No completion is claimed."})
                voice.shutdown(drain=False)
                ctx.shutdown("Workflow failure")

    @voice.on("user_input_transcribed")
    def on_transcript(ev):
        if not spoken_words(ev.transcript):
            return
        if playback_echo(ev.transcript, recent_spoken):
            if ev.is_final:
                schedule(final_input(ev))
            return
        agent.last_input_at = time.monotonic()
        # Gemini emulates tool_choice='none' at session scope. Restore it on actual
        # merchant speech so a greeting/check-in cannot disable subsequent workflow tools.
        agent.realtime_llm_session.update_options(tool_choice="auto")
        turn_id = ev.item_id or current_turn
        agent.begin_turn(turn_id)
        if not ev.is_final and time.monotonic() - partial_sent_at.get(turn_id, 0) > 0.08:
            partial_sent_at[turn_id] = time.monotonic()
            schedule(backend.event("transcript_partial", {"text": ev.transcript, "turn_id": turn_id,
                                                         "language": initial["language"], "is_final": False}))
        if ev.is_final:
            schedule(final_input(ev))

    @voice.on("speech_created")
    def on_speech(ev):
        nonlocal last_speech
        last_speech = ev.speech_handle
        if ev.user_initiated:
            agent.manual_speeches.add(last_speech.id)
            agent.pending_tool_reply = None
        else:
            agent.accept_tool_reply(last_speech)
        agent.speech_turns.setdefault(last_speech.id, agent.active_turn or "greeting")
        schedule(ctx.room.local_participant.set_attributes({"merchantsave.speech_id": last_speech.id}))
        schedule(restore_tools_after_speech(last_speech))

    async def restore_tools_after_speech(handle):
        nonlocal close_requested
        await handle
        reply_turn = agent.speech_turns.get(handle.id)
        if not handle.interrupted and handle.id in agent.audio_started_speeches:
            # Audio completion must not depend on a final caption arriving.
            agent.completed_replies.add(reply_turn)
            contract = agent.speech_contracts.get(handle.id)
            check = agent.contract_checks.get(handle.id)
            if contract and contract["kind"] != "resolution" and check and check.done() and check.result():
                try:
                    await backend.request("POST", "/delivery", {"kind": contract["kind"],
                        "nonce": contract["nonce"], "speech_id": handle.id, "turn_id": reply_turn})
                except httpx.HTTPError:
                    logger.warning("Spoken confirmation receipt could not be saved; the question must be repeated")
            try:
                await backend.event("reply_spoken", {"turn_id": reply_turn, "speech_id": handle.id})
            except httpx.HTTPError:
                logger.warning("Spoken reply audit could not be saved")
            if agent.ending and reply_turn == agent.active_turn and not close_requested:
                close_requested = True
                schedule(finish_after_playout(handle))
        elif handle.id in agent.suppressed_speeches:
            # A longer suppressed provider draft can outlast the initial recovery
            # watch. Its completion must still wake the latest unanswered turn.
            future = agent.turns.get(agent.active_turn)
            if future and future.done() and not future.cancelled():
                guidance = future.result()
                if guidance.get("next_step") != "stay_silent":
                    schedule(recover_unanswered_turn(agent.active_turn, guidance))
        try:
            agent.realtime_llm_session.update_options(tool_choice="auto")
        except RuntimeError:
            pass  # The agent has already detached during normal shutdown.

    async def recover_unanswered_turn(turn_id, guidance):
        # Leave normal streaming alone. Recover only after an unanswered generation
        # has finished or the session is idle; never repeat the policy mutation.
        handle = voice.current_speech or last_speech
        await asyncio.sleep(0.25 if handle and handle.id in agent.suppressed_speeches else 3)
        deadline = time.monotonic() + 20
        while True:
            if (agent.active_turn != turn_id or turn_id in agent.completed_replies
                    or turn_id in recovery_started or session_closed):
                return
            handle = voice.current_speech
            if handle and not handle.interrupted and handle.id in agent.audio_started_speeches:
                return  # A longer useful explanation is already being played.
            if (not handle or handle.done()) and voice.user_state != "speaking" and time.monotonic() - agent.last_input_at >= 1:
                break
            if time.monotonic() >= deadline:
                logger.warning("Reply still pending for turn %s; no parallel generation started", turn_id)
                return
            # A brief user-speech or playout state must not permanently abandon
            # this unanswered turn. A newer merchant turn still supersedes it.
            await asyncio.sleep(0.25)
        recovery_started.add(turn_id)
        logger.warning("Recovering missing spoken reply for turn %s using cached verified guidance", turn_id)
        pending = guidance.get("pending")
        context = {key: guidance.get(key) for key in
                   ("reply", "language", "conversation_goal", "action_status", "retention", "end_after_reply")}
        context["pending_action"] = {k: v for k, v in pending.items() if k not in {"nonce", "device_id"}} if pending else None
        contract = guidance.get("delivery_contract")
        if contract:
            context["required_text_to_speak"] = contract["prompt"]
        for _ in range(2):
            if agent.active_turn != turn_id or session_closed:
                return
            speech = voice.generate_reply(instructions=(
                "The latest merchant turn has no completed audible answer. Any previous unverified draft was "
                "NOT played. Answer once in the returned language using ONLY this cached workflow result. "
                "If required_text_to_speak is present, say ONLY that exact question or final result. Never substitute "
                "cancellation for a support ticket. Otherwise explain the relevant retention value fully, "
                "naturally and helpfully. Do not call tools, repeat the greeting, or execute an action. "
                + json.dumps(context, ensure_ascii=False)), tool_choice="none")
            agent.manual_speeches.add(speech.id)
            agent.authorize_speech(turn_id, speech)
            await speech
            if speech.id in agent.audio_started_speeches or agent.active_turn != turn_id:
                return
        message = ("The saved outcome could not be spoken. Check the Resolution panel or download the call record."
                   if contract and contract["kind"] == "resolution" else
                   "The agent could not safely voice the confirmation. Please repeat your request. No pending action was executed.")
        await backend.event("voice_notice", {"message": message})

    async def finish_after_playout(handle):
        nonlocal close_requested
        if handle:
            await handle.wait_for_playout()
            if handle.interrupted:
                close_requested = False
                return
        await end_call_cleanly("user_ended", "Confirmed demo resolution")

    async def end_call_cleanly(reason, description):
        await backend.end(reason)
        # The ended-session event lets the browser leave before the media room is
        # deleted. This avoids server SCTP aborts racing the browser's cleanup.
        departed = asyncio.Event()
        identity = f"merchant-{session_id}"
        def on_departure(participant):
            if participant.identity == identity:
                departed.set()
        ctx.room.on("participant_disconnected", on_departure)
        try:
            if any(p.identity == identity for p in ctx.room.remote_participants.values()):
                await asyncio.wait_for(departed.wait(), timeout=2)
        except TimeoutError:
            logger.debug("Closing media room after browser departure timeout")
        finally:
            ctx.room.off("participant_disconnected", on_departure)
        voice.shutdown(drain=True)
        ctx.shutdown(description)

    @voice.on("conversation_item_added")
    def on_item(ev):
        nonlocal close_requested
        # This event also contains AgentHandoff and function-call records, not just ChatMessage.
        if getattr(ev.item, "role", None) == "assistant" and getattr(ev.item, "text_content", None):
            handle = voice.current_speech
            reply_turn = agent.speech_turns.get(handle.id, current_turn) if handle else current_turn
            recent_spoken.append((time.monotonic(), ev.item.text_content))
            del recent_spoken[:-4]
            schedule(backend.event("transcript", {"text": ev.item.text_content, "language": initial["language"],
                                                 "turn_id": reply_turn, "segment_id": ev.item.id,
                                                 "interrupted": ev.item.interrupted}))
            if not ev.item.interrupted and handle and handle.id in agent.audio_started_speeches:
                agent.completed_replies.add(reply_turn)
            if (agent.ending and reply_turn == agent.active_turn and reply_turn in agent.completed_replies
                    and not close_requested):
                close_requested = True
                schedule(finish_after_playout(last_speech))

    @voice.on("agent_state_changed")
    def on_agent_state(ev):
        schedule(backend.event("status", {"status": ev.new_state}))

    @voice.on("user_state_changed")
    def on_user_state(ev):
        nonlocal away_checks
        if ev.new_state == "speaking":
            away_checks = 0
        if ev.new_state == "speaking" and voice.agent_state == "speaking":
            schedule(backend.event("interruption", {"source": "LiveKit user-state transition", "turn_id": current_turn}))
        if ev.new_state == "away":
            away_checks += 1
            if away_checks == 1:
                voice.generate_reply(instructions=f"Ask once, briefly, if the merchant is still there, in {agent.language}. No offer or action.", tool_choice="none")
                schedule(end_if_still_silent())
            else:
                schedule(end_call_cleanly("silence", "Silent participant"))

    async def end_if_still_silent():
        await asyncio.sleep(20)
        if away_checks:
            await end_call_cleanly("silence", "Silent participant")

    @voice.on("metrics_collected")
    def on_metrics(ev):
        if ev.metrics.type == "realtime_model_metrics" and ev.metrics.ttft >= 0:
            schedule(backend.request("POST", "/metrics", {"turn_id": ev.metrics.request_id,
                "metric_name": "server_first_audio_ms", "value_ms": ev.metrics.ttft * 1000,
                "measurement_method": "Gemini generation-created to first server audio token. Not merchant end-of-turn or audible playout."}))

    @voice.on("error")
    def on_error(ev):
        if not ev.error.recoverable:
            schedule(backend.event("provider_error", {"message": "Voice provider error; check access, model availability, and quota."}))
            voice.shutdown(drain=False)
            ctx.shutdown("Provider error")

    async def limit_session():
        await asyncio.sleep(settings.max_call_minutes * 60)
        await end_call_cleanly("time_limit", "Time limit")

    async def shutdown():
        nonlocal session_closed
        session_closed = True
        try:
            await backend.end("disconnect")
        finally:
            for task in list(tasks):
                task.cancel()
            await asyncio.gather(*list(tasks), return_exceptions=True)
            await backend.close()

    ctx.add_shutdown_callback(shutdown)
    await ctx.connect()
    await voice.start(agent=agent, room=ctx.room, record=False, room_options=room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(sample_rate=16000, frame_size_ms=20),
        audio_output=True, video_input=False, text_input=False,
        close_on_disconnect=True, delete_room_on_close=True))
    @ctx.room.local_participant.register_rpc_method("interrupt_agent")
    async def interrupt_agent(data: rtc.RpcInvocationData):
        if data.caller_identity != f"merchant-{session_id}":
            raise ValueError("Interruption caller does not own this session")
        payload = json.loads(data.payload or "{}")
        target = voice.current_speech
        # Bind the cutoff to the speech that was playing when the merchant began
        # speaking. A delayed caption cannot interrupt the newly generated answer.
        if (not target or target.done() or target.interrupted
                or payload.get("speech_id") != target.id
                or payload.get("turn_id") != agent.active_turn
                or time.monotonic() - agent.last_input_at > 1
                or agent.active_turn in agent.served_turns):
            return "ignored"
        await target.interrupt(force=True)
        await backend.event("interruption", {"source": "recognized merchant speech",
                            "turn_id": agent.active_turn, "speech_id": target.id})
        return "interrupted"

    greeting = initial["greeting"]
    voice.generate_reply(instructions="Open this new call once. Convey this greeting and owner question naturally, without tools: " + greeting, tool_choice="none")
    schedule(limit_session())


def heartbeat(settings):
    with httpx.Client(base_url=settings.backend_url, timeout=5, headers={
        "X-Service-Key": settings.service_api_key, "X-Agent-Key": settings.agent_api_key}) as client:
        while True:
            try:
                client.post("/internal/worker/heartbeat").raise_for_status()
            except httpx.HTTPError:
                pass
            time.sleep(15)


if __name__ == "__main__":
    settings = get_settings()
    missing = settings.voice_readiness()["missing"]
    if missing or not settings.service_api_key or not settings.agent_api_key:
        raise SystemExit("Voice setup incomplete: configure server auth and " + ", ".join(missing))
    threading.Thread(target=heartbeat, args=(settings,), daemon=True).start()
    cli.run_app(server)
