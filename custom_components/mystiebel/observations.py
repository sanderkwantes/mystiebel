"""Bounded, per-entry statistics from incoming WebSocket messages only."""

import math
from dataclasses import dataclass
from typing import Any

from .const import SYSTEM_INFO_REGISTERS

MAX_UNEXPECTED = 128


def _classify(value: Any) -> tuple[str, float | None]:
    """Normalize numeric display strings without keeping free text."""
    if isinstance(value, bool):
        return "boolean", None
    if isinstance(value, (str, int, float)):
        try:
            number = float(value)
        except (ValueError, OverflowError):
            return "text", None
        if math.isfinite(number):
            return ("integer" if number.is_integer() else "decimal"), number
    return "other", None


@dataclass
class _Observation:
    kind: str = ""
    changes: int = 0
    previous: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    include_range: bool = True

    def observe(self, value: Any) -> None:
        kind, number = _classify(value)
        # Process-local fingerprints are never exported.
        fingerprint = hash(
            ("number", number) if number is not None else (kind, str(value))
        )
        if self.previous is not None and fingerprint != self.previous:
            self.changes += 1
        self.previous = fingerprint
        if not self.kind:
            self.kind = kind
        elif self.kind != kind:
            self.kind = (
                "decimal" if {kind, self.kind} == {"integer", "decimal"} else "mixed"
            )
        # Suppress the entire range for text, timestamps and large identifiers.
        if number is None or not -100 <= number <= 1000 or round(number, 2) != number:
            self.include_range = False
        elif self.include_range:
            self.minimum = number if self.minimum is None else min(self.minimum, number)
            self.maximum = number if self.maximum is None else max(self.maximum, number)

    def report(self) -> dict[str, Any]:
        result = {"data_type": self.kind, "changes_observed": self.changes}
        if self.include_range:
            result.update(minimum_observed=self.minimum, maximum_observed=self.maximum)
        return result


class RegisterObservations:
    """Track coverage since setup without retaining a history of readings."""

    def __init__(self, fields: list[int]) -> None:
        self.requested = set(fields)
        self.received: set[int] = set()
        self.unknown: dict[int, _Observation] = {}
        self.truncated = False
        self.snapshots = 0

    def observe(self, updates: list[dict], *, snapshot: bool = False) -> None:
        if not isinstance(updates, list):
            return
        if snapshot:
            self.snapshots += 1
        for field in updates:
            if not isinstance(field, dict):
                continue
            index = field.get("registerIndex")
            value = field.get("displayValue")
            if type(index) is not int or not 0 <= index <= 0xFFFFFFFF or value is None:
                continue
            if index in self.requested:
                self.received.add(index)
                continue
            if index not in self.unknown and len(self.unknown) >= MAX_UNEXPECTED:
                self.truncated = True
                continue
            if index not in self.unknown:
                self.unknown[index] = _Observation()
            # System registers can contain serial numbers and product IDs.
            if index < min(SYSTEM_INFO_REGISTERS):
                self.unknown[index].observe(value)

    def report(self) -> dict[str, Any]:
        return {
            "snapshots_received": self.snapshots,
            "requested": sorted(self.requested),
            "received": sorted(self.received | self.unknown.keys()),
            "missing": sorted(self.requested - self.received),
            "unknown": {
                str(index): stats.report() if stats.kind else {"redacted": True}
                for index, stats in sorted(self.unknown.items())
            },
            "unknown_truncated": self.truncated,
        }
