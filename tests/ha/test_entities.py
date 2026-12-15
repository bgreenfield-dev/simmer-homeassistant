"""Simmer's sensors, calendar, services and events in Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.simmer.const import DOMAIN
from fake_simmer import SLOT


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
    assert result == {"title": "Chicken tikka", "date": "2026-12-15", "time": None, "notes": None}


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


async def test_note_meals_with_a_time_and_notes_and_clearing(hass: HomeAssistant, loaded) -> None:
    fake = loaded.runtime_data.client
    result = await hass.services.async_call(
        DOMAIN,
        "plan_meal",
        {"date": "2026-12-15", "note": "Tacos", "time": "18:30", "notes": "Thaw the chicken",
         "replace": True},
        blocking=True,
        return_response=True,
    )  # fmt: skip
    assert fake.writes[-1][1] == {
        "date": "2026-12-15", "meal_type": "dinner", "text": "Tacos", "time": "18:30",
        "notes": "Thaw the chicken", "replace": True,
    }  # fmt: skip
    assert result["time"] == "18:30" and result["notes"] == "Thaw the chicken"
    await hass.services.async_call(DOMAIN, "clear_meal", {"date": "2026-12-15"}, blocking=True)
    assert fake.writes[-1] == ("clear", ("2026-12-15", "dinner"), None)


async def test_tonight_shows_a_note_meal_time_and_notes(hass: HomeAssistant, loaded) -> None:
    fake = loaded.runtime_data.client
    fake.state_data["today"]["meals"] = [
        {**SLOT, "title": "Tacos", "kind": "note", "recipe_id": None, "time": "18:30",
         "notes": "Thaw the chicken"}
    ]  # fmt: skip
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    tonight = hass.states.get("sensor.simmer_tonight")
    assert tonight.state == "Tacos"
    assert (tonight.attributes["kind"], tonight.attributes["time"]) == ("note", "18:30")
    assert tonight.attributes["notes"] == "Thaw the chicken"


async def test_notifications_reach_courier_and_the_bus(
    hass: HomeAssistant, loaded, hass_client_no_auth
) -> None:
    fake = loaded.runtime_data.client
    await hass.async_block_till_done()
    hook = loaded.data["webhook_id"]
    assert fake.webhook_id == hook

    sent = async_mock_service(hass, "courier", "send")
    hass.states.async_set("person.sam", "home", {"user_id": "ha-sam"})
    fired = async_capture_events(hass, "simmer_notification")
    client = await hass_client_no_auth()
    payload = {
        "event": "list_ready", "title": "Groceries ready", "message": "12 items",
        "url": "https://simmer.example.com/groceries",
        "people": [{"name": "Alex", "ha_user_id": "ha-alex"}],
        "subject": {"name": "Sam", "ha_user_id": "ha-sam"},
    }  # fmt: skip
    resp = await client.post(f"/api/webhook/{hook}", json=payload)
    assert resp.status == 200
    await hass.async_block_till_done()
    assert fired[0].data["event"] == "list_ready" and fired[0].data["subject"] == "Sam"
    assert sent[0].data == {
        "notification": "simmer_list_ready", "title": "Groceries ready", "message": "12 items",
        "url": "https://simmer.example.com/groceries", "subject": "person.sam",
        "variables": {"simmer": fired[0].data},
    }  # fmt: skip

    # A blank option sends it nowhere but the bus.
    hass.config_entries.async_update_entry(loaded, options={"courier_list_ready": ""})
    await client.post(f"/api/webhook/{hook}", json=payload)
    await hass.async_block_till_done()
    assert len(sent) == 1 and len(fired) == 2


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
