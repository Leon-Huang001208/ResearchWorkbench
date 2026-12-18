/** Native DataHub bridge. Provider parsing and immutable snapshots live in DataHub. */
import { constants, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { open, lstat, realpath } from 'node:fs/promises';
import { basename, isAbsolute, join } from 'node:path';
import { trustedDirectory, trustedSearchActivities } from './research-tools.mjs';

export const name = 'research-data-tools';
export const inject = ['tools', 'sessions'];
const TOOLS = JSON.parse(
  readFileSync(new URL('./datahub-tools-schema.json', import.meta.url), 'utf8'),
).tools;
const MAX_BYTES = 1048576;
const MAX_ERROR_BYTES = 4096;
// Stable product codes only: never relay vendor text or arbitrary identifiers.
const SAFE_ERROR_CODES = new Set([
  'invalid_request', 'invalid_resource', 'internal_error',
  'data_source_unavailable', 'data_capability_unsupported', 'data_operation_unsupported',
  'local_data_bridge_offline', 'data_capability_not_integrated', 'data_capability_unavailable',
  'data_pit_unavailable', 'data_query_deadline', 'data_source_authorization_changed',
  'warehouse_read_rejected', 'warehouse_write_rejected',
  'warehouse_query_rejected', 'warehouse_upstream_overlap_conflict', 'warehouse_upstream_anchor_missing',
  'data_cache_authorization_changed',
  'data_not_equivalent', 'invalid_asset', 'invalid_adjustment', 'invalid_frequency',
  'data_contract_missing', 'data_contract_invalid', 'data_state_unknown',
  'data_dependency_unavailable', 'data_semantics_not_equivalent', 'data_semantics_unverified',
  'capability_data_unavailable', 'model_tool_capability_unverified',
  'capability_disabled', 'source_scope_excluded',
  'automation_trial_not_requested', 'automation_trial_scope_denied',
  'automation_trial_conflict', 'automation_trial_unknown', 'automation_version_conflict',
  'automation_busy', 'automation_run_busy', 'automation_control_denied',
  'research_quality_contract_missing', 'research_quality_check_limit',
  'research_report_version_binding_failed',
  'research_source_target_denied', 'research_source_redirect_invalid',
  'research_source_http_unavailable', 'research_source_content_unsupported',
  'research_source_encoding_unsupported', 'research_source_size_limit',
  'research_source_body_unavailable', 'research_source_redirect_limit',
  'research_source_fetch_failed', 'research_source_integrity_failed',
  'research_source_scope_denied', 'research_source_identity_unknown',
  'research_source_count_limit', 'research_source_arguments_invalid',
  'research_source_call_inactive',
  'knowledge_binding_required', 'knowledge_library_access_revoked',
  'knowledge_sync_disabled', 'knowledge_sync_binding_required',
  'knowledge_current_version_changed', 'knowledge_hit_session_mismatch',
  'knowledge_hit_identity_mismatch', 'knowledge_session_unconfirmed',
  'knowledge_current_query_budget', 'knowledge_current_chunk_budget',
  'knowledge_maintenance_busy', 'knowledge_credentials_unavailable',
  'knowledge_run_not_authorized', 'knowledge_run_not_active',
  'knowledge_native_turn_unverified', 'knowledge_document_outside_scope',
  'knowledge_scope_identity_mismatch', 'knowledge_original_changed',
  'knowledge_chunks_changed',
]);

function isPlainJsonValue(value, depth = 0) {
  if (depth > 32) return false;
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return true;
  if (typeof value === 'number') return Number.isFinite(value) && !Object.is(value, -0);
  if (Array.isArray(value)) {
    if (value.length > 5000) return false;
    for (let index = 0; index < value.length; index++) {
      if (!Object.hasOwn(value, index) || !isPlainJsonValue(value[index], depth + 1)) return false;
    }
    return true;
  }
  if (typeof value === 'object') {
    const proto = Object.getPrototypeOf(value);
    if (proto !== null && proto !== Object.prototype) return false;
    return Object.values(value).every(item => isPlainJsonValue(item, depth + 1));
  }
  return false;
}

function validSchema(value, schema) {
  if (!schema || typeof schema !== 'object') return false;
  if (Array.isArray(schema.oneOf)) {
    let matches = 0;
    for (const branch of schema.oneOf) {
      if (validSchema(value, branch)) matches++;
    }
    return matches === 1;
  }
  if (!schema.type) return isPlainJsonValue(value);
  if (schema.type === 'string') {
    return (
      typeof value === 'string' &&
      (!schema.enum || schema.enum.includes(value)) &&
      (!Object.hasOwn(schema, 'const') || value === schema.const)
    );
  }
  if (schema.type === 'number') {
    return (
      typeof value === 'number' &&
      Number.isFinite(value) &&
      !Object.is(value, -0) &&
      (!schema.enum || schema.enum.includes(value)) &&
      (!Object.hasOwn(schema, 'const') || value === schema.const)
    );
  }
  if (schema.type === 'integer') {
    return (
      typeof value === 'number' &&
      Number.isSafeInteger(value) &&
      !Object.is(value, -0) &&
      (!schema.enum || schema.enum.includes(value)) &&
      (!Object.hasOwn(schema, 'const') || value === schema.const)
    );
  }
  if (schema.type === 'boolean') {
    return (
      typeof value === 'boolean' &&
      (!schema.enum || schema.enum.includes(value)) &&
      (!Object.hasOwn(schema, 'const') || value === schema.const)
    );
  }
  if (schema.type === 'null') {
    return (
      value === null &&
      (!schema.enum || schema.enum.includes(value)) &&
      (!Object.hasOwn(schema, 'const') || value === schema.const)
    );
  }
  if (schema.type === 'array') {
    if (!Array.isArray(value) || value.length > 5000) return false;
    const itemSchema = schema.items || {};
    for (let index = 0; index < value.length; index++) {
      if (!Object.hasOwn(value, index) || !validSchema(value[index], itemSchema)) return false;
    }
    return true;
  }
  if (schema.type === 'object') {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
    const proto = Object.getPrototypeOf(value);
    if (proto !== null && proto !== Object.prototype) return false;
    const props = schema.properties || {};
    if (schema.additionalProperties === false && Object.keys(value).some(key => !Object.hasOwn(props, key))) {
      return false;
    }
    if ((schema.required || []).some(key => !Object.hasOwn(value, key) || value[key] === undefined)) {
      return false;
    }
    return Object.entries(value).every(([key, item]) =>
      Object.hasOwn(props, key) ? validSchema(item, props[key]) : validSchema(item, {}),
    );
  }
  return false;
}

function stableToolRequest(toolName, args, spec) {
  if (!args || typeof args !== 'object' || Array.isArray(args)) {
    throw Error('Business data arguments must be an object');
  }
  const properties = spec.parameters?.properties || {};
  const required = spec.parameters?.required || [];
  if (Object.keys(args).some(key => !Object.hasOwn(properties, key))) {
    throw Error('Only registered business data arguments are accepted');
  }
  for (const key of required) {
    if (!Object.hasOwn(args, key) || args[key] === undefined) {
      throw Error(`Business data argument ${key} is required`);
    }
  }
  for (const [key, schema] of Object.entries(properties)) {
    if (!Object.hasOwn(args, key)) continue;
    const value = args[key];
    if (value === undefined) continue;
    if (!validSchema(value, schema)) {
      throw Error(`Business data argument ${key} has an invalid type`);
    }
  }
  const policySourceKey = spec.policy_source_field || 'source';
  const businessFieldSet = new Set(spec.business_fields || []);
  const source = Object.hasOwn(args, policySourceKey) ? args[policySourceKey] : undefined;
  const allowFallback = Object.hasOwn(args, 'allow_fallback') ? args.allow_fallback : undefined;
  const refreshArg = Object.hasOwn(args, 'refresh') ? args.refresh : undefined;
  const purpose = Object.hasOwn(args, 'purpose') ? args.purpose : undefined;
  const quality = Object.hasOwn(args, 'quality') ? args.quality : undefined;
  // A constituent effective date is not a point-in-time policy cutoff.
  const dateArg = Object.hasOwn(args, 'as_of') ? args.as_of : undefined;
  const asOf = businessFieldSet.has('as_of') ? undefined : dateArg;
  if (toolName === 'get_index_constituents') {
    // The pinned DSH schema subset cannot express integer bounds.
    for (const [key, max] of [['page', 9999], ['page_size', 500]]) {
      if (Object.hasOwn(args, key) && (args[key] < 1 || args[key] > max)) {
        throw Error(`Invalid constituent pagination: ${key} must be between 1 and ${max}`);
      }
    }
    if (dateArg != null || (Object.hasOwn(args, 'view') && args.view === 'retrospective')) {
      const date = dateArg?.replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith('0000') ||
          !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date) {
        throw Error('Invalid constituent effective date, expected YYYY-MM-DD or YYYYMMDD');
      }
    }
  }
  if (source !== undefined && (typeof source !== 'string' || !/^[a-z0-9_]{1,64}$/.test(source))) {
    throw Error('Data source is not a registered identifier');
  }
  if (allowFallback !== undefined && typeof allowFallback !== 'boolean') {
    throw Error('allow_fallback must be boolean');
  }
  if (refreshArg !== undefined && typeof refreshArg !== 'boolean') {
    throw Error('refresh must be boolean');
  }
  if (purpose !== undefined && !['display', 'research', 'backtest'].includes(purpose)) {
    throw Error('purpose is invalid');
  }
  if (quality !== undefined && !['strict', 'allow_stale'].includes(quality)) {
    throw Error('quality is invalid');
  }
  if (quality === 'allow_stale' && purpose !== 'display') {
    throw Error('Only display queries may allow stale data');
  }
  if (
    asOf !== undefined &&
    (typeof asOf !== 'string' ||
      asOf.length > 64 ||
      !/(?:Z|[+-]\d{2}:\d{2})$/.test(asOf) ||
      !Number.isFinite(Date.parse(asOf)) ||
      Date.parse(asOf) > Date.now())
  ) {
    throw Error('Historical cutoff must be a known time with timezone');
  }
  if (purpose === 'backtest' && asOf === undefined) {
    throw Error('Backtests require an explicit historical cutoff');
  }
  const policyKeys = new Set([policySourceKey, 'allow_fallback', 'refresh', 'purpose', 'quality', 'as_of']);
  const parameters = Object.fromEntries(
    Object.entries(args).filter(
      ([key, value]) =>
        value !== undefined && (businessFieldSet.has(key) || key === 'request_id' || !policyKeys.has(key)),
    ),
  );
  const raw = JSON.stringify(parameters);
  if (Buffer.byteLength(raw) > 32768) {
    throw Error('Business data arguments exceed size limit');
  }
  const refresh = Boolean(refreshArg);
  return {
    tool_name: toolName,
    arguments: parameters,
    ...(refresh ? { refresh: true } : {}),
    ...(source === undefined ? {} : { source }),
    ...(allowFallback === undefined ? {} : { allow_fallback: allowFallback }),
    ...(purpose === undefined ? {} : { purpose }),
    ...(quality === undefined ? {} : { quality }),
    ...(asOf === undefined ? {} : { as_of: asOf }),
  };
}

