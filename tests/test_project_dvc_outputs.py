from __future__ import annotations

import json
import subprocess
from typing import Any, cast

import pytest
from project_tool_test_support import Path, _git_baseline, _project, _set_capabilities, project_tool


def _material_dvc_project(tmp_path: Path, dvc_yaml: str) -> Path:
    target = _project(tmp_path)
    _set_capabilities(target, ["dvc"])
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace('stage = "exploratory"', 'stage = "material"')
        .replace("components = []", 'components = ["analysis"]')
        + '\n[reproduction]\nengine = "dvc"\ncomponent = "analysis"\n',
        encoding="utf-8",
    )
    (target / ".dvc").mkdir()
    (target / ".dvc/config").write_text("[core]\nanalytics = false\n", encoding="utf-8")
    (target / ".dvc/.gitignore").write_text("/config.local\n/cache\n/tmp\n", encoding="utf-8")
    (target / "dvc.yaml").write_text(dvc_yaml, encoding="utf-8")
    return target


def test_foreach_stage_outputs_are_resolved_via_dvc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a, b]\n"
        "    do:\n"
        "      cmd: python scripts/make.py ${item}\n"
        "      outs:\n"
        "        - data/processed/analysis/${item}.txt:\n"
        "            cache: false\n"
        "      metrics:\n"
        "        - evidence/analysis/${item}.json:\n"
        "            cache: false\n"
        "      plots:\n"
        "        - reports/figures/analysis/${item}.csv:\n"
        "            cache: false\n"
        "  plain:\n"
        "    cmd: python scripts/make.py plain\n"
        "    outs:\n"
        "      - data/processed/analysis/plain.txt:\n"
        "          cache: false\n",
    )
    calls: list[tuple[bool, bool]] = []

    def fake_pipeline(
        root: Path,
        targets: list[str] | None = None,
        *,
        read_only: bool = False,
        stages_only: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        del root, targets
        calls.append((read_only, stages_only))
        return {
            "status": None,
            "stages": [
                {
                    "name": "per_item@a",
                    "outs": [
                        {"path": "data/processed/analysis/a.txt", "dir": False},
                        {"path": "evidence/analysis/a.json", "dir": False},
                        {"path": "reports/figures/analysis/a.csv", "dir": False},
                    ],
                },
                {
                    "name": "per_item@b",
                    "outs": [
                        {"path": "data/processed/analysis/b.txt", "dir": False},
                        {"path": "evidence/analysis/b.json", "dir": False},
                        {"path": "reports/figures/analysis/b.csv", "dir": False},
                    ],
                },
                {
                    "name": "plain",
                    "outs": [{"path": "data/processed/analysis/plain.txt", "dir": False}],
                },
            ],
        }, ""

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fake_pipeline)

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert errors == []
    assert outputs == [
        "data/processed/analysis/a.txt",
        "data/processed/analysis/b.txt",
        "data/processed/analysis/plain.txt",
        "evidence/analysis/a.json",
        "evidence/analysis/b.json",
        "reports/figures/analysis/a.csv",
        "reports/figures/analysis/b.csv",
    ]
    assert calls == [(True, True)]


def test_matrix_stage_outputs_are_resolved_via_dvc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  grid:\n"
        "    matrix:\n"
        "      model: [m1, m2]\n"
        "      fold: [0, 1]\n"
        "    cmd: python scripts/train.py ${item.model} ${item.fold}\n"
        "    outs:\n"
        "      - data/processed/analysis/${item.model}_${item.fold}.txt:\n"
        "          cache: false\n",
    )

    def fake_pipeline(
        root: Path,
        targets: list[str] | None = None,
        *,
        read_only: bool = False,
        stages_only: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        del root, targets, read_only, stages_only
        return {
            "status": None,
            "stages": [
                {
                    "name": "grid@m1-0",
                    "outs": [{"path": "data/processed/analysis/m1_0.txt", "dir": False}],
                },
                {
                    "name": "grid@m1-1",
                    "outs": [{"path": "data/processed/analysis/m1_1.txt", "dir": False}],
                },
                {
                    "name": "grid@m2-0",
                    "outs": [{"path": "data/processed/analysis/m2_0.txt", "dir": False}],
                },
                {
                    "name": "grid@m2-1",
                    "outs": [{"path": "data/processed/analysis/m2_1.txt", "dir": False}],
                },
            ],
        }, ""

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fake_pipeline)

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert errors == []
    assert outputs == [
        "data/processed/analysis/m1_0.txt",
        "data/processed/analysis/m1_1.txt",
        "data/processed/analysis/m2_0.txt",
        "data/processed/analysis/m2_1.txt",
    ]


