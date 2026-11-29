"""Daily provider fallback: quota latches for today, resets tomorrow."""

import asyncio
import threading

from hera.fallback import DailyFallback, quota_error
from hera.llm import Completion


class FakeProvider:
    def __init__(self, fail: bool = False) -> None:
        self.model = "fake"
        self.fail = fail
        self.calls = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota")
        return Completion(model=self.model, content="ok")

    async def astream(self, messages, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota")
        yield "ok"


def test_quota_markers() -> None:
    assert quota_error(RuntimeError("429"))
    assert quota_error(RuntimeError("RESOURCE_EXHAUSTED"))
    assert not quota_error(RuntimeError("500 server error"))


def test_primary_used_until_quota(tmp_path) -> None:
    primary = FakeProvider()
    fallback = FakeProvider()
    wrapper = DailyFallback(primary, fallback, tmp_path / "state.json")
    assert wrapper.complete([]).content == "ok"
    assert primary.calls == 1
    assert fallback.calls == 0


def test_quota_latches_for_the_day(tmp_path) -> None:
    primary = FakeProvider(fail=True)
    fallback = FakeProvider()
    wrapper = DailyFallback(primary, fallback, tmp_path / "state.json")
    assert wrapper.complete([]).content == "ok"
    assert wrapper.complete([]).content == "ok"
    assert primary.calls == 1
    assert fallback.calls == 2


def test_latch_resets_on_a_new_date(tmp_path) -> None:
    state = tmp_path / "state.json"
    state.write_text('{"date": "2000-01-01"}', encoding="utf-8")
    primary = FakeProvider()
    fallback = FakeProvider()
    wrapper = DailyFallback(primary, fallback, state)
    wrapper.complete([])
    assert primary.calls == 1


def test_stream_falls_back_before_any_token(tmp_path) -> None:
    async def scenario():
        primary = FakeProvider(fail=True)
        fallback = FakeProvider()
        wrapper = DailyFallback(primary, fallback, tmp_path / "state.json")
        return [d async for d in wrapper.astream([])]

    assert asyncio.run(scenario()) == ["ok"]


def test_cancelled_stream_does_not_call_fallback(tmp_path) -> None:
    async def scenario():
        primary = FakeProvider(fail=True)
        fallback = FakeProvider()
        wrapper = DailyFallback(primary, fallback, tmp_path / "state.json")
        cancel = threading.Event()
        cancel.set()
        return [d async for d in wrapper.astream([], cancel_event=cancel)]

    assert asyncio.run(scenario()) == []
