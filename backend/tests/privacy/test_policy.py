"""The one privacy policy (ADR 0024): its contents pinned to its version, and what it decides."""

import hashlib
import json

from app.privacy import (
    POLICY,
    WITHHELD,
    Action,
    Audience,
    Check,
    Destination,
    Kind,
    Policy,
    Redaction,
    may_go,
)

AADHAAR = "2345 6789 0124"
PHONE = "+91 98765 43210"

KNOWN_VERSIONS = {"1": "03c361b6d457a879", "2": "f70e0f760308abd1"}
"""Each version's fingerprint. A change to the policy changes its fingerprint: bump `version`
and add it here, so no change to what leaves, or to who reads what back, is silent."""


def fingerprint(policy: Policy) -> str:
    contents = {
        "actions": sorted(f"{k.value}/{d.value}={a.value}" for (k, d), a in policy.actions.items()),
        "restorable": {a.value: sorted(k.value for k in ks) for a, ks in policy.restorable.items()},
        "fail_modes": {c.value: m.value for c, m in policy.fail_modes.items()},
    }
    encoded = json.dumps(contents, sort_keys=True).encode()
    return hashlib.blake2b(encoded, digest_size=8).hexdigest()


def test_the_policy_cannot_change_without_a_new_version() -> None:
    assert KNOWN_VERSIONS.get(POLICY.version) == fingerprint(POLICY)


def test_the_policy_decides_every_kind_for_every_destination_and_every_check() -> None:
    assert {(k, d) for k in Kind for d in Destination} == set(POLICY.actions)
    assert set(Check) == set(POLICY.fail_modes)
    assert set(Audience) == set(POLICY.restorable)


def test_a_credential_is_redacted_everywhere_it_goes_and_restored_for_nobody() -> None:
    assert all(POLICY.action(Kind.CREDENTIAL, d) is not Action.PSEUDONYMISE for d in Destination)
    assert not any(POLICY.restores(Kind.CREDENTIAL, a) for a in Audience)


def test_an_aadhaar_comes_back_to_the_panel_but_never_to_the_whole_meeting() -> None:
    redaction = Redaction()
    sent = redaction.redact(f"Ravi: my Aadhaar is {AADHAAR}, phone {PHONE}")
    tag = sent[sent.index("<AADHAAR_1_") + 11 : sent.index("<AADHAAR_1_") + 13]
    written = f"Aadhaar <AADHAAR_1_{tag}>, phone <PHONE_1_{tag}>"

    assert redaction.restore(written, Audience.PANEL) == f"Aadhaar {AADHAAR}, phone {PHONE}"
    assert redaction.restore(written, Audience.MEETING) == f"Aadhaar {WITHHELD}, phone {PHONE}"


def test_an_aadhaar_the_model_writes_out_is_withheld_from_the_whole_meeting() -> None:
    redaction = Redaction()
    redaction.redact(f"Ravi said {AADHAAR}")

    assert AADHAAR not in redaction.restore(f"Aadhaar {AADHAAR}", Audience.MEETING)


def test_nothing_the_policy_blocks_goes_to_a_web_search_or_keyterms() -> None:
    for destination in (Destination.WEB_SEARCH, Destination.KEYTERMS):
        assert may_go("Acme pricing 2026", destination)
        assert not may_go(f"call {PHONE}", destination)
        assert not may_go("call <PHONE_1>", destination)
        assert not may_go(f"call {WITHHELD}", destination)
