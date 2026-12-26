# Data and reproducibility

Data science projects fail silently when raw inputs mutate, derived files leak across parallel experiments, or nobody knows whether a figure came from the current commit. astack enforces clear folder ownership, machine-readable source provenance, and clean-tree pipeline reproduction.

## Folder ownership and worktrees

```text
data/
  sources.yml          machine-readable provenance for every source
  raw/                 immutable source snapshots, shared across linked worktrees
  manual/              human-curated inputs (keep originals in raw/, worktree-local)
  interim/<c>/         reproducible intermediates, per component, worktree-local
  processed/<c>/       analysis-ready products, per component, worktree-local
artifacts/<c>/         generated machine outputs (models, predictions, diagnostics)
evidence/<c>/          durable QA, validation, and promoted run records
reports/figures/<c>/   report figures
reports/tables/<c>/    report tables
scratch/               disposable local work, never counts as evidence
```

Every output directory is scoped by component name (`<c>`, declared in `[outputs] components` in `.astack/project.toml`) so separate analyses do not overwrite each other. Keep `[outputs].components` coarse at the domain level (matching real output domains such as `exposure`, `mortality`, or `sensitivity` rather than one component per micro-stage or ticket). Creating a component for every small stage fragments output folders and adds tracking overhead without improving isolation.

**Worktree isolation.** You can run multiple agents in parallel Git worktrees safely:

1. Populate and verify `data/raw/` in your canonical checkout, then lock it read-only: `chmod -R a-w data/raw`.
2. In each linked worktree, preview the shared link with `astack run share-raw` and apply it with `astack run share-raw --apply`.
3. Only `data/raw/` is shared. `data/manual/`, `data/interim/`, `data/processed/`, reports, scratch files, and virtual environments stay local to each worktree.
4. **Shared raw coverage across worktrees.** When one active worktree adds a raw snapshot to shared `data/raw/` and records it with a matching checksum in its `data/sources.yml`, other active worktrees sharing that `data/raw/` (including the canonical checkout) report those files as a non-blocking P2 note (`raw-source-coverage-other-worktree`, count only) instead of failing `raw-source-coverage`. Files not validly declared in any active worktree sharing `data/raw/` remain a blocking P1, and promoted run records still hash all of `data/raw/`.

**Do not treat temporary worktrees as permanent storage.** If a downstream stage or publication depends on an expensive derived product, freeze that product into a durable project or external location, record its provenance and checksum in `data/sources.yml`, and verify reproduction with the old worktree absent before removing it.

## Source provenance (`data/sources.yml`)

`data/sources.yml` (schema v2) is the machine-readable record of where every input came from and what you are allowed to publish from it. Each entry records title, path or URL, origin, provider, access date, version, license, sensitivity, redistribution rights, `allowed_outputs` (for example `internal-analysis`, `aggregate-tables`, `derived-figures`, or `public-export`), citation, and identity.

**Explicit evidence states.** License, sensitivity, redistribution, citation, and identity each take one of four states:

- `known` (with a real value)
- `not_applicable` (with a reason)
- `unknown`
- `not_yet_verified`

Recording `unknown` or `not_yet_verified` is honest and structurally valid while you work, but it always blocks release checks.

**Checksums.** Compute the exact `raw_checksum` value to record with:

```sh
astack run checksum data/raw/survey.parquet
astack run checksum data/raw/survey-dir
```

Files use `sha256:<hex>` and directories use `sha256-tree-v2:<hex>` (which hashes sorted relative paths and per-file digests, rejecting symlinks and non-regular entries). Legacy `sha256-tree-v1` digests are still checked for drift, but they raise a P1 release blocker because two different directories containing null bytes can collide under v1. Replace them with `astack run checksum`.

**Verifying external URL sources.** A source identified only by URL must also declare how to fetch it (`acquisition` or `retrieval`). After downloading it, bind the retrieved bytes to the record:

```sh
astack run verify-source <source-id> /path/to/retrieved-file-or-dir
```

This writes `data/source-verification/<source-id>.json` with the source ID, declared URL, declared identity, SHA-256 of the supplied path, and timestamp. Commit that JSON file and point `verification:` in `data/sources.yml` at it. The record binds the local bytes you supplied and hashed to the declared source and checks any declared digest. Obtaining those bytes from the upstream source remains a separate step, and the record does not prove the remote server will return identical bytes in the future, so prefer immutable release URLs or object-store generations.

**Raw immutability and digest caching.** The audit rehashes local sources and flags any change under `data/raw/` as P0. For large read-only snapshots (`chmod -R a-w data/raw`), routine audits reuse a machine-local digest cache keyed on device, inode, size, modification time, status-change time, and permissions (disable with `ASTACK_DIGEST_CACHE=off`). Strict audits (`just ship-ready` and `just release`) always rehash raw bytes directly.

