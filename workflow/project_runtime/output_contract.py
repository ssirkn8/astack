from __future__ import annotations

# Each module imports what it uses. The bundle builder strips these imports.
from .common import (
    RELEASE_ENV,
    Any,
    Finding,
    Path,
    _finding,
    os,
    output_contract_state,
    output_contract_summary,
)


def _audit_output_contract_summary(root: Path, scope: str | None = None) -> dict[str, Any]:
    """Scope only by an explicit analysis key. Without one, every declared output is audited."""
    return dict(output_contract_summary(root, scope))


def _check_output_contract(
    root: Path, findings: list[Finding], scope: str | None = None, *, stage: object
) -> None:
    """Report every blocker in the declared scientific output registry as a finding.

    An undeclared project has no blockers unless an analysis was named, which then fails.
    Planned items stay visible without blocking exploratory work. They still block RELEASE,
    whose strict audit may be its only check for unfinished outputs.
    """
    contract = output_contract_state(root, scope)
    planned_priority = "P2" if stage == "exploratory" and RELEASE_ENV not in os.environ else "P1"
    for priority, blockers in (
        ("P1", contract["blockers"]),
        (planned_priority, contract["planned_blockers"]),
    ):
        for blocker in blockers:
            findings.append(
                _finding(
                    priority,
                    "scientific-output",
                    "scientific-output-registry",
                    str(blocker),
                    contract.get("path") or ".astack/project.toml",
                )
            )
