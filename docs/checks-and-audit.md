# Checks and audit

Passing tests prove your code ran, not that your analysis is right. astack separates fast engineering checks from representative scientific verification, full material reproduction, and human domain review, and enforces one core rule throughout:

**Missing, skipped, unavailable, unconfigured, or failed checks never count as a pass.**

## Validation tiers (`CHECK`, `VERIFY`, `RELEASE`)

Declare commands as exact argv arrays (executed from the project root without a shell) under `[validation]` in `.astack/project.toml`:

| Tier | Command | Purpose | Default in `astack new` |
| --- | --- | --- | --- |
| **CHECK** | `just check` / `astack run validate check` | Fast feedback on every edit: lockfile, formatting, lint, types, non-integration tests, and `review-check`. | `[["just", "check"], ["just", "review-check"]]` |
| **VERIFY** | `just verify` / `astack run validate verify` | Opt-in moderate-cost multi-step checks on small representative fixtures. | Not configured |
| **RELEASE** | `just release` / `astack run validate release` | Opt-in expensive gate: full reproduction, strict audit, and human code sign-off. Requires a clean Git worktree. | Not configured |

Example `[validation]` configuration for a Data Science project:

```toml
[validation]
check = [["just", "check"], ["just", "review-check"]]
verify = [["uv", "run", "--locked", "pytest", "-m", "verify"]]
release = [
  ["just", "reproduce", "--verify"],
  ["uv", "run", "--locked", "python", ".astack/workflow.py", "audit", "--format", "text", "--run-tools", "--strict"],
  ["uv", "run", "--locked", "python", ".astack/workflow.py", "review-status", "--require-reviewed"],
]
```

And for a General project (for example Node or Rust):

```toml
schema_version = 1
profile = "general"

[validation]
check = [["npm", "test"]]
verify = [["npm", "run", "integration"]]

[review]
scientific_paths = ["exports/scientific/**"]
```

How tiers behave:

- **Test separation.** Keep slow tests marked `integration` out of `just check`. Run them with `just integration`, and verify every test belongs to exactly one tier with `just test-split`.
- **`VERIFY` with `scientific-validation`.** Every `data-science` project (and any `general` project with `scientific-validation`) automatically runs declared `verify` commands during `astack run validate check` and strict `just ship-ready`. While `verify` is undeclared, CHECK still succeeds on its own commands while recording `"verify": {"status": "not-run"}`, and the audit emits `verify-undeclared` (P2 during `exploratory`, P1 blocking once `analysis.stage` is `material`). Calling `just verify` directly fails until `verify` is configured.
- **Default CI stays fast.** Generated Data Science GitHub Actions CI runs `just ci-check` by default (limited CI for gitignored `data/raw/` sources) and never runs expensive `just verify` or `just release` unless you explicitly opt in. Projects where every source is available in CI can run `just ship-ready` instead. Strict `just ship-ready` runs CHECK, integration, configured DVC/Marimo/Quarto/spatial checks, and the audit once in a single validation session, writing timing evidence to `.cache/validation/`.
- **Timing budgets.** In the astack repository itself, maintainer validation enforces repeatable budgets of 90s for `just check`, 480s for `just integration`, 180s for `just scaffold-smoke`, and 600s for `just ship-ready`. Use `just validation-benchmark` to compare serial vs. parallel fast-gate timings cleanly in separate processes. In downstream projects, `just ship-ready` and `just ci-check` record stage timings in `.cache/validation/` without enforcing budgets by default so passing tests do not fail on runner variance. Projects that want timing gates can opt in under `[validation.budgets]` in `.astack/project.toml` using positive seconds per runnable stage name (`check`, `integration`, `verify`, `strict-audit`, and quoted dotted names such as `"capability.dvc.1"` in Data Science projects; `check`, `"check.2"`, ..., and `strict-audit` in General projects, where `verify` commands run after `check` as `"check.<n>"`), plus optional `complete` for total session time. Unknown stage names fail validation. When a configured budget is exceeded, astack logs the overrun to stderr and reports it explicitly in the audit finding instead of a generic command failure.

### Linked worktree checks

