"""Single removable PoC room status entity."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DOMAIN, Runtime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    async_add_entities([IntercomM3PocSensor(runtime)])
    manager = runtime.manager
    known = set()
    @callback
    def reconcile_rooms():
        added = []
        for room in manager.configuration["rooms"]:
            if room["room_id"] not in known:
                known.add(room["room_id"])
                added.append(IntercomRoomStatusSensor(manager, room["room_id"], room["name"]))
        if added:
            async_add_entities(added)
    manager.listeners.add(reconcile_rooms)
    entry.async_on_unload(lambda: manager.listeners.discard(reconcile_rooms))
    reconcile_rooms()


class IntercomM3PocSensor(SensorEntity):
    """Status only; backend selection is configuration, not hardware proof."""

    _attr_has_entity_name = False
    # Preserve the M3 entity id used by the explicit permission boundary.
    _attr_name = "Intercom M3 PoC Simulated Room"
    _attr_unique_id = f"{DOMAIN}_simulated_room"
    _attr_icon = "mdi:phone-in-talk"

    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._runtime.add_status_listener(self._status_changed))

    @callback
    def _status_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        status = self._runtime.room_status()
        if status["busy"]:
            return "muted" if status["muted"] else "busy"
        available = status.get("available")
        return "available" if available is True else "unavailable" if available is False else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "room_name": self._runtime.room_name,
            "backend": self._runtime.backend,
            **self._runtime.room_status(),
        }


class IntercomRoomStatusSensor(SensorEntity):
    """Recorder-compatible status for the actual managed room, without browser polling."""
    _attr_has_entity_name = False
    _attr_icon = "mdi:speaker"
    _attr_should_poll = False

    def __init__(self, manager, room_id, name):
        self.manager, self.room_id = manager, room_id
        self._attr_unique_id = f"intercom_room_status_{room_id}"
        self._attr_name = f"Intercom {name} status"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.manager.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.manager.listeners.discard(self.async_write_ha_state))

    @property
    def native_value(self):
        if self.room_id not in self.manager.runtimes:
            return "removed"
        tracker = getattr(self.manager, "tracking", None)
        value = tracker.rooms.get(self.room_id, {}) if tracker else {}
        return value.get("state", "unknown")

    @property
    def extra_state_attributes(self):
        tracker = getattr(self.manager, "tracking", None)
        if not tracker:
            return {"room_id": self.room_id, "tracking": "unavailable"}
        room = tracker.rooms.get(self.room_id, {})
        speaker = tracker.last_speaker.get(self.room_id, {})
        return {"room_id": self.room_id, "reachable": room.get("reachable"),
                "runtime_state": room.get("runtime_state"), "reason": room.get("code"),
                "last_transition_utc": room.get("last_transition_utc"),
                "speaker_boot_id": speaker.get("boot_id"), "speaker_uptime_ms": speaker.get("uptime_ms"),
                "speaker_last_observed_utc": speaker.get("ha_received_utc"),
                "acoustic_operation": "unverified"}
