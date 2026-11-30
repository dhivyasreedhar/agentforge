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
