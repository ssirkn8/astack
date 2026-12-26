from __future__ import annotations

import re

import pytest
from project_tool_test_support import (
    Any,
    Path,  # noqa: F401
    _append_validation,
    _declare_scientific_outputs,  # noqa: F401
    _git_baseline,  # noqa: F401
    _plan_every_item,
    _project,  # noqa: F401
    _set_progress,  # noqa: F401
    json,  # noqa: F401
    no_ci_push_base,  # noqa: F401
    project_tool,  # noqa: F401
    subprocess,  # noqa: F401
    sys,  # noqa: F401
    yaml,  # noqa: F401
)


def _registry_findings(target: Path) -> list[dict[str, object]]:
    return [
        item
        for item in project_tool.audit(target)["findings"]
        if item["check"] == "scientific-output-registry"
    ]


def test_vendored_output_contract_summary_and_audit_share_confirmation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    # The generated runtime must load its own helper, not an installed astack package.
    command = [sys.executable, ".astack/workflow.py", "output-contract"]
    undeclared = subprocess.run(command, cwd=target, check=True, capture_output=True, text=True)
    assert json.loads(undeclared.stdout)["status"] == "not_declared"
    definitions, _ = _declare_scientific_outputs(target)
    before = definitions.read_bytes()
    shown = subprocess.run(command, cwd=target, check=True, capture_output=True, text=True)
    summary = json.loads(shown.stdout)
    assert summary["confirmation"] == "confirmed"
    assert summary["status"] == "complete"
    assert summary["contributing_analyses"] == ["main"]
    assert project_tool.audit(target)["output_contract"] == summary
    assert definitions.read_bytes() == before
    scoped = subprocess.run(
        [*command, "--analysis", "main"], cwd=target, check=True, capture_output=True, text=True
    )
    assert json.loads(scoped.stdout)["analysis"] == "main"
    # `--work-unit` is the option's old name and keeps working.
    legacy = subprocess.run(
        [*command, "--work-unit", "main"], cwd=target, check=True, capture_output=True, text=True
    )
    assert json.loads(legacy.stdout) == json.loads(scoped.stdout)


