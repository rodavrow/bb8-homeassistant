"""Config flow: pick a nearby BB-8 or enter its Bluetooth address."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback

from .bluetooth import async_candidates, normalise_address
from .const import CONF_EXPERIMENTAL, DEFAULT_NAME, DOMAIN


# ConfigFlow is Any when Home Assistant is not installed (CI), hiding its domain kwarg.
class SpheroBB8ConfigFlow(ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    VERSION = 1

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SpheroBB8OptionsFlow()

    async def _create(self, address: str, name: str) -> ConfigFlowResult:
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=name, data={CONF_ADDRESS: address, CONF_NAME: name}
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        candidates = {c.address: c for c in async_candidates(self.hass)}
        if user_input is not None:
            try:
                address = normalise_address(user_input[CONF_ADDRESS])
            except ValueError:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                found = candidates.get(address)
                name = found.name if found else user_input.get(CONF_NAME) or DEFAULT_NAME
                return await self._create(address, name)

        if candidates and not errors:
            choices = {
                address: f"{c.name} ({address}, RSSI {c.rssi})"
                for address, c in candidates.items()
            }
            schema = vol.Schema({vol.Required(CONF_ADDRESS): vol.In(choices)})
        else:
            schema = vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
                }
            )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Used once a manifest matcher exists (after the name is confirmed)."""
        if not discovery_info.connectable:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._discovery is not None
        if user_input is not None:
            return await self._create(self._discovery.address.upper(), self._discovery.name)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": self._discovery.name},
        )


class SpheroBB8OptionsFlow(OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = bool(self.config_entry.options.get(CONF_EXPERIMENTAL, False))
        schema = vol.Schema({vol.Required(CONF_EXPERIMENTAL, default=current): bool})
        return self.async_show_form(step_id="init", data_schema=schema)
