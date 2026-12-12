import importlib.util
import json
import subprocess
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from astack import git_state

spec = importlib.util.spec_from_file_location(
    "validation_session", "workflow/validation_session.py"
)
assert spec is not None and spec.loader is not None
validation_session: Any = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validation_session)
ValidationSession = validation_session.ValidationSession


@pytest.mark.parametrize("exit_code", [0, 1])
def test_corrupt_diagnostics_do_not_change_validation_outcome(
    monkeypatch, tmp_path: Path, exit_code: int
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    monkeypatch.setattr(git_state, "canonical_checkout", lambda root: tmp_path)
    monkeypatch.setattr(git_state, "state_lock", lambda root, name: nullcontext())
    monkeypatch.setattr(git_state, "state_path", lambda root, name: tmp_path / name)
    path = tmp_path / ".astack/diagnostics.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "records": [
                    {
                        "schema_version": 1,
                        "metric_definition_version": 1,
                        "evidence": {"validation": {"status": []}},
                    }
                ],
            }
        )
    )
    session = ValidationSession(
        tmp_path,
        name="complete",
        planned_stages=["check"],
        runner=lambda command, cwd: subprocess.CompletedProcess(command, exit_code, "", ""),
    )
    session.run_command("check", ["just", "check"])
    assert session.finish()["status"] == ("passed" if exit_code == 0 else "failed")
    history = json.loads(path.read_text())
    assert len(history["records"]) == 2


def test_validation_session_records_one_current_run(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: "a" * 40)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    session = ValidationSession(
        tmp_path,
        name="complete",
        planned_stages=["check", "integration"],
        runner=lambda command, cwd: subprocess.CompletedProcess(command, 0, "", ""),
    )
    (session.session_dir / "test-counts.json").write_text(
        json.dumps({"total": 4, "integration": 1, "fast": 3}), encoding="utf-8"
    )

    result = session.run_command("check", ["just", "check"])
    report = session.finish()

    assert result.returncode == 0
    assert report["status"] == "failed"
    assert report["commit"] == "a" * 40
    assert report["test_counts"] == {"total": 4, "integration": 1, "fast": 3}
    assert report["invocation_counts"] == {"check": 1}
    assert report["reliability"]["not_run_stages"] == ["integration"]
    assert report["max_rss_scope"] == "session"
    assert all("max_rss_bytes" not in stage for stage in report["stages"])
    assert (tmp_path / report["report"]).is_file()


def test_validation_session_marks_failed_stage_without_reusing_it(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "unavailable")

    def runner(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, "", "failed")

    session = ValidationSession(
        tmp_path,
        name="complete",
        planned_stages=["check"],
        runner=runner,
    )
    result = session.run_command("check", ["just", "check"])
    report = session.finish()

    assert result.returncode == 1
    assert report["status"] == "failed"
    assert report["reliability"]["failed_stages"] == ["check"]
    assert report["invocation_counts"] == {"check": 1}


@pytest.mark.parametrize(
    ("versions", "expected_present", "expected_absent"),
    [
        ({"ty": "ty 1.0.0"}, {"ty": "ty 1.0.0"}, {"mypy"}),
        ({"mypy": "mypy 1.20.2"}, {"mypy": "mypy 1.20.2"}, {"ty"}),
        (
            {"ty": "ty 1.0.0", "mypy": "mypy 1.20.2"},
            {"ty": "ty 1.0.0", "mypy": "mypy 1.20.2"},
            set(),
        ),
        ({}, {"ty": "unavailable"}, {"mypy"}),
    ],
)
def test_validation_session_records_installed_type_checker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    versions: dict[str, str],
    expected_present: dict[str, str],
    expected_absent: set[str],
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)

    def fake_tool_version(command: list[str]) -> str:
        tool = command[3] if command[:3] == ["uv", "run", "--locked"] else command[0]
        if tool in {"ty", "mypy"}:
            return versions.get(tool, "unavailable")
        return f"{tool} 1.0"

    monkeypatch.setattr(validation_session, "_tool_version", fake_tool_version)
    session = ValidationSession(
        tmp_path,
        name="complete",
        planned_stages=["check"],
        runner=lambda command, cwd: subprocess.CompletedProcess(command, 0, "", ""),
    )
    session.run_command("check", ["just", "check"])
    report = session.finish()

    for key, value in expected_present.items():
        assert report["tools"][key] == value
    for key in expected_absent:
        assert key not in report["tools"]