Linked Git worktrees share only read-only `data/raw/` (or configured `legacy_shared_inputs`) when you link them explicitly. `data/manual/`, `data/interim/`, `data/processed/`, reports, and `.venv` remain worktree-local.

- **Link shared raw inputs.** After creating a linked worktree, preview and link read-only inputs with `astack run share-raw` followed by `astack run share-raw --apply`. To automate linking in T3 Code or a Git worktree-create hook, run a post-create command from the new worktree root:

```sh
astack run share-raw --apply
```

  If a worktree-create hook runs before you lock `data/raw/` read-only, `share-raw --apply` refuses writable inputs and leaves the worktree unchanged until `data/raw/` is read-only.
- **Split feature-worktree and canonical checks for `local-only-sources` projects.** When `.astack/project.toml` sets `[ci] mode = "local-only-sources"` (including blinded projects using that mode), local-only inputs and downstream artifacts stay worktree-local, so run `just ci-check` and `just review-check` inside feature worktrees. Limited `just ci-check` checks code, tests, and metadata while honestly reporting DVC, spatial, and reproduction checks as `not-assessed` (`not-verified-in-ci`). Before merge or release, check out the candidate commit in the canonical checkout and run strict `just ship-ready` there.

## What the checks prove and what they don't

| A green... | Proves | Does **not** prove |
| --- | --- | --- |
| `just check` | Code is formatted, typed, and fast tests pass | Anything about the science |
| Raw checksum | Local snapshot matches `data/sources.yml` byte for byte | That the source data is accurate or fit for purpose |
| External source `verification` record | Supplied local bytes were hashed, bound to the declared source record, and checked against any declared digest | That those bytes came from the declared URL or that the upstream URL will serve the same bytes later |
| `software_checks: pass` | Configured check and integration commands ran and exited zero | Anything about pipeline reproduction |
| `computational_reproducibility: pass` | A material analysis has valid, verified reproduction evidence | That the analytical outputs are scientifically correct |
| `just reproduce` -> `command-succeeded` | Pipeline ran from a clean commit, left raw data untouched, and wrote declared outputs with recorded digests | That a second run produces the same outputs |
| `just reproduce` -> `verified` | A rerun matched the promoted reference by digest or declared tolerance checker | That the outputs are scientifically correct |
| `random_seed` in a run record | Seed was exported as `ASTACK_RANDOM_SEED` and recorded | That your code used it (only a verified rerun proves repeatability) |
| `inputs` in a run record | Exact raw bytes present when the pipeline ran | That those are the right inputs for the question |
| `environment` in a run record | Packages and native libraries of the launched Python interpreter | Environment details for non-Python commands (`unavailable`) |
| `data/spatial.yml` + validators | Declared spatial metadata is complete and project validators exited zero | That the CRS, resolution, or resampling suits the question |
| `[publication]` metadata | License, citation, and availability files exist, are complete, and any DOI has valid syntax | That the DOI resolves to this release or that licenses are compatible |
| `astack run export-public` | Only allowlisted, committed, source-permitted, secret-scanned files were exported without history | That exported science is correct or free-text licenses were interpreted accurately |
| `just report-check` | Every image and numeric link points at a real, current file under `evidence/`, `artifacts/`, `reports/figures/`, or `reports/tables/`, JSON pointers match at shown decimals, strict Markdown rules hold, and final reports have no `[UNRESOLVED` markers | That unlinked prose or unlinked numbers are supported, that live `.qmd` cell plots are checked, or that the science is right |
| Output contract `confirmed` | A person approved that definition of outputs and required validation | That the produced outputs actually satisfy it |
| `scientific_credibility` | Nothing. Always `needs-interpretive-review`. | Always requires human domain judgment |

## Scientific audit (`ds-repo-audit`)

Run the deterministic audit with `just audit-json` (machine-readable), `just ship-ready` (strict human-readable), `just ship-ready <analysis>` (also checks one declared output-contract analysis), or `astack run audit --format text --run-tools --strict`.

Every audit reports five verdicts separately:

| Verdict | Driven by |
| --- | --- |
| `workflow_conformance` | Required files, manifest checksums, layout, and policy configuration |
| `software_checks` | Whether configured check and integration commands ran and passed (`--run-tools`) |
| `computational_reproducibility` | Verified reproduction evidence for `material` analyses (`exploratory` stays `not-assessed`, and passing software checks never count) |
| `scientific_credibility` | Always `needs-interpretive-review` |
| `release_readiness` | Provenance completeness, licensing, redistribution, and all verdicts above (`not-assessed` until reproducibility passes) |

Findings are prioritized from **P0** (data safety, such as a modified raw file) to **P3**.

- **Filing audit issues.** The `ds-repo-audit` skill runs the audit and files a sanitized summary through `astack run file-audit` as a GitHub issue, or keeps it in gitignored `reports/audits/` when GitHub is unavailable.
- **General projects.** Audits in a plain General project check managed files, secrets and large files, private history, a clean worktree, and (with `--run-tools`) your `[validation] check` commands. They never ask for `uv.lock`, `pyproject.toml`, or a `justfile`. Science checks activate only when you opt in through a scientific capability, `[review]` scientific settings (`scientific` or `scientific_paths`), `[scientific_outputs]`, `[analysis]`, or `data/sources.yml` (setting `[review] hide_previews` alone does not opt into science checks; see [Hiding sensitive output previews](review-and-reports.md#hiding-sensitive-output-previews)).
- **Raw immutability in CI.** The audit compares `data/raw/` against the PR base merge-base (generated CI uses `fetch-depth: 0` so full history is available). On pushes, CI passes `ASTACK_AUDIT_BASE_SHA` from `github.event.before`. Initial pushes (all-zero SHA) or malformed/missing SHAs fail closed as unavailable evidence rather than silently passing.
- **Shared raw coverage across linked worktrees.** When linked worktrees share `data/raw/` via `share-raw`, raw files not covered by the current checkout's `data/sources.yml` are checked against active sibling worktrees sharing the same resolved `data/raw/`. Files validly declared with a matching checksum in another active worktree appear as a non-blocking P2 `raw-source-coverage-other-worktree` note (`sensitive=True`, count only) rather than failing `just ship-ready`. Files not validly declared in any active worktree sharing `data/raw/` remain a blocking P1 `raw-source-coverage` finding, and promoted run records still hash all of `data/raw/`.
- **Unlinked shared inputs in linked worktrees.** When `audit` runs in a linked Git worktree with standard `data.share_raw = true` (or configured `data.legacy_shared_inputs`) and one or more shared input destinations are not yet linked to the canonical checkout, it emits a read-only P2 `shared-raw-unlinked` diagnostic pointing to `astack run share-raw --apply`. Missing-raw P1 findings remain blocking, and `audit` never creates symlinks automatically. The diagnostic clears once `astack run share-raw --apply` links the configured destinations.
- **Run records across PR merges.** Strict `just ship-ready` requires a verified run record whose commit is an ancestor of `HEAD`. Generated projects using verified runs should merge PRs with regular merge commits (not squash or rebase merges) so branch run records and review diffs stay in history. `full-send` follows the repository's configured merge method. Existing projects receive the non-ancestor diagnostic automatically after `astack run upgrade`, and because upgrades never overwrite project-owned `AGENTS.md`, they can copy the merge-method note into `AGENTS.md` (and optionally configure GitHub merge settings). See [Pipeline reproduction](data-and-reproducibility.md#pipeline-reproduction).

### Planned outputs

Once a project declares `[scientific_outputs]`, each unfinished required item is a P1 finding that blocks `just ship-ready` and `just ci-check`. There is one exception, so you can confirm a full set of outputs and build them over several PRs. When `analysis.stage` is exactly `exploratory`, an item that the evidence file marks `status: planned` with `evidence: []` is a P2 finding that does not block by itself. This covers required outputs, validation, and machine evidence. Machine evidence is checked only when you name its analysis, as in `just ship-ready <analysis>`.

Planned work still never counts as done:

- The output contract stays `incomplete` and lists every planned item under `blockers`, and `release_readiness` is `not-assessed` at best.
- `material` projects block on planned items, and so does a strict audit that runs as part of `RELEASE`.
- At every stage, these still block: `deferred` or `blocked` items, items missing from the evidence file or missing their `status` or `evidence`, a `planned` item that lists evidence, a `complete` item without valid evidence, invalid statuses, and any registry or confirmation problem.

### Interpretive scientific review

Automated checks make an analysis reviewable. They do not judge scientific validity. For material analyses, reports, model or validation changes, public releases, sensitive data, or high-stakes decisions, a person must review:

- research question, intended use, target population, unit of analysis, and scope
- data collection, coverage, representativeness, bias, and measurement error
- missingness, exclusions, duplicates, outliers, data defects, and train/test leakage
- validation splits suited to temporal, grouped, spatial, or repeated-measure dependence
- assumptions, baselines, diagnostics, calibration, uncertainty, effect sizes, multiple testing, and sensitivity
- boundaries between exploratory, descriptive, predictive, and causal claims
- stochastic and environment reproducibility
- external validity, limitations, privacy, fairness, and foreseeable misuse
- traceability from every report claim to sources, code, parameters, QA, and outputs

Interpretive findings use one of five states:

```text
Supported | Concern | Missing evidence | Not applicable | Needs domain review
```

An audit surfaces evidence gaps and review needs. It never replaces a qualified statistician, methodologist, domain expert, ethics review, or data steward.

## PR template and Conventional Commit titles

New projects scaffolded with `astack new` include a narrative `.github/pull_request_template.md` with safety-check prompts under `## Verification`, project rules in `AGENTS.md` requiring that template and Conventional Commits for PR titles and commit messages, and a zero-dependency `.github/workflows/pr-title.yml` check on pull requests.

Because `AGENTS.md`, `.github/pull_request_template.md`, and `.github/workflows/pr-title.yml` are project-owned scaffold files, `astack run upgrade` never overwrites them. To adopt them in an existing project:

1. Copy `.github/pull_request_template.md` and `.github/workflows/pr-title.yml` from `templates/project/.github/` in the target astack release (or inspect them from a fresh `astack new` project).
2. Add the PR template and Conventional Commit bullets from `templates/project/AGENTS.md` under `## How we work` in your `AGENTS.md`, noting that `gh pr create --body-file` and the GitHub API skip GitHub's PR template automatically.
3. In Data Science projects, run `just ci-check` (or `just ship-ready`) to confirm the audit passes with both `.github/workflows/checks.yml` and `.github/workflows/pr-title.yml` present. In plain General projects, run `astack run audit --strict --run-tools`.

## Local-only CI (default for Data Science projects)

Because `/data/raw` is gitignored, raw snapshots and `storage: in_place` inputs normally live on your local machine or server rather than in GitHub Actions. Never upload private or restricted data just to make CI green. New Data Science scaffolds enable limited engineering-and-metadata CI by default:

1. `.astack/project.toml` sets local-only mode:

```toml
[ci]
mode = "local-only-sources"
```

2. In this mode, gitignored `data/raw/` snapshots and `storage: in_place` sources are treated as `local_only` by default. You can also set `availability: local_only` explicitly on any source, or set `availability: ci_available` if CI must fail when that source is absent. Committed sources outside `data/raw/` (such as `data/manual/`) remain blocking if missing in CI.

```yaml
availability: local_only # optional for gitignored data/raw/ and storage: in_place
```

3. Keep your existing strict local `ship-ready` recipe intact (including its optional `analysis=""` parameter) and run `just ci-check` in `.github/workflows/checks.yml`:

```just
ci-check:
    uv run --locked python .astack/workflow.py audit --format text --run-tools --strict --ci
```

Both `ship-ready` and `ci-check` must stay plain single-command recipes (shebangs, extra commands, commented steps, or `|| true` are rejected by the audit). If every source in your project is available in CI, remove `[ci]` from `.astack/project.toml` and run `just ship-ready` in `.github/workflows/checks.yml`.

When GitHub Actions workflow files exist under `.github/workflows/`, at least one `pull_request`, `pull_request_target`, or `push` workflow must contain an active exact `run: just ship-ready` (or `run: just ci-check` in local-only mode) step (no step-level `if` condition, no job-level `if` condition other than the allowed private-repository and draft-PR skip expressions below, and no `continue-on-error` other than `false` on the job or step). Additional workflows that do not run a validation command (such as a PR-title check) are allowed alongside it, while unparseable workflow YAML still fails the audit.

### Migrating an existing Data Science project

Upgrades never overwrite project-owned files (`.astack/project.toml`, `.github/workflows/checks.yml`, `justfile`, or `data/README.md`). To switch an existing Data Science project from `just ship-ready` to limited CI:

1. Add `[ci]` with `mode = "local-only-sources"` to `.astack/project.toml`.
2. Confirm `justfile` defines the `ci-check` recipe shown above (scaffolds already include it).
3. Replace `- run: just ship-ready` with `- run: just ci-check` in `.github/workflows/checks.yml`.

**What local-only CI proves and refuses to claim:**

- Runs `just check`, `just integration`, metadata checks, and checksum checks on any sources present in CI, reporting `ci_validation.scope = engineering-and-metadata-only`.
- Missing `local_only` sources and unavailable exact-commit run records appear as visible P2 `not-verified-in-ci` findings.
- Checksum mismatches on present data, malformed metadata, missing non-local-only sources, failed software checks, and any P0/P1 findings still fail CI.
- `computational_reproducibility` and `release_readiness` stay `not-assessed`, never `pass`. Local strict `just ship-ready` and reproduction remain mandatory before shipping material results or publishing.

### Saving CI minutes

GitHub Actions minutes are free for public repositories and limited for private ones. New Data Science scaffolds therefore skip pull request runs while the repository is private, and run the check once after each merge to `main`. A skipped job uses no minutes. If you make the repository public, pull request checks start without a workflow change.

While the repository is private, GitHub does not check a pull request before you merge it. Run `just ci-check` on its latest commit locally first, and confirm that the title is a Conventional Commit. A failure that only happens on Linux shows up after the merge. If a private repository has a paid plan that requires the `check` status, remove the condition, because GitHub reports a skipped job as passing.

To add this to an existing project, put the condition on the validation job in `.github/workflows/checks.yml` and keep its `push` trigger for `main`:

```yaml
jobs:
  check:
    if: github.event_name != 'pull_request' || !github.event.repository.private
```

The strict CI audit accepts only this exact condition (with optional `${{ ... }}` wrapping), and only when the workflow also runs on pushes to `main`. For `.github/workflows/pr-title.yml`, use `if: ${{ !github.event.repository.private }}`.

Projects with frequent pushes on open pull requests can also cut redundant runs without weakening required checks:

1. **Cancel superseded PR runs with `concurrency`.** New scaffolds include this block in `.github/workflows/checks.yml`, and existing projects can copy it in:

```yaml
concurrency:
  group: checks-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: true
```

Using `github.event.pull_request.number` cancels older runs on the same pull request, while falling back to `github.run_id` avoids cancelling sequential pushes to `main`.

2. **Skip draft pull requests on the validation job (opt-in).** Add the allowed draft-PR `if` condition to the validation job and configure `types: [opened, synchronize, reopened, ready_for_review]` on the guarded PR trigger so CI runs when a draft PR becomes ready for review:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  push:
    branches: [main]

jobs:
  check:
    if: github.event_name != 'pull_request' || !github.event.pull_request.draft
```

The strict CI audit accepts this job-level condition (plus optional `${{ ... }}` wrapping, `github.event.pull_request.draft == false`, and `pull_request_target` equivalents) only when every enabled PR trigger covered by the guard includes `opened`, `synchronize`, `reopened`, and `ready_for_review`. Other job-level `if` conditions, expressions without the `github.event_name !=` guard, workflows missing `ready_for_review` on a guarded PR trigger, and any step-level `if` on the validation step still fail the audit.

3. **Skip CI on documentation or work-in-progress commits.** Including `[skip ci]` in a commit message tells GitHub Actions to skip both `push` and `pull_request` runs for that commit. If the skipped workflow provides a required status check, it stays pending and merging requires a new commit without `[skip ci]`.
