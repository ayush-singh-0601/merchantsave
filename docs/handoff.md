# Reviewer handoff

## Start and explore

For the configured private handoff, keep the included `.env`. For the source-only package, set `GOOGLE_API_KEY` in your own `.env`. Run `docker compose up --build` and open [localhost:3000](http://localhost:3000). The API key must have access to the configured Live model; availability and quota depend on the provider account. Provider credentials are included only in the explicitly generated private handoff.

Choose a synthetic merchant and language. Start a call after accepting microphone consent. Describe a concern in your own words, complete the identity check, and continue the conversation. For example, a merchant can explain that transaction volume is too low to justify the rental. The agent should understand the reason, explain a relevant counter-use benefit or support option, and confirm the decision to continue on the existing plan. The resolution panel shows a backend-confirmed result; call history preserves the record.

The [final scope](assignment-scope.md) supersedes the original PRD's commercial-offer examples. Retention is the primary objective, supported by fuller explanations and practical follow-up from the [retention playbook](retention-playbook.md). Business confirmation questions remain short and tied to the exact pending action; a generic acknowledgement of a diagnostic question cannot record retention. The handoff panel and downloaded record carry the merchant's concern, reported checks, retention topics that finished playing, and the next human-review step.

Follow [demo-runbook.md](demo-runbook.md) for fresh extraction, manual scenarios and a recording outline. [evaluation.md](evaluation.md) lists what has actually been checked and what remains for manual review. Compilation and container health are not proof of a successful voice conversation.

This is a voice-first experience. Use headphones to reduce speaker echo. The timing panel reports estimated audio playout measurements, not a guaranteed provider latency or a benchmark result.

## Services and startup

| Service | Purpose | Host access |
| --- | --- | --- |
| `init` | Generates internal credentials and prepares volume permissions; exits successfully | None |
| `livekit` | Local audio and caption transport | Loopback TCP 7880/7881, UDP 7882 |
| `backend` | Migrates/seeds SQLite and runs the business API | Docker network only |
| `worker` | Connects LiveKit to Gemini and the workflow API | No published worker port |
| `web` | Serves the optimized Next.js app and API proxy | Loopback TCP 3000 |

Compose waits for initialization and backend/worker health before starting the web service. The worker waits for the media server socket before launching. It keeps one process warm for incoming calls, avoiding the SDK production default of warming one process per detected CPU. Log rotation limits each service to three 10 MB files. Application services run as an unprivileged user with dropped Linux capabilities.

The media server advertises a loopback WebRTC address. The worker shares its network namespace so that address is reachable from both the worker and the browser on the host. The backend uses the internal `ws://livekit:7880` address for room operations; it returns `ws://127.0.0.1:7880` to the browser. This separation is the only change to application connection routing. Existing local configuration still uses `LIVEKIT_URL` when no public URL is provided.

This design follows Docker's [dependency ordering](https://docs.docker.com/compose/how-tos/startup-order/) and LiveKit's documented [WebRTC ports](https://docs.livekit.io/transport/self-hosting/ports-firewall/). It targets a local reviewer session, not access from other computers.

## Configuration

Docker reads these values from the root `.env` or the invoking shell, except commercial offers, which are fixed to zero:

| Variable | Default | Meaning |
| --- | --- | --- |
| `GOOGLE_API_KEY` | Required | Gemini credential; supplied at runtime, never during image build |
| `GEMINI_MODEL` | `gemini-3.8-live` | Preserves the project's current model selection |
| `WEB_PORT` | `3000` | Web port on localhost; open the matching port in the browser |
| `STORE_TRANSCRIPTS` | `true` | Whether transcript text is persisted |
| `MAX_CALL_MINUTES` | `8` | Per-call limit |
| `MAX_DAILY_VOICE_MINUTES` | `300` | Daily budget with reservation for active calls |
| `MAX_RETENTION_OFFERS` | `0` | Commercial retention offers are disabled; charges stay unchanged |
| `VOICE_END_SILENCE_MS` | `300` | Existing end-of-speech setting |

Docker supplies internal API URLs and generated service/agent/LiveKit credentials. It does not use local `.env` values for those settings. Microphone consent stays required, audio recording stays disabled, and telephony stays disabled. Gemini credentials are provided only to the backend and worker; the browser receives a scoped room token. The web container mounts only its own internal credential file.

The current voice model, prompts, retention policy, caption reconciliation, and interruption behavior are preserved by this packaging work. The optional `VOICE_IDLE_PROCESSES` setting affects only worker process allocation; Compose sets it to one, while local development retains SDK defaults.

## Data and stopping

`docker compose down` stops containers and retains the named database and credential volumes. `docker compose up` reuses them. Stop a call from the UI before shutting down; a forced container stop can interrupt an active conversation. The worker has a 45-second drain window inside a 60-second container shutdown grace period.

Docker data is independent of `data/merchantsave.db` used by the local launcher. This keeps private local transcripts out of the reviewer environment. Initial accounts are seeded automatically on a fresh Docker database.

Only when you intentionally want to erase **all Docker conversations, account changes, and generated credentials**, run `docker compose down --volumes`. The next startup creates fresh synthetic accounts and credentials. This does not erase the separate local-development database.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Compose says `GOOGLE_API_KEY` is missing | Create `.env` beside `compose.yaml` and enter the key. Do not put it in source files. |
| A host port is already in use | Stop an existing development/Docker instance. `WEB_PORT` can move the web app, but the local media ports must also be available. |
| Services are still starting | First launch downloads images and installs locked dependencies. Inspect `docker compose ps -a` and `docker compose logs --tail=100`. An exited `init` service with code 0 is normal. |
| UI loads but the call cannot connect | Allow microphone access, open localhost on the Docker host, and inspect `docker compose logs --tail=100 worker livekit`. A remote browser is outside this configuration. |
| Gemini reports access, model, or quota errors | Check that the key's project can use `GEMINI_MODEL` and has available quota. Restart with `docker compose up -d` after changing configuration. |
| Daily voice allowance reached | The backend reserves a full call budget before starting a call. End active calls, wait for the next UTC day, or deliberately raise `MAX_DAILY_VOICE_MINUTES` for the review and recreate services. |
| Old local session appears after switching to Docker | Reload the page; unavailable session records are discarded. Docker has a separate database. |

Service health does not prove Gemini entitlement, microphone permission, or end-to-end voice quality. Those are checked through a real call. No automated conversation tests or voice-provider calls were added for this handoff.

## Engineering choices and scope

- **Natural speech with enforced decisions:** Gemini receives facts and conversation goals; FastAPI validates and commits business actions. The agent can persuade professionally without offering discounts, changing rental terms, or bypassing confirmation.
- **SQLite for a single-machine assignment:** durable transactions, WAL, and idempotency protect account updates. One backend process avoids introducing distributed database infrastructure for this scope.
- **Local LiveKit:** removes an additional cloud-account requirement while preserving the existing realtime audio stack. Gemini still requires internet access and an eligible API key.
- **Production web packaging:** standalone Next.js output carries the necessary runtime dependencies and static assets; development dependencies stay in the build stage. Both npm and Python dependency versions come from lockfiles.
- **Visible, auditable outcomes:** pending proposals and completed actions are distinguished. Captions, tool events, and confirmed outcomes explain what happened.

The application uses synthetic merchants and business operations. Human escalation records a synthetic support request; it does not connect to a real support desk. There is no production operator login, tenant isolation, real billing integration, or telephony. Remote deployment would require a secure origin, appropriate authentication, externally reachable media transport/TURN as needed, and a reviewed data-retention policy.
