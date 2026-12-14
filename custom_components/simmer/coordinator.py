"""Keeps Simmer's state fresh: a poll every few minutes, and at once on each live event."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    RETRY_DELAYS,
    SimmerAuthError,
    SimmerClient,
    SimmerError,
    SimmerNoEvents,
)
from .const import DOMAIN, EVENTS, POLL_MINUTES

_LOGGER = logging.getLogger(__name__)


class SimmerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Simmer's /state, shared by every entity of one entry."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SimmerClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=POLL_MINUTES),
        )
        self.client = client
        self.live = False
        self._listener: asyncio.Task[None] | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.state()
        except SimmerAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SimmerError as err:
            raise UpdateFailed(str(err)) from err

    def start_listening(self) -> None:
        self._listener = self.config_entry.async_create_background_task(
            self.hass, self._listen(), f"{DOMAIN} events"
        )

    async def stop_listening(self) -> None:
        if self._listener:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listener
            self._listener = None

    async def _listen(self) -> None:
        """Follows Simmer's event stream, reconnecting when it drops."""
        attempt = 0
        while True:
            try:
                async for name, data in self.client.events():
                    if not self.live:
                        self.live = True
                        attempt = 0
                    await self._on_event(name, data)
            except SimmerNoEvents:
                _LOGGER.debug("Simmer has no live events; polling every %s minutes", POLL_MINUTES)
                return
            except SimmerAuthError:
                # The next poll raises ConfigEntryAuthFailed and starts re-pairing.
                await self.async_request_refresh()
                return
            except SimmerError as err:
                _LOGGER.debug("Simmer's events dropped: %s", err)
            self.live = False
            await asyncio.sleep(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)])
            attempt += 1

    async def _on_event(self, name: str, data: dict[str, Any]) -> None:
        if name not in EVENTS:
            return
        self.hass.bus.async_fire(
            f"{DOMAIN}_{name}", {**data, "config_entry_id": self.config_entry.entry_id}
        )
        await self.async_request_refresh()
