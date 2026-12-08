# Local candidate results — 2026-12-08

[中文](RESULTS_ZH.md)

Synthetic inventory, real local native tasks on WSL2/Linux, CPython 3.12.14.
The retained run progressed across private candidate iterations; this is a
recovery qualification, not a fresh twenty-task run of the final wheel.

| Check | Observed result |
| --- | --- |
| Installed discovery/export | Explicit ID `large_team_grouped_bom_mini`; source checkout not required |
| Two-task gate | Two original child Registry links; A shortage 2, B shortage 1, total 3 |
| Offline QA fixture | B-v1 returned, B-v2 accepted, stale B-v1 refused; fixture labels only |
| Final business | 8 preparations + 8 checks + 4 audits = 20 successful independent tasks; eight-group total 15 |
| Parent registration | 24 launch links: 22 attached + 2 launch-registered; four original uninitialized launches have no run-execution-authority record, checkpoint, provider attempt, terminal evidence, final index or settlement; they are not completed work |
| Native completion | All 20 selected tasks have their own exact result/evidence refs, one terminal evidence, one final-result index, and one final complete settlement |
| Settlement event accounting | 23 total: 21 complete (19 single-node completions + H draft/worker completions) and 2 interrupted H firings; each terminal result has exactly one matching final complete settlement |
| Ordinary lookup | All 20 `rpnh net --run … --format json --result-evidence` commands exited 0; the CLI's business status remains `not_checked` |
| Independent business check | Recomputed original input and exact adopted preparation/check versions; PASS |
| Original Registry readback | Parent cut H96/E6, original attached links and child settlements; PASS |
| H shift handoff | Original task ID preserved; stop/checkpoint/resume followed by unique completion |
| External provider scope | All 29 physical attempt specifications use `backend=local_process`; external provider attempts 0 |
| OS exit observations | Final controller exit 0; child OS exit code observed 0 for 13, unknown for 7; native completion is checked separately |

The original worker manifests at readback show these versions. They are not
claims that each task's complete history used one unchanged installation:

| Private candidate version | Selected task manifests |
| --- | ---: |
| `0.2.0.dev11+large.team.1` | 2 |
| `0.2.0.dev11+large.team.2` | 2 |
| `0.2.0.dev11+large.team.3` | 3 |
| `0.2.0.dev11+large.team.4` | 13 |

## Failures and retained recovery

1. `team.1` passed the two-task gate. Its first scale attempt failed when original
   concurrent child Registry reconciliation reported an unreadable attached
   Registry. Four launches C–F had not initialized; their original registrations
   and databases were preserved. Four explicit successor assignments were
   permitted only after original read-only zero-execution checks.
2. `team.2` retained successful C/D results. D's normal terminal socket closure
   raced a controller status read; the controller failed even though D had
   already completed. `team.3` reads the original persisted terminal status and
   reuses these completions.
3. H's original draft output request was rejected because the deterministic
   adapter used `draft.result` instead of the declared symbolic output port.
   The first requests/errors and original adapter were preserved. The task-owned
   active adapter at the original exported path was then patched to parse the
   actual declaration. That path/configuration and original task specification
   were retained; unchanged wheel bytes do not mean unchanged active script.
   `team.4` continued H's original safe checkpoint and completed the run. H retains
   both interrupted firings and both completed stages; its unique terminal result
   must not be confused with a single total settlement event.

Business execution used the initial exported package, then the installed build
iterations 5 (`team.2`), 6 (`team.3`) and 7 (`team.4`). Intermediate builds 3/4
were installation checks without business execution. The final documentation
package is checked by export and read-only validation against the same retained
Registry; completed business is not rerun for repackaging.

## Timing observations

Times below are original controller event observations. Durations use each
attempt's recorded monotonic clock. They exclude interpreter/session setup and
final cleanup and are not complete process runtimes.

| Attempt | UTC first → last observed event | Monotonic seconds | Exit |
| --- | --- | ---: | ---: |
| Two-task gate | 11:58:02.959 → 11:58:36.555 | 31.526 | 0 |
| Scale 1 | 12:01:41.921 → 12:01:45.644 | 3.723 | 1 |
| Scale 2 | 12:09:46.176 → 12:10:22.625 | 34.195 | 1 |
| Scale 3 | 12:12:19.706 → 12:15:28.095 | 176.966 | 1 |
| Scale 4 | 12:18:38.892 → 12:24:41.872 | 343.947 | 0 |

The recorded UTC endpoint span is 1,598.913 seconds and includes interruptions,
debugging, packaging and review. UTC endpoint differences and monotonic
measurements differ; they are not interchangeable. Complete process wall time,
CPU time and separately measured downtime are unknown. Repeated observations
of old completions are not additional work or a throughput measurement.

## Scope

The merged result is the final audit child's own exact-version read and
settlement. It is not a parent PN join, native PN `parent_child` causal relation,
formal cross-Registry product adoption, external human approval, or isolated
role permissions. All roles use the same local owner. The B-v1/B-v2 correction
is an offline QA fixture, separate from real A/B preparation outputs and the
real H checkpoint handoff. Browser behavior, five-second HTTP performance,
production workloads, public release and a fresh final-version twenty-task
cold run were not tested. Private paths, raw Registries and private receipts
are not included in this installed example.
