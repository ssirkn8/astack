from __future__ import annotations

import pytest
from project_tool_test_support import (
    Path,  # noqa: F401
    _append_validation,  # noqa: F401
    _git_baseline,  # noqa: F401
    _project,  # noqa: F401
    _set_capabilities,  # noqa: F401
    no_ci_push_base,  # noqa: F401
    project_tool,  # noqa: F401
    subprocess,  # noqa: F401
    sys,  # noqa: F401
)


def test_validation_tiers_are_optional_for_existing_projects(tmp_path: Path) -> None:
    target = _project(tmp_path)

    result = project_tool.audit(target)

    assert not any(item["check"] == "validation-config" for item in result["findings"])
    with pytest.raises(RuntimeError, match="not configured"):
        project_tool.run_validation(target, "verify")


def test_validation_config_rejects_non_command_arrays(tmp_path: Path) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "[validation]\n", '[validation]\nverify = ["uv", "run", "pytest"]\n', 1
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "validation-config")
    assert finding["priority"] == "P1"
    with pytest.raises(RuntimeError, match="Invalid validation configuration"):
        project_tool.run_validation(target, "verify")


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ([sys.executable, "-c", "raise SystemExit(2)"], "validation failed"),
        (["missing-validation-executable"], "is unavailable"),
    ],
)
def test_validation_failures_are_not_passes(
    tmp_path: Path, command: list[str], message: str
) -> None:
    target = _project(tmp_path)
    _append_validation(target, "verify", [command])

    with pytest.raises(RuntimeError, match=message):
        project_tool.run_validation(target, "verify")


@pytest.mark.parametrize(
    ("path", "lifecycle", "component"),
    [
        ("data/raw/source.csv", "raw", None),
        ("data/manual/corrections.csv", "manual", None),
        ("data/interim/exposure/joined.parquet", "interim", "exposure"),
        ("data/processed/model/final.parquet", "processed", "model"),
        ("artifacts/model/diagnostic.tif", "artifact", "model"),
        ("evidence/model/qa.json", "evidence", "model"),
        ("reports/figures/model/map.png", "figure", "model"),
        ("reports/tables/model/results.csv", "table", "model"),
        ("scratch/notes.txt", "scratch", None),
    ],
)
def test_output_path_classification(path: str, lifecycle: str, component: str | None) -> None:
    result = project_tool._classify_output_path(path)

    assert result == {"lifecycle": lifecycle, "component": component, "problem": None}


def test_component_layout_audit_flags_legacy_unscoped_and_undeclared_outputs(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("components = []", 'components = ["model"]'),
        encoding="utf-8",
    )
    (target / "reports/qa").mkdir(parents=True)
    (target / "reports/qa/run.json").write_text("{}\n", encoding="utf-8")
    (target / "artifacts/result.json").write_text("{}\n", encoding="utf-8")
    (target / "evidence/unknown").mkdir(parents=True)
    (target / "evidence/unknown/check.json").write_text("{}\n", encoding="utf-8")

    findings = project_tool.audit(target)["findings"]
    checks = {item["check"] for item in findings}

    assert "legacy-output-path" in checks
    assert "component-output-path" in checks
    assert "undeclared-component" in checks
    assert all(
        item["priority"] == "P1"
        for item in findings
        if item["check"]
        in checks
        & {
            "legacy-output-path",
            "component-output-path",
            "undeclared-component",
        }
    )


@pytest.mark.parametrize(
    "declared",
    [
        "evidence/scientific-outputs.yml",
        "./evidence/scientific-outputs.yml",
        "evidence//scientific-outputs.yml",
    ],
)
def test_declared_scientific_output_evidence_file_is_not_a_misplaced_output(
    tmp_path: Path, declared: str
) -> None:
    # docs/scientific-outputs.md puts the registry's evidence file at evidence/<name>.yml.
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[scientific_outputs]\npath = "docs/scientific-outputs.yml"\n'
        + f'evidence_path = "{declared}"\n',
        encoding="utf-8",
    )
    (target / "evidence").mkdir(exist_ok=True)
    (target / "evidence/scientific-outputs.yml").write_text("schema_version: 2\n", "utf-8")
    (target / "evidence/stray.yml").write_text("{}\n", encoding="utf-8")
    (target / "evidence/unknown").mkdir()
    (target / "evidence/unknown/check.json").write_text("{}\n", encoding="utf-8")

    findings = project_tool.audit(target)["findings"]
    flagged = {item["evidence"] for item in findings if item["check"] == "component-output-path"}

    assert "evidence/scientific-outputs.yml" not in flagged
    assert "evidence/stray.yml" in flagged  # Only the declared file is exempt.
    # The exemption must not disturb the declared-component check.
    assert any(item["check"] == "undeclared-component" for item in findings)


