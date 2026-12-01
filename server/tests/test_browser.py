"""Desktop browser control tools: registration, approval gate and error handling."""

from __future__ import annotations

import asyncio

import pytest

from hera import browser as browser_mod
from hera.memory import MemoryStore
from hera.tools import get, register_builtin, run_tool


@pytest.fixture(autouse=True)
def _builtin_tools():
    register_builtin()
    yield


@pytest.fixture()
def memory():
    store = MemoryStore(":memory:")
    store.message_add("ses", "user", "user", "hi")
    return store


def _run(name: str, args: dict, memory: MemoryStore) -> dict:
    async def go() -> dict:
        return await run_tool(name, args, memory)

    return asyncio.run(go())


# -- registration and approval ---------------------------------------------


def test_browser_tools_are_registered() -> None:
    for name in (
        "browser.tabs",
        "browser.open",
        "browser.navigate",
        "browser.read",
        "browser.click",
        "browser.type",
        "browser.screenshot",
    ):
        assert get(name) is not None, name


def test_reading_the_browser_needs_no_approval() -> None:
    for name in ("browser.tabs", "browser.read"):
        tool = get(name)
        assert tool is not None and tool.requires_approval is False, name


def test_changing_the_browser_requires_approval(memory: MemoryStore) -> None:
    cases = {
        "browser.open": {"url": "https://example.com"},
        "browser.navigate": {"tab_id": "t", "url": "https://example.com"},
        "browser.click": {"tab_id": "t", "selector": "#go"},
        "browser.type": {"tab_id": "t", "selector": "#f", "text": "hi"},
        "browser.screenshot": {"tab_id": "t"},
    }
    for name, args in cases.items():
        out = _run(name, args, memory)
        assert out["status"] == "pending", name
        assert "approval_id" in out, name


# -- argument validation ----------------------------------------------------


def test_only_http_urls_are_opened() -> None:
    for url in ("file:///etc/passwd", "javascript:alert(1)", "chrome://settings"):
        with pytest.raises(browser_mod.BrowserError):
            browser_mod.open_tab(url)
        with pytest.raises(browser_mod.BrowserError):
            browser_mod.navigate("tab", url)


def test_unreachable_browser_reports_an_error(memory: MemoryStore, monkeypatch) -> None:
    async def unavailable() -> list:
        raise browser_mod.BrowserError("desktop browser control is unavailable")

    monkeypatch.setattr(browser_mod, "tabs_async", unavailable)
    out = _run("browser.tabs", {}, memory)
    assert out["status"] == "ok"
    assert out["error"] == "desktop browser control is unavailable"


def test_read_returns_page_text(memory: MemoryStore, monkeypatch) -> None:
    async def fake_read(tab_id: str, selector: str = "body") -> dict:
        return {"id": tab_id, "text": "hello from the page"}

    monkeypatch.setattr(browser_mod, "read_async", fake_read)
    out = _run("browser.read", {"tab_id": "abc"}, memory)
    assert out["status"] == "ok"
    assert out["text"] == "hello from the page"
