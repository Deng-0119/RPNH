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

## v0.4.0 — ordinary Harness source (2026-12-29)

- Adds ordinary task/session operations, selected execution reports, opt-in prompt/file/workflow reuse, checkpoint continuation, retained read context, mixed-tool effect ordering and selected transport/diagnostic improvements. Optional features retain existing selection and authority boundaries.
- The [PYMIG-314 example](examples/pymig_314/README.md) preserves the original task, source manifest, and actual first deliverable on the frozen 0.4.0 media: one real local Worker using a subscription bridge (four recorded CLI round trips), actual registered settlement, and independent authorized Reader. Independent business review scored 11/12; one historical CPython warning was omitted. No claim of universal efficiency or full feature coverage.
- Source synchronization and package distribution are distinct. See the [release list](https://github.com/Deng-0119/RPNH/releases) and [npm versions](https://www.npmjs.com/package/rpnh-bootstrap?activeTab=versions) for actual availability. Use the exact released standard sdist to reproduce the distribution source; the repository retains historical examples and documentation not necessarily in that sdist. Enterprise-platform candidates and later private development versions are not part of this release.

## v0.2.0

- **Basic: independent Agents and self-authored Skills.** Use `/agent-profile FILE -- PROMPT` to choose a single Worker role and, optionally, one explicit local Skill directory with `SKILL.md`. Tool selections can narrow the existing HOST-approved list; a profile or Skill does not create a grant or select a provider. `/task ID audit` reads the selected task’s terminal and result references without opening the body. It is not business acceptance.
- **MCP and plug-in inspection.** Provide an explicit local MCP tool selection to `rpnh plugins … list` or `check`. The list reports declarations, not runtime availability or actual calls. `rpnh plugins inspect --wheel FILE` reads inert metadata from a local wheel without installing or loading it. Plain `inspect` does not accept MCP selection.
- **Optional Hooks and finite schedules.** Basic can explicitly attach a terminal-settlement observer to one task and poll, wait, or detach. Idle notices require the optional terminal dependency; attachment does not replay old settlements or create a durable notification service. The schedule command targets at most one eligible UTC slot, with no managed tools in the scheduled role; an explicitly selected slot keeps its own grace window and is never replaced by an adjacent slot.
- **Viewer and Checker.** With contribution follow enabled, the Viewer can follow current frames; when returning from history, it waits for a valid live response before leaving the pinned view. An access refusal stops contribution follow and clears contribution evidence. The existing Owner-side content contract has a read-only Checker preview for the exact proposed outcome. A preview is not submission, settlement, or a public Checker command.
- **Installation planning.** Human-readable output now explains that a local candidate cannot replace a published installation in place or cross versions in the same root. Use a separate root; compatible same-version local reconfiguration remains distinct. The plan’s JSON, exit codes, and install rules are unchanged.
- **Grouped BOM example.** Adds the exportable `large_team_grouped_bom_mini` catalog entry with 14 files: fictional inputs, a deterministic local adapter, bilingual run/recovery instructions, independent recomputation, and original Registry readback. Historical WSL2 work completed 20 independent tasks across four pre-release builds, with four uninitialized launches excluded. The final v0.2.0 wheel was checked for catalog and example closure. This was not a fresh 20-task run on the final wheel, a parent PN join, a production result, or a five-second performance test.

**Validated scope.** The final `rpnh_harness-0.2.0-py3-none-any.whl` passed a clean offline install and dependency check on WSL2 Linux x86-64 with CPython 3.12.14. In one ordinary Basic task, the same Worker read the explicitly selected Skill, called a local stdio MCP tool, and produced one Registry terminal and exact result. The `audit` and `result` references agreed. The task used a deterministic local test adapter with zero external model calls. Hook, Schedule, Viewer browser behavior, native Windows/macOS, other platforms, real external providers, and production-scale performance were not validated on this final wheel.

## v0.2.0.dev11+large.team.4 (private example candidate, not released)

- **Installed example:** Adds `large_team_grouped_bom_mini` with fictional BOM inputs, a deterministic local process adapter, bilingual run/recovery guides, independent business recomputation and original Registry readback. The retained local run completed 20 independent child tasks after three preserved failures across four candidate versions; four uninitialized launches remain separately recorded. The final merged result belongs to an audit child, not a parent PN join. Fresh final-version twenty-task startup, Browser and five-second HTTP performance remain untested.

## v0.2.0.dev11 (private candidate, not released)

- **Installation plan:** Human-readable output explains that a local candidate cannot replace a published installation or cross versions in the same root. Same-version reconfiguration requires a compatible existing local candidate. JSON, exit codes, and installation rules are unchanged.
- **Viewer:** Returning from history or following contributions no longer presents a failed or old response as live. The Viewer keeps the pinned position until a valid live response arrives. An access refusal stops following and clears contribution evidence. These behaviors were checked in Chromium with retained data and injected response faults, not with a live multi-user service.

## v0.2.0.dev10 (private candidate, not released)

- **Basic:** `/task ID audit` shows the current terminal evidence and result references for a task in the selected session without reading the result body, granting access, or recording a business review. Existing `status` and `result` behavior is unchanged.

## v0.2.0.dev9 (private candidate, not released)

- **Fixed:** An explicitly selected UTC schedule slot keeps its own grace window even when an adjacent slot is also due; genuinely expired slots are still skipped and are never replaced by a different slot.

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
