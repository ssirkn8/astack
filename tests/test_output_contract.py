from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml
from project_tool_test_support import _declare_scientific_outputs, _set_progress

from astack import output_contract as runtime
from astack.output_contract import output_contract_summary


def _project(root: Path) -> tuple[Path, Path]:
    (root / ".astack").mkdir(exist_ok=True)
    (root / ".astack/project.toml").write_text("", encoding="utf-8")
    return _declare_scientific_outputs(root)


def test_undeclared_and_declared_repeat_reads_do_not_mutate(tmp_path: Path) -> None:
    (tmp_path / ".astack").mkdir()
    assert output_contract_summary(tmp_path)["status"] == "not_declared"
    _project(tmp_path)
    files = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    first = output_contract_summary(tmp_path)
    second = output_contract_summary(tmp_path)
    assert first == second
    assert first["confirmation"] == "confirmed" and first["status"] == "complete"
    assert {p: p.read_bytes() for p in files} == files


def test_confirmation_digest_is_unchanged_by_the_analyses_rename(tmp_path: Path) -> None:
    """Pinned from the release that still called analyses `work_units`."""
    (tmp_path / ".astack").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "evidence").mkdir()
    (tmp_path / ".astack/project.toml").write_text(
        '[scientific_outputs]\npath = "docs/scientific-outputs.yml"\n'
        'evidence_path = "evidence/scientific-outputs.yml"\n'
    )
    (tmp_path / "docs/scientific-outputs.yml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "research_question": "Q?",
                "outputs": {
                    "fig": {
                        "type": "figure",
                        "role": "headline",
                        "description": "D",
                        "validation": ["qa"],
                    }
                },
                "validation": {"qa": {"description": "V"}},
                "analyses": {"plot": {"outputs": ["fig"]}},
            }
        )
    )
    (tmp_path / "evidence/scientific-outputs.yml").write_text(
        yaml.safe_dump({"schema_version": 2, "outputs": {}, "validation": {}, "confirmations": {}})
    )
    assert (
        output_contract_summary(tmp_path, "plot")["definition_digest"]
        == "14ab09952cf42d21633fca92a63f72479ddbed3cb72b0082bc324c94fdffe3d9"
    )


def test_malformed_and_unsafe_evidence_are_explicit(tmp_path: Path) -> None:
    definitions, progress = _project(tmp_path)
    _set_progress(
        progress,
        "outputs",
        "clean-depths",
        {"status": "complete", "evidence": [".astack/project.toml"]},
    )
    summary = output_contract_summary(tmp_path)
    assert summary["status"] == "incomplete"
    entry = next(item for item in summary["required_outputs"] if item["id"] == "clean-depths")
    assert entry["evidence_status"] == "invalid"
    definitions.write_text("not: [valid")
    assert output_contract_summary(tmp_path)["blockers"]


def test_symlinked_registry_is_rejected(tmp_path: Path) -> None:
    definitions, _ = _project(tmp_path)
    outside = tmp_path.parent / f"outside-{tmp_path.name}.yml"
    outside.write_bytes(definitions.read_bytes())
    definitions.unlink()
    definitions.symlink_to(outside)
    summary = output_contract_summary(tmp_path)
    assert summary["status"] == "unknown"
    assert summary["blockers"]
    outside.unlink()


@pytest.mark.parametrize("status", ["planned", "blocked", "deferred", "complete"])
def test_missing_required_evidence_never_passes(tmp_path: Path, status: str) -> None:
    _, progress = _project(tmp_path)
    _set_progress(progress, "validation", "depth-qa", {"status": status, "evidence": []})
    summary = output_contract_summary(tmp_path)
    assert summary["status"] == "incomplete"
    assert summary["confirmation"] == "confirmed"
    assert summary["required_validation"][0]["evidence_status"] != "valid"
    assert any("depth-qa" in blocker for blocker in summary["blockers"])


