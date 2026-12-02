from __future__ import annotations

import pytest

from agentforge.agents.grounding import resolve_arguments
from agentforge.core.errors import GroundingViolationError


def test_resolve_arguments_passes_through_literals_untouched() -> None:
    resolved = resolve_arguments({"query": "kubernetes pod crash", "k": 5}, {})
    assert resolved == {"query": "kubernetes pod crash", "k": 5}


def test_resolve_arguments_resolves_a_real_ref_into_a_prior_step_output() -> None:
    step_results = {"s1": {"owner": "acme", "repo": "widgets"}}
    resolved = resolve_arguments({"owner": {"$ref": "step:s1.output.owner"}}, step_results)
    assert resolved == {"owner": "acme"}


def test_resolve_arguments_resolves_nested_and_list_refs() -> None:
    step_results = {"s1": {"issues": [{"number": 42}, {"number": 43}]}}
    resolved = resolve_arguments(
        {"first": {"$ref": "step:s1.output.issues.0.number"}}, step_results
    )
    assert resolved == {"first": 42}


def test_resolve_arguments_rejects_ref_to_a_step_that_never_ran() -> None:
    with pytest.raises(GroundingViolationError, match="does not resolve"):
        resolve_arguments({"owner": {"$ref": "step:never-ran.output.owner"}}, {})


def test_resolve_arguments_rejects_ref_missing_output_prefix() -> None:
    step_results = {"s1": {"foo": "bar"}}
    with pytest.raises(GroundingViolationError, match="under 'output'"):
        resolve_arguments({"x": {"$ref": "step:s1.foo"}}, step_results)


def test_resolve_arguments_rejects_ref_to_nonexistent_field() -> None:
    step_results = {"s1": {"owner": "acme"}}
    with pytest.raises(GroundingViolationError, match="was not found"):
        resolve_arguments({"x": {"$ref": "step:s1.output.repo"}}, step_results)


def test_resolve_arguments_never_reinterprets_a_plausible_literal_as_a_ref() -> None:
    literal_that_looks_like_a_ref_shape = {"not_a_ref": "step:s1.output.owner"}
    resolved = resolve_arguments(literal_that_looks_like_a_ref_shape, {})
    assert resolved == literal_that_looks_like_a_ref_shape
