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


def test_tab_listing_includes_titles(memory: MemoryStore, monkeypatch) -> None:
    async def fake_tabs() -> list[dict]:
        return [
            {"id": "1", "title": "Hera docs", "url": "https://example.com/docs"},
            {"id": "2", "title": "", "url": "https://example.com/blank"},
        ]

    monkeypatch.setattr(browser_mod, "tabs_async", fake_tabs)
    out = _run("browser.tabs", {}, memory)
    assert out["status"] == "ok"
    assert "Hera docs" in out["text"]
    assert "https://example.com/blank" in out["text"]
    assert "(untitled)" in out["text"]


def test_empty_tab_list_says_so(memory: MemoryStore, monkeypatch) -> None:
    async def no_tabs() -> list[dict]:
        return []

    monkeypatch.setattr(browser_mod, "tabs_async", no_tabs)
    out = _run("browser.tabs", {}, memory)
    assert out["text"] == "No browser tabs are open."


def test_read_returns_page_text(memory: MemoryStore, monkeypatch) -> None:
    async def fake_read(tab_id: str, selector: str = "body") -> dict:
        return {"id": tab_id, "text": "hello from the page"}

    monkeypatch.setattr(browser_mod, "read_async", fake_read)
    out = _run("browser.read", {"tab_id": "abc"}, memory)
    assert out["status"] == "ok"
    assert out["text"] == "hello from the page"


# -- model output shapes ----------------------------------------------------


def test_native_call_tag_is_understood() -> None:
    from hera.orchestration import _parse_tool_call

    parsed = _parse_tool_call("<|tool_call>call:browser.tabs{}<tool_call|>")
    assert parsed == {"tool": "browser.tabs", "args": {}}

    parsed = _parse_tool_call(
        '<|tool_call>call:browser.click{"tab_id": "abc", "selector": "#go"}<tool_call|>'
    )
    assert parsed == {"tool": "browser.click", "args": {"tab_id": "abc", "selector": "#go"}}


def test_guessed_operation_suffix_is_resolved() -> None:
    from hera.orchestration import _parse_tool_call

    parsed = _parse_tool_call("<|tool_call>call:browser.tabs.list{}<tool_call|>")
    assert parsed == {"tool": "browser.tabs", "args": {}}


def test_unknown_tool_is_left_alone() -> None:
    from hera.orchestration import _parse_tool_call

    parsed = _parse_tool_call('{"tool": "browser.destroy", "args": {}}')
    assert parsed == {"tool": "browser.destroy", "args": {}}


def test_plain_prose_is_not_a_tool_call() -> None:
    from hera.orchestration import _parse_tool_call

    assert _parse_tool_call("You have three tabs open.") is None
    assert _parse_tool_call('{"nothing": true}') is None


# -- deterministic open intent ----------------------------------------------


def test_explicit_url_with_open_verb_is_detected() -> None:
    from hera.classify import requested_browser_open

    assert requested_browser_open("Open https://example.com in a new tab") == "https://example.com"
    assert (
        requested_browser_open("can you go to http://localhost:8787/ready please?")
        == "http://localhost:8787/ready"
    )
    assert requested_browser_open("open the last site I visited") is None
    assert requested_browser_open("what is https://example.com") is None