def test_component_layout_audit_rejects_machine_outputs_in_nested_reports(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    config = target / ".astack/project.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("components = []", 'components = ["model"]'),
        encoding="utf-8",
    )
    paths = [
        "reports/figures/model/diagnostic.npy",
        "reports/tables/model/results.parquet",
    ]
    for relative in paths:
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"machine output")

    machine_outputs = [
        item
        for item in project_tool.audit(target)["findings"]
        if item["check"] == "machine-output-in-reports"
    ]

    assert {item["evidence"] for item in machine_outputs} == set(paths)
    assert all(item["priority"] == "P1" for item in machine_outputs)


def test_missing_ci_is_not_a_reproducibility_pass(tmp_path: Path) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").unlink()
    result = project_tool.audit(target)
    assert result["verdicts"]["computational_reproducibility"] != "pass"


@pytest.mark.parametrize(
    "justfile",
    [
        (
            "# ship-ready:\n"
            "# uv run python .astack/workflow.py audit --run-tools --strict\n"
            "ship-ready:\n\t@echo not-an-audit\n"
        ),
        ("ship-ready: check\n\t# uv run python .astack/workflow.py audit --run-tools --strict\n"),
        "ship-ready:\n\tuv run python .astack/workflow.py audit --run-tools\n",
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict || true\n"
        ),
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict "
            "| tee audit.txt\n"
        ),
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict; true\n"
        ),
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict && true\n"
        ),
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict $(true)\n"
        ),
        (
            "ship-ready:\n"
            "\tuv run python .astack/workflow.py audit --format text --run-tools --strict `true`\n"
        ),
    ],
)
def test_structure_audit_requires_direct_strict_ship_ready_recipe(
    tmp_path: Path, justfile: str
) -> None:
    target = _project(tmp_path)
    (target / "justfile").write_text(justfile, encoding="utf-8")

    result = project_tool.audit(target)

    assert any(item["check"] == "ship-ready" for item in result["findings"])


_STRICT = "uv run --locked python .astack/workflow.py audit --format text --run-tools --strict"


@pytest.mark.parametrize(
    "recipe",
    [
        # Projects created before ship-ready took an analysis keep their recipe.
        f"ship-ready:\n\t{_STRICT}\n",
        f'ship-ready analysis="":\n\t{_STRICT} --analysis {{{{quote(analysis)}}}}\n',
    ],
)
def test_ship_ready_recipe_may_take_an_analysis(recipe: str) -> None:
    assert project_tool._ship_ready_runs_strict_audit(recipe)


@pytest.mark.parametrize(
    "recipe",
    [
        # Free-form arguments could add `--ci` and turn the strict audit into limited CI.
        f"ship-ready *args:\n\t{_STRICT} {{{{args}}}}\n",
        f'ship-ready analysis="":\n\t{_STRICT} --analysis {{{{analysis}}}} --ci\n',
        # Taking an analysis but not passing it would silently audit the whole project.
        f'ship-ready analysis="":\n\t{_STRICT}\n',
        f"ship-ready:\n\t{_STRICT} --analysis {{{{quote(analysis)}}}}\n",
        # Shell quotes around quote() undo it, so a key like `" ; exit 0 #` could run code.
        f'ship-ready analysis="":\n\t{_STRICT} --analysis "{{{{quote(analysis)}}}}"\n',
        f"ship-ready analysis=\"\":\n\t{_STRICT} --analysis '{{{{quote(analysis)}}}}'\n",
        f'ship-ready analysis="":\n\t{_STRICT} --analysis {{{{analysis}}}}\n',
    ],
)
def test_ship_ready_recipe_rejects_free_form_arguments(recipe: str) -> None:
    assert not project_tool._ship_ready_runs_strict_audit(recipe)


def test_structure_audit_accepts_generated_strict_ship_ready_recipe(tmp_path: Path) -> None:
    target = _project(tmp_path)
    text = (target / "justfile").read_text(encoding="utf-8")
    assert project_tool._ship_ready_runs_strict_audit(text)
    result = project_tool.audit(target)
    assert not any(item["check"] == "ship-ready" for item in result["findings"])


