"""Who is signed in: the one adapter for Clerk (ADR 0009)."""

from app.clerk.authenticator import SESSION_COOKIE, ClerkAuthenticator

__all__ = ["SESSION_COOKIE", "ClerkAuthenticator"]
