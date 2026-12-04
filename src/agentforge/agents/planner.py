"""`StructuredPlanner` — uses a `ModelProvider`'s structured-output capability to
produce and revise a validated `ExecutionPlan` DAG. The model is told exactly which
real tools exist (from a `ToolCatalog`); a step naming any other tool, or any
structurally invalid plan (a cycle, a dependency on a step that doesn't exist), is
rejected as a `PlanningError` rather than silently accepted — the same
anti-fabrication posture the tool execution framework's `$ref` grounding takes
toward prior outputs, applied here to tool names. Malformed/unparseable model output (not a planning
defect, just a bad response) raises `StructuredOutputValidationError` instead, so
the orchestrator's `ModelProviderError` retry policy — not `PlanningError`'s
halt-and-don't-retry policy — applies to it.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from agentforge.agents.scheduler import validate_plan
from agentforge.core.errors import PlanningError, StructuredOutputValidationError
from agentforge.core.models import (
    CompletionMessage,
    CompletionRequest,
    EvidenceReference,
    ExecutionPlan,
    PlanStep,
    PlanStepKind,
    StepDependency,
    StructuredOutputSpec,
    ToolDefinition,
)
from agentforge.core.protocols import ModelProvider, ToolCatalog


def _schema_type_hint(property_schema: dict[str, Any]) -> str:
    if "type" in property_schema:
        return str(property_schema["type"])
    for option in property_schema.get("anyOf", []):
        if option.get("type") != "null":
            return str(option.get("type", "any"))
    return "any"


def _tool_signature(definition: ToolDefinition) -> str:
    """Renders a tool's real parameter names/types from its `input_schema` — the
    planner prompt used to show only a tool's name and description, leaving the
    model to guess argument names from prose alone. A real, reproducible failure
    (the model calling `query_metrics`/`search_source_code` with a plausible-
    sounding but wrong key, e.g. `query` instead of `promql`/`pattern`) traced
    back to exactly this gap; this is the fix, not a workaround for that one case.
    """
    properties = definition.input_schema.get("properties", {})
    required = set(definition.input_schema.get("required", []))
    if not properties:
        return ""
    parts = [
        f"{name}{'' if name in required else '?'}: {_schema_type_hint(spec)}"
        for name, spec in properties.items()
    ]
    return "(" + ", ".join(parts) + ")"


def _output_shape_hint(definition: ToolDefinition) -> str:
    """Renders a tool's real output shape from its `output_schema`, when
    declared, so a `$ref` into an earlier step's output can name the real
    top-level key instead of guessing one (a real, observed failure: the model
    guessing `data` for `search_traces`'s actual `traces` key, or `trace` for
    `get_trace`'s — adjacent tools returning Jaeger data under different keys).
    Tools with no declared `output_schema` render nothing; this is a secondary
    hint, not a hard requirement to use the $ref mechanism correctly.
    """
    if definition.output_schema is None:
        return ""
    properties = definition.output_schema.get("properties", {})
    if not properties:
        return ""
    parts = [f"{name}: {_schema_type_hint(spec)}" for name, spec in properties.items()]
    return " -> {" + ", ".join(parts) + "}"


def _failure_reason(step: PlanStep, step_results: dict[str, dict[str, Any]]) -> str:
    """The real reason a failed step failed, when recorded (see `plan_and_execute
    ._run_step`) — so a replan is told *why* a step failed, not just *that* it did.
    Without this, the replanner was blind to its own prior mistake and reliably
    regenerated a similar one.
    """
    if step.status != "failed":
        return ""
    result = step_results.get(step.step_id)
    if not isinstance(result, dict) or "error" not in result:
        return ""
    return f" — failed: {result['error']}"


_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "step_id": {"type": "string"},
                    "description": {"type": "string"},
                    "kind": {"type": "string", "enum": ["tool_call", "model_call"]},
                    "tool_name": {"type": ["string", "null"]},
                    "tool_arguments": {"type": "object"},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["step_id", "description", "kind"],
            },
        }
    },
    "required": ["steps"],
}

_SYSTEM_PROMPT = (
    "You are a planning assistant for an autonomous investigation agent. Given a "
    "goal, the tools actually available, and any evidence already gathered, produce "
    "a JSON plan: a short list of concrete steps. Each step is either a `tool_call` "
    "(must name one of the exact tools listed, using its exact parameter names — "
    "never invent a tool name or a parameter name) or a `model_call` (a reasoning/"
    "summarization step with no tool — it may still set `tool_arguments` as input "
    "context for its own reasoning). Use `depends_on` to list the step_ids a step "
    "genuinely needs to run first; independent steps should have no dependency "
    "between them so they can run concurrently. Keep `description` concise — one "
    "sentence of what the step does, not your reasoning about it. Always end the "
    "plan with exactly one final step, depending on every step whose output it "
    "needs, that produces the answer to the goal — if the goal explicitly tells "
    "you to finish by calling a specific tool (e.g. a report-generation tool), that "
    "final step must be a `tool_call` naming exactly that tool, not a `model_call`; "
    "only use a `model_call` for the final step when the goal just asks for a "
    "synthesized free-text answer. You write every step's `tool_arguments` now, "
    "before any step has actually run — so when a value (e.g. a trace ID, a "
    "service name found by an earlier search) only exists in an earlier step's "
    "real output, you cannot know it yet and must not guess or write a "
    "placeholder like '<UNKNOWN>'. Instead set that argument to "
    '{"$ref": "step:<step_id>.output.<dotted path into that step\'s result, '
    'array indices as plain numbers>"} — it is resolved to the real '
    "value once <step_id> actually runs — and add <step_id> to this step's "
    "`depends_on`. Only use a literal value you already know for certain (from "
    "the goal or the evidence already gathered). A tool's listed output shape "
    "(after `->`, when shown) is the real top-level shape of its result — use "
    "its real key names, never a plausible-sounding guess. A search tool (e.g. "
    "search_traces) may legitimately find nothing, so a `$ref` indexing into a "
    "specific array position of its result (e.g. `.traces.0...`) is not "
    "guaranteed to resolve — prefer `$ref`-ing the whole array (no trailing "
    "index) into a `model_call` step that reasons over however many results "
    "there actually were, rather than a `tool_call` step that requires one "
    "specific index to exist."
)


class StructuredPlanner:
    def __init__(self, *, model: ModelProvider, model_id: str, tool_catalog: ToolCatalog) -> None:
        self._model = model
        self._model_id = model_id
        self._tool_catalog = tool_catalog

    async def plan(self, goal: str, evidence: list[EvidenceReference]) -> ExecutionPlan:
        return await self._produce(goal=goal, evidence=evidence, existing_plan=None)

    async def replan(
        self,
        plan: ExecutionPlan,
        new_evidence: list[EvidenceReference],
        *,
        step_results: dict[str, dict[str, Any]] | None = None,
    ) -> ExecutionPlan:
        revised = await self._produce(
            goal=plan.goal,
            evidence=new_evidence,
            existing_plan=plan,
            step_results=step_results or {},
        )
        return revised.model_copy(update={"version": plan.version + 1})

    async def _produce(
        self,
        *,
        goal: str,
        evidence: list[EvidenceReference],
        existing_plan: ExecutionPlan | None,
        step_results: dict[str, dict[str, Any]] | None = None,
    ) -> ExecutionPlan:
        definitions = self._tool_catalog.list_definitions()
        known_tool_names = {definition.name for definition in definitions}
        tools_block = (
            "\n".join(
                f"- {d.name}{_tool_signature(d)}{_output_shape_hint(d)}: {d.description}"
                for d in definitions
            )
            or "(no tools available)"
        )
        evidence_block = (
            "\n".join(f"- [{e.source_step_id}] {e.content[:300]}" for e in evidence)
            or "(no evidence gathered yet)"
        )
        user_parts = [
            f"Goal: {goal}",
            f"Available tools:\n{tools_block}",
            f"Evidence so far:\n{evidence_block}",
        ]
        if existing_plan is not None:
            results = step_results or {}
            prior_steps = "\n".join(
                f"- {s.step_id} ({s.status}): {s.description}{_failure_reason(s, results)}"
                for s in existing_plan.steps
            )
            user_parts.append(
                f"This is a revision of an existing plan whose steps were:\n{prior_steps}\n"
                "Produce a complete replacement plan (not a diff) that accounts for the "
                "evidence above, including why earlier steps may have failed."
            )

        request = CompletionRequest(
            messages=[
                CompletionMessage(role="system", content=_SYSTEM_PROMPT),
                CompletionMessage(role="user", content="\n\n".join(user_parts)),
            ],
            model_id=self._model_id,
            response_format=StructuredOutputSpec(json_schema=_PLAN_SCHEMA),
        )
        response = await self._model.complete(request)
        if response.structured_output is None:
            raise StructuredOutputValidationError(
                "the planner model did not return structured output"
            )

        raw_steps = response.structured_output.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise StructuredOutputValidationError(
                "the planner model returned an empty or invalid step list"
            )

        steps: list[PlanStep] = []
        dependencies: list[StepDependency] = []
        for raw in raw_steps:
            step_id = raw.get("step_id")
            if not isinstance(step_id, str) or not step_id:
                raise StructuredOutputValidationError(
                    f"the planner model returned a step with an invalid step_id: {raw!r}"
                )
            kind: PlanStepKind = raw.get("kind", "tool_call")
            tool_name = raw.get("tool_name")
            tool_arguments = raw.get("tool_arguments")
            if kind == "tool_call" and tool_name is None and step_id in known_tool_names:
                # A second real, reproducible quirk observed live against
                # llama3.2:3b (distinct from the tool_arguments-nesting one below):
                # the model names the step_id after the tool itself and then leaves
                # tool_name null, as if naming the step were enough. Only applied
                # when step_id is itself a real tool name — never a guess.
                tool_name = step_id
            if (
                kind == "tool_call"
                and tool_name not in known_tool_names
                and isinstance(tool_arguments, dict)
                and tool_arguments.get("tool_name") in known_tool_names
            ):
                # A real, reproducible quirk observed live against llama3.2:3b: the
                # model sometimes nests tool_name inside tool_arguments instead of as
                # a sibling field, despite the schema declaring it separately. Still
                # validated against known_tool_names below — never silently trusted.
                tool_arguments = {k: v for k, v in tool_arguments.items() if k != "tool_name"}
                tool_name = raw["tool_arguments"]["tool_name"]
            if kind == "tool_call" and tool_name not in known_tool_names:
                raise PlanningError(
                    f"the planner model named an unknown tool {tool_name!r} for step {step_id!r} "
                    f"— known tools are {sorted(known_tool_names)}"
                )
            steps.append(
                PlanStep(
                    step_id=step_id,
                    description=str(raw.get("description", "")),
                    kind=kind,
                    tool_name=tool_name if kind == "tool_call" else None,
                    tool_arguments=tool_arguments,
                )
            )
            for depends_on_step_id in raw.get("depends_on") or []:
                dependencies.append(
                    StepDependency(step_id=step_id, depends_on_step_id=depends_on_step_id)
                )

        plan = ExecutionPlan(
            plan_id=existing_plan.plan_id if existing_plan is not None else str(uuid4()),
            goal=goal,
            steps=steps,
            dependencies=dependencies,
            version=existing_plan.version if existing_plan is not None else 1,
        )
        validate_plan(plan)
        return plan