@pytest.mark.parametrize(
    "dvc_yaml",
    [
        (
            "stages:\n"
            "  sub:\n"
            "    wdir: data/processed/analysis\n"
            "    cmd: python ../../../scripts/make.py\n"
            "    outs:\n"
            "      - result.txt\n"
        ),
        (
            "vars:\n"
            "  - out_dir: data/processed/analysis\n"
            "stages:\n"
            "  templated:\n"
            "    cmd: python scripts/make.py\n"
            "    outs:\n"
            "      - ${out_dir}/result.txt:\n"
            "          cache: false\n"
        ),
    ],
)
def test_wdir_and_templated_plain_stages_resolve_via_dvc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dvc_yaml: str
) -> None:
    target = _material_dvc_project(tmp_path, dvc_yaml)
    called = False

    def fake_pipeline(
        root: Path,
        targets: list[str] | None = None,
        *,
        read_only: bool = False,
        stages_only: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        nonlocal called
        del root, targets
        assert read_only is True and stages_only is True
        called = True
        return {
            "status": None,
            "stages": [
                {
                    "name": "stage",
                    "outs": [{"path": "data/processed/analysis/result.txt", "dir": False}],
                }
            ],
        }, ""

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fake_pipeline)

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert called is True
    assert errors == []
    assert outputs == ["data/processed/analysis/result.txt"]


def test_static_plain_stage_does_not_invoke_dvc_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  plain:\n"
        "    cmd: python scripts/make.py\n"
        "    outs:\n"
        "      - data/processed/analysis/plain.txt:\n"
        "          cache: false\n",
    )

    def fail_if_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("plain static dvc.yaml should not invoke _dvc_pipeline")

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fail_if_called)

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert errors == []
    assert outputs == ["data/processed/analysis/plain.txt"]


@pytest.mark.parametrize(
    ("dvc_yaml", "stage_name", "bad_path"),
    [
        (
            "stages:\n"
            "  per_item:\n"
            "    foreach: [a]\n"
            "    do:\n"
            "      cmd: echo ${item}\n"
            "      outs:\n"
            "        - ../escape/${item}.txt\n",
            "per_item@a",
            "../escape/a.txt",
        ),
        (
            "stages:\n"
            "  grid:\n"
            "    matrix:\n"
            "      k: [a]\n"
            "    cmd: echo ${item.k}\n"
            "    outs:\n"
            "      - /tmp/escape_${item.k}.txt\n",
            "grid@a",
            "/tmp/escape_a.txt",
        ),
    ],
)
def test_unsafe_output_paths_inside_foreach_and_matrix_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dvc_yaml: str,
    stage_name: str,
    bad_path: str,
) -> None:
    target = _material_dvc_project(tmp_path, dvc_yaml)
    monkeypatch.setattr(
        project_tool,
        "_dvc_pipeline",
        lambda root, targets=None, *, read_only=False, stages_only=False: (
            {
                "status": None,
                "stages": [{"name": stage_name, "outs": [{"path": bad_path, "dir": False}]}],
            },
            "",
        ),
    )

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert outputs == []
    assert any(stage_name in error and "unsafe" in error for error in errors)
    audit_result = project_tool.audit(target)
    assert any(
        item["check"] == "dvc-pipeline" and stage_name in item["evidence"]
        for item in audit_result["findings"]
    )


@pytest.mark.parametrize(
    "bad_path",
    [" data/processed/analysis/a.txt", "data/processed/analysis/a.txt "],
)
def test_whitespace_padded_foreach_output_paths_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_path: str
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a]\n"
        "    do:\n"
        "      cmd: echo ${item}\n"
        f"      outs:\n        - {bad_path!r}\n",
    )
    _git_baseline(target)
    monkeypatch.setattr(
        project_tool,
        "_dvc_pipeline",
        lambda root, targets=None, *, read_only=False, stages_only=False: (
            {
                "status": None,
                "stages": [{"name": "per_item@a", "outs": [{"path": bad_path, "dir": False}]}],
            },
            "",
        ),
    )

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert outputs == []
    assert any("per_item@a" in error and "unsafe" in error for error in errors)
    with pytest.raises(RuntimeError, match="Invalid DVC pipeline:.*per_item@a"):
        project_tool.run_reproduction(target)