export async function privateControl(root) {
  const canonical = await realpath(root);
  const dir = join(canonical,'.control');
  const parent = await lstat(dir);
  const checkPosix = process.platform !== 'win32';
  const checkUid = typeof process.getuid === 'function';
  if (!parent.isDirectory() || parent.isSymbolicLink() || (checkPosix && (parent.mode & 0o077)) || (checkUid && parent.uid !== process.getuid())) throw Error('Private DataHub directory is unsafe');
  const handle = await open(join(dir,'datahub.json'),constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0) | (constants.O_NONBLOCK ?? 0));
  try {
    const info = await handle.stat();
    if (!info.isFile() || info.nlink !== 1 || (checkPosix && (info.mode & 0o077)) || (checkUid && info.uid !== process.getuid()) || info.size > 4096) throw Error('Private DataHub file is unsafe');
    const after = await lstat(dir);
    if (after.ino !== parent.ino || after.dev !== parent.dev || after.isSymbolicLink()) throw Error('Private DataHub directory changed');
    const buffer = Buffer.alloc(4097); const {bytesRead} = await handle.read(buffer,0,buffer.length,0);
    if (bytesRead > 4096) throw Error('Private DataHub configuration exceeds its cap');
    const value = JSON.parse(buffer.subarray(0,bytesRead).toString('utf8'));
    const url = new URL(value.url);
    if (url.protocol !== 'http:' || !['127.0.0.1','[::1]'].includes(url.hostname) || !url.port || /[@?#]/.test(value.url) || url.username || url.password || !['','/'].includes(url.pathname) || typeof value.token !== 'string' || !/^[A-Za-z0-9_-]{43,128}$/.test(value.token)) throw Error('Private DataHub origin or token is invalid');
    return {url:url.origin,token:value.token};
  } finally {await handle.close();}
}

/** Non-secret connection facts over the existing instance-private channel. */
export async function readModelConnection(root, signal) {
  const control = await privateControl(root);
  const timeout = AbortSignal.timeout(4000);
  const response = await fetch(`${control.url}/api/research/internal/data/model-connection`, {
    headers: { 'X-Research-Data-Key': control.token }, redirect: 'error',
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  });
  if (!response.ok || !response.body) { await response.body?.cancel(); throw Error('compatible_configuration_unavailable'); }
  const reader = response.body.getReader();
  try {
    let text = '', bytes = 0;
    const decoder = new TextDecoder('utf-8', { fatal: true });
    for (;;) {
      const part = await reader.read(); if (part.done) break;
      bytes += part.value.byteLength;
      if (bytes > 4096) throw Error('compatible_configuration_unavailable');
      text += decoder.decode(part.value, { stream: true });
    }
    const value = JSON.parse(text);
    if (!value || Object.keys(value).join(',') !== 'connection' || (value.connection !== null && (typeof value.connection !== 'object' || Array.isArray(value.connection)))) throw Error('compatible_configuration_unavailable');
    return value.connection;
  } finally { try { await reader.cancel(); } catch { throw Error('compatible_configuration_unavailable'); } }
}

/** Finite Office operations use the existing private loopback authentication. */
export async function executeDocumentTool(ctx, exec, config, args) {
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  // Native supervisor: 180s operation + 10s coordination, then response delivery.
  // This does not change Host phase deadlines or execution cancellation.
  const waitMilliseconds = args.mode === 'native' ? 195000 : 35000;
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(waitMilliseconds)]);
  const response = await fetch(control.url + '/api/research/internal/data/document-operation', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token },
    body: JSON.stringify({ ...args, session_id: basename(cwd) }),
    redirect: 'error', credentials: 'omit', signal,
  });
  return boundedJson(response, signal);
}

