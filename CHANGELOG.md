---
name: rpnh-changelog
description: "Record user-visible changes in RPNH releases."
metadata:
  document-kind: project-record
  audience: user-and-developer
  language: en
  counterpart: CHANGELOG_ZH.md
  revision: "2026-11-02.1"
  status: maintained
---

## v0.1.1 (2026-12-06)

- **Faster workflow admission:** Reuse the graph view and preflight preparation within the same admission call to avoid duplicate work while preserving validation and rejection behavior.
- **Measured scope:** In a local benchmark using the public [WfCommons Montage workflow topology](https://github.com/wfcommons/WfInstances/tree/main/pegasus/montage), one root-workflow admission on the same host took **18.4% less time** in baseline-first order and **11.4% less time** in candidate-first order, relative to the matching v0.1.0 baseline. This measures only the admission step; it does not establish an end-to-end workflow, API, or model speedup.

## v0.1.0 (2026-12-01)

- **Fixed:** The Viewer can load earlier history after returning from a fixed checkpoint or retained view to live mode. The control hides when no earlier page remains. This was verified in Chromium on WSL2 on a retained project with the existing page-size limit set to 3. This is not a performance change.
- **Stable distribution:** [GitHub v0.1.0](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0) and `rpnh-bootstrap@0.1.0`. The pinned npm first install, activation and setup passed anonymously on WSL2 Linux x86_64 with Basic and persistent CPython 3.12.13. This does not cover upgrade, rollback, other platforms or optional frontends.

## v0.1.0rc9 prerelease

- [RPNH v0.1.0rc9](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc9) was released as a GitHub prerelease. Its published npm package is [`rpnh-bootstrap@0.1.0-rc.9`](https://www.npmjs.com/package/rpnh-bootstrap/v/0.1.0-rc.9); `latest` and `next` both pointed to RC9 after release. At the time, the unpinned `npm exec --package=rpnh-bootstrap -- rpnh` resolved to RC9 and passed anonymous first installation on WSL2 Linux x86_64 with persistent CPython 3.12.13 (Basic), including activation, first setup, and offline doctor. This does not qualify upgrades, rollback, other platforms, or optional frontends.
- The `rpnh` command opens existing interactive setup after a first installation; `rpnh-bootstrap` remains available for installation without setup.

- Post-release verification: the [RC9 data-merger case](examples/project_collaboration/verification/rc9-wsl2/result.json) passed 3/3 path-adapted original assertions in each of two projects using the official wheel in a separate WSL2 environment. This evidence does not replace the npm install check or certify the full upstream benchmark.

## v0.1.0rc5 metadata tolerance

- Increases the existing official metadata socket timeout from 2 to 15 seconds and scheduling budget from 6 to 45 seconds, without adding retries or changing source, redirect, size, or content validation. These are not strict total wall-clock deadlines.
- This bounded tolerance change does not establish the cause of the earlier public installation failure or prove public installation success. Optional OAuth HOST 0.0.8 pins core 0.1.0rc5.

## v0.1.0rc4 prerelease packaging

- Packages the locally verified dev1806 product without product-code changes under a non-development prerelease version accepted by the original published-release contract. Optional GitHub OAuth HOST 0.0.7 pins core 0.1.0rc4.
- Public distribution acceptance and npm account publication remain separate from the completed local candidate installation.

## Local dev1806 correction for dev1805 defaults

- Bootstrap candidate installation now rejects existing roots before forwarding to the updater, including dangling aliases. Read-only inspection and explicit application update commands retain their existing behavior.
- This unpublished local fix uses core0.1.0rc4.dev2026111806 and paired HOST0.0.6; prior dev1805 artifacts are preserved separately.


[English](CHANGELOG.md) | [中文](CHANGELOG_ZH.md)

# Changelog

## 2026-11-18 source candidate

- Basic-only installation selects unique materials for the current OS/architecture rather than requiring a historical kernel/Python patch match. Existing wheel compatibility, dependency closure and target preparation remain authoritative; this does not grant native qualification.
- Preserve the public Linux supervision and Registry Viewer fixes while adding the explicit GitHub OAuth account slot and optional separately built HOST.
- Use original Registry references and staged acceptance for firing content contract v2. Legacy v1 declarations need explicit migration; do not reopen them under v2 by changing a label.
- Core candidate `0.1.0rc4.dev2026111804`, optional HOST `0.0.4`. This is not an npm registry release or blanket real-API qualification.

## Unreleased

- Organized the public repository around product source, user documentation,
  examples and tests. Removed development-agent instructions and historical
  engineering check records; added compatibility/release guides and distribution
  exclusions for private development material.
- Added source fixes for workspace-call correlation, DSH bridge cancellation,
  Codex bound-thread reopening and OpenCode message-collision/deadlock handling.
  These source changes are not in the October 30 rc3 artifacts.

- Added a lightweight Basic terminal UI with no extra UI dependencies: a welcome
  panel with model, working directory and session, an input separator and status,
  readline editing, in-process Up/Down input history, basic command Tab completion
  and multiline input using a trailing backslash. Default `/help` lists only
  `/help`, `/clear`, `/status`, `/history`, `/frontend [NAME]`, `/resume`,
  `/rollback` and `/quit` (alias `/exit`); existing task controls remain under
  `/help tasks` and are excluded from basic completion. `/clear` clears only
  the display, `/history` reads the last 10 registered messages, and main-session
  `/status` reads session/model/focus/turn state; selected-child status retains
  its previous behavior. `Ctrl+D` signals EOF and prompt `Ctrl+C` still exits
  with status 130. `--prompt`, redirected streams and dumb terminals retain
  plain output without ANSI prompt effects. Same-session frontend switching,
  exact-model selection and resume behavior are unchanged. See the
  [Basic guide](docs/guides/frontends.md#basic-terminal).

- Added `rpnh --frontend dsh` and independent `rpnh config frontend` preferences
  with `--dsh-source`. Explicit frontend flags override saved preferences; `auto`
  retains Codex/Basic selection. Basic, Codex, OpenCode and DSH Web share the
  direct MainSession root, history, owner lease and explicit checkpoint controls.
  DSH prepares pinned `687f282` source and official assets before owner startup;
  explicit DSH with `--prompt` is rejected before model resolution.
- Replaced the `e9fa433` component Web milestone with official DSH `index.html`,
  client plugins, native Web transport and a typed Remote BFF over Python
  MainSession, leaving official UI unchanged. First launch downloads 31 exact
  `0.2.1-rc.2` official npm packages into `SOURCE/rpnh-frontend/node_modules`;
  complete caches work offline and preflight precedes session ownership.
- Official Web supports only the bound MainSession: text, native model/effort
  selection and native slash-menu RPNH controls. Native uploads, arbitrary
  sessions, workspace editing and native DSH local tool execution are unsupported; stock
  DSH AgentLoop, LLM, tools and persistence are not loaded. No terminal TUI is
  bundled. `rpnh-dsh` retains its legacy root, budget, frame and recovery
  contracts. See the [guide](docs/guides/dsh.md) and
  [compatibility](docs/guides/compatibility.md) for supported capabilities.

- Fixed cold resumed-main-task ownership, periodic reconciliation under continuous observation, and startup checkpoint-stop while child Registry bootstrap is incomplete.

- Updated optional frontend targets to Codex 0.163.0, OpenCode 1.19.3 and the
  DSH 0.2.1-rc.2 source host. Added the current Codex history profile, OpenCode
  Console discovery and the DSH current message dialect. RPNH retains execution
  authority; see [current compatibility](docs/guides/compatibility.md).

- Added explicitly selected managed result paging, bounded pure/conflict-domain
  tool scheduling and isolated Python programs using the same owner, permissions,
  managed receipts and run capacity. Partial program results remain readable
  with their actual status; unknown effects require owner reconciliation.
- Added read-only result/request evidence, source descriptions and no-listener
  preflight, inert plugin inspection and portable author selfchecks. Comparison
  field filters and split/fusion navigation preserve existing graph renderers.
- Added separate AB/Office readback comparison conditions while preserving
  existing defaults and archived launch identities.

- Package runs now reserve a new private output before owner startup. If result
  delivery later fails, the CLI preserves redacted run references and reports a
  distinct delivery error without rerunning the business operation. The bilingual
  reuse guide now collects a separate dependency wheel closure with the selected
  receiver Python and retains strict compatibility checks.
- AutomationBench now retains an immutable materialized initial-world snapshot
  and provenance before dispatch. Reports expose only summary metadata, and
  private exports retain the corresponding evidence. This passive capture does
  not freeze the clock, alter the world/tools/prompts, change scoring eligibility,
  or replace historical results.
- RRSI now checkpoints campaign progress and retains typed incomplete outcomes,
  earlier child references, and observed failed invocations. Reports distinguish
  input-port invocations and visible-response usage from unknown physical request
  totals/costs. Cooperative stop callbacks are forwarded through the existing
  owner-stop path; the grading, candidate decisions, and retry policy are unchanged.

- Prepared an unreleased `0.1.0rc2` local distribution identity so normal pip
  upgrades replace the historical `0.1.0rc1` binary instead of silently retaining
  older code. This version change does not publish a release or change either
  historical release.
- Expanded installed example discovery and named export with explicit reusable,
  source/research and historical scopes. Exports remain user-owned copies and
  refuse existing destinations. A custom adapter answer can be checked against
  its own `--expected` file. Added a public deterministic v2 package example and
  aligned bilingual setup, prerequisites and working-directory instructions.
  Package runs can explicitly deliver their exact current terminal JSON to a
  private output file with `--include-terminal-result`; default output remains
  body-free, and oversized/non-JSON products have explicit omission statuses.


- Direct native-plugin v1 copies and retained operations now compare their generated
  capability place and read arc when exact declarations, registrations and the
  complete native lowering recipe agree. These are verified author correspondence,
  without runtime or token continuity. Changed or unavailable evidence stays unknown.
  Viewer toolbars wrap to keep controls accessible at ordinary desktop widths.

- Added opt-in v2 package environment declarations, exact local preparation
  contracts and selected-interpreter HOST entrypoints; independent owner-issued
  Registry read sessions with fixed cuts and explicit body permissions; typed
  definition exchange; and cross-net comparison with separate definition,
  configuration, materials and runtime axes. See [package environments](docs/guides/package-environments.md)
  and the [independent reader](docs/guides/independent-registry-reader.md).
  These are implementation-candidate surfaces. Preparation, unit/API checks and
  rendering simulations do not prove actual business terminals or browser
  lifecycle acceptance; dated evidence preserves remaining local blockers.

- Imported-revision index queries now read only requested index and predicate
  fields. Explicit material reads support strict UTF-8 with bounded byte counts
  and current permission checks. Cross-net comparison releases superseded
  pagination controls, clears revoked selection state, and returns to its
  verified display recommendation after viewing a full pair.

- Cancelling a previous-net read by opening comparison or leaving the page now
  releases its navigation controls, preserving saved historical-capture restrictions.

- Added an opt-in offline portable-package preview and exact local dependency
  lock through `rpnh package`, inert HOST declaration diagnostics, and read-only
  comparison of two checkpoints from one Registry. These preparation and
  observation interfaces do not install code, grant execution authority, or
  implement candidate-to-runtime or dual-owner execution.

- Portable-package resolution now applies the dependency-depth bound to every
  shared-dependency path and returns a structured error for invalid UTF-8 ZIP
  filenames. Checkpoint comparison resumes the selected live-refresh behavior
  after browser navigation while clearing the previous pair. A cached-page restore
  now retains its renderer and resize observer, resumes only eligible live
  polling, and still cancels stale work; ordinary departure releases the renderer.
  Full-startup synthetic lifecycle tests cover this repair; actual-browser and
  local-socket multi-checkpoint verification remain blocked in the cloud check.

- Documentation builds now include linked result pages and downloads with validation; optional-Node tests preserve HTTP coverage, and wheel audits include the source-observation viewer module.

- Integrated explicit opt-in author/Assembly/graph, typed-v9, P4/P6, bounded I02,
  Workset and normal-child root capabilities with native HTTP/Node read-only
  observation. Acceptance is finite; actual browser remains root/sandbox BLOCKED.
- The bridge checks locally declared context budgets after final rendering and
  retains bounded event/item type diagnostics. Tool allowlists and unknown
  submission semantics remain unchanged; no exact token or CLI output-cap guarantee.
- Added curated bilingual AutomationBench first18 and repair4 public results,
  preserving historical scores and separate conditions.

- Added opt-in source-authoritative Assembly v2 for closed ordinary-v3 graph and
  plain-v1 members, with exact source/fragment provenance, explicit shared budgets,
  final-context carrier checks, complete-request recovery and read-only exact-pair
  validation. Legacy v1 contracts remain intact; open/recursive composition,
  broader graph versions, merge and runtime adoption remain later work.

- Agent runtime profiles may now set `max_turns_per_node` to `null` to omit
  artificial per-node, tool-turn and cumulative task model-call ceilings. The
  Registry records this as explicit unmetered authority while provider retry,
  owner-stop, workspace resource and PetriNet settlement controls remain in
  force. Positive integer profiles retain their existing bounded behavior.
- Agent tasks and workflows can now bind explicitly registered native-plugin
  operations to provider-visible tool names per node or stage. Bindings admit
  exact effects, preserve per-call receipts and structured results, and keep
  legacy tasks and ordinary action records unchanged when the feature is not
  configured.
- Native and managed plugin workers now receive the harness-owned per-call
  `PluginContext.call_id`, so an external effect bridge can distinguish two
  legitimate calls to the same operation from a replay.
- Added optional exact-model reasoning-effort declarations to the user-owned
  provider catalog. Basic, DSH, Codex and OpenCode now consume the same pinned
  model/effort selection, while generated local and external adapters carry the
  selected value to the physical request without a built-in vendor model table.
- Added reproducible JB clinical-packet and 3-DOF powered-descent examples.
  Both use a user-selected exact profile, let the main agent design the graph,
  include independent business verification and show an actual accepted
  PetriNet dashboard without publishing raw Registries or private inputs.
- Added a standalone checkpoint-recovery procedure for continuing the same
  child Registry from its latest owner-stopped cut or a user-selected older
  checkpoint.
- Dashboard capture now validates the terminal/final-result pair referenced by
  current authority, including append-only Registries with prior generations.

## 0.1.0rc3 — 2026-10-30

- Published the matching Python wheel and stock DSH operator plugin for
  DSH 0.2.2-alpha.2. Installation is manual; this is a prerelease.
- See [release assets](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc3)
  and [compatibility](docs/guides/compatibility.md).

## 0.1.0rc1 — 2026-09-29

First public prerelease of the unified RPNH repository.

### Included

- Registry-governed execution with typed Petri-net declarations, markings,
  checkpoints and terminal evidence.
- Conversational main sessions plus independent child task/workflow Registries.
- User-selected checkpoint reopen, owner-stop resume and compacted conversation
  history without rewriting prior Registry evidence.
- Versioned workspace publication, per-path change history and subordinate file
  execution nets.
- User-owned provider/model catalogs, shared external/local provider adapters
  and bounded same-route transport recovery.
- Basic, Codex and OpenCode presentation frontends, plus the optional DSH host.
- Native plugins, serial/parallel/document/long-process examples and a read-only
  PetriNet dashboard with historical checkpoint navigation.

### Release boundary

- Linux and WSL2 are supported; native Windows and macOS are not supported.
- Provider and exact-model routes are not bundled. Live access depends on the
  user's own configuration and authorization.
- Codex, OpenCode and DSH integrations are version-specific; consult their
  guides before installation.
- This is a prerelease. Public declaration contracts are documented, but private
  implementation modules are not a stable SDK.

Supported versions and installation choices are described in
[compatibility](docs/guides/compatibility.md) and [releases](docs/guides/releases.md).

## Unreleased dev2026111805 candidate
Linux bootstrap defaults, observed unknown emulation retained for Basic, and unique target-Python material disambiguation. No new native qualification.
