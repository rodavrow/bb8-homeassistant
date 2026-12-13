"""Configuration numbers: linger time and per-mode movement limits.

Movement limits are ordinary config entities so people and agents (for example through
Home Assistant's MCP server) can tune them; the motion layer enforces hard bounds.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfLength, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import LINGER_MAX_S, LINGER_MIN_S
from .entity import BB8Entity
from .models import RuntimeData
from .motion import LIMIT_BOUNDS, MovementMode

_LOGGER = logging.getLogger(__name__)

FULL_SPEED = 255


@dataclass(frozen=True, kw_only=True)
class MovementLimitDescription(NumberEntityDescription):
    movement_mode: MovementMode
    limit: str
    shown: Callable[[float], float]  # stored limit -> displayed value
    stored: Callable[[float], float]  # displayed value -> stored limit


def _percent(units: float) -> float:
    return round(units * 100 / FULL_SPEED)


def _units(percent: float) -> float:
    return round(percent * FULL_SPEED / 100)


def _seconds(ms: float) -> float:
    return round(ms / 1000, 2)


def _ms(seconds: float) -> float:
    return round(seconds * 1000)


def _same(value: float) -> float:
    return value


def _limits_for(mode: MovementMode, prefix: str, distance_step: float) -> list[MovementLimitDescription]:
    bounds = LIMIT_BOUNDS[mode]

    def describe(
        suffix: str,
        limit: str,
        shown: Callable[[float], float],
        stored: Callable[[float], float],
        step: float,
        unit: str | None,
    ) -> MovementLimitDescription:
        low, high = bounds[limit]
        return MovementLimitDescription(
            key=f"{prefix}_{suffix}",
            movement_mode=mode,
            limit=limit,
            shown=shown,
            stored=stored,
            # Round the speed minimum up so the lowest shown percent maps inside the bounds.
            native_min_value=math.ceil(low * 100 / FULL_SPEED) if limit == "speed_cap" else shown(low),
            native_max_value=shown(high),
            native_step=step,
            native_unit_of_measurement=unit,
            entity_category=EntityCategory.CONFIG,
            mode=NumberMode.BOX,
        )

    return [
        describe("speed", "speed_cap", _percent, _units, 1, PERCENTAGE),
        describe("roll_time", "max_roll_ms", _seconds, _ms, 0.05, UnitOfTime.SECONDS),
        describe("distance", "displacement_budget_cm", _same, _same, distance_step,
                 UnitOfLength.CENTIMETERS),
        describe("movement_scale", "movement_scale", _same, _same, 0.1, None),
    ]


MOVEMENT_LIMITS: tuple[MovementLimitDescription, ...] = (
    *_limits_for(MovementMode.TABLE_TOP, "table_top", 1),
    *_limits_for(MovementMode.FLOOR, "floor", 10),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    entities: list[NumberEntity] = [LingerNumber(runtime)]
    entities.extend(MovementLimitNumber(runtime, d) for d in MOVEMENT_LIMITS)
    async_add_entities(entities)


class LingerNumber(BB8Entity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = LINGER_MIN_S // 60
    _attr_native_max_value = LINGER_MAX_S // 60
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "linger_time")

    @property
    def native_value(self) -> float:
        return float(self.runtime.api.linger_seconds) / 60

    async def async_set_native_value(self, value: float) -> None:
        self.controller.set_linger_seconds(round(value * 60))
        self.coordinator.async_push()


class MovementLimitNumber(BB8Entity, RestoreNumber):
    """One tunable movement limit; the last value is restored after a restart."""

    entity_description: MovementLimitDescription

    def __init__(self, runtime: RuntimeData, description: MovementLimitDescription) -> None:
        super().__init__(runtime, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float:
        d = self.entity_description
        return d.shown(getattr(self.controller.motion.limits_for(d.movement_mode), d.limit))

    def _apply(self, value: float) -> None:
        d = self.entity_description
        self.controller.set_movement_limit(d.movement_mode, d.limit, d.stored(value))

    async def async_set_native_value(self, value: float) -> None:
        try:
            self._apply(value)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is None or last.native_value is None:
            return
        try:
            self._apply(last.native_value)
        except ValueError as err:
            _LOGGER.warning("Ignoring saved %s: %s", self.entity_description.key, err)