def test_disallowed_raw_and_symlinked_outputs_in_foreach_and_matrix_fail_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a]\n"
        "    do:\n"
        "      cmd: echo ${item}\n"
        "      outs:\n"
        "        - data/raw/${item}.txt\n"
        "        - artifacts/analysis/${item}.txt\n"
        "  grid:\n"
        "    matrix:\n"
        "      k: [b]\n"
        "    cmd: echo ${item.k}\n"
        "    outs:\n"
        "      - data/processed/other/${item.k}.txt\n",
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / "artifacts/analysis").symlink_to(outside, target_is_directory=True)
    calls = 0

    def fake_pipeline(
        root: Path,
        targets: list[str] | None = None,
        *,
        read_only: bool = False,
        stages_only: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        nonlocal calls
        del root, targets, read_only, stages_only
        calls += 1
        return {
            "status": None,
            "stages": [
                {
                    "name": "per_item@a",
                    "outs": [
                        {"path": "data/raw/a.txt", "dir": False},
                        {"path": "artifacts/analysis/a.txt", "dir": False},
                    ],
                },
                {
                    "name": "grid@b",
                    "outs": [{"path": "data/processed/other/b.txt", "dir": False}],
                },
            ],
        }, ""

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fake_pipeline)

    result = project_tool.audit(target)
    flagged = {
        item["evidence"] for item in result["findings"] if item["check"] == "dvc-output-path"
    }

    assert flagged == {
        "data/raw/a.txt",
        "artifacts/analysis/a.txt",
        "data/processed/other/b.txt",
    }
    assert calls == 1


def test_unavailable_dvc_fails_closed_for_foreach_even_with_plain_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a, b]\n"
        "    do:\n"
        "      cmd: echo ${item}\n"
        "      outs:\n"
        "        - data/processed/analysis/${item}.txt\n"
        "  plain:\n"
        "    cmd: echo plain\n"
        "    outs:\n"
        "      - data/processed/analysis/plain.txt\n",
    )
    _git_baseline(target)
    monkeypatch.setattr(
        project_tool,
        "_dvc_pipeline",
        lambda root, targets=None, *, read_only=False, stages_only=False: (
            None,
            "DVC could not run: dvc unavailable",
        ),
    )

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert outputs == []
    assert errors == ["could not expand DVC stages: DVC could not run: dvc unavailable"]
    audit_result = project_tool.audit(target)
    assert any(
        item["check"] == "dvc-pipeline" and "dvc unavailable" in item["evidence"]
        for item in audit_result["findings"]
    )
    with pytest.raises(RuntimeError, match="Invalid DVC pipeline: could not expand DVC stages"):
        project_tool.run_reproduction(target)


def test_empty_expanded_foreach_stage_returns_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: []\n"
        "    do:\n"
        "      cmd: echo ${item}\n"
        "      outs:\n"
        "        - data/processed/analysis/${item}.txt\n",
    )
    monkeypatch.setattr(
        project_tool,
        "_dvc_pipeline",
        lambda root, targets=None, *, read_only=False, stages_only=False: (
            {"status": None, "stages": []},
            "",
        ),
    )

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert outputs == []
    assert errors == ["dvc.yaml must declare at least one stage"]


