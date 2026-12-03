"""Root Vercel ASGI entrypoint; delegates all routes to backend.main."""
from fastapi import FastAPI
from backend.main import app as backend_app

app = FastAPI(
    title="HYDROSENTRY API",
    description="Vercel entrypoint for the HYDROSENTRY backend.",
)
app.mount("/", backend_app)
