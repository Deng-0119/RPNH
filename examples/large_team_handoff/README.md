# Grouped BOM: real tasks and a shift handoff

[中文](README_ZH.md)

This example reconciles fictional inventory. Each part is compared separately;
a surplus of B-100 cannot offset the missing B-200. The fixed two-group input
has shortages A-100 = 2 and B-200 = 1, total 3. `expected.json` illustrates this
answer. The verifier recomputes the original input without reading that file.

Export from the installed candidate and enter the exported root:

```bash
rpnh examples export --example large_team_grouped_bom_mini --output "$PWD/bom-example"
cd bom-example
SAMPLE="$PWD/examples/large_team_handoff"
python -B "$SAMPLE/verify_result.py" --input "$SAMPLE/input.json" --compute
python -B "$SAMPLE/verify_qa.py"
```

The first command only calculates reference data. The QA fixture preserves
A-v1, the incomplete B-v1, and corrected B-v2. It returns B-v1 and refuses its
stale reference after accepting B-v2. These labels are offline fixture labels,
not Registry versions or actual reviewer decisions.

## Start two independent tasks

Use Python 3.11+ from the same environment as `rpnh-harness`. Runtime requires
Linux/POSIX process and Unix-socket support. The included deterministic local
adapter runs actual Worker processes and Registry tasks; it calls no external model/provider
and needs no account or credentials. Running the following commands creates
local business state. Choose a new short absolute `WORK` path for Unix sockets.

```bash
WORK="/absolute/short/bom-run"
python -B "$SAMPLE/run.py" prepare --root "$WORK"
python -B "$SAMPLE/run.py" run --root "$WORK" --size 2
cp "$WORK/native_receipts.json" "$WORK/two-task-receipts.json"
python -B "$SAMPLE/verify_result.py" --input "$WORK/input.json" \
  --receipts "$WORK/two-task-receipts.json" --two-task
python -B "$SAMPLE/verify_native.py" --root "$WORK" --expect-count 2
```

Preparation generates eight fixed groups A–H so the same run can later grow.
The first stage launches only the A and B preparation tasks under one real
MainSession. `jobs.json` records their native task IDs and run directories;
`receipts-2.json` retains the original status and result observations.
The copied `two-task-receipts.json` keeps the two-task observation available
after scale continuation updates `native_receipts.json`. Read each
through the ordinary installed command, substituting a run directory printed
in `jobs.json`:

```bash
rpnh net --run /absolute/child/run --format json --result-evidence
```

The main-session attachment is an original child Registry link. It does not
assert a native PetriNet `parent_child` causal edge or a parent PN join. The
read-only original Registry verifier used for acceptance is separate from this
business-data checker.

## Continue the same run to twenty tasks

```bash
python -B "$SAMPLE/run.py" resume --root "$WORK" --size 20
python -B "$SAMPLE/verify_result.py" --input "$WORK/input.json" \
  --result "$WORK/merged.json" --receipts "$WORK/native_receipts.json"
python -B "$SAMPLE/verify_native.py" --root "$WORK" --expect-count 20
```

This reuses completed A/B results, then adds six preparations, eight independent
checks, and four audits: twenty independently addressable tasks in total.
One preparation has a draft checkpoint, is stopped, and resumes the same task
from that checkpoint as a simulated next shift. The final audit consumes the
exact checked versions for all eight groups. Its merged result is an audit
child result, not a claim that the MainSession's own PN settled a business join.
All roles run under the local owner; they are not twenty human identities or
permission-isolated organizations. The generated eight-group total is 15.

`receipts-20.json` retains native statuses/results. `native_receipts.json` is a
normalized observation for the business checker. The checker independently
recomputes every adopted preparation/check and the merged report, and compares
exact result/evidence version references. Missing groups, wrong quantities,
wrong groups, duplicate adoption and stale references fail. Unknown or refused
access is not accepted as completion. A manually invented receipt file cannot
prove a run: authenticate original references through the native Registry APIs.

If interrupted, retain the whole `WORK` directory and resume it with the same
command. Do not repeat `prepare`, remove state, or redo completed tasks to
change a result. Logs retain each attempt and the handoff stop/resume receipts.
A terminal worker is immutable; a new revision needs a legitimate successor,
not rewriting a settled artifact. The offline B-v1/B-v2 QA demonstration does
not claim that a real task went through that correction cycle.

### Recover a launch that never initialized

A stopped task with a checkpoint resumes its original task ID. A dead launch
with no run-execution-authority record, checkpoint, firing, provider attempt or settlement
cannot use that path. After checking its original Registry in read-only mode,
the runner can explicitly launch a successor for that assignment:

```bash
python -B "$SAMPLE/run.py" resume --root "$WORK" --size 20 \
  --replace-incomplete prepare-C --replace-incomplete prepare-D \
  --replace-incomplete prepare-E --replace-incomplete prepare-F
```

These four names apply to the retained local acceptance failure, not a normal
fresh run. The original task specs, registrations and Registries remain intact;
each successor's original task specification records its predecessor. A task
with any execution evidence is refused for this replacement path. The native
verifier for that specific retained run needs `--expect-count 20
--uninitialized-count 4`. Fresh twenty-task runs use `--expect-count 20` with
the default zero uninitialized tasks. Count all registrations separately from
successful business tasks; never call four empty registrations completed work.

For other synthetic inputs, use `generate_input.py --groups 8 --output new.json`
and `prepare --input new.json` on a new root. The twenty-task runner requires
eight groups. Arbitrary worker protocol changes require editing the local
adapter; it is not a general model or production workload. Browser operation,
five-second HTTP performance and native PN parent settlement are separate
acceptance scopes and are not established by these commands.

[Local candidate results and measured limits](RESULTS.md)