/** Read only an identity registered by this native session's real search. */
export async function executeResearchSource(ctx, exec, config, args) {
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  if (!/^[a-zA-Z0-9_.-]{1,120}$/.test(exec.agent.session.header.id) || !/^[a-zA-Z0-9_.:-]{1,120}$/.test(exec.callId)) throw Error('Native call identity is invalid');
  const identity = { session_id: basename(cwd), call_id: `${exec.agent.session.header.id}:${exec.callId}` };
  const search_activities = await trustedSearchActivities(ctx, exec, config);
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(30000)]);
  const headers = { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token };
  let cancellation;
  const cancel = () => cancellation ??= (async () => {
    try {
      const response = await fetch(control.url + '/api/research/internal/data/research-source/cancel', {
        method: 'POST', headers, body: JSON.stringify(identity), redirect: 'error', credentials: 'omit', signal: AbortSignal.timeout(2500),
      });
      const result = await boundedJson(response, AbortSignal.timeout(2500));
      if (result?.status !== 'cancelled') throw Error('cancel unverified');
      return true;
    } catch { ctx.logger.warn('research_source_cancel_unverified'); return false; }
  })();
  signal.addEventListener('abort', cancel, { once: true });
  try {
    signal.throwIfAborted();
    const response = await fetch(control.url + '/api/research/internal/data/research-source', {
      method: 'POST', headers, body: JSON.stringify({ ...args, ...identity, search_activities }),
      redirect: 'error', credentials: 'omit', signal,
    });
    const value = await boundedJson(response, signal);
    if (args.operation === 'list') {
      if (!Array.isArray(value?.sources) || value.sources.length > 140) throw Error('research_source_response_invalid');
    } else {
      const handle = args.source_id.startsWith('dossier:') ? args.source_id : null;
      const suffix = handle ? createHash('sha256').update(handle).digest('hex').slice(0,24) : null;
      const identityValid = handle ? value?.source?.dossier_handle === handle && new RegExp(`^(?:file|web|dataset):${suffix}$`).test(value?.source?.id || '') : value?.source?.id === args.source_id;
      if (!identityValid || value.observation_id !== value.source.id ||
        typeof value.content !== 'string' || value.content.length > 24000 ||
        !/^[a-f0-9]{64}$/.test(value.source.sha256 || '')) throw Error('research_source_response_invalid');
    }
    signal.throwIfAborted();
    return value;
  } catch (error) {
    if (!(await cancel())) throw Error('research_source_cancel_unverified');
    throw error;
  } finally { signal.removeEventListener('abort', cancel); if (cancellation) await cancellation; }
}

