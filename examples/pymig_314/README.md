# PYMIG-314 | CPython 3.12 to 3.14 migration review (real-model example)

This is a simulated internal review based on official public CPython documentation. The actual run used the frozen **RPNH 0.4.0** distribution in a Linux-compatible environment, with a real model through an authorized subscription bridge and a normal Basic single-worker entry. The task produced a migration review only; no service tests, production migration, or external business operation were performed.

- [Original task (Chinese)](TASK_PROMPT_ZH.md)
- [Four exact-version public sources](SOURCE_MANIFEST.json)
- [Actual first and formally settled report (Chinese)](migration-review.md)

To reproduce the task, choose your own compatible environment, model, connection, and authorized source directory. Select the four source files and task through the normal `/agent-files` or equivalent supported entry. Do not provide the grading rubric or this example answer to the working model.

## Observed execution

| Round | Actual model and tool delivery |
| --- | --- |
| 1 | Read the task; the next request received the actual task text. |
| 2 | Searched the four authorized documents. The results contained 13, 14, 1, and 6 matches; the next request received all 34 search projections. |
| 3 | Read both concurrent.futures documents in full, and a slice from multiprocessing and What's New. The next request received those actual text bodies. |
| 4 | Wrote the formal report once and completed the interaction. |

There were four observed real subscription-bridge CLI round trips, five reads (including the task text), four searches, one write, and one completion. No external business write, additional registry query, delegation, physical parallelism, or workspace command occurred; this example does not test those capabilities. Earlier setup/entry attempts failed before model execution. The normal installation and entry subsequently succeeded without replaying an already completed or unknown model call.

The managed installation was activated normally. The actual business PN firing settled, and two actual execution instances (document materialization and workspace finalization) mapped to the formal terminal state. The read-only capability-facts observation recorded four invocations and eleven associated actions; actual exposed tools were established separately from the recorded model inputs. An independently run, scoped Reader retrieved the exact same terminal report and content. It used the same authorized local OS identity in another process, not a separate OS user or a human acceptance test.

## Independent assessment and limits

The rubric was determined before execution. The result was **11/12**: eleven correct items, one required omission, zero factual errors, and zero ungraded/unknown items. The actual first report omitted that the [CPython 3.12.0 documentation](https://github.com/python/cpython/blob/v3.12.0/Doc/library/concurrent.futures.rst#L285-L290) had already announced the departure from the default fork start method in 3.14 and advised callers that need fork to select it explicitly. The source passage was present in the model's actual input. The report remains unmodified, with that omission disclosed.

Observed model usage was 107,092 input tokens (including 5,504 cached input tokens) and 4,429 output tokens (including 141 reasoning output tokens). These are CLI-visible observations, not additive subdivisions, server HTTP request counts, billing, or evidence of efficiency improvement. There is no performance baseline. This example does not establish general model capability, all optional features, production compatibility, or the repair of earlier exceptional failures.

Only the neutral task, public-source references, original business report, and this summary are shared. The private original execution evidence and operator-specific configuration are not published. The official CPython source and license links are in the [source manifest](SOURCE_MANIFEST.json).