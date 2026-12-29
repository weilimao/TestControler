"""Clock implementations satisfying `tco.core.protocols.Clock`."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from tco.core.errors import ValidationError

logger = logging.getLogger(__name__)

_DEFAULT_FIXED_TIME = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _normalize_utc(value: datetime | str) -> datetime:
    """Parse and normalize a datetime or ISO-8601 string to UTC."""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValidationError("Clock timestamp string must be non-empty")
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ValidationError(
                f"Invalid ISO-8601 timestamp: '{value}'",
                details={"value": value},
            ) from exc
    elif isinstance(value, datetime):
        parsed = value
    else:
        raise ValidationError(
            "Clock timestamp must be a datetime or ISO-8601 string",
            details={"type": type(value).__name__},
        )
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SystemClock:
    """Wall-clock UTC time provider backed by `datetime.now`."""

    def __init__(self, tz: timezone = timezone.utc) -> None:
        if not isinstance(tz, timezone):
            raise ValidationError("tz must be a datetime.timezone instance")
        self._tz = tz

    def _now(self) -> datetime:
        return datetime.now(self._tz)

    def now_iso(self) -> str:
        """Return current timestamp formatted as ISO-8601 string."""
        current = self._now()
        if self._tz == timezone.utc:
            return current.strftime("%Y-%m-%dT%H:%M:%SZ")
        return current.isoformat(timespec="seconds")

    def today(self) -> str:
        """Return current date formatted as `YYYY-MM-DD`."""
        return self._now().strftime("%Y-%m-%d")

    def timestamp_label(self) -> str:
        """Return display timestamp formatted as `YYYY-MM-DD HH:MM`."""
        return self._now().strftime("%Y-%m-%d %H:%M")


class FixedClock:
    """Deterministic controllable UTC clock for tests and repeatable runs."""

    def __init__(self, fixed_time: datetime | str = _DEFAULT_FIXED_TIME) -> None:
        self._current = _normalize_utc(fixed_time)
        logger.debug("Initialized FixedClock at %s", self.now_iso())

    def set_time(self, value: datetime | str) -> str:
        """Set clock to a new UTC timestamp and return its ISO-8601 form."""
        self._current = _normalize_utc(value)
        return self.now_iso()

    def advance(self, delta: timedelta | int | float) -> str:
        """Advance the clock by a `timedelta` or numeric seconds value."""
        if isinstance(delta, timedelta):
            step = delta
        elif isinstance(delta, (int, float)) and not isinstance(delta, bool):
            step = timedelta(seconds=delta)
        else:
            raise ValidationError(
                "advance delta must be a timedelta or number of seconds",
                details={"type": type(delta).__name__},
            )
        self._current = self._current + step
        return self.now_iso()

    def now_iso(self) -> str:
        """Return fixed UTC timestamp formatted as ISO-8601 string."""
        return self._current.strftime("%Y-%m-%dT%H:%M:%SZ")

    def today(self) -> str:
        """Return fixed UTC date formatted as `YYYY-MM-DD`."""
        return self._current.strftime("%Y-%m-%d")

    def timestamp_label(self) -> str:
        """Return fixed display timestamp formatted as `YYYY-MM-DD HH:MM`."""
        return self._current.strftime("%Y-%m-%d %H:%M")


__all__ = ["SystemClock", "FixedClock"]