/** Check Host-observed evidence; model arguments cannot control quality state. */
export async function executeResearchQuality(ctx, exec, config) {
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(10000)]);
  const response = await fetch(control.url + '/api/research/internal/data/research-quality', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token },
    body: JSON.stringify({ session_id: basename(cwd), operation: 'check' }),
    redirect: 'error', credentials: 'omit', signal,
  });
  const value = await boundedJson(response, signal);
  if (!value || !['passed', 'incomplete', 'invalid'].includes(value.status) || !Array.isArray(value.issues) ||
      !Number.isSafeInteger(value.repair_count) || value.repair_count < 0 || value.repair_count > 1 ||
      typeof value.may_repair !== 'boolean' || !value.contract || typeof value.contract !== 'object' || Array.isArray(value.contract) ||
      (value.may_repair && (value.status !== 'incomplete' || value.repair_count !== 1))) throw Error('research_quality_response_invalid');
  return value;
}

/** Current-user knowledge uses the same private Host channel and trusted lineage. */
export async function executeKnowledgeTool(ctx, exec, config, operation, args) {
  if (!['query','read'].includes(operation)) throw Error('knowledge_arguments_invalid');
  const cwd = await trustedDirectory(ctx,exec,config);
  const callerSession = exec.agent.session.header.id;
  if (typeof callerSession !== 'string' || !/^[A-Za-z0-9_.-]{1,120}$/.test(callerSession)) throw Error('knowledge_native_identity_invalid');
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  const signal = AbortSignal.any([exec.signal,AbortSignal.timeout(30000)]);
  const session_id = basename(cwd);
  const field = operation === 'query' ? 'query' : 'hit_id';
  const response = await fetch(control.url + `/api/research/internal/data/knowledge-${operation}`, {
    method:'POST',headers:{'Content-Type':'application/json','X-Research-Data-Key':control.token,
      'X-Research-Native-Session':callerSession},
    body:JSON.stringify({session_id,[field]:args[field]}),redirect:'error',credentials:'omit',signal,
  });
  // Eight 16K-character excerpts can exceed 256 KiB once encoded as UTF-8.
  const value = await boundedJson(response,signal,1024*1024);
  if (value?.session_id !== session_id) throw Error('knowledge_response_invalid');
  const project = row => {
    if (!row || typeof row !== 'object' || !/^[a-f0-9]{64}$/.test(row.hit_id || '') ||
        row.source_id !== `knowledge:${row.hit_id}` || typeof row.title !== 'string' || row.title.length > 1000 ||
        typeof row.snippet !== 'string' || row.snippet.length > 16000 ||
        !/^[a-f0-9]{64}$/.test(row.sha256 || '') || !Number.isSafeInteger(row.document_version) || row.document_version < 1 ||
        !['current','changed','superseded','deleted'].includes(row.source_status) || row.historical_eligible !== false ||
        !Array.isArray(row.limitations) || row.limitations.length > 20 || row.limitations.some(item=>typeof item !== 'string' || !/^[a-z][a-z0-9_]{0,79}$/.test(item)) ||
        !row.locator || typeof row.locator !== 'object' || Array.isArray(row.locator) ||
        Object.keys(row.locator).some(key=>!['chunk_index','start_at','end_at'].includes(key)) ||
        Object.values(row.locator).some(item=>item !== null && (!Number.isSafeInteger(item) || item < 0))) throw Error('knowledge_response_invalid');
    return Object.fromEntries(['hit_id','source_id','title','snippet','locator','sha256','document_version','source_status','historical_eligible','limitations'].map(key=>[key,row[key]]));
  };
  signal.throwIfAborted();
  if (operation === 'query') {
    if (value.generated_answer !== false || !Array.isArray(value.items) || value.items.length > 8) throw Error('knowledge_response_invalid');
    return {items:value.items.map(project),generated_answer:false};
  }
  if (value.hit_id !== args.hit_id || typeof value.content !== 'string' || value.content.length > 16000) throw Error('knowledge_response_invalid');
  return {...project(value),content:value.content};
}

