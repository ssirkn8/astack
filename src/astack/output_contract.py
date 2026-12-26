"""Read-only summaries for declared scientific output contracts."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tomllib
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # Vendored consumers can report the capability as unavailable.
    yaml = None  # type: ignore[assignment]

try:
    from .project_policy import project_config_path
except ImportError:
    from project_policy import (  # type: ignore[import-not-found, no-redef, ty:import-not-found]
        project_config_path,
    )

_REQUIRED = ("data_products", "human_outputs", "validation", "machine_evidence")
_CONTROL_DIRS = {".astack", ".git", ".venv", ".opencode", ".pi"}
_SENSITIVE = {".env", ".envrc", "credentials.json", "secrets.yml", "secrets.yaml"}
_PROGRESS_FIELDS = {"status", "evidence"}
_UNCONFIRMED_BLOCKER = "Headline outputs and required validation need human confirmation."


def _reconfirmation_blocker(
    analysis_key: str,
    expected_digest: str,
    receipt: dict[str, Any] | None,
    *,
    is_project: bool = False,
) -> str:
    label = f"Project ({analysis_key!r})" if is_project else f"Analysis {analysis_key!r}"
    recorded_digest = receipt.get("definition_digest") if isinstance(receipt, dict) else None
    has_recorded = isinstance(recorded_digest, str) and bool(recorded_digest.strip())
    has_evidence = (
        isinstance(receipt, dict)
        and isinstance(receipt.get("evidence"), str)
        and bool(receipt["evidence"].strip())
    )
    if recorded_digest == expected_digest and not has_evidence:
        detail = (
            "reconfirmation_required: missing confirmation evidence, "
            f"expected definition_digest {expected_digest}"
        )
    elif has_recorded:
        detail = (
            f"reconfirmation_required: recorded digest {recorded_digest}, "
            f"expected definition_digest {expected_digest}"
        )
    else:
        detail = f"reconfirmation_required: expected definition_digest {expected_digest}"
    return f"{label} headline outputs lack a matching persisted confirmation receipt ({detail})."


def _unconfirmed_analyses_blocker(names: list[str]) -> str:
    if len(names) == 1:
        return (
            "Headline outputs and required validation need human confirmation "
            f"for analysis {names[0]!r}."
        )
    return (
        "Headline outputs and required validation need human confirmation "
        f"for analyses: {', '.join(names)}."
    )


def _unbound_coverage_blocker(unbound_outputs: list[str], unbound_validation: list[str]) -> str:
    if unbound_outputs and unbound_validation:
        return (
            f"Unbound required outputs ({', '.join(unbound_outputs)}) and validation "
            f"({', '.join(unbound_validation)}) are not covered by any declared analysis "
            "and need human confirmation."
        )
    if unbound_outputs:
        return (
            "Unbound required outputs are not covered by any declared analysis and need "
            f"human confirmation: {', '.join(unbound_outputs)}."
        )
    return (
        "Unbound required validation entries are not covered by any declared analysis "
        f"and need human confirmation: {', '.join(unbound_validation)}."
    )


def _replace_blocker(blockers: list[str], target: str, replacements: list[str]) -> list[str]:
    updated: list[str] = []
    for blocker in blockers:
        if blocker == target:
            updated.extend(replacements)
        else:
            updated.append(blocker)
    return updated


def _declared_bindings(
    definitions: dict[str, Any], bindings: dict[str, Any]
) -> tuple[set[str] | None, set[str] | None]:
    """Collect declared output and validation bindings, or None where bindings are malformed."""
    bound_outputs: set[str] | None = set()
    bound_validation: set[str] | None = set()
    for entry in bindings.values():
        if not isinstance(entry, dict):
            return None, None
        entry_outputs = entry.get("outputs")
        if isinstance(entry_outputs, list) and all(isinstance(item, str) for item in entry_outputs):
            if bound_outputs is not None:
                bound_outputs.update(entry_outputs)
            for out_id in entry_outputs:
                out_def = definitions.get(out_id)
                if isinstance(out_def, dict) and isinstance(out_def.get("validation"), list):
                    for val_id in out_def["validation"]:
                        if isinstance(val_id, str) and bound_validation is not None:
                            bound_validation.add(val_id)
        else:
            bound_outputs = None
            bound_validation = None
        entry_validation = entry.get("validation", [])
        if isinstance(entry_validation, list) and all(
            isinstance(item, str) for item in entry_validation
        ):
            if bound_validation is not None:
                bound_validation.update(entry_validation)
        else:
            bound_validation = None
    return bound_outputs, bound_validation


def output_contract_digest(contract: dict[str, Any]) -> str:
    """Hash scientific definition while excluding mutable progress and optional diagnostics."""
    outputs = contract.get("outputs", {})
    semantic_outputs: dict[str, Any] = {}
    if isinstance(outputs, dict):
        for section in _REQUIRED:
            items = outputs.get(section, [])
            if isinstance(items, list):
                semantic_outputs[section] = [
                    {key: value for key, value in item.items() if key not in _PROGRESS_FIELDS}
                    if isinstance(item, dict)
                    else item
                    for item in items
                ]
    definition = {
        "research_question": contract.get("research_question"),
        # The digest input keeps this key name so confirmations recorded before analyses were
        # renamed from work units still match.
        "work_unit": contract.get("analysis"),
        "outputs": semantic_outputs,
    }
    if "context" in contract:
        definition["context"] = contract["context"]
    encoded = json.dumps(
        definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _registry_contract(
    root: Path, declaration: dict[str, Any], analysis: str | None
) -> tuple[dict[str, Any], Path]:
    """Derive one analysis's contract from the shared registry, without copying definitions."""

    def load(relative: object, prefix: str) -> tuple[dict[str, Any], Path]:
        if not isinstance(relative, str):
            raise ValueError("Scientific registry paths must be relative strings")
        rel = Path(relative)
        if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] != prefix:
            raise ValueError(f"Scientific registry path must be confined to {prefix}/")
        path = root / rel
        if any(
            root.joinpath(*rel.parts[:index]).is_symlink() for index in range(1, len(rel.parts) + 1)
        ):
            raise ValueError("Scientific registry paths must not use symlinks")
        if yaml is None:
            raise RuntimeError("YAML support is unavailable")
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("schema_version") != 2:
            raise ValueError("Scientific output registry/evidence schema must be 2")
        return value, path

    registry, path = load(declaration.get("path"), "docs")
    progress, _ = load(declaration.get("evidence_path"), "evidence")
    definitions = registry.get("outputs")
    validations = registry.get("validation")
    if "work_units" in registry:
        raise ValueError(
            f"Rename `work_units` to `analyses` in {path.relative_to(root)}. "
            "The entries stay the same."
        )
    bindings = registry.get("analyses")
    if not all(isinstance(value, dict) for value in (definitions, validations, bindings)):
        raise ValueError("Scientific registry requires outputs, validation and analyses mappings")
    assert (
        isinstance(definitions, dict)
        and isinstance(validations, dict)
        and isinstance(bindings, dict)
    )
    if analysis is not None and (not isinstance(analysis, str) or not analysis):
        raise ValueError("Scientific analysis keys must be non-empty strings")
    binding = (
        bindings.get(analysis)
        if analysis is not None
        else {"outputs": list(definitions), "validation": list(validations)}
    )
    if binding is None and analysis is not None:
        declared = ", ".join(sorted(map(str, bindings))) or "none"
        raise LookupError(
            f"Analysis {analysis!r} is not in the registry's analyses (declared: {declared})."
        )
    if not isinstance(binding, dict):
        raise ValueError(f"No scientific output binding for analysis {analysis!r}")
    selected = binding.get("outputs")
    if (
        not isinstance(selected, list)
        or not selected
        or any(not isinstance(item, str) for item in selected)
    ):
        raise ValueError("Scientific analysis binding requires stable output IDs")
    validation_ids = binding.get("validation", [])
    if not isinstance(validation_ids, list) or any(
        not isinstance(item, str) for item in validation_ids
    ):
        raise ValueError("Scientific analysis validation must contain stable IDs")
    validation_ids = list(validation_ids)
    sections: dict[str, list[dict[str, Any]]] = {
        section: [] for section in (*_REQUIRED, "optional_diagnostics")
    }
    # Kept apart from the items, because the confirmation digest covers their other fields.
    explicit_plans: set[tuple[str, str]] = set()

    def add_item(section: str, item: dict[str, Any], state: dict[str, Any]) -> None:
        status, evidence = state.get("status", "planned"), state.get("evidence", [])
        sections[section].append({**item, "status": status, "evidence": evidence})
        # Those defaults also cover progress nobody wrote down, which is not a plan.
        if state.get("status") == "planned" and state.get("evidence") == []:
            explicit_plans.add((section, item["id"]))

    progress_outputs = progress.get("outputs", {})
    progress_validation = progress.get("validation", {})
    if not isinstance(progress_outputs, dict) or not isinstance(progress_validation, dict):
        raise ValueError("Scientific evidence requires output and validation mappings")
    for identifier in sorted(set(selected)):
        definition = definitions.get(identifier)
        if not isinstance(definition, dict):
            raise ValueError(f"Unknown scientific output ID: {identifier}")
        if definition.get("type") not in {
            "figure",
            "map",
            "table",
            "dataset",
            "metric",
            "report",
            "other",
        }:
            raise ValueError(f"Scientific output {identifier} requires a supported type")
        if definition.get("role") not in {"headline", "supplementary", "review", "diagnostic"}:
            raise ValueError(f"Scientific output {identifier} requires a supported role")
        if any(key in definition for key in ("status", "evidence", "confirmation")):
            raise ValueError("Scientific definitions must not contain execution progress")
        required_validation = definition.get("validation", [])
        if not isinstance(required_validation, list) or any(
            not isinstance(item, str) for item in required_validation
        ):
            raise ValueError("Output validation references must contain stable IDs")
        validation_ids.extend(required_validation)
        state = progress_outputs.get(identifier, {})
        if not isinstance(state, dict):
            raise ValueError("Scientific output progress must be a mapping")
        section = "data_products" if definition["type"] == "dataset" else "human_outputs"
        add_item(section, {**definition, "id": identifier}, state)
    for identifier in sorted(set(validation_ids)):
        definition = validations.get(identifier)
        state = progress_validation.get(identifier, {})
        if not isinstance(definition, dict) or not isinstance(state, dict):
            raise ValueError(f"Unknown or malformed validation ID: {identifier}")
        if any(key in definition for key in ("status", "evidence", "confirmation")):
            raise ValueError("Validation definitions must not contain execution progress")
        add_item("validation", {**definition, "id": identifier}, state)
    confirmations = progress.get("confirmations", {})
    machine_definitions = binding.get("machine_evidence", [])
    machine_progress = progress.get("machine_evidence", {}).get(analysis or "project", {})
    if not isinstance(machine_definitions, list) or not isinstance(machine_progress, dict):
        raise ValueError("Machine evidence must be separate from human scientific outputs")
    for definition in machine_definitions:
        if not isinstance(definition, dict) or not isinstance(definition.get("id"), str):
            raise ValueError("Machine evidence definitions require stable IDs")
        state = machine_progress.get(definition["id"], {})
        if not isinstance(state, dict) or any(key in definition for key in ("status", "evidence")):
            raise ValueError("Machine evidence definitions and progress must be separate")
        add_item("machine_evidence", definition, state)
    if not isinstance(confirmations, dict):
        raise ValueError("Scientific confirmations must be a mapping")
    # When an analysis is named "project", confirmations.project belongs to that analysis
    # rather than acting as a whole-project receipt.
    confirmation = (
        None
        if analysis is None and "project" in bindings
        else confirmations.get(analysis or "project")
    )
    declared_bound_outputs, declared_bound_validation = (
        _declared_bindings(definitions, bindings) if analysis is None else (None, None)
    )
    valid_analyses = sorted(key for key in bindings if isinstance(key, str) and key)
    invalid_analysis_keys = [key for key in bindings if not isinstance(key, str) or not key]
    contract = {
        "schema_version": 1,
        "analysis": analysis or "project",
        "research_question": binding.get("research_question", registry.get("research_question")),
        "deadline_mode": False,
        "headline_outputs_confirmed": isinstance(confirmation, dict),
        "confirmation": confirmation,
        "outputs": sections,
        "explicit_plans": explicit_plans,
        "context": binding.get("context", registry.get("context")),
        "contributing_analyses": valid_analyses,
        "invalid_analysis_keys": invalid_analysis_keys,
        "declared_bound_outputs": declared_bound_outputs,
        "declared_bound_validation": declared_bound_validation,
    }
    return contract, path


