from __future__ import annotations

import pytest
from project_tool_test_support import (
    Path,  # noqa: F401
    _git_baseline,  # noqa: F401
    _project,  # noqa: F401
    _set_capabilities,  # noqa: F401
    hashlib,  # noqa: F401
    json,  # noqa: F401
    no_ci_push_base,  # noqa: F401
    project_tool,  # noqa: F401
    subprocess,  # noqa: F401
    yaml,  # noqa: F401
)


def test_audit_detects_ignored_raw_snapshot_mutation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    raw = target / "data/raw/source.bin"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"original")
    checksum = hashlib.sha256(raw.read_bytes()).hexdigest()
    sources = {
        "sources": {
            "source": {
                "title": "Source",
                "path": "data/raw/source.bin",
                "origin": "Provider archive",
                "provider": "Provider",
                "access_date": "2026-07-16",
                "version": "2026-07-16",
                "license": "Restricted",
                "raw_checksum": checksum,
                "sensitivity": "internal",
                "allowed_outputs": ["internal-analysis"],
                "redistribution": "prohibited",
                "citation": "Provider (2026)",
            }
        }
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")
    raw.write_bytes(b"mutated")
    result = project_tool.audit(target)
    assert any(
        item["check"] == "raw-checksum" and item["priority"] == "P0" for item in result["findings"]
    )


def test_provenance_allows_source_under_configured_external_raw_root(tmp_path: Path) -> None:
    target = _project(tmp_path)
    external = tmp_path / "external-data/raw"
    external.mkdir(parents=True)
    source = external / "source.bin"
    source.write_bytes(b"external raw source")
    (target / "data/raw").rmdir()
    (target / "data/raw").symlink_to(external, target_is_directory=True)
    (target / ".astack/local.toml").write_text(
        '[data]\nroot = "../external-data"\n', encoding="utf-8"
    )
    sources = {
        "sources": {
            "source": {
                "title": "External local source",
                "path": "data/raw/source.bin",
                "origin": "Provider archive",
                "provider": "Provider",
                "access_date": "2026-08-22",
                "version": "2026-08-22",
                "license": "Restricted",
                "raw_checksum": hashlib.sha256(source.read_bytes()).hexdigest(),
                "sensitivity": "internal",
                "allowed_outputs": ["internal-analysis"],
                "redistribution": "prohibited",
                "citation": "Provider (2026)",
            }
        }
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")

    result = project_tool.audit(target)
    checks = {item["check"] for item in result["findings"]}

    assert "source-path" not in checks
    assert "source-missing" not in checks
    assert "raw-checksum" not in checks


def test_audit_fails_for_missing_recorded_local_source(tmp_path: Path) -> None:
    target = _project(tmp_path)
    sources = {
        "sources": {
            "missing": {
                "title": "Missing source",
                "path": "data/raw/missing.bin",
                "origin": "Provider archive",
                "provider": "Provider",
                "access_date": "2026-07-16",
                "version": "2026-07-16",
                "license": "Restricted",
                "raw_checksum": "0" * 64,
                "sensitivity": "internal",
                "allowed_outputs": ["internal-analysis"],
                "redistribution": "prohibited",
                "citation": "Provider (2026)",
            }
        }
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")
    result = project_tool.audit(target)
    assert any(item["check"] == "source-missing" for item in result["findings"])


def test_directory_source_uses_verifiable_tree_checksum(tmp_path: Path) -> None:
    target = _project(tmp_path)
    source_dir = target / "data/raw/dataset"
    source_dir.mkdir(parents=True)
    (source_dir / "a.txt").write_text("a\n", encoding="utf-8")
    (source_dir / "b.txt").write_text("b\n", encoding="utf-8")
    checksum = project_tool._tree_sha256_v2(source_dir)
    sources = {
        "sources": {
            "dataset": {
                "title": "Dataset",
                "path": "data/raw/dataset",
                "origin": "Provider archive",
                "provider": "Provider",
                "access_date": "2026-07-16",
                "version": "2026-07-16",
                "license": "Restricted",
                "raw_checksum": f"sha256-tree-v2:{checksum}",
                "sensitivity": "internal",
                "allowed_outputs": ["internal-analysis"],
                "redistribution": "prohibited",
                "citation": "Provider (2026)",
            }
        }
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")
    result = project_tool.audit(target)
    assert not any(item["check"] == "raw-checksum" for item in result["findings"])


@pytest.mark.parametrize("field", ["acquisition", "retrieval"])
@pytest.mark.parametrize(
    "evidence", [None, "   ", "TBD", " UNKNOWN ", "Not Available", "TODO", "pending"]
)
def test_external_source_rejects_missing_or_placeholder_retrieval_evidence(
    tmp_path: Path, field: str, evidence: str | None
) -> None:
    target = _project(tmp_path)
    source: dict[str, object] = {
        "title": "External source",
        "path": "https://example.test/source.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "a" * 64,
        "sensitivity": "internal",
        "allowed_outputs": ["internal-analysis"],
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
        field: evidence,
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"external": source}}), encoding="utf-8"
    )

    result = project_tool.audit(target)

    assert any(item["check"] == "source-acquisition" for item in result["findings"])


def test_external_source_accepts_either_valid_procedure_field(tmp_path: Path) -> None:
    target = _project(tmp_path)
    source = {
        "title": "External source",
        "path": "https://example.test/source.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "a" * 64,
        "sensitivity": "internal",
        "allowed_outputs": ["internal-analysis"],
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
        "acquisition": "TBD",
        "retrieval": "Versioned retrieval script at scripts/fetch_source.py",
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"external": source}}), encoding="utf-8"
    )

    result = project_tool.audit(target)

    assert not any(item["check"] == "source-acquisition" for item in result["findings"])


