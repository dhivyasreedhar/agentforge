from __future__ import annotations

import json

import pytest

from agentforge import __version__
from agentforge.cli import main


def test_version_command(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["version"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert __version__ in captured.out


def test_healthcheck_command_prints_json(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(["healthcheck"])
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "ok"
    assert "check_seconds" in payload


def test_no_command_is_an_error() -> None:
    with pytest.raises(SystemExit):
        main([])


def test_tools_list_command_prints_every_registered_tool(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(["tools", "list"])
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    names = {tool["name"] for tool in payload}
    assert "log_query" in names
    assert "source_code_search" in names


def test_tools_inspect_known_tool_prints_its_full_definition(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(["tools", "inspect", "log_query"])
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["name"] == "log_query"
    assert payload["source_kind"] == "python_function"


def test_tools_inspect_unknown_tool_is_a_clean_error(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(["tools", "inspect", "no_such_tool"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "error" in json.loads(captured.out)


def test_tools_run_unknown_tool_is_a_clean_error_not_a_traceback(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(["tools", "run", "no_such_tool"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "error" in json.loads(captured.out)


def test_tools_run_reports_a_failed_tool_as_a_structured_result(
    capsys: pytest.CaptureFixture[str], unset_infra_env: None
) -> None:
    exit_code = main(
        [
            "tools",
            "run",
            "source_code_search",
            "--args",
            '{"pattern": "x", "source": "does-not-exist"}',
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    payload = json.loads(captured.out)
    assert payload["result"]["ok"] is False
    assert payload["result"]["error"]["code"] == "upstream_error"


def test_models_list_command_prints_every_registered_model(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["models", "list"])
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert any(model["model_id"] == "llama3.2:3b" for model in payload)


def test_models_inspect_known_model_prints_its_capabilities(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["models", "inspect", "llama3.2:3b"])
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["provider_name"] == "local"
    assert payload["deployment_type"] == "local"


def test_models_inspect_unknown_model_is_a_clean_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["models", "inspect", "no-such-model"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "error" in json.loads(captured.out)