def test_audit_accepts_complete_declared_scientific_outputs(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _declare_scientific_outputs(target)

    result = project_tool.audit(target)

    assert not any(item["area"] == "scientific-output" for item in result["findings"])
    assert result["verdicts"]["scientific_credibility"] == "needs-interpretive-review"


def test_audit_rejects_unsafe_ignored_or_self_referencing_evidence(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _, progress = _declare_scientific_outputs(target)
    _git_baseline(target)
    for evidence in (
        "../private.csv",
        "reports/audits/private-evidence.md",
        "docs/scientific-outputs.yml",
    ):
        if not evidence.startswith(".."):
            (target / evidence).parent.mkdir(parents=True, exist_ok=True)
            (target / evidence).touch(exist_ok=True)
            if evidence.startswith("reports/audits"):
                (target / evidence).write_text("private\n", encoding="utf-8")
        _set_progress(
            progress, "outputs", "clean-depths", {"status": "complete", "evidence": [evidence]}
        )
        findings = _registry_findings(target)
        assert any("clean-depths" in str(item["message"]) for item in findings), evidence


def test_audit_fails_incomplete_required_validation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _, progress = _declare_scientific_outputs(target)
    _set_progress(progress, "validation", "depth-qa", {"status": "deferred", "evidence": []})

    findings = _registry_findings(target)

    assert any("depth-qa" in str(item["message"]) for item in findings)
    assert all(item["priority"] == "P1" for item in findings)


def test_audit_reports_unhashable_output_status_instead_of_crashing(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _, progress = _declare_scientific_outputs(target)
    _set_progress(progress, "validation", "depth-qa", {"status": ["complete"], "evidence": []})

    assert any("invalid status" in str(item["message"]) for item in _registry_findings(target))


def test_audit_reports_non_utf8_registry_instead_of_crashing(tmp_path: Path) -> None:
    target = _project(tmp_path)
    definitions, _ = _declare_scientific_outputs(target)
    definitions.write_bytes(b"\xff\xfe")

    assert any("malformed" in str(item["message"]) for item in _registry_findings(target))


def test_retired_single_file_contract_names_its_replacement(tmp_path: Path) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[output_contract]\npath = "docs/output-contracts/current.yml"\n',
        encoding="utf-8",
    )

    findings = _registry_findings(target)

    assert len(findings) == 1
    assert "[output_contract] single-file contracts were removed" in str(findings[0]["message"])
    assert "[scientific_outputs]" in str(findings[0]["message"])


def test_registry_using_work_units_is_told_to_rename_it(tmp_path: Path) -> None:
    target = _project(tmp_path)
    definitions, progress = _declare_scientific_outputs(target)
    confirmed = project_tool.output_contract_summary(target, "main")
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["work_units"] = registry.pop("analyses")
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    findings = _registry_findings(target)
    assert any(
        "Rename `work_units` to `analyses` in docs/scientific-outputs.yml" in str(item["message"])
        for item in findings
    )
    # After the rename, the recorded confirmation still matches: the digest is unchanged.
    registry["analyses"] = registry.pop("work_units")
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    assert project_tool.output_contract_summary(target, "main") == confirmed
    assert progress.is_file()


def _scoped_findings(target: Path, analysis: str) -> list[str]:
    result = project_tool.audit(target, output_scope=analysis)
    return [item["message"] for item in result["findings"] if item["area"] == "scientific-output"]


def test_named_analysis_that_exists_and_is_confirmed_passes(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _declare_scientific_outputs(target)

    assert _scoped_findings(target, "main") == []


def test_mistyped_analysis_fails_and_lists_the_declared_ones(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _declare_scientific_outputs(target)

    findings = _scoped_findings(target, "mian")

    assert len(findings) == 1  # Reported once, not once per audit pass.
    assert all("'mian' is not in the registry's analyses (declared: main)" in f for f in findings)


def test_named_analysis_without_a_registry_fails(tmp_path: Path) -> None:
    target = _project(tmp_path)

    assert project_tool.audit(target)["output_contract"]["status"] == "not_declared"
    assert any("declares no [scientific_outputs]" in f for f in _scoped_findings(target, "main"))


def test_named_analysis_whose_definition_changed_needs_reconfirmation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    definitions, _ = _declare_scientific_outputs(target)
    old_digest = project_tool.output_contract_summary(target, "main")["definition_digest"]
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "A different figure."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    summary = project_tool.audit(target, output_scope="main")["output_contract"]
    findings = _scoped_findings(target, "main")

    assert summary["confirmation"] == "reconfirmation_required"
    assert findings
    assert any(
        "'main'" in finding
        and "reconfirmation_required" in finding
        and old_digest in finding
        and summary["definition_digest"] in finding
        for finding in findings
    )


def test_project_level_audit_reports_drifting_analysis_and_unbound_outputs(tmp_path: Path) -> None:
    target = _project(tmp_path)
    definitions, progress_path = _declare_scientific_outputs(target)
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["analyses"] = {
        "figures": {"outputs": ["depth-figure"]},
        "data": {"outputs": ["clean-depths"]},
    }
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    progress["confirmations"] = {
        name: {
            "definition_digest": project_tool.output_contract_summary(target, name)[
                "definition_digest"
            ],
            "evidence": f"Human confirmed {name}.",
        }
        for name in ("figures", "data")
    }
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")
    assert _registry_findings(target) == []

    old_digest = progress["confirmations"]["figures"]["definition_digest"]
    registry["outputs"]["depth-figure"]["description"] = "Changed figure description."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    new_digest = project_tool.output_contract_summary(target, "figures")["definition_digest"]

    drifted_audit = project_tool.audit(target)
    assert drifted_audit["output_contract"]["confirmation"] == "reconfirmation_required"
    findings = _registry_findings(target)
    assert len(findings) == 1
    message = str(findings[0]["message"])
    assert "'figures'" in message
    assert "reconfirmation_required" in message
    assert old_digest in message
    assert new_digest in message
    assert "'data'" not in message

    # Reconfirm figures, then add an unbound output with complete evidence.
    progress["confirmations"]["figures"]["definition_digest"] = new_digest
    registry["outputs"]["unbound-table"] = {
        "type": "table",
        "role": "review",
        "description": "Not bound to any analysis.",
    }
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    progress["outputs"]["unbound-table"] = {
        "status": "complete",
        "evidence": ["reports/qa/figure.txt"],
    }
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")

    unbound_audit = project_tool.audit(target)
    assert unbound_audit["output_contract"]["confirmation"] == "unconfirmed"
    unbound_findings = _registry_findings(target)
    assert len(unbound_findings) == 1
    assert "unbound-table" in str(unbound_findings[0]["message"])
    assert "Unbound" in str(unbound_findings[0]["message"])


def test_ship_ready_passes_the_analysis_to_the_audit(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _declare_scientific_outputs(target)
    dry = subprocess.run(
        ["just", "--dry-run", "ship-ready", "mian"],
        cwd=target,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "--strict --analysis 'mian'" in dry.stderr
    unnamed = subprocess.run(
        ["just", "--dry-run", "ship-ready"], cwd=target, check=True, capture_output=True, text=True
    )
    assert "--analysis ''" in unnamed.stderr


def _planned_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    target = _project(tmp_path)
    definitions, progress = _declare_scientific_outputs(target)
    _plan_every_item(progress)
    return target, definitions, progress


def _blocking(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (item["check"], item["message"])
        for item in result["findings"]
        if item["priority"] in {"P0", "P1"}
    ]


@pytest.mark.parametrize(
    ("section", "key", "state"),
    [
        ("outputs", "depth-figure", {"status": "blocked", "evidence": []}),
        ("validation", "depth-qa", {"status": "deferred", "evidence": []}),
        ("validation", "depth-qa", {"status": "complete", "evidence": []}),
        ("validation", "depth-qa", {"status": "complete", "evidence": ["reports/qa/none.txt"]}),
        ("validation", "depth-qa", {"status": "in_progress", "evidence": []}),
        # A planned item that claims evidence, or has no readable list, is not a plain plan.
        ("validation", "depth-qa", {"status": "planned", "evidence": ["reports/qa/qa.txt"]}),
        ("validation", "depth-qa", {"status": "planned", "evidence": "reports/qa/qa.txt"}),
        ("validation", "depth-qa", {"status": "planned", "evidence": None}),
        # Defaults fill in what nobody wrote down, so a partial or absent entry is not a plan.
        ("validation", "depth-qa", {"status": "planned"}),
        ("validation", "depth-qa", {"evidence": []}),
        ("outputs", "depth-figure", {}),
        ("machine_evidence", "main", {}),
        ("machine_evidence", "main", {"run": {"status": "deferred", "evidence": []}}),
        ("machine_evidence", "main", {"run": {"status": "complete", "evidence": []}}),
    ],
)
def test_only_plainly_planned_items_stop_blocking_exploratory_work(
    tmp_path: Path, section: str, key: str, state: dict[str, Any]
) -> None:
    target, _, progress = _planned_project(tmp_path)
    _set_progress(progress, section, key, state)
    _git_baseline(target)

    result = project_tool.audit(target, strict=True, output_scope="main")

    item = "run" if section == "machine_evidence" else key
    blocking = _blocking(result)
    assert blocking and all(
        check == "scientific-output-registry" and re.search(rf"\b{item}\b", message)
        for check, message in blocking
    ), blocking
    assert result["verdicts"]["release_readiness"] == "fail"


def _drop_confirmation(definitions: Path, progress: Path) -> None:
    data = yaml.safe_load(progress.read_text(encoding="utf-8"))
    data["confirmations"] = {}
    progress.write_text(yaml.safe_dump(data), encoding="utf-8")


def _edit_definition(definitions: Path, progress: Path) -> None:
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "A different figure."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")


def _add_uncovered_output(definitions: Path, progress: Path) -> None:
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["extra"] = {"type": "table", "role": "review", "description": "Extra."}
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    _set_progress(progress, "outputs", "extra", {"status": "planned", "evidence": []})


def _break_registry(definitions: Path, progress: Path) -> None:
    definitions.write_text("not: [valid", encoding="utf-8")


@pytest.mark.parametrize(
    ("defect", "scope", "message"),
    [
        (_drop_confirmation, "main", "need human confirmation"),
        (_drop_confirmation, None, "need human confirmation"),
        (_edit_definition, "main", "lack a matching persisted confirmation"),
        (_edit_definition, None, "reconfirmation_required"),
        (_add_uncovered_output, None, "extra"),
        (_break_registry, None, "unavailable or malformed"),
        (None, "mian", "is not in the registry's analyses"),
    ],
)
def test_registry_problems_still_block_planned_exploratory_work(
    tmp_path: Path, defect: Any, scope: str | None, message: str
) -> None:
    target, definitions, progress = _planned_project(tmp_path)
    if defect is not None:
        defect(definitions, progress)
    _git_baseline(target)

    result = project_tool.audit(target, strict=True, output_scope=scope)

    blocking = _blocking(result)
    assert len(blocking) == 1, blocking
    assert blocking[0][0] == "scientific-output-registry" and message in blocking[0][1]
    assert result["verdicts"]["release_readiness"] == "fail"


@pytest.mark.parametrize("scope", [None, "main"])
def test_planned_items_block_material_work(tmp_path: Path, scope: str | None) -> None:
    target, _, _ = _planned_project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(config.read_text().replace('stage = "exploratory"', 'stage = "material"', 1))

    result = project_tool.audit(target, output_scope=scope)

    registry = [f for f in result["findings"] if f["check"] == "scientific-output-registry"]
    assert len(registry) == (4 if scope else 3)
    assert {item["priority"] for item in registry} == {"P1"}


@pytest.mark.parametrize("stage", [None, "", "draft", "Exploratory", True, ["exploratory"]])
def test_planned_items_block_when_the_stage_is_not_exactly_exploratory(
    tmp_path: Path, stage: object
) -> None:
    target, _, _ = _planned_project(tmp_path)
    findings: list[Any] = []

    project_tool._check_output_contract(target, findings, "main", stage=stage)

    assert [item.priority for item in findings] == ["P1"] * 4


@pytest.mark.parametrize("stage_line", ["", 'stage = "draft"\n'])
def test_a_missing_or_unknown_stage_still_blocks_planned_work(
    tmp_path: Path, stage_line: str
) -> None:
    target, _, _ = _planned_project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(config.read_text().replace('stage = "exploratory"\n', stage_line, 1))
    _git_baseline(target)

    result = project_tool.audit(target, strict=True)

    assert [check for check, _ in _blocking(result)] == ["analysis-stage"]
    assert result["verdicts"]["release_readiness"] == "fail"


@pytest.mark.parametrize("profile", ["data-science", "general"])
def test_release_still_refuses_planned_outputs_that_ship_ready_allows(
    tmp_path: Path, profile: str
) -> None:
    """A RELEASE without `reproduce` has only its strict audit to catch unfinished outputs."""
    target, _, _ = _planned_project(tmp_path)
    passing = [sys.executable, "-c", "pass"]
    audit = [sys.executable, ".astack/workflow.py", "audit", "--run-tools", "--strict"]
    _append_validation(target, "check", [passing])
    _append_validation(target, "release", [audit])
    config = target / ".astack/project.toml"
    config.write_text(config.read_text().replace('"data-science"', f'"{profile}"', 1))
    justfile = target / "justfile"
    text = justfile.read_text(encoding="utf-8")
    for recipe in ("check", "integration"):
        text = re.sub(rf"(?m)^{recipe}:\n(\t.*\n)+", f"{recipe}:\n\ttrue\n", text, count=1)
    justfile.write_text(text, encoding="utf-8")
    _git_baseline(target)

    allowed = subprocess.run(audit, cwd=target, capture_output=True, text=True)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    with pytest.raises(RuntimeError, match="RELEASE validation failed"):
        project_tool.run_validation(target, "release")
