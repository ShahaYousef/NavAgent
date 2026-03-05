"""
NavAgent (نافِذ) — Entry Point
==============================
Run with:
    streamlit run run.py

This script sets up sys.path and env vars, then delegates to the Streamlit
frontend app by exec()-ing frontend/app.py in the current module scope.
Using exec() is intentional: it allows Streamlit's hot-reload to re-execute
app.py on every script re-run without module-caching issues.
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

# ── Ensure project root is importable ───────────────────────────────────────
ROOT = Path(__file__).parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── Set NAVAGENT_DATA_DIR relative to project root if not already set ────────
if not os.getenv("NAVAGENT_DATA_DIR"):
    os.environ["NAVAGENT_DATA_DIR"] = str(ROOT / "data")

# ── Load .env from project root ──────────────────────────────────────────────
_env_file = ROOT / ".env"
if _env_file.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file, override=False)
    except ImportError:
        pass  # dotenv not installed; rely on shell environment

# ── Execute the Streamlit app ─────────────────────────────────────────────────
# Streamlit re-executes this entire file on every user interaction.
# exec() re-runs app.py each time, respecting Streamlit's execution model.
_app_file = ROOT / "frontend" / "app.py"
with open(_app_file, encoding="utf-8") as _fh:
    exec(  # noqa: S102
        compile(_fh.read(), str(_app_file), "exec"),
        {"__name__": "__main__", "__file__": str(_app_file)},
    )