async function waitForResponse(operation, signal) {
  if (signal.aborted) return Promise.race([operation, Promise.reject(signal.reason)]);
  let onAbort;
  const aborted = new Promise((_resolve, reject) => {
    onAbort = () => reject(signal.reason);
    signal.addEventListener('abort', onAbort, { once: true });
  });
  try { return await Promise.race([operation, aborted]); }
  finally { signal.removeEventListener('abort', onAbort); }
}

async function readResponsePart(reader, signal) {
  signal.throwIfAborted();
  return waitForResponse(reader.read(), signal);
}

async function discardErrorBody(body, signal) {
  // A stream-controlled cleanup error must not replace the safe HTTP failure.
  try { if (body) await waitForResponse(body.cancel(), signal); } catch { signal.throwIfAborted(); }
}

async function responseErrorCode(response, signal) {
  const mediaType = response.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase();
  const length = response.headers.get('content-length');
  if (mediaType !== 'application/json' || !response.body ||
      (length !== null && (!/^\d+$/.test(length) || Number(length) > MAX_ERROR_BYTES))) {
    await discardErrorBody(response.body, signal); signal.throwIfAborted(); return '';
  }
  const reader = response.body.getReader(); const chunks = []; let size = 0;
  try {
    for (;;) {
      const { done, value } = await readResponsePart(reader, signal); if (done) break;
      size += value.byteLength; if (size > MAX_ERROR_BYTES) return '';
      chunks.push(value);
    }
    signal.throwIfAborted();
    const value = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)));
    const code = value?.error?.code;
    return typeof code === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(code) && SAFE_ERROR_CODES.has(code) ? code : '';
  } catch { signal.throwIfAborted(); return ''; }
  finally { await discardErrorBody(reader, signal); }
}

export async function boundedJson(response, signal, maxBytes = MAX_BYTES) {
  if (!Number.isSafeInteger(maxBytes) || maxBytes < 1 || maxBytes > 4 * 1024 * 1024) {
    await response.body?.cancel(); throw Error('DataHub response size limit is invalid');
  }
  if (response.redirected || (response.status >= 300 && response.status < 400)) {
    await discardErrorBody(response.body, signal); throw Error(`DataHub request failed (HTTP ${response.status})`);
  }
  if (!response.ok) {
    const code = await responseErrorCode(response, signal);
    throw Error(`DataHub request failed (HTTP ${response.status})${code ? `: ${code}` : ''}`);
  }
  if (!response.headers.get('content-type')?.includes('application/json') || !response.body || Number(response.headers.get('content-length')) > maxBytes) {await response.body?.cancel();throw Error('DataHub response type or size is invalid');}
  const reader=response.body.getReader();const chunks=[];let size=0;
  try {
    while(true) {signal.throwIfAborted();const {done,value}=await readResponsePart(reader, signal);if(done)break;size+=value.byteLength;if(size>maxBytes)throw Error('DataHub response size exceeds limit');chunks.push(value);}
  } finally {await reader.cancel();}
  signal.throwIfAborted();
  const value=JSON.parse(Buffer.concat(chunks).toString('utf8'));
  return value;
}