@pytest.mark.parametrize("link_kind", ["file", "directory"])
@pytest.mark.parametrize("ignored", [False, True])
def test_evidence_symlinks_never_pass(tmp_path: Path, link_kind: str, ignored: bool) -> None:
    _, progress = _project(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("scratch/\n" if ignored else "")
    target = tmp_path / "scratch/result.txt"
    target.parent.mkdir()
    target.write_text("evidence")
    link = tmp_path / "reports/linked"
    link.symlink_to(target if link_kind == "file" else target.parent)
    evidence_path = "reports/linked" if link_kind == "file" else "reports/linked/result.txt"
    _set_progress(
        progress, "validation", "depth-qa", {"status": "complete", "evidence": [evidence_path]}
    )
    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "confirmed"
    assert summary["status"] == "incomplete"
    assert summary["required_validation"][0]["evidence_status"] == "invalid"


def test_missing_confirmation_and_unavailable_yaml_are_not_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, progress = _project(tmp_path)
    data = yaml.safe_load(progress.read_text())
    data["confirmations"] = {}
    progress.write_text(yaml.safe_dump(data))
    assert output_contract_summary(tmp_path)["confirmation"] == "unconfirmed"
    monkeypatch.setattr(runtime, "yaml", None)
    summary = output_contract_summary(tmp_path)
    assert summary["status"] == "unknown"
    assert summary["blockers"]


def test_invalid_yaml_scalars_remain_json_serializable(tmp_path: Path) -> None:
    _, progress = _project(tmp_path)
    _set_progress(
        progress,
        "validation",
        "depth-qa",
        {"status": date(2026, 10, 3), "evidence": [date(2026, 10, 3)]},
    )
    summary = output_contract_summary(tmp_path)
    assert summary["status"] == "incomplete"
    assert json.loads(json.dumps(summary)) == summary


def _two_analysis_project(
    root: Path, names: tuple[str, str] = ("alpha", "beta")
) -> tuple[Path, Path]:
    definitions, progress_path = _project(root)
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["analyses"] = {
        names[0]: {"outputs": ["depth-figure"]},
        names[1]: {"outputs": ["clean-depths"]},
    }
    definitions.write_text(yaml.safe_dump(registry, sort_keys=False), encoding="utf-8")
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    progress["confirmations"] = {
        name: {
            "definition_digest": output_contract_summary(root, name)["definition_digest"],
            "evidence": f"Human confirmed analysis {name}.",
        }
        for name in names
    }
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")
    return definitions, progress_path


def test_single_analysis_reconfirmation_reports_key_and_digests(tmp_path: Path) -> None:
    definitions, progress_path = _two_analysis_project(tmp_path)
    old_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]

    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "Updated depth comparison."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    drifted = output_contract_summary(tmp_path, "alpha")
    new_digest = drifted["definition_digest"]
    assert drifted["confirmation"] == "reconfirmation_required"
    assert new_digest != old_digest
    assert len(drifted["blockers"]) == 1
    blocker = drifted["blockers"][0]
    assert "'alpha'" in blocker
    assert "reconfirmation_required" in blocker
    assert old_digest in blocker
    assert new_digest in blocker

    # Missing definition_digest in receipt still reports key and expected digest.
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    progress["confirmations"]["alpha"] = {"evidence": "Human confirmed."}
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")
    missing_digest = output_contract_summary(tmp_path, "alpha")
    assert missing_digest["confirmation"] == "reconfirmation_required"
    assert "'alpha'" in missing_digest["blockers"][0]
    assert new_digest in missing_digest["blockers"][0]
    assert "recorded digest" not in missing_digest["blockers"][0]

    # Matching digest with blank evidence reports missing confirmation evidence.
    progress["confirmations"]["alpha"] = {"definition_digest": new_digest, "evidence": "   "}
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")
    missing_evidence = output_contract_summary(tmp_path, "alpha")
    assert missing_evidence["confirmation"] == "reconfirmation_required"
    assert "'alpha'" in missing_evidence["blockers"][0]
    assert "missing confirmation evidence" in missing_evidence["blockers"][0]
    assert new_digest in missing_evidence["blockers"][0]


def test_project_level_all_contributing_analyses_confirmed(tmp_path: Path) -> None:
    _two_analysis_project(tmp_path)
    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "confirmed"
    assert summary["status"] == "complete"
    assert summary["blockers"] == []


def test_project_level_one_drifting_and_one_confirmed_analysis(tmp_path: Path) -> None:
    definitions, _ = _two_analysis_project(tmp_path)
    old_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]

    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "Revised depth comparison."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    expected_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]
    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "reconfirmation_required"
    assert summary["status"] == "incomplete"
    assert len(summary["blockers"]) == 1
    blocker = summary["blockers"][0]
    assert "'alpha'" in blocker
    assert "reconfirmation_required" in blocker
    assert old_digest in blocker
    assert expected_digest in blocker
    assert "beta" not in blocker
    assert "need human confirmation" not in blocker


def test_project_level_mixed_drifting_and_unconfirmed_analyses(tmp_path: Path) -> None:
    definitions, progress_path = _two_analysis_project(tmp_path)
    old_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]

    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "Revised depth comparison."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    del progress["confirmations"]["beta"]
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")

    expected_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]
    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "reconfirmation_required"
    assert len(summary["blockers"]) == 2
    assert any(
        "'alpha'" in blocker and old_digest in blocker and expected_digest in blocker
        for blocker in summary["blockers"]
    )
    assert any(
        "'beta'" in blocker and "need human confirmation" in blocker
        for blocker in summary["blockers"]
    )


