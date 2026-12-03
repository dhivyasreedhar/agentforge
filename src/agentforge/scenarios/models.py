"""Experiment metadata for one fault-injection run: baseline telemetry, the fault
activation itself, observed telemetry after injection, and restoration status —
the literal fields the request asks to be recorded. `GoldenScenario` (the static
ground-truth definition) lives in `core.models`; `FaultInjectionRecord` (one run's
actual recorded experiment) is specific to this package.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RestorationStatus = Literal["restored", "not_restored", "failed"]


class FaultInjectionRecord(BaseModel):
    scenario_id: str
    flag_variant_activated: str
    original_variant: str
    """The flag's variant/targeting-result *before* activation, captured at
    activation time — not re-read from the file afterward, since `activate` has
    by then already overwritten it. This is what `restore` reverts to.
    """
    activated_at: datetime
    restored_at: datetime | None = None
    restoration_status: RestorationStatus = "not_restored"
    baseline_telemetry: dict[str, Any] = Field(default_factory=dict)
    observed_telemetry: dict[str, Any] = Field(default_factory=dict)
