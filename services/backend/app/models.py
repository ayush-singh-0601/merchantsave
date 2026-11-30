from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12].upper()}"


class Base(DeclarativeBase):
    pass


class Merchant(Base):
    __tablename__ = "merchants"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    display_name: Mapped[str] = mapped_column(String)
    language_preference: Mapped[str] = mapped_column(String, default="hinglish")
    contact_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    business_status: Mapped[str] = mapped_column(String, default="active")
    monthly_transactions: Mapped[int] = mapped_column(Integer, default=45)
    scenario_id: Mapped[str] = mapped_column(String)
    fixture: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String, default=now)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"), index=True)
    label: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="active")
    rental_inr: Mapped[float] = mapped_column(Float, default=99)
    configured_rental_inr: Mapped[float] = mapped_column(Float, default=99)
    return_status: Mapped[str] = mapped_column(String, default="not_returned")
    health: Mapped[str] = mapped_column(String, default="unknown")


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text)
    terms: Mapped[dict] = mapped_column(JSON)
    eligibility: Mapped[dict] = mapped_column(JSON)
    valid_from: Mapped[str] = mapped_column(String)
    valid_until: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)


class CallSession(Base):
    __tablename__ = "call_sessions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    device_id: Mapped[str | None] = mapped_column(String, nullable=True)
    mode: Mapped[str] = mapped_column(String)
    language: Mapped[str] = mapped_column(String, default="hinglish")
    state: Mapped[str] = mapped_column(String, default="INIT")
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    offers_presented: Mapped[int] = mapped_column(Integer, default=0)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    pending: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    token_hash: Mapped[str] = mapped_column(String)
    started_at: Mapped[str] = mapped_column(String, default=now)
    ended_at: Mapped[str | None] = mapped_column(String, nullable=True)


class CallEvent(Base):
    __tablename__ = "call_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"), index=True)
    timestamp: Mapped[str] = mapped_column(String, default=now)
    event_type: Mapped[str] = mapped_column(String)
    actor: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)
    correlation_id: Mapped[str | None] = mapped_column(String, nullable=True)


class Action(Base):
    __tablename__ = "actions"
    __table_args__ = (UniqueConstraint("session_id", "idempotency_key"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"), index=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    device_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tool: Mapped[str] = mapped_column(String)
    idempotency_key: Mapped[str] = mapped_column(String)
    request_hash: Mapped[str] = mapped_column(String)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String, default=now)


class Confirmation(Base):
    __tablename__ = "confirmations"
    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"))
    action: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[str] = mapped_column(String)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)


class ContactPreference(Base):
    __tablename__ = "contact_preferences"
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"), primary_key=True)
    do_not_call: Mapped[bool] = mapped_column(Boolean, default=False)
    source_session_id: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String, default=now)


class LatencyEvent(Base):
    __tablename__ = "latency_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"), index=True)
    turn_id: Mapped[str] = mapped_column(String)
    metric_name: Mapped[str] = mapped_column(String)
    value_ms: Mapped[float] = mapped_column(Float)
    measurement_method: Mapped[str] = mapped_column(String)
    timestamp: Mapped[str] = mapped_column(String, default=now)


class CancellationRequest(Base):
    __tablename__ = "cancellation_requests"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"), unique=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"))
    reason_code: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="requested")
    requested_at: Mapped[str] = mapped_column(String, default=now)
    completed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    device_id: Mapped[str | None] = mapped_column(String, nullable=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"))
    reason_code: Mapped[str] = mapped_column(String)
    priority: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="open")
    created_at: Mapped[str] = mapped_column(String, default=now)


class Callback(Base):
    __tablename__ = "callbacks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"))
    requested_window: Mapped[str] = mapped_column(String)
    consent: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String, default="scheduled")
    created_at: Mapped[str] = mapped_column(String, default=now)


class OfferApplication(Base):
    __tablename__ = "offer_applications"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("call_sessions.id"))
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.id"))
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"))
    offer_id: Mapped[str] = mapped_column(ForeignKey("offers.id"))
    terms: Mapped[dict] = mapped_column(JSON)
    applied_at: Mapped[str] = mapped_column(String, default=now)
