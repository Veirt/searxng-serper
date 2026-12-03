from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from searxng_serper.keys import KeyFailureKind, KeyRing


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ThreadSafeFakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._lock = threading.Lock()
        self._now = initial

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds


def test_keyring_deduplicates_and_rotates_round_robin() -> None:
    ring = KeyRing(["k1", "k2", "k1", "k3"], clock=FakeClock())

    assert ring.keys == ("k1", "k2", "k3")
    assert ring.order() == ("k1", "k2", "k3")
    assert ring.order() == ("k2", "k3", "k1")
    assert ring.order() == ("k3", "k1", "k2")
    assert len(ring) == 3
    assert "k1" not in repr(ring)


def test_keyring_excludes_cooling_keys_and_recovers_after_cooldown() -> None:
    clock = FakeClock()
    ring = KeyRing(["k1", "k2", "k3"], cooldown_s=30.0, clock=clock)

    applied = ring.mark_failed("k1")
    assert applied == 30.0
    assert ring.order() == ("k2", "k3")
    assert ring.order() == ("k3", "k2")

    clock.advance(31.0)
    orders = [ring.order()[0] for _ in range(3)]
    assert set(orders) == {"k1", "k2", "k3"}


def test_keyring_returns_empty_when_all_keys_are_cooling() -> None:
    clock = FakeClock()
    ring = KeyRing(["k1", "k2"], cooldown_s=30.0, auth_cooldown_s=3600.0, clock=clock)

    ring.mark_failed("k1", kind=KeyFailureKind.AUTH)
    ring.mark_failed("k2", kind=KeyFailureKind.RATE_LIMIT)
    assert ring.order() == ()

    clock.advance(31.0)
    assert ring.order() == ("k2",)

    clock.advance(3600.0)
    assert ring.order() == ("k1", "k2")


def test_keyring_single_key_served_when_healthy_and_drained_while_cooling() -> None:
    clock = FakeClock()
    ring = KeyRing(["only"], cooldown_s=30.0, clock=clock)

    assert ring.order() == ("only",)
    assert ring.mark_failed("only") == 30.0
    assert ring.order() == ()

    clock.advance(31.0)
    assert ring.order() == ("only",)


def test_keyring_distinguishes_auth_and_rate_limit_cooldowns_with_negative_clock() -> None:
    clock = FakeClock(initial=-1000.0)
    ring = KeyRing(["k1", "k2"], cooldown_s=30.0, auth_cooldown_s=3600.0, clock=clock)

    assert ring.mark_failed("k1", kind=KeyFailureKind.AUTH) == 3600.0
    assert ring.mark_failed("k2", kind=KeyFailureKind.RATE_LIMIT) == 30.0
    assert ring.order() == ()

    clock.advance(35.0)
    assert ring.order() == ("k2",)


def test_keyring_preserves_longer_existing_cooldown() -> None:
    clock = FakeClock()
    ring = KeyRing(["k1", "k2"], cooldown_s=30.0, auth_cooldown_s=3600.0, clock=clock)

    assert ring.mark_failed("k1", kind=KeyFailureKind.AUTH) == 3600.0
    assert ring.mark_failed("k1", kind=KeyFailureKind.RATE_LIMIT) == 0.0

    clock.advance(100.0)
    assert ring.order() == ("k2",)


def test_keyring_ignores_failures_for_unknown_keys() -> None:
    ring = KeyRing(["k1"], cooldown_s=30.0, clock=FakeClock())

    assert ring.mark_failed("ghost") == 0.0
    assert ring.order() == ("k1",)


def test_keyring_validates_inputs() -> None:
    with pytest.raises(ValueError, match="at least one key"):
        KeyRing(["", "   "])

    with pytest.raises(ValueError, match="cooldown_s"):
        KeyRing(["k1"], cooldown_s=-1.0)

    with pytest.raises(ValueError, match="auth_cooldown_s"):
        KeyRing(["k1"], auth_cooldown_s=float("nan"))


def test_keyring_is_thread_safe_under_concurrent_rotation_and_cooldowns() -> None:
    clock = ThreadSafeFakeClock()
    ring = KeyRing(["k1", "k2", "k3", "k4"], cooldown_s=30.0, clock=clock)
    ring.mark_failed("k1", kind=KeyFailureKind.RATE_LIMIT)

    barrier = threading.Barrier(4)

    def inspect_while_cooling(_: int) -> list[tuple[str, ...]]:
        barrier.wait(timeout=5.0)
        orders: list[tuple[str, ...]] = []
        for _ in range(25):
            order = ring.order()
            assert len(order) == 3
            assert set(order) == {"k2", "k3", "k4"}
            orders.append(order)
        return orders

    with ThreadPoolExecutor(max_workers=4) as pool:
        cooling_orders = list(pool.map(inspect_while_cooling, range(4)))

    assert all(len(batch) == 25 for batch in cooling_orders)

    clock.advance(31.0)
    recovered_barrier = threading.Barrier(4)

    def inspect_after_recovery(_: int) -> list[str]:
        recovered_barrier.wait(timeout=5.0)
        return [ring.order()[0] for _ in range(12)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        first_keys = [key for batch in pool.map(inspect_after_recovery, range(4)) for key in batch]

    assert set(first_keys) == {"k1", "k2", "k3", "k4"}