def test_source_requires_machine_readable_allowed_outputs(tmp_path: Path) -> None:
    target = _project(tmp_path)
    source = {
        "title": "Source",
        "path": "https://example.test/source.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "a" * 64,
        "sensitivity": "internal",
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
        "retrieval": "Recorded retrieval procedure",
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"external": source}}), encoding="utf-8"
    )

    result = project_tool.audit(target)

    assert any(
        item["check"] == "source-fields" and "allowed_outputs" in item["evidence"]
        for item in result["findings"]
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("access_date", "YYYY-MM-DD"), ("provider", ["Provider"]), ("citation", True)],
)
def test_source_rejects_format_placeholders_and_non_text_scalars(
    tmp_path: Path, field: str, value: object
) -> None:
    target = _project(tmp_path)
    source: dict[str, object] = {
        "title": "Source",
        "path": "https://example.test/source.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "a" * 64,
        "sensitivity": "internal",
        "allowed_outputs": ["internal-analysis"],
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
        "retrieval": "Versioned retrieval procedure",
    }
    source[field] = value
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"external": source}}), encoding="utf-8"
    )

    result = project_tool.audit(target)

    assert any(
        item["check"] == "source-fields" and field in item["evidence"]
        for item in result["findings"]
    )


@pytest.mark.parametrize(
    "allowed_outputs", ["   ", "TBD", "unknown", ["Not Available"], ["TODO"], ["pending"]]
)
def test_source_rejects_placeholder_allowed_outputs(
    tmp_path: Path, allowed_outputs: object
) -> None:
    target = _project(tmp_path)
    source = {
        "title": "Source",
        "path": "https://example.test/source.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "a" * 64,
        "sensitivity": "internal",
        "allowed_outputs": allowed_outputs,
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
        "retrieval": "Recorded retrieval procedure",
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"external": source}}), encoding="utf-8"
    )

    result = project_tool.audit(target)

    assert any(
        item["check"] == "source-fields" and "allowed_outputs" in item["evidence"]
        for item in result["findings"]
    )


