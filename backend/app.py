"""Vercel-recognized entrypoint for the HYDROSENTRY API."""
from fastapi import FastAPI

try:
    from .main import app as backend_app
except ImportError:
    from main import app as backend_app

# The child application retains all API routes and its middleware.
# Vercel sets VERCEL=1, so the child lifespan intentionally does no local DDL.
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/", backend_app)
