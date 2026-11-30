"""Reviewed, non-commercial retention facts and conversation goals; never a script."""

BENEFITS = [
    "A working Soundbox announces payment notifications aloud while the merchant serves customers.",
    "Audible notifications can reduce repeated phone-checking; whoever is attending the counter can hear them.",
    "If an expected alert is missing, check the payment provider's transaction record before treating a payment as received.",
    "Alerts supplement transaction records; they do not guarantee payment, prevent fraud, or increase sales.",
]

PLAYBOOK = {
    "low_usage": {
        "discovery": "Learn how they currently confirm the few payments they receive and whether checking the phone interrupts a counter task. Respect their reported volume; do not argue that it is high.",
        "angles": [
            ("payments_they_receive", "Explain the value at the actual payments they DO receive: an audible notification while their hands or attention are occupied. Give a concrete example that fits their shop, without inventing staff or busy periods."),
            ("counter_routine", "Explore the current payment-checking routine. Explain how placing a working device within hearing distance and listening for the alert can fit that routine; payment records remain the final check if an alert is missing."),
            ("fit_at_current_price", "Balance their low volume against the convenience at the verified current rental. Recommend continuing if that convenience solves a real inconvenience they described. Acknowledge honestly if their workflow has no such need."),
        ],
        "steps": ["Keep a working unit within hearing distance of the payment counter.", "When an expected notification is missing, check the provider's transaction record; do not rely on a customer's screenshot."],
    },
    "price": {
        "discovery": "Find out whether the concern is an unexpected charge, affordability, or not seeing enough everyday value. Use only verified current charges; do not infer the merchant's budget.",
        "angles": [
            ("cost_and_actual_use", "Acknowledge the recurring cost directly. Explain the verified current rental and connect it to a specific payment-checking inconvenience the merchant has described. Do not claim it pays for itself."),
            ("practical_workflow", "Describe how audible alerts fit serving customers, packing goods or another task the merchant actually mentioned. Explain both the convenience and the need to check records when an expected alert is missing."),
            ("informed_continuation", "Make a confident recommendation based on their stated workflow and unchanged rental. If the quoted bill differs from verified charges, seek a billing review rather than promising a concession."),
        ],
        "steps": ["Explain the verified monthly rental without changing it.", "If a billed amount differs, ask for a description of the discrepancy, never sensitive payment details, and recommend a billing review."],
    },
    "competitor": {
        "discovery": "Ask what the other option solves better: reliability, convenience, duplication, or cost. Do not invent its price, features, or faults.",
        "angles": [
            ("understand_alternative", "Compare the merchant's actual need against this device's verified audible-notification role. Ask what is missing before defending it."),
            ("avoid_duplicate_work", "Discuss the counter routine and whether this working device offers a useful role in it. Do not recommend paying for duplicate equipment without a concrete reason."),
            ("fit_not_brand_claims", "Recommend keeping this device only on a specific useful difference already established. Be professional about the other provider and keep all current charges unchanged."),
        ],
        "steps": ["Compare only facts verified about this account or explicitly reported by the merchant.", "Recommend support review if reliability is the reason for switching."],
    },
    "device_broken": {
        "discovery": "Ask which symptom occurs: no power, charging trouble, no sound, or intermittent alerts. Ask one question at a time and remember what they already tried.",
        "angles": [
            ("identify_symptom", "Explain that a reliable device is necessary before its benefits matter. Establish the symptom and offer a safe visual check of its normal power or charging connection. Do not ask them to open the unit."),
            ("safe_check", "If it is powered but silent, ask whether the expected payment appears in the provider's records and whether the normal volume control is audible. Do not invent model-specific buttons or reset sequences."),
            ("support_to_continue", "Explain how a support review could address the obstacle to continued use. Recommend that review as a path to keeping a useful working device, without promising repair, replacement, timing or waived charges."),
        ],
        "steps": ["Use only ordinary visible power/charging and volume checks; stop if damaged, hot or unsafe.", "Never request OTPs, bank details, passwords, remote access, disassembly or an unverified reset procedure.", "If unresolved or the merchant requests it, ask permission to create a support ticket with the symptoms and checks already tried."],
    },
    "retention_question": {
        "discovery": "Learn what would make the device useful in this merchant's actual payment routine.",
        "angles": [
            ("audible_confirmation", "Explain audible notifications in the context of a counter task they described, with a concrete example and no invented financial benefit."),
            ("records_and_alerts", "Explain how alerts and transaction records complement each other, especially when an expected alert is missing."),
            ("current_plan_fit", "Connect the established convenience to the verified current plan and invite an informed decision to continue."),
        ],
        "steps": ["Discover the merchant's payment-checking routine before making a recommendation."],
    },
}


def playbook_for(reason):
    return PLAYBOOK.get(reason, PLAYBOOK["retention_question"])


def handoff_summary(session, reason):
    """Small durable packet; full source conversation remains linked by session ID."""
    context = session.context
    return {
        "session_id": session.id,
        "merchant_id": session.merchant_id,
        "device_id": session.device_id,
        "reason": reason,
        "merchant_concern": context.get("merchant_concern"),
        "latest_merchant_words": context.get("latest_merchant_words"),
        "merchant_decision": "cancellation_requested" if context.get("cancellation_requested") else "undecided",
        "retention_topics_discussed": context.get("retention_topics_delivered", []),
        "details_and_checks_reported": context.get("retention_details", []),
        "language": session.language,
        "charges_changed": False,
        "human_review_status": "pending",
        "next_action": "Review the linked conversation, resolve the stated concern, and confirm the merchant's latest decision before any account change.",
        "live_transfer": False,
    }
