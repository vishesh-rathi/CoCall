"""Accounts follow the Clerk user, not the email address (ADR 0009)."""

from uuid import uuid4

import anyio
import pytest
from sqlalchemy import text

from app.accounts import User, UserRepository
from app.core.db import SessionFactory


class Clerk:
    def __init__(self) -> None:
        self.gone: set[str] = set()
        self.down = False

    async def still_exists(self, clerk_user_id: str) -> bool:
        if self.down:
            raise ConnectionError("Clerk is down")
        return clerk_user_id not in self.gone


@pytest.fixture
def clerk() -> Clerk:
    return Clerk()


@pytest.fixture
def users(session_factory: SessionFactory, clerk: Clerk) -> UserRepository:
    return UserRepository(session_factory, still_exists=clerk.still_exists)


def an_id() -> str:
    return f"user_{uuid4().hex}"


def an_email() -> str:
    return f"{uuid4().hex}@example.com"


async def test_changing_email_or_name_keeps_the_account(users: UserRepository) -> None:
    asha, new = an_id(), an_email()
    before = await users.sign_in(clerk_user_id=asha, email=an_email(), name="Asha")

    after = await users.sign_in(clerk_user_id=asha, email=new.upper(), name="Asha Rao")

    assert after == User(id=before.id, email=new, name="Asha Rao")
    assert await users.get(before.id) == after


async def test_an_account_from_before_clerk_ids_is_found_by_its_email_once(
    users: UserRepository, session_factory: SessionFactory
) -> None:
    asha, email = an_id(), an_email()
    old = await users.sign_in(clerk_user_id=asha, email=email, name="Asha")
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE users SET clerk_user_id = NULL WHERE id = :id"), {"id": old.id}
        )

    assert (await users.sign_in(clerk_user_id=asha, email=email, name="Asha")).id == old.id
    # Known by their Clerk user from now on.
    assert (await users.sign_in(clerk_user_id=asha, email=an_email(), name="Asha")).id == old.id


async def test_an_address_passed_to_someone_else_brings_no_account_with_it(
    users: UserRepository,
) -> None:
    asha, ravi, address = an_id(), an_id(), an_email()
    left = await users.sign_in(clerk_user_id=asha, email=address, name="Asha")

    hired = await users.sign_in(clerk_user_id=ravi, email=address, name="Ravi")

    assert hired.id != left.id
    stale = await users.get(left.id)
    assert stale is not None
    assert stale.email == ""
    new = an_email()
    assert await users.sign_in(clerk_user_id=asha, email=new, name="Asha") == User(
        id=left.id, email=new, name="Asha"
    )
    assert (await users.sign_in(clerk_user_id=ravi, email=address, name="Ravi")).id == hired.id


async def test_moving_to_an_address_another_account_had_keeps_ones_own(
    users: UserRepository,
) -> None:
    asha, address = an_id(), an_email()
    mine = await users.sign_in(clerk_user_id=asha, email=an_email(), name="Asha")
    theirs = await users.sign_in(clerk_user_id=an_id(), email=address, name="Ravi")

    moved = await users.sign_in(clerk_user_id=asha, email=address, name="Asha")

    assert moved.id == mine.id != theirs.id


async def test_someone_who_signed_up_again_gets_their_account_back(
    users: UserRepository, clerk: Clerk
) -> None:
    before, again, email = an_id(), an_id(), an_email()
    account = await users.sign_in(clerk_user_id=before, email=email, name="Asha")
    clerk.gone.add(before)

    assert (await users.sign_in(clerk_user_id=again, email=email, name="Asha")).id == account.id


async def test_nobody_is_given_an_account_while_clerk_cant_say_whose_it_is(
    users: UserRepository, clerk: Clerk
) -> None:
    ravi, email = an_id(), an_email()
    account = await users.sign_in(clerk_user_id=an_id(), email=email, name="Asha")
    clerk.down = True

    with pytest.raises(ConnectionError):
        await users.sign_in(clerk_user_id=ravi, email=email, name="Ravi")

    unchanged = await users.get(account.id)
    assert unchanged is not None
    assert unchanged.email == email
    clerk.down = False
    assert (await users.sign_in(clerk_user_id=ravi, email=email, name="Ravi")).id != account.id


async def test_a_first_visit_of_many_requests_makes_one_account(users: UserRepository) -> None:
    asha, email = an_id(), an_email()
    accounts: set[object] = set()

    async def request() -> None:
        accounts.add((await users.sign_in(clerk_user_id=asha, email=email, name="Asha")).id)

    async with anyio.create_task_group() as page:
        for _ in range(8):
            page.start_soon(request)

    assert len(accounts) == 1