## Acquisition vs. reproduction

Acquisition and reproduction are deliberately separate:

- `just acquire` (`astack run acquire`) runs `[acquisition] command` from `.astack/project.toml`. It is the standard automated path for adding files to `data/raw/` (manual-download portals are the documented exception below). Acquisition is staged: astack passes an empty `$ASTACK_ACQUISITION_DIR`, requires `data/raw/` to already be read-only, and moves newly staged files into `data/raw/` as read-only without copying existing raw trees or overwriting existing paths.
- `just reproduce` (`astack run reproduce`) consumes only inputs that already exist. It never downloads remote data and never runs `dvc pull`.

**Idempotent acquisition.** Staged acquisition allows new files to land inside existing real parent directories in `data/raw/`, but fails if `$ASTACK_ACQUISITION_DIR` contains a snapshot file path that already exists in `data/raw/`. Write `[acquisition].command` to be idempotent: inspect `data/raw/` before fetching and skip snapshot files that are already present instead of re-staging them into `$ASTACK_ACQUISITION_DIR`. Do not write volatile timestamps, download logs, or temporary files inside directories checksummed with `sha256-tree-v2`, because any extra or modified byte fails raw immutability checks. Keep access dates and download notes in `data/sources.yml` instead.

**Manual-download portals.** When an upstream portal requires interactive login or blocks automated fetches, direct manual placement is an explicit exception performed in the canonical checkout (not a linked worktree where `data/raw` is a symlink). Download the file manually, place the new snapshot in the canonical checkout's `data/raw/` without altering existing files (temporarily unlocking only the target parent directory if `data/raw/` is already read-only), lock it read-only with `chmod -R a-w data/raw`, compute `astack run checksum data/raw/<path>`, and record the snapshot plus manual `retrieval` steps in `data/sources.yml`:

```yaml
schema_version: 2
sources:
  portal_export:
    title: Regional clinic panel (2026 release)
    path: data/raw/portal-export/clinic-panel-2026.csv
    origin: https://portal.example.org/exports
    provider: Example Health Portal
    access_date: "2026-01-15"
    version: "2026-01-release"
    raw_checksum: sha256:<digest-from-astack-run-checksum>
    retrieval: "Log in with an institutional account, open Exports, select Panel 2026 in CSV (UTF-8), and save to data/raw/portal-export/clinic-panel-2026.csv."
    allowed_outputs:
      - internal-analysis
      - aggregate-tables
    license:
      status: known
      value: Institutional data use agreement
    sensitivity:
      status: known
      value: restricted
    redistribution:
      status: known
      value: Prohibited without provider approval
    citation:
      status: known
      value: "Example Health Portal (2026). Regional clinic panel, 2026-01-release."
```

## External sources verified in place (`storage: in_place`)

Snapshot sources into `data/raw/` by default. Keep a source outside the repository only when you declare `storage: in_place` with one of two explicit reasons:

- `in_place_reason: size` when the source's total size exceeds `[data] snapshot_limit_gb` in `.astack/project.toml` (default `5` GB per source). Smaller sources are flagged until snapshotted.
- `in_place_reason: license` when data terms forbid making a local copy.

Reference the source through a named root in `data/sources.yml`:

```yaml
survey:
  path: root:archive/survey/2026
  storage: in_place
  in_place_reason: size
  raw_checksum: sha256-tree-v2:<digest>
```

Map the root name on each machine in gitignored `.astack/local.toml` or via an environment variable (`ASTACK_EXTERNAL_ROOT_ARCHIVE`):

```toml
[data.external_roots]
archive = "/Volumes/Shared/archive"
```

The audit rehashes the source where it lives (strict audits always rehash), and `just reproduce` refuses to run if the source is missing or changed. During reproduction, astack passes `ASTACK_EXTERNAL_ROOT_<NAME>` to your pipeline command so your code never hardcodes machine-specific paths. astack never writes to external roots, so shared or exFAT drives work safely as read-only references.

## Pipeline reproduction

Once results will support a talk, report, paper, or decision, set `[analysis] stage = "material"` and declare `[reproduction]` in `.astack/project.toml`:

```toml
[analysis]
stage = "material"

[reproduction]
engine = "dvc"
component = "analysis"
targets = ["prepare", "model"]
outputs = [
  "data/processed/analysis/summary.parquet",
  "reports/figures/analysis/main-result.png",
]
random_seed = 42
```

When you run `just reproduce`, astack:

1. Refuses to start if the Git worktree is dirty or `[reproduction] outputs` is empty.
2. Records the Git commit, `sources.yml`, `.astack/project.toml`, `uv.lock`, a digest of raw inputs, and the Python interpreter's installed packages and native libraries (`unavailable` for non-Python commands).
3. Exports `ASTACK_RANDOM_SEED` when `random_seed` is configured.
4. Executes the declared pipeline.
5. Fails if the run modified `data/raw/`, wrote outside allowed output folders, mutated its own inputs or environment, or omitted any declared output.
6. Hashes every declared output and writes a run record to `.cache/runs/<component>/` (and with `--promote`, writes a durable record to `evidence/<component>/runs/`).

**Proving repeatability.** A single successful run (`just reproduce --promote`) records status `command-succeeded` and becomes the promoted reference. Commit that reference record, then rerun:

```sh
just reproduce --verify
```

A rerun is marked `verified` only when every declared output matches the promoted reference by SHA-256 digest or passes a declared tolerance check. Any difference produces `mismatch`, fails the command, and is never promoted. Strict `just ship-ready` requires a `verified` run record matching the current commit and files on disk.

**PR merge method.** Run records and code-review diffs require the recorded commit to remain an ancestor of `HEAD`. Merge PRs with regular merge commits (not squash or rebase merges) so verified branch run records stay valid when merging onto an unchanged base and review diffs keep their history. Because `full-send` follows the repository's configured merge method, allow merge commits in GitHub repository settings (and optionally disallow squash and rebase merges). If a squash or rebase merge replaces a recorded commit, `just ship-ready` and `just reproduce` flag the missing ancestor. Refresh the record on the merged branch with `just reproduce --promote`, commit it, then run `just reproduce --promote --verify` and commit the verified record. (Squash merging in [Maintainer releases](maintainer-releases.md) applies only to maintaining astack itself, not to generated projects.)

## DVC staleness and per-stage dependency checks

In a DVC project, `just outputs` (`astack run outputs`) labels every output `current`, `outdated`, `missing`, or `unknown` along with the reason.

- An output is `current` when its stage's `deps`, `params`, and `outs` in `dvc.yaml` still match `dvc.lock` and its last run passed dependency checks.
- Coarse `src/<pkg>` in `deps:` is fine for small pipelines alongside the stage script, `data/raw`, `uv.lock`, and `.python-version`. `pyproject.toml` is left out by default because `uv.lock` already captures package dependencies while non-runtime edits in `pyproject.toml` would trigger unnecessary reruns and review resets.
- astack queries DVC's resolved pipeline graph, so `foreach`, `matrix`, `wdir`, and `.dvcignore` behave as DVC sees them.
- Frozen stages and stages that read undeclared files under `data/interim/`, `data/processed/`, `evidence/`, `artifacts/`, `reports/figures/`, `reports/tables/`, or `scratch/` are labeled `unknown`. Staleness propagates downstream, and `unknown` wins.

During `just reproduce`, astack runs DVC stages one at a time in pipeline order and enforces three checks per stage:

1. **Undeclared writes (all toolchains).** Compares project file metadata before and after the stage, including status-change time (`ctime`), catching any created, modified, or deleted file outside the stage's declared `outs`.
2. **Undeclared reads of derived files (all toolchains).** While a stage runs, every file under `data/interim/`, `data/processed/`, `evidence/`, `artifacts/`, `reports/figures/`, and `reports/tables/` that the stage did not declare as a `dep` or `out` is temporarily made unreadable, then restored. Any library or tool (Python, pyarrow, GDAL, netCDF, R, or shell commands) that tries to read an undeclared derived file fails immediately with the path to declare. `data/raw/` is never locked (declare it by folder). Symlinks, hard-linked files, ACL-readable files, and runs executed as `root` cannot be safely locked and are reported as `inputs-not-locked` (P2). Lock state is journaled in `.cache/input-lock.json` so an interrupted run restores permissions on the next run.
3. **Other Python reads.** A hook loaded into Python processes records opened and imported project files outside `deps` (`.pyc` files map back to their `.py` source). Native libraries that bypass Python's file hooks outside derived directories are not seen by this hook.

Any undeclared read or write is a P1 finding and marks the stage's outputs and everything downstream as `unknown`. Running plain `dvc repro` directly leaves stages marked `unchecked` (P2) until `just reproduce` runs them.

### Subpackage `deps:` and coarse `[outputs].components`

