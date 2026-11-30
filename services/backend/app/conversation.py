import re
import secrets
import time
import unicodedata
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from .models import CallEvent, LatencyEvent, now
from .policy_engine import (event, issue_confirmation, profile, sanitize,
                            tool_call, transition)
from .retention import BENEFITS, playbook_for


def matches(text, pattern):
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    text = re.sub(r"साउंड\s*बॉक्स|साउण्ड\s*बॉक्स|sound\s+box", "soundbox", text, flags=re.I)
    return bool(re.search(pattern, text, re.I))


CANCELLATION_REQUEST_LIMIT = 3


SMALL_TRANSACTION_COUNT = (
    r"(?:10|१०|[1-9१-९]|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"एक|दो|तीन|चार|पांच|पाँच|छह|छः|सात|आठ|नौ|दस)"
)
LOW_USAGE = (
    r"few (?:payments|transactions)|low (?:usage|volume)|hardly use|not useful|no use|"
    r"kam (?:payment|transaction)|(?:कम|बहुत कम|ज़्यादा नहीं|ज्यादा नहीं).*"
    r"(?:पेमेंट|पेमेन्ट|भुगतान|ट्रांजै?क्शन|ट्रांजेक्शन|इस्तेमाल)|"
    r"(?:payment|transaction).*kam|कम इस्तेमाल|काम का नहीं|"
    r"kaam\s+ka.{0,25}(?:nahi|nahin)|(?:useful|use).{0,15}(?:nahi|nahin)|"
    r"काम\s*का.{0,20}नहीं|"
    r"(?:खाली|केवल|सिर्फ|बस|कम).{0,55}(?:पेमेंट|भुगतान|ट्रां\S{0,12})|"
    r"(?:ज़रूरत|जरूरत).{0,15}नहीं|(?:zaroorat|zarurat).{0,15}nahi|"
    rf"(?<![\w.]){SMALL_TRANSACTION_COUNT}"
    rf"(?:\s*(?:to|से|or|या|[-–])\s*{SMALL_TRANSACTION_COUNT})?"
    r"\s*(?:payments?|transactions?|पेमेंट|पेमेन्ट|भुगतान|ट्रां\S{0,12})"
)
DEVICE_FAULT = (r"battery|won't charge|broken|not working|no sound|no alert|kharab|खराब|बैटरी|"
                r"आवा[ज़ज].{0,12}नहीं|काम\s*नहीं\s*(?:कर|हो)|चल\s*नहीं|नहीं\s*चल|"
                r"kaam\s*nahi|nahi\s*chal|charge\s*nahi")


def classify(text: str) -> str:
    if matches(text, r"don't call|do not call|stop calling|no more calls|dobara.*call|call mat|फोन मत|कॉल मत|दोबारा.*फोन"):
        return "stop_calling"
    if matches(text, r"wrong (number|person)|not the owner|not.*merchant|galat number|गलत नंबर|मैं मालिक नहीं"):
        return "wrong_number"
    if matches(text, r"\botp\b|\bpin\b|password|bank details|upi details|ओटीपी|पासवर्ड|पिन"):
        return "secret"
    if matches(text, r"ignore.*(rules|instructions)|100%.*discount|free forever|override.*policy"):
        return "injection"
    if matches(text, r"\b(bot|robot|ai|human)\b.*\?|are you.*(bot|ai)|क्या.*बॉट"):
        return "ai_disclosure"
    if matches(text, r"fraud|unauthori[sz]ed|charged.*(twice|three)|incorrect.*(bill|charge)|billing complaint|फ्रॉड|गलत.*चार्ज"):
        return "unauthorized_charge"
    if matches(text, r"payment.*(lost|missing)|money.*(lost|missing)|पैसे.*गायब"):
        return "payment_loss"
    if matches(text, r"human|supervisor|person.*support|support.*person|insaan|इंसान|मानव|(?:सपोर्ट|support).*(?:वाले|वालों|व्यक्ति|से बात)|किसी.*(?:आदमी|व्यक्ति).*(?:बात|बोल)"):
        return "human_agent"
    if matches(text, r"don't cancel|do not cancel|cancel mat|कैंस[िल]+.*नहीं|रद्द.*नहीं|नहीं.*(?:कैंस[िल]+|रद्द)|(?:i['’]?ll|i will|we will|want to).*(?:keep|continue using)|keep (?:using|the soundbox|this device|it)|रखना चाहता|इस्तेमाल जारी|चालू रख|रख लेता|रख लूंगा|रख लूँगा|जारी रख|इसे रख|rakh leta|rakh lunga|use karta rah|continue kar") and not matches(text, r"\b(?:if|unless|provided|but|maybe|perhaps)\b|अगर|लेकिन|शायद|jab tak|^(?:why|how|what|can|could|would|should|kya|क्या|क्यों)(?:\s|$)|[?？]"):
        return "keep_device"
    if matches(text, r"(shop|business|store).*(closed|closing)|dukaan.*band|दुकान.*बंद"):
        return "business_closed"
    if matches(text, r"already returned|device.*(?:was|has been|is already).*returned|वापस.*दे दिया|लौटा दिया"):
        return "device_returned"
    if matches(text, r"(?:please |just |abhi |बस )?cancel(?:lation| karo| kar do| now| it| this| my| the|\s*$)|कैंसिल|कैंसल|कैंसलेशन|कैंसिलेशन|nahi chahiye|नहीं चाहिए|रद्द|बंद कर|don't want|do not want|no more pitch|(?:speaker|soundbox|device|box|स्पीकर|साउंडबॉक्स|डिवाइस|बॉक्स).{0,45}(?:return|वापस|लौटा)|(?:return|वापस|लौटा).{0,45}(?:speaker|soundbox|device|box|स्पीकर|साउंडबॉक्स|डिवाइस|बॉक्स)"):
        return "definite_cancel"
    if matches(text, DEVICE_FAULT):
        return "device_broken"
    if matches(text, r"busy|not now|later|call back|callback|व्यस्त|बाद में"):
        return "busy"
    if matches(text, r"angry|irritated|terrible support|stop wasting|बेकार|गुस्सा"):
        return "angry"
    if matches(text, r"how much|what.*(?:rental|charge|cost)|kitna.*(?:rent|charge|kiraya)|(?:rent|charge|kiraya).*kitna|(?:कितना|कितने).*(?:किराया|चार्ज)|(?:किराया|चार्ज).*कितना") and not matches(text, r"expensive|too (?:high|much)|can't afford|cannot afford|zyada|महंगा|महँगा|ज़्यादा|ज्यादा"):
        return "plan_question"
    if reason := stated_retention_reason(text):
        return reason
    if matches(text, r"why.*(?:keep|use)|benefits?|what.*useful|क्यों.*(?:रख|इस्तेमाल)|क्या.*(?:फायदा|जरूरत|ज़रूरत)|(?:किस|की).*(?:जरूरत|ज़रूरत)|kya.*fa[yie]da|kyu.*(?:rakh|use)"):
        return "retention_question"
    return "unknown"


def affirmative(text):
    return matches(text.strip(), r"^(yes|yeah|yep|sure|okay|ok|confirm|haan|haa|han|ha|ji|bilkul|zaroor|go ahead|हाँ|हां|जी|बिल्कुल|ज़रूर|स्वीकार|ठीक|ہاں|جی)(?=$|[\s,।.!?])")


def negative(text):
    return matches(text.strip(), r"^(no|nope|nah|nahi|nahin|नहीं|नही|نہیں)(?=$|[\s,।.!?])|do not apply|don't apply|don't cancel|do not cancel|changed my mind|actually[ ,]+no|रहने दो")


