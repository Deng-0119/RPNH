The DSH operator guide refers to the [historical compatibility notes](https://github.com/Deng-0119/RPNH/blob/f59bdb9ac0185d9a82f41c29cc620708a65b3a4f/docs/guides/compatibility.md). These notes describe earlier releases and provide no new platform qualification for 0.3.0.

### Owner-channel status observation

For an authorized child task, a socket reset or timeout can make the live Owner
snapshot unavailable even when the Registry's status was read successfully
earlier in that same status request. In that case, `status_observation` names
whether the Registry basis is `same_call_prior_read` or `unavailable`.
The prior read is durable information at that earlier point in the request,
not current active firings, a new authorization, a failure, or a completion.
Process status retains its original independent meaning. The Basic CLI status/list
and frontend status/list preserve the same distinction; no additional read,
retry, resubmission, or recovery is performed. Other channel errors and successful
live snapshots retain the original behavior.

### Basic task list/status unavailable

If an authorized task-list or selected-task status observation encounters SQLite
`SQLITE_NOTADB`, Basic reports that no complete list or task status was returned
and leaves the input loop available. It does not return a partial list, change
the selected task, retry, stop a task, repair the database, or change permission.
A separately authorized task with a known ID can still be selected using
`/switch TASK_ID` and queried with `/status`. This does not establish the failed
task's state or undo an earlier valid Registry reconciliation. Other database
errors and other commands retain their original behavior.

### Tool argument syntax diagnostics

When the existing tool argument JSON parser rejects syntax, the error now includes
a fixed reason category and the parser's one-based line and column, plus an
instruction to supply one complete JSON object. This is a parser-reported position,
not an automatic repair or guarantee of the location of a missing delimiter.
Other validation and execution errors retain their previous behavior. Original
raw arguments, rejection records, tool result bounds and recovery stay unchanged;
a very small existing output window can still omit the complete diagnostic.

### Selected turn investigation (private candidate)
For an explicitly selected existing local Run, use
`rpnh net --run RUN_DIR --selected-turn-investigation SELECTION_JSON`.
Alternatively use an already authorized opted-in v3 read HOST:
`rpnh net --read-host-config HOST_JSON --selected-turn-investigation SELECTION_JSON`,
or the corresponding independent Viewer's **Selected turn investigation** page.
The JSON names one `source_id` (registered or `local-unbound` for the direct
unbound Run), `run`, `rounds` (one or two exact neutral/attempt refs with
optional call/provider/materialization/terminal refs), and `actions` (one or
more exact v2/v3 action refs); each ref is the existing local typed triple
`entity_type, logical_id, version_id`. Set `inspect_selected_materials: true`
only when the existing source and precise material rights permit inspection.
Otherwise metadata is the default. Each round uses the same acquired source
cut and existing evidence and role checks; one target cannot borrow the proof
or authority of another. If two selected rounds have no exact observed
adjacent link, comparison is unknown. Full ordinary-read projection refers
to the requested slice, not necessarily the whole source, and is not model
visibility. Independent Reader does not infer managed-output full disclosure
without its existing specific scope. Direct Owner can use the existing
managed-result matcher only on authorized exact selected recipe and result
locators. The original single-selection commands remain unchanged. No
automatic Worker, model, write, resume, or remote access is introduced.

A returned v3 action has no recorded model-visible result reference. For the
trusted local Owner, a full/bounded/reference managed projection requires the
original settled action and its exact returned receipt plus the selected
successor registered request recipe in the same current cut, with both material
policies intact. A valid EOF-only page/locator has no content and is reference
evidence only, not a slice or repeated content. It never establishes wire
delivery or semantic use. The
independent Observer does not gain any new managed-result scope.

Ordinary Harness: a consumed length ancestor determines normal replay lineage across later pressure overlays. A necessary post-length pressure identifies its exact source overlay. Already-dispatched unknown requests retain the existing reconciliation boundary.

Ordinary Harness: an already registered in-flight compaction is reused only when the original command, immutable recipe and registered target/reduction policy agree; only the stock allowance observation can legitimately differ.

### Delegated leaf association (private candidate)
The existing exact selected metadata projection accepts the uniquely completed legal ordered action batch as well as the ordinary waiting successor. It does not open child material, widen the Reader scope, or infer physical capacity, live availability or model adoption. A missing or conflicting settlement remains unknown.

### Selected Run capability facts without a listener

A trusted local operator who may read the selected existing Run can use
`rpnh net --run RUN_DIR --capability-facts` to print the same metadata-only
JSON projection as the ordinary native Viewer's capability-facts page.
No browser, listener, model, writer, request/body inspection or additional
grant is opened. The explicit Run is required; this is not the independent
read-HOST interface and accepts no usage, selection, output or Viewer options.
A nonexistent, inaccessible or changed cut yields an error, not a partial
report or an automatic retry. Unknown capability, input provenance, live
availability and model adoption stay unknown. Existing `--execution-report`
and Viewer behavior are unchanged. For an actual declared-input-to-read
relationship, the original complete native evidence is still required;
no new inference is made from names or historical reads.
