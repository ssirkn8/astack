"""A command exiting 0 is not reproduction. Outputs must be declared, digested and re-verified."""

from __future__ import annotations

import json

import pytest
from project_tool_test_support import (
    Path,  # noqa: F401
    _git_baseline,  # noqa: F401
    _project,  # noqa: F401
    no_ci_push_base,  # noqa: F401
    project_tool,  # noqa: F401
    subprocess,  # noqa: F401
)

# End-to-end reproduction runs: integration tier, to keep CHECK within its CI budget.
pytestmark = pytest.mark.integration

PIPELINE = (
    "import os, sys\n"
    "from pathlib import Path\n"
    "out = Path('data/processed/analysis')\n"
    "out.mkdir(parents=True, exist_ok=True)\n"
    "(out / 'result.txt').write_text(os.environ.get('RESULT', 'result') + '\\n')\n"
)


def _material(target: Path, extra: str = "", outputs: str | None = None) -> None:
    config = target / ".astack/project.toml"
    declared = outputs if outputs is not None else '["data/processed/analysis/result.txt"]'
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace('stage = "exploratory"', 'stage = "material"')
        .replace("components = []", 'components = ["analysis"]')
        + '\n[reproduction]\ncomponent = "analysis"\n'
        'command = ["python", "scripts/pipeline.py"]\n'
        f"outputs = {declared}\n" + extra,
        encoding="utf-8",
    )
    (target / "scripts/pipeline.py").write_text(PIPELINE, encoding="utf-8")
    (target / "tests/test_pipeline.py").write_text(
        "def test_pipeline_contract():\n    assert True\n", encoding="utf-8"
    )


def _commit(target: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=target, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-m", message],
        cwd=target,
        check=True,
        capture_output=True,
    )


def _checks(target: Path, *, strict: bool = False) -> set[str]:
    return {item["check"] for item in project_tool.audit(target, strict=strict)["findings"]}


def _git(target: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        cwd=target,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _finding(target: Path, check: str, *, strict: bool = False) -> dict[str, object]:
    findings = project_tool.audit(target, strict=strict)["findings"]
    return next(item for item in findings if item["check"] == check)


def test_audit_reproduction_noop_command_is_not_reproduced(tmp_path: Path) -> None:
    """Regression for the pre-publication audit reproduction (row R1)."""
    target = _project(tmp_path)
    _material(target, outputs="[]")
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            'command = ["python", "scripts/pipeline.py"]', 'command = ["python3", "-c", "pass"]'
        ),
        encoding="utf-8",
    )
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="declare reproduction.outputs"):
        project_tool.run_reproduction(target)
    assert "reproduction-outputs" in _checks(target)


def test_declared_output_must_be_written_by_the_run(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target, outputs='["data/processed/analysis/stale.txt"]')
    stale = target / "data/processed/analysis/stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale\n", encoding="utf-8")
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="not written by this run"):
        project_tool.run_reproduction(target)


def test_first_run_succeeds_but_is_not_verified(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)

    result = project_tool.run_reproduction(target, promote=True)

    assert result["status"] == "command-succeeded"
    record = result["provenance"]
    assert record["schema_version"] == 2
    digest = project_tool._sha256(target / "data/processed/analysis/result.txt")
    assert record["outputs"] == {
        "data/processed/analysis/result.txt": {"kind": "file", "sha256": digest}
    }
    assert record["verification"]["status"] == "unverified"
    _commit(target, "reference")
    checks = _checks(target, strict=True)
    assert "run-provenance" not in checks
    assert "reproduction-unverified" in checks
    verdict = project_tool.audit(target)["verdicts"]["computational_reproducibility"]
    assert verdict != "pass"