def test_v2_provenance_accepts_uncertainty_but_does_not_pass_it(tmp_path: Path) -> None:
    target = _project(tmp_path)
    state = {"status": "unknown"}
    sources = {
        "schema_version": 2,
        "sources": {
            "external": {
                "allowed_outputs": ["aggregated statistics"],
                "title": "External source",
                "path": "https://example.com/data",
                "origin": "https://example.com",
                "provider": "Example",
                "access_date": "2026-08-22",
                "version": "2026-08",
                "license": state,
                "sensitivity": {"status": "not_applicable", "reason": "Public aggregate"},
                "redistribution": state,
                "citation": state,
                "identity": {"status": "not_yet_verified"},
                "retrieval": "Download the immutable August 2026 snapshot.",
            }
        },
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")

    result = project_tool.audit(target)
    checks = {item["check"] for item in result["findings"]}

    assert "source-fields" not in checks
    assert "source-evidence-unresolved" in checks
    assert "source-checksum" in checks
    assert result["verdicts"]["computational_reproducibility"] == "fail"


def test_external_source_can_use_known_immutable_identity_without_checksum(tmp_path: Path) -> None:
    target = _project(tmp_path)

    def known(value: object) -> dict[str, object]:
        return {"status": "known", "value": value}

    sources = {
        "schema_version": 2,
        "sources": {
            "external": {
                "allowed_outputs": ["derived tables"],
                "title": "Versioned source",
                "path": "https://example.com/data",
                "origin": "https://example.com",
                "provider": "Example",
                "access_date": "2026-08-22",
                "version": "release-7",
                "license": known("CC-BY-4.0"),
                "sensitivity": {"status": "not_applicable", "reason": "Public data"},
                "redistribution": known("Allowed with attribution"),
                "citation": known("Example (2026)"),
                "identity": known({"method": "immutable_version", "identifier": "release-7"}),
                "retrieval": "Download release-7 from the provider archive.",
            }
        },
    }
    (target / "data/sources.yml").write_text(yaml.safe_dump(sources), encoding="utf-8")

    result = project_tool.audit(target)

    assert not any(item["check"] == "source-checksum" for item in result["findings"])
    assert not any(item["check"] == "source-evidence-unresolved" for item in result["findings"])


def test_external_source_cannot_mark_verifiable_identity_not_applicable(tmp_path: Path) -> None:
    target = _project(tmp_path)

    def known(value: object) -> dict[str, object]:
        return {"status": "known", "value": value}

    source = {
        "allowed_outputs": ["derived tables"],
        "title": "Unidentified source",
        "path": "https://example.com/data",
        "origin": "https://example.com",
        "provider": "Example",
        "access_date": "2026-08-22",
        "version": "release-7",
        "license": known("CC-BY-4.0"),
        "sensitivity": {"status": "not_applicable", "reason": "Public data"},
        "redistribution": known("Allowed"),
        "citation": known("Example (2026)"),
        "identity": {"status": "not_applicable", "reason": "Not recorded"},
        "retrieval": "Download release-7.",
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"schema_version": 2, "sources": {"external": source}}),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert any(item["check"] == "source-checksum" for item in result["findings"])


@pytest.mark.integration
def test_material_pipeline_reproduction_writes_local_run_provenance(tmp_path: Path) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace('stage = "exploratory"', 'stage = "material"')
        .replace("components = []", 'components = ["analysis"]')
        + (
            '\n[reproduction]\ncomponent = "analysis"\n'
            'command = ["python", "scripts/pipeline.py"]\nrandom_seed = 42\n'
            'outputs = ["data/processed/analysis/result.txt"]\n'
        ),
        encoding="utf-8",
    )
    (target / "scripts/pipeline.py").write_text(
        "from pathlib import Path\n"
        "Path('data/processed/analysis').mkdir(parents=True, exist_ok=True)\n"
        "Path('data/processed/analysis/result.txt').write_text('result\\n')\n",
        encoding="utf-8",
    )
    (target / "tests/test_pipeline.py").write_text(
        "def test_pipeline_contract():\n    assert True\n", encoding="utf-8"
    )
    justfile = target / "justfile"
    justfile.write_text(
        justfile.read_text(encoding="utf-8")
        + "\nreproduce:\n\tuv run --locked python .astack/workflow.py reproduce\n",
        encoding="utf-8",
    )
    _git_baseline(target)

    result = project_tool.run_reproduction(target)
    record_path = Path(result["record"])
    record = json.loads(record_path.read_text(encoding="utf-8"))

    assert record_path.is_relative_to(target / ".cache/runs/analysis")
    assert record["git_commit"]
    assert record["sources_manifest_fingerprint"]
    assert record["inputs"]["sha256"]
    assert record["config_fingerprint"]
    assert record["lockfile_fingerprint"]
    assert record["engine"] == "command"
    assert record["random_seed"] == 42
    assert record["workflow_version"]
    checks = {item["check"] for item in project_tool.audit(target)["findings"]}
    assert "reproduction-command" not in checks
    assert "reproduction-interface" not in checks
    assert "run-provenance" not in checks
    assert "analytical-tests" not in checks
    strict_checks = {item["check"] for item in project_tool.audit(target, strict=True)["findings"]}
    assert "run-provenance" in strict_checks
    promoted = project_tool.run_reproduction(target, promote=True)
    promoted_path = Path(promoted["promoted_record"])
    assert promoted_path.is_relative_to(target / "evidence/analysis/runs")
    subprocess.run(["git", "add", str(promoted_path)], cwd=target, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "Record promoted reproduction",
        ],
        cwd=target,
        check=True,
        capture_output=True,
    )
    strict_checks = {item["check"] for item in project_tool.audit(target, strict=True)["findings"]}
    assert "run-provenance" not in strict_checks
    assert not any(
        item["check"] == "run-provenance" for item in project_tool.audit(target)["findings"]
    )
    for local_record in (target / ".cache/runs/analysis").glob("*.json"):
        local_record.unlink()
    promoted_path.write_text("{}\n", encoding="utf-8")
    assert any(item["check"] == "run-provenance" for item in project_tool.audit(target)["findings"])


