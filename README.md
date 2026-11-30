# MerchantSave

**A real-time voice agent for merchant support and retention.**

MerchantSave helps merchants troubleshoot or decide whether to keep a Soundbox, the speaker that announces incoming payments at a shop counter. Built as a full-stack interview project, it runs live browser calls in English, Hindi, and Hinglish and records the merchant’s confirmed decision.

## Engineering highlights

- **Real-time speech.** Gemini Live streams speech through LiveKit. Merchants can interrupt naturally, and the Next.js console shows captions, workflow activity, and estimated response times.
- **Business rules in the API.** FastAPI verifies account access, supplies account facts and conversation goals, and commits confirmed decisions. It enforces device ownership and uses idempotency keys so a retry cannot duplicate an action.
- **Confirmation tied to audio playback.** A generic “yes” can confirm a pending action only after the voice worker records that its exact question finished playing for the current turn. An interrupted confirmation cannot authorize the action.
- **Visible outcomes.** The console shows whether the merchant chose to keep the device, requested cancellation, or needs human review. SQLite preserves call history, and exported records include support handoff details when available.

## Run locally

You’ll need Git, Docker with Compose v2.20+, and a Gemini API key with access to the configured Live model. Compose runs LiveKit locally and seeds synthetic merchant accounts.

```sh
git clone https://github.com/ayush-singh-0601/merchantsave.git
cd merchantsave
cp .env.example .env
```

Set `GOOGLE_API_KEY` in `.env`, then start the stack.

```sh
docker compose up --build
```

Open [the call console](http://localhost:3000) on the computer running Docker. Choose a merchant and language, check the consent box, and select **Start call**. Allow microphone access when your browser prompts you.

### Try a call

> “I’m thinking of returning my Soundbox. We only get five or six payments a day.”

Answer the agent’s follow-up, then say whether you want to keep the device. Open **Call history** to see the recorded outcome. The demo uses synthetic accounts and actions, and retention guidance stays within the merchant’s current plan. The runbook includes cancellation, device faults, and language switching. [Demo runbook](docs/demo-runbook.md)

## Architecture

```mermaid
flowchart LR
    Web["Browser · Next.js"] <-->|"Audio and captions"| LK["LiveKit"]
    LK <-->|"Media"| Worker["Python voice worker"]
    Worker <-->|"Streaming speech"| Gemini["Gemini Live"]
    Web <-->|"API and session events"| API["FastAPI · business policy"]
    Worker <-->|"Facts and confirmed actions"| API
    API <--> DB[(SQLite)]
```

| Code | Responsibility |
| --- | --- |
| [`apps/web`](apps/web) | Next.js call console, call history, and API proxy |
| [`services/voice_agent`](services/voice_agent) | LiveKit and Gemini integration, interruptions, and playback checks |
| [`services/backend/app`](services/backend/app) | FastAPI account workflows, session events, and SQLite persistence |
| [`compose.yaml`](compose.yaml) | Local service startup, health checks, and persistent volumes |

## Verification and project notes

TypeScript and Ruff checks passed for the published source. Fresh Docker startup and end-to-end voice scenarios are pending manual verification. [Evidence scorecard](docs/evaluation.md)

[Architecture notes](docs/architecture.md) · [Configuration and troubleshooting](docs/handoff.md) · [Assignment scope](docs/assignment-scope.md)
