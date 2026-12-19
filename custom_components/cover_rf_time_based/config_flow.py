"""Config flow for Cover RF Time Based."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.cover import CoverDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    CONF_ALWAYS_CONFIDENT,
    CONF_AVAILABILITY_TEMPLATE,
    CONF_CLOSE_SCRIPT,
    CONF_COVER_ENTITY,
    CONF_DEVICE_CLASS,
    CONF_OPEN_SCRIPT,
    CONF_SEND_STOP_AT_ENDS,
    CONF_STOP_SCRIPT,
    CONF_TRAVELLING_TIME_DOWN,
    CONF_TRAVELLING_TIME_UP,
    DEFAULT_DEVICE_CLASS,
    DEFAULT_TRAVEL_TIME,
    DOMAIN,
)

SCRIPT_KEYS = (CONF_OPEN_SCRIPT, CONF_CLOSE_SCRIPT, CONF_STOP_SCRIPT)


def _schema(d: dict[str, Any], with_name: bool) -> vol.Schema:
    def sug(key):
        v = d.get(key)
        return {"suggested_value": v} if v not in (None, "") else {}

    fields: dict = {}
    if with_name:
        fields[vol.Required("name", default=d.get("name", ""))] = str
    fields.update(
        {
            vol.Required(
                CONF_TRAVELLING_TIME_UP,
                default=d.get(CONF_TRAVELLING_TIME_UP, DEFAULT_TRAVEL_TIME),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=600, step=0.5, unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_TRAVELLING_TIME_DOWN,
                default=d.get(CONF_TRAVELLING_TIME_DOWN, DEFAULT_TRAVEL_TIME),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=600, step=0.5, unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(CONF_OPEN_SCRIPT, description=sug(CONF_OPEN_SCRIPT)):
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="script")),
            vol.Optional(CONF_CLOSE_SCRIPT, description=sug(CONF_CLOSE_SCRIPT)):
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="script")),
            vol.Optional(CONF_STOP_SCRIPT, description=sug(CONF_STOP_SCRIPT)):
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="script")),
            vol.Optional(CONF_COVER_ENTITY, description=sug(CONF_COVER_ENTITY)):
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="cover")),
            vol.Optional(
                CONF_SEND_STOP_AT_ENDS, default=d.get(
                    CONF_SEND_STOP_AT_ENDS, False)
            ): bool,
            vol.Optional(
                CONF_ALWAYS_CONFIDENT, default=d.get(
                    CONF_ALWAYS_CONFIDENT, False)
            ): bool,
            vol.Optional(
                CONF_DEVICE_CLASS,
                default=d.get(CONF_DEVICE_CLASS, DEFAULT_DEVICE_CLASS),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[c.value for c in CoverDeviceClass],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="device_class",
                )
            ),
            vol.Optional(
                CONF_AVAILABILITY_TEMPLATE, description=sug(
                    CONF_AVAILABILITY_TEMPLATE)
            ): selector.TemplateSelector(),
        }
    )
    return vol.Schema(fields)


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in user_input.items() if v not in (None, "")}


def _validate(data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    has_cover = bool(data.get(CONF_COVER_ENTITY))
    has_any_script = any(data.get(k) for k in SCRIPT_KEYS)
    has_all_scripts = all(data.get(k) for k in SCRIPT_KEYS)
    if has_cover and has_any_script:
        errors["base"] = "cover_and_scripts"
    elif not has_cover and not has_all_scripts:
        errors["base"] = "scripts_or_cover_required"
    return errors


class CoverRfTimeBasedConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            errors = _validate(data)
            if not errors:
                await self.async_set_unique_id(slugify(data["name"]))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=data["name"], data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}, with_name=True),
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Import from legacy configuration.yaml."""
        await self.async_set_unique_id(import_data["unique_id"])
        self._abort_if_unique_id_configured()
        data = {k: v for k, v in import_data.items() if k != "unique_id"}
        return self.async_create_entry(title=data["name"], data=data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CoverRfTimeBasedOptionsFlow()


class CoverRfTimeBasedOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            errors = _validate(data)
            if not errors:
                new = {"name": self.config_entry.data["name"], **data}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new
                )
                return self.async_create_entry(title="", data={})
        current = {**self.config_entry.data, **(user_input or {})}
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(current, with_name=False),
            errors=errors,
        )
