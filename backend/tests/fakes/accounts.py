"""Accounts for tests that need someone to own things, without Clerk."""

from app.accounts import User, UserRepository
from app.core.db import SessionFactory


async def still_there(_clerk_user_id: str) -> bool:
    """Clerk, still having every user it ever had."""
    return True


def accounts(session_factory: SessionFactory) -> UserRepository:
    return UserRepository(session_factory, still_exists=still_there)


async def signed_in(session_factory: SessionFactory, *, email: str, name: str) -> User:
    """Someone who has signed in; the same email is the same Clerk user."""
    return await accounts(session_factory).sign_in(
        clerk_user_id=f"user_{email.lower()}", email=email, name=name
    )
