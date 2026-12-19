"""Time based cover platform (UI configured, YAML import supported)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components.cover import (
    ATTR_POSITION,
    PLATFORM_SCHEMA as COVER_PLATFORM_SCHEMA,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    TrackTemplate,
    async_call_later,
    async_track_template_result,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.template import Template, result_as_boolean

from .const import (
    ATTR_ACTION,
    ATTR_CONFIDENT,
    ATTR_POSITION_TYPE,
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
    SERVICE_SET_KNOWN_ACTION,
    SERVICE_SET_KNOWN_POSITION,
)

_LOGGER = logging.getLogger(__name__)

# Legacy YAML schema (kept only to import old configs into the UI)
PLATFORM_SCHEMA = COVER_PLATFORM_SCHEMA.extend(
    {vol.Required("devices"): vol.Schema({str: dict})}
)


async def async_setup_platform(
    hass: HomeAssistant, config, async_add_entities, discovery_info=None
) -> None:
    for key, dev in config["devices"].items():
        data: dict[str, Any] = {
            "unique_id": key,
            "name": dev.get("name", key),
            CONF_TRAVELLING_TIME_UP: dev.get(CONF_TRAVELLING_TIME_UP, DEFAULT_TRAVEL_TIME),
            CONF_TRAVELLING_TIME_DOWN: dev.get(CONF_TRAVELLING_TIME_DOWN, DEFAULT_TRAVEL_TIME),
            CONF_SEND_STOP_AT_ENDS: dev.get(CONF_SEND_STOP_AT_ENDS, False),
            CONF_ALWAYS_CONFIDENT: dev.get(CONF_ALWAYS_CONFIDENT, False),
            CONF_DEVICE_CLASS: dev.get(CONF_DEVICE_CLASS, DEFAULT_DEVICE_CLASS),
        }
        for k in (CONF_OPEN_SCRIPT, CONF_CLOSE_SCRIPT, CONF_STOP_SCRIPT,
                  CONF_COVER_ENTITY, CONF_AVAILABILITY_TEMPLATE):
            if dev.get(k):
                v = dev[k]
                data[k] = getattr(v, "template", v)
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data=data
            )
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([TimeBasedCover(entry)])

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_KNOWN_POSITION,
        {
            vol.Required(ATTR_POSITION): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
            vol.Optional(ATTR_CONFIDENT, default=False): cv.boolean,
            vol.Optional(ATTR_POSITION_TYPE, default="target"): vol.In(["target", "current"]),
        },
        "async_set_known_position",
    )
    platform.async_register_entity_service(
        SERVICE_SET_KNOWN_ACTION,
        {vol.Required(ATTR_ACTION): vol.In(["open", "close", "stop"])},
        "async_set_known_action",
    )


class TravelCalculator:
    """Position 0 = closed, 100 = open."""

    def __init__(self, time_up: float, time_down: float) -> None:
        self.time_up = float(time_up)
        self.time_down = float(time_down)
        self._pos = 0.0
        self._start_pos = 0.0
        self._target: float | None = None
        self._t0 = 0.0
        self._dir = 0

    def set_position(self, pos: float) -> None:
        self._pos = max(0.0, min(100.0, float(pos)))
        self._target = None
        self._dir = 0

    @property
    def traveling(self) -> bool:
        return self._target is not None

    @property
    def direction(self) -> int:
        return self._dir

    @property
    def target(self) -> float | None:
        return self._target

    def current(self) -> float:
        if self._target is None:
            return self._pos
        elapsed = time.monotonic() - self._t0
        rate = 100.0 / (self.time_up if self._dir > 0 else self.time_down)
        pos = self._start_pos + self._dir * rate * elapsed
        if self._dir > 0:
            return min(pos, self._target)
        return max(pos, self._target)

    def start(self, target: float) -> None:
        self._pos = self.current()
        self._start_pos = self._pos
        self._target = float(target)
        self._dir = 1 if target > self._pos else -1
        self._t0 = time.monotonic()

    def stop(self) -> None:
        self._pos = self.current()
        self._target = None
        self._dir = 0

    def remaining(self) -> float:
        if self._target is None:
            return 0.0
        rate = 100.0 / (self.time_up if self._dir > 0 else self.time_down)
        return abs(self._target - self.current()) / rate


class TimeBasedCover(CoverEntity, RestoreEntity):
    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, entry: ConfigEntry) -> None:
        c = entry.data
        self._attr_name = c["name"]
        self._attr_unique_id = entry.unique_id or entry.entry_id
        self._attr_device_class = c.get(
            CONF_DEVICE_CLASS, DEFAULT_DEVICE_CLASS)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._attr_unique_id)}, name=c["name"]
        )
        self._open = c.get(CONF_OPEN_SCRIPT)
        self._close = c.get(CONF_CLOSE_SCRIPT)
        self._stop = c.get(CONF_STOP_SCRIPT)
        self._cover = c.get(CONF_COVER_ENTITY)
        self._send_stop_at_ends = c.get(CONF_SEND_STOP_AT_ENDS, False)
        self._always_confident = c.get(CONF_ALWAYS_CONFIDENT, False)
        self._avail_tpl = c.get(CONF_AVAILABILITY_TEMPLATE)
        self._attr_available = True
        self._confident = False
        self._calc = TravelCalculator(
            c.get(CONF_TRAVELLING_TIME_UP, DEFAULT_TRAVEL_TIME),
            c.get(CONF_TRAVELLING_TIME_DOWN, DEFAULT_TRAVEL_TIME),
        )
        self._unsub_tick: CALLBACK_TYPE | None = None
        self._unsub_end: CALLBACK_TYPE | None = None

    # ---------- lifecycle ----------
    async def async_added_to_hass(self) -> None:
        if (old := await self.async_get_last_state()) is not None:
            pos = old.attributes.get("current_position")
            if pos is not None:
                self._calc.set_position(float(pos))

        if self._avail_tpl:
            tpl = Template(self._avail_tpl, self.hass)

            @callback
            def _tpl_cb(event, updates) -> None:
                res = updates.pop().result
                self._attr_available = (
                    False if isinstance(
                        res, TemplateError) else result_as_boolean(res)
                )
                self.async_write_ha_state()

            tracker = async_track_template_result(
                self.hass, [TrackTemplate(tpl, None)], _tpl_cb
            )
            self.async_on_remove(tracker.async_remove)
            tracker.async_refresh()

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_timers()

    def _cancel_timers(self) -> None:
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None
        if self._unsub_end:
            self._unsub_end()
            self._unsub_end = None

    # ---------- state ----------
    @property
    def assumed_state(self) -> bool:
        return not (self._always_confident or self._confident)

    @property
    def current_cover_position(self) -> int:
        return round(self._calc.current())

    @property
    def is_opening(self) -> bool:
        return self._calc.traveling and self._calc.direction > 0

    @property
    def is_closing(self) -> bool:
        return self._calc.traveling and self._calc.direction < 0

    @property
    def is_closed(self) -> bool:
        return self.current_cover_position == 0

    # ---------- commands to the real cover ----------
    async def _send(self, action: str) -> None:
        if self._cover:
            await self.hass.services.async_call(
                "cover", f"{action}_cover", {"entity_id": self._cover}, blocking=False
            )
            return
        script = {"open": self._open, "close": self._close,
                  "stop": self._stop}[action]
        if script:
            await self.hass.services.async_call(
                "script", "turn_on", {"entity_id": script}, blocking=False
            )

    # ---------- movement ----------
    async def _travel_to(self, target: int, send: bool = True) -> None:
        cur = self._calc.current()
        if self._calc.traveling:
            self._calc.stop()
            self._cancel_timers()
            if send:
                await self._send("stop")
            cur = self._calc.current()
        if round(cur) == target:
            self.async_write_ha_state()
            return
        if send:
            await self._send("open" if target > cur else "close")
        self._calc.start(target)
        self._unsub_tick = async_track_time_interval(
            self.hass, self._tick, timedelta(seconds=1)
        )

        @callback
        def _end(_now: datetime) -> None:
            self._arrived(send)

        self._unsub_end = async_call_later(
            self.hass, self._calc.remaining() + 0.05, _end
        )
        self.async_write_ha_state()

    @callback
    def _arrived(self, send: bool) -> None:
        self.hass.async_create_task(self._async_arrived(send))

    @callback
    def _tick(self, now: datetime) -> None:
        self.async_write_ha_state()

    def _arrived(self, send: bool) -> None:
        self.hass.async_create_task(self._async_arrived(send))

    async def _async_arrived(self, send: bool) -> None:
        target = self._calc.target
        self._cancel_timers()
        if target is None:
            return
        self._calc.set_position(target)
        at_end = target in (0, 100)
        if send and (self._send_stop_at_ends or not at_end):
            await self._send("stop")
        self.async_write_ha_state()

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._travel_to(100)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._travel_to(0)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        await self._travel_to(int(kwargs[ATTR_POSITION]))

    async def async_stop_cover(self, **kwargs: Any) -> None:
        self._calc.stop()
        self._cancel_timers()
        await self._send("stop")
        self.async_write_ha_state()

    # ---------- custom services ----------
    async def async_set_known_position(
        self, position: int, confident: bool = False, position_type: str = "target"
    ) -> None:
        self._confident = confident
        if position_type == "current":
            if self._calc.traveling:
                tgt = self._calc.target
                self._calc.set_position(position)
                self._cancel_timers()
                if tgt is not None and round(tgt) != position:
                    await self._travel_to(int(tgt), send=False)
                    return
            else:
                self._calc.set_position(position)
            self.async_write_ha_state()
        else:
            await self._travel_to(position, send=False)

    async def async_set_known_action(self, action: str) -> None:
        if action == "stop":
            self._calc.stop()
            self._cancel_timers()
            self.async_write_ha_state()
        elif action == "open":
            await self._travel_to(100, send=False)
        elif action == "close":
            await self._travel_to(0, send=False)
