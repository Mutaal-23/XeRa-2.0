from hera.limits import SlidingWindowLimiter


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
