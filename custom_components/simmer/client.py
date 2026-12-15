"""Simmer's /api/ha, as the integration uses it.

This module knows nothing about Home Assistant, so it is tested on its own against a stand-in
Simmer. The routes are described in the README's "What Simmer serves" section.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .const import VERSION

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 20
# Waits between attempts at the live event stream, in seconds, the last repeated.
RETRY_DELAYS = (1, 2, 5, 10, 30, 60)
USER_AGENT = f"simmer-homeassistant/{VERSION}"


class SimmerError(Exception):
    """Simmer answered with an error, or couldn't be reached."""


class SimmerAuthError(SimmerError):
    """Simmer turned the login away: a wrong or used code, or a revoked token."""


class SimmerNoEvents(SimmerError):
    """This Simmer has no live event stream yet; polling covers it."""


def clean_url(url: str) -> str:
    """'https://simmer.example.com/ ' as 'https://simmer.example.com'; anything else raises."""
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise SimmerError(f"{url} isn't an http(s) address")
    return url


def clean_code(code: str) -> str:
    """'abcd-2345 ' as 'ABCD2345'."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _detail(body: Any, status: int) -> str:
    if isinstance(body, dict) and isinstance(body.get("detail"), str):
        return body["detail"]
    return f"Simmer answered {status}"


async def pair(session: aiohttp.ClientSession, url: str, code: str) -> dict[str, Any]:
    """Trades a one-time pairing code for a token. Answers {token, household, version}."""
    try:
        async with session.post(
            f"{url}/api/ha/pair",
            json={"code": clean_code(code)},
            headers={"User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        ) as resp:
            if resp.status in (401, 403, 404, 410):
                raise SimmerAuthError("That pairing code is wrong or expired")
            body = await resp.json(content_type=None) if resp.content_length != 0 else None
            if resp.status >= 400:
                raise SimmerError(_detail(body, resp.status))
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
        raise SimmerError(f"Can't reach Simmer at {url}: {err}") from err
    if not isinstance(body, dict) or not isinstance(body.get("token"), str) or not body["token"]:
        raise SimmerError("Simmer gave no token")
    return body


class SimmerClient:
    """Calls to one Simmer with its token."""

    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        self._session = session
        self.url = url
        self._token = token

    def _headers(self, ha_user: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._token}", "User-Agent": USER_AGENT}
        if ha_user:
            headers["X-HA-User"] = ha_user
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        ha_user: str | None = None,
    ) -> Any:
        try:
            async with self._session.request(
                method,
                f"{self.url}/api/ha{path}",
                params=params,
                json=body,
                headers=self._headers(ha_user),
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                if resp.status == 401:
                    raise SimmerAuthError("Simmer turned the token away")
                text = await resp.text()
                data = json.loads(text) if text else None
                if resp.status >= 400:
                    raise SimmerError(_detail(data, resp.status))
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SimmerError(f"Can't reach Simmer at {self.url}: {err}") from err
        except ValueError as err:
            raise SimmerError(f"Simmer sent something that isn't JSON: {err}") from err

    async def state(self) -> dict[str, Any]:
        data = await self._request("GET", "/state")
        if not isinstance(data, dict):
            raise SimmerError("Simmer's state isn't an object")
        return data

    async def meals(self, start: str, end: str) -> list[dict[str, Any]]:
        data = await self._request("GET", "/meals", params={"start": start, "end": end})
        return list((data or {}).get("meals") or [])

    async def recipes(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        data = await self._request("GET", "/recipes", params={"q": query, "limit": limit})
        return list((data or {}).get("recipes") or [])

    async def add_grocery_item(self, text: str, ha_user: str | None = None) -> dict[str, Any]:
        return await self._request(
            "POST", "/grocery/items", body={"text": text}, ha_user=ha_user
        ) or {}

    async def plan_meal(self, meal: dict[str, Any], ha_user: str | None = None) -> dict[str, Any]:
        return await self._request("POST", "/meals", body=meal, ha_user=ha_user) or {}

    async def clear_meal(self, day: str, meal_type: str, ha_user: str | None = None) -> None:
        await self._request(
            "DELETE", "/meals", params={"date": day, "meal_type": meal_type}, ha_user=ha_user
        )

    async def register_webhook(self, webhook_id: str) -> None:
        """Simmer posts its notifications to this webhook from now on."""
        await self._request("PUT", "/notifications", body={"webhook_id": webhook_id})

    async def drop_webhook(self) -> None:
        await self._request("DELETE", "/notifications")

    async def import_recipe(self, url: str, ha_user: str | None = None) -> dict[str, Any]:
        return await self._request(
            "POST", "/recipes/import", body={"url": url}, ha_user=ha_user
        ) or {}

    async def events(self) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """One connection to the live event stream: (name, data) until it ends.

        Raises SimmerNoEvents when this Simmer has no stream (404), SimmerAuthError on 401.
        """
        try:
            async with self._session.get(
                f"{self.url}/api/ha/events",
                headers={**self._headers(), "Accept": "text/event-stream"},
                # No total limit: the stream lasts. Simmer pings every 30 s, so a silence of
                # 90 s means the connection is gone.
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=REQUEST_TIMEOUT, sock_read=90),
            ) as resp:
                if resp.status == 401:
                    raise SimmerAuthError("Simmer turned the token away")
                if resp.status in (404, 405):
                    raise SimmerNoEvents("No /api/ha/events on this Simmer")
                if resp.status >= 400:
                    raise SimmerError(f"Simmer answered {resp.status} for events")
                name, data_lines = "message", []
                async for raw in resp.content:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line:
                        if data_lines:
                            yield name, _event_data("\n".join(data_lines))
                        name, data_lines = "message", []
                    elif line.startswith(":"):
                        continue
                    elif line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip(" "))
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SimmerError(f"Lost Simmer's events: {err}") from err


def _event_data(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError:
        return {"text": text}
    return data if isinstance(data, dict) else {"value": data}


def meals_of(day: dict[str, Any] | None, meal_type: str) -> list[dict[str, Any]]:
    """The slots of one meal type on a day from /state, in Simmer's order."""
    if not isinstance(day, dict):
        return []
    return [m for m in day.get("meals") or [] if m.get("meal_type") == meal_type]


def titles(slots: list[dict[str, Any]]) -> str | None:
    """'Chicken tikka' or 'Chicken tikka & Rice'; None when nothing is planned."""
    names = [str(s.get("title")) for s in slots if s.get("title")]
    return " & ".join(names) if names else None
