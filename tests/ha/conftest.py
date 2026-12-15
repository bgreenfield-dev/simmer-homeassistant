"""Home Assistant's own test harness, for the entities, services and config flow.

These need pytest-homeassistant-custom-component (requirements-test.txt). The harness blocks
sockets, so a FakeClient stands in for SimmerClient; tests/test_client.py covers the real one
against a stand-in server.
"""

from __future__ import annotations

import asyncio
import copy
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

# custom_components/ on the path, as Home Assistant finds it in a config folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_simmer import SLOT, STATE  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.simmer.client import SimmerAuthError, SimmerNoEvents  # noqa: E402
from custom_components.simmer.const import DOMAIN  # noqa: E402


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakeClient:
    """Stands in for SimmerClient: answers from STATE and records writes."""

    instances: list["FakeClient"] = []

    def __init__(self, session, url: str, token: str) -> None:
        self.url = url
        self.token = token
        self.state_data: dict[str, Any] = copy.deepcopy(STATE)
        self.writes: list[tuple[str, Any, str | None]] = []
        self.revoked = False
        self.queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        self.has_events = True
        self.webhook_id: str | None = None
        self.recipe_list = [
            {"id": 17, "title": "Chicken tikka"},
            {"id": 18, "title": "Chicken tikka masala"},
            {"id": 20, "title": "Lentil soup"},
        ]
        FakeClient.instances.append(self)

    async def state(self) -> dict[str, Any]:
        if self.revoked:
            raise SimmerAuthError("revoked")
        return copy.deepcopy(self.state_data)

    async def meals(self, start: str, end: str) -> list[dict[str, Any]]:
        self.writes.append(("meals?", (start, end), None))
        return [SLOT, {**SLOT, "id": 42, "date": "2026-12-15", "meal_type": "lunch", "title": "Soup"}]

    async def recipes(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        return [r for r in self.recipe_list if query.lower() in r["title"].lower()]

    async def add_grocery_item(self, text: str, ha_user=None) -> dict[str, Any]:
        self.writes.append(("item", text, ha_user))
        return {"id": 11}

    async def plan_meal(self, meal: dict[str, Any], ha_user=None) -> dict[str, Any]:
        self.writes.append(("meal", meal, ha_user))
        return {**SLOT, **meal, "title": meal.get("text") or "Chicken tikka"}

    async def clear_meal(self, day: str, meal_type: str, ha_user=None) -> None:
        self.writes.append(("clear", (day, meal_type), ha_user))

    async def register_webhook(self, webhook_id: str) -> None:
        self.webhook_id = webhook_id

    async def drop_webhook(self) -> None:
        self.webhook_id = None

    async def import_recipe(self, url: str, ha_user=None) -> dict[str, Any]:
        self.writes.append(("import", url, ha_user))
        return {"job_id": 55}

    async def events(self):
        if not self.has_events:
            raise SimmerNoEvents("none")
        while True:
            yield await self.queue.get()


@pytest.fixture
def fake_simmer():
    FakeClient.instances.clear()
    with patch("custom_components.simmer.SimmerClient", FakeClient):
        yield FakeClient


@pytest.fixture
async def loaded(hass, fake_simmer):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        unique_id="1",
        data={"url": "https://simmer.example.com", "token": "smr_ha_test"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