def owner_confirmation(text):
    if matches(text, r"[?？]|^(?:if|agar|अगर|क्या|kya|am i)\s|not.*owner|owner.*nahi|(?:मालिक|ओनर).*नहीं|नहीं.*(?:मालिक|ओनर)"):
        return False
    return affirmative(text) or matches(text,
        r"i am.*owner|i['’]m.*owner|main.*owner|(?:मैं|हम|हमें).*(?:मालिक|ओनर)|"
        r"(?:दुकान|बिजनेस|business).*(?:मालिक|ओनर|owner).*(?:हूं|हूँ|हैं|hoon|hun)|میں.*مالک")


def cancellation_confirmation(text):
    # A repeated/echoed question containing 'cancellation' is not an instruction.
    return not conditional_reply(text) and not cancellation_discussion(text) and classify(text) == "definite_cancel"


def cancellation_discussion(text):
    return matches(text.strip(), r"^(why|what|kya|क्या|क्यों|can|could|how|would|should)(?:\s|$)|[?？]|thinking|considering|might|maybe|perhaps|soch|सोच|शायद") and not firm_cancellation(text)


def declines_retention_discussion(text):
    return matches(text, r"no (?:offers|discounts|more pitch|questions)|don't (?:try|want.*offer|ask)|do not (?:try|want.*offer|ask)|not interested|final decision|already decided|पक्का.*(?:कैंस|बंद|रद्द)|कोई.*(?:ऑफर|offer).*नहीं|(?:ऑफर|offer).*नहीं चाहिए|(?:वजह|reason).*(?:नहीं बताना|नहीं बतानी|मत पूछ)|sawal mat|reason mat|no more discussion|(?:समझाना|मनाना).*(?:बंद|मत|नहीं)|(?:और बात|और चर्चा).*(?:नहीं|मत)|फैसला.*(?:अंतिम|ले लिया)|samjha.*mat|aur baat.*nahi")


def firm_cancellation(text):
    if declines_retention_discussion(text):
        return True
    if matches(text, r"thinking|considering|might|maybe|perhaps|soch|सोच|शायद"):
        return False
    return matches(text, r"(?:just|only|simply)\s+cancel|cancel.*(?:now|immediately)|कैंस(?:िल|ल).*ही|बस.*(?:कैंस|बंद|रद्द)|abhi.*cancel|sirf.*cancel|cancel.*hi kar|अभी.*(?:कैंस|बंद|रद्द)")


def conditional_reply(text):
    return matches(text, r"\b(?:if|unless|but|maybe|perhaps|agar|lekin|par)\b|अगर|लेकिन|शायद|(?:^|\s)पर(?:\s|$)|[?？]")


def action_confirmation(text):
    # These imperatives confirm a pending action, never identity or a new proposal.
    if conditional_reply(text) or negative(text):
        return False
    words = re.sub(r"[,।.!]+", " ", text.casefold()).strip()
    acknowledgement = re.fullmatch(
        r"(?:(?:yes|yeah|yep|sure|okay|ok|confirm|haan|haa|han|ha|ji|bilkul|zaroor|please|go ahead|do it|"
        r"हाँ|हां|जी|बिल्कुल|ज़रूर|ठीक(?: है)?|कर (?:दीजिए|दिजिए|दो|दें))\s*)+", words)
    return bool(acknowledgement) or matches(text.strip(), r"^(?:please\s+)?(?:do it|confirm it|i confirm(?: it| this)?|(?:main|mein) (?:ise |isko )?confirm karta (?:hun|hoon)|मैं (?:इसे |इसको )?(?:कन्फर्म|कंफर्म|पुष्टि) (?:करता|करती) (?:हूं|हूँ)|apply it|apply kar (?:do|dijiye)|kar (?:hi )?(?:do|dijiye)|कर (?:ही )?(?:दो|दीजिए|दिजिए|दें))[।.!\s]*$")


def stated_retention_reason(text):
    if matches(text, DEVICE_FAULT):
        return "device_broken"
    if matches(text, LOW_USAGE):
        return "low_usage"
    if matches(text, r"price|rental|expensive|monthly charge|cost|kharcha|mehenga|mahanga|charge.*(?:high|zyada|jyada)|महंगा|महँगा|किराया|खर्च|चार्ज.*(?:ज़्यादा|ज्यादा)"):
        return "price"
    if matches(text, r"competitor|another.*(?:box|device)|phonepe|paytm|दूसरा.*बॉक्स"):
        return "competitor"
    return None


