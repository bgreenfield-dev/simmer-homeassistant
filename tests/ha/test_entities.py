"""Simmer's sensors, calendar, services and events in Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.simmer.const import DOMAIN


async def test_meal_and_list_sensors(hass: HomeAssistant, loaded) -> None:
    tonight = hass.states.get("sensor.simmer_tonight")
    assert tonight.state == "Chicken tikka"
    assert tonight.attributes["eaters"] == ["Sam", "Alex"]
    assert tonight.attributes["entity_picture"] == "https://simmer.example.com/img/17.webp"
    assert hass.states.get("sensor.simmer_tomorrow").state == "unknown"
    grocery = hass.states.get("sensor.simmer_grocery_list")
    assert grocery.state == "2"
    assert grocery.attributes["items"] == ["2 l Milk", "Paper towels"]
    assert hass.states.get("sensor.simmer_recipes").state == "84"


async def test_calendar_shows_the_plan(hass: HomeAssistant, loaded, hass_client) -> None:
    cal = hass.states.get("calendar.simmer_meals")
    assert cal.attributes["message"] == "Dinner: Chicken tikka"
    client = await hass_client()
    resp = await client.get(
        "/api/calendars/calendar.simmer_meals?start=2026-12-14T00:00:00Z&end=2026-12-21T00:00:00Z"
    )
    events = await resp.json()
    assert [e["summary"] for e in events] == ["Dinner: Chicken tikka", "Lunch: Soup"]
    assert events[0]["start"] == {"date": "2026-12-14"}


async def test_services_send_who_asked(hass: HomeAssistant, loaded) -> None:
    fake = loaded.runtime_data.client
    ctx = Context(user_id="ha-user-1")
    await hass.services.async_call(
        DOMAIN, "add_grocery_item", {"item": "Paper towels"}, blocking=True, context=ctx
    )
    result = await hass.services.async_call(
        DOMAIN,
        "plan_meal",
        {"date": "2026-12-15", "recipe": "chicken tikka", "servings": 6},
        blocking=True,
        context=ctx,
        return_response=True,
    )
    await hass.services.async_call(
        DOMAIN, "import_recipe", {"url": "https://example.com/r"}, blocking=True
    )
    assert fake.writes == [
        ("item", "Paper towels", "ha-user-1"),
        ("meal", {"date": "2026-12-15", "meal_type": "dinner", "recipe_id": 17, "servings": 6}, "ha-user-1"),
        ("import", "https://example.com/r", None),
    ]
    assert result == {"title": "Chicken tikka", "date": "2026-12-15"}


async def test_plan_meal_needs_a_clear_recipe(hass: HomeAssistant, loaded) -> None:
    with pytest.raises(ServiceValidationError, match="Several recipes"):
        await hass.services.async_call(
            DOMAIN, "plan_meal", {"recipe": "tikka"}, blocking=True
        )
    with pytest.raises(ServiceValidationError, match="No recipe"):
        await hass.services.async_call(
            DOMAIN, "plan_meal", {"recipe": "pavlova"}, blocking=True
        )
    await hass.services.async_call(
        DOMAIN, "plan_meal", {"text": "Pizza night", "meal_type": "dinner"}, blocking=True
    )
    meal = loaded.runtime_data.client.writes[-1][1]
    assert meal["text"] == "Pizza night"
    assert meal["date"] == dt_util.now().date().isoformat()


async def test_live_events_fire_and_refresh(hass: HomeAssistant, loaded) -> None:
    fired = async_capture_events(hass, "simmer_list_ready")
    fake = loaded.runtime_data.client
    fake.state_data["grocery"]["open_count"] = 7
    await fake.queue.put(("list_ready", {"list_id": 3, "name": "This week"}))
    await hass.async_block_till_done()
    assert fired[0].data == {"list_id": 3, "name": "This week", "config_entry_id": loaded.entry_id}
    assert hass.states.get("sensor.simmer_grocery_list").state == "7"
    assert loaded.runtime_data.live


async def test_a_revoked_token_asks_to_pair_again(
    hass: HomeAssistant, loaded, freezer: FrozenDateTimeFactory
) -> None:
    loaded.runtime_data.client.revoked = True
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_unloads(hass: HomeAssistant, loaded) -> None:
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