def output_contract_summary(root: Path, analysis: str | None = None) -> dict[str, Any]:
    """Summarize declared output-contract progress without writing or approving anything."""
    result = output_contract_state(root, analysis)
    result["blockers"].extend(result.pop("planned_blockers"))
    return result


def output_contract_state(root: Path, analysis: str | None = None) -> dict[str, Any]:
    """Build the summary, but keep the blockers for planned items in `planned_blockers`.

    Only the audit may treat those differently. Everyone else reads the summary, where planned
    items are ordinary blockers.
    """
    return _output_contract_state(root, analysis)[0]


def _output_contract_state(
    root: Path, analysis: str | None = None
) -> tuple[dict[str, Any], str | None]:
    root = Path(root).resolve()
    result: dict[str, Any] = {
        "path": None,
        "declaration": "not_declared",
        "status": "not_declared",
        "confirmation": "unknown",
        "definition_digest": None,
        "analysis": None,
        "research_question": None,
        "required_outputs": [],
        "required_validation": [],
        "optional_deferrals": [],
        "blockers": [],
        "planned_blockers": [],
        "scientific_review_disclaimer": (
            "Automated evidence checks do not determine scientific validity or approval."
        ),
    }
    config_path = project_config_path(root)
    if not root.is_dir():
        result.update(declaration="unknown", status="unknown")
        result["blockers"].append("Linked worktree is unavailable.")
        return result, None
    try:
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)
    except FileNotFoundError:
        return result, None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        result.update(declaration="unknown", status="unknown")
        result["blockers"].append(f"Project configuration unavailable or malformed: {exc}")
        return result, None
    if "output_contract" in config:
        result.update(declaration="declared", status="unknown")
        result["blockers"].append(
            "[output_contract] single-file contracts were removed. Move the contract into "
            "[scientific_outputs] as described in docs/scientific-outputs.md."
        )
        return result, None
    declaration = config.get("scientific_outputs")
    if declaration is None:
        if analysis is not None:
            result.update(declaration="unknown", status="unknown", analysis=analysis)
            result["blockers"].append(
                f"Analysis {analysis!r} was named, but this project declares no "
                "[scientific_outputs] registry."
            )
        return result, None
    result.update(declaration="declared", status="unknown")
    try:
        if not isinstance(declaration, dict):
            raise ValueError("Scientific output declaration must be a mapping")
        contract, registry_path = _registry_contract(root, declaration, analysis)
        result["path"] = str(registry_path.relative_to(root))
        result["representation"] = "project-registry"
        if registry_path.suffix.lower() not in {".yml", ".yaml"}:
            raise ValueError("Scientific output registry must be a .yml or .yaml file")
        resolved = registry_path.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("Scientific output registry is not a confined regular file")
    except LookupError as exc:
        # A named analysis must exist: a mistyped key would otherwise check nothing.
        result.update(analysis=analysis)
        result["blockers"].append(str(exc))
        return result, None
    except Exception as exc:
        result["blockers"].append(f"Scientific output registry unavailable or malformed: {exc}")
        return result, None
    sections = contract.get("outputs")
    result["contributing_analyses"] = contract["contributing_analyses"]
    for field in ("analysis", "research_question"):
        result[field] = contract.get(field) if isinstance(contract.get(field), str) else None
    if not isinstance(sections, dict):
        result["blockers"].append("Output contract requires an outputs mapping.")
        return result, None
    if any(section not in (*_REQUIRED, "optional_diagnostics") for section in sections):
        # Unknown categories cannot silently hide deliverables from confirmation or validation.
        result["blockers"].append("Output contract contains unsupported output categories.")
        return result, None
    if (
        not isinstance(contract.get("research_question"), str)
        or not contract["research_question"].strip()
    ):
        result["blockers"].append("The research question must be a non-empty string.")
    try:
        digest = output_contract_digest(contract)
    except (TypeError, ValueError) as exc:
        result["blockers"].append(f"Scientific definition cannot be summarized: {exc}")
        return result, None
    if not isinstance(contract.get("deadline_mode"), bool):
        result["blockers"].append("deadline_mode must be boolean.")
    result["definition_digest"] = digest
    confirmed = contract.get("headline_outputs_confirmed") is True
    receipt = contract.get("confirmation")
    confirmation_blocker: str | None = None
    if (
        confirmed
        and isinstance(receipt, dict)
        and receipt.get("definition_digest") == digest
        and isinstance(receipt.get("evidence"), str)
        and receipt["evidence"].strip()
    ):
        result["confirmation"] = "confirmed"
    elif confirmed:
        result["confirmation"] = "reconfirmation_required"
        confirmation_blocker = _reconfirmation_blocker(
            result["analysis"] or "project",
            digest,
            receipt if isinstance(receipt, dict) else None,
            is_project=analysis is None,
        )
        result["blockers"].append(confirmation_blocker)
    elif isinstance(contract.get("headline_outputs_confirmed"), bool):
        result["confirmation"] = "unconfirmed"
        result["blockers"].append(_UNCONFIRMED_BLOCKER)
    else:
        result["blockers"].append("headline_outputs_confirmed must be boolean.")
    identifiers: set[str] = set()
    all_required_complete = True
    for section in (*_REQUIRED, "optional_diagnostics"):
        items = sections.get(section)
        if not isinstance(items, list):
            result["blockers"].append(f"Output section {section} must be a list.")
            continue
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not item["id"]
                or item["id"] in identifiers
                or not isinstance(item.get("description"), str)
                or not item["description"].strip()
            ):
                result["blockers"].append(f"Invalid or duplicate item in {section}.")
                all_required_complete = False if section in _REQUIRED else all_required_complete
                continue
            identifiers.add(item["id"])
            required = section in _REQUIRED
            entry = {
                "id": item["id"],
                "description": item["description"],
                "type": item.get("type"),
                "role": item.get("role"),
                "status": item.get("status") if isinstance(item.get("status"), str) else None,
                "evidence": (
                    item["evidence"]
                    if isinstance(item.get("evidence"), list)
                    and all(isinstance(value, str) for value in item["evidence"])
                    else []
                ),
                "evidence_status": "valid",
            }
            status = item.get("status")
            evidence = item.get("evidence")
            if not isinstance(status, str) or status not in {
                "planned",
                "complete",
                "blocked",
                "deferred",
            }:
                result["blockers"].append(f"Item {item['id']} has an invalid status.")
            if not isinstance(evidence, list) or any(
                not isinstance(value, str) for value in evidence
            ):
                entry["evidence_status"] = "invalid"
            elif status == "complete":
                if not evidence:
                    entry["evidence_status"] = "missing"
                for evidence_path in evidence:
                    evidence_rel = Path(evidence_path)
                    try:
                        # Match audit safety: neither evidence nor its parents may be symlinks.
                        if any(
                            root.joinpath(*evidence_rel.parts[:index]).is_symlink()
                            for index in range(1, len(evidence_rel.parts) + 1)
                        ):
                            raise ValueError("evidence path uses a symlink")
                        evidence_file = (root / evidence_rel).resolve(strict=True)
                        safe = (
                            not evidence_rel.is_absolute()
                            and ".." not in evidence_rel.parts
                            and evidence_file.is_relative_to(root)
                            and evidence_file.is_file()
                            and evidence_file != resolved
                            and evidence_file.stat().st_size > 0
                            and not any(
                                part in _SENSITIVE
                                or part == ".env"
                                or part.startswith(".env.")
                                or part in _CONTROL_DIRS
                                for part in (
                                    *evidence_rel.parts,
                                    *evidence_file.relative_to(root).parts,
                                )
                            )
                        )
                        if (
                            safe
                            and subprocess.run(
                                ["git", "rev-parse", "--is-inside-work-tree"],
                                cwd=root,
                                capture_output=True,
                            ).returncode
                            == 0
                        ):
                            ignored = subprocess.run(
                                ["git", "check-ignore", "--quiet", "--", evidence_path],
                                cwd=root,
                                capture_output=True,
                            )
                            safe = ignored.returncode == 1
                    except (OSError, ValueError):
                        safe = False
                    if not safe:
                        entry["evidence_status"] = "invalid"
                        break
            else:
                entry["evidence_status"] = "incomplete"
            if required:
                (
                    result["required_validation"]
                    if section == "validation"
                    else result["required_outputs"]
                ).append(entry)
                if status != "complete" or entry["evidence_status"] != "valid":
                    all_required_complete = False
                    planned = (section, item["id"]) in contract["explicit_plans"]
                    result["planned_blockers" if planned else "blockers"].append(
                        f"Required item {item['id']} is incomplete or lacks valid evidence."
                    )
            elif status == "deferred":
                result["optional_deferrals"].append(entry)
    if analysis is None:
        invalid_keys = contract["invalid_analysis_keys"]
        # Aggregate per-analysis confirmations only when no confirmations.project receipt exists.
        if result["confirmation"] == "unconfirmed":
            scoped = [
                (name, *_output_contract_state(root, name))
                for name in contract["contributing_analyses"]
            ]
            # Do not turn confirmations for a subset into approval of unbound scientific outputs.
            bound_outputs = contract["declared_bound_outputs"]
            bound_validation = contract["declared_bound_validation"]
            unbound_outputs = (
                sorted(
                    output["id"]
                    for output in result["required_outputs"]
                    if output["id"] not in bound_outputs
                )
                if bound_outputs is not None
                else []
            )
            unbound_validation = (
                sorted(
                    validation["id"]
                    for validation in result["required_validation"]
                    if validation["id"] not in bound_validation
                )
                if bound_validation is not None
                else []
            )
            coverage_complete = (
                bound_outputs is not None
                and bound_validation is not None
                and not unbound_outputs
                and not unbound_validation
            )
            if scoped or invalid_keys:
                drifting = [
                    blocker
                    for _, item, blocker in scoped
                    if item["confirmation"] == "reconfirmation_required" and blocker is not None
                ]
                unconfirmed = [
                    name for name, item, _ in scoped if item["confirmation"] == "unconfirmed"
                ]
                unknown: list[tuple[object, str]] = [
                    (
                        name,
                        item["blockers"][0]
                        if item["blockers"]
                        else "confirmation state is unknown.",
                    )
                    for name, item, _ in scoped
                    if item["confirmation"]
                    not in {"confirmed", "reconfirmation_required", "unconfirmed"}
                ]
                unknown.extend(
                    (key, "Scientific analysis keys must be non-empty strings.")
                    for key in invalid_keys
                )
                if not drifting and not unconfirmed and not unknown and coverage_complete:
                    result["confirmation"] = "confirmed"
                    result["blockers"] = _replace_blocker(
                        result["blockers"], _UNCONFIRMED_BLOCKER, []
                    )
                else:
                    if drifting:
                        result["confirmation"] = "reconfirmation_required"
                    elif unknown:
                        result["confirmation"] = "unknown"
                    else:
                        result["confirmation"] = "unconfirmed"
                    replacements: list[str] = list(drifting)
                    if unconfirmed:
                        replacements.append(_unconfirmed_analyses_blocker(unconfirmed))
                    if unbound_outputs or unbound_validation:
                        replacements.append(
                            _unbound_coverage_blocker(unbound_outputs, unbound_validation)
                        )
                    for name, detail in unknown:
                        replacements.append(
                            f"Analysis {name!r} confirmation could not be evaluated: {detail}"
                        )
                    result["blockers"] = _replace_blocker(
                        result["blockers"], _UNCONFIRMED_BLOCKER, replacements
                    )
        elif invalid_keys:
            for key in invalid_keys:
                result["blockers"].append(
                    f"Analysis {key!r} confirmation could not be evaluated: "
                    "Scientific analysis keys must be non-empty strings."
                )
    result["status"] = (
        "complete" if all_required_complete and not result["blockers"] else "incomplete"
    )
    return result, confirmation_blocker