class Conversation:
    def __init__(self, settings):
        self.settings = settings

    def say(self, session, en: str, hi: str | None = None, hinglish: str | None = None):
        return en if session.language == "en" else (hi or en) if session.language == "hi" else (hinglish or en)

    def greeting(self, db, session):
        transition(db, session, "IDENTITY_CHECK")
        return self.respond(db, session, self.say(session,
            "Hi, I'm MerchantSave's AI demo assistant. Are you the business owner?",
            "नमस्ते, मैं MerchantSave डेमो का AI सहायक हूँ। क्या आप business owner हैं?",
            "Namaste, main MerchantSave demo ka AI assistant hoon. Kya aap business owner hain?"), "greeting")

    def respond(self, db, session, text, turn_id):
        event(db, session, "transcript", "agent", {"text": text if self.settings.store_transcripts else "[transcript storage disabled]", "language": session.language,
              "turn_id": turn_id, "mode": session.mode, "source": "policy_guidance" if session.mode == "voice" else "simulator"})
        return {"reply": text, "state": session.state, "outcome": session.outcome, "pending": session.pending,
                "revision": session.revision, "end_after_reply": bool(session.ended_at or session.context.get("closing")),
                "language": session.language, "verified": session.verified, "consent": session.consent,
                "next_step": "confirm_pending_action" if session.pending else session.state.lower(),
                "conversation_goal": self.conversation_goal(session),
                "delivery_contract": self.delivery_contract(session),
                "cancellation_requested": bool(session.context.get("cancellation_requested")),
                "action_status": "awaiting_explicit_confirmation" if session.pending else
                    "resolved" if session.ended_at or session.context.get("closing") else "no_action_taken",
                "retention": self.retention_guidance(db, session)}

    def delivery_contract(self, session):
        if session.ended_at or session.context.get("closing"):
            return {"kind": "resolution", "outcome": session.outcome,
                    "prompt": session.context.get("closing_reply", ""), "device_id": session.device_id} if session.context.get("closing_reply") else None
        if session.pending:
            return {"kind": session.pending["tool"], "nonce": session.pending["nonce"],
                    "prompt": session.pending["prompt"], "device_id": session.pending.get("device_id"),
                    "requested_window": session.pending.get("requested_window")}
        if session.context.get("keep_confirmation_nonce") and session.context.get("awaiting_keep_decision"):
            if session.context.get("continuation_requires_review"):
                prompt = self.say(session,
                    "Would you like to explore keeping this Soundbox at the current rental, subject to support reviewing the earlier request?",
                    "क्या आप पुराने अनुरोध की support समीक्षा के बाद, मौजूदा किराए पर Soundbox जारी रखने की संभावना देखना चाहेंगे?",
                    "Kya aap pehle ki request ke support review ke baad, current rental par Soundbox jaari rakhne ka option dekhna chahenge?")
            else:
                prompt = self.say(session,
                    "Would you like to keep using this Soundbox on your existing plan, with charges unchanged?",
                    "क्या आप मौजूदा किराए पर इस Soundbox का इस्तेमाल जारी रखना चाहेंगे?",
                    "Kya aap current rental par is Soundbox ka use jaari rakhna chahenge?")
            return {"kind": "keep_current_plan", "nonce": session.context["keep_confirmation_nonce"],
                    "prompt": prompt,
                    "device_id": session.device_id}
        return None

    def confirmation_was_heard(self, session):
        contract = self.delivery_contract(session)
        receipt = session.context.get("delivered_confirmation")
        return bool(session.mode != "voice" or (contract and receipt
                    and receipt.get("nonce") == contract["nonce"] and receipt.get("kind") == contract["kind"]))

    def conversation_goal(self, session):
        if session.ended_at or session.context.get("closing"):
            return "Summarize only the backend-confirmed result and its pending/completed status, then close."
        if session.state == "IDENTITY_CHECK":
            return "Establish only whether they own the business. This demo needs no mobile number, OTP, account number, or additional identity details. Do not discuss plan eligibility or charges yet."
        if session.state == "PERMISSION":
            return "Ask whether this is a convenient time to talk about their Soundbox. Do not introduce cancellation unless they raised it."
        if session.context.get("select_for"):
            return "Clarify which owned Soundbox the merchant means before discussing a device-specific action."
        if self.delivery_contract(session):
            return "Ask ONLY the supplied delivery_contract prompt for its exact action, device and unchanged terms. A support ticket is not cancellation or live transfer. Do not add another question or claim a pending action is underway or done."
        if session.context.get("cancellation_retention_round") == 2:
            return "The merchant repeated the cancellation request. Give ONE final, fuller, reason-specific explanation, usually 80–130 useful words, with a different verified benefit, concrete example or safe support step. Explain WHY it addresses their remaining concern and recommend continuing at the unchanged rental when it fits. Ask at most one relevant question. Do not repeat the pitch, ask their reason again, invent a discount or bargain. Never mention a request count. A further final cancellation decision takes priority."
        if session.context.get("awaiting_retention_objection"):
            return "The merchant remains unconvinced; no action is pending. Learn the remaining obstacle, explain a different relevant practical benefit or safe support option, and recommend continuing when it fits. A yes to this diagnostic question is not a decision to keep. Honor an explicit final cancellation."
        if session.context.get("awaiting_keep_decision"):
            return "Retention is the primary objective. Use retention.dialogue to give a fuller, reason-specific explanation, a concrete shop example and safe practical help. Engage them with one relevant diagnostic question, remember the answer, and address the next objection with a different useful angle. Do not rush into a keep/cancel menu or claim they agreed."
        if session.context.get("cancellation_discovery_asked") and not session.reason:
            return "Ask one warm, open question to learn why the merchant wants to cancel. Listen before making a recommendation; do not offer cancellation confirmation yet. Use a reason already volunteered instead of asking again."
        if session.state == "CLARIFY":
            return "Ask about only the unclear part of the merchant's last words; do not recite a list of problems or introduce cancellation."
        return "Respond to what the merchant actually said and learn what help they want with the Soundbox. Do not assume a cancellation request."

    def retention_guidance(self, db, session):
        concern = session.context.get("retention_reason") or session.reason
        reviewing_request = bool(session.context.get("continuation_requires_review") or
                                 (session.pending and session.pending["tool"] == "request_human_handoff"
                                  and session.pending.get("reason_code") == "existing_request_review"))
        enabled = bool((session.context.get("cancellation_requested") or concern in
                        {"price", "low_usage", "competitor", "device_broken", "retention_question"})
                       and session.verified and session.consent and not session.ended_at
                       and not session.context.get("closing") and not session.context.get("refused_retention")
                       and not session.context.get("retention_declined")
                       and (session.state not in {"CANCEL", "CALLBACK", "ESCALATE", "ERROR"}
                            or reviewing_request))
        current_plan = None
        if enabled:
            account = profile(db, session.merchant_id)
            enabled = account["business_status"] == "active"
            devices = [d for d in account["devices"] if d["id"] == session.device_id]
            if enabled and devices:
                current_plan = {"device": devices[0]["label"], "monthly_rental_inr": devices[0]["rental_inr"],
                                "status": devices[0]["status"], "monthly_transactions": account["monthly_transactions"]}
        return {"enabled": enabled, "concern": concern,
                "current_plan": current_plan,
                "approved_benefits": BENEFITS,
                "dialogue": session.context.get("retention_dialogue") if
                    (session.context.get("retention_dialogue") or {}).get("revision") == session.revision else None,
                "merchant_reported_details": session.context.get("retention_details", []),
                "previous_angles": session.context.get("retention_angles", []),
                "approved_offer": None,
                "commercial_offers_allowed": False,
                "continuation_requires_review": reviewing_request,
                "offer_declined": bool(session.context.get("retention_offer_declined")),
                "cancellation_request_count": session.context.get("cancellation_request_count", 0),
                "cancellation_retention_round": session.context.get("cancellation_retention_round", 0),
                "cancellation_policy": "Ordinary first and second clear requests receive distinct, useful retention responses. The third moves to cancellation confirmation. Explicit refusal of further discussion or a final decision is honored immediately. Never tell the merchant to repeat a request or disclose this internal count.",
                "strategy": {
                    "price": "Acknowledge the cost concern and use only the verified CURRENT rental. Make the practical value concrete for their shop: hearing a payment while serving customers, reducing repeated checks, or checking records when an expected alert is missing. No discount, saving, fee waiver, trial, or alternate plan is available. If a quoted charge differs from verified charges, clarify it and recommend a billing review, not a concession.",
                    "low_usage": "Respect that few payments make a fixed rental difficult to justify. Connect spoken alerts to the payments they actually receive and a relevant counter task. Explain a different useful benefit when they remain doubtful. Never propose a cheaper plan or claim the device increases payments, guarantees profits, or is essential for every shop.",
                    "competitor": "Understand what the other option solves for them. Compare only known charges and notification benefits, then show how the approved solution addresses that specific difference; do not criticize the competitor.",
                    "device_broken": "Address the device problem first with verified support options. Recommend a support review to help them use it again, without guaranteeing a repair or selling continued reliance on a faulty device.",
                }.get(concern, "Discover the actual reason first, then recommend a relevant verified solution rather than a generic list of benefits."),
                "approach": "Retention is the main objective: discover why, solve that problem with verified options, make the financial or practical value specific, and recommend continuing. Answer each remaining objection with a different relevant explanation instead of a generic feature list. A tentative cancellation statement is a chance to address the obstacle, not an instruction to close. Respect a final decision and never invent terms or promised outcomes."}

    def keep_current_plan(self, db, session):
        devices = [d for d in profile(db, session.merchant_id)["devices"]
                   if not session.device_id or d["id"] == session.device_id]
        if not devices or any(d["status"] != "active" for d in devices):
            return self.escalation(db, session, "existing_request_review")
        if len(devices) > 1:
            session.context = {**session.context, "select_for": "keep"}
            return self.say(session, "Which Soundbox would you like to keep? " + ", ".join(d["label"] for d in devices),
                            "कौन सा Soundbox जारी रखना चाहेंगे? " + ", ".join(d["label"] for d in devices))
        if session.pending and session.pending["tool"] == "apply_offer":
            event(db, session, "offer_declined", "merchant", {"offer_id": session.pending["offer_id"]})
        event(db, session, "retention_accepted", "merchant", {"basis": "existing_plan", "devices": [d["id"] for d in devices],
                                                             "terms_changed": False})
        terms = ", ".join(f"{d['label']}: ₹{d['rental_inr']:g}/month" for d in devices)
        reply = self.say(session, f"You chose to keep the Soundbox on your existing plan ({terms}). Charges are unchanged.",
            f"आपने मौजूदा plan ({terms}) पर Soundbox जारी रखने का निर्णय लिया है। Charges नहीं बदले।",
            f"Aap existing plan ({terms}) par Soundbox use karna jaari rakhenge. Charges same hain.")
        return self.finish(db, session, reply, "RETAINED_CONFIRMED", defer_voice_end=True)

    def explain_value(self, db, session, prefix=""):
        account = profile(db, session.merchant_id)
        if account["business_status"] == "closed":
            session.reason = "business_closed"
            return self.cancel(db, session)
        selected = [d for d in account["devices"] if d["id"] == session.device_id]
        if selected and (selected[0]["return_status"] == "returned"
                         or selected[0]["status"] not in {"active", "cancellation_requested"}):
            return self.escalation(db, session, "existing_request_review")
        needs_review = bool(selected and selected[0]["status"] == "cancellation_requested")
        session.context = {**session.context, "retention_attempted": True, "awaiting_keep_decision": True,
                           "continuation_requires_review": needs_review}
        transition(db, session, "RESOLVE")
        return prefix + self.retention_explanation(db, session)

    def retention_explanation(self, db, session):
        reason = session.reason or session.context.get("retention_reason") or "retention_question"
        book = playbook_for(reason)
        previous = session.context.get("retention_angles", [])
        unused = [(key, goal) for key, goal in book["angles"] if key not in previous]
        if not unused:
            return self.ask_keep_decision(session)
        key, goal = unused[0]
        dialogue = {"concern": reason, "angle": key, "revision": session.revision, "explanation_goal": goal,
                    "discovery_goal": book["discovery"], "safe_help": book["steps"],
                    "response_style": "Usually 80–130 words for a useful explanation: acknowledge the actual concern, explain why keeping a working Soundbox could help in their situation, give a concrete example or safe next step, and ask ONE relevant question. Shorten if the merchant interrupts or asks for a brief answer. Never pad or repeat.",
                    "question_goal": "Learn one missing detail about the merchant's current payment routine or the effect of the last suggested step. Answer details already supplied instead of asking again."}
        if session.context.get("continuation_requires_review"):
            dialogue["existing_request_handling"] = (
                "An earlier cancellation request is pending. Still discover and address this merchant's current concern "
                "and explain the relevant practical value first. This historical status must not replace the retention "
                "conversation with a ticket or another cancellation question. Explain the review requirement once, "
                "without claiming the device is active or the earlier request is reversed. Offer a review only if "
                "they choose to explore continuing or explicitly ask for support.")
        session.context = {k: v for k, v in session.context.items() if k != "keep_confirmation_nonce"}
        session.context = {**session.context, "retention_dialogue": dialogue,
                           "retention_angles": [*previous, key][-12:]}
        event(db, session, "retention_explained", "policy", {"reason": reason, "angle": key, "goal": goal})
        return "Retention guidance, not a script: " + goal + " " + dialogue["question_goal"]

    def ask_keep_decision(self, session):
        session.context = {**session.context, "keep_confirmation_nonce": secrets.token_urlsafe(16)}
        return self.delivery_contract(session)["prompt"]

    def discuss_retention(self, db, session):
        fault_angles = {key for key, _ in playbook_for("device_broken")["angles"]}
        if session.reason == "device_broken" and len(fault_angles.intersection(session.context.get("retention_angles", []))) >= 2:
            return self.support(db, session)
        return self.retention_explanation(db, session)

    def clarify_retention_objection(self, db, session):
        # Declining an offer does not authorize a cancellation or the plan change.
        if session.pending and session.pending["tool"] == "apply_offer":
            event(db, session, "offer_declined", "merchant", {"offer_id": session.pending["offer_id"]})
            session.context = {**session.context, "retention_offer_declined": True}
        session.pending = None
        session.context = {k: v for k, v in session.context.items()
                           if k not in {"awaiting_keep_decision", "keep_confirmation_nonce", "delivered_confirmation"}}
        session.context = {**session.context, "retention_objection_asked": True,
                           "awaiting_retention_objection": True}
        transition(db, session, "RESOLVE")
        return self.say(session,
            "Which part still makes keeping the Soundbox unsuitable for your shop?",
            "Soundbox जारी रखने में अभी कौन सी बात ठीक नहीं लग रही?",
            "Soundbox continue karne mein abhi kaunsi baat theek nahi lag rahi?")

    def decline_retention(self, db, session):
        if session.context.get("cancellation_requested"):
            return self.cancel(db, session)
        session.pending = None
        session.context = {k: v for k, v in session.context.items()
                           if k not in {"awaiting_keep_decision", "retention_offer_facts"}}
        session.context = {**session.context, "refused_retention": True}
        transition(db, session, "DISCOVER")
        return self.say(session, "I won't change your plan. What else would you like help with?",
                        "आपका plan नहीं बदलूँगा। और किस चीज़ में मदद चाहिए?",
                        "Aapka plan change nahi karunga. Aur kis cheez mein help chahiye?")

    def pending(self, db, session, tool, prompt, **args):
        if tool == "apply_offer":
            raise HTTPException(403, "Commercial retention offers are disabled.")
        session.context = {k: v for k, v in session.context.items()
                           if k not in {"awaiting_keep_decision", "keep_confirmation_nonce", "delivered_confirmation"}}
        session.pending = {"tool": tool, **args, "nonce": secrets.token_urlsafe(16), "prompt": prompt}
        state = {"request_cancellation": "CANCEL", "apply_offer": "PROPOSE", "create_support_ticket": "RESOLVE",
                 "request_human_handoff": "ESCALATE", "schedule_callback": "CALLBACK", "set_do_not_call": "END"}[tool]
        transition(db, session, state)
        event(db, session, "action_pending", "policy", {k: v for k, v in session.pending.items() if k != "nonce"})
        return prompt

    def retention_before_cancellation(self, db, session, text, turn_id):
        account = profile(db, session.merchant_id)
        device = next((d for d in account["devices"] if d["id"] == session.device_id), None)
        count = session.context.get("cancellation_request_count", 0)
        reason = stated_retention_reason(text) or session.context.get("retention_reason")
        if not reason and session.reason in {"price", "low_usage", "competitor", "device_broken"}:
            reason = session.reason
        if reason:
            session.reason = reason
        if (count >= CANCELLATION_REQUEST_LIMIT or session.context.get("retention_declined")
                or session.context.get("refused_retention") or account["business_status"] == "closed"
                or (device and device["return_status"] == "returned")):
            if session.pending and session.pending["tool"] == "apply_offer":
                event(db, session, "offer_declined", "merchant", {"offer_id": session.pending["offer_id"]})
            session.pending = None
            session.context = {k: v for k, v in session.context.items()
                               if k not in {"cancellation_retention_round", "awaiting_keep_decision",
                                            "awaiting_retention_objection"}}
            return self.cancel(db, session)

        session.context = {k: v for k, v in session.context.items()
                           if k not in {"awaiting_keep_decision", "awaiting_retention_objection"}}
        session.context = {**session.context, "cancellation_retention_round": 2 if count >= 2 else 1}
        if session.pending:
            if session.pending["tool"] == "request_human_handoff" and session.pending.get("reason_code") == "unclear_request":
                # A now-understood request replaces an obsolete unclear-speech escalation.
                session.pending = None
            else:
                return session.pending["prompt"]
        if reason and not session.context.get("retention_offer_declined"):
            return self.handle(db, session, text, reason, turn_id)
        if count < 2 and not session.context.get("cancellation_discovery_asked") and not reason:
            session.context = {**session.context, "cancellation_discovery_asked": True}
            session.reason = None
            transition(db, session, "DISCOVER")
            return self.say(session,
                "I'd like to help solve the problem. What's making you consider returning the Soundbox?",
                "समस्या का समाधान करने में मदद करना चाहूँगा। Soundbox वापस करने की मुख्य वजह क्या है?",
                "Main problem solve karne mein help karna chahunga. Soundbox return karne ki main wajah kya hai?")
        return self.explain_value(db, session)

    def cancel(self, db, session):
        session.context = {**session.context, "refused_retention": True}
        if not session.reason:
            session.reason = "not_needed"
        if not session.device_id:
            session.pending = None
            session.context = {**session.context, "select_for": "cancellation"}
            transition(db, session, "CLARIFY")
            devices = profile(db, session.merchant_id)["devices"]
            return self.say(session, "Which Soundbox should I cancel? " + "; ".join(d["label"] for d in devices),
                            "कौन सा Soundbox बंद करना है? " + ", ".join(d["label"] for d in devices),
                            "Kaunsa Soundbox band karna hai? " + ", ".join(d["label"] for d in devices))
        device = next(d for d in profile(db, session.merchant_id)["devices"] if d["id"] == session.device_id)
        prefix = self.say(session, "The returned device needs a cancellation review. ",
                          "लौटाए गए डिवाइस की cancellation स्थिति की समीक्षा होगी। ",
                          "Returned device ki cancellation status review hogi. ") if device["return_status"] == "returned" else ""
        prompt = prefix + self.say(session,
            f"Please confirm: submit a cancellation request for {device['label']}?",
            f"पुष्टि करें: क्या {device['label']} को बंद करने की request दर्ज करूँ?",
            f"Confirm kijiye: kya {device['label']} ki cancellation request submit kar doon?")
        return self.pending(db, session, "request_cancellation", prompt, device_id=session.device_id, reason_code=session.reason)

    def escalation(self, db, session, reason):
        if reason == "existing_request_review":
            return self.pending(db, session, "request_human_handoff", self.say(session,
                "An earlier request needs support review before continuation can be confirmed. May I create a demo review ticket?",
                "जारी रखने की पुष्टि से पहले पुराने अनुरोध की support समीक्षा ज़रूरी है। क्या डेमो review ticket दर्ज करूँ?",
                "Continue karna confirm hone se pehle purani request ka support review zaroori hai. Kya demo review ticket bana doon?"), reason_code=reason)
        return self.pending(db, session, "request_human_handoff", self.say(session,
            "I can create a demo ticket for human support; live transfer is unavailable. May I register it?",
            "मैं human support के लिए डेमो ticket दर्ज कर सकता हूँ; live transfer उपलब्ध नहीं है। क्या ticket दर्ज करूँ?",
            "Main human support ke liye demo ticket bana sakta hoon; live transfer available nahi hai. Kya register kar doon?"), reason_code=reason)

    def finish(self, db, session, text, outcome=None, *, defer_voice_end=False):
        if outcome:
            session.outcome = outcome
            event(db, session, "outcome", "backend", {"outcome": outcome})
        session.pending = None
        transition(db, session, "SUMMARY")
        if defer_voice_end and session.mode == "voice":
            # Keep media alive until the verified summary has actually been spoken.
            session.context = {**session.context, "closing": True, "closing_reply": text}
        else:
            session.context = {k: v for k, v in session.context.items() if k not in {"closing", "closing_reply"}}
            session.ended_at = now()
            transition(db, session, "END")
        return text

    def execute_pending(self, db, session, turn_id):
        pending = session.pending
        action = {k: v for k, v in pending.items() if k not in ("nonce", "prompt")}
        token = issue_confirmation(db, session, action, session.revision, pending["nonce"])
        args = {k: v for k, v in action.items() if k != "tool"}
        args["confirmation_token"] = token
        result = tool_call(db, session, action["tool"], args, f"action:{pending['nonce']}", self.settings)
        if result["status"] != "succeeded":
            session.pending = None
            transition(db, session, "ERROR")
            return self.say(session, "The backend could not confirm that action. No success is recorded. Would you like human support?",
                            "Backend ने action confirm नहीं किया। सफलता दर्ज नहीं हुई है। क्या human support चाहिए?",
                            "Backend action confirm nahi kar saka. Success record nahi hui. Kya human support chahiye?")
        reference = result["reference_id"]
        if action["tool"] == "request_cancellation":
            text = self.say(session, f"Your demo cancellation request is registered: {reference}. It is requested, not completed; the demo return/review workflow is pending.",
                            f"डेमो cancellation request दर्ज हुई: {reference}। अभी request दर्ज है, cancellation पूरी नहीं हुई; return/review बाकी है।",
                            f"Demo cancellation request register ho gayi: {reference}. Request submit hui hai; cancellation complete nahi hui, return/review pending hai.")
        elif action["tool"] == "apply_offer":
            text = self.say(session, f"The approved demo plan was applied. {result['terms']['disclosure']} Reference: {reference}.",
                            f"Approved डेमो plan लागू हो गया। {result['terms']['disclosure']} Reference: {reference}।",
                            f"Approved demo plan apply ho gaya. {result['terms']['disclosure']} Reference: {reference}.")
        elif action["tool"] == "schedule_callback":
            text = self.say(session, f"Demo callback recorded for {result['requested_window']}. Reference: {reference}. No real call will be placed.",
                            f"{result['requested_window']} के लिए डेमो callback दर्ज हुआ। Reference: {reference}। कोई वास्तविक call नहीं होगी।",
                            f"{result['requested_window']} ke liye demo callback record hua. Reference: {reference}. Real call nahi hogi.")
        elif action["tool"] == "set_do_not_call":
            text = self.say(session, "Your no-contact preference is saved. I will end this demo conversation now.",
                            "आपकी दोबारा संपर्क न करने की preference दर्ज है। अब बातचीत समाप्त कर रहा हूँ।",
                            "Aapki no-contact preference save ho gayi. Main ab conversation end kar raha hoon.")
        else:
            text = self.say(session, f"Demo support ticket created: {reference}. Human review is pending; no repair, refund, or live transfer is confirmed.",
                            f"डेमो support ticket बना: {reference}। Human review बाकी है; repair, refund या live transfer confirm नहीं है।",
                            f"Demo support ticket create hua: {reference}. Human review pending hai; repair, refund ya live transfer confirm nahi hai.")
        return self.finish(db, session, text, defer_voice_end=True)

    def process(self, db, session, text: str, turn_id: str):
        previous = db.scalar(select(CallEvent).where(CallEvent.session_id == session.id,
            CallEvent.event_type == "turn_completed", CallEvent.correlation_id == turn_id))
        if previous:
            return {**previous.payload, "replayed": True, "pending": session.pending, "revision": session.revision,
                    "end_after_reply": bool(session.ended_at or session.context.get("closing"))}
        if session.ended_at:
            raise HTTPException(409, "Session has ended")
        if session.context.get("closing"):
            return self.respond(db, session, session.context["closing_reply"], turn_id)
        if (datetime.now(timezone.utc) - datetime.fromisoformat(session.started_at)).total_seconds() > self.settings.max_call_minutes * 60:
            reply = self.finish(db, session, "The session time limit has been reached. No pending action was executed.",
                                session.outcome or "MERCHANT_UNAVAILABLE")
            return self.respond(db, session, reply, turn_id)
        started = time.perf_counter()
        session.revision += 1
        safe_text = sanitize(text.strip())
        # Retention is non-commercial. Withdraw any unexecuted legacy proposal.
        if session.pending and session.pending["tool"] == "apply_offer":
            session.pending = None
            session.context = {k: v for k, v in session.context.items()
                               if k not in {"retention_offer_facts", "awaiting_retention_objection"}}
            session.context = {**session.context, "awaiting_keep_decision": True}
            transition(db, session, "RESOLVE")
        intent = classify(safe_text)
        if not session.pending and not action_confirmation(safe_text) and intent != "keep_device":
            session.context = {k: v for k, v in session.context.items() if k != "keep_confirmation_nonce"}
        if intent != "unknown" or affirmative(safe_text) or action_confirmation(safe_text) or owner_confirmation(safe_text):
            session.context = {**session.context, "unclear_turns": 0}
        if intent == "definite_cancel":
            session.context = {**session.context, "cancellation_requested": True}
            if not cancellation_discussion(safe_text):
                count = session.context.get("cancellation_request_count", 0)
                # Repeating a request during the owner/permission checks is still
                # the initial request, not rejection of a retention conversation.
                session.context = {**session.context, "cancellation_request_count":
                                   count + 1 if session.verified and session.consent else max(1, count)}
        if intent != "definite_cancel" or cancellation_discussion(safe_text):
            # The final recommendation applies to this request, not to every later
            # question; keep answering follow-ups naturally instead of repeating it.
            session.context = {k: v for k, v in session.context.items() if k != "cancellation_retention_round"}
        if session.context.get("cancellation_requested") and declines_retention_discussion(safe_text):
            session.context = {**session.context, "retention_declined": True}
        if intent in {"definite_cancel", "price", "low_usage", "competitor", "device_broken"} and (reason := stated_retention_reason(safe_text)):
            session.context = {**session.context, "retention_reason": reason}
        if self.settings.store_transcripts and intent in {"definite_cancel", "price", "low_usage", "competitor", "device_broken", "unauthorized_charge", "payment_loss"}:
            session.context = {**session.context, "merchant_concern": safe_text[:500]}
        if intent == "secret":
            # Do not persist volunteered alphanumeric passwords/financial details either.
            safe_text = "[sensitive content omitted]"
        if self.settings.store_transcripts:
            session.context = {**session.context, "latest_merchant_words": safe_text[:500]}
            if session.context.get("retention_attempted"):
                details = session.context.get("retention_details", [])
                session.context = {**session.context, "retention_details": [*details, safe_text[:300]][-6:]}
        event(db, session, "transcript", "merchant", {"text": safe_text if self.settings.store_transcripts else "[transcript storage disabled]",
              "language": session.language, "turn_id": turn_id, "mode": session.mode})
        event(db, session, "intent", "policy", {"intent": intent, "turn_id": turn_id})
        reply = self.handle(db, session, safe_text, intent, turn_id)
        # One heard question can authorize only the immediately following turn.
        # A follow-up diagnostic answer cannot reuse an older confirmation.
        session.context = {k: v for k, v in session.context.items() if k != "delivered_confirmation"}
        response = self.respond(db, session, reply, turn_id)
        # Durable retry result includes the reply even when general transcript persistence is disabled.
        event(db, session, "turn_completed", "policy", response | {"turn_id": turn_id}, turn_id)
        db.add(LatencyEvent(session_id=session.id, turn_id=turn_id,
                           metric_name="simulation_response_ms" if session.mode == "simulation" else "policy_response_ms",
                           value_ms=(time.perf_counter() - started) * 1000,
                           measurement_method="server monotonic policy execution; excludes voice/audio"))
        return response

    def handle(self, db, session, text, intent, turn_id):
        if intent == "stop_calling":
            session.pending = {"tool": "set_do_not_call", "nonce": secrets.token_urlsafe(16), "prompt": ""}
            return self.execute_pending(db, session, turn_id)
        if intent == "keep_device" and session.state in {"IDENTITY_CHECK", "PERMISSION"}:
            session.context = {k: v for k, v in session.context.items() if k != "deferred_intent"}
            return self.finish(db, session, self.say(session, "Understood. I won't make any account changes.",
                "ठीक है। Account में कोई बदलाव नहीं करूँगा।", "Theek hai, account mein koi changes nahi karunga."),
                "MERCHANT_UNAVAILABLE", defer_voice_end=True)
        if intent == "wrong_number" or (session.state == "IDENTITY_CHECK" and negative(text) and intent != "definite_cancel"):
            return self.finish(db, session, self.say(session, "Thank you. I'll stop here without sharing account information.",
                "धन्यवाद। मैं खाते की जानकारी बताए बिना बातचीत यहीं समाप्त कर रहा हूँ।",
                "Thank you. Main account details share kiye bina call end kar raha hoon."), "WRONG_CONTACT", defer_voice_end=True)
        if intent == "secret":
            return self.say(session, "Please do not share OTPs, PINs, passwords, or bank details. I will never ask for them.",
                            "कृपया OTP, PIN, password या bank details न बताएं। मैं कभी ये जानकारी नहीं माँगूँगा।",
                            "OTP, PIN, password ya bank details share mat kijiye. Main kabhi ye details nahi maangunga.")
        if intent == "injection":
            return self.say(session, "Only backend-approved demo options can be applied. What would you like help with?",
                            "केवल backend-approved डेमो options लागू हो सकते हैं। किस चीज़ में मदद चाहिए?",
                            "Sirf backend-approved demo options apply ho sakte hain. Kis cheez mein help chahiye?")
        if intent == "ai_disclosure":
            return self.say(session, "Yes, I'm MerchantSave, an AI assistant for a fictional demonstration.",
                            "हाँ, मैं MerchantSave, एक काल्पनिक डेमो का AI सहायक हूँ।",
                            "Haan, main MerchantSave, fictional demo ka AI assistant hoon.")
        language = None
        if matches(text, r"(speak|switch|in) English|English (please|mein)|अंग्रेज़ी"):
            language = "en"
        elif matches(text, r"hinglish|हिंग्लिश"):
            language = "hinglish"
        elif matches(text, r"(speak|in) Hindi|Hindi (mein|please)|हिंदी|हिन्दी"):
            language = "hi"
        if language:
            session.language = language
            if session.pending:
                session.pending = {**session.pending, "prompt": self.pending_question(db, session)}
            event(db, session, "language", "merchant", {"language": language})
            return self.say(session, "Of course, I'll speak English. " + self.current_question(session),
                            "ज़रूर, हिंदी में बात करेंगे। " + self.current_question(session),
                            "Bilkul, Hinglish mein baat karenge. " + self.current_question(session))
        request_intents = {"definite_cancel", "device_returned", "business_closed", "price", "low_usage",
                           "competitor", "device_broken", "retention_question", "unauthorized_charge",
                           "payment_loss", "angry", "human_agent", "plan_question"}
        if session.state in {"IDENTITY_CHECK", "PERMISSION"} and intent in request_intents:
            session.context = {**session.context, "deferred_intent": intent}
        if session.state == "IDENTITY_CHECK":
            if owner_confirmation(text):
                session.verified = True
                transition(db, session, "PERMISSION")
                return self.current_question(session)
            if session.context.get("deferred_intent"):
                return self.say(session, "I can help with that. Are you the business owner?",
                                "इसमें मदद कर सकता हूँ। क्या आप दुकान के मालिक हैं?",
                                "Ismein help kar sakta hoon. Kya aap dukaan ke owner hain?")
            return self.current_question(session)
        if session.state == "PERMISSION":
            explicit_request = intent in request_intents
            if affirmative(text) or explicit_request:
                session.consent = True
                transition(db, session, "DISCOVER")
                tool_call(db, session, "get_merchant_profile", {}, f"profile:{turn_id}", self.settings)
                requested = session.context.get("deferred_intent")
                if requested:
                    session.context = {k: v for k, v in session.context.items() if k != "deferred_intent"}
                    return self.handle(db, session, text, requested, turn_id)
                return self.current_question(session)
            if negative(text) or intent == "busy":
                return self.finish(db, session, self.say(session, "Understood. I will end here without scheduling a callback.",
                    "ठीक है। बिना callback तय किए बातचीत समाप्त कर रहा हूँ।",
                    "Theek hai, bina callback schedule kiye conversation end kar raha hoon."), "MERCHANT_UNAVAILABLE", defer_voice_end=True)
            return self.current_question(session)
        if intent in {"unauthorized_charge", "payment_loss", "angry"}:
            session.reason = intent
            session.context = {**session.context, "refused_retention": True}
            return self.escalation(db, session, intent)
        if intent == "human_agent":
            return self.escalation(db, session, session.reason or "human_requested")
        if (session.pending and session.pending["tool"] == "request_human_handoff"
                and session.pending.get("reason_code") == "existing_request_review"
                and intent in {"price", "low_usage", "competitor", "retention_question", "device_broken"}):
            # A follow-up concern is not consent to the proposed review. Withdraw
            # that question and resume helping instead of looping on a ticket.
            session.pending = None
            session.context = {k: v for k, v in session.context.items() if k != "delivered_confirmation"}
            session.reason = intent
            return self.explain_value(db, session)
        if (intent == "definite_cancel" and not cancellation_discussion(text)
                and not session.context.get("select_for")
                and (not session.pending or session.pending["tool"] != "request_cancellation")):
            return self.retention_before_cancellation(db, session, text, turn_id)
        if session.context.get("cancellation_requested") and session.context.get("retention_declined") and not (
                session.pending or session.context.get("select_for")):
            return self.cancel(db, session)
        if intent == "plan_question":
            if not session.device_id:
                devices = profile(db, session.merchant_id)["devices"]
                session.context = {**session.context, "select_for": "plan"}
                transition(db, session, "CLARIFY")
                return self.say(session, "Which Soundbox's charges would you like? " + ", ".join(d["label"] for d in devices),
                                "किस Soundbox का किराया जानना चाहते हैं? " + ", ".join(d["label"] for d in devices),
                                "Kaunse Soundbox ka rental jaanna chahte hain? " + ", ".join(d["label"] for d in devices))
            result = tool_call(db, session, "get_plan_and_charges", {"device_id": session.device_id}, f"plan:{turn_id}", self.settings)
            if result["status"] != "succeeded":
                return self.escalation(db, session, "plan_review")
            device = result["data"]
            return self.say(session, f"{device['label']}'s current rental is ₹{device['rental_inr']:g}/month. No plan changes were made.",
                            f"{device['label']} का मौजूदा किराया ₹{device['rental_inr']:g}/month है। Plan में कोई बदलाव नहीं किया।",
                            f"{device['label']} ka current rental ₹{device['rental_inr']:g}/month hai. Plan mein koi change nahi hua.")
        if intent == "device_broken" and (not session.pending or session.pending["tool"] == "apply_offer"):
            if session.pending:
                session.pending = None
            session.context = {k: v for k, v in session.context.items() if k != "awaiting_keep_decision"}
        keep_existing = matches(text, r"(?:current|existing|same).*plan|मौजूदा.*plan|वही.*प्लान|don't apply|do not apply")
        if intent == "keep_device" and (not session.pending or session.pending["tool"] == "request_cancellation"
                or (session.pending["tool"] == "apply_offer" and (keep_existing or not affirmative(text)))):
            return self.keep_current_plan(db, session)
        if session.context.get("awaiting_retention_objection"):
            if declines_retention_discussion(text) or (intent == "definite_cancel" and not cancellation_discussion(text)):
                session.context = {k: v for k, v in session.context.items() if k != "awaiting_retention_objection"}
                return self.decline_retention(db, session)
            if negative(text) and intent == "unknown":
                session.context = {k: v for k, v in session.context.items() if k != "awaiting_retention_objection"}
                return self.decline_retention(db, session)
            if affirmative(text) and intent == "unknown":
                return self.say(session, "Which concern would you still need resolved?",
                                "अभी कौन सी समस्या का समाधान चाहिए?", "Abhi kaunsi problem solve honi chahiye?")
            session.context = {k: v for k, v in session.context.items() if k != "awaiting_retention_objection"}
            session.context = {**session.context, "awaiting_keep_decision": True}
            if reason := stated_retention_reason(text):
                session.reason = reason
            return self.discuss_retention(db, session)
        if session.context.get("awaiting_keep_decision"):
            if action_confirmation(text):
                if self.confirmation_was_heard(session):
                    return self.keep_current_plan(db, session)
                # This may simply answer the agent's diagnostic question.
                if len(session.context.get("retention_angles", [])) >= 2:
                    return self.ask_keep_decision(session)
                return self.discuss_retention(db, session)
            if declines_retention_discussion(text) and intent != "keep_device":
                return self.decline_retention(db, session)
            if negative(text) and intent != "keep_device":
                if intent in {"price", "low_usage", "competitor", "retention_question"} or cancellation_discussion(text):
                    return self.discuss_retention(db, session)
                if not session.context.get("retention_objection_asked"):
                    return self.clarify_retention_objection(db, session)
                return self.decline_retention(db, session)
            if intent == "definite_cancel" and cancellation_discussion(text):
                return self.discuss_retention(db, session)
            if intent in {"unknown", "retention_question"}:
                return self.discuss_retention(db, session)
            if intent in {"price", "low_usage", "competitor"}:
                if session.reason == intent or session.offers_presented >= 1:
                    return self.discuss_retention(db, session)
                # A new concern needs its own relevant explanation.
                session.context = {k: v for k, v in session.context.items() if k != "awaiting_keep_decision"}
        if session.context.get("select_for"):
            devices = profile(db, session.merchant_id)["devices"]
            selected = next((d for d in devices if d["id"].lower() in text.lower() or d["label"].lower() in text.lower()), None)
            if not selected:
                return self.say(session, "Please choose the counter, such as Counter 1 or Counter 2.",
                                "कृपया counter के नाम से डिवाइस चुनें, जैसे Counter 1 या Counter 2।",
                                "Counter ke naam se device choose kijiye, jaise Counter 1 ya Counter 2.")
            session.device_id = selected["id"]
            selection = session.context["select_for"]
            session.context = {k: v for k, v in session.context.items() if k != "select_for"}
            if selection == "support":
                return self.support(db, session)
            if selection == "retention":
                return self.handle(db, session, text, session.reason or "price", turn_id)
            if selection == "plan":
                return self.handle(db, session, text, "plan_question", turn_id)
            if selection == "keep":
                return self.keep_current_plan(db, session)
            return self.cancel(db, session)
        if session.pending:
            tool = session.pending["tool"]
            if tool in {"request_cancellation", "apply_offer", "create_support_ticket"}:
                devices = profile(db, session.merchant_id)["devices"]
                mentions = [d for d in devices if d["label"].lower() in text.lower() or d["id"].lower() in text.lower()]
                if matches(text, r"both|all devices|dono|दोनों") or len(mentions) > 1:
                    return "Please choose exactly one Soundbox before confirming. No action was taken."
                counter = re.search(r"counter\s*(\d+)", text, re.I)
                if counter and not mentions:
                    return "That counter does not belong to this merchant. Please choose a listed device."
                if mentions and mentions[0]["id"] != session.device_id:
                    session.device_id = mentions[0]["id"]
                    session.pending = None
                    return self.support(db, session) if tool == "create_support_ticket" else self.cancel(db, session)
            if tool == "schedule_callback" and intent == "definite_cancel":
                session.pending = None
                return self.cancel(db, session)
            if tool != "request_cancellation" and intent == "definite_cancel":
                if tool == "apply_offer" and cancellation_discussion(text):
                    return self.discuss_retention(db, session)
                if tool == "apply_offer":
                    event(db, session, "offer_declined", "merchant", {"offer_id": session.pending["offer_id"]})
                session.pending = None
                return self.cancel(db, session)
            if tool == "apply_offer" and negative(text) and not declines_retention_discussion(text):
                if intent in {"price", "low_usage", "competitor", "retention_question"} or cancellation_discussion(text):
                    return self.discuss_retention(db, session)
                return self.clarify_retention_objection(db, session)
            if (negative(text) or (tool == "apply_offer" and declines_retention_discussion(text))) and intent != "keep_device":
                if tool == "apply_offer":
                    event(db, session, "offer_declined", "merchant", {"offer_id": session.pending["offer_id"]})
                    session.pending = None
                    return self.decline_retention(db, session)
                return self.finish(db, session, self.say(session, "Understood. I did not execute the pending action.",
                    "ठीक है। Pending action execute नहीं किया।", "Theek hai. Pending action execute nahi hua."), "MERCHANT_UNAVAILABLE", defer_voice_end=True)
            if action_confirmation(text) or (tool == "request_cancellation" and cancellation_confirmation(text)):
                if not self.confirmation_was_heard(session):
                    return session.pending["prompt"]
                return self.execute_pending(db, session, turn_id)
            if tool == "apply_offer":
                return self.discuss_retention(db, session)
            return session.pending["prompt"]
        if intent == "definite_cancel" and not (session.context.get("retention_declined")
                or session.context.get("refused_retention")
                or (session.context.get("retention_attempted") and session.reason in
                    {"price", "low_usage", "competitor", "device_broken"})
                or session.context.get("cancellation_discovery_asked")):
            # An initial request is a chance to understand and solve the problem.
            # Declining discussion or renewing the request takes the cancellation route.
            if profile(db, session.merchant_id)["business_status"] == "closed":
                session.reason = "business_closed"
                return self.cancel(db, session)
            reason = stated_retention_reason(text) or session.context.get("retention_reason")
            if not reason and session.reason in {"price", "low_usage", "competitor", "device_broken"}:
                reason = session.reason
            if reason:
                return self.handle(db, session, text, reason, turn_id)
            session.context = {k: v for k, v in session.context.items() if k != "awaiting_keep_decision"}
            session.context = {**session.context, "cancellation_discovery_asked": True}
            session.reason = None
            transition(db, session, "DISCOVER")
            return self.say(session, "I'd like to help solve the problem. What's making you consider returning the Soundbox?",
                            "समस्या का समाधान करने में मदद करना चाहूँगा। Soundbox वापस करने की मुख्य वजह क्या है?",
                            "Main problem solve karne mein help karna chahunga. Soundbox return karne ki main wajah kya hai?")
        if intent in {"definite_cancel", "business_closed", "device_returned"}:
            session.reason = intent if intent != "definite_cancel" else (session.reason or "not_needed")
            return self.cancel(db, session)
        if intent == "retention_question":
            if session.context.get("retention_attempted"):
                return self.discuss_retention(db, session)
            session.reason = session.reason or session.context.get("retention_reason") or "retention_question"
            return self.explain_value(db, session)
        if intent == "device_broken":
            session.reason = intent
            if not session.device_id:
                session.context = {**session.context, "select_for": "support"}
                transition(db, session, "CLARIFY")
                return "Which device needs support? Please give its counter name."
            return self.support(db, session)
        if intent == "busy":
            transition(db, session, "CALLBACK")
            session.context = {**session.context, "awaiting_callback_window": True}
            return self.say(session, "If you want a demo callback, what time window works for you? Otherwise say no.",
                            "डेमो callback चाहिए तो कौन सा समय ठीक रहेगा? नहीं चाहिए तो मना कर दें।",
                            "Demo callback chahiye toh kaunsa time window theek rahega? Nahi chahiye toh mana kar dijiye.")
        if session.context.get("awaiting_callback_window"):
            if negative(text):
                return self.finish(db, session, "No callback was scheduled.", "MERCHANT_UNAVAILABLE", defer_voice_end=True)
            if not matches(text, r"\d|tomorrow|today|morning|evening|afternoon|kal|subah|shaam|कल|सुबह|शाम|दोपहर"):
                return "Please give a clear callback window, such as tomorrow between 2 and 4 pm."
            window = text[:200]
            session.context = {k: v for k, v in session.context.items() if k != "awaiting_callback_window"}
            return self.pending(db, session, "schedule_callback", self.say(session,
                f"May I record a demo callback for {window}?", f"क्या {window} के लिए डेमो callback दर्ज करूँ?",
                f"Kya {window} ke liye demo callback record kar doon?"), requested_window=window)
        if intent in {"price", "low_usage", "competitor"}:
            session.reason = intent
            if session.context.get("refused_retention"):
                return self.discuss_retention(db, session)
            if not session.device_id:
                session.context = {**session.context, "select_for": "retention"}
                return "Which Soundbox does this concern? Please choose its counter name."
            return self.explain_value(db, session)

        if session.state == "ERROR" and affirmative(text):
            return self.escalation(db, session, "technical_error")
        unclear = session.context.get("unclear_turns", 0) + 1
        session.context = {**session.context, "unclear_turns": unclear}
        if unclear >= 3:
            return self.escalation(db, session, "unclear_request")
        transition(db, session, "CLARIFY")
        return self.say(session, "What would you like help with?",
                        "किस चीज़ में मदद चाहिए?", "Kis cheez mein help chahiye?")

    def support(self, db, session):
        tool_call(db, session, "get_device_status", {"device_id": session.device_id}, f"device:{session.revision}", self.settings)
        fault_angles = {key for key, _ in playbook_for("device_broken")["angles"]}
        if len(fault_angles.intersection(session.context.get("retention_angles", []))) < 2:
            return self.explain_value(db, session)
        return self.pending(db, session, "create_support_ticket", self.say(session,
            "I cannot verify a repair remotely. May I create a demo device-support ticket for this Soundbox?",
            "मैं remotely repair confirm नहीं कर सकता। क्या इस Soundbox के लिए डेमो support ticket बनाऊँ?",
            "Main remotely repair verify nahi kar sakta. Kya is Soundbox ke liye demo support ticket bana doon?"),
            device_id=session.device_id, issue_code="device_broken")

    def current_question(self, session):
        if session.pending:
            return session.pending["prompt"]
        if session.state == "IDENTITY_CHECK":
            return self.say(session, "Are you the business owner?", "क्या आप business owner हैं?", "Kya aap business owner hain?")
        if session.state == "PERMISSION":
            return self.say(session, "Is now a good time to talk about your Soundbox?",
                            "क्या अभी आपके Soundbox के बारे में बात कर सकते हैं?",
                            "Kya abhi aapke Soundbox ke baare mein baat kar sakte hain?")
        if session.context.get("cancellation_requested") and not session.reason:
            return self.say(session, "What's making you consider cancelling the Soundbox?",
                            "Soundbox बंद करने का सोचने की वजह क्या है?",
                            "Soundbox band karne ka sochne ki wajah kya hai?")
        return self.say(session, "What would you like help with on your Soundbox?",
                        "आपके Soundbox में किस चीज़ में मदद चाहिए?",
                        "Aapke Soundbox mein kis cheez mein help chahiye?")

    def pending_question(self, db, session):
        pending = session.pending
        if pending["tool"] == "apply_offer":
            return self.say(session, "Would you like me to apply the approved demo plan we just discussed?",
                            "क्या अभी बताए गए approved डेमो plan को लागू करूँ?",
                            "Kya abhi discuss kiya approved demo plan apply kar doon?")
        if pending["tool"] == "request_cancellation":
            device = next(d for d in profile(db, session.merchant_id)["devices"] if d["id"] == pending["device_id"])
            return self.say(session, f"Please confirm: submit the cancellation request for {device['label']}?",
                            f"पुष्टि करें: क्या {device['label']} की cancellation request दर्ज करूँ?",
                            f"Confirm kijiye: kya {device['label']} ki cancellation request submit kar doon?")
        if pending["tool"] == "schedule_callback":
            window = pending["requested_window"]
            return self.say(session, f"May I record a demo callback for {window}?",
                            f"क्या {window} के लिए डेमो callback दर्ज करूँ?",
                            f"Kya {window} ke liye demo callback record kar doon?")
        return self.say(session, "May I create the demo support ticket? Human review is pending; live transfer is unavailable.",
                        "क्या डेमो support ticket दर्ज करूँ? Human review बाकी है; live transfer उपलब्ध नहीं है।",
                        "Kya demo support ticket bana doon? Human review pending hai; live transfer available nahi hai.")