def test_reproduction_detects_same_metadata_raw_content_mutation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    raw = target / "data/raw/source.txt"
    raw.write_text("original\n", encoding="utf-8")
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace('stage = "exploratory"', 'stage = "material"')
        .replace("components = []", 'components = ["analysis"]')
        + '\n[reproduction]\ncomponent = "analysis"\n'
        'command = ["python", "scripts/pipeline.py"]\n'
        'outputs = ["data/processed/analysis/result.txt"]\n',
        encoding="utf-8",
    )
    (target / "scripts/pipeline.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "path = Path('data/raw/source.txt')\n"
        "metadata = path.stat()\n"
        "path.write_text('modified\\n')\n"
        "os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))\n",
        encoding="utf-8",
    )
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="raw input"):
        project_tool.run_reproduction(target)


def test_acquisition_rejects_rewriting_existing_raw_snapshot(tmp_path: Path) -> None:
    target = _project(tmp_path)
    existing = target / "data/raw/existing.txt"
    existing.write_text("original\n", encoding="utf-8")
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[acquisition]\ncommand = ["python", "scripts/acquire.py"]\n',
        encoding="utf-8",
    )
    (target / "scripts/acquire.py").write_text(
        "from pathlib import Path\nPath('data/raw/existing.txt').write_text('changed\\n')\n",
        encoding="utf-8",
    )
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="existing raw input"):
        project_tool.run_acquisition(target)

    assert existing.read_text(encoding="utf-8") == "original\n"


def test_reproduction_rejects_tracked_source_mutation(tmp_path: Path) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        .replace('stage = "exploratory"', 'stage = "material"')
        .replace("components = []", 'components = ["analysis"]')
        + '\n[reproduction]\ncomponent = "analysis"\ncommand = ["python", "scripts/pipeline.py"]\n'
        'outputs = ["data/processed/analysis/result.txt"]\n',
        encoding="utf-8",
    )
    (target / "scripts/pipeline.py").write_text(
        "from pathlib import Path\nPath('README.md').write_text('changed\\n')\n",
        encoding="utf-8",
    )
    _git_baseline(target)

    with pytest.raises(RuntimeError, match="prohibited worktree changes"):
        project_tool.run_reproduction(target)
    assert not list((target / "evidence/analysis/runs").glob("*.json"))


def test_nested_report_requires_provenance_and_durable_qa(tmp_path: Path) -> None:
    target = _project(tmp_path)
    report = target / "reports/nested/report.qmd"
    report.parent.mkdir(parents=True)
    report.write_text("# Nested report\n", encoding="utf-8")
    _set_capabilities(target, ["quarto"])
    result = project_tool.audit(target)
    checks = {item["check"] for item in result["findings"]}
    assert "source-coverage" in checks
    assert "report-qa" in checks


def test_raw_coverage_ignores_os_metadata(tmp_path: Path) -> None:
    target = _project(tmp_path)
    data = target / "data/raw/table.csv"
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text("a\n", encoding="utf-8")
    record = {
        "title": "Table",
        "path": "data/raw/table.csv",
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": "Restricted",
        "raw_checksum": "sha256:" + hashlib.sha256(data.read_bytes()).hexdigest(),
        "sensitivity": "internal",
        "allowed_outputs": ["internal-analysis"],
        "redistribution": "prohibited",
        "citation": "Provider (2026)",
    }
    (target / "data/sources.yml").write_text(
        yaml.safe_dump({"sources": {"table": record}}), encoding="utf-8"
    )
    # Browsing data/raw in Finder or Explorer leaves these behind; they are not sources.
    for name in (".DS_Store", "._table.csv", "Thumbs.db", "desktop.ini"):
        (target / "data/raw" / name).write_bytes(b"metadata")
    checks = {item["check"] for item in project_tool.audit(target)["findings"]}
    assert "raw-source-coverage" not in checks
    (target / "data/raw/other.csv").write_text("b\n", encoding="utf-8")
    checks = {item["check"] for item in project_tool.audit(target)["findings"]}
    assert "raw-source-coverage" in checks  # Real data must still be declared.


