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

from .api import BB8Error, async_probe
from .bluetooth import async_candidates, normalise_address
from .const import CONF_EXPERIMENTAL, DEFAULT_NAME, DOMAIN

MANUAL_ENTRY = "manual"


# ConfigFlow is Any when Home Assistant is not installed (CI), hiding its domain kwarg.
class SpheroBB8ConfigFlow(ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    VERSION = 1

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SpheroBB8OptionsFlow()

    def _entry(self, address: str, name: str) -> ConfigFlowResult:
        return self.async_create_entry(
            title=name, data={CONF_ADDRESS: address, CONF_NAME: name}
        )

    async def _check(self, address: str) -> str | None:
        """Abort if already set up; otherwise the error key, or None if it is a BB-8."""
        await self.async_set_unique_id(address, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        try:
            is_bb8 = await async_probe(self.hass, address)
        except BB8Error:
            return "cannot_connect"
        return None if is_bb8 else "not_bb8"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        candidates = {c.address: c for c in async_candidates(self.hass)}
        if not candidates:
            return await self.async_step_manual()
        errors: dict[str, str] = {}
        if user_input is not None:
            choice = user_input[CONF_ADDRESS]
            if choice == MANUAL_ENTRY:
                return await self.async_step_manual()
            if choice in candidates:
                error = await self._check(choice)
                if error is None:
                    return self._entry(choice, candidates[choice].name)
                errors["base"] = error
        choices = {
            address: f"{c.name} ({address}, RSSI {c.rssi})" for address, c in candidates.items()
        }
        choices[MANUAL_ENTRY] = "Enter an address manually"
        schema = vol.Schema({vol.Required(CONF_ADDRESS): vol.In(choices)})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                address = normalise_address(user_input[CONF_ADDRESS])
            except ValueError:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                error = await self._check(address)
                if error is None:
                    return self._entry(address, user_input.get(CONF_NAME) or DEFAULT_NAME)
                errors["base"] = error
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): str,
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
            }
        )
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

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
        address = self._discovery.address.upper()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._check(address)
            if error is None:
                return self._entry(address, self._discovery.name)
            errors["base"] = error
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": self._discovery.name},
            errors=errors,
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