Coarse `src/<pkg>` works for fast pipelines, but on multi-hour pipelines it forces unrelated reruns and resets `just review` sign-offs whenever any file under `src/<pkg>` changes. For expensive pipelines, narrow `deps:` to the subpackages or modules the stage uses, declaring every runtime dependency including package `__init__.py` files (for example `src/<pkg>/__init__.py` and `src/<pkg>/model/`), shared config, and any files read through native libraries. During `just reproduce`, Python import and file-open tracing catches omissions that pass through Python's file hooks and marks those stages `unknown`, though native libraries reading files outside derived folders bypass Python hooks and non-Python stages are not traced. Because `just review` selects each step's code files from its declared `deps` (alongside the stage definition, resolved parameters, and shared-file membership), narrowed `deps:` avoids unrelated reruns and preserves incremental sign-offs for untouched stages.

Keep `[outputs].components` coarse at the domain level so component directories reflect real output domains rather than mirroring every micro-stage or ticket 1-to-1.

### Long stages and `cache: false`

Setting `cache: false` on DVC outputs avoids duplicating fast or small files in the local cache, but it carries a recovery tradeoff: DVC deletes a stage's declared outputs before re-running the stage. If a retry is interrupted or fails partway through, `cache: false` leaves no cached copy to restore.

For heavy or long-running stages, choose one of two patterns:

- Enable local caching on those outputs by setting `cache: true` (no DVC remote is required). DVC stores prior outputs in the machine-local private cache configured in `.dvc/config.local`, where `just dvc-cache-status` inspects usage, `just dvc-cache-gc` previews cleanup, and `astack run dvc-cache gc --apply` prunes unused objects. Recovery requires a prior cached run: when switching an existing stage from `cache: false` to `cache: true`, preserve any expensive uncached outputs before the first rerun because DVC deletes them before executing the stage. astack still never runs `dvc pull` or `dvc push` automatically.
- Split the heavy stage into smaller, resumable stages with explicit intermediate outputs under `data/interim/<component>/`.

### Synthetic mini-world `VERIFY` suites

For blinded, slow, or restricted-data projects, implement the `VERIFY` tier as a small synthetic fixture world with hand-worked answer keys computed independently of the code under test. Run the suite under `pytest -m verify` using pytest's `tmp_path` for temporary outputs and shared read-only fixtures for the synthetic inputs.

Do not add synthetic verification stages to production `dvc.yaml`. Reserve `dvc.yaml` for real pipeline stages. Adding synthetic stages to `dvc.yaml` causes `dvc.lock` merge conflicts across parallel feature branches, bloats `[outputs].components`, and breaks `just ship-ready` in feature worktrees that do not hold synthetic outputs.

## Non-Python and command-engine pipelines

Any toolchain works with astack. Shell scripts, R scripts, Make targets, and compiled binaries can run as DVC stages or through `engine = "command"`.

Example DVC stage calling R and a shell/Make build step:

```yaml
stages:
  preprocess:
    cmd: make -C pipeline preprocess
    deps:
      - pipeline/Makefile
      - pipeline/src
      - data/raw
    outs:
      - data/interim/analysis/clean.csv:
          cache: false

  fit_model:
    cmd: Rscript scripts/fit_model.R
    deps:
      - scripts/fit_model.R
      - data/interim/analysis/clean.csv
    outs:
      - data/processed/analysis/estimates.csv:
          cache: false
```

Or without DVC, declare a command-engine entry point in `.astack/project.toml`:

```toml
[reproduction]
engine = "command"
component = "analysis"
command = ["bash", "scripts/run_pipeline.sh"]
outputs = ["data/processed/analysis/estimates.csv"]
```

What to expect with non-Python steps:

- Undeclared write detection and derived-file read locking apply to every toolchain.
- A stage whose command is not a single Python process (or that spawns external subprocesses) is disclosed as untraced (P2), and `just report-check` notes its outputs as `reads-not-checked` without failing. Declare those stages' `deps` carefully.
- For toolchain scratch files left behind during execution (such as R's `.Rhistory` or `Rplots.pdf`), list project-relative patterns under `[reproduction] check_ignore`. Ignore patterns can never cover `data/raw/`.
- In `engine = "command"` projects, outputs stay `current` while their run record matches and no committed file other than run records has changed.

## Seeds and numerical tolerances

Declaring `random_seed` in `[reproduction]` passes `ASTACK_RANDOM_SEED` into the pipeline environment and records the seed in every run record. It does not prove your code actually used the seed. Only a `verified` rerun proves repeatable outputs.

If an output is legitimately non-byte-identical across runs (for example, floating-point parallel reductions or embedded build metadata), declare a project-owned tolerance checker in `.astack/project.toml` and explain why in your validation notes:

```toml
[reproduction.tolerance]
"data/processed/analysis/estimates.csv" = [
  "uv", "run", "--locked", "python", "scripts/compare_estimates.py",
]
```

The checker compares the reference and rerun outputs and exits zero only when values agree within your declared scientific tolerance.
