import asyncio
import base64
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from jwt.algorithms import RSAAlgorithm
from starlette.requests import Request

from app.clerk import SESSION_COOKIE, ClerkAuthenticator
from app.core.identity import Identity, IdentityUnavailableError
from tests.fakes.clock import FakeClock

CLERK_API = "https://api.clerk.com/v1"
FRONTEND = "https://app.cocall.example"
USER_ID = "user_2abc"


@dataclass
class SigningKey:
    kid: str
    private: RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )

    def jwk(self) -> dict[str, Any]:
        public: dict[str, Any] = RSAAlgorithm.to_jwk(self.private.public_key(), as_dict=True)
        return public | {"kid": self.kid, "alg": "RS256", "use": "sig"}

    def token(self, **overrides: Any) -> str:
        return jwt.encode(
            claims(**overrides), self.private, algorithm="RS256", headers={"kid": self.kid}
        )

    def public_pem(self) -> bytes:
        return self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )


def claims(**overrides: Any) -> dict[str, Any]:
    """A Clerk session token's claims, issued now; an override of None leaves the claim out."""
    now = int(time.time())
    issued: dict[str, Any] = {
        "sub": USER_ID,
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "azp": FRONTEND,
        "sid": "sess_1",
        "v": 2,
    } | overrides
    return {name: value for name, value in issued.items() if value is not None}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def forged(alg: str, kid: str, secret: bytes = b"") -> str:
    """Valid claims under a header naming `alg`, signed as HMAC-SHA256 with `secret` (or not at
    all for `none`): what an attacker can make without Clerk's private key."""
    header = _b64(json.dumps({"alg": alg, "typ": "JWT", "kid": kid}).encode())
    payload = _b64(json.dumps(claims()).encode())
    signing_input = f"{header}.{payload}".encode()
    if alg == "none":
        return f"{header}.{payload}."
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(signature)}"


def clerk_user(
    *, verified: bool = True, first: str | None = "Asha", last: str | None = "Rao"
) -> dict[str, Any]:
    return {
        "id": USER_ID,
        "first_name": first,
        "last_name": last,
        "primary_email_address_id": "idn_primary",
        "email_addresses": [
            {
                "id": "idn_other",
                "email_address": "old@example.com",
                "verification": {"status": "verified"},
            },
            {
                "id": "idn_primary",
                "email_address": "asha@example.com",
                "verification": {"status": "verified" if verified else "unverified"},
            },
        ],
    }


@pytest.fixture
def key() -> SigningKey:
    return SigningKey(kid="ins_key_1")


@pytest.fixture
def clerk(key: SigningKey) -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=CLERK_API, assert_all_called=False) as router:
        router.get("/jwks", name="jwks").respond(json={"keys": [key.jwk()]})
        router.get(f"/users/{USER_ID}", name="user").respond(json=clerk_user())
        yield router


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def authenticator(
    clerk: respx.MockRouter, clock: FakeClock
) -> AsyncIterator[ClerkAuthenticator]:
    async with httpx.AsyncClient() as http:
        yield ClerkAuthenticator(
            http, secret_key="sk_test_123", authorized_party=FRONTEND, clock=clock
        )


def request(*, cookie: str | None = None, bearer: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if cookie is not None:
        headers.append((b"cookie", f"{SESSION_COOKIE}={cookie}".encode()))
    if bearer is not None:
        headers.append((b"authorization", f"Bearer {bearer}".encode()))
    return Request({"type": "http", "headers": headers})


async def test_a_valid_session_cookie_is_the_users_verified_primary_email(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter
) -> None:
    identity = await authenticator.identify(request(cookie=key.token()))

    assert identity == Identity(user_id=USER_ID, email="asha@example.com", name="Asha Rao")
    assert clerk["user"].calls.last.request.headers["authorization"] == "Bearer sk_test_123"


async def test_a_bearer_token_is_accepted_too(
    authenticator: ClerkAuthenticator, key: SigningKey
) -> None:
    identity = await authenticator.identify(request(bearer=key.token()))

    assert identity is not None


async def test_without_a_session_token_nobody_is_signed_in(
    authenticator: ClerkAuthenticator, clerk: respx.MockRouter
) -> None:
    assert await authenticator.identify(request()) is None
    assert not clerk["jwks"].called


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"exp": -60}, id="expired"),
        pytest.param({"nbf": +60}, id="not yet valid"),
        pytest.param({"azp": "https://evil.example"}, id="another authorized party"),
        pytest.param({"sts": "pending"}, id="pending session tasks"),
    ],
)
async def test_a_token_that_does_not_hold_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey, claims: dict[str, Any]
) -> None:
    # `exp` and `nbf` are offsets from when the test runs, not from when it was collected.
    now = int(time.time())
    timed = {k: now + v if k in ("exp", "nbf") else v for k, v in claims.items()}
    assert await authenticator.identify(request(cookie=key.token(**timed))) is None


