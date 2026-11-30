import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select

from .models import (Action, Callback, CallEvent, CallSession, CancellationRequest, Confirmation,
                     ContactPreference, Device, LatencyEvent, Merchant, Offer, OfferApplication,
                     SupportTicket, new_id, now)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def sanitize(text: str) -> str:
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[redacted address]", text)
    text = re.sub(r"\b\d{4,}\b", "[redacted digits]", text)
    return text


def event(db, session, kind: str, actor: str, payload: dict, correlation_id: str | None = None):
    db.add(CallEvent(session_id=session.id, event_type=kind, actor=actor,
                     payload=payload, correlation_id=correlation_id))
    db.flush()


def transition(db, session, state: str):
    if session.state != state:
        event(db, session, "state", "policy", {"from": session.state, "to": state})
        session.state = state


def device_dict(device: Device):
    return {"id": device.id, "label": device.label, "status": device.status, "rental_inr": device.rental_inr,
            "configured_rental_inr": device.configured_rental_inr,
            "return_status": device.return_status, "health": device.health, "currency": "INR"}


def profile(db, merchant_id: str):
    merchant = db.get(Merchant, merchant_id)
    if not merchant:
        raise HTTPException(404, "Merchant not found")
    pref = db.get(ContactPreference, merchant_id)
    return {"id": merchant.id, "display_name": merchant.display_name, "language_preference": merchant.language_preference,
            "business_status": merchant.business_status, "monthly_transactions": merchant.monthly_transactions,
            "contact_allowed": merchant.contact_allowed and not (pref and pref.do_not_call),
            "scenario_id": merchant.scenario_id, "fixture": merchant.fixture, "is_demo": True,
            "devices": [device_dict(d) for d in db.scalars(select(Device).where(Device.merchant_id == merchant_id))]}


def owned_device(db, session: CallSession, device_id: str | None = None):
    device = db.get(Device, device_id or session.device_id or "")
    if not device or device.merchant_id != session.merchant_id:
        raise HTTPException(422, "Select a device belonging to this merchant before this action")
    if session.device_id and device.id != session.device_id:
        raise HTTPException(409, "Action does not match the selected device")
    return device


def eligible_offers(db, merchant_id: str, device_id: str | None, reason: str):
    merchant = db.get(Merchant, merchant_id)
    device = db.get(Device, device_id or "")
    if not merchant or not device or device.merchant_id != merchant_id or device.status != "active":
        return []
    current = datetime.now(timezone.utc)
    offers = []
    for offer in db.scalars(select(Offer).where(Offer.status == "active").order_by(Offer.id)):
        rules = offer.eligibility
        if not (datetime.fromisoformat(offer.valid_from) <= current < datetime.fromisoformat(offer.valid_until)):
            continue
        if reason not in rules.get("reasons", []):
            continue
        if merchant.business_status != rules.get("business_status", "active"):
            continue
        if merchant.monthly_transactions > rules.get("max_monthly_transactions", 0):
            continue
        if offer.terms.get("rental_inr", device.rental_inr) >= device.rental_inr:
            continue
        offers.append({"id": offer.id, "name": offer.name, "description": offer.description,
                       "terms": offer.terms, "version": offer.version, "valid_until": offer.valid_until, "is_demo": True})
    return offers


READ_TOOLS = {"get_merchant_profile", "get_device_status", "get_plan_and_charges", "check_retention_offers"}
MUTATING_TOOLS = {"request_cancellation", "apply_offer", "create_support_ticket", "schedule_callback",
                  "request_human_handoff", "set_do_not_call"}


def issue_confirmation(db, session: CallSession, expected: dict, revision: int, nonce: str) -> str:
    if not session.pending or session.pending.get("nonce") != nonce or revision != session.revision:
        raise HTTPException(409, "The action changed. Confirm the current request again.")
    if expected != {k: v for k, v in session.pending.items() if k not in ("nonce", "prompt")}:
        raise HTTPException(409, "Confirmation does not match the pending action")
    token = secrets.token_urlsafe(32)
    db.add(Confirmation(token_hash=digest(token), session_id=session.id, action=expected, revision=revision,
                        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()))
    event(db, session, "confirmation", "merchant", {"tool": expected["tool"], "explicit": True,
                                                    "revision": revision, "device_id": expected.get("device_id")})
    return token


