"""Validate short business confirmation speech before releasing its audio."""
import re
import unicodedata


def contract_allows(text, contract):
    text = unicodedata.normalize("NFKC", text).casefold()
    if not contract:
        return True
    kind = contract["kind"]
    if kind == "resolution":
        outcome = contract.get("outcome")
        if outcome == "CANCELLATION_REQUESTED":
            return bool(re.search(r"cancel|कैंस|रद्द", text) and
                        re.search(r"pending|requested|not (?:yet )?complete|बाकी|पूरी नहीं|complete\s*(?:nahi|नहीं)", text))
        if outcome in {"SUPPORT_TICKET_CREATED", "ESCALATED_TO_HUMAN"}:
            return bool(re.search(r"ticket|टिकट|टिकेट", text) and re.search(r"pending|बाकी|awaiting", text)
                        and not re.search(r"transferred|connected you|ट्रांसफर\s*कर\s*दिया|कनेक्ट\s*कर\s*दिया", text))
        if outcome == "RETAINED_CONFIRMED":
            return bool(re.search(r"keep|continu|जारी|रख|jaari", text) and
                        re.search(r"unchanged|same|नहीं\s*बद|same|बिना.*बदल", text))
        if outcome == "CALLBACK_SCHEDULED":
            return bool(re.search(r"callback|call back|कॉल\s*बैक", text) and re.search(r"demo|डेमो|no real|वास्तविक.*नहीं", text))
        return True
    if len(text.split()) > 65 or text.count("?") + text.count("？") > 1:
        return False
    if re.search(r"\b(?:if|unless|provided)\b|अगर|यदि", text):
        return False
    # A pending proposal must never be narrated as an operation already done.
    if re.search(r"(?:have|has|already|successfully)\s+(?:been\s+)?(?:cancelled|canceled|submitted|registered|created|scheduled)|"
                 r"(?:कर|किया|बना)\s*दिया|हो\s*(?:गई|गया|गया है)|(?:kar|bana)\s+diya|ho\s+gay[ai]", text):
        return False
    asking = bool(re.search(r"[?？]|\b(?:may i|shall i|can i|would you|do you|confirm|should i|kya|kar doon|chahenge)\b|"
                             r"क्या|पुष्टि|करूँ|करूं|कर\s*दूँ|कर\s*दूं|चाहेंगे|चाहते", text))
    if not asking:
        return False
    cancellation = bool(re.search(r"cancel|कैंस|रद्द|बंद\s*कर|return.*request", text))
    ticket = bool(re.search(r"ticket|टिकट|टिकेट", text))
    callback = bool(re.search(r"callback|call back|कॉल\s*बैक|दोबारा.*(?:कॉल|फोन)", text))
    if kind == "request_cancellation":
        request = bool(re.search(r"request|रिक्वेस्ट|अनुरोध", text))
        return cancellation and request and not ticket and not callback
    if kind in {"request_human_handoff", "create_support_ticket"}:
        # A cancellation review may be the ticket's reason, but asking to confirm
        # cancellation instead of asking to register a ticket is never allowed.
        wrong_confirmation = bool(re.search(r"(?:confirm|पुष्टि|कन्फर्म).{0,35}(?:cancel|कैंस|रद्द)|"
                                             r"(?:cancel|कैंस|रद्द).{0,35}(?:confirm|पुष्टि|कन्फर्म)", text))
        creation = bool(re.search(r"create|register|raise|record|बना|दर्ज|रजिस्टर|खोल|bana|darj", text))
        return ticket and creation and not callback and not wrong_confirmation
    if kind == "schedule_callback":
        return callback and not cancellation
    if kind == "keep_current_plan":
        keeping = bool(re.search(r"keep|continue|रख|जारी|चालू|इस्तेमाल.*(?:करते|करना)|rakh|jaari", text))
        return keeping and not ticket and not callback and not cancellation
    return False