@pytest.mark.parametrize("missing", ["sub", "exp", "iat", "sid", "azp"])
async def test_a_token_missing_a_required_claim_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey, missing: str
) -> None:
    token = key.token(**{missing: None})

    assert await authenticator.identify(request(cookie=token)) is None


@pytest.mark.parametrize(("expired_s_ago", "accepted"), [(2, True), (30, False)])
async def test_a_token_expired_within_the_allowed_clock_skew_is_still_accepted(
    authenticator: ClerkAuthenticator, key: SigningKey, expired_s_ago: int, accepted: bool
) -> None:
    token = key.token(exp=int(time.time()) - expired_s_ago)

    assert (await authenticator.identify(request(cookie=token)) is not None) is accepted


async def test_an_unsigned_token_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey
) -> None:
    assert await authenticator.identify(request(cookie=forged("none", key.kid))) is None


async def test_a_token_signed_with_the_public_key_as_an_hmac_secret_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey
) -> None:
    for secret in (key.public_pem(), json.dumps(key.jwk()).encode()):
        token = forged("HS256", key.kid, secret)

        assert await authenticator.identify(request(cookie=token)) is None


@pytest.mark.parametrize("alg", ["RS512", "PS256"])
async def test_a_token_signed_with_clerks_key_under_another_algorithm_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey, alg: str
) -> None:
    token = jwt.encode(claims(), key.private, algorithm=alg, headers={"kid": key.kid})

    assert await authenticator.identify(request(cookie=token)) is None


async def test_a_token_without_sts_is_accepted(
    authenticator: ClerkAuthenticator, key: SigningKey
) -> None:
    assert await authenticator.identify(request(cookie=key.token(sts=None))) is not None


async def test_a_token_signed_by_someone_else_is_refused(
    authenticator: ClerkAuthenticator,
) -> None:
    forged = SigningKey(kid="ins_key_1").token()

    assert await authenticator.identify(request(cookie=forged)) is None


async def test_a_malformed_token_is_refused(authenticator: ClerkAuthenticator) -> None:
    assert await authenticator.identify(request(cookie="not-a-jwt")) is None


async def test_an_unknown_key_id_refetches_clerks_keys_at_most_once_a_minute(
    authenticator: ClerkAuthenticator,
    key: SigningKey,
    clerk: respx.MockRouter,
    clock: FakeClock,
) -> None:
    assert await authenticator.identify(request(cookie=key.token())) is not None
    rotated = SigningKey(kid="ins_key_2")
    clerk["jwks"].respond(json={"keys": [key.jwk(), rotated.jwk()]})

    clock.now += 10
    assert await authenticator.identify(request(cookie=rotated.token())) is None
    assert clerk["jwks"].call_count == 1

    clock.now += 60
    assert await authenticator.identify(request(cookie=rotated.token())) is not None
    assert clerk["jwks"].call_count == 2
    assert await authenticator.identify(request(cookie=key.token())) is not None
    assert clerk["jwks"].call_count == 2


async def test_a_key_clerk_retired_stops_being_trusted_within_the_hour(
    authenticator: ClerkAuthenticator,
    key: SigningKey,
    clerk: respx.MockRouter,
    clock: FakeClock,
) -> None:
    assert await authenticator.identify(request(cookie=key.token())) is not None
    clerk["jwks"].respond(json={"keys": [SigningKey(kid="ins_key_2").jwk()]})

    clock.now += 30 * 60
    assert await authenticator.identify(request(cookie=key.token())) is not None
    clock.now += 31 * 60
    assert await authenticator.identify(request(cookie=key.token())) is None


