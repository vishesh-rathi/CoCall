"""One module per group of routes, and where `app.main` mounts each: a new group is a row here."""

from app.api.routes import (
    artifacts,
    asks,
    auth,
    chat,
    deck_themes,
    export,
    ingest,
    materials,
    meetings,
    transcript,
    verdicts,
    voice,
)

PANEL = (
    auth.router,
    meetings.router,
    transcript.router,
    export.router,
    materials.router,
    asks.router,
    artifacts.router,
    deck_themes.router,
    verdicts.router,
    voice.panel_router,
    chat.router,
)
"""What the frontend calls, under `/api`."""
RECALL = (ingest.router, voice.router)
"""What Recall's bot connects to and loads, each address carrying its meeting's token."""
DEVELOPMENT = voice.development_router
