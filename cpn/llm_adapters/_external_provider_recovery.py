"""Closed recovery policies for the external-provider adapter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import math
import random
import re
from typing import Mapping


RECOVERY_STRATEGY = "bounded_same_route_health_probe/v1"
RETRY_AFTER_RECOVERY_STRATEGY = "bounded_same_route_health_probe/v2"
BACKOFF_RECOVERY_STRATEGY = "bounded_same_route_health_probe/v3"
NO_AUTOMATIC_RETRY_STRATEGY = "no_automatic_retry/v1"
_RECOVERY_FIELDS = {
    "strategy", "max_probe_attempts", "probe_timeout_budget_seconds",
    "max_probe_success_formal_failure_cycles",
}
_BACKOFF_FIELDS = _RECOVERY_FIELDS | {"backoff_initial_seconds", "backoff_max_seconds"}


class ExternalProviderRecoveryConfigError(ValueError):
    """The external-provider recovery policy is not the current shape."""


def _positive(
        value: object, *, label: str, maximum: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ExternalProviderRecoveryConfigError(
            f"external provider recovery {label} must be a positive integer")
    if maximum is not None and value > maximum:
        raise ExternalProviderRecoveryConfigError(
            f"external provider recovery {label} must be at most {maximum}")
    return value


def _positive_finite_number(value: object, *, label: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ExternalProviderRecoveryConfigError(
            f"external provider recovery {label} must be a positive finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ExternalProviderRecoveryConfigError(
            f"external provider recovery {label} must be a positive finite number")
    return value


@dataclass(frozen=True, slots=True)
class ExternalProviderRecoveryPolicy:
    strategy: str
    max_probe_attempts: int
    probe_timeout_budget_seconds: int
    max_probe_success_formal_failure_cycles: int
    backoff_initial_seconds: int | float | None = None
    backoff_max_seconds: int | float | None = None

    def as_document(self) -> dict[str, object]:
        if self.strategy == NO_AUTOMATIC_RETRY_STRATEGY:
            return {"strategy": self.strategy}
        document: dict[str, object] = {
            "strategy": self.strategy,
            "max_probe_attempts": self.max_probe_attempts,
            "probe_timeout_budget_seconds": self.probe_timeout_budget_seconds,
            "max_probe_success_formal_failure_cycles": (
                self.max_probe_success_formal_failure_cycles),
        }
        if self.strategy == BACKOFF_RECOVERY_STRATEGY:
            document.update(backoff_initial_seconds=self.backoff_initial_seconds,
                            backoff_max_seconds=self.backoff_max_seconds)
        return document


def recovery_policy_from_document(
        value: object,
) -> ExternalProviderRecoveryPolicy:
    if (isinstance(value, Mapping)
            and value.get("strategy") == NO_AUTOMATIC_RETRY_STRATEGY):
        if set(value) != {"strategy"}:
            raise ExternalProviderRecoveryConfigError(
                "no-automatic-retry recovery accepts only strategy")
        return ExternalProviderRecoveryPolicy(
            strategy=NO_AUTOMATIC_RETRY_STRATEGY,
            max_probe_attempts=0,
            probe_timeout_budget_seconds=0,
            max_probe_success_formal_failure_cycles=0,
        )
    if not isinstance(value, Mapping):
        raise ExternalProviderRecoveryConfigError(
            "external provider recovery fields are not current")
    strategy = value.get("strategy")
    expected_fields = (_BACKOFF_FIELDS if strategy == BACKOFF_RECOVERY_STRATEGY
                       else _RECOVERY_FIELDS)
    if set(value) != expected_fields:
        raise ExternalProviderRecoveryConfigError(
            "external provider recovery fields are not current")
    if strategy not in (RECOVERY_STRATEGY, RETRY_AFTER_RECOVERY_STRATEGY,
                         BACKOFF_RECOVERY_STRATEGY):
        raise ExternalProviderRecoveryConfigError(
            "external provider recovery strategy is not supported")
    initial = maximum = None
    if strategy == BACKOFF_RECOVERY_STRATEGY:
        initial = _positive_finite_number(value.get("backoff_initial_seconds"),
                                          label="backoff_initial_seconds")
        maximum = _positive_finite_number(value.get("backoff_max_seconds"),
                                          label="backoff_max_seconds")
        if maximum < initial:
            raise ExternalProviderRecoveryConfigError(
                "external provider recovery backoff_max_seconds is below its initial value")
    return ExternalProviderRecoveryPolicy(
        strategy=strategy,
        max_probe_attempts=_positive(
            value.get("max_probe_attempts"), label="max_probe_attempts",
            maximum=3),
        probe_timeout_budget_seconds=_positive(
            value.get("probe_timeout_budget_seconds"),
            label="probe_timeout_budget_seconds"),
        max_probe_success_formal_failure_cycles=_positive(
            value.get("max_probe_success_formal_failure_cycles"),
            label="max_probe_success_formal_failure_cycles", maximum=3),
        backoff_initial_seconds=initial, backoff_max_seconds=maximum,
    )


def backoff_delay_seconds(policy: ExternalProviderRecoveryPolicy, ordinal: int, *, sample=None) -> float:
    """Choose equal jitter for one already-permitted next health probe only."""
    if (policy.strategy != BACKOFF_RECOVERY_STRATEGY
            or type(ordinal) is not int or not 0 <= ordinal < policy.max_probe_attempts
            or policy.backoff_initial_seconds is None or policy.backoff_max_seconds is None):
        raise ValueError("backoff delay requires an explicitly selected next probe")
    cap = min(policy.backoff_max_seconds, policy.backoff_initial_seconds * 2 ** ordinal)
    low = cap / 2
    choose = random.uniform if sample is None else sample
    delay = choose(low, cap)
    if not math.isfinite(delay) or not low <= delay <= cap:
        raise ValueError("backoff draw is outside the selected range")
    return delay

_SHORT_WEEKDAY = "Mon|Tue|Wed|Thu|Fri|Sat|Sun"
_LONG_WEEKDAY = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
_MONTH = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_CLOCK = r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
_IMF = re.compile(rf"({_SHORT_WEEKDAY}), [0-9]{{2}} (?:{_MONTH}) [0-9]{{4}} {_CLOCK} GMT", re.ASCII)
_RFC850 = re.compile(rf"({_LONG_WEEKDAY}), [0-9]{{2}}-(?:{_MONTH})-([0-9]{{2}}) {_CLOCK} GMT", re.ASCII)
_ASCTIME = re.compile(rf"({_SHORT_WEEKDAY}) (?:{_MONTH}) (?:[0-9]{{2}}| [0-9]) {_CLOCK} [0-9]{{4}}", re.ASCII)
_DELTA = re.compile(r"[0-9]+", re.ASCII)
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True, slots=True)
class RetryAfterObservation:
    """A single complete HTTP response's local timing fact; never a grant."""

    status: str
    not_before_monotonic: float | None = None
    delay_seconds: int | float | None = None

    @property
    def has_floor(self) -> bool:
        return self.status in {"valid_delta", "valid_http_date", "valid_delta_beyond_clock"}

    def as_diagnostic(self) -> dict[str, object]:
        result: dict[str, object] = {"status": self.status}
        if self.delay_seconds is not None:
            result["delay_seconds"] = self.delay_seconds
        return result


