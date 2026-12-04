"""`FaultInjector` — the request's "controlled fault-injection harness using
supported demo feature flags ... safe local environment changes." Edits exactly
one flag's active variant in the real `demo.flagd.json` file flagd already
mounts and watches (confirmed in `src/flagd/compose.yaml`: `--uri
file:./etc/flagd/demo.flagd.json`, hot-reloaded on write — no container restart,
no upstream source/image change). Confirms the change actually took effect by
reading flagd's own OFREP HTTP evaluation API
(`POST /ofrep/v1/evaluate/flags/{key}`) before returning — never assumes a file
write alone means the fault is live.

Every flag used by these scenarios (see `definitions.py`) is a plain
`defaultVariant` toggle, except `productCatalogFailure`, whose real JSON shape
(confirmed from the pinned upstream checkout) encodes its fault behind a
`targeting` rule — `{"if": [<condition>, <then>, <else>]}` — rather than
`defaultVariant`; activating/restoring that one flag patches the rule's `<then>`
branch instead.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from agentforge.core.errors import FaultInjectionError
from agentforge.core.models import GoldenScenario
from agentforge.scenarios.models import FaultInjectionRecord

_TARGETING_FLAG = "productCatalogFailure"
# The real targeting rule's condition (confirmed live against the real OTel
# Demo) is
# {"==": [{"var": "product_id"}, "OLJCESPC7Z"]} — it only ever takes the `if[1]`
# branch we write/confirm when the evaluation context actually supplies a
# matching product_id; an empty context always falls through to the (hardcoded
# "off") else-branch regardless of what if[1] holds. A real bug this fixes:
# confirming with an empty context meant this one flag's activation could never
# be confirmed, no matter what was written.
_TARGETING_CONTEXT: dict[str, Any] = {"product_id": "OLJCESPC7Z"}


class FaultInjector:
    def __init__(self, *, flagd_config_path: Path, ofrep_client: httpx.AsyncClient) -> None:
        self._config_path = flagd_config_path
        self._ofrep = ofrep_client

    def _load(self) -> dict[str, Any]:
        return dict(json.loads(self._config_path.read_text(encoding="utf-8")))

    def _save(self, config: dict[str, Any]) -> None:
        self._config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")

    async def _evaluate(self, flag_key: str) -> str | None:
        context = _TARGETING_CONTEXT if flag_key == _TARGETING_FLAG else {}
        response = await self._ofrep.post(
            f"/ofrep/v1/evaluate/flags/{flag_key}", json={"context": context}
        )
        response.raise_for_status()
        variant = response.json().get("variant")
        return str(variant) if variant is not None else None

    async def _wait_for_variant(
        self, flag_key: str, expected_variant: str, *, timeout_seconds: float = 3.0
    ) -> bool:
        """Polls OFREP until it reports `expected_variant`, or `timeout_seconds`
        elapses. A real race confirmed live against the real OTel Demo: flagd's
        own file-watcher
        hot-reload is fast (observed well under 0.5s) but not instantaneous — a
        single evaluate call made immediately after the file write can still read
        the *previous* variant, producing a false-negative confirmation. Comparing
        against OFREP's own `variant` string (rather than the old, flag-type-
        dependent `value in (False, 0, "off", ...)` heuristic) also fixes targeting-
        rule flags, where `value`'s type isn't guessable from the variant name alone.
        """
        deadline = asyncio.get_event_loop().time() + timeout_seconds
        while True:
            if await self._evaluate(flag_key) == expected_variant:
                return True
            if asyncio.get_event_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.1)

    def _current_variant(self, config: dict[str, Any], flag_key: str) -> str:
        flag = config["flags"][flag_key]
        if flag_key == _TARGETING_FLAG and "targeting" in flag:
            return str(flag["targeting"]["if"][1])
        return str(flag["defaultVariant"])

    def _set_variant(self, config: dict[str, Any], flag_key: str, variant: str) -> None:
        flag = config["flags"][flag_key]
        if flag_key == _TARGETING_FLAG and "targeting" in flag:
            flag["targeting"]["if"][1] = variant
        else:
            flag["defaultVariant"] = variant

    async def activate(
        self, scenario: GoldenScenario, variant: str | None = None
    ) -> FaultInjectionRecord:
        # Defaults to scenario.flag_variant rather than a hardcoded "on": a real
        # bug found live was that a hardcoded "on" is invalid for imageSlowLoad,
        # whose variants are duration-valued ("10sec"/"5sec"/"off") with no "on"
        # variant at all.
        variant = variant if variant is not None else scenario.flag_variant
        config = self._load()
        original_variant = self._current_variant(config, scenario.injected_fault)
        self._set_variant(config, scenario.injected_fault, variant)
        self._save(config)
        if not await self._wait_for_variant(scenario.injected_fault, variant):
            # A real gap this closes: activate() is the only place that knows
            # original_variant before the write — the caller's own finally-guarded
            # restore() never runs if activate() itself raises (confirmed live: a
            # failed confirmation here was otherwise leaving the fault stuck
            # written, never rolled back). So on failure, undo the write here,
            # synchronously, before raising — activate() either fully succeeds or
            # leaves no lasting change, never something in between.
            config = self._load()
            self._set_variant(config, scenario.injected_fault, original_variant)
            self._save(config)
            raise FaultInjectionError(
                f"flagd never reported {scenario.injected_fault!r} as {variant!r} "
                "within the confirmation timeout — the fault cannot be assumed active "
                "(the file write was rolled back)"
            )
        return FaultInjectionRecord(
            scenario_id=scenario.scenario_id,
            flag_variant_activated=variant,
            original_variant=original_variant,
            activated_at=datetime.now(UTC),
        )

    async def restore(
        self, scenario: GoldenScenario, record: FaultInjectionRecord | None = None
    ) -> FaultInjectionRecord:
        """`record` is omitted for the manual CLI escape hatch (`scenarios restore`,
        used after a crashed run skipped its own `finally`-guaranteed restore) — a
        fresh placeholder record is used in that case, falling back to `"off"` as
        `original_variant` since every flag in the pinned upstream checkout's
        `demo.flagd.json` ships with `defaultVariant: "off"` (confirmed, not
        guessed — see `docs/OTEL_DEMO.md`).
        """
        if record is None:
            record = FaultInjectionRecord(
                scenario_id=scenario.scenario_id,
                flag_variant_activated="unknown",
                original_variant="off",
                activated_at=datetime.now(UTC),
            )
        config = self._load()
        self._set_variant(config, scenario.injected_fault, record.original_variant)
        self._save(config)
        restored = await self._wait_for_variant(scenario.injected_fault, record.original_variant)
        return record.model_copy(
            update={
                "restored_at": datetime.now(UTC),
                "restoration_status": "restored" if restored else "failed",
            }
        )