def test_run_reproduction_digests_all_expanded_foreach_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a, b]\n"
        "    do:\n"
        "      cmd: python scripts/make.py ${item}\n"
        "      deps:\n"
        "        - scripts/make.py\n"
        "      outs:\n"
        "        - data/processed/analysis/${item}.txt:\n"
        "            cache: false\n",
    )
    (target / "scripts/make.py").write_text("print('make')\n", encoding="utf-8")
    _git_baseline(target)
    original_run = project_tool._run
    stages_only_calls = 0
    expanded_stages = [
        {
            "name": "per_item@a",
            "frozen": False,
            "cmd": "python scripts/make.py a",
            "deps": [{"path": "scripts/make.py"}],
            "outs": [{"path": "data/processed/analysis/a.txt", "dir": False}],
        },
        {
            "name": "per_item@b",
            "frozen": False,
            "cmd": "python scripts/make.py b",
            "deps": [{"path": "scripts/make.py"}],
            "outs": [{"path": "data/processed/analysis/b.txt", "dir": False}],
        },
    ]

    def fake_run(
        args: list[str],
        *,
        cwd: Path,
        input_text: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[str]:
        nonlocal stages_only_calls
        if project_tool.DVC_PIPELINE_PROBE in args:
            stages_only = "--stages-only" in args
            if stages_only:
                stages_only_calls += 1
            payload = {
                "status": None
                if stages_only
                else {"per_item@a": ["changed"], "per_item@b": ["changed"]},
                "stages": expanded_stages,
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")
        if args[:5] == ["uv", "run", "--locked", "dvc", "repro"]:
            stage_name = args[-1]
            item = stage_name.split("@", 1)[1]
            output = target / f"data/processed/analysis/{item}.txt"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(f"value-{item}\n", encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")
        return cast(
            subprocess.CompletedProcess[str],
            original_run(args, cwd=cwd, input_text=input_text, env=env, timeout=timeout),
        )

    monkeypatch.setattr(project_tool, "_run", fake_run)

    result = project_tool.run_reproduction(target)

    assert stages_only_calls == 1
    assert sorted(result["provenance"]["outputs"]) == [
        "data/processed/analysis/a.txt",
        "data/processed/analysis/b.txt",
    ]


def test_explicit_reproduction_outputs_still_blocks_disallowed_foreach_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a]\n"
        "    do:\n"
        "      cmd: python scripts/make.py ${item}\n"
        "      outs:\n"
        "        - artifacts/analysis/${item}.txt\n"
        "  plain:\n"
        "    cmd: python scripts/make.py plain\n"
        "    outs:\n"
        "      - data/processed/analysis/plain.txt\n",
    )
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + 'outputs = ["data/processed/analysis/plain.txt"]\n',
        encoding="utf-8",
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / "artifacts/analysis").symlink_to(outside, target_is_directory=True)
    _git_baseline(target)

    monkeypatch.setattr(
        project_tool,
        "_dvc_pipeline",
        lambda root, targets=None, *, read_only=False, stages_only=False: (
            {
                "status": None,
                "stages": [
                    {
                        "name": "per_item@a",
                        "outs": [{"path": "artifacts/analysis/a.txt", "dir": False}],
                    },
                    {
                        "name": "plain",
                        "outs": [{"path": "data/processed/analysis/plain.txt", "dir": False}],
                    },
                ],
            },
            "",
        ),
    )

    def fail_if_executed(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("stages must not run when an expanded output path is disallowed")

    monkeypatch.setattr(project_tool, "run_checked_dvc_stages", fail_if_executed)

    with pytest.raises(RuntimeError, match="allowed output path: artifacts/analysis/a.txt"):
        project_tool.run_reproduction(target)


def test_multi_key_templated_output_entry_resolves_via_dvc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "vars:\n"
        "  - out: data/processed/analysis\n"
        "stages:\n"
        "  multi:\n"
        "    cmd: python scripts/make.py\n"
        "    outs:\n"
        "      - ${out}/a.txt:\n"
        "          cache: false\n"
        "        ${out}/b.txt:\n"
        "          cache: false\n",
    )
    called = False

    def fake_pipeline(
        root: Path,
        targets: list[str] | None = None,
        *,
        read_only: bool = False,
        stages_only: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        nonlocal called
        del root, targets
        assert read_only is True and stages_only is True
        called = True
        return {
            "status": None,
            "stages": [
                {
                    "name": "multi",
                    "outs": [
                        {"path": "data/processed/analysis/a.txt", "dir": False},
                        {"path": "data/processed/analysis/b.txt", "dir": False},
                    ],
                }
            ],
        }, ""

    monkeypatch.setattr(project_tool, "_dvc_pipeline", fake_pipeline)

    outputs, errors = project_tool._dvc_pipeline_outputs(target)

    assert called is True
    assert errors == []
    assert outputs == ["data/processed/analysis/a.txt", "data/processed/analysis/b.txt"]


def test_incomplete_legacy_run_record_fails_audit_and_allows_complete_promotion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _material_dvc_project(
        tmp_path,
        "stages:\n"
        "  per_item:\n"
        "    foreach: [a]\n"
        "    do:\n"
        "      cmd: python scripts/make.py ${item}\n"
        "      outs:\n"
        "        - data/processed/analysis/${item}.txt:\n"
        "            cache: false\n"
        "  plain:\n"
        "    cmd: python scripts/make.py plain\n"
        "    outs:\n"
        "      - data/processed/analysis/plain.txt:\n"
        "          cache: false\n",
    )
    (target / "scripts/make.py").write_text("print('make')\n", encoding="utf-8")
    out_dir = target / "data/processed/analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "plain.txt").write_text("plain\n", encoding="utf-8")
    (out_dir / "a.txt").write_text("a\n", encoding="utf-8")
    _git_baseline(target)

    state = project_tool._reproduction_state(target)
    plain_digest = project_tool._output_digest(target, "data/processed/analysis/plain.txt")
    assert plain_digest is not None
    runs_dir = target / "evidence/analysis/runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    ref_path = runs_dir / "2026-01-01T000000-000001Z.json"
    ref_record = {
        "schema_version": project_tool.RUN_RECORD_SCHEMA_VERSION,
        "timestamp": "2026-01-01T00:00:00.000001Z",
        "command": ["uv", "run", "--locked", "dvc", "repro"],
        "engine": "dvc",
        "outputs": {"data/processed/analysis/plain.txt": plain_digest},
        "verification": {"status": "unverified"},
        **state,
    }
    ref_path.write_text(json.dumps(ref_record, sort_keys=True) + "\n", encoding="utf-8")
    verified_path = runs_dir / "2026-01-01T000000-000002Z.json"
    verified_record = {
        **ref_record,
        "timestamp": "2026-01-01T00:00:00.000002Z",
        "verification": {
            "status": "verified",
            "reference": "evidence/analysis/runs/2026-01-01T000000-000001Z.json",
            "reference_sha256": project_tool._sha256(ref_path),
        },
    }
    verified_path.write_text(json.dumps(verified_record, sort_keys=True) + "\n", encoding="utf-8")
    _git_baseline(target)

    expanded_stages = [
        {
            "name": "per_item@a",
            "frozen": False,
            "cmd": "python scripts/make.py a",
            "deps": [{"path": "scripts/make.py"}],
            "outs": [{"path": "data/processed/analysis/a.txt", "dir": False}],
        },
        {
            "name": "plain",
            "frozen": False,
            "cmd": "python scripts/make.py plain",
            "deps": [{"path": "scripts/make.py"}],
            "outs": [{"path": "data/processed/analysis/plain.txt", "dir": False}],
        },
    ]
    original_run = project_tool._run

    def fake_run(
        args: list[str],
        *,
        cwd: Path,
        input_text: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if project_tool.DVC_PIPELINE_PROBE in args:
            stages_only = "--stages-only" in args
            payload = {
                "status": None
                if stages_only
                else {"per_item@a": ["changed"], "plain": ["changed"]},
                "stages": expanded_stages,
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(payload), "")
        if args[:5] == ["uv", "run", "--locked", "dvc", "repro"]:
            stage_name = args[-1]
            name = stage_name.split("@", 1)[1] if "@" in stage_name else "plain"
            (out_dir / f"{name}.txt").write_text(f"{name}\n", encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")
        return cast(
            subprocess.CompletedProcess[str],
            original_run(args, cwd=cwd, input_text=input_text, env=env, timeout=timeout),
        )

    monkeypatch.setattr(project_tool, "_run", fake_run)

    audit_checks = {item["check"] for item in project_tool.audit(target, strict=True)["findings"]}
    assert "run-provenance" in audit_checks

    promoted = project_tool.run_reproduction(target, promote=True)
    assert promoted["status"] == "command-succeeded"
    assert "promoted_record" in promoted
    assert sorted(promoted["provenance"]["outputs"]) == [
        "data/processed/analysis/a.txt",
        "data/processed/analysis/plain.txt",
    ]
