"""Simmer: tonight's dinner, the week's meals and the grocery count in Home Assistant.

Simmer is the source of truth. The integration reads its state through /api/ha, follows its
live events when Simmer has them, and sends the few things worth doing from Home Assistant
(add to the grocery list, plan or clear a meal, import a recipe) back to it. Simmer's
notifications come in on a webhook and go on to Courier (notify.py).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from . import notify
from .client import SimmerAuthError, SimmerClient, SimmerError
from .const import CONF_TOKEN, CONF_URL, DOMAIN, MEAL_TYPES, PLATFORMS
from .coordinator import SimmerCoordinator

type SimmerConfigEntry = ConfigEntry[SimmerCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

ENTRY = vol.Optional("config_entry_id")

ADD_ITEM_SCHEMA = vol.Schema({vol.Required("item"): cv.string, ENTRY: cv.string})
PLAN_MEAL_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional("date"): cv.date,
            vol.Optional("meal_type", default="dinner"): vol.In(MEAL_TYPES),
            vol.Exclusive("recipe", "what"): cv.string,
            # A note: a meal without a recipe. "text" is its older name.
            vol.Exclusive("note", "what"): cv.string,
            vol.Exclusive("text", "what"): cv.string,
            vol.Optional("time"): cv.time,
            vol.Optional("notes"): vol.All(cv.string, vol.Length(max=200)),
            vol.Optional("servings"): vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
            vol.Optional("replace", default=False): cv.boolean,
            ENTRY: cv.string,
        }
    ),
    cv.has_at_least_one_key("recipe", "note", "text"),
)
CLEAR_MEAL_SCHEMA = vol.Schema(
    {
        vol.Optional("date"): cv.date,
        vol.Optional("meal_type", default="dinner"): vol.In(MEAL_TYPES),
        ENTRY: cv.string,
    }
)
IMPORT_SCHEMA = vol.Schema({vol.Required("url"): cv.url, ENTRY: cv.string})


def _entry(hass: HomeAssistant, call: ServiceCall) -> SimmerConfigEntry:
    wanted = call.data.get("config_entry_id")
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED and (not wanted or entry.entry_id == wanted):
            return entry
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_connected")


async def _pick_recipe(client: SimmerClient, name: str) -> dict[str, Any]:
    """The recipe a spoken or typed name means: an exact title first, else the only match."""
    found = await client.recipes(name)
    exact = [r for r in found if str(r.get("title", "")).casefold() == name.strip().casefold()]
    if exact:
        return exact[0]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_recipe",
            translation_placeholders={"name": name},
        )
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="many_recipes",
        translation_placeholders={
            "name": name,
            "titles": ", ".join(str(r.get("title")) for r in found[:5]),
        },
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """simmer.add_grocery_item, simmer.plan_meal, simmer.clear_meal and simmer.import_recipe."""

    async def run(call: ServiceCall, action) -> Any:
        coordinator = _entry(hass, call).runtime_data
        try:
            result = await action(coordinator.client, call.context.user_id)
        except SimmerAuthError as err:
            coordinator.config_entry.async_start_reauth(hass)
            raise HomeAssistantError(str(err)) from err
        except SimmerError as err:
            raise HomeAssistantError(str(err)) from err
        await coordinator.async_request_refresh()
        return result

    async def add_grocery_item(call: ServiceCall) -> None:
        item = call.data["item"].strip()
        if not item:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="empty_item")
        await run(call, lambda c, who: c.add_grocery_item(item, who))

    async def plan_meal(call: ServiceCall) -> ServiceResponse:
        day: date = call.data.get("date") or dt_util.now().date()

        async def action(client: SimmerClient, who: str | None) -> dict[str, Any]:
            meal: dict[str, Any] = {"date": day.isoformat(), "meal_type": call.data["meal_type"]}
            if "recipe" in call.data:
                meal["recipe_id"] = (await _pick_recipe(client, call.data["recipe"]))["id"]
            else:
                meal["text"] = call.data.get("note") or call.data["text"]
            if "time" in call.data:
                meal["time"] = call.data["time"].strftime("%H:%M")
            if call.data.get("notes", "").strip():
                meal["notes"] = call.data["notes"].strip()
            if "servings" in call.data:
                meal["servings"] = call.data["servings"]
            if call.data["replace"]:
                meal["replace"] = True
            return await client.plan_meal(meal, who)

        slot = await run(call, action)
        return {
            "title": slot.get("title"),
            "date": slot.get("date", day.isoformat()),
            "time": slot.get("time"),
            "notes": slot.get("notes"),
        }

    async def clear_meal(call: ServiceCall) -> None:
        day: date = call.data.get("date") or dt_util.now().date()
        await run(call, lambda c, who: c.clear_meal(day.isoformat(), call.data["meal_type"], who))

    async def import_recipe(call: ServiceCall) -> None:
        await run(call, lambda c, who: c.import_recipe(call.data["url"], who))

    hass.services.async_register(DOMAIN, "add_grocery_item", add_grocery_item, ADD_ITEM_SCHEMA)
    hass.services.async_register(
        DOMAIN, "plan_meal", plan_meal, PLAN_MEAL_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "clear_meal", clear_meal, CLEAR_MEAL_SCHEMA)
    hass.services.async_register(DOMAIN, "import_recipe", import_recipe, IMPORT_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SimmerConfigEntry) -> bool:
    client = SimmerClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN]
    )
    coordinator = SimmerCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start_listening()
    await notify.async_setup(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SimmerConfigEntry) -> bool:
    notify.async_unload(hass, entry)
    await entry.runtime_data.stop_listening()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SimmerConfigEntry) -> None:
    """Removed from Home Assistant: Simmer stops posting notifications here."""
    client = SimmerClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN]
    )
    try:
        await client.drop_webhook()
    except SimmerError:
        pass
