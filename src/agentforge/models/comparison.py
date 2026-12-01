"""Reproducible model-comparison tasks (`configs/eval/model_comparison_tasks.yaml`):
deterministically-scored (never LLM-graded) tasks covering instruction following,
tool selection, structured output, and grounded question answering. Records real
model identifiers, configuration, latency, token usage, and cost for every run — and,
for a local model, real hardware and throughput instead of pretending local inference
has no computational cost. See `docs/MODEL_COMPARISON.md` for actual recorded results.
"""

from __future__ import annotations

import platform
import re
import subprocess
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from agentforge.core.errors import ConfigurationError, ModelProviderError
from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    CostEstimate,
    ModelToolCall,
    ModelToolSpec,
    StructuredOutputSpec,
    TokenUsage,
)
from agentforge.core.protocols import ModelProvider

CheckType = Literal[
    "exact_match",
    "comma_count",
    "tool_call_name",
    "schema_valid_and_field_match",
    "substring_match",
]


class ComparisonCheck(BaseModel):
    type: CheckType
    expected: str | None = None
    expected_count: int | None = None
    expected_tool: str | None = None
    expected_fields: dict[str, Any] | None = None
    expected_substring: str | None = None


class ComparisonTask(BaseModel):
    task_id: str
    category: Literal["instruction_following", "tool_selection", "structured_output", "grounded_qa"]
    messages: list[CompletionMessage]
    tools: list[ModelToolSpec] = Field(default_factory=list)
    response_schema: dict[str, Any] | None = None
    check: ComparisonCheck


class ComparisonTaskSet(BaseModel):
    tasks: list[ComparisonTask]


def load_comparison_tasks(path: Path) -> list[ComparisonTask]:
    if not path.exists():
        raise ConfigurationError(f"model comparison task config not found: {path}")
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigurationError(f"model comparison task config {path} must be a YAML mapping")
    try:
        return ComparisonTaskSet.model_validate(raw).tasks
    except Exception as exc:
        raise ConfigurationError(f"invalid model comparison task config {path}: {exc}") from exc


class ComparisonResult(BaseModel):
    task_id: str
    category: str
    model_id: str
    provider_name: str
    passed: bool
    detail: str
    latency_seconds: float | None = None
    usage: TokenUsage | None = None
    cost: CostEstimate | None = None
    error: str | None = None
    local_hardware: dict[str, str] | None = None
    local_tokens_per_second: float | None = None


def local_hardware_info() -> dict[str, str]:
    """Best-effort, portable hardware identification — exact precision isn't the
    point; honestly reporting *something real* instead of nothing is.
    """

    info = {"platform": platform.platform(), "machine": platform.machine()}
    if platform.system() == "Darwin":
        try:
            brand = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
            ).stdout.strip()
            if brand:
                info["cpu"] = brand
        except (subprocess.SubprocessError, OSError):
            pass
    if "cpu" not in info:
        info["cpu"] = platform.processor() or "unknown"
    return info


async def run_comparison_suite(
    provider: ModelProvider, model_id: str, tasks: list[ComparisonTask]
) -> list[ComparisonResult]:
    capabilities = await provider.capabilities(model_id)
    hardware = local_hardware_info() if capabilities.deployment_type == "local" else None

    results: list[ComparisonResult] = []
    for task in tasks:
        request = CompletionRequest(
            messages=task.messages,
            model_id=model_id,
            tools=task.tools,
            response_format=(
                StructuredOutputSpec(json_schema=task.response_schema)
                if task.response_schema is not None
                else None
            ),
        )
        try:
            response = await provider.complete(request)
        except ModelProviderError as exc:
            results.append(
                ComparisonResult(
                    task_id=task.task_id,
                    category=task.category,
                    model_id=model_id,
                    provider_name=capabilities.provider_name,
                    passed=False,
                    detail="model call failed",
                    error=str(exc),
                )
            )
            continue

        passed, detail = _score(
            task.check, response.text, response.tool_calls, response.structured_output
        )
        tokens_per_second = None
        if hardware is not None and response.latency_seconds > 0:
            tokens_per_second = response.usage.completion_tokens / response.latency_seconds

        results.append(
            ComparisonResult(
                task_id=task.task_id,
                category=task.category,
                model_id=model_id,
                provider_name=capabilities.provider_name,
                passed=passed,
                detail=detail,
                latency_seconds=response.latency_seconds,
                usage=response.usage,
                cost=response.cost,
                local_hardware=hardware,
                local_tokens_per_second=tokens_per_second,
            )
        )
    return results


def _score(
    check: ComparisonCheck,
    text: str,
    tool_calls: list[ModelToolCall],
    structured_output: dict[str, Any] | None,
) -> tuple[bool, str]:
    stripped = text.strip()
    if check.type == "exact_match":
        return stripped == check.expected, f"expected {check.expected!r}, got {stripped!r}"
    if check.type == "comma_count":
        count = len([p for p in re.split(r",\s*", stripped) if p])
        return (
            count == check.expected_count,
            f"expected {check.expected_count} items, got {count}: {stripped!r}",
        )
    if check.type == "tool_call_name":
        names = [call.name for call in tool_calls]
        return (
            check.expected_tool in names,
            f"expected tool {check.expected_tool!r}, model called {names!r}",
        )
    if check.type == "schema_valid_and_field_match":
        if structured_output is None:
            return False, "model did not produce structured output"
        mismatches = {
            k: (structured_output.get(k), v)
            for k, v in (check.expected_fields or {}).items()
            if structured_output.get(k) != v
        }
        return (
            not mismatches,
            f"field mismatches: {mismatches}" if mismatches else "all fields matched",
        )
    if check.type == "substring_match":
        found = (check.expected_substring or "").lower() in stripped.lower()
        return found, f"expected substring {check.expected_substring!r} in {stripped!r}"
    return False, f"unknown check type {check.type!r}"