@pytest.mark.parametrize("version", ["[]", "{}", "true", "'2'", "2.0"])
def test_malformed_schema_version_is_a_finding(tmp_path: Path, version: str) -> None:
    target = _project(tmp_path)
    (target / "data/sources.yml").write_text(
        f"schema_version: {version}\nsources: {{}}\n", encoding="utf-8"
    )
    findings: list[project_tool.Finding] = []
    project_tool._check_sources(target, findings)
    assert [item.check for item in findings] == ["sources-schema-version"]


def test_non_string_source_ids_are_findings(tmp_path: Path) -> None:
    target = _project(tmp_path)
    (target / "data/sources.yml").write_text(
        "schema_version: 2\nsources:\n  1: {}\n  '': {}\n  x: {}\n", encoding="utf-8"
    )
    findings: list[project_tool.Finding] = []
    project_tool._check_sources(target, findings)
    by_check = {item.check: item for item in findings}
    assert by_check["source-id"].evidence == "'', 1"
    # Valid keys are still audited after the invalid ones are reported.
    assert by_check["source-fields"].evidence.startswith("x:")


def _v2_source_record(path: str, checksum: str, title: str = "Dataset") -> dict[str, object]:
    return {
        "title": title,
        "path": path,
        "origin": "Provider archive",
        "provider": "Provider",
        "access_date": "2026-07-16",
        "version": "2026-07-16",
        "license": {"status": "known", "value": "MIT"},
        "raw_checksum": checksum,
        "sensitivity": {"status": "known", "value": "public"},
        "allowed_outputs": ["internal-analysis"],
        "redistribution": {"status": "known", "value": "permitted"},
        "citation": {"status": "known", "value": "Provider (2026)"},
    }


def _chmod_tree(root: Path, *, writable: bool) -> None:
    entries = [root, *sorted(root.rglob("*"), reverse=True)]
    for entry in entries:
        if entry.is_symlink():
            continue
        if entry.is_dir():
            entry.chmod(0o755 if writable else 0o555)
        elif entry.is_file():
            entry.chmod(0o644 if writable else 0o444)


def _shared_raw_worktrees(
    tmp_path: Path, *, include_base_source: bool = True
) -> tuple[Path, Path, Path]:
    canonical = _project(tmp_path)
    raw_dir = canonical / "data/raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    sources: dict[str, object] = {}
    if include_base_source:
        base_file = raw_dir / "base.csv"
        base_file.write_text("id\n1\n", encoding="utf-8")
        digest = "sha256:" + hashlib.sha256(base_file.read_bytes()).hexdigest()
        sources["base"] = _v2_source_record("data/raw/base.csv", digest, title="Base")
    (canonical / "data/sources.yml").write_text(
        yaml.safe_dump({"schema_version": 2, "sources": sources}), encoding="utf-8"
    )
    _git_baseline(canonical)
    _chmod_tree(raw_dir, writable=False)

    wt_a = tmp_path / "wt-a"
    wt_b = tmp_path / "wt-b"
    subprocess.run(
        ["git", "worktree", "add", "-b", "branch-a", str(wt_a)],
        cwd=canonical,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "worktree", "add", "-b", "branch-b", str(wt_b)],
        cwd=canonical,
        check=True,
        capture_output=True,
    )
    project_tool.share_raw_inputs(wt_a, apply=True)
    project_tool.share_raw_inputs(wt_b, apply=True)
    return canonical, wt_a, wt_b