/** Propose only over the existing authenticated instance-private channel. */
export async function executeAutomationDraft(ctx, exec, config, args) {
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(10000)]);
  const response = await fetch(control.url + '/api/research/internal/data/automation-draft', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token },
    body: JSON.stringify({ session_id: basename(cwd), body: args }),
    redirect: 'error', credentials: 'omit', signal,
  });
  return boundedJson(response, signal);
}

/** Act over the existing authenticated instance-private channel. */
export async function executeAutomationAction(ctx, exec, config, args) {
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(10000)]);
  const response = await fetch(control.url + '/api/research/internal/data/automation-action', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token },
    body: JSON.stringify({ session_id: basename(cwd), ...args }),
    redirect: 'error', credentials: 'omit', signal,
  });
  return boundedJson(response, signal);
}

function smallResult(value) {
  if (!value || typeof value.dataset_id !== 'string' || typeof value.source !== 'string' || !/^[a-z0-9_]{1,64}$/.test(value.source) || !['complete','snapshot','empty','partial','failed'].includes(value.status) || !Array.isArray(value.files) || !Array.isArray(value.sample) || value.sample.length > 3 || !Number.isSafeInteger(value.row_count)) throw Error('DataHub response schema is invalid');
  const keys=['dataset_id','source','provider','capability','attempted_sources','source_url','schema_version','status','row_count','provider_total','pages_fetched','pagination_complete','requested_range','actual_range','retrieved_at','as_of','cache_hit','fields','missing','limitations','manifest_sha256','query','provider_query','coverage','data_success'];
  const manifest=Object.fromEntries(keys.filter(key=>key in value).map(key=>[key,value[key]]));
  if ('data_success' in value && typeof value.data_success !== 'boolean') throw Error('DataHub quality result is invalid');
  const metadata=value.provider_metadata;
  if (metadata && typeof metadata === 'object' && !Array.isArray(metadata)) {
    const selected={};
    const upstreams = new Set(['sina','eastmoney','baostock','akshare','wind','tinysoft']);
    if (Object.hasOwn(metadata,'upstream_id')) {
      if (!upstreams.has(metadata.upstream_id)) throw Error('DataHub upstream is invalid');
      selected.upstream_id=metadata.upstream_id;
    }
    if (Object.hasOwn(metadata,'actual_upstreams')) {
      if (!Array.isArray(metadata.actual_upstreams) || metadata.actual_upstreams.length>6 || metadata.actual_upstreams.some(value=>!upstreams.has(value))) throw Error('DataHub upstreams are invalid');
      selected.actual_upstreams=[...metadata.actual_upstreams];
    }
    if (Object.hasOwn(metadata,'upstream_attempts')) {
      if (!Array.isArray(metadata.upstream_attempts) || metadata.upstream_attempts.length>2 || metadata.upstream_attempts.some(value=>!value || !upstreams.has(value.upstream) || !['complete','failed','empty','partial'].includes(value.status))) throw Error('DataHub upstream attempts are invalid');
      selected.upstream_attempts=metadata.upstream_attempts.map(value=>({upstream:value.upstream,status:value.status}));
    }
    for (const key of ['warehouse_hit','warehouse_persisted','historical_point_in_time','quality_accepted','formal_backtest_eligible']) {
      if (Object.hasOwn(metadata,key)) {
        if (typeof metadata[key] !== 'boolean') throw Error('DataHub metadata is invalid');
        selected[key]=metadata[key];
      }
    }
    for (const [key, allowed] of [['storage_form',['provider_native_snapshot']],['availability_basis',['first_observed']]]) {
      if (Object.hasOwn(metadata,key)) {
        if (!allowed.includes(metadata[key])) throw Error('DataHub storage contract is invalid');
        selected[key]=metadata[key];
      }
    }
    for (const key of ['observed_at','captured_as_of']) {
      if (Object.hasOwn(metadata,key)) {
        if (metadata[key] !== null && (typeof metadata[key] !== 'string' || metadata[key].length>64 || !Number.isFinite(Date.parse(metadata[key])))) throw Error('DataHub capture time is invalid');
        selected[key]=metadata[key];
      }
    }
    for (const key of ['warehouse_version','warehouse_snapshot_sha256','warehouse_scope_digest','warehouse_semantics_digest']) {
      if (Object.hasOwn(metadata,key)) {
        if (typeof metadata[key] !== 'string' || !/^[a-f0-9]{64}$/.test(metadata[key])) throw Error('DataHub version is invalid');
        selected[key]=metadata[key];
      }
    }
    if (Object.hasOwn(metadata,'execution_attempts')) {
      if (!Array.isArray(metadata.execution_attempts) || metadata.execution_attempts.length>4) throw Error('DataHub attempts are invalid');
      selected.execution_attempts=metadata.execution_attempts.map(attempt=>{
        if (!attempt || typeof attempt.source !== 'string' || !/^[a-z0-9_]{1,64}$/.test(attempt.source) || !['complete','snapshot','empty','partial','failed'].includes(attempt.status) || typeof attempt.quality_accepted !== 'boolean' || !Number.isSafeInteger(attempt.duration_ms) || attempt.duration_ms<0 || (attempt.failure_code!==null && (typeof attempt.failure_code!=='string' || !/^[a-z0-9_]{1,128}$/.test(attempt.failure_code)))) throw Error('DataHub attempt is invalid');
        return {source:attempt.source,status:attempt.status,quality_accepted:attempt.quality_accepted,duration_ms:attempt.duration_ms,failure_code:attempt.failure_code};
      });
    }
    if (Object.keys(selected).length) manifest.provider_metadata=selected;
  }
  return {dataset_id:value.dataset_id,source:value.source,status:value.status,
    manifest_json:JSON.stringify(manifest),
    files_json:JSON.stringify(value.files.map(({name,path,sha256})=>({name,path,sha256}))),sample_json:JSON.stringify(value.sample)};
}

