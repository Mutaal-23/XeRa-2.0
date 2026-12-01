"""Desktop Chromium control through the DevTools Protocol.

This operates the owner's already-running Chromium with remote debugging
enabled. It is deliberately separate from ``web.search``/``web.fetch``: those
read public pages, while these tools click and type in the owner's browser and
therefore require approval.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from typing import Any
from urllib.parse import quote

import httpx
from websockets.sync.client import connect

from hera.media import save_image

CDP_URL = os.environ.get("HERA_CDP_URL", "http://127.0.0.1:9222").rstrip("/")
MAX_TEXT = 20_000

# Page scripts are templates with __PLACEHOLDER__ tokens instead of format
# strings, so the braces in the JavaScript need no escaping.
_READ_JS = """(() => { const el = document.querySelector(__SELECTOR__);
  return el ? (el.innerText || el.textContent || '') : null; })()"""

_CLICK_JS = """(() => { const el = document.querySelector(__SELECTOR__);
  if (!el) return false; el.scrollIntoView({ block: 'center' }); el.click(); return true; })()"""

_TYPE_JS = """(() => { const el = document.querySelector(__SELECTOR__);
  if (!el) return false; el.focus();
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
    : (el instanceof HTMLInputElement ? HTMLInputElement.prototype : null);
  if (proto) { Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, __VALUE__); }
  else { el.textContent = __VALUE__; }
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true })); return true; })()"""


class BrowserError(RuntimeError):
    """Chromium is not reachable or the requested tab/action failed."""


def _http() -> httpx.Client:
    return httpx.Client(base_url=CDP_URL, timeout=10)


def tabs() -> list[dict[str, str]]:
    """List open page targets without exposing browser internals."""
    try:
        with _http() as client:
            response = client.get("/json/list")
            response.raise_for_status()
            rows = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserError("desktop browser control is unavailable") from exc
    return [
        {
            "id": str(row.get("id", "")),
            "title": str(row.get("title", "")),
            "url": str(row.get("url", "")),
        }
        for row in rows
        if isinstance(row, dict) and row.get("type") == "page" and row.get("id")
    ]


def _target(tab_id: str) -> dict[str, Any]:
    try:
        with _http() as client:
            response = client.get("/json/list")
            response.raise_for_status()
            rows = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserError("desktop browser control is unavailable") from exc
    for row in rows:
        if isinstance(row, dict) and row.get("id") == tab_id:
            return row
    raise BrowserError("unknown browser tab")


def _call(
    tab_id: str, method: str, params: dict[str, Any] | None = None, timeout: float = 30
) -> Any:
    target = _target(tab_id)
    ws_url = target.get("webSocketDebuggerUrl")
    if not isinstance(ws_url, str) or not ws_url:
        raise BrowserError("browser tab has no debugger endpoint")
    try:
        with connect(ws_url, open_timeout=5, close_timeout=1) as ws:
            ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                raw = ws.recv(timeout=min(1.0, max(0.1, deadline - time.monotonic())))
                try:
                    message = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if message.get("id") != 1:
                    continue
                error = message.get("error")
                if error:
                    raise BrowserError(str(error.get("message", error))[:300])
                return message.get("result", {})
    except BrowserError:
        raise
    except Exception as exc:
        raise BrowserError(f"browser action failed: {type(exc).__name__}") from exc
    raise BrowserError("browser action timed out")


def _evaluate(tab_id: str, expression: str, timeout: float = 30) -> Any:
    result = _call(
        tab_id,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
        timeout=timeout,
    )
    if result.get("exceptionDetails"):
        raise BrowserError("page script failed")
    return result.get("result", {}).get("value")


def _wait_ready(tab_id: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            state = _evaluate(tab_id, "document.readyState", timeout=5)
        except BrowserError:
            state = None
        if state in ("interactive", "complete"):
            return
        time.sleep(0.2)
    raise BrowserError("page did not finish loading")


def open_tab(url: str, *, timeout: float = 30) -> dict[str, Any]:
    if not url.startswith(("http://", "https://")):
        raise BrowserError("only http(s) URLs can be opened")
    try:
        with _http() as client:
            response = client.put(f"/json/new?{quote(url, safe='')}")
            if response.status_code in (404, 405):
                response = client.get(f"/json/new?{quote(url, safe='')}")
            response.raise_for_status()
            target = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BrowserError("could not open a browser tab") from exc
    tab_id = str(target.get("id", ""))
    if not tab_id:
        raise BrowserError("browser did not return a tab id")
    _wait_ready(tab_id, timeout=timeout)
    return {"id": tab_id, "title": str(target.get("title", "")), "url": str(target.get("url", url))}


def navigate(tab_id: str, url: str) -> dict[str, Any]:
    if not url.startswith(("http://", "https://")):
        raise BrowserError("only http(s) URLs can be navigated")
    _call(tab_id, "Page.navigate", {"url": url})
    _wait_ready(tab_id)
    target = _target(tab_id)
    return {"id": tab_id, "title": str(target.get("title", "")), "url": str(target.get("url", url))}


def read(tab_id: str, selector: str = "body") -> dict[str, Any]:
    expression = _READ_JS.replace("__SELECTOR__", json.dumps(selector))
    value = _evaluate(tab_id, expression)
    if value is None:
        raise BrowserError("selector not found")
    return {"id": tab_id, "text": str(value)[:MAX_TEXT]}


def click(tab_id: str, selector: str) -> dict[str, Any]:
    expression = _CLICK_JS.replace("__SELECTOR__", json.dumps(selector))
    if not _evaluate(tab_id, expression):
        raise BrowserError("selector not found")
    return {"id": tab_id, "clicked": selector}


def type_text(tab_id: str, selector: str, text: str) -> dict[str, Any]:
    expression = _TYPE_JS.replace("__SELECTOR__", json.dumps(selector)).replace(
        "__VALUE__", json.dumps(text)
    )
    if not _evaluate(tab_id, expression):
        raise BrowserError("selector not found")
    return {"id": tab_id, "typed": len(text)}


def screenshot(tab_id: str) -> dict[str, Any]:
    result = _call(tab_id, "Page.captureScreenshot", {"format": "png"}, timeout=30)
    data = result.get("data")
    if not isinstance(data, str):
        raise BrowserError("browser did not return a screenshot")
    artifact = save_image(base64.b64decode(data), subdir="captures")
    return {"id": tab_id, **artifact}


async def tabs_async() -> list[dict[str, str]]:
    return await asyncio.to_thread(tabs)


async def open_tab_async(url: str) -> dict[str, Any]:
    return await asyncio.to_thread(open_tab, url)


async def navigate_async(tab_id: str, url: str) -> dict[str, Any]:
    return await asyncio.to_thread(navigate, tab_id, url)


async def read_async(tab_id: str, selector: str = "body") -> dict[str, Any]:
    return await asyncio.to_thread(read, tab_id, selector)


async def click_async(tab_id: str, selector: str) -> dict[str, Any]:
    return await asyncio.to_thread(click, tab_id, selector)


async def type_async(tab_id: str, selector: str, text: str) -> dict[str, Any]:
    return await asyncio.to_thread(type_text, tab_id, selector, text)


async def screenshot_async(tab_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(screenshot, tab_id)
