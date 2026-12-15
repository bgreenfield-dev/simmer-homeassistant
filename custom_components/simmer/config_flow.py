"""Adding Simmer: its address and a one-time pairing code from Simmer's settings.

In Simmer, Settings → Home Assistant → Connect shows the code and a link that opens this flow.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import SimmerAuthError, SimmerError, clean_url, pair
from .const import CONF_CODE, CONF_TOKEN, CONF_URL, COURIER_PREFIX, DOMAIN, NOTIFICATIONS

CODE = vol.Schema({vol.Required(CONF_CODE): str})


class SimmerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SimmerOptionsFlow:
        return SimmerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = clean_url(user_input[CONF_URL])
            except SimmerError:
                errors[CONF_URL] = "bad_url"
            else:
                try:
                    paired = await pair(async_get_clientsession(self.hass), url, user_input[CONF_CODE])
                except SimmerAuthError:
                    errors[CONF_CODE] = "bad_code"
                except SimmerError:
                    errors[CONF_URL] = "cannot_connect"
                else:
                    household = paired.get("household") or {}
                    await self.async_set_unique_id(str(household.get("id", url)))
                    self._abort_if_unique_id_configured(
                        updates={CONF_URL: url, CONF_TOKEN: paired["token"]}
                    )
                    return self.async_create_entry(
                        title=household.get("name") or "Simmer",
                        data={CONF_URL: url, CONF_TOKEN: paired["token"]},
                    )
        schema = self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(CONF_URL): str, vol.Required(CONF_CODE): str}),
            user_input or {},
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"example_url": "https://simmer.example.com"},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                paired = await pair(
                    async_get_clientsession(self.hass), entry.data[CONF_URL], user_input[CONF_CODE]
                )
            except SimmerAuthError:
                errors[CONF_CODE] = "bad_code"
            except SimmerError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: paired["token"]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=CODE,
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )


class SimmerOptionsFlow(OptionsFlow):
    """Which Courier notification each of Simmer's notifications goes to; blank for none."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            # A cleared field is left out of user_input: that means none, not the default.
            return self.async_create_entry(
                data={
                    f"{COURIER_PREFIX}{e}": str(user_input.get(f"{COURIER_PREFIX}{e}", "")).strip()
                    for e in NOTIFICATIONS
                }
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    f"{COURIER_PREFIX}{event}",
                    description={
                        "suggested_value": options.get(
                            f"{COURIER_PREFIX}{event}", f"{DOMAIN}_{event}"
                        )
                    },
                ): str
                for event in NOTIFICATIONS
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
