# Final assignment scope

This is the current submission specification. It takes precedence over offer-related examples, Scenario Lab requirements, and evaluation-suite requirements in the original planning PRD. Those earlier features were deliberately superseded by the requested voice-only, non-commercial retention experience.

## Meeting brief

A merchant subscribes to a payment-notification Soundbox. If they call because it is not useful or want to cancel, the bot should handle the conversation, understand the reason, explain why continuing could help, resolve what it safely can, and escalate when required. Retaining the merchant is the primary objective.

## Delivered behavior

- Real browser microphone audio and streamed Gemini speech through LiveKit; English, Hindi and Hinglish.
- Neutral AI introduction and minimal owner/permission checks. The agent learns the actual concern instead of assuming cancellation from the selected account.
- Fuller retention explanations, usually 80–130 useful words, with a concrete example or practical step and one relevant question. Short questions, action confirmations and final summaries remain brief. The merchant can interrupt throughout.
- Separate guidance for low use, current rental concerns, competing alternatives and device faults. Follow-up answers shape the discussion; prior topics and merchant-reported checks are remembered.
- No retention offers, discounts, alternate plans, reduced rental, waivers, free trials or other incentives. New accounts contain no seeded offers. Historical offer records remain readable for compatibility but cannot authorize new changes.
- Ordinary first and second clear cancellation requests receive distinct retention responses. The third proceeds to cancellation confirmation. A final decision, refusal of further discussion, no-contact request, closed business or returned device takes priority immediately.
- A diagnostic acknowledgement is not a retention decision. An explicit instruction to keep the device can record retention; a generic yes requires the correct keep-plan question to have finished playing.
- Short business confirmation audio and captions are checked against the pending action before release. Generic confirmations require a worker-authenticated delivery receipt for that exact action and current turn. Rejected or interrupted questions cannot authorize a mutation.
- Synthetic support tickets include a handoff packet: concern, selected device, reported details/checks, retention topics, latest merchant decision, and next action. The UI says human review is pending, not that a live transfer occurred.
- Backend-confirmed outcomes, call records and measured response estimates persist. Docker Compose provides the one-command local handoff.

## Boundaries

This is a browser-based assignment demo. Accounts and account operations are synthetic. There is no live telephone integration, production billing, actual human-support connection or scheduled outbound callback. Human review and callbacks are records in the demo backend. No repair, refund, replacement or response deadline is promised.

The voice provider still depends on internet access, model entitlement and account quota. A running worker or passing compilation does not establish voice quality. The submitter performs the live checks in [demo-runbook.md](demo-runbook.md) and records results in [evaluation.md](evaluation.md). No new automated tests or provider calls are included in this change.
