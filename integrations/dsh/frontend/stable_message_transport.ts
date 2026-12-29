/** Private explicit selected child-message transport. Native authority stays in Python. */
export const DIRECT_RESULT_KIND = 'rpnh/selected-message-direct-result/v1'
const explicit = /^[A-Za-z0-9._:-]{1,160}$/
export type SelectedAction = 'message-prepare' | 'message' | 'message-receipt'
export type Selected = { kind: 'selected'; task: string; action: SelectedAction; requestId: string;
  arguments: string; referenceText?: string }
export type SelectedParse = Selected | { kind: 'invalid' } | { kind: 'other' }

/** Only the prepared JSON *text* crosses JS. No JSON parsing of its integers. */
export function parseSelectedMessage(args: string): SelectedParse {
  const header = args.match(/^([A-Za-z0-9._:-]{1,160})[ \t]+(message-prepare|message-receipt|message)(?:[ \t]+([\s\S]*))?$/)
  if (!header) return { kind: 'other' }
  const task = header[1]!, action = header[2]! as SelectedAction, rest = header[3] ?? ''
  if (action === 'message-prepare') {
    if (!explicit.test(rest)) return { kind: 'invalid' }
    return { kind: 'selected', task, action, requestId: rest, arguments: task + ' ' + action }
  }
  const identity = rest.match(/^([A-Za-z0-9._:-]{1,160})[ \t]([\s\S]*)$/)
  if (!identity) return { kind: 'invalid' }
  const material = identity[2]!
  // Locate only the complete outer object boundary, without parsing a number
  // or mistaking a literal delimiter within a JSON string for the body separator.
  let depth = 0, quoted = false, escaped = false, separator = -1
  if (material[0] !== '{') return { kind: 'invalid' }
  for (let i = 0; i < material.length; i++) {
    const c = material[i]!
    if (quoted) {
      if (escaped) escaped = false
      else if (c === '\\') escaped = true
      else if (c === '"') quoted = false
    } else if (c === '"') quoted = true
    else if (c === '{' || c === '[') depth++
    else if (c === '}' || c === ']') {
      depth--
      if (depth === 0) { separator = i + 1; break }
    }
  }
  if (separator <= 0 || material.slice(separator, separator + 4) !== ' :: ') return { kind: 'invalid' }
  const referenceText = material.slice(0, separator), body = material.slice(separator + 4)
  if (!body.trim()) return { kind: 'invalid' }
  // The original Python selected command owns [TARGET :: ]TEXT and quoting.
  // Remove only our explicit outer delimiter; do not interpret the native body.
  return { kind: 'selected', task, action, requestId: identity[1]!,
    arguments: task + ' ' + action + ' ' + body, referenceText }
}
const nativeStates = new Set(['PREPARED', 'QUEUED', 'DELIVERED', 'UNKNOWN',
  'TARGET_DELETED', 'TARGET_UNRECEIVABLE', 'REJECTED_OR_UNKNOWN'])
const preDispatch = new Set(['invalid_params', 'invalid_request_id', 'invalid_arguments',
  'selected_message_reference_required', 'unsupported_command_input'])
export type PrivateReply = { status: string | null; nativeReplyText: string; messageReferenceText?: string }
export type PrivateHooks = {
  request(params: Record<string, unknown>): Promise<unknown>;
  refresh(): Promise<unknown>;
  present(type: string, data: Record<string, unknown>): void;
  publish(): void;
  errorCode(error: unknown): string | undefined;
}
export function isPrivateReply(value: unknown): value is PrivateReply {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false
  const v = value as Record<string, unknown>
  return typeof v.nativeReplyText === 'string'
    && (v.status === null || typeof v.status === 'string')
    && (v.messageReferenceText === undefined || typeof v.messageReferenceText === 'string')
}
export async function runSelectedMessage(
    selected: Selected, commandId: string, selection: Record<string, unknown>, hooks: PrivateHooks) {
  const { task, action, requestId } = selected
  hooks.present('command/run', { commandId, name: 'rpnh-task',
    args: task + ' ' + action + ' ' + requestId, source: { kind: 'user' } })
  const privateResult: Record<string, unknown> = {
    format: DIRECT_RESULT_KIND, task, action, requestId,
  }
  let kind: 'success' | 'error' = 'error', status = 'UNKNOWN'
  try {
    const value = await hooks.request({ name: 'rpnh-task', arguments: selected.arguments,
      requestId, ...selection, selectedMessageTextTransport: true,
      ...(selected.referenceText === undefined ? {} : { messageReference: selected.referenceText }) })
    if (!isPrivateReply(value)) privateResult.observation = 'native_reply_shape_unknown'
    else {
      status = value.status === null ? 'UNKNOWN' : nativeStates.has(value.status) ? value.status : 'UNKNOWN'
      privateResult.observation = 'native_reply_observed'
      // Both strings are exact opaque native JSON, not parsed or re-encoded.
      privateResult.nativeReplyText = value.nativeReplyText
      if (value.messageReferenceText !== undefined) privateResult.messageReferenceText = value.messageReferenceText
      kind = status === 'PREPARED' || status === 'QUEUED' || status === 'DELIVERED' ? 'success' : 'error'
      let refresh = 'observed'
      try { await hooks.refresh() } catch { refresh = 'unknown' }
      privateResult.refresh = refresh
    }
  } catch (error) {
    const code = hooks.errorCode(error)
    privateResult.observation = code !== undefined && preDispatch.has(code)
      ? 'rejected_before_dispatch' : 'native_submission_unknown'
    // Native error text might contain request material. Only recognized public
    // code or generic unknown is displayed, never the raw exception/reference.
    privateResult.code = code !== undefined && preDispatch.has(code) ? code : 'transport_or_application_error'
  }
  privateResult.status = status
  try {
    // Published only this safe marker/status. Full direct result belongs to
    // the initiating authorized command return, not followers or journal.
    hooks.present('command/done', { commandId, kind,
      text: 'Private selected message: ' + task + ' ' + action + ' ' + requestId
        + ' — ' + status + '. See the initiating browser receipt.' })
    hooks.publish()
  } catch { privateResult.presentation = 'unknown' }
  return { commandId, result: { kind, text: JSON.stringify(privateResult, null, 2) } }
}