def test_shared_raw_source_declared_in_sibling_worktree_reports_p2_note(tmp_path: Path) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path)
    raw_dir = canonical / "data/raw"
    try:
        _chmod_tree(raw_dir, writable=True)
        extra = wt_a / "data/raw/extra.csv"
        extra.write_text("value\n2\n", encoding="utf-8")
        dataset_dir = wt_a / "data/raw/dataset"
        dataset_dir.mkdir()
        (dataset_dir / "part1.csv").write_text("a\n1\n", encoding="utf-8")
        (dataset_dir / "part2.csv").write_text("b\n2\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)

        base_data = yaml.safe_load((canonical / "data/sources.yml").read_text(encoding="utf-8"))
        a_sources = dict(base_data["sources"])
        a_sources["extra"] = _v2_source_record(
            "data/raw/extra.csv",
            "sha256:" + hashlib.sha256(extra.read_bytes()).hexdigest(),
            title="Extra",
        )
        a_sources["dataset"] = _v2_source_record(
            "data/raw/dataset",
            "sha256-tree-v2:" + project_tool._tree_sha256_v2(dataset_dir),
            title="Dataset",
        )
        (wt_a / "data/sources.yml").write_text(
            yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
        )

        a_findings: list[project_tool.Finding] = []
        project_tool._check_sources(wt_a, a_findings)
        assert a_findings == []

        for checkout in (wt_b, canonical):
            findings: list[project_tool.Finding] = []
            project_tool._check_sources(checkout, findings)
            assert len(findings) == 1
            note = findings[0]
            assert note.priority == "P2"
            assert note.area == "provenance"
            assert note.check == "raw-source-coverage-other-worktree"
            assert note.evidence == "other_worktree_count=3"
            assert note.sensitive is True
            # Full audit must not report blocking P0/P1 provenance findings.
            audit_result = project_tool.audit(checkout)
            blocking = [
                item
                for item in audit_result["findings"]
                if item["priority"] in {"P0", "P1"} and item["area"] == "provenance"
            ]
            assert blocking == []
    finally:
        _chmod_tree(raw_dir, writable=True)


def test_undeclared_shared_raw_file_still_blocks_all_worktrees(tmp_path: Path) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path)
    raw_dir = canonical / "data/raw"
    try:
        _chmod_tree(raw_dir, writable=True)
        extra = wt_a / "data/raw/extra.csv"
        extra.write_text("value\n2\n", encoding="utf-8")
        orphan = wt_a / "data/raw/orphan.csv"
        orphan.write_text("value\n99\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)

        base_data = yaml.safe_load((canonical / "data/sources.yml").read_text(encoding="utf-8"))
        a_sources = dict(base_data["sources"])
        a_sources["extra"] = _v2_source_record(
            "data/raw/extra.csv",
            "sha256:" + hashlib.sha256(extra.read_bytes()).hexdigest(),
            title="Extra",
        )
        (wt_a / "data/sources.yml").write_text(
            yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
        )

        for checkout, expect_other_note in ((wt_a, False), (wt_b, True), (canonical, True)):
            findings: list[project_tool.Finding] = []
            project_tool._check_sources(checkout, findings)
            by_check = {item.check: item for item in findings}
            assert "raw-source-coverage" in by_check
            assert by_check["raw-source-coverage"].priority == "P1"
            assert by_check["raw-source-coverage"].evidence == "uncovered_count=1"
            assert by_check["raw-source-coverage"].sensitive is True
            assert ("raw-source-coverage-other-worktree" in by_check) is expect_other_note
    finally:
        _chmod_tree(raw_dir, writable=True)


@pytest.mark.parametrize(
    "mode",
    [
        "wrong_checksum",
        "legacy_tree_v1",
        "malformed_yaml",
        "bad_schema_version",
        "symlinked_sources_yml",
        "locked_broken_git",
        "locked_copied_git",
    ],
)
def test_invalid_sibling_metadata_or_checksum_does_not_excuse_shared_raw_file(
    tmp_path: Path, mode: str
) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path)
    raw_dir = canonical / "data/raw"
    try:
        _chmod_tree(raw_dir, writable=True)
        if mode == "legacy_tree_v1":
            dataset = wt_a / "data/raw/legacy_dir"
            dataset.mkdir()
            (dataset / "part.csv").write_text("value\n2\n", encoding="utf-8")
            extra_path = "data/raw/legacy_dir"
            valid_digest = "sha256-tree-v1:" + project_tool._tree_sha256(dataset)
        else:
            extra = wt_a / "data/raw/extra.csv"
            extra.write_text("value\n2\n", encoding="utf-8")
            extra_path = "data/raw/extra.csv"
            valid_digest = "sha256:" + hashlib.sha256(extra.read_bytes()).hexdigest()
        _chmod_tree(raw_dir, writable=False)

        base_data = yaml.safe_load((canonical / "data/sources.yml").read_text(encoding="utf-8"))
        a_sources = dict(base_data["sources"])
        a_sources["extra"] = _v2_source_record(
            extra_path,
            "sha256:" + ("0" * 64) if mode == "wrong_checksum" else valid_digest,
            title="Extra",
        )

        sibling_sources_path = wt_a / "data/sources.yml"
        if mode == "malformed_yaml":
            sibling_sources_path.write_text(
                "schema_version: 2\nsources: [unclosed\n", encoding="utf-8"
            )
        elif mode == "bad_schema_version":
            sibling_sources_path.write_text(
                yaml.safe_dump({"schema_version": 99, "sources": a_sources}), encoding="utf-8"
            )
        elif mode == "symlinked_sources_yml":
            outside = tmp_path / "outside-sources.yml"
            outside.write_text(
                yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
            )
            sibling_sources_path.unlink()
            sibling_sources_path.symlink_to(outside)
        elif mode in {"locked_broken_git", "locked_copied_git"}:
            sibling_sources_path.write_text(
                yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
            )
            subprocess.run(
                ["git", "worktree", "lock", str(wt_a)],
                cwd=canonical,
                check=True,
                capture_output=True,
            )
            pointer = (
                (wt_b / ".git").read_text(encoding="utf-8")
                if mode == "locked_copied_git"
                else "gitdir: /nonexistent/worktree\n"
            )
            (wt_a / ".git").write_text(pointer, encoding="utf-8")
        else:
            sibling_sources_path.write_text(
                yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
            )

        findings: list[project_tool.Finding] = []
        project_tool._check_sources(wt_b, findings)
        by_check = {item.check: item for item in findings}
        assert "raw-source-coverage" in by_check
        assert by_check["raw-source-coverage"].priority == "P1"
        assert by_check["raw-source-coverage"].evidence == "uncovered_count=1"
        assert "raw-source-coverage-other-worktree" not in by_check
    finally:
        _chmod_tree(raw_dir, writable=True)


