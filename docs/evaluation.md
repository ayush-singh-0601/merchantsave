# Submission evidence

Status for this change: Python static checks and a production web compilation are checked separately below. Live calls, a fresh Docker launch, measured conversation results and a demo video require the submitter's manual review. No automated tests or provider calls are run as part of this update.

| Check | Status | Evidence / limitation |
| --- | --- | --- |
| Python syntax and Ruff | Passed | Source parsing and Ruff; no application workflows executed. |
| Production web compilation | Passed | Optimized Next.js build and TypeScript compilation completed successfully. |
| Compose configuration syntax | Passed | YAML parses and contains the five expected services; this is not a container runtime check. |
| Package content/configuration review | Passed | Required files present and archive contents compared with source. Local conversations/build output excluded; credentials included only in the private configured archive. |
| Fresh Docker startup from extracted archive | Not run | Docker executable/daemon is unavailable in this environment. Follow `demo-runbook.md` on the review machine. |
| Live voice after these changes | Not run | Reserved for the submitter's manual check. Earlier saved calls do not prove the changed behavior. |
| Screen recording | Not recorded | Follow the recording outline in `demo-runbook.md`; do not substitute a simulated video for live evidence. |

## Manual scorecard

Record the session ID, outcome and observation for each actual call. Use a fresh active account when prior calls changed device state. Do not reset real review data just to obtain a favorable outcome.

| Scenario | Expected observation | Session / result |
| --- | --- | --- |
| Low use; merchant chooses to stay | Discover the routine, give relevant longer reasoning, handle a new objection, record explicit agreement on the current plan | Not run |
| Cost concern | Explain verified charges and practical value; no offer, discount or promised saving | Not run |
| Hindi/Hinglish return request | Recognize spaced Soundbox names and common transaction spellings; remember the reason | Not run |
| Diagnostic yes | A yes to a factual question does not record retention | Not run |
| Persistent / final cancellation | Follow bounded retention; final refusal goes directly to the correct cancellation confirmation | Not run |
| Wrong confirmation narration | A ticket confirmation cannot be played as cancellation; no action on an interrupted/mismatched question | Not run |
| Faulty unit | Safe one-step discovery/checks; ticket includes the reported symptom and attempts; no guaranteed repair | Not run |
| Billing / human request | Human review requested, correct reference and handoff packet; no live-transfer claim | Not run |
| Multiple devices | Choose the intended counter; no ambiguous action | Not run |
| Noise / barge-in / language switch | Listen to a meaningful interruption, preserve context, avoid repeated captions and silent replies | Not run |

For the manual calls, note estimated response p50/p95 and sample count, interruptions, repeated questions, incorrect intents and silent turns. The UI estimate is not a laboratory audible-latency measurement. Do not claim a retention rate from a handful of staged conversations.
