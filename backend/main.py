"""Compatibility entry point for scripts/dev.ps1 and existing local integrations."""
from backend.api import main as api

settings = api.settings


def lifespan(app):
    return api.local_lifespan(app, settings)


def health():
    return {"status": "ok", "mode": settings.app_mode}


app = api.app