@pytest.mark.parametrize(
    "workflow",
    [
        "on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: just check\n",
        (
            "# - run: just ship-ready\n"
            "on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: just check\n"
        ),
        (
            "on:\n  pull_request:\njobs:\n  check:\n    steps:\n"
            "      - if: false\n        run: just ship-ready\n"
        ),
        (
            "on:\n  pull_request:\njobs:\n  check:\n    steps:\n"
            "      - continue-on-error: true\n        run: just ship-ready\n"
        ),
        (
            "on:\n  pull_request:\njobs:\n  check:\n    if: false\n"
            "    steps:\n      - run: just ship-ready\n"
        ),
        (
            "on:\n  pull_request:\njobs:\n  check:\n    continue-on-error: true\n"
            "    steps:\n      - run: just ship-ready\n"
        ),
    ],
)
def test_structure_audit_requires_active_ci_ship_ready_step(tmp_path: Path, workflow: str) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(workflow, encoding="utf-8")

    result = project_tool.audit(target)

    assert any(item["check"] == "ci-ship-ready" for item in result["findings"])


def test_structure_audit_accepts_active_ci_ship_ready_without_comment(tmp_path: Path) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(
        "on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: just ship-ready\n",
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert not any(item["check"] == "ci-ship-ready" for item in result["findings"])


_DRAFT_PR_TYPES = "types: [opened, synchronize, reopened, ready_for_review]"


@pytest.mark.parametrize(
    ("trigger", "condition"),
    [
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\n    branches: [main]",
            "github.event_name != 'pull_request' || !github.event.pull_request.draft",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            "${{ github.event_name != 'pull_request' || !github.event.pull_request.draft }}",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            "github.event_name   !=   'pull_request'   ||   ! github.event.pull_request.draft",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            "github.event_name != 'pull_request' || github.event.pull_request.draft == false",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            "${{ false == github.event.pull_request.draft"
            " || 'pull_request' != github.event_name }}",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            "(github.event_name != 'pull_request') || (!(github.event.pull_request.draft))",
        ),
        (
            f"pull_request_target:\n    {_DRAFT_PR_TYPES}\n  push:",
            "github.event_name != 'pull_request_target' || !github.event.pull_request.draft",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n"
            f"  pull_request_target:\n    {_DRAFT_PR_TYPES}\n  push:",
            "github.event_name != 'pull_request' && github.event_name != 'pull_request_target'"
            " || github.event.pull_request.draft == false",
        ),
        (
            f"pull_request:\n    {_DRAFT_PR_TYPES}\n  push:",
            ">-\n      github.event_name != 'pull_request' ||\n"
            "      !github.event.pull_request.draft",
        ),
    ],
)
def test_workflow_steps_allows_draft_pr_skip_job_if(trigger: str, condition: str) -> None:
    workflow = (
        f"on:\n  {trigger}\n"
        f"jobs:\n  check:\n    if: {condition}\n"
        "    steps:\n      - run: just ci-check\n"
    )
    parsed = project_tool._workflow_steps(workflow)
    assert parsed is not None
    assert parsed[1] == [("just ci-check", True)]


