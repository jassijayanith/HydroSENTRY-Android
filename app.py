"""Root FastAPI entrypoint for Vercel deployment."""
from fastapi import FastAPI
from backend.main import app as backend_app

# Re-export the real backend application (including its routes and lifespan).
app: FastAPI = backend_app
