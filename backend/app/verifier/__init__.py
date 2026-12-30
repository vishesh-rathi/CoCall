"""The Verifier: Claims gated and spotted in what is said, Findings from Materials and the web,
Verdicts and Corrections."""

from app.verifier.gates import Gates
from app.verifier.model import (
    SHOWN,
    Finding,
    MaterialCitation,
    Outcome,
    Source,
    Verdict,
    VerdictId,
    WebCitation,
)
from app.verifier.repository import VerdictRepository
from app.verifier.service import Verifier, VerifierLimits
from app.verifier.web import WebLimits

__all__ = [
    "SHOWN",
    "Finding",
    "Gates",
    "MaterialCitation",
    "Outcome",
    "Source",
    "Verdict",
    "VerdictId",
    "VerdictRepository",
    "Verifier",
    "VerifierLimits",
    "WebCitation",
    "WebLimits",
]
