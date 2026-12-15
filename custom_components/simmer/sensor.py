"""Tonight's dinner, today's other meals, tomorrow's dinner and the grocery list's count."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimmerConfigEntry
from .client import meals_of, titles
from .entity import SimmerEntity

# What a meal sensor shows besides its title, from the first slot.
SLOT_ATTRS = ("kind", "time", "notes", "recipe_id", "url", "image_url", "prep_min", "cook_min", "servings", "eaters")


@dataclass(frozen=True, kw_only=True)
class MealSensorDescription(SensorEntityDescription):
    day: str
    meal_type: str


MEALS = (
    MealSensorDescription(key="tonight", translation_key="tonight", day="today", meal_type="dinner", icon="mdi:silverware-fork-knife"),
    MealSensorDescription(key="breakfast", translation_key="breakfast", day="today", meal_type="breakfast", icon="mdi:coffee"),
    MealSensorDescription(key="lunch", translation_key="lunch", day="today", meal_type="lunch", icon="mdi:food"),
    MealSensorDescription(key="tomorrow", translation_key="tomorrow", day="tomorrow", meal_type="dinner", icon="mdi:calendar-arrow-right"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SimmerConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    add(
        [MealSensor(coordinator, d) for d in MEALS]
        + [GrocerySensor(coordinator), RecipeCountSensor(coordinator)]
    )


class MealSensor(SimmerEntity, SensorEntity):
    """The title of a planned meal; unknown when nothing is planned."""

    entity_description: MealSensorDescription

    def __init__(self, coordinator, description: MealSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    def _slots(self) -> list[dict[str, Any]]:
        d = self.entity_description
        return meals_of((self.coordinator.data or {}).get(d.day), d.meal_type)

    @property
    def native_value(self) -> str | None:
        return titles(self._slots())

    @property
    def entity_picture(self) -> str | None:
        slots = self._slots()
        return slots[0].get("image_url") if slots else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots = self._slots()
        day = (self.coordinator.data or {}).get(self.entity_description.day) or {}
        attrs: dict[str, Any] = {"date": day.get("date")}
        if slots:
            attrs.update({k: slots[0].get(k) for k in SLOT_ATTRS})
            attrs["meals"] = [s.get("title") for s in slots]
        return attrs


class GrocerySensor(SimmerEntity, SensorEntity):
    """How many items are left on the active list. The list itself stays in Simmer."""

    _attr_translation_key = "grocery"
    _attr_icon = "mdi:cart-outline"
    _attr_native_unit_of_measurement = "items"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "grocery")

    def _list(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("grocery") or {}

    @property
    def native_value(self) -> int:
        return int(self._list().get("open_count") or 0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        grocery = self._list()
        return {
            "list": grocery.get("name"),
            "items": [_item_text(i) for i in grocery.get("items") or []],
        }


def _item_text(item: dict[str, Any]) -> str:
    """'2 l Milk', or 'Paper towels'."""
    amount = " ".join(
        str(v) for v in (_number(item.get("quantity")), item.get("unit")) if v not in (None, "")
    )
    return f"{amount} {item.get('text', '')}".strip()


def _number(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


class RecipeCountSensor(SimmerEntity, SensorEntity):
    _attr_translation_key = "recipes"
    _attr_icon = "mdi:book-open-variant"
    _attr_native_unit_of_measurement = "recipes"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "recipes")

    @property
    def native_value(self) -> int | None:
        recipes = (self.coordinator.data or {}).get("recipes") or {}
        return recipes.get("count")