def test_project_level_unconfirmed_analysis_names_only_unconfirmed_key(tmp_path: Path) -> None:
    _, progress_path = _two_analysis_project(tmp_path)
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    del progress["confirmations"]["beta"]
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")

    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "unconfirmed"
    assert len(summary["blockers"]) == 1
    assert "'beta'" in summary["blockers"][0]
    assert "alpha" not in summary["blockers"][0]


def test_project_level_unbound_outputs_and_validation_report_distinct_blocker(
    tmp_path: Path,
) -> None:
    definitions, progress_path = _two_analysis_project(tmp_path)
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["extra-table"] = {
        "type": "table",
        "role": "review",
        "description": "Unbound summary table.",
    }
    registry["validation"]["extra-qa"] = {"description": "Unbound validation check."}
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    extra_evidence = tmp_path / "reports/qa/extra.txt"
    extra_evidence.write_text("evidence\n", encoding="utf-8")
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    progress["outputs"]["extra-table"] = {
        "status": "complete",
        "evidence": ["reports/qa/extra.txt"],
    }
    progress["validation"]["extra-qa"] = {
        "status": "complete",
        "evidence": ["reports/qa/extra.txt"],
    }
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")

    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "unconfirmed"
    assert summary["status"] == "incomplete"
    assert len(summary["blockers"]) == 1
    blocker = summary["blockers"][0]
    assert "Unbound" in blocker
    assert "extra-table" in blocker
    assert "extra-qa" in blocker
    assert blocker != "Headline outputs and required validation need human confirmation."


def test_project_level_handles_analysis_named_project(tmp_path: Path) -> None:
    definitions, _ = _two_analysis_project(tmp_path, names=("alpha", "project"))
    confirmed = output_contract_summary(tmp_path)
    assert confirmed["confirmation"] == "confirmed"
    assert confirmed["blockers"] == []

    old_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]
    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "Updated depth comparison."
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    expected_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]
    drifted = output_contract_summary(tmp_path)
    assert drifted["confirmation"] == "reconfirmation_required"
    assert len(drifted["blockers"]) == 1
    assert "'alpha'" in drifted["blockers"][0]
    assert old_digest in drifted["blockers"][0]
    assert expected_digest in drifted["blockers"][0]


def test_project_level_malformed_analysis_keeps_drift_and_avoids_false_unbound(
    tmp_path: Path,
) -> None:
    definitions, progress_path = _two_analysis_project(tmp_path)
    old_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]

    registry = yaml.safe_load(definitions.read_text(encoding="utf-8"))
    registry["outputs"]["depth-figure"]["description"] = "Updated depth comparison."
    registry["analyses"]["beta"]["validation"] = ["typo-qa"]
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    expected_digest = output_contract_summary(tmp_path, "alpha")["definition_digest"]
    summary = output_contract_summary(tmp_path)
    assert summary["confirmation"] == "reconfirmation_required"
    assert len(summary["blockers"]) == 2
    assert any(
        "'alpha'" in blocker and old_digest in blocker and expected_digest in blocker
        for blocker in summary["blockers"]
    )
    assert any("'beta'" in blocker and "typo-qa" in blocker for blocker in summary["blockers"])
    assert not any("Unbound" in blocker for blocker in summary["blockers"])

    # An empty key on an unrelated analysis also preserves known drift in named and project views.
    registry["analyses"][""] = registry["analyses"].pop("beta")
    registry["analyses"][""].pop("validation")
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")

    named = output_contract_summary(tmp_path, "alpha")
    assert named["confirmation"] == "reconfirmation_required"
    assert any(
        old_digest in blocker and expected_digest in blocker for blocker in named["blockers"]
    )

    project = output_contract_summary(tmp_path)
    assert project["confirmation"] == "reconfirmation_required"
    assert any(
        "'alpha'" in blocker and old_digest in blocker and expected_digest in blocker
        for blocker in project["blockers"]
    )
    assert any("Analysis ''" in blocker for blocker in project["blockers"])

    # A matching confirmations.project receipt still reports invalid analysis keys.
    registry["analyses"][123] = {"outputs": ["clean-depths"]}
    definitions.write_text(yaml.safe_dump(registry), encoding="utf-8")
    progress = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
    progress["confirmations"]["project"] = {
        "definition_digest": output_contract_summary(tmp_path)["definition_digest"],
        "evidence": "Human confirmed project definition.",
    }
    progress_path.write_text(yaml.safe_dump(progress), encoding="utf-8")

    with_project_receipt = output_contract_summary(tmp_path)
    assert with_project_receipt["status"] == "incomplete"
    assert any("Analysis ''" in blocker for blocker in with_project_receipt["blockers"])
    assert any("Analysis 123" in blocker for blocker in with_project_receipt["blockers"])
