"""Install a verified official LiveKit binary and configure loopback-only voice transport."""
import hashlib
import io
import json
import platform
import secrets
import tarfile
from pathlib import Path

import httpx
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]


def setup():
    if platform.system() != "Linux":
        raise SystemExit("This installer supports Linux. Follow the official LiveKit local-server guide on other platforms.")
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if not arch:
        raise SystemExit("Unsupported CPU architecture for automatic installation.")
    target = ROOT / ".cache/bin/livekit-server"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with httpx.Client(follow_redirects=True, timeout=90) as client:
            response = client.get("https://api.github.com/repos/livekit/livekit/releases/latest")
            response.raise_for_status()
            release = response.json()
            assets = {a["name"]: a["browser_download_url"] for a in release["assets"]}
            archive_name = next(name for name in assets if name.endswith(f"linux_{arch}.tar.gz"))
            checksums = client.get(assets["checksums.txt"])
            checksums.raise_for_status()
            expected = next(line.split()[0] for line in checksums.text.splitlines() if line.split()[-1] == archive_name)
            archive = client.get(assets[archive_name])
            archive.raise_for_status()
            if hashlib.sha256(archive.content).hexdigest() != expected:
                raise SystemExit("LiveKit archive checksum failed; nothing was installed.")
            with tarfile.open(fileobj=io.BytesIO(archive.content), mode="r:gz") as package:
                member = next(m for m in package.getmembers() if m.isfile() and Path(m.name).name == "livekit-server")
                target.write_bytes(package.extractfile(member).read())
            target.chmod(0o755)
            (ROOT / ".cache/livekit-version").write_text(release["tag_name"] + "\n")
            print(f"Installed official LiveKit {release['tag_name']} after SHA-256 verification.")
    env = ROOT / ".env"
    if not env.exists():
        env.write_text((ROOT / ".env.example").read_text())
    env.chmod(0o600)
    values = dotenv_values(env)
    existing_cloud = bool(values.get("LIVEKIT_URL")) and values.get("LIVEKIT_LOCAL") != "true"
    if existing_cloud:
        print("Existing LiveKit connection preserved. Set LIVEKIT_LOCAL=true to opt into local transport.")
        return
    api_key = values.get("LIVEKIT_API_KEY") or "LK_LOCAL_" + secrets.token_hex(8)
    api_secret = values.get("LIVEKIT_API_SECRET") or secrets.token_urlsafe(36)
    for key, value in {"LIVEKIT_LOCAL": "true", "LIVEKIT_URL": "ws://127.0.0.1:7880",
                       "LIVEKIT_API_KEY": api_key, "LIVEKIT_API_SECRET": api_secret}.items():
        set_key(str(env), key, value)
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    config = data / "livekit.yaml"
    # JSON is valid YAML. Authentication material stays in this ignored owner-only file.
    config.write_text(json.dumps({"port": 7880, "bind_addresses": ["127.0.0.1"],
        "rtc": {"tcp_port": 7881, "port_range_start": 50000, "port_range_end": 50020,
                "use_external_ip": False}, "keys": {api_key: api_secret}, "logging": {"level": "warn"}}, indent=2))
    config.chmod(0o600)
    print("Loopback-only LiveKit configured. Local API credentials generated; values were not printed.")
    print("Start all services with npm run dev:voice. Gemini credentials must be present in .env.")


if __name__ == "__main__":
    setup()
