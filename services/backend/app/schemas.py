from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Language = Literal["en", "hi", "hinglish"]
Mode = Literal["voice"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateSession(StrictModel):
    merchant_id: str
    device_id: str | None = None
    mode: Mode = "voice"
    language: Language = "hinglish"
    media_consent: bool = False


class TurnInput(StrictModel):
    text: str = Field(min_length=1, max_length=2000)
    turn_id: str = Field(min_length=1, max_length=100)


class EndInput(StrictModel):
    reason: Literal["user_ended", "disconnect", "time_limit", "provider_error", "silence"] = "user_ended"


class MetricInput(StrictModel):
    turn_id: str = Field(min_length=1, max_length=100)
    metric_name: Literal["estimated_playout_ms", "server_first_audio_ms", "barge_in_ms", "connection_setup_ms"]
    value_ms: float = Field(ge=0, le=600000)
    measurement_method: str = Field(min_length=1, max_length=200)


class AgentObservation(TurnInput):
    final: Literal[True] = True


class SpokenConfirmation(StrictModel):
    kind: Literal["request_cancellation", "request_human_handoff", "create_support_ticket", "schedule_callback", "keep_current_plan"]
    nonce: str = Field(min_length=1, max_length=100)
    speech_id: str = Field(min_length=1, max_length=100)
    turn_id: str = Field(min_length=1, max_length=100)


class AgentEvent(StrictModel):
    event_type: Literal["status", "interruption", "provider_error", "transcript", "transcript_partial", "silence", "voice_notice", "reply_spoken"]
    payload: dict = Field(default_factory=dict)