def test_rerun_matching_promoted_reference_is_verified(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    reference = project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")

    result = project_tool.run_reproduction(target, promote=True, verify=True)

    assert result["status"] == "verified"
    verification = result["provenance"]["verification"]
    assert verification["status"] == "verified"
    assert (
        verification["reference"]
        == Path(reference["promoted_record"]).relative_to(target).as_posix()
    )
    assert verification["methods"] == {"data/processed/analysis/result.txt": "digest"}
    _commit(target, "verified")
    checks = _checks(target, strict=True)
    assert "run-provenance" not in checks
    assert "reproduction-unverified" not in checks


def test_altered_or_deleted_output_invalidates_the_record(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "verified")
    result = target / "data/processed/analysis/result.txt"

    result.write_text("tampered\n", encoding="utf-8")
    assert "run-provenance" in _checks(target, strict=True)
    result.unlink()
    assert "run-provenance" in _checks(target, strict=True)


def test_rerun_with_different_bytes_is_a_mismatch_and_never_promoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")
    durable = sorted((target / "evidence/analysis/runs").glob("*.json"))

    monkeypatch.setenv("RESULT", "different")
    result = project_tool.run_reproduction(target, promote=True)

    assert result["status"] == "mismatch"
    assert "promoted_record" not in result
    assert sorted((target / "evidence/analysis/runs").glob("*.json")) == durable
    mismatch = result["provenance"]["verification"]["mismatches"][0]
    assert mismatch["path"] == "data/processed/analysis/result.txt"


def test_verify_mode_requires_a_reference(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)

    result = project_tool.run_reproduction(target, verify=True)

    assert result["status"] == "command-succeeded"
    assert "no promoted reference" in result["provenance"]["verification"]["reason"]


def test_project_tolerance_check_can_accept_nondeterministic_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _project(tmp_path)
    _material(
        target,
        extra=(
            "\n[reproduction.tolerance]\n"
            '"data/processed/analysis/result.txt" = ["python", "scripts/compare.py"]\n'
        ),
    )
    (target / "scripts/compare.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "record = json.loads(Path(os.environ['ASTACK_REFERENCE_RECORD']).read_text())\n"
        "assert os.environ['ASTACK_OUTPUT'] in record['outputs']\n"
        "assert len(os.environ['ASTACK_REFERENCE_SHA256']) == 64\n"
        "sys.exit(0 if Path(os.environ['ASTACK_OUTPUT']).read_text().strip() else 1)\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")

    monkeypatch.setenv("RESULT", "within tolerance")
    result = project_tool.run_reproduction(target)

    assert result["status"] == "verified"
    methods = result["provenance"]["verification"]["methods"]
    assert methods == {"data/processed/analysis/result.txt": "project-tolerance"}


def test_tolerance_check_that_fails_is_a_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _project(tmp_path)
    _material(
        target,
        extra=(
            "\n[reproduction.tolerance]\n"
            '"data/processed/analysis/result.txt" = ["python", "-c", "raise SystemExit(3)"]\n'
        ),
    )
    _git_baseline(target)
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")

    monkeypatch.setenv("RESULT", "outside tolerance")
    assert project_tool.run_reproduction(target)["status"] == "mismatch"


def test_schema_one_records_no_longer_count(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    result = project_tool.run_reproduction(target)
    path = Path(result["record"])
    record = json.loads(path.read_text(encoding="utf-8"))
    record["schema_version"] = 1
    path.write_text(json.dumps(record), encoding="utf-8")

    assert "run-provenance" in _checks(target)


def test_touching_only_a_declared_directory_does_not_refresh_its_files(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target, outputs='["data/processed/analysis"]')
    (target / "scripts/pipeline.py").write_text(
        "from pathlib import Path\n"
        "out = Path('data/processed/analysis')\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'touch.tmp').write_text('x')\n"
        "(out / 'touch.tmp').unlink()\n",
        encoding="utf-8",
    )
    stale = target / "data/processed/analysis/result.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("old\n", encoding="utf-8")
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="not written by this run"):
        project_tool.run_reproduction(target)


def test_output_tree_digest_frames_entries_unambiguously(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a").write_bytes(b"\0b\0Y")
    (two / "a").write_bytes(b"")
    (two / "b").write_bytes(b"Y")

    assert project_tool._output_tree_sha256(one) != project_tool._output_tree_sha256(two)


def test_verified_record_requires_its_reference_to_stay_intact(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    reference = Path(project_tool.run_reproduction(target, promote=True)["promoted_record"])
    _commit(target, "reference")
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "verified")
    assert "reproduction-unverified" not in _checks(target, strict=True)

    reference.write_text("{}\n", encoding="utf-8")
    _commit(target, "tamper with reference")

    assert "reproduction-unverified" in _checks(target, strict=True)


def test_output_tree_rejects_directory_symlinks(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "file.txt").write_text("x", encoding="utf-8")
    (tmp_path / "elsewhere").mkdir()
    (tree / "linked").symlink_to(tmp_path / "elsewhere", target_is_directory=True)

    with pytest.raises(RuntimeError, match="non-regular"):
        project_tool._output_tree_sha256(tree)


def _verified_feature_branch(target: Path) -> tuple[str, str]:
    _git_baseline(target)
    _git(target, "checkout", "-b", "feature")
    _material(target)
    _commit(target, "add material pipeline")
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "promote reference")
    verified = project_tool.run_reproduction(target, promote=True, verify=True)
    assert verified["status"] == "verified"
    _commit(target, "promote verified")
    rel_record = Path(verified["promoted_record"]).relative_to(target).as_posix()
    recorded_commit = str(verified["provenance"]["git_commit"])
    return rel_record, recorded_commit


def test_regular_merge_commit_preserves_verified_run_record(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _verified_feature_branch(target)
    _git(target, "checkout", "main")
    _git(target, "merge", "--no-ff", "feature", "-m", "Merge feature")

    checks = _checks(target, strict=True)
    assert "run-provenance" not in checks
    assert "reproduction-unverified" not in checks


def test_squash_merge_reports_actionable_diagnostic_and_recovers_cleanly(tmp_path: Path) -> None:
    target = _project(tmp_path)
    rel_record, recorded_commit = _verified_feature_branch(target)
    _git(target, "checkout", "main")
    _git(target, "merge", "--squash", "feature")
    _git(target, "commit", "-m", "Squash feature")

    finding = _finding(target, "run-provenance", strict=True)
    assert finding["priority"] == "P1"
    assert finding["evidence"] == rel_record
    message = str(finding["message"])
    assert recorded_commit[:12] in message
    assert "squash or rebase" in message
    assert "regular merge commits" in message
    assert "just reproduce --promote" in message
    assert "just reproduce --promote --verify" in message

    rerun = project_tool.run_reproduction(target, verify=True)
    assert rerun["status"] == "command-succeeded"
    reason = str(rerun["provenance"]["verification"]["reason"])
    assert "no promoted reference" in reason
    assert rel_record in reason
    assert recorded_commit[:12] in reason
    assert "squash or rebase" in reason
    assert "just reproduce --promote --verify" in reason

    # Refreshing on main restores verification, and a later code edit on main must not blame
    # the earlier squash-merged record.
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "refresh reference")
    refreshed = project_tool.run_reproduction(target, promote=True, verify=True)
    assert refreshed["status"] == "verified"
    _commit(target, "refresh verified")
    assert "run-provenance" not in _checks(target, strict=True)
    assert "reproduction-unverified" not in _checks(target, strict=True)

    (target / "scripts/pipeline.py").write_text(PIPELINE + "# follow-up edit\n", encoding="utf-8")
    _commit(target, "edit pipeline")
    stale_finding = _finding(target, "run-provenance", strict=True)
    assert "squash or rebase" not in str(stale_finding["message"])
    assert stale_finding["evidence"] == "evidence/<component>/runs/"


def test_missing_commit_object_and_rebase_merge_trigger_diagnostic(tmp_path: Path) -> None:
    target = _project(tmp_path)
    rel_record, _ = _verified_feature_branch(target)
    _git(target, "checkout", "main")
    (target / "README.md").write_text("base update\n", encoding="utf-8")
    _commit(target, "advance main")
    _git(target, "checkout", "feature")
    _git(target, "rebase", "main")
    _git(target, "checkout", "main")
    _git(target, "merge", "--ff-only", "feature")

    finding = _finding(target, "run-provenance", strict=True)
    assert finding["priority"] == "P1"
    assert finding["evidence"] == rel_record
    assert "squash or rebase" in str(finding["message"])

    # Simulate a fresh clone after GitHub squash merge where the recorded SHA is absent from .git.
    record_path = target / rel_record
    payload = json.loads(record_path.read_text(encoding="utf-8"))
    missing_sha = "f" * 40
    payload["git_commit"] = missing_sha
    record_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    _commit(target, "missing commit sha")

    missing_finding = _finding(target, "run-provenance", strict=True)
    assert missing_finding["priority"] == "P1"
    assert missing_sha[:12] in str(missing_finding["message"])
    assert "squash or rebase" in str(missing_finding["message"])


def test_unrelated_stale_or_corrupt_records_do_not_trigger_squash_merge_hint(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "reference")
    verified = project_tool.run_reproduction(target, promote=True, verify=True)
    record_path = Path(verified["promoted_record"])
    _commit(target, "verified")

    # Tampered output on the same branch is not a history rewrite.
    result_file = target / "data/processed/analysis/result.txt"
    result_file.write_text("tampered\n", encoding="utf-8")
    tampered = _finding(target, "run-provenance", strict=True)
    assert "squash or rebase" not in str(tampered["message"])
    result_file.write_text("result\n", encoding="utf-8")

    # Code change on the same branch is an ancestor change, not a squash merge.
    (target / "scripts/pipeline.py").write_text(PIPELINE + "# edit\n", encoding="utf-8")
    _commit(target, "code edit")
    changed = _finding(target, "run-provenance", strict=True)
    assert "squash or rebase" not in str(changed["message"])

    # Schema v1, corrupt JSON, and mismatched config fingerprint never trigger the hint even with
    # a non-ancestor commit SHA.
    for mutate in (
        lambda data: data | {"schema_version": 1, "git_commit": "a" * 40},
        lambda data: data | {"config_fingerprint": "b" * 64, "git_commit": "a" * 40},
    ):
        original = json.loads(record_path.read_text(encoding="utf-8"))
        for old in (target / "evidence/analysis/runs").glob("*.json"):
            old.unlink()
        record_path.write_text(json.dumps(mutate(original)) + "\n", encoding="utf-8")
        finding = _finding(target, "run-provenance", strict=True)
        assert "squash or rebase" not in str(finding["message"])

    record_path.write_text("{}\n", encoding="utf-8")
    corrupt = _finding(target, "run-provenance", strict=True)
    assert "squash or rebase" not in str(corrupt["message"])


def test_newer_run_on_main_does_not_hide_older_squash_merged_feature_run(tmp_path: Path) -> None:
    target = _project(tmp_path)
    _material(target)
    _git_baseline(target)

    # Feature branch runs and promotes first (earlier filename timestamp).
    _git(target, "checkout", "-b", "feature")
    (target / "scripts/helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    _commit(target, "feature work")
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "feature reference")
    verified_feature = project_tool.run_reproduction(target, promote=True, verify=True)
    assert verified_feature["status"] == "verified"
    _commit(target, "feature verified")
    feature_record = Path(verified_feature["promoted_record"]).relative_to(target).as_posix()
    feature_commit = str(verified_feature["provenance"]["git_commit"])

    # Meanwhile main runs and promotes later (newer filename timestamp).
    _git(target, "checkout", "main")
    (target / "README.md").write_text("main update\n", encoding="utf-8")
    _commit(target, "main update")
    project_tool.run_reproduction(target, promote=True)
    _commit(target, "main reference")
    verified_main = project_tool.run_reproduction(target, promote=True, verify=True)
    assert verified_main["status"] == "verified"
    _commit(target, "main verified")

    # Squash-merging feature onto main brings in feature_record after main's run.
    _git(target, "merge", "--squash", "feature")
    _git(target, "commit", "-m", "Squash feature")

    finding = _finding(target, "run-provenance", strict=True)
    assert finding["priority"] == "P1"
    assert finding["evidence"] == feature_record
    assert feature_commit[:12] in str(finding["message"])
    assert "squash or rebase" in str(finding["message"])

    rerun = project_tool.run_reproduction(target, verify=True)
    assert rerun["status"] == "command-succeeded"
    reason = str(rerun["provenance"]["verification"]["reason"])
    assert feature_record in reason
    assert feature_commit[:12] in reason
    assert "squash or rebase" in reason

    # Even in non-strict audit with only .cache/runs/ records, a newer cached run on main must
    # not suppress the diagnostic for an older cached feature-branch run.
    Path(rerun["record"]).unlink()
    for durable in (target / "evidence/analysis/runs").glob("*.json"):
        durable.unlink()
    non_strict = _finding(target, "run-provenance", strict=False)
    assert feature_commit[:12] in str(non_strict["message"])
    assert "squash or rebase" in str(non_strict["message"])
