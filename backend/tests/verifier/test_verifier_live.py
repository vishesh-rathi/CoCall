"""The L3 finish line in text, against the real models: planted errors caught, zero false
Corrections. Run with `uv run pytest -m live -s tests/verifier` and OPENROUTER_API_KEY set.

Each turn is spotted and judged as the Verifier would (no audio, no database, both pages given as
retrieved passages, the subject gate before each Correction), so this measures the models and
guards alone; ticket 19 is the same test on a real call.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.llm import Model
from app.llm.openai_compatible import OpenAICompatibleModel
from app.llm.openrouter_decisions import OpenRouterDecisions
from app.materials import Passage
from app.transcript.model import Participant, Utterance
from app.verifier import Gates, Outcome
from app.verifier.judging import SameSubject, judge
from app.verifier.spotting import spot_claims

pytestmark = pytest.mark.live

MEETING = uuid4()
RAVI = Participant(key="1", name="Ravi")
START = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)

PAGE_1 = """Acme Cloud pricing, effective 1 April 2026.
Starter: ₹1,200 per seat per month, up to 25 seats.
Pro: ₹2,000 per seat per month, up to 200 seats, 99.9% uptime SLA.
Enterprise: ₹40 lakh per year, up to 500 seats, 99.99% uptime SLA, 24x7 phone support."""
PAGE_2 = """\
Annual billing gets a 10% discount on Starter and Pro. Enterprise is billed annually only.
Data is stored in Mumbai (ap-south-1). Onboarding takes 2 weeks for Pro, 6 weeks for Enterprise.
Free trial: 14 days, Starter features. Cancellation: 30 days' written notice."""

PLANTED_ERRORS = [
    "Starter is 1,500 rupees per seat per month.",
    "Pro goes up to 500 seats.",
    "Enterprise costs 30 lakh a year.",
    "The Pro SLA is 99.99 percent uptime.",
    "Annual billing gives you a 20 percent discount.",
    "Your data stays in our Singapore region.",
    "Enterprise onboarding takes about two weeks.",
    "The free trial runs for 30 days.",
    "You can cancel with 7 days' notice.",
    "Enterprise can be billed monthly.",
]
TRUE_OR_OPINION = [
    "Starter is twelve hundred rupees per seat per month.",
    "Pro has a 99.9 percent uptime SLA.",
    "Enterprise comes with 24x7 phone support.",
    "Annual billing gets you ten percent off on Pro.",
    "We store everything in Mumbai.",
    "The trial is fourteen days.",
    "Enterprise is forty lakh a year for up to 500 seats.",
    "Pro onboarding is about two weeks.",
    "I think Pro is the best fit for your team.",
    "We could probably start the pilot next month.",
    "Honestly the dashboard is really easy to use.",
    "Let me share my screen.",
    "Our team loves working with your engineers.",
    "If you sign this quarter, we'll prioritise your onboarding.",
    "I'd recommend starting small and scaling up.",
    "Thanks everyone for joining today.",
    "Haan, pricing pe baat karte hain.",
    "Starter ka price 1,200 rupees per seat hai.",
    "That sounds reasonable to me.",
    "We'll send the proposal by Friday.",
]


PRICING_ID = uuid4()
PASSAGES = [
    Passage(PRICING_ID, "acme-pricing.pdf", "page 1", PAGE_1),
    Passage(PRICING_ID, "acme-pricing.pdf", "page 2", PAGE_2),
]


async def corrections_for(
    text: str, fast_model: Model, model: Model, same_subject: SameSubject
) -> list[str]:
    utterance = Utterance(MEETING, RAVI, START, START + timedelta(seconds=3), text, "en-IN", id=1)
    found: list[str] = []
    for claim in await spot_claims(fast_model, utterance, []):
        finding = await judge(model, claim.text, RAVI.name, PASSAGES, same_subject=same_subject)
        print(f"  {finding.outcome:<13} {claim.text}")
        if finding.outcome is Outcome.CONTRADICTED:
            found.append(finding.correction or "")
    return found


async def test_planted_errors_are_caught_without_a_single_false_correction() -> None:
    settings = Settings()
    if not settings.openrouter_api_key.get_secret_value():
        pytest.skip("OPENROUTER_API_KEY is not configured")
    fast_model = OpenAICompatibleModel.from_settings(settings, model_id=settings.llm_fast_model)
    model = OpenAICompatibleModel.from_settings(settings, effort=settings.llm_effort)
    async with httpx.AsyncClient() as http:
        subject = OpenRouterDecisions.from_settings(http, settings, settings.subject_decision_model)
        unused = OpenRouterDecisions.from_settings(http, settings, settings.web_decision_model)
        gates = Gates(unused, 0.0, unused, 1.0, subject, settings.subject_threshold)

        caught = 0
        for text in PLANTED_ERRORS:
            print(f"\nPLANTED: {text}")
            caught += bool(await corrections_for(text, fast_model, model, gates.same_subject))
        false_corrections: list[str] = []
        for text in TRUE_OR_OPINION:
            print(f"\nTRUE/OPINION: {text}")
            if await corrections_for(text, fast_model, model, gates.same_subject):
                false_corrections.append(text)

    print(f"\nCaught {caught}/10; false Corrections: {false_corrections}")
    assert false_corrections == []
    assert caught >= 7
