"""Small, dependency-free .env loader for local credentials and settings.

Only ``KEY=VALUE`` lines are supported (optional ``export`` prefix, optional
single/double quotes). Existing environment variables win, so a shell export
is never overridden by a file. Secrets stay in the gitignored ``.env``.
"""

from __future__ import annotations

import os
from pathlib import Path


def _candidate_paths() -> list[Path]:
    override = os.environ.get("SVAF_ENV_FILE")
    if override:
        return [Path(override)]
    return [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    ]


def load_env() -> list[Path]:
    """Load the first existing .env; returns the files applied."""
    applied: list[Path] = []
    seen: set[Path] = set()
    for path in _candidate_paths():
        try:
            path = path.resolve()
        except OSError:
            continue
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if not key or key in os.environ:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            os.environ[key] = value
        applied.append(path)
    return applied