async def test_an_unverified_primary_email_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter
) -> None:
    clerk["user"].respond(json=clerk_user(verified=False))

    assert await authenticator.identify(request(cookie=key.token())) is None


async def test_without_a_name_nothing_of_the_email_stands_in_for_it(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter
) -> None:
    clerk["user"].respond(json=clerk_user(first=None, last=" "))

    identity = await authenticator.identify(request(cookie=key.token()))

    assert identity == Identity(user_id=USER_ID, email="asha@example.com", name="")


async def test_the_identity_is_cached_for_a_minute(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter, clock: FakeClock
) -> None:
    await authenticator.identify(request(cookie=key.token()))
    await authenticator.identify(request(cookie=key.token()))
    assert clerk["user"].call_count == 1

    # A user banned or deleted in Clerk is refused within the minute.
    clock.now += 61
    await authenticator.identify(request(cookie=key.token()))
    assert clerk["user"].call_count == 2


async def test_when_clerk_is_down_nobody_new_is_said_to_be_signed_out(
    authenticator: ClerkAuthenticator,
    key: SigningKey,
    clerk: respx.MockRouter,
) -> None:
    clerk["jwks"].respond(status_code=503)

    with pytest.raises(IdentityUnavailableError):
        await authenticator.identify(request(cookie=key.token()))


async def test_while_clerk_is_down_its_keys_are_asked_for_once_every_few_seconds(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter, clock: FakeClock
) -> None:
    clerk["jwks"].respond(status_code=503)
    for _ in range(3):
        with pytest.raises(IdentityUnavailableError):
            await authenticator.identify(request(cookie=key.token()))
    assert clerk["jwks"].call_count == 1

    clerk["jwks"].respond(json={"keys": [key.jwk()]})
    clock.now += 5
    assert await authenticator.identify(request(cookie=key.token())) is not None


async def test_a_user_clerk_no_longer_has_is_refused(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter
) -> None:
    clerk["user"].respond(status_code=404, json={"errors": []})

    assert await authenticator.identify(request(cookie=key.token())) is None


@pytest.mark.parametrize("trouble", [{"status_code": 503}, {"status_code": 429}])
async def test_someone_already_known_stays_signed_in_five_minutes_into_an_outage(
    authenticator: ClerkAuthenticator,
    key: SigningKey,
    clerk: respx.MockRouter,
    clock: FakeClock,
    trouble: dict[str, Any],
) -> None:
    known = await authenticator.identify(request(cookie=key.token()))
    assert known is not None
    clerk["user"].respond(**trouble)

    clock.now += 61
    assert await authenticator.identify(request(cookie=key.token())) == known
    clock.now += 230
    assert await authenticator.identify(request(cookie=key.token())) == known
    clock.now += 100
    with pytest.raises(IdentityUnavailableError):
        await authenticator.identify(request(cookie=key.token()))


async def test_someone_clerk_says_is_gone_is_refused_however_recently_known(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter, clock: FakeClock
) -> None:
    assert await authenticator.identify(request(cookie=key.token())) is not None
    clerk["user"].respond(status_code=404, json={"errors": []})

    clock.now += 61
    assert await authenticator.identify(request(cookie=key.token())) is None


async def test_whether_a_user_still_exists_is_clerks_to_say(
    authenticator: ClerkAuthenticator, clerk: respx.MockRouter
) -> None:
    assert await authenticator.still_exists(USER_ID)

    clerk["user"].respond(status_code=404, json={"errors": []})
    assert not await authenticator.still_exists(USER_ID)

    clerk["user"].respond(status_code=503)
    with pytest.raises(IdentityUnavailableError):
        await authenticator.still_exists(USER_ID)


@pytest.mark.parametrize("status", [200, 503])
async def test_requests_arriving_together_ask_clerk_who_someone_is_once(
    authenticator: ClerkAuthenticator, key: SigningKey, clerk: respx.MockRouter, status: int
) -> None:
    async def slowly(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.01)
        return httpx.Response(status, json=clerk_user())

    clerk["user"].mock(side_effect=slowly)

    answers = await asyncio.gather(
        *(authenticator.identify(request(cookie=key.token())) for _ in range(5)),
        return_exceptions=True,
    )

    assert clerk["user"].call_count == 1
    expected = Identity if status == 200 else IdentityUnavailableError
    assert all(isinstance(answer, expected) for answer in answers)
