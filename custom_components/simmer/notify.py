"""Simmer's notifications, through Home Assistant.

The integration registers a webhook with Simmer (PUT /api/ha/notifications). Simmer posts each
event there once: {event, title, message, url, people: [{name, ha_user_id}], subject}. Every
one fires `simmer_notification` on the bus, for automations; and when Courier is installed it
goes to the Courier notification the options name for that event, which decides who gets it.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .client import SimmerError
from .const import CONF_WEBHOOK_ID, COURIER_PREFIX, DOMAIN

_LOGGER = logging.getLogger(__name__)

COURIER = "courier"
EVENT = f"{DOMAIN}_notification"


def courier_notification(entry: ConfigEntry, event: str) -> str:
    """The Courier notification for one Simmer event; blank means none."""
    return str(entry.options.get(f"{COURIER_PREFIX}{event}", f"{DOMAIN}_{event}")).strip()


@callback
def person_of(hass: HomeAssistant, ha_user_id: str | None) -> str | None:
    """The person.* entity of a Home Assistant user, for Courier's subject."""
    if not ha_user_id:
        return None
    for state in hass.states.async_all("person"):
        if state.attributes.get("user_id") == ha_user_id:
            return state.entity_id
    return None


async def async_setup(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Listens on the entry's webhook and tells Simmer about it (in the background)."""
    hook = entry.data.get(CONF_WEBHOOK_ID)
    if not hook:
        hook = webhook.async_generate_id()
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_WEBHOOK_ID: hook})

    async def handle(hass: HomeAssistant, webhook_id: str, request: web.Request) -> None:
        try:
            payload = await request.json()
        except ValueError:
            return None
        if isinstance(payload, dict) and payload.get("event"):
            await deliver(hass, entry, payload)
        return None

    webhook.async_register(
        hass, DOMAIN, f"Simmer ({entry.title})", hook, handle, allowed_methods=["POST"]
    )

    async def register() -> None:
        try:
            await entry.runtime_data.client.register_webhook(hook)
        except SimmerError as err:
            _LOGGER.warning("Simmer won't send notifications to Home Assistant: %s", err)

    entry.async_create_background_task(hass, register(), f"{DOMAIN} webhook")


@callback
def async_unload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if hook := entry.data.get(CONF_WEBHOOK_ID):
        webhook.async_unregister(hass, hook)


async def deliver(hass: HomeAssistant, entry: ConfigEntry, payload: dict[str, Any]) -> None:
    event = str(payload["event"])
    subject = payload.get("subject") or {}
    data = {
        "event": event,
        "title": payload.get("title"),
        "message": payload.get("message"),
        "url": payload.get("url"),
        "people": [p.get("name") for p in payload.get("people") or [] if isinstance(p, dict)],
        "subject": subject.get("name"),
        "config_entry_id": entry.entry_id,
    }
    hass.bus.async_fire(EVENT, data)

    name = courier_notification(entry, event)
    if not name or not hass.services.has_service(COURIER, "send"):
        return
    call: dict[str, Any] = {"notification": name, "variables": {"simmer": data}}
    for key in ("title", "message", "url"):
        if data[key]:
            call[key] = data[key]
    if person := person_of(hass, subject.get("ha_user_id")):
        call["subject"] = person
    try:
        await hass.services.async_call(COURIER, "send", call, blocking=True)
    except (HomeAssistantError, vol.Invalid) as err:
        _LOGGER.warning("Courier didn't send Simmer's %s: %s", event, err)
