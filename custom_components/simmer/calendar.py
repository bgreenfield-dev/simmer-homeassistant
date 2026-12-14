"""The meal plan as a calendar: one all-day event per planned meal."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimmerConfigEntry
from .client import SimmerError
from .const import MEAL_TYPES
from .entity import SimmerEntity

LABELS = {"breakfast": "Breakfast", "lunch": "Lunch", "dinner": "Dinner", "snack": "Snack"}
# Simmer answers at most this many days at once.
MAX_DAYS = 62


async def async_setup_entry(
    hass: HomeAssistant, entry: SimmerConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    add([MealCalendar(entry.runtime_data)])


def to_event(slot: dict[str, Any]) -> CalendarEvent | None:
    try:
        day = date.fromisoformat(str(slot["date"]))
    except (KeyError, ValueError):
        return None
    meal = str(slot.get("meal_type", ""))
    lines = []
    if slot.get("eaters"):
        lines.append("Eating: " + ", ".join(slot["eaters"]))
    minutes = (slot.get("prep_min") or 0) + (slot.get("cook_min") or 0)
    if minutes:
        lines.append(f"Ready in {minutes} min")
    if slot.get("url"):
        lines.append(str(slot["url"]))
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=f"{LABELS.get(meal, meal.title())}: {slot.get('title') or '?'}",
        description="\n".join(lines) or None,
        uid=f"simmer-{slot.get('id')}",
    )


def _order(slot: dict[str, Any]) -> int:
    meal = slot.get("meal_type")
    return MEAL_TYPES.index(meal) if meal in MEAL_TYPES else len(MEAL_TYPES)


class MealCalendar(SimmerEntity, CalendarEntity):
    _attr_translation_key = "meals"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "meals")

    @property
    def event(self) -> CalendarEvent | None:
        """Today's dinner, else today's first meal, else tomorrow's first."""
        data = self.coordinator.data or {}
        for day in ("today", "tomorrow"):
            slots = sorted(((data.get(day) or {}).get("meals") or []), key=_order)
            if not slots:
                continue
            dinner = [s for s in slots if s.get("meal_type") == "dinner"]
            return to_event((dinner or slots)[0])
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start = start_date.date()
        # end_date is exclusive in Home Assistant, inclusive in Simmer.
        end = min(end_date.date(), start + timedelta(days=MAX_DAYS - 1))
        try:
            slots = await self.coordinator.client.meals(start.isoformat(), end.isoformat())
        except SimmerError as err:
            raise HomeAssistantError(str(err)) from err
        slots.sort(key=lambda s: (str(s.get("date")), _order(s)))
        return [e for e in map(to_event, slots) if e is not None]
