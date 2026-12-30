# Changelog

## [0.4.0](https://github.com/ssirkn8/astack/compare/v0.3.0...v0.4.0) (2026-12-30)


### Features

* **audit:** diagnose unlinked share-raw in linked worktrees and document worktree check flow ([#61](https://github.com/ssirkn8/astack/issues/61)) ([855964d](https://github.com/ssirkn8/astack/commit/855964d339d406fc8ef4f2d0fa11937bf1d5b9fe))
* **ci:** allow draft-PR skip rule in strict CI audit and add concurrency to starter checks.yml ([#60](https://github.com/ssirkn8/astack/issues/60)) ([a825ae4](https://github.com/ssirkn8/astack/commit/a825ae4d05a290b7c619351dfbf9d15601e688fa))
* **ci:** skip pull request runs in private projects so free Actions minutes last ([#62](https://github.com/ssirkn8/astack/issues/62)) ([cadde11](https://github.com/ssirkn8/astack/commit/cadde119107c8002b29922f57350f8e8debb283e))
* **install:** distinguish candidate installs in .astack/version ([#34](https://github.com/ssirkn8/astack/issues/34)) ([4983014](https://github.com/ssirkn8/astack/commit/4983014581af90a55c9e1527e7a795f32c667a2e))
* replace mypy with ty 1.0 across astack and project templates ([#25](https://github.com/ssirkn8/astack/issues/25)) ([a50b914](https://github.com/ssirkn8/astack/commit/a50b9146b8d084b8f70d6aacab0b7021f375f113))
* **review:** support hide_previews for sensitive outputs ([#33](https://github.com/ssirkn8/astack/issues/33)) ([acdd230](https://github.com/ssirkn8/astack/commit/acdd230fd9f561d6ca7c2e4b92cdef3c3b8ea79e))
* **skills:** add figure benchmarking, readable prose rules, and human review outputs ([#57](https://github.com/ssirkn8/astack/issues/57)) ([e4c0fcd](https://github.com/ssirkn8/astack/commit/e4c0fcd4f1d7f10529fb9ad395d97e6d8cdc39a9))
* **skills:** add pinned catch-up skill from tstack ([#42](https://github.com/ssirkn8/astack/issues/42)) ([c609f7c](https://github.com/ssirkn8/astack/commit/c609f7c5c203a558bb078df0bec723e0b9234f01))
* **skills:** add pinned unslop skill from cursor/plugins pstack ([#38](https://github.com/ssirkn8/astack/issues/38)) ([e03892b](https://github.com/ssirkn8/astack/commit/e03892ba5257d7303de9771a5fea8722a9666c61))
* **skills:** pace scientific decisions in small plain-case rounds and add blinding guidance ([#54](https://github.com/ssirkn8/astack/issues/54)) ([46c4505](https://github.com/ssirkn8/astack/commit/46c4505a7f08679fa054439e44e8029102713196))
* **skills:** refresh pinned upstream skills to current upstream heads ([#41](https://github.com/ssirkn8/astack/issues/41)) ([b7bf3ef](https://github.com/ssirkn8/astack/commit/b7bf3ef9ffd02335da1f5e42f252d70bde8ab4a8))
* **skills:** separate short captions from generated visual metadata ([#40](https://github.com/ssirkn8/astack/issues/40)) ([a7e8582](https://github.com/ssirkn8/astack/commit/a7e8582bf79078f8589d265ae3a734dd180d12b3))


### Bug Fixes

* **audit:** allow extra workflows that do not validate ([#28](https://github.com/ssirkn8/astack/issues/28)) ([7a8521c](https://github.com/ssirkn8/astack/commit/7a8521c0112c835083f5b005180c58fc195cd21e))
* **audit:** recognize shared raw sources declared in sibling worktrees ([#36](https://github.com/ssirkn8/astack/issues/36)) ([8c7d97a](https://github.com/ssirkn8/astack/commit/8c7d97a227a5718ebc3c9f7b954fd439a7a9de65))
* **audit:** report drifting analyses and digests on project-level output-contract reconfirmation ([#58](https://github.com/ssirkn8/astack/issues/58)) ([0d6e218](https://github.com/ssirkn8/astack/commit/0d6e21838065398d5bc56949ff57ad37009d24dd))
* **dvc:** ignore Python bytecode and track .python-version in starter config ([#32](https://github.com/ssirkn8/astack/issues/32)) ([21ed732](https://github.com/ssirkn8/astack/commit/21ed73237f21bcd1a0c0eba997fefe44ed49186c))
* **reproduction:** explain squash-merged run records and document merge commits ([#31](https://github.com/ssirkn8/astack/issues/31)) ([5f875c5](https://github.com/ssirkn8/astack/commit/5f875c5477e92dc5b4144344b682f5e7ed13e3f8))
* **reproduction:** include foreach and matrix DVC stage outputs ([#30](https://github.com/ssirkn8/astack/issues/30)) ([d1d6cb3](https://github.com/ssirkn8/astack/commit/d1d6cb3809a4845d47ebb928a4825f194133c91f))
* **scaffold:** guard .astack helpers in starter justfile for public exports ([#55](https://github.com/ssirkn8/astack/issues/55)) ([a7b0dd8](https://github.com/ssirkn8/astack/commit/a7b0dd8bf2c82448e8c306b62a47041e5f905cd8))
* **scaffold:** require project PR template and Conventional Commit PR titles ([#59](https://github.com/ssirkn8/astack/issues/59)) ([312e877](https://github.com/ssirkn8/astack/commit/312e8774dc9c57193d67ffa5543b8762ab8b38bd))
* **validation:** make downstream stage budgets opt-in and report timeouts clearly ([#39](https://github.com/ssirkn8/astack/issues/39)) ([a28ff3f](https://github.com/ssirkn8/astack/commit/a28ff3f173b2858fc3009325d27d57a975ade580))

## [0.3.0](https://github.com/ssirkn8/astack/compare/v0.2.0...v0.3.0) (2026-11-30)


### Features

* **cli:** add astack tutorial intro command for ready-to-run walkthrough ([#17](https://github.com/ssirkn8/astack/issues/17)) ([1e23135](https://github.com/ssirkn8/astack/commit/1e231352357b3fc067b6ab6ce60527b8d918a008))


### Bug Fixes

* **audit:** allow planned outputs in exploratory projects ([#18](https://github.com/ssirkn8/astack/issues/18)) ([3a9cdb6](https://github.com/ssirkn8/astack/commit/3a9cdb66872683f2a937c90bd7796fac502afb79))
* **ci:** default data-science CI to limited mode for local raw sources ([#14](https://github.com/ssirkn8/astack/issues/14)) ([6a75c19](https://github.com/ssirkn8/astack/commit/6a75c19576675ac22ddc2e914b01af60b24d5de6))
* **skills:** verify upgrades before commit without failing strict audit ([#13](https://github.com/ssirkn8/astack/issues/13)) ([d04d023](https://github.com/ssirkn8/astack/commit/d04d0230774686190cfdfb154981289764f1942d))

## [0.2.0](https://github.com/ssirkn8/astack/compare/v0.1.0...v0.2.0) (2026-11-24)


### Features

* **cli:** default release tag and data-science capabilities in install and change-policy ([#6](https://github.com/ssirkn8/astack/issues/6)) ([0143e79](https://github.com/ssirkn8/astack/commit/0143e793eb8e7237bb4f70695985d682adf31769))
* **cli:** imply apply on --approve-plan and default upgrade to latest release ([#8](https://github.com/ssirkn8/astack/issues/8)) ([abecd16](https://github.com/ssirkn8/astack/commit/abecd1622fb824449d55aa0fb8640f3c5350cb46))
* **cli:** run project workflow commands directly through astack run ([#1](https://github.com/ssirkn8/astack/issues/1)) ([d6b93fa](https://github.com/ssirkn8/astack/commit/d6b93fa02dc19c7b118f2d0c302312b53929feee))
* **cli:** simplify doctor, install --check, and default target directory ([#7](https://github.com/ssirkn8/astack/issues/7)) ([9c06fd3](https://github.com/ssirkn8/astack/commit/9c06fd39745aa4f71b57afd5087b253af7353e52))

## v0.1.0

- First public release of astack.