/** Same authenticated loopback channel; scope only, never credentials. */
export async function nativeAdmission(ctx, exec, config, loaded = false, packStart = false) {
  const cwd = await trustedDirectory(ctx, exec, config);
  const control = await privateControl(config.researchRoot);
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(4000)]);
  const body = { session_id: basename(cwd), tool_name: exec.name };
  if (exec.name === 'research_run_script' && exec.arguments?.pack_execution !== undefined) {
    body.pack_execution = exec.arguments.pack_execution;
    body.call_id = exec.callId;
    body.pack_start = packStart;
  }
  if (exec.name === 'research_run_script' && exec.arguments?.method_execution !== undefined) {
    body.method_execution = exec.arguments.method_execution;
    body.call_id = exec.callId;
    body.pack_start = packStart;
  }
  if (exec.name === 'research_read_source') {
    if (['list','read'].includes(exec.arguments?.operation)) body.source_operation = exec.arguments.operation;
    if (typeof exec.arguments?.source_id === 'string') body.source_id = exec.arguments.source_id;
  }
  if (exec.name === 'skill' || exec.nativeSkillName !== undefined) {
    const name = exec.name === 'skill' ? exec.arguments?.name : exec.nativeSkillName;
    if (typeof name !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,159}$/.test(name)) throw Error('skill_admission_invalid');
    body.native_name = name;
    if (loaded) body.loaded = true;
  }
  const response = await globalThis.fetch(control.url + '/api/research/internal/data/skill-preflight', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Data-Key': control.token },
    body: JSON.stringify(body), redirect: 'error', credentials: 'omit', signal,
  });
  const result = await boundedJson(response, signal);
  if (!result || !['available','limited','unavailable','unverified'].includes(result.status) ||
      typeof result.admitted !== 'boolean' || result.admitted !== ['available','limited'].includes(result.status) ||
      !Array.isArray(result.missing) || !Array.isArray(result.omitted_sections)) throw Error('skill_admission_state_invalid');
  return result;
}

/** Managed tool completion only; credentials never enter the Python process. */
export async function completePackExecution(ctx, exec, config, binding, result) {
  exec.signal.throwIfAborted();
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  exec.signal.throwIfAborted();
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(4000)]);
  const body = JSON.stringify({session_id:basename(cwd),execution_id:binding.execution_id,call_id:exec.callId,result});
  signal.throwIfAborted();
  const response = await globalThis.fetch(control.url + '/api/research/internal/data/pack-completion', {
    method: 'POST', headers: {'Content-Type':'application/json','X-Research-Data-Key':control.token},
    body,
    redirect:'error',credentials:'omit',signal,
  });
  const value = await boundedJson(response, signal);
  if (!value || !['saved','failed','cancelled'].includes(value.state)) throw Error('pack_completion_unverified');
  return value;
}

/** Fixed owned-method completion uses the same private transport, separate ledger. */
export async function completeMethodExecution(ctx, exec, config, binding, result) {
  exec.signal.throwIfAborted();
  const cwd = await trustedDirectory(ctx, exec, config);
  exec.signal.throwIfAborted();
  const control = await privateControl(config.researchRoot);
  exec.signal.throwIfAborted();
  const signal = AbortSignal.any([exec.signal, AbortSignal.timeout(4000)]);
  const body = JSON.stringify({kind:'owned-method',session_id:basename(cwd),execution_id:binding.execution_id,call_id:exec.callId,result});
  signal.throwIfAborted();
  const response = await globalThis.fetch(control.url + '/api/research/internal/data/pack-completion', {
    method:'POST',headers:{'Content-Type':'application/json','X-Research-Data-Key':control.token},
    body,
    redirect:'error',credentials:'omit',signal,
  });
  const value = await boundedJson(response, signal);
  if (!value || !['saved','failed','cancelled'].includes(value.state)) throw Error('method_completion_unverified');
  return value;
}

