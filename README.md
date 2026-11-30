# MerchantSave

**A multilingual voice agent that helps merchants resolve Soundbox concerns and stay for the right reasons.**

Built for the [final merchant retention assignment scope](docs/assignment-scope.md), MerchantSave combines a live conversation workspace with a backend that verifies account details, keeps retention non-commercial, and records confirmed outcomes. It supports English, Hindi, and Hinglish through Gemini Live and LiveKit. The original planning PRD is retained for reference; the final scope supersedes its offer-related examples.

## Start with Docker

Requires **Docker Engine with Compose v2.20+**, or Docker Desktop using Linux containers, and a **Gemini API key with access to the configured Live model**. Internet access is needed for image downloads and Gemini. No local Node.js, Python, or LiveKit installation is needed.

1. **If you received the configured private handoff, keep its included `.env` and proceed to step 2.** Otherwise, copy `.env.example` to `.env` and set `GOOGLE_API_KEY` to your own key. On macOS/Linux: `cp .env.example .env`. On PowerShell: `Copy-Item .env.example .env`. Keep an existing configured `.env` if you already have one.
2. From the project folder, run:

   ```sh
   docker compose up --build
   ```

3. Open **[http://localhost:3000](http://localhost:3000)** once the web service is ready. Allow microphone access when starting a call.

The first launch builds the application, generates internal credentials, initializes synthetic merchant accounts, and starts all services. Later launches reuse the images and saved data. A LiveKit Cloud account is **not required**. The web app is a production build; development reloaders are disabled in Docker.

Stop any existing `npm run dev` instance before starting Docker: both use ports 3000 and 7880. The Docker setup is for a browser on the **same computer** as Docker. See the [handoff guide](docs/handoff.md) for configuration, troubleshooting, and scope.

## What to explore

- **Live call console:** choose a merchant and language, consent to microphone use, and speak naturally. Captions, tool activity, and estimated response timing appear alongside the conversation.
- **Retention as the primary objective:** fuller, situation-specific explanations, useful examples, diagnostic questions and safe practical help build toward an informed decision to continue. The [reason-specific playbook](docs/retention-playbook.md) supplies facts and goals rather than a memorized script. Discounts, cheaper plans and other incentives are disabled. Final cancellation decisions are respected.
- **Confirmed actions:** identity checks, device ownership, played-question receipts, explicit confirmation and idempotency are enforced by the backend. A diagnostic “yes” does not confirm retention; business questions and final summaries are checked before their audio is released.
- **Useful support handoff:** a synthetic ticket includes the concern, reported checks, audible retention topics, latest decision and next action. Human review is shown as pending; no live transfer is claimed.
- **Call history:** review outcomes and download conversation records. SQLite retains records across ordinary restarts.

Accounts, plan changes, cancellations, support tickets, and callbacks are synthetic. The project does not make real phone calls or change real merchant accounts. Audio recording is disabled; transcripts are saved by default.

## How it fits together

```mermaid
flowchart LR
  Browser[Browser · Next.js workspace] <-->|Audio / captions| LiveKit[Local LiveKit server]
  LiveKit <-->|Audio / captions| Worker[Python voice worker]
  Worker <-->|Realtime speech| Gemini[Gemini Live]
  Browser <-->|API proxy / event stream| Backend[FastAPI · business policy]
  Worker <-->|Authenticated workflow| Backend
  Backend <--> SQLite[(SQLite · persistent volume)]
```

Gemini handles conversational speech. The backend owns business decisions and returns verified facts and the next conversation goal. The model cannot directly commit account changes. [Architecture details →](docs/architecture.md)

| Component | Location | Responsibility |
| --- | --- | --- |
| Next.js / React | `apps/web` | Call console, history, captions, server-side API proxy |
| FastAPI / SQLAlchemy | `services/backend/app` | Policy, authorization, session events, durable records |
| LiveKit / Gemini worker | `services/voice_agent` | Realtime conversation, workflow tools, interruption handling |
| Docker packaging | `compose.yaml`, `docker` | Production builds, startup ordering, credentials, persistent storage |
| Developer utilities | `scripts` | Local launcher, media-server installation, clean submission archive |

## Everyday Docker commands

```sh
# Start in the background and wait for service health checks.
docker compose up --build -d --wait

# Inspect service status and recent voice-worker logs.
docker compose ps
docker compose logs --tail=100 worker

# Stop the app; saved conversations and credentials are retained.
docker compose down
```

The `init` service completing with exit code `0` is expected. Health checks establish service availability; the first live call validates Gemini access and microphone transport. Changes to `.env` take effect with `docker compose up -d`, which recreates affected services.

## Local development

For the existing development workflow, use Linux with Node.js 22.22+ (or a newer supported LTS), Python 3.12, npm, and uv. Docker is the portable handoff path.

```sh
npm ci
uv sync --extra voice
# Copy .env.example to .env and set GOOGLE_API_KEY if this is a fresh checkout.
npm run setup:local-voice
npm run dev
```

The launcher starts the web app, backend, local media server, and voice worker. `npm run dev:voice` is an alias. Local data lives in `data/merchantsave.db`; Docker uses its own named volume and does not import local conversation history. For LiveKit Cloud in the development workflow, configure its URL/key/secret and set `LIVEKIT_LOCAL=false`.

Compile with `npm run build`; check TypeScript with `npm run typecheck`. The Docker web image builds the same application with locked npm dependencies. Python dependencies are installed from `uv.lock`.

## Submission

The [handoff guide](docs/handoff.md) covers operational choices and known boundaries. Use the [demo runbook](docs/demo-runbook.md) for fresh Docker startup and a live recording outline, and the [evidence scorecard](docs/evaluation.md) to record manual results. These distinguish completed static checks from live behavior that still needs verification. To create a source-only archive:

```sh
python3 scripts/package_submission.py
```

This writes `dist/merchantsave-submission.zip` containing source, lockfiles, Docker configuration, the PRD, documentation, and `.env.example`. Your `.env`, API keys, database, previous conversations, dependencies, and build output are excluded. The recipient supplies their own Gemini key.

For a configured private handoff that includes the current `.env` and API credentials:

```sh
python3 scripts/package_submission.py --include-env
```

This creates `dist/merchantsave-private-handoff.zip` with a short `PRIVATE_HANDOFF.md` startup guide. Its recipient can run the Docker command immediately after extraction. Share this credential-bearing copy only with the intended reviewer; Docker still excludes `.env` from image builds.
