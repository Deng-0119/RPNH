---
name: rpnh-linux-npm-candidate
description: "Distribution scope, evidence and limits for the Linux, Viewer and npm source integration."
metadata:
  document-kind: guide
  audience: operator-and-developer
  language: en
  counterpart: linux-npm-candidate_ZH.md
  revision: "2026-11-24.1"
  status: source-reviewed
---

[English](linux-npm-candidate.md) | [中文](linux-npm-candidate_ZH.md)

# Linux, Viewer and npm source integration

## Historical RC9 npm prerelease

For a current first install, see [Installation and distribution scope](installation.md). This section documents RC9 only.

[RPNH v0.1.0rc9](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc9) is a GitHub prerelease with [`rpnh-bootstrap@0.1.0-rc.9`](https://www.npmjs.com/package/rpnh-bootstrap/v/0.1.0-rc.9) on npm.

For the public RC9 prerelease, use **Node.js 20+ with npm**, `uv` on PATH, and **persistent CPython 3.12.13 with `venv`** available as `python3` on PATH. This installation path covers **WSL2 Linux x86_64 / Basic**.

```bash
npm exec --package=rpnh-bootstrap@0.1.0-rc.9 -- rpnh
```

Run in a terminal. Confirm npm's first download if prompted, then type `UPDATE` to install and activate Basic. The original `rpnh init` starts automatically. Enter your provider and exact model configuration, then choose `basic`. Initialization saves configuration without signing in or calling a model. Use the managed `rpnh` launcher path printed after activation for later commands.

The original RC9 anonymous first-install test used the unpinned command `npm exec --package=rpnh-bootstrap -- rpnh`. At its November 2026 release, both `latest` and `next` pointed to `0.1.0-rc.9`; the test activated Basic, opened setup and passed the offline doctor check. Tags can change. The pinned command above is for reproducing RC9 now, not the command recorded in that historical test.

## Earlier release evidence

[RC8](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc8) passed anonymous GitHub and npm installation, activation and version readback on WSL2 x86_64 / CPython 3.13.12 (Basic). At RC8 first publication, both npm `next` and `latest` pointed to `0.1.0-rc.8`. These results remain specific to RC8.

The [rc6 GitHub prerelease](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc6) contains the matching Basic Linux x86_64 application wheel, CPython 3.12/3.13 dependency wheels, two v3 sidecars, and an npm-format GitHub attachment. The exact candidate passed scoped offline CLI checks. The first anonymous release metadata readback succeeded, but its download attempt timed out after the GitHub redirect; that original failure is retained. The formal rc6 npm-format tgz subsequently passed A4 installation and activation on WSL2 / CPython 3.13.12 Basic. This is historical RC6 evidence, not a registry publication for RC6. This does not qualify upgrade, rollback, optional frontends, or macOS.

The Linux/npm runtime integration is already on public main at baseline `3d61bcf17b22deee28c5db7a427cda0e81a7f6bd`. The 2026-11-17 Viewer/query source update adds 13 product files and 13 tests/fixtures from the reviewed integrated candidate. That November 17 change was a historical source-only update; see above for current npm availability. Existing release assets remain unchanged; do not overwrite rc3 assets with a development build.

## Included behavior

The npm transport delegates to the Python bootstrap and original managed installation lifecycle. Linux process supervision retains process-group ownership and descendant cleanup. Reopening observes pending work rather than silently restarting it. Shared runtime bindings, AgentLoop versioned identities, DSH results, optional MCP/account-provider adapters and skill inputs continue to use the original Registry/PN.

Viewer changes cover Registry navigation, material availability/body policies, managed material locations and connection lifetime. Terminal-location access remains explicitly opt-in under the original contract; ordinary executors do not acquire terminal capabilities. Relation queries retain forward/reverse/either filtering, logical ObjectRef handling and same-cut relation-row reuse. This is not a new parallel authorization or fact store.

## Scoped verification

- Baseline offline evidence: 67 installation/platform checks, 36 component checks, 7 Node transport tests and package builds.
- Exact public baseline 3d61bcf: three native WSL2/Linux integrations passed on 2026-11-16 (Registry worker/replay 6.15s, AgentLoop identity/receipt 33.02s, DSH ordered parallel success/failure 72.61s). These use scripted model ports and the original fixture transport, not a new provider API or native DSH frontend acceptance. Earlier dot startup/diagnostic failures are historical, not outstanding repetitions of these checks.
- Integrated Viewer/query source: independent 20 scoped tests passed; installed private candidate relation tests 14 passed and version tests 7 passed. These sets overlap and must not be summed as unique coverage. A broader eight-file run was manually stopped and is not a full pass.
- Exact private wheel `0.1.0rc4.dev2026111702`: independently installed on WSL2/Linux 6.6.87.2, CPython 3.13.12; three original terminal-location native tests passed first attempt, 0 failures/errors/skips, 15.273s. Actual AF_UNIX OwnerEventLoop was used; model calls: zero.
- Browser evidence remains scoped: earlier ordinary six-stage/nine-image flow and later terminal HTTP/DOM flow belong to their respective source windows. The final installed wheel reopened an existing run and Registry pages successfully, but this is not a repeat of every browser flow. Human visual acceptance remains unconfirmed.

## Source template and published package

`packaging/npm-bootstrap` is a private source template (`0.0.0-private`), not the published npm package. The official RC8 GitHub attachment and npm tarball matched byte-for-byte in verification. Keep old artifacts unchanged. This clean-install evidence does not cover in-place upgrade or rollback.

This publication scope is Linux/WSL2. macOS is not a prerequisite for this source update and is not claimed supported by these results. Production account-provider wiring, full frontend/API certification and old-release migration remain separately scoped.

[中文](linux-npm-candidate_ZH.md)