def tool_call(db, session, tool: str, args: dict, key: str, settings):
    started = time.perf_counter()
    safe_args = {k: sanitize(v) if isinstance(v, str) else v for k, v in args.items()
                 if k != "confirmation_token"}
    event(db, session, "tool_requested", "agent", {"tool": tool, "arguments": safe_args, "idempotency_key": key}, key)
    try:
        result = _tool_call(db, session, tool, args, key, settings)
    except HTTPException as exc:
        result = {"status": "failed", "tool": tool, "error": exc.detail, "is_real_world_action": False}
    elapsed = (time.perf_counter() - started) * 1000
    event(db, session, "tool_result", "backend", {"tool": tool, "result": result, "duration_ms": elapsed}, key)
    db.add(LatencyEvent(session_id=session.id, turn_id=key, metric_name="tool_ms", value_ms=elapsed,
                        measurement_method="server monotonic request-to-result"))
    return result


def _tool_call(db, session, tool: str, args: dict, key: str, settings):
    if tool not in READ_TOOLS | MUTATING_TOOLS | {"save_call_outcome"}:
        raise HTTPException(422, "Unknown tool")
    if args.get("merchant_id", session.merchant_id) != session.merchant_id:
        raise HTTPException(403, "Merchant does not belong to this session")
    if args.get("session_id", session.id) != session.id:
        raise HTTPException(403, "Tool cannot act on another session")
    args_without_token = {k: v for k, v in args.items() if k != "confirmation_token"}
    request_hash = digest(json.dumps({"tool": tool, "args": args_without_token}, sort_keys=True))
    existing = db.scalar(select(Action).where(Action.session_id == session.id, Action.idempotency_key == key))
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key was used for a different action")
        return {**existing.result, "replayed": True}
    if session.ended_at:
        raise HTTPException(409, "Session has ended")
    if tool != "set_do_not_call" and (not session.verified or not session.consent):
        raise HTTPException(403, "Identity and permission are required")
    pref = db.get(ContactPreference, session.merchant_id)
    if tool != "set_do_not_call" and pref and pref.do_not_call:
        raise HTTPException(403, "Contact is suppressed")
    if tool == "apply_offer":
        raise HTTPException(403, "Commercial retention offers are disabled.")
    if tool in READ_TOOLS:
        if tool == "get_merchant_profile":
            data = profile(db, session.merchant_id)
        elif tool == "check_retention_offers":
            device = owned_device(db, session, args.get("device_id"))
            data = []  # Retention uses practical help, never financial incentives.
        else:
            device = owned_device(db, session, args.get("device_id"))
            data = device_dict(device)
        return {"status": "succeeded", "tool": tool, "data": data, "is_real_world_action": False}
    if tool == "save_call_outcome":
        if args.get("disposition") != session.outcome:
            raise HTTPException(409, "Outcome must match confirmed backend actions")
        return {"status": "succeeded", "tool": tool, "outcome": session.outcome, "is_real_world_action": False}
    confirmation = db.get(Confirmation, digest(args.get("confirmation_token", "")))
    if not confirmation or confirmation.session_id != session.id or confirmation.consumed:
        raise HTTPException(403, "Valid explicit confirmation is required")
    if datetime.fromisoformat(confirmation.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(403, "Confirmation has expired")
    if confirmation.revision != session.revision or confirmation.action.get("tool") != tool or not session.pending:
        raise HTTPException(409, "Confirmation is stale")
    expected = confirmation.action
    for field in ("device_id", "offer_id", "requested_window", "issue_code", "reason_code"):
        if expected.get(field) != args.get(field):
            raise HTTPException(409, f"Confirmation does not match {field}")
    device = None
    if tool in {"request_cancellation", "apply_offer", "create_support_ticket"}:
        device = owned_device(db, session, args.get("device_id"))
    reference = new_id({"request_cancellation": "DEMO-CAN", "apply_offer": "DEMO-OFFER",
                        "create_support_ticket": "DEMO-SUP", "schedule_callback": "DEMO-CB",
                        "request_human_handoff": "DEMO-HUM", "set_do_not_call": "DEMO-DNC"}[tool])
    result = {"status": "succeeded", "tool": tool, "reference_id": reference, "is_real_world_action": False}
    if tool == "request_cancellation":
        previous = db.scalar(select(Action).where(Action.merchant_id == session.merchant_id,
                                                  Action.device_id == device.id, Action.tool == tool))
        if previous:
            result = {**previous.result, "already_requested": True}
        else:
            device.status = "cancellation_requested"
            db.add(CancellationRequest(id=reference, merchant_id=session.merchant_id, device_id=device.id,
                                       session_id=session.id, reason_code=args["reason_code"], idempotency_key=key))
            result.update(cancellation_status="requested", device_id=device.id,
                          next_step="awaiting_demo_return_workflow" if device.return_status != "returned"
                          else "review_return_and_cancellation_mismatch")
        session.outcome = "CANCELLATION_REQUESTED"
    elif tool == "apply_offer":
        eligible = eligible_offers(db, session.merchant_id, session.device_id, session.reason or "unknown")
        offer = next((o for o in eligible if o["id"] == args.get("offer_id")), None)
        if not offer or offer["version"] != expected.get("offer_version"):
            raise HTTPException(409, "Offer is no longer eligible or its terms changed")
        if session.offers_presented != 1 or session.context.get("refused_retention"):
            raise HTTPException(409, "Retention is not authorized in this conversation")
        event(db, session, "offer_accepted", "merchant", {"offer_id": offer["id"]})
        device.rental_inr = offer["terms"]["rental_inr"]
        db.add(OfferApplication(id=reference, session_id=session.id, merchant_id=session.merchant_id,
                               device_id=device.id, offer_id=offer["id"], terms=offer["terms"]))
        result.update(offer_id=offer["id"], terms=offer["terms"], device_id=device.id)
        event(db, session, "offer_applied", "backend", {"offer_id": offer["id"], "reference_id": reference})
        session.outcome = "RETAINED_CONFIRMED"
    elif tool == "create_support_ticket":
        result.update(ticket_status="open", device_id=device.id, issue_code=args["issue_code"],
                      next_step="demo_support_review", priority="normal")
        db.add(SupportTicket(id=reference, merchant_id=session.merchant_id, device_id=device.id,
                             session_id=session.id, reason_code=args["issue_code"], priority="normal"))
        session.outcome = "SUPPORT_TICKET_CREATED"
    elif tool == "request_human_handoff":
        result.update(ticket_status="open", transfer_available=False, reason_code=args["reason_code"],
                      priority="high" if session.reason in {"unauthorized_charge", "fraud", "payment_loss"} else "normal",
                      next_step="awaiting_human_review")
        db.add(SupportTicket(id=reference, merchant_id=session.merchant_id, device_id=session.device_id,
                             session_id=session.id, reason_code=args["reason_code"], priority=result["priority"]))
        session.outcome = "ESCALATED_TO_HUMAN"
    elif tool == "schedule_callback":
        if not args.get("requested_window"):
            raise HTTPException(422, "A callback window is required")
        result.update(callback_status="scheduled", requested_window=args["requested_window"], consent=True)
        db.add(Callback(id=reference, merchant_id=session.merchant_id, session_id=session.id,
                        requested_window=args["requested_window"]))
        session.outcome = "CALLBACK_SCHEDULED"
    elif tool == "set_do_not_call":
        if pref:
            pref.do_not_call = True
            pref.updated_at = now()
        else:
            db.add(ContactPreference(merchant_id=session.merchant_id, do_not_call=True, source_session_id=session.id))
        db.get(Merchant, session.merchant_id).contact_allowed = False
        result.update(do_not_call=True)
        session.outcome = "OPTED_OUT"
    if tool in {"request_human_handoff", "create_support_ticket"}:
        from .retention import handoff_summary
        summary = handoff_summary(session, args.get("reason_code") or args.get("issue_code"))
        result["handoff_summary"] = summary
        session.context = {**session.context, "handoff_summary": summary}
        event(db, session, "handoff_prepared", "backend", summary)
    confirmation.consumed = True
    db.add(Action(id=reference, session_id=session.id, merchant_id=session.merchant_id,
                  device_id=device.id if device else session.device_id, tool=tool, idempotency_key=key,
                  request_hash=request_hash, result=result))
    db.flush()
    event(db, session, "outcome", "backend", {"outcome": session.outcome, "reference_id": result["reference_id"]})
    return result
