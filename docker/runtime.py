"""Container initialization and launch; no application or conversation policy lives here."""
import json
import os
import secrets
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

APP_UID = 10001
CREDENTIAL_NAMES = ("SERVICE_API_KEY", "AGENT_API_KEY", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")


def write_private(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chown(path.parent, APP_UID, APP_UID)
    path.parent.chmod(0o750)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    os.chown(temporary, APP_UID, APP_UID)
    temporary.chmod(0o400)
    temporary.replace(path)


def initialize():
    os.umask(0o077)
    canonical = Path("/runtime/backend/credentials.json")
    if canonical.exists():
        credentials = json.loads(canonical.read_text())
        if any(not isinstance(credentials.get(key), str) or len(credentials[key]) < 32
               for key in CREDENTIAL_NAMES):
            raise SystemExit("Stored internal credentials are invalid; restore the configuration volume.")
    else:
        credentials = {key: secrets.token_urlsafe(36) for key in CREDENTIAL_NAMES}
    for role in ("backend", "worker", "web"):
        selected = {"SERVICE_API_KEY": credentials["SERVICE_API_KEY"]} if role == "web" else credentials
        write_private(Path(f"/runtime/{role}/credentials.json"), selected)
    # JSON is also YAML. Loopback ICE is reachable from the host browser and the
    # worker, which shares this media server's network namespace in Compose.
    write_private(Path("/runtime/livekit/livekit.yaml"), {
        "port": 7880,
        "bind_addresses": ["0.0.0.0"],
        "rtc": {"tcp_port": 7881, "udp_port": 7882, "node_ip": "127.0.0.1",
                "use_external_ip": False, "enable_loopback_candidate": True},
        "keys": {credentials["LIVEKIT_API_KEY"]: credentials["LIVEKIT_API_SECRET"]},
        "logging": {"level": "warn"},
    })
    data = Path("/app/data")
    data.mkdir(parents=True, exist_ok=True)
    os.chown(data, APP_UID, APP_UID)
    data.chmod(0o750)
    print("Internal credentials and persistent storage are ready. No credentials were printed.")


def launch(role: str):
    credentials = json.loads(Path("/run/merchantsave/credentials.json").read_text())
    if any(not isinstance(credentials.get(key), str) or not credentials[key] for key in CREDENTIAL_NAMES):
        raise SystemExit("Internal credentials are missing. Run docker compose up --build.")
    os.environ.update({key: credentials[key] for key in CREDENTIAL_NAMES})
    if role == "backend":
        command = [sys.executable, "-m", "uvicorn", "services.backend.app.main:app",
                   "--host", "0.0.0.0", "--port", "8000"]
    else:
        endpoint = urlparse(os.environ["LIVEKIT_URL"])
        deadline = time.monotonic() + 60
        while True:
            try:
                with socket.create_connection((endpoint.hostname, endpoint.port or 7880), timeout=2):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise SystemExit("LiveKit did not become reachable within 60 seconds.") from None
                time.sleep(1)
        command = [sys.executable, "-m", "services.voice_agent.agent", "start", "--drain-timeout", "45"]
    os.execvpe(command[0], command, os.environ)


def health(role: str):
    url = "http://127.0.0.1:8000/health" if role == "backend" else "http://127.0.0.1:8081/"
    try:
        with urlopen(url, timeout=3) as response:
            if response.status != 200:
                raise SystemExit(1)
    except OSError:
        raise SystemExit(1) from None


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "init":
        initialize()
    elif action in ("backend", "worker"):
        launch(action)
    elif action == "health" and len(sys.argv) == 3 and sys.argv[2] in ("backend", "worker"):
        health(sys.argv[2])
    else:
        raise SystemExit("Usage: runtime.py init|backend|worker|health backend|health worker")
