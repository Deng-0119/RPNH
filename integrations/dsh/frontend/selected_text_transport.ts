/** Explicit selected-text presentation transport via the existing authenticated DSH command path.
 * The Python private RPC/source is the authority. Never journal file bytes or the full prompt.
 */
import type { Selection } from './rpc.ts'

export interface ChosenTextAgent {
  requestId: string
  prompt: string
  selectedFiles: Array<{ label: string; data: string }>
}
export function parseChosenTextAgent(raw: string): ChosenTextAgent {
  let doc: any
  try { doc = JSON.parse(raw) } catch { throw new Error('Invalid selected text request.') }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)
    || Object.keys(doc).length !== 3
    || typeof doc.requestId !== 'string' || !/^[A-Za-z0-9._:-]{1,160}$/.test(doc.requestId)
    || typeof doc.prompt !== 'string' || !doc.prompt.trim()
    || !Array.isArray(doc.selectedFiles) || !doc.selectedFiles.length
    || doc.selectedFiles.some((row: any) => !row || typeof row !== 'object' || Array.isArray(row)
      || Object.keys(row).length !== 2 || typeof row.label !== 'string' || typeof row.data !== 'string')) {
    throw new Error('Invalid selected text request.')
  }
  return { requestId: doc.requestId, prompt: doc.prompt, selectedFiles: doc.selectedFiles }
}
interface Port {
  request(params: Record<string, unknown>): Promise<unknown>
  refresh(): Promise<void>
  present(type: string, value: unknown): void
  publish(): void
  errorCode(error: unknown): string | undefined
}
const knownReject = new Set(['selected_text_unavailable','invalid_selected_text',
  'selected_text_too_large','invalid_request_id','invalid_params','unknown_model',
  'unknown_effort','profile_not_ready','selection_unavailable','selection_drift',
  'session_busy','request_conflict','unknown_session'])
export async function runChosenTextAgent(
    request: ChosenTextAgent, commandId: string, selection: Selection, port: Port) {
  const safe = { requestId: request.requestId, fileCount: request.selectedFiles.length }
  // This event can be shown to followers; only the explicit request identity
  // and selected file count, never payload/labels/file paths or prompt.
  const finish = (kind: 'success'|'error', value: Record<string,unknown>) => {
    const result = { kind, text: JSON.stringify({ ...safe, ...value }, null, 2) }
    try { port.present('command/done', { commandId, ...result }); port.publish() }
    catch { return { commandId, result: { kind, text: JSON.stringify({ ...safe, ...value, presentation:'unknown' }, null, 2) } } }
    return { commandId, result }
  }
  try {
    port.present('command/run', { commandId, name: 'rpnh-agent-text-files',
      args: 'Selected request '+request.requestId+'; files '+safe.fileCount, source: {kind:'user'} })
  } catch { return { commandId, result:{kind:'error',text:JSON.stringify({...safe,observation:'rejected_before_dispatch',code:'presentation_not_ready'})} } }
  let reply: any
  try { reply = await port.request({ ...request, ...selection }) }
  catch (error) {
    const code = port.errorCode(error) ?? 'transport_or_application_error'
    return finish('error', { observation: knownReject.has(code)?'rejected_before_dispatch':'native_submission_unknown',code })
  }
  if (!reply || typeof reply.task_id!=='string' || reply.kind!=='single_agent'
      || reply.status!=='launch_registered_not_terminal') {
    return finish('error',{observation:'native_submission_unknown',code:'unexpected_native_receipt'})
  }
  let refresh = 'observed'
  try { await port.refresh() } catch { refresh = 'unknown' }
  // No unrelated native value fields can escape into the presentation journal.
  return finish('success',{observation:'launch_registered_not_terminal',
    native_reply:{task_id:reply.task_id,kind:reply.kind,status:reply.status},refresh})
}


// The existing command transport returns this view only to the current
// requester. It deliberately takes no selection, mutation, journal or refresh.
export function parseSelectedTextReceiptId(value: string): string {
  if (!/^[A-Za-z0-9._:-]{1,160}$/.test(value)) throw new Error('Invalid selected text request identity.')
  return value
}
export async function observeChosenTextReceipt(
    requestId: string, commandId: string,
    request: (params: Record<string, unknown>) => Promise<unknown>) {
  const unknown = { requestId, observation: 'unavailable_or_unknown' }
  let reply: unknown
  try { reply = await request({ requestId }) }
  catch { return { commandId, result: { kind: 'error' as const, text: JSON.stringify(unknown) } } }
  const row = reply as any
  if (row?.requestId === requestId && row.observation === 'launch_registered_not_terminal'
      && typeof row.native_reply?.task_id === 'string'
      && /^task-[0-9a-f]{12}$/.test(row.native_reply.task_id)
      && row.native_reply.kind === 'single_agent'
      && row.native_reply.status === 'launch_registered_not_terminal') {
    return { commandId, result: { kind: 'success' as const, text: JSON.stringify({
      requestId, observation: 'launch_registered_not_terminal',
      native_reply: { task_id: row.native_reply.task_id, kind: 'single_agent',
        status: 'launch_registered_not_terminal' },
    }) } }
  }
  return { commandId, result: { kind: 'error' as const, text: JSON.stringify(unknown) } }
}
