"""Helpers (not tests): run a fresh process with only the variables a test gives it."""

import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
ALEMBIC = Path(sys.executable).parent / "alembic"


def run_isolated(args, env_vars: dict, cwd: Path):
    """Run a fresh process with exactly these variables (plus PATH), .env off."""
    env = {"PATH": os.environ.get("PATH", ""), "PYTHON_DOTENV_DISABLED": "1", **env_vars}
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
