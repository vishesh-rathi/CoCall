"""Clerk's session token → the verified identity behind it (ADR 0009).

The only module that talks to Clerk: it verifies the short-lived session JWT that Clerk's
frontend SDK keeps in the `__session` cookie, and asks Clerk's Backend API whose it is.
"""

import logging
import time
from collections.abc import Callable
from http import HTTPStatus
from typing import Self

import anyio
import httpx
import jwt
from pydantic import BaseModel, ValidationError
from starlette.requests import HTTPConnection

from app.core.config import Settings
from app.core.identity import Identity, IdentityUnavailableError
from app.core.locks import KeyedLocks
from app.core.logs import shape_of

log = logging.getLogger(__name__)

SESSION_COOKIE = "__session"
CLERK_API_BASE_URL = "https://api.clerk.com/v1"
_ALGORITHMS = ["RS256"]
_CLOCK_SKEW_S = 5
_JWKS_REFETCH_INTERVAL_S = 60.0
_RETRY_S = 5.0
"""After Clerk failed to answer, it isn't asked the same again this long, rather than have each
request wait out one of its own."""
_JWKS_MAX_AGE_S = 3600.0
"""A key Clerk has retired is trusted at most this long after it goes."""
_IDENTITY_TTL_S = 60.0
"""A user banned or deleted in Clerk is refused at most this long after, while Clerk answers."""
_OUTAGE_GRACE_S = 300.0
"""While Clerk doesn't answer, what it last said (its keys, who someone is) counts this much
longer, so a short outage signs nobody out in the middle of a call."""
_REQUEST_TIMEOUT_S = 10.0
_MAX_NAME_CHARS = 200


class _Jwk(BaseModel):
    kid: str
    kty: str


class _Jwks(BaseModel):
    keys: list[dict[str, object]]


class _SessionClaims(BaseModel):
    sub: str
    sid: str
    """The session: every session token has one; Clerk's JWT-template tokens, signed with the
    same key, usually don't (security review F8)."""
    azp: str
    """The origin the session token was issued to; browser session tokens always carry it."""
    sts: str | None = None


class _Verification(BaseModel):
    status: str


class _EmailAddress(BaseModel):
    id: str
    email_address: str
    verification: _Verification | None = None


class _ClerkUser(BaseModel):
    id: str
    first_name: str | None = None
    last_name: str | None = None
    primary_email_address_id: str | None = None
    email_addresses: list[_EmailAddress] = []

    def identity(self) -> Identity | None:
        """The user's verified primary email and display name; None if it isn't verified."""
        primary = next(
            (e for e in self.email_addresses if e.id == self.primary_email_address_id), None
        )
        if primary is None or primary.verification is None:
            return None
        if primary.verification.status != "verified":
            return None
        email = primary.email_address.strip()
        name = f"{self.first_name or ''} {self.last_name or ''}".strip()
        return Identity(user_id=self.id, email=email, name=name[:_MAX_NAME_CHARS])


