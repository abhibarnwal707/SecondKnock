from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app import clock

LIVE = "('pending', 'sending', 'unknown', 'confirmed')"


def utcnow() -> datetime:
    return clock.now()


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict[str, Any]: JSON}


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_encrypted: Mapped[str] = mapped_column(Text)
    is_eval: Mapped[bool] = mapped_column(Boolean, default=False)
    sync: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Shipment(Base):
    """One failed delivery. The raw phone number is never stored, only its keyed hash and last 2 digits."""

    __tablename__ = "shipments"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    awb: Mapped[str] = mapped_column(String(64), index=True)
    ndr_id: Mapped[str] = mapped_column(String(64))
    brand: Mapped[str] = mapped_column(String(80), default="")
    reason_code: Mapped[str] = mapped_column(String(48))
    courier_remark: Mapped[str] = mapped_column(Text, default="")
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    attempted_at: Mapped[datetime | None]
    payment_mode: Mapped[str] = mapped_column(String(16), default="COD")
    cod_amount: Mapped[float] = mapped_column(Float, default=0)
    item_name: Mapped[str] = mapped_column(String(160), default="")
    customer_name: Mapped[str] = mapped_column(String(120), default="")
    phone_hash: Mapped[str] = mapped_column(String(64), index=True)
    phone_last2: Mapped[str] = mapped_column(String(2), default="")
    preferred_language: Mapped[str | None] = mapped_column(String(16))
    line1: Mapped[str] = mapped_column(Text, default="")
    landmark: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    pincode: Mapped[str] = mapped_column(String(10), default="")
    ndr_status: Mapped[str] = mapped_column(String(24), default="open")
    source: Mapped[str] = mapped_column(String(16), default="tms")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("tenant_id", "ndr_id"),)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    token: Mapped[str] = mapped_column(String(64), unique=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.id"), index=True)
    stage: Mapped[str] = mapped_column(String(16), default="rescue")
    state: Mapped[str] = mapped_column(String(24), default="opened", index=True)
    language: Mapped[str] = mapped_column(String(16), default="en")
    slots: Mapped[dict[str, Any]] = mapped_column(default=dict)
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    bot_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    paused_by: Mapped[str | None] = mapped_column(String(60))
    needs_human_reason: Mapped[str | None] = mapped_column(String(200))
    is_eval: Mapped[bool] = mapped_column(Boolean, default=False)
    first_contacted_at: Mapped[datetime | None]
    last_bot_at: Mapped[datetime | None]
    customer_replied_at: Mapped[datetime | None]
    reminder_sent_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    sender: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)
    template_key: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Event(Base):
    """Append-only. `detail` holds masked values only."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    awb: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36))
    type: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(60), default="system")
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    conversation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    ndr_id: Mapped[str] = mapped_column(String(64))
    awb: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True, default=new_id)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow)
    claimed_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    confirmed_at: Mapped[datetime | None]
    __table_args__ = (
        Index("one_live_action_per_ndr", "tenant_id", "ndr_id", "action", unique=True,
              postgresql_where=text(f"status IN {LIVE}")),
        # A parcel is either coming again or going back, never both.
        Index("one_direction_per_ndr", "tenant_id", "ndr_id", unique=True,
              postgresql_where=text(f"action IN ('reattempt', 'rto') AND status IN {LIVE}")),
        Index("outbox_due", "status", "next_attempt_at"),
    )


class OptOut(Base):
    __tablename__ = "opt_outs"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    phone_hash: Mapped[str] = mapped_column(String(64))
    scope_awb: Mapped[str] = mapped_column(String(64), default="")
    tms_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("tenant_id", "phone_hash", "scope_awb"),)


class LlmCall(Base):
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    model: Mapped[str] = mapped_column(String(80))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    list_cost_inr: Mapped[float] = mapped_column(Float, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    masked_prompt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
