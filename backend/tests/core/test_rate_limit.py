import pytest

from app.core.rate_limit import RateLimiter
from tests.fakes.clock import FakeClock


def test_events_within_the_limit_are_allowed_and_the_next_one_is_not() -> None:
    limiter = RateLimiter(2, 60, clock=FakeClock())

    assert limiter.try_acquire("asha")
    assert limiter.try_acquire("asha")
    assert not limiter.try_acquire("asha")


def test_each_key_has_its_own_window() -> None:
    limiter = RateLimiter(1, 60, clock=FakeClock())

    assert limiter.try_acquire("asha")
    assert limiter.try_acquire("ravi")
    assert not limiter.try_acquire("asha")


def test_the_window_slides_and_says_when_the_next_event_fits() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 60, clock=clock)
    limiter.try_acquire("asha")
    clock.now += 20
    limiter.try_acquire("asha")

    assert limiter.retry_after("asha") == pytest.approx(40)
    clock.now += 40
    assert limiter.retry_after("asha") == 0
    assert limiter.try_acquire("asha")
    assert not limiter.try_acquire("asha")


def test_a_refused_batch_records_nothing() -> None:
    limiter = RateLimiter(3, 60, clock=FakeClock())

    assert not limiter.try_acquire("asha", count=4)
    assert limiter.try_acquire("asha", count=3)
    assert limiter.retry_after("asha", count=4) == 60


def test_a_limit_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(0, 60)


@pytest.mark.parametrize("window_s", [0, -1])
def test_a_window_must_be_positive(window_s: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(1, window_s)


def test_a_window_under_a_second_is_allowed() -> None:
    clock = FakeClock()
    limiter = RateLimiter(1, 0.5, clock=clock)
    assert limiter.try_acquire("asha")
    clock.advance(0.2)

    assert limiter.retry_after("asha") == pytest.approx(0.3)


def test_an_event_exactly_a_window_old_has_left_it() -> None:
    clock = FakeClock()
    limiter = RateLimiter(1, 60, clock=clock)
    limiter.try_acquire("asha")

    clock.advance(59.999)
    assert not limiter.try_acquire("asha")
    clock.advance(0.001)
    assert limiter.retry_after("asha") == 0
    assert limiter.try_acquire("asha")


def test_room_for_several_events_waits_for_as_many_to_leave_the_window() -> None:
    clock = FakeClock()
    limiter = RateLimiter(3, 60, clock=clock)
    for _ in range(3):
        limiter.try_acquire("asha")
        clock.advance(10)

    # Events at 0, 10 and 20 s; now 30 s. Two more fit once the first two have left.
    assert limiter.retry_after("asha", count=1) == pytest.approx(30)
    assert limiter.retry_after("asha", count=2) == pytest.approx(40)
    assert limiter.retry_after("asha", count=3) == pytest.approx(50)


def test_a_key_idle_for_a_window_starts_afresh_while_others_keep_theirs() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 60, clock=clock)
    limiter.try_acquire("asha", count=2)
    clock.advance(30)
    limiter.try_acquire("ravi", count=2)
    clock.advance(30)

    assert limiter.try_acquire("ravi") is False
    assert limiter.try_acquire("asha", count=2)


@pytest.mark.parametrize("count", [0, -1])
def test_invalid_batches_cannot_corrupt_other_windows(count: int) -> None:
    limiter = RateLimiter(1, 60)
    with pytest.raises(ValueError, match="positive"):
        limiter.try_acquire("asha", count)
    with pytest.raises(ValueError, match="positive"):
        limiter.retry_after("asha", count)
    assert limiter.try_acquire("ravi")


def test_an_event_given_back_leaves_room_for_another() -> None:
    limiter = RateLimiter(1, 60, clock=FakeClock())
    limiter.give_back("asha")  # nothing to give back
    assert limiter.try_acquire("asha")
    limiter.give_back("asha")

    assert limiter.retry_after("asha") == 0
    assert limiter.try_acquire("asha")
    assert not limiter.try_acquire("asha")