@pytest.mark.parametrize(
    "workflow",
    [
        # Default PR trigger omits ready_for_review, so marking a draft ready would not run CI.
        (
            "on:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  check:\n"
            "    if: github.event_name != 'pull_request' || !github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        # Setting only ready_for_review drops opened/synchronize/reopened defaults.
        (
            "on:\n  pull_request:\n    types: [ready_for_review]\n  push:\njobs:\n  check:\n"
            "    if: github.event_name != 'pull_request' || !github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        # Dual guard still rejects if pull_request_target lacks ready_for_review.
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  pull_request_target:\n  push:\n"
            "jobs:\n  check:\n"
            "    if: github.event_name != 'pull_request'"
            " && github.event_name != 'pull_request_target'"
            " || !github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            "on:\n  pull_request:\n  push:\njobs:\n  check:\n"
            "    if: github.ref == 'refs/heads/main'\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: github.event.pull_request.draft == false\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            '    if: "!github.event.pull_request.draft"\n'
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: github.event_name != 'push' || !github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request_target:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: github.event_name == 'push' || github.event.pull_request.draft == false\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: github.event_name != 'pull_request' && !github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: github.event_name != 'pull_request' || github.event.pull_request.draft\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: always()\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: failure()\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: always() && (github.event_name != 'pull_request'"
            " || !github.event.pull_request.draft)\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: ${{ github.event_name != 'pull_request' }}"
            " || ${{ !github.event.pull_request.draft }}\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if: true\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    if:\n"
            "    steps:\n      - run: just ci-check\n"
        ),
        (
            f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\njobs:\n  check:\n"
            "    steps:\n"
            "      - if: github.event_name != 'pull_request' || !github.event.pull_request.draft\n"
            "        run: just ci-check\n"
        ),
    ],
)
def test_workflow_steps_rejects_unsafe_or_incomplete_draft_pr_if(workflow: str) -> None:
    parsed = project_tool._workflow_steps(workflow)
    assert parsed is not None
    assert parsed[1] == [("just ci-check", False)]


@pytest.mark.parametrize(
    ("triggers", "condition", "active"),
    [
        (
            "[pull_request, push]",
            "github.event_name != 'pull_request' || !github.event.repository.private",
            True,
        ),
        (
            "[pull_request, push]",
            "${{ github.event_name != 'pull_request' || !github.event.repository.private }}",
            True,
        ),
        (
            "{pull_request: , push: {branches: [main]}}",
            "github.event_name != 'pull_request' || !github.event.repository.private",
            True,
        ),
        # Without a run after merges to main, a private repository would never run the check.
        (
            "{pull_request: , push: {tags: ['v*']}}",
            "github.event_name != 'pull_request' || !github.event.repository.private",
            False,
        ),
        (
            "{pull_request: , push: {branches: [main, '!main']}}",
            "github.event_name != 'pull_request' || !github.event.repository.private",
            False,
        ),
        (
            "[pull_request]",
            "github.event_name != 'pull_request' || !github.event.repository.private",
            False,
        ),
        # This also skips the push run in a private repository.
        ("[pull_request, push]", "${{ !github.event.repository.private }}", False),
    ],
)
def test_workflow_steps_accepts_only_private_pr_skip_that_still_runs_on_main(
    triggers: str, condition: str, active: bool
) -> None:
    parsed = project_tool._workflow_steps(
        f"on: {triggers}\njobs:\n  check:\n    if: {condition}\n"
        "    steps:\n      - run: just ci-check\n"
    )
    assert parsed is not None
    assert parsed[1] == [("just ci-check", active)]


def test_structure_audit_enforces_draft_pr_skip_triggers_and_guards(tmp_path: Path) -> None:
    target = _project(tmp_path)
    checks = target / ".github/workflows/checks.yml"

    # Documented workflow with ready_for_review passes strict CI audit.
    checks.write_text(
        f"on:\n  pull_request:\n    {_DRAFT_PR_TYPES}\n  push:\n    branches: [main]\n"
        "jobs:\n  check:\n"
        "    if: github.event_name != 'pull_request' || !github.event.pull_request.draft\n"
        "    steps:\n      - run: just ci-check\n",
        encoding="utf-8",
    )
    assert not any(
        item["check"] == "ci-ship-ready" for item in project_tool.audit(target)["findings"]
    )

    # Starter default triggers lack ready_for_review and must fail strict CI audit.
    checks.write_text(
        "on:\n  pull_request:\n  push:\n    branches: [main]\n"
        "jobs:\n  check:\n"
        "    if: github.event_name != 'pull_request' || !github.event.pull_request.draft\n"
        "    steps:\n      - run: just ci-check\n",
        encoding="utf-8",
    )
    assert any(item["check"] == "ci-ship-ready" for item in project_tool.audit(target)["findings"])


def test_structure_audit_does_not_use_unrelated_scheduled_ship_ready_workflow(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").unlink()
    (target / ".github/workflows/scheduled.yml").write_text(
        (
            "on:\n  schedule:\n    - cron: '0 0 * * *'\n"
            "jobs:\n  check:\n    steps:\n      - run: just ship-ready\n"
        ),
        encoding="utf-8",
    )
    (target / ".github/workflows/pull-request.yml").write_text(
        "on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: just check\n",
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert any(item["check"] == "ci-ship-ready" for item in result["findings"])
    finding = next(item for item in result["findings"] if item["check"] == "ci-ship-ready")
    assert "pull-request.yml" in finding["evidence"]


@pytest.mark.parametrize(
    "jobs",
    [
        "jobs:\n  check:\n    steps: []\n",
        "jobs:\n  check:\n    steps:\n      - uses: actions/checkout@v4\n",
    ],
)
def test_structure_audit_requires_applicable_validation_workflow(tmp_path: Path, jobs: str) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(
        "on:\n  pull_request:\n" + jobs,
        encoding="utf-8",
    )
    (target / ".github/workflows/scheduled.yml").write_text(
        (
            "on:\n  schedule:\n    - cron: '0 0 * * *'\n"
            "jobs:\n  check:\n    steps:\n      - run: just ship-ready\n"
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert any(item["check"] == "ci-ship-ready" for item in result["findings"])


@pytest.mark.parametrize("validation_step", ["just ci-check", "just ship-ready"])
def test_structure_audit_allows_extra_pr_workflow_with_valid_validation_workflow(
    tmp_path: Path, validation_step: str
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(
        f"on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: {validation_step}\n",
        encoding="utf-8",
    )
    (target / ".github/workflows/pr-title.yml").write_text(
        (
            "on:\n  pull_request:\n    types: [opened, edited, synchronize, reopened]\n"
            'jobs:\n  title:\n    steps:\n      - run: echo "$PR_TITLE"\n'
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert not any(item["check"] == "ci-ship-ready" for item in result["findings"])


def test_scaffolded_project_passes_strict_ci_audit_with_checks_and_pr_title_workflows(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    assert (target / ".github/workflows/checks.yml").is_file()
    assert (target / ".github/workflows/pr-title.yml").is_file()
    (target / "justfile").write_text(
        f'check:\n\t"{sys.executable}" -c "pass"\n\n'
        f'integration:\n\t"{sys.executable}" -c "pass"\n\n'
        "ship-ready:\n\tuv run --locked python .astack/workflow.py "
        "audit --format text --run-tools --strict\n\n"
        "ci-check:\n\tuv run --locked python .astack/workflow.py "
        "audit --format text --run-tools --strict --ci\n",
        encoding="utf-8",
    )
    _git_baseline(target)

    result = project_tool.audit(target, strict=True, run_tools=True, ci=True)

    blocking = [item for item in result["findings"] if item["priority"] in {"P0", "P1"}]
    assert not blocking, blocking
    assert result["verdicts"]["workflow_conformance"] == "pass"
    assert result["ci_validation"]["status"] == "pass"
    assert not any(
        item["check"] in {"ci-ship-ready", "ci-workflow-parse"} for item in result["findings"]
    )


def test_structure_audit_rejects_extra_workflow_without_valid_validation_workflow(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").unlink()
    (target / ".github/workflows/pr-title.yml").write_text(
        (
            "on:\n  pull_request:\n    types: [opened, edited, synchronize, reopened]\n"
            'jobs:\n  title:\n    steps:\n      - run: echo "$PR_TITLE"\n'
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "ci-ship-ready")
    assert finding["priority"] == "P1"
    assert "pr-title.yml" in finding["evidence"]


@pytest.mark.parametrize(
    "validation_workflow",
    [
        (
            "on:\n  pull_request:\njobs:\n  check:\n    steps:\n"
            "      - if: false\n        run: just ship-ready\n"
        ),
        (
            "on:\n  pull_request:\njobs:\n  check:\n    continue-on-error: true\n"
            "    steps:\n      - run: just ci-check\n"
        ),
    ],
)
def test_structure_audit_does_not_count_inactive_validation_step_with_extra_workflow(
    tmp_path: Path, validation_workflow: str
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(validation_workflow, encoding="utf-8")
    (target / ".github/workflows/pr-title.yml").write_text(
        'on:\n  pull_request:\njobs:\n  title:\n    steps:\n      - run: echo "$PR_TITLE"\n',
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "ci-ship-ready")
    assert finding["priority"] == "P1"


def test_structure_audit_rejects_unparseable_extra_workflow_alongside_valid_workflow(
    tmp_path: Path,
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/pr-title.yml").write_text("on: [pull_request\n", encoding="utf-8")

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "ci-workflow-parse")
    assert finding["priority"] == "P1"
    assert "pr-title.yml" in finding["evidence"]


def test_structure_audit_keeps_local_only_hint_with_extra_workflow(tmp_path: Path) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(
        "on:\n  pull_request:\njobs:\n  check:\n    steps:\n      - run: just ship-ready\n",
        encoding="utf-8",
    )
    (target / ".github/workflows/pr-title.yml").write_text(
        'on:\n  pull_request:\njobs:\n  title:\n    steps:\n      - run: echo "$PR_TITLE"\n',
        encoding="utf-8",
    )
    (target / "data/sources.yml").write_text(
        (
            "schema_version: 2\n"
            "sources:\n"
            "  raw_snapshot:\n"
            "    title: Raw\n"
            "    path: data/raw/sample.csv\n"
            "    origin: Local\n"
            "    provider: Local\n"
            "    access_date: '2026-11-03'\n"
            "    version: v1\n"
            "    license: Internal\n"
            f"    raw_checksum: {'a' * 64}\n"
            "    sensitivity: private\n"
            "    allowed_outputs: [aggregate]\n"
            "    redistribution: prohibited\n"
            "    citation: Local (2026)\n"
            "    availability: local_only\n"
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert not any(item["check"] == "ci-ship-ready" for item in result["findings"])
    hint = next(item for item in result["findings"] if item["check"] == "ci-local-sources-hint")
    assert hint["priority"] == "P2"
    assert hint["evidence"] == ".github/workflows/checks.yml"


@pytest.mark.parametrize(
    "workflow",
    [
        ("on:\n  pull_request_target:\njobs:\n  check:\n    steps:\n      - run: just check\n"),
        "on: [pull_request]\njobs:\n  check:\n    steps:\n      - run: make verify\n",
    ],
)
def test_structure_audit_classifies_additional_validation_forms(
    tmp_path: Path, workflow: str
) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").unlink()
    (target / ".github/workflows/custom.yml").write_text(workflow, encoding="utf-8")

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "ci-ship-ready")
    assert "custom.yml" in finding["evidence"]


def test_structure_audit_ignores_run_keys_outside_job_steps(tmp_path: Path) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").write_text(
        (
            "on:\n  pull_request:\nenv:\n  run: just ship-ready\n"
            "jobs:\n  check:\n    steps:\n      - uses: actions/checkout@v4\n"
        ),
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    assert any(item["check"] == "ci-ship-ready" for item in result["findings"])


@pytest.mark.parametrize(
    "jobs",
    [
        "jobs:\n  custom:\n    steps:\n      - run: uv run --locked pytest\n",
        "jobs:\n  custom:\n    uses: owner/repository/.github/workflows/check.yml@main\n",
    ],
)
def test_single_relevant_workflow_requires_the_strict_gate(tmp_path: Path, jobs: str) -> None:
    target = _project(tmp_path)
    (target / ".github/workflows/checks.yml").unlink()
    (target / ".github/workflows/custom.yml").write_text(
        "on: pull_request\n" + jobs,
        encoding="utf-8",
    )

    result = project_tool.audit(target)

    finding = next(item for item in result["findings"] if item["check"] == "ci-ship-ready")
    assert "custom.yml" in finding["evidence"]


def test_strict_readiness_rejects_failed_release_verdict() -> None:
    result = {
        "verdicts": {
            "workflow_conformance": "pass",
            "computational_reproducibility": "pass",
            "release_readiness": "fail",
        }
    }
    assert not project_tool._strict_ready(result)


def test_skipped_configured_tool_is_not_a_pass(tmp_path: Path) -> None:
    target = _project(tmp_path)
    subprocess.run(["git", "init", "-b", "main"], cwd=target, check=True, capture_output=True)
    (target / "dvc.yaml").write_text("stages: {}\n", encoding="utf-8")
    (target / ".dvc").mkdir()
    (target / ".dvc/config").write_text("[core]\n", encoding="utf-8")
    _set_capabilities(target, ["dvc"])
    subprocess.run(["git", "add", "."], cwd=target, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "baseline",
        ],
        cwd=target,
        check=True,
        capture_output=True,
    )
    result = project_tool.audit(target)
    assert result["verdicts"]["computational_reproducibility"] == "not-assessed"


def test_run_tools_checks_software_and_optional_capabilities(tmp_path: Path, monkeypatch) -> None:
    target = _project(tmp_path)
    (target / "dvc.yaml").write_text("stages: {}\n", encoding="utf-8")
    (target / ".dvc").mkdir()
    (target / ".dvc/config").write_text("[core]\n", encoding="utf-8")
    (target / "reports/report.qmd").parent.mkdir(parents=True, exist_ok=True)
    (target / "reports/report.qmd").write_text("# Report\n", encoding="utf-8")
    (target / "notebooks/analysis.py").parent.mkdir(parents=True, exist_ok=True)
    (target / "notebooks/analysis.py").write_text("print('ok')\n", encoding="utf-8")
    _set_capabilities(target, ["dvc", "marimo", "quarto"])
    _git_baseline(target)
    monkeypatch.setenv("ASTACK_DVC_CACHE_ROOT", str(tmp_path / "dvc-cache"))
    monkeypatch.delenv("DVC_SITE_CACHE_DIR", raising=False)
    calls: list[list[str]] = []

    def fake_run(
        args: list[str], *, cwd: Path, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(project_tool, "_run", fake_run)
    result = project_tool.audit(target, run_tools=True)
    assert ["just", "check"] in calls
    assert ["just", "integration"] in calls
    assert ["uv", "run", "--locked", "dvc", "status"] in calls
    assert ["uv", "run", "--locked", "dvc", "repro", "--dry", "--allow-missing"] in calls
    assert ["quarto", "render", "reports/report.qmd"] in calls
    assert ["uv", "run", "--locked", "marimo", "check", "notebooks/analysis.py"] in calls
    session = result["validation_session"]
    assert session["invocation_counts"]["check"] == 1
    assert session["invocation_counts"]["integration"] == 1
    assert session["invocation_counts"]["strict-audit"] == 1
    assert session["configured_capabilities"] == ["dvc", "marimo", "quarto"]


def test_downstream_audit_does_not_fail_on_default_stage_budgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    target = _project(tmp_path)
    _git_baseline(target)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def slow_integration(
        args: list[str], *, cwd: Path, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        if args == ["just", "integration"]:
            now[0] += 500.0
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(project_tool, "_run", slow_integration)
    result = project_tool.audit(target, run_tools=True)

    checks = {finding["check"] for finding in result["findings"]}
    assert "software-runtime" not in checks
    assert "complete-budget" not in checks
    assert result["verdicts"]["software_checks"] == "pass"
    session = result["validation_session"]
    assert session["complete_budget_seconds"] is None
    integration = next(stage for stage in session["stages"] if stage["name"] == "integration")
    assert integration["status"] == "passed"
    assert integration["duration_seconds"] == 500.0


def test_downstream_audit_reports_configured_stage_budget_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import time

    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8") + "\n[validation.budgets]\nintegration = 10\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def slow_integration(
        args: list[str], *, cwd: Path, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        if args == ["just", "integration"]:
            now[0] += 15.0
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(project_tool, "_run", slow_integration)
    result = project_tool.audit(target, run_tools=True)
    captured = capsys.readouterr()

    runtime_findings = [f for f in result["findings"] if f["check"] == "software-runtime"]
    assert len(runtime_findings) == 1
    assert (
        runtime_findings[0]["message"] == "A configured validation stage exceeded its time budget."
    )
    assert "exit 124" in runtime_findings[0]["evidence"]
    assert "10.00s budget" in runtime_findings[0]["evidence"]
    assert "exceeded 10.00s budget" in captured.err


def test_downstream_audit_rejects_malformed_validation_budgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8") + "\n[validation.budgets]\nintegration = 0\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    monkeypatch.setattr(
        project_tool,
        "_run",
        lambda args, *, cwd, input_text=None: subprocess.CompletedProcess(args, 0, "", ""),
    )
    result = project_tool.audit(target, run_tools=True)

    validation_findings = [f for f in result["findings"] if f["check"] == "validation-config"]
    assert len(validation_findings) == 1
    assert "positive finite number" in validation_findings[0]["evidence"]


def test_downstream_audit_budget_decision_matches_session_report_on_clock_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8")
        + "\n[validation.budgets]\nstrict-audit = 10\ncomplete = 10\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    ticks = iter([100.0, 100.0, 100.0, 100.0, 100.0, 105.0, 120.0, 120.0, 120.0])
    last = 100.0

    def fake_monotonic() -> float:
        nonlocal last
        last = next(ticks, 120.0)
        return last

    monkeypatch.setattr(time, "monotonic", fake_monotonic)
    monkeypatch.setattr(
        project_tool,
        "_run",
        lambda args, *, cwd, input_text=None: subprocess.CompletedProcess(args, 0, "", ""),
    )
    result = project_tool.audit(target, run_tools=True)

    checks = {finding["check"] for finding in result["findings"]}
    session = result["validation_session"]
    strict_stage = next(s for s in session["stages"] if s["name"] == "strict-audit")
    assert ("strict-audit-budget" in checks) == bool(strict_stage.get("budget_exceeded"))
    assert ("complete-budget" in checks) == bool(session["complete_budget_exceeded"])
    assert (session["status"] == "passed") == (
        result["verdicts"]["software_checks"] == "pass"
        and not any(f["priority"] in {"P0", "P1"} for f in result["findings"])
    )


@pytest.mark.parametrize("stderr", ["command timed out externally\n", "   \n", ""])
def test_exit_124_without_configured_budget_is_not_reported_as_budget_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stderr: str
) -> None:
    target = _project(tmp_path)
    _git_baseline(target)

    def exit_124(
        args: list[str], *, cwd: Path, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        if args == ["just", "integration"]:
            return subprocess.CompletedProcess(args, 124, "", stderr)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(project_tool, "_run", exit_124)
    result = project_tool.audit(target, run_tools=True)

    runtime_findings = [f for f in result["findings"] if f["check"] == "software-runtime"]
    assert len(runtime_findings) == 1
    assert runtime_findings[0]["message"] == "A configured validation command failed."
    assert runtime_findings[0]["evidence"] == "just integration"


def test_unknown_validation_budget_stage_names_are_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8") + "\n[validation.budgets]\nintergation = 60\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    result = project_tool.audit(target)

    validation_findings = [f for f in result["findings"] if f["check"] == "validation-config"]
    assert len(validation_findings) == 1
    assert "intergation" in validation_findings[0]["evidence"]

    # General projects run VERIFY commands as check.2, so `verify` is flagged as unknown there.
    general = tmp_path / "general"
    general.mkdir()
    (general / ".astack").mkdir()
    (general / ".astack/project.toml").write_text(
        'schema_version = 1\nprofile = "general"\n'
        'capabilities = ["scientific-validation"]\n'
        '[analysis]\nstage = "exploratory"\n'
        '[validation]\ncheck = [["true"]]\nverify = [["true"]]\n'
        "[validation.budgets]\nverify = 30\n",
        encoding="utf-8",
    )
    general_result = project_tool.audit(general)
    general_findings = [f for f in general_result["findings"] if f["check"] == "validation-config"]
    assert len(general_findings) == 1
    assert "verify" in general_findings[0]["evidence"]
    assert "check.2" in general_findings[0]["evidence"]


def test_summary_generation_time_counts_toward_audit_budgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8")
        + "\n[validation.budgets]\nstrict-audit = 10\ncomplete = 10\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    original_summary = project_tool._audit_output_contract_summary

    def slow_summary(root: Path, output_scope: str | None) -> dict:
        now[0] += 15.0
        return original_summary(root, output_scope)

    monkeypatch.setattr(project_tool, "_audit_output_contract_summary", slow_summary)
    monkeypatch.setattr(
        project_tool,
        "_run",
        lambda args, *, cwd, input_text=None: subprocess.CompletedProcess(args, 0, "", ""),
    )
    result = project_tool.audit(target, run_tools=True)

    checks = {finding["check"] for finding in result["findings"]}
    assert "strict-audit-budget" in checks
    assert "complete-budget" in checks
    assert result["validation_session"]["status"] == "failed"


def test_command_exiting_124_and_exceeding_budget_reports_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    target = _project(tmp_path)
    config_path = target / ".astack/project.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8") + "\n[validation.budgets]\nintegration = 10\n",
        encoding="utf-8",
    )
    _git_baseline(target)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def slow_124(
        args: list[str], *, cwd: Path, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        if args == ["just", "integration"]:
            now[0] += 15.0
            return subprocess.CompletedProcess(args, 124, "", "inner timeout\n")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(project_tool, "_run", slow_124)
    result = project_tool.audit(target, run_tools=True)

    runtime_findings = [f for f in result["findings"] if f["check"] == "software-runtime"]
    assert len(runtime_findings) == 1
    assert (
        runtime_findings[0]["message"]
        == "A configured validation command failed and exceeded its time budget."
    )
    assert "failed (exit 124) and exceeded 10.00s budget" in runtime_findings[0]["evidence"]
