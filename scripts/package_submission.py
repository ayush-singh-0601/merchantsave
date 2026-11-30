"""Package the source; include configured credentials only with --include-env."""
import argparse
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (
    "README.md", ".env.example", ".gitignore", ".dockerignore", "compose.yaml",
    "package.json", "package-lock.json", "pyproject.toml", "uv.lock",
    "getkarta_merchant_retention_voice_agent_prd.md",
)
SOURCE_DIRS = (
    "apps/web/app", "apps/web/components", "apps/web/lib", "apps/web/public",
    "services", "scripts", "docker", "docs",
)
WEB_FILES = ("package.json", "next.config.ts", "next-env.d.ts", "tsconfig.json", "postcss.config.mjs")
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".css", ".mjs", ".json", ".md", ".svg", ".Dockerfile"}


def package(include_env: bool = False):
    files = [ROOT / name for name in ROOT_FILES]
    files.extend(ROOT / "apps/web" / name for name in WEB_FILES)
    for directory in SOURCE_DIRS:
        files.extend(path for path in (ROOT / directory).rglob("*")
                     if path.is_file() and path.suffix in SOURCE_SUFFIXES
                     and not any(part.startswith(".") or part in ("__pycache__", "node_modules")
                                 for part in path.relative_to(ROOT / directory).parts))
    if include_env:
        env = ROOT / ".env"
        if not env.is_file():
            raise SystemExit("The configured .env file is missing; a private handoff cannot be created.")
        files.append(env)
    filename = "merchantsave-private-handoff.zip" if include_env else "merchantsave-submission.zip"
    output = ROOT / "dist" / filename
    output.parent.mkdir(exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=output.parent, prefix=".handoff-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
                for path in sorted(set(files)):
                    if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                        raise ValueError(f"Refusing to package a linked file: {path.relative_to(ROOT)}")
                    archive.write(path, Path("merchantsave") / path.relative_to(ROOT))
                if include_env:
                    archive.writestr("merchantsave/PRIVATE_HANDOFF.md", PRIVATE_GUIDE)
        temporary.chmod(0o600 if include_env else 0o644)
        os.replace(temporary, output)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    print(f"Created {output.relative_to(ROOT)} ({output.stat().st_size / 1024:.0f} KB)")
    if include_env:
        print("Private handoff includes the configured .env and credentials. Values were not printed.")
    else:
        print("Source-only handoff excludes .env and credentials.")
    print("Both packages exclude local conversations, databases, dependencies, and build output.")


PRIVATE_GUIDE = """# Configured private handoff

This archive includes the configured `.env`, including the supplied Gemini API key
and local LiveKit connection credentials. Share this copy only with the intended reviewer.

1. Extract the archive and open a terminal in the `merchantsave` folder.
2. Keep the included `.env`; do not replace it with `.env.example`.
3. With Docker Desktop or Docker Engine and Compose installed, run:

   ```sh
   docker compose up --build
   ```

4. Open http://localhost:3000 when the web service is ready.

Docker starts all services, generates its own internal credentials, and initializes
fresh synthetic merchant accounts. The provided Gemini key is loaded at runtime;
it is not copied into a Docker image. The default Compose setup uses local LiveKit
and does not require a LiveKit Cloud account.

See README.md and docs/handoff.md for architecture, operation, and troubleshooting.
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-env", action="store_true", help="Include .env in a private configured handoff")
    package(include_env=parser.parse_args().include_env)
