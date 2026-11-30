from hera.limits import FailureLimiter, SlidingWindowLimiter


def test_sliding_window_is_per_key_and_expires(monkeypatch) -> None:
    clock = [100.0]
    monkeypatch.setattr("hera.limits.time.monotonic", lambda: clock[0])
    limiter = SlidingWindowLimiter(window_seconds=60)

    assert limiter.allow("session-a", 2)
    assert limiter.allow("session-a", 2)
    assert not limiter.allow("session-a", 2)
    assert limiter.allow("session-b", 2)

    clock[0] = 161.0
    assert limiter.allow("session-a", 2)


def test_nonpositive_limit_disables_throttling() -> None:
    limiter = SlidingWindowLimiter()
    assert limiter.allow("session", 0)
    assert limiter.allow("session", -1)


def test_failure_limiter_counts_only_recorded_failures(monkeypatch) -> None:
    clock = [100.0]
    monkeypatch.setattr("hera.limits.time.monotonic", lambda: clock[0])
    limiter = FailureLimiter(window_seconds=60)

    assert not limiter.blocked("ip", 2)
    limiter.record("ip")
    assert not limiter.blocked("ip", 2)
    limiter.record("ip")
    assert limiter.blocked("ip", 2)
    assert not limiter.blocked("other-ip", 2)

    clock[0] = 161.0
    assert not limiter.blocked("ip", 2)


def test_failure_limiter_reset(monkeypatch) -> None:
    monkeypatch.setattr("hera.limits.time.monotonic", lambda: 100.0)
    limiter = FailureLimiter()
    limiter.record("ip")
    limiter.reset("ip")
    assert not limiter.blocked("ip", 1)

    limiter.record("a")
    limiter.record("b")
    limiter.reset()
    assert not limiter.blocked("a", 1)
    assert not limiter.blocked("b", 1)


def test_failure_limiter_ignores_nonpositive_limit() -> None:
    limiter = FailureLimiter()
    limiter.record("ip")
    assert not limiter.blocked("ip", 0)
    assert not limiter.blocked("ip", -1)
