"""Adding Simmer: the address and a pairing code, and pairing again."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.simmer.client import SimmerAuthError, SimmerError
from custom_components.simmer.const import DOMAIN

PAIR = "custom_components.simmer.config_flow.pair"
PAIRED = {"token": "smr_ha_new", "household": {"id": 1, "name": "Home"}, "version": "0.1.0"}


async def start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_pairs_with_a_code(hass: HomeAssistant, fake_simmer) -> None:
    flow = await start(hass)
    assert flow["type"] is FlowResultType.FORM
    with patch(PAIR, return_value=PAIRED) as pair:
        done = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"url": " https://simmer.example.com/ ", "code": "abcd-2345"}
        )
    assert pair.call_args.args[1:] == ("https://simmer.example.com", "abcd-2345")
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["title"] == "Home"
    assert done["result"].unique_id == "1"
    assert done["data"] == {"url": "https://simmer.example.com", "token": "smr_ha_new"}


async def test_says_which_field_is_wrong(hass: HomeAssistant, fake_simmer) -> None:
    flow = await start(hass)
    bad_url = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": "simmer.example.com", "code": "ABCD2345"}
    )
    assert bad_url["errors"] == {"url": "bad_url"}
    with patch(PAIR, side_effect=SimmerAuthError("bad")):
        bad = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"url": "https://simmer.example.com", "code": "WRONG"}
        )
    assert bad["errors"] == {"code": "bad_code"}
    with patch(PAIR, side_effect=SimmerError("down")):
        down = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"url": "https://simmer.example.com", "code": "ABCD2345"}
        )
    assert down["errors"] == {"url": "cannot_connect"}


async def test_same_household_twice_updates_it(hass: HomeAssistant, loaded) -> None:
    flow = await start(hass)
    with patch(PAIR, return_value=PAIRED):
        again = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"url": "https://simmer.example.com", "code": "ABCD2345"}
        )
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "already_configured"
    assert loaded.data["token"] == "smr_ha_new"


async def test_pairs_again_after_a_revoke(hass: HomeAssistant, loaded) -> None:
    flow = await loaded.start_reauth_flow(hass)
    assert flow["step_id"] == "reauth_confirm"
    with patch(PAIR, return_value=PAIRED):
        done = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"code": "ABCD2345"}
        )
    assert done["reason"] == "reauth_successful"
    assert loaded.data["token"] == "smr_ha_new"


async def test_options_pick_courier_notifications(hass: HomeAssistant, loaded) -> None:
    flow = await hass.config_entries.options.async_init(loaded.entry_id)
    assert flow["step_id"] == "init"
    done = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"courier_list_ready": " groceries ", "courier_shopping": "shopping"}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.options["courier_list_ready"] == "groceries"
    assert loaded.options["courier_ideas"] == ""  # left blank: none
