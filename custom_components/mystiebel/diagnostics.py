"""Allowlisted MyStiebel diagnostics for a single config entry."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_loaded_integration

from .const import DOMAIN
from .parameters import is_ventilation_profile

_CONTROL_DOMAINS = {"switch", "number", "select", "time", "datetime", "button"}
_HOT_WATER_FIELDS = ("2391", "2394", "2486", "2487", "2488", "2751", "2758")


def _numeric_text(value: Any) -> str:
    """Strip insignificant fractional zeros for validation without rounding."""
    text = str(value)
    if re.fullmatch(r"-?[0-9]+\.[0-9]+", text):
        return text.rstrip("0").rstrip(".")
    return text


def _hot_water_plus_values(values: dict[str, Any]) -> dict[str, Any]:
    """Keep numeric WWK readings separate from the public issue report."""
    return {
        key: values[key]
        for key in _HOT_WATER_FIELDS
        if key in values
        and re.fullmatch(r"-?[0-9]{1,10}(?:\.[0-9]{1,3})?", _numeric_text(values[key]))
    }


def _firmware(data: dict, registers: tuple[int, ...]) -> str | None:
    """Format only complete version fields, never product or gateway IDs."""
    parts = [_numeric_text(data.get(index)) for index in registers]
    if not all(re.fullmatch(r"[0-9]{1,4}", part) for part in parts):
        return None
    major, minor, patch, build = map(int, parts)
    return f"{major}.{minor}.{patch:02d}.{build:04d}"


def _profile(model: str) -> dict[str, str]:
    """Never copy arbitrary cloud names or user-supplied titles into a report."""
    if is_ventilation_profile(model):
        return {"family": "LWZx80", "status": "supported_read_only"}
    if model.upper().startswith("WWK"):
        return {"family": "WWK", "status": "supported"}
    return {"family": "unknown", "status": "fallback", "parameter_set": "WWK"}


def _entities(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    total = Counter(entity.domain for entity in entries if entity.platform == DOMAIN)
    enabled = Counter(
        entity.domain
        for entity in entries
        if entity.platform == DOMAIN and not entity.disabled
    )
    return {
        "registered_by_domain": dict(total),
        "enabled_by_domain": dict(enabled),
        "enabled_control_entities": sum(enabled[key] for key in _CONTROL_DOMAINS),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
) -> dict[str, Any]:
    """Build the report from memory without a cloud request or device write."""
    integration = async_get_loaded_integration(hass, DOMAIN)
    report: dict[str, Any] = {"integration_version": str(integration.version)}
    result = {"issue_report": report}
    coordinator = hass.data.get(DOMAIN, {}).get(config_entry.entry_id)
    client = getattr(coordinator, "websocket_client", None)
    if client is None:
        report["status"] = "not_loaded"
        return result

    data = coordinator.data
    profile = _profile(coordinator.model or "")
    control = getattr(coordinator, "ventilation", None)
    if profile["family"] == "LWZx80" and control is not None:
        profile["status"] = "control_blocked" if control.blocked else "beta_control_enabled"
    registers = client.observations.report()
    registers["counts"] = {
        key: len(registers[key])
        for key in ("requested", "received", "missing", "unknown")
    }
    parameters = coordinator.parameters
    registers["writable_in_parameter_set"] = sorted(
        index
        for index, param in parameters.items()
        if "read_write" in param.get("access", ())
    )
    report.update(
        profile=profile,
        firmware={
            "controller": _firmware(data, (65535, 65536, 65537, 65560)),
            "wifi_adapter": _firmware(data, (65523, 65524, 65559, 65525)),
        },
        websocket_connected=coordinator.ws is not None and not coordinator.ws.closed,
        entities=_entities(hass, config_entry),
        registers=registers,
    )
    if profile["family"] == "WWK":
        result["hot_water_plus"] = _hot_water_plus_values(
            {key: data[int(key)] for key in _HOT_WATER_FIELDS if int(key) in data}
        )
    return result
