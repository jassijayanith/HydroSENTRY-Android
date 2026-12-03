"""Vercel entry point for the HYDROSENTRY FastAPI application."""
import sys
from pathlib import Path

# The application and its compatibility modules live in ./backend.
_BACKEND_DIR = str(Path(__file__).resolve().parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from main import app  # noqa: E402,F401