def test_stage_budget_timeout_logs_to_stderr_and_returns_124(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    now = [100.0]
    monkeypatch.setattr(validation_session.time, "monotonic", lambda: now[0])

    def slow_pass(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        now[0] += 12.5
        return subprocess.CompletedProcess(command, 0, "all passed\n", "")

    session = ValidationSession(
        tmp_path,
        name="ship-ready",
        planned_stages=["integration"],
        budgets={"integration": 10.0},
        complete_budget=None,
        use_default_budgets=False,
        runner=slow_pass,
    )
    result = session.run_command("integration", ["just", "integration"])
    report = session.finish()
    captured = capsys.readouterr()

    assert result.returncode == 124
    assert "exceeded 10.00s budget" in result.stderr
    assert "exceeded 10.00s budget" in captured.err
    assert report["status"] == "failed"
    assert report["stages"][0]["returncode"] == 124
    assert report["stages"][0]["budget_exceeded"] is True
    assert "exceeded 10.00s budget" in report["stages"][0]["error"]


def test_stage_failure_and_budget_overrun_preserves_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    now = [100.0]
    monkeypatch.setattr(validation_session.time, "monotonic", lambda: now[0])

    def slow_fail(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        now[0] += 15.0
        return subprocess.CompletedProcess(command, 2, "", "test assertion failed")

    session = ValidationSession(
        tmp_path,
        name="ship-ready",
        planned_stages=["integration"],
        budgets={"integration": 10.0},
        complete_budget=None,
        use_default_budgets=False,
        runner=slow_fail,
    )
    result = session.run_command("integration", ["just", "integration"])
    report = session.finish()
    captured = capsys.readouterr()

    assert result.returncode == 2
    assert "test assertion failed" in captured.err
    assert "failed (exit 2) and exceeded 10.00s budget" in captured.err
    assert report["stages"][0]["returncode"] == 2
    assert "failed (exit 2) and exceeded 10.00s budget" in report["stages"][0]["error"]


def test_opt_out_of_default_budgets_records_timings_without_failing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    now = [100.0]
    monkeypatch.setattr(validation_session.time, "monotonic", lambda: now[0])

    def slow_pass(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        now[0] += 700.0
        return subprocess.CompletedProcess(command, 0, "", "")

    session = ValidationSession(
        tmp_path,
        name="limited-ci",
        planned_stages=["integration"],
        budgets={},
        complete_budget=None,
        use_default_budgets=False,
        runner=slow_pass,
    )
    result = session.run_command("integration", ["just", "integration"])
    report = session.finish()

    assert result.returncode == 0
    assert report["status"] == "passed"
    assert report["complete_budget_seconds"] is None
    assert report["complete_budget_exceeded"] is False
    assert report["stages"][0]["duration_seconds"] == 700.0
    assert "budget_seconds" not in report["stages"][0]


def test_complete_budget_overrun_logs_to_stderr_and_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(validation_session, "_git_commit", lambda root: None)
    monkeypatch.setattr(validation_session, "_tool_version", lambda command: "test-tool")
    now = [100.0]
    monkeypatch.setattr(validation_session.time, "monotonic", lambda: now[0])

    def runner(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        now[0] += 35.0
        return subprocess.CompletedProcess(command, 0, "", "")

    session = ValidationSession(
        tmp_path,
        name="ship-ready",
        planned_stages=["check"],
        budgets={},
        complete_budget=30.0,
        use_default_budgets=False,
        runner=runner,
    )
    session.run_command("check", ["just", "check"])
    report = session.finish()
    captured = capsys.readouterr()

    assert report["status"] == "failed"
    assert report["complete_budget_exceeded"] is True
    assert "exceeded 30.00s complete budget" in captured.err
