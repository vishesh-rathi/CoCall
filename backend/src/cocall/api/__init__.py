"""FastAPI app: HTTP routes, auth, Recall ingest websocket, Panel websocket."""

from cocall.api.app import InsecureConfigurationError, create_app
from cocall.api.ingest import ingest_url

__all__ = [
    "InsecureConfigurationError",
    "create_app",
    "ingest_url",
]
