# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- MedMCP's file convention (NAMING.md): `src/medmcp_template/_outputs.py`, which every stack copies into its package, puts image derivatives beside their source as `<stem>[_space-X][_label-X]_desc-<method>[_<suffix>]`, other results in `results/medmcp/<stack>/`, a `.json` sidecar beside every output, and workspace state in `.medmcp-workspace/` (moved there from `.medmcp/`). The example tool and the skill use it.
- Tools can declare their effect (read-only, writes new files, destructive) with one registration argument, `**tool_effect(...)`; MedMCP shows it on the approval card. Needs `mcp>=1.19`.
- Release tags: pushing `vX.Y.Z` builds the image and publishes `:X.Y.Z` and `:X.Y` (multi-arch) without moving `:main`; CONTRIBUTING has the release steps.
- Releases: a tag is checked against `pyproject.toml` and CHANGELOG before any image is built, moves `:latest`, is signed (Sigstore keyless) and gets a GitHub Release with its CHANGELOG section; the image and the MCP handshake report the stack's version. Before, the server reported the mcp library's version and a mistyped tag still published images.

### Fixed

- `_outputs.source_stem` drops a trailing `_` or `-`, so dcm2niix's `3000534_.nii.gz` gives `3000534_desc-totalseg_dseg.nii.gz` instead of `3000534__desc-…`.
- Dependencies: `mcp` is held below 2.0; a host install (`uv tool install`) otherwise picked up mcp 2, which no longer has FastMCP.
- `server.py`: worker processes are spawned instead of forked, and only JSON-RPC
  reaches stdout. A worker forked from the server (nnU-Net preprocessing,
  PyTorch DataLoader) inherited stdin's lock from the stdio transport's reader
  thread and hung at start; library and worker prints corrupted the protocol
  stream. Found in medmcp-anonymize and medmcp-monai; stacks made from the
  template get the fix from the start.

### Changed

- `LICENSE` is no longer a template-shared file: the licence is each stack's own
  choice. Most stacks stay Apache-2.0; stacks that build on GPL libraries (such as
  pingouin) are GPL-3.0, and the drift check no longer flags them.
- The image workflow no longer rebuilds on every push and every pull request. Path
  filters limit it to changes that can actually alter the image — the Dockerfile, the
  dependency files, `src/**`, and the workflow itself — and dependency-bump PRs are
  skipped, since CI already tests the bump and the image is rebuilt on merge to `main`
  anyway. Building a stack image costs two native runners and a multi-gigabyte
  dependency install, so a docs- or test-only commit was buying an image nobody
  needed. Note that `README.md` and `LICENSE` are copied into the image but never read
  at runtime, so they deliberately do not trigger a rebuild; a published image can
  carry a slightly older copy of them. Stacks scaffolded before this should pick the
  change up — `medmcp-neuro-core`, `medmcp-dicom` and `medmcp-totalsegmentator` have it.

- The scaffolding docs match what a real stack ends up looking like. `CONTRIBUTING.md`
  told contributors to add an entry to `skills/<pkg>/references/TOOLS.md`, a file that
  exists in no stack and not in this template either, and it documented neither the
  versioning policy nor the all-contributors bot — even though `.all-contributorsrc`
  and the README markers ship here ready for it. The README's weights section is now
  a bundled-tools table plus a citation section, matching `NOTICE`, which already asked
  for both. `scripts/rename.sh` names `NOTICE` in its closing checklist, which it
  never did.

### Added

- A test asserting `server_config()` still satisfies the core's autodiscovery
  contract, and a commented `startup_timeout_sec` beside it. A stack that answers
  too slowly is dropped with no tools and no error, which is a miserable thing to
  debug from the far side.

- Shared-file sync: `scripts/shared-files.txt` lists what every stack inherits from
  this template, `scripts/sync-from-template.sh` pulls those files into a stack, and
  a **Template drift** workflow reports when one has diverged. Four such drifts had
  already accumulated across the stacks, unnoticed.
- `NOTICE`, `certs/` (+ `.gitignore` rules) and `.all-contributorsrc`, so a scaffolded
  stack starts with attribution, proxy-friendly builds and contributor credit rather
  than acquiring them one repo at a time.

### Changed

- README carries the all-contributors markers and points at `NOTICE` from the
  licence section, so `.all-contributorsrc` has somewhere to render and the
  attribution file is actually discoverable.

- `CODEOWNERS` is gone. Every stack repo shipped the same fully commented-out
  file behind a "replace before the repo goes public" note, so it assigned no
  ownership and requested no reviews. With two maintainers who already watch
  these repos it earns nothing today, and under code-owner-gated branch
  protection it would mean neither maintainer could merge without the other. It
  is three lines to reinstate when there are outside contributors or genuinely
  separate areas of ownership.
- Docs and build files refer to the core repo as `medmcp`, not the pre-rename
  `medmcp-dev`.

- `rename.sh` now finishes the job: it strips the `TEMPLATE-ONLY` sections from
  README/CONTRIBUTING, points the image workflow at the new stack and enables
  publishing, and removes itself. `medmcp-dicom` shipped the template's "creating a
  new package" instructions because these were left to the reader.
- README follows the same shape as the published stacks (tool inventory, skill
  inventory, development, contributing, license), so a scaffolded repo starts
  consistent instead of being reshaped later.
- The image workflow takes a `concurrency` group. Two merges landing close together
  could otherwise leave `:main` built from the older commit, silently (medmcp#109).

- Container scaffold: `Dockerfile` + `.dockerignore` + `.devcontainer` + `just docker-build`; `org.medmcp.stack` label; `rename.sh` also renames the Dockerfile and devcontainer.json; dev-container-first contributor docs.

- Initial template scaffold: pyproject + uv, ruff + pyright strict, pytest, just, pre-commit
- GitHub Actions CI workflow (lint, format-check, pyright, pytest on py3.12 / 3.13)
- Contributor docs: README, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY
- Issue and PR templates with medical-context PHI warnings
- Rename helper script for one-shot placeholder replacement