def _http_date(value: str, *, now_utc: datetime) -> datetime | None:
    """Recognize the three RFC HTTP-date forms before using the stdlib parser."""
    match = _IMF.fullmatch(value) or _RFC850.fullmatch(value) or _ASCTIME.fullmatch(value)
    if match is None:
        return None
    weekday = match.group(1)[:3]
    obsolete = _RFC850.fullmatch(value)
    if obsolete is not None:
        # Choose the latest occurrence not more than 50 years in the future.
        # Apply the exact date/time comparison, not Python's fixed 1969 pivot.
        yy = obsolete.group(2)
        year = ((now_utc.year + 50) // 100) * 100 + int(yy)
        if year > now_utc.year + 50:
            year -= 100
        start, end = obsolete.span(2)
        value = value[:start] + f"{year:04d}" + value[end:]
    # datetime cannot store leap second 60; parse the immediately preceding
    # second, then advance once. Validate the named civil day before advancing.
    leap = re.search(r":[0-9]{2}:60(?: GMT| [0-9]{4})$", value) is not None
    if leap:
        value = re.sub(r"(?<=:)[6]0(?= GMT$| [0-9]{4}$)", "59", value)
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)  # asctime is explicitly GMT
        parsed = parsed.astimezone(timezone.utc)
        if obsolete is not None:
            try:
                threshold = now_utc.replace(year=now_utc.year + 50)
            except ValueError:
                threshold = now_utc.replace(year=now_utc.year + 50, day=28)
            if parsed > threshold:
                parsed = parsed.replace(year=parsed.year - 100)
        if _WEEKDAYS[parsed.weekday()] != weekday:
            return None
        return parsed + (timedelta(seconds=1) if leap else timedelta())
    except (TypeError, ValueError, OverflowError):
        return None


def retry_after_observation(values, *, received_monotonic: float,
                            received_utc: datetime) -> RetryAfterObservation:
    """Normalize only a single field-value; do not retain its raw form."""
    if not values:
        return RetryAfterObservation("missing")
    if len(values) != 1:
        return RetryAfterObservation("ambiguous")
    raw = values[0]
    if not isinstance(raw, str):
        return RetryAfterObservation("invalid")
    value = raw.strip(" \t")
    if _DELTA.fullmatch(value) is not None:
        digits = value.lstrip("0") or "0"
        if len(digits) > 309:
            return RetryAfterObservation("valid_delta_beyond_clock")
        seconds = int(digits)
        try:
            not_before = received_monotonic + float(seconds)
            if not math.isfinite(not_before):
                return RetryAfterObservation("valid_delta_beyond_clock")
        except OverflowError:
            return RetryAfterObservation("valid_delta_beyond_clock")
        return RetryAfterObservation("valid_delta", not_before, seconds)
    parsed = _http_date(value, now_utc=received_utc)
    if parsed is None:
        return RetryAfterObservation("invalid")
    seconds = max(0.0, (parsed - received_utc).total_seconds())
    return RetryAfterObservation(
        "valid_http_date", received_monotonic + seconds, seconds)



__all__ = [
    "ExternalProviderRecoveryConfigError",
    "ExternalProviderRecoveryPolicy",
    "RECOVERY_STRATEGY",
    "RETRY_AFTER_RECOVERY_STRATEGY",
    "BACKOFF_RECOVERY_STRATEGY",
    "backoff_delay_seconds",
    "RetryAfterObservation",
    "retry_after_observation",
    "NO_AUTOMATIC_RETRY_STRATEGY",
    "recovery_policy_from_document",
]