export function apply(ctx, config) {
  if (typeof config?.researchRoot !== 'string' || !isAbsolute(config.researchRoot)) throw Error('Public data requires an absolute research root');
  if (!Array.isArray(config.enabledTools)) throw Error('Public data enabledTools must be an array');
  const enabledTools=new Set();
  for (const toolName of config.enabledTools) {
    if (typeof toolName !== 'string' || !Object.hasOwn(TOOLS,toolName)) throw Error(`Public data enabledTools contains unknown tool: ${toolName}`);
    if (enabledTools.has(toolName)) throw Error(`Public data enabledTools contains duplicate tool: ${toolName}`);
    enabledTools.add(toolName);
  }
  const outputKeys=['dataset_id','source','status','manifest_json','files_json','sample_json'];
  const ownedNews = ['rwb_query_latest_cls_news',{
    description:'读取CLS最新有界快照，先limit后按正文casefold子串过滤；empty仅表示当前有界快照无匹配，不证明全市场无新闻。',
    parameters:{type:'object',properties:{query:{type:'string',maxLength:2000},limit:{type:'integer',minimum:1,maximum:100}},required:[],additionalProperties:false},
  }];
  for (const [toolName, spec] of [...Object.entries(TOOLS),ownedNews]) {
    const owned = toolName === 'rwb_query_latest_cls_news';
    if (!enabledTools.has(owned ? 'get_financial_news' : toolName)) continue;
    ctx.tools.register({
      name:toolName,
      description:`${spec.description}。工具注册不代表当前来源可调用；每次由 DataHub 核对适配、配置、依赖及权限并保存会话隔离快照。data_source_unavailable、data_operation_unsupported 或 data_not_equivalent 时须核对来源与参数；data_capability_not_integrated 表示来源尚未适配；data_capability_unavailable 表示当前来源条件未满足，不要重复相同请求或改写查询反复尝试，须说明缺口。其他工具仍须符合本任务批准范围，不得隐式扩大权限。`,
      parameters:spec.parameters,
      output:{schema:{type:'object',properties:Object.fromEntries(outputKeys.map(key=>[key,{type:'string'}])),required:outputKeys,additionalProperties:false},render(_args,value){return [{type:'text',text:JSON.stringify(value)}];}},
      async execute(args,exec) {
        let toolRequest;
        if (owned) {
          if (!args || typeof args !== 'object' || Array.isArray(args) || Object.keys(args).some(key=>!['query','limit'].includes(key)) || (Object.hasOwn(args,'query') && (typeof args.query !== 'string' || args.query.length>2000 || /[\x00-\x1f]|:\/\//.test(args.query) || args.query.trim().toLowerCase().startsWith('www.'))) || (Object.hasOwn(args,'limit') && (!Number.isSafeInteger(args.limit) || args.limit<1 || args.limit>100))) throw Error('owned_news_arguments_invalid');
        } else toolRequest=stableToolRequest(toolName,args,spec);
        exec.signal.throwIfAborted();
        const cwd=await trustedDirectory(ctx,exec,config);exec.signal.throwIfAborted();
        if (!/^[a-zA-Z0-9_.-]{1,120}$/.test(exec.agent.session.header.id) || !/^[a-zA-Z0-9_.:-]{1,120}$/.test(exec.callId)) throw Error('Native call identity is invalid');
        const identity={session_id:basename(cwd),call_id:`${exec.agent.session.header.id}:${exec.callId}`};
        const control=await privateControl(config.researchRoot);exec.signal.throwIfAborted();
        const headers={'Content-Type':'application/json','X-Research-Data-Key':control.token};
        const signal=AbortSignal.any([exec.signal,AbortSignal.timeout(22000)]);
        let cancellation;
        const cancel=()=>cancellation ??= (async()=>{try {const response=await globalThis.fetch(control.url+'/api/research/internal/data/cancel',{method:'POST',headers,body:JSON.stringify(identity),redirect:'error',credentials:'omit',signal:AbortSignal.timeout(2500)});await response.body?.cancel();if(!response.ok)throw Error('cancel rejected');} catch {ctx.logger.warn('datahub_cancel_not_confirmed');}})();
        signal.addEventListener('abort',cancel,{once:true});
        ctx.logger.info('business_data_request_started tool=%s',toolName);
        try {
          const response=await globalThis.fetch(control.url+'/api/research/internal/data/business-query',{method:'POST',headers,body:JSON.stringify(owned ? {...identity,request_kind:'owned-latest-cls-news-v1',arguments:args} : {...identity,...toolRequest}),redirect:'error',credentials:'omit',signal});
          const result=smallResult(await boundedJson(response,signal));
          ctx.logger.info('business_data_request_completed tool=%s',toolName);return result;
        } catch(error) {await cancel();ctx.logger.warn('business_data_request_failed tool=%s type=%s',toolName,error.name);throw error;}
        finally {signal.removeEventListener('abort',cancel);if(cancellation)await cancellation;}
      },
    });
  }
}