class ClerkAuthenticator:
    """Who signed in, according to the Clerk session token that came with a request."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        secret_key: str,
        authorized_party: str,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {secret_key}"}
        self._authorized_party = authorized_party.rstrip("/")
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._keys_fetched_at: float | None = None
        self._keys_failed_at: float | None = None
        self._keys_lock = anyio.Lock()
        self._identities: dict[str, tuple[Identity, float]] = {}
        """Who each user is, and until when that is fresh."""
        self._users_failed_at: float | None = None
        self._users_failures = 0
        self._asking = KeyedLocks[str]()
        """One question to Clerk about a user at a time: a page's requests all come at once."""

    @classmethod
    def from_settings(cls, http: httpx.AsyncClient, settings: Settings) -> Self:
        return cls(
            http,
            secret_key=settings.clerk_secret_key.get_secret_value(),
            authorized_party=settings.frontend_base_url,
        )

    async def identify(self, connection: HTTPConnection) -> Identity | None:
        """The verified identity behind this request's session token; None if not signed in.
        Raises IdentityUnavailableError when Clerk doesn't answer and what it said before is too
        old to go by."""
        token = _session_token(connection)
        if token is None:
            return None
        claims = await self._verified_claims(token)
        return None if claims is None else await self._identity_of(claims.sub)

    async def still_exists(self, user_id: str) -> bool:
        """Whether Clerk has this user; raises IdentityUnavailableError if it can't say now."""
        return await self._user(user_id) is not None

    async def _verified_claims(self, token: str) -> _SessionClaims | None:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.InvalidTokenError as error:
            log.debug("Refused a malformed session token: %s", error)
            return None
        if not isinstance(kid, str):
            log.debug("Refused a session token without a key id")
            return None
        key = await self._key(kid)
        if key is None:
            log.warning("Refused a session token signed by unknown key %s", kid)
            return None
        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=_ALGORITHMS,
                leeway=_CLOCK_SKEW_S,
                options={"require": ["exp", "iat", "sub", "sid", "azp"]},
            )
            claims = _SessionClaims.model_validate(payload)
        except (jwt.InvalidTokenError, ValidationError) as error:
            log.debug("Refused a session token: %s", error)
            return None
        return self._accepted(claims)

    def _accepted(self, claims: _SessionClaims) -> _SessionClaims | None:
        if claims.azp.rstrip("/") != self._authorized_party:
            log.warning("Refused a session token issued for %s", claims.azp)
            return None
        if claims.sts is not None and claims.sts != "active":
            log.debug("Refused a session with pending tasks (%s)", claims.sts)
            return None
        return claims

    async def _key(self, kid: str) -> jwt.PyJWK | None:
        """Clerk's signing key with this id; an unknown id refetches, at most once a minute, and
        keys older than `_JWKS_MAX_AGE_S` are refetched so a retired one stops counting."""
        if kid in self._keys and not self._keys_stale():
            return self._keys[kid]
        async with self._keys_lock:
            if self._keys_stale() or (
                kid not in self._keys and not self._keys_within(_JWKS_REFETCH_INTERVAL_S)
            ):
                try:
                    await self._refetch_keys()
                except IdentityUnavailableError:
                    if kid not in self._keys or not self._keys_within(
                        _JWKS_MAX_AGE_S + _OUTAGE_GRACE_S
                    ):
                        raise
                    log.warning("Clerk is unavailable; still trusting its last keys")
        return self._keys.get(kid)

    async def _refetch_keys(self) -> None:
        failed_at = self._keys_failed_at
        if failed_at is not None and self._clock() - failed_at < _RETRY_S:
            raise IdentityUnavailableError("Clerk's signing keys couldn't be fetched moments ago")
        try:
            self._keys = await self._fetch_keys()
        except IdentityUnavailableError:
            self._keys_failed_at = self._clock()
            raise
        self._keys_fetched_at, self._keys_failed_at = self._clock(), None

    def _keys_stale(self) -> bool:
        return self._keys_fetched_at is not None and not self._keys_within(_JWKS_MAX_AGE_S)

    def _keys_within(self, age_s: float) -> bool:
        fetched_at = self._keys_fetched_at
        return fetched_at is not None and self._clock() - fetched_at < age_s

    async def _fetch_keys(self) -> dict[str, jwt.PyJWK]:
        try:
            jwks = _Jwks.model_validate(await self._get("/jwks"))
        except ValidationError as error:
            raise IdentityUnavailableError(
                f"Unexpected JWKS payload from Clerk: {error}"
            ) from error
        keys: dict[str, jwt.PyJWK] = {}
        for raw in jwks.keys:
            try:
                jwk = _Jwk.model_validate(raw)
                keys[jwk.kid] = jwt.PyJWK(raw)
            except (ValidationError, jwt.PyJWKError) as error:
                log.warning("Skipped a key Clerk published that can't be used: %s", error)
        return keys

    async def _identity_of(self, user_id: str) -> Identity | None:
        if fresh := self._fresh(user_id):
            return fresh
        failures = self._users_failures
        async with self._asking.for_key(user_id):
            # Whoever held the lock may have just had the answer, or none.
            return self._fresh(user_id) or await self._asked(
                user_id, failed_while_waiting=self._users_failures != failures
            )

    def _fresh(self, user_id: str) -> Identity | None:
        cached = self._identities.get(user_id)
        return cached[0] if cached is not None and cached[1] > self._clock() else None

    async def _asked(self, user_id: str, *, failed_while_waiting: bool) -> Identity | None:
        """What Clerk says now; what it said before if it doesn't answer and that isn't too
        old."""
        now = self._clock()
        cached = self._identities.get(user_id)
        stale = cached[0] if cached is not None and cached[1] + _OUTAGE_GRACE_S > now else None
        failed_at = self._users_failed_at
        if stale is not None and failed_at is not None and now - failed_at < _RETRY_S:
            return stale
        if stale is None and failed_while_waiting:
            raise IdentityUnavailableError("Clerk couldn't say who a user is moments ago")
        try:
            user = await self._user(user_id)
        except IdentityUnavailableError:
            self._users_failed_at = self._clock()
            self._users_failures += 1
            if stale is None:
                raise
            log.warning("Clerk is unavailable; going by who it last said a user is", exc_info=True)
            return stale
        self._users_failed_at = None
        return self._remembered(user_id, user, now)

    def _remembered(self, user_id: str, user: _ClerkUser | None, now: float) -> Identity | None:
        if user is None:
            # Gone, so no outage may bring them back.
            self._identities.pop(user_id, None)
            log.info("Refused a session for Clerk user %s, who no longer exists", user_id)
            return None
        identity = user.identity()
        if identity is None:
            self._identities.pop(user_id, None)
            log.info("Refused Clerk user %s: no verified primary email", user_id)
            return None
        self._identities[user_id] = (identity, now + _IDENTITY_TTL_S)
        return identity

    async def _user(self, user_id: str) -> _ClerkUser | None:
        payload = await self._get(f"/users/{user_id}", missing_ok=True)
        if payload is None:
            return None
        try:
            return _ClerkUser.model_validate(payload)
        except ValidationError as error:
            raise IdentityUnavailableError(
                f"Unexpected user payload from Clerk: {shape_of(error)}"
            ) from None

    async def _get(self, path: str, *, missing_ok: bool = False) -> object | None:
        """Clerk's JSON answer; None for a 404 when `missing_ok`."""
        try:
            response = await self._http.get(
                CLERK_API_BASE_URL + path, headers=self._headers, timeout=_REQUEST_TIMEOUT_S
            )
            if missing_ok and response.status_code == HTTPStatus.NOT_FOUND:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise IdentityUnavailableError(f"GET {path} failed: {error}") from error


def _session_token(connection: HTTPConnection) -> str | None:
    """A bearer token if the request carries one, else Clerk's session cookie."""
    scheme, _, credentials = connection.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and credentials.strip():
        return credentials.strip()
    return connection.cookies.get(SESSION_COOKIE) or None