def test_empty_sources_branch_does_not_fail_source_coverage_for_sibling_raw_files(
    tmp_path: Path,
) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path, include_base_source=False)
    raw_dir = canonical / "data/raw"
    try:
        # Remove starter package modules so this checkout has no analytical code yet.
        for path in (wt_b / "src").rglob("*.py"):
            if path.name != "__init__.py":
                path.unlink()
        _chmod_tree(raw_dir, writable=True)
        first = wt_a / "data/raw/first.csv"
        first.write_text("value\n1\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)

        (wt_a / "data/sources.yml").write_text(
            yaml.safe_dump(
                {
                    "schema_version": 2,
                    "sources": {
                        "first": _v2_source_record(
                            "data/raw/first.csv",
                            "sha256:" + hashlib.sha256(first.read_bytes()).hexdigest(),
                            title="First",
                        )
                    },
                }
            ),
            encoding="utf-8",
        )

        findings: list[project_tool.Finding] = []
        project_tool._check_sources(wt_b, findings)
        assert [item.check for item in findings] == ["raw-source-coverage-other-worktree"]
        assert findings[0].priority == "P2"
        assert findings[0].evidence == "other_worktree_count=1"

        # Adding an undeclared file must still trigger blocking source-coverage P1.
        _chmod_tree(raw_dir, writable=True)
        (wt_a / "data/raw/orphan.csv").write_text("value\n2\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)
        findings_with_orphan: list[project_tool.Finding] = []
        project_tool._check_sources(wt_b, findings_with_orphan)
        by_check = {item.check: item for item in findings_with_orphan}
        assert by_check["source-coverage"].priority == "P1"
        assert by_check["source-coverage"].evidence == (
            "raw_files=1, analytical_code=0, notebooks=0, reports=0"
        )
        assert by_check["raw-source-coverage-other-worktree"].priority == "P2"
    finally:
        _chmod_tree(raw_dir, writable=True)


def test_non_shared_worktree_and_non_git_directory_fail_closed(tmp_path: Path) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path)
    raw_dir = canonical / "data/raw"
    try:
        _chmod_tree(raw_dir, writable=True)
        extra = wt_a / "data/raw/extra.csv"
        extra.write_text("value\n2\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)

        base_data = yaml.safe_load((canonical / "data/sources.yml").read_text(encoding="utf-8"))
        a_sources = dict(base_data["sources"])
        a_sources["extra"] = _v2_source_record(
            "data/raw/extra.csv",
            "sha256:" + hashlib.sha256(extra.read_bytes()).hexdigest(),
            title="Extra",
        )
        (wt_a / "data/sources.yml").write_text(
            yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
        )

        # Worktree C has its own unshared data/raw directory, not linked via share-raw.
        wt_c = tmp_path / "wt-c"
        subprocess.run(
            ["git", "worktree", "add", "-b", "branch-c", str(wt_c)],
            cwd=canonical,
            check=True,
            capture_output=True,
        )
        (wt_c / "data/raw").mkdir(parents=True, exist_ok=True)
        (wt_c / "data/raw/base.csv").write_text("id\n1\n", encoding="utf-8")
        (wt_c / "data/raw/extra.csv").write_text("value\n2\n", encoding="utf-8")

        c_findings: list[project_tool.Finding] = []
        project_tool._check_sources(wt_c, c_findings)
        c_by_check = {item.check: item for item in c_findings}
        assert c_by_check["raw-source-coverage"].priority == "P1"
        assert c_by_check["raw-source-coverage"].evidence == "uncovered_count=1"
        assert "raw-source-coverage-other-worktree" not in c_by_check

        # Non-Git project fails closed to normal P1 behavior.
        non_git_root = tmp_path / "non-git"
        non_git_root.mkdir()
        non_git = _project(non_git_root)
        (non_git / "data/raw").mkdir(parents=True, exist_ok=True)
        base_file = non_git / "data/raw/base.csv"
        base_file.write_text("id\n1\n", encoding="utf-8")
        (non_git / "data/raw/orphan.csv").write_text("x\n2\n", encoding="utf-8")
        (non_git / "data/sources.yml").write_text(
            yaml.safe_dump(
                {
                    "schema_version": 2,
                    "sources": {
                        "base": _v2_source_record(
                            "data/raw/base.csv",
                            "sha256:" + hashlib.sha256(base_file.read_bytes()).hexdigest(),
                        )
                    },
                }
            ),
            encoding="utf-8",
        )
        ng_findings: list[project_tool.Finding] = []
        project_tool._check_sources(non_git, ng_findings)
        ng_by_check = {item.check: item for item in ng_findings}
        assert ng_by_check["raw-source-coverage"].priority == "P1"
        assert ng_by_check["raw-source-coverage"].evidence == "uncovered_count=1"
        assert "raw-source-coverage-other-worktree" not in ng_by_check

        # An unregistered directory with a copied `.git` pointer fails closed too.
        spoof_root = tmp_path / "spoof-parent"
        spoof_root.mkdir()
        spoof = _project(spoof_root)
        (spoof / ".git").write_text((wt_b / ".git").read_text(encoding="utf-8"), encoding="utf-8")
        (spoof / "data/raw").rmdir()
        (spoof / "data/raw").symlink_to(raw_dir.resolve(), target_is_directory=True)
        (spoof / "data/sources.yml").write_text(
            (canonical / "data/sources.yml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        spoof_findings: list[project_tool.Finding] = []
        project_tool._check_sources(spoof, spoof_findings)
        spoof_by_check = {item.check: item for item in spoof_findings}
        assert spoof_by_check["raw-source-coverage"].priority == "P1"
        assert spoof_by_check["raw-source-coverage"].evidence == "uncovered_count=1"
        assert "raw-source-coverage-other-worktree" not in spoof_by_check
    finally:
        _chmod_tree(raw_dir, writable=True)


def test_removed_sibling_worktree_turns_orphaned_raw_file_into_p1(tmp_path: Path) -> None:
    canonical, wt_a, wt_b = _shared_raw_worktrees(tmp_path)
    raw_dir = canonical / "data/raw"
    try:
        _chmod_tree(raw_dir, writable=True)
        extra = wt_a / "data/raw/extra.csv"
        extra.write_text("value\n2\n", encoding="utf-8")
        _chmod_tree(raw_dir, writable=False)

        base_data = yaml.safe_load((canonical / "data/sources.yml").read_text(encoding="utf-8"))
        a_sources = dict(base_data["sources"])
        a_sources["extra"] = _v2_source_record(
            "data/raw/extra.csv",
            "sha256:" + hashlib.sha256(extra.read_bytes()).hexdigest(),
            title="Extra",
        )
        (wt_a / "data/sources.yml").write_text(
            yaml.safe_dump({"schema_version": 2, "sources": a_sources}), encoding="utf-8"
        )

        before: list[project_tool.Finding] = []
        project_tool._check_sources(wt_b, before)
        assert [item.check for item in before] == ["raw-source-coverage-other-worktree"]

        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_a)],
            cwd=canonical,
            check=True,
            capture_output=True,
        )

        for checkout in (wt_b, canonical):
            after: list[project_tool.Finding] = []
            project_tool._check_sources(checkout, after)
            by_check = {item.check: item for item in after}
            assert by_check["raw-source-coverage"].priority == "P1"
            assert by_check["raw-source-coverage"].evidence == "uncovered_count=1"
            assert "raw-source-coverage-other-worktree" not in by_check
    finally:
        _chmod_tree(raw_dir, writable=True)
