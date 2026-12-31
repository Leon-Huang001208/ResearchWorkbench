import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { Badge, Button, Field, StatusBanner } from './components';
import { resolveCurrentAccountId } from './device-prefs';
import { ShellIcon } from './icons';
import { withReportsBase } from './reports/report-workspace-helpers';
import { LocalReportImportControl, LocalReportPickerModal } from './rsi/LocalReportPickerModal';
import { RsiAdminGrantDrawer } from './rsi/RsiAdminGrantDrawer';
import { stageUrl } from './rsi-navigation';
import './styles/research-drafts.css';

export { LocalReportImportControl, LocalReportPickerModal };

type Reference = { source_id: string; version: string };
export type Source = Reference & {
  title: string; origin: string; href: string; sample: boolean; sample_note?: string; allowed_use: string; output_location: string;
};
export type UploadResponse = {
  source: Source;
  upload: { owner: string; sha256: string; filename: string; size_bytes: number; uploaded_at: string };
};
const MAX_UPLOAD_BYTES = 30 * 1024 * 1024;
export type Draft = {
  id: string; status: 'draft'; source: Source; question: string; as_of: string; next_step: string;
};
const reasons = {
  source_denied: '未获材料授权，请联系材料提供方。',
  source_revoked: '材料授权已撤销，请重新申请访问权限。',
  source_missing: '原件或所选版本缺失，请核对原始链接。',
};
export type Restricted = Pick<Draft, 'id' | 'status'> & { reason: keyof typeof reasons };
type Preview = { source: Source; matches: Draft[]; alternatives: Source[] };
type Props = { entry: 'today' | 'reports' | 'projects'; children?: ReactNode };
type Screen =
  | { kind: 'loading' | 'unavailable' }
  | { kind: 'ready' | 'sources'; items: Source[] }
  | { kind: 'projects'; items: (Draft | Restricted)[] }
  | { kind: 'report' | 'preview' | 'new'; preview: Preview }
  | { kind: 'edit' | 'saved'; draft: Draft }
  | { kind: 'error'; message: string; restricted?: Restricted };

const directory = '#/reports?view=local';
const reportLink = (source: Source) => source.sample ? source.href : `${directory}&${new URLSearchParams(reference(source))}`;
const projects = '#/fingpt?view=projects';
const reference = ({ source_id, version }: Reference) => ({ source_id, version });
const detailPath = (id: string) => `/${encodeURIComponent(id)}`;
export const currentHash = () => globalThis.window?.location?.hash ?? '';
export function subscribe(notify: () => void) {
  window.addEventListener('hashchange', notify);
  window.addEventListener('focus', notify);
  return () => {
    window.removeEventListener('hashchange', notify);
    window.removeEventListener('focus', notify);
  };
}

// Use the host's request transport, including page identity, timeout and safe logging.
export async function request<T>(path: string, signal: AbortSignal, body?: object, method = body ? 'POST' : 'GET'): Promise<T> {
  const account = resolveCurrentAccountId();
  const url = new URL(withReportsBase('/static/core.mjs'), window.location.origin);
  const core = await import(/* @vite-ignore */ url.href);
  signal.throwIfAborted();
  if (account !== resolveCurrentAccountId()) throw new DOMException('账号已切换', 'AbortError');
  return core.createAPI().request(`/research-drafts${path}`, {
    prefix: withReportsBase('/api/research'), signal, body, method,
    readOnly: path === '/preview', userAction: Boolean(body),
  });
}

function capacityReached(error: unknown) {
  const response = error as { status?: number; code?: string } | undefined;
  return response?.status === 409 && response.code === 'draft_capacity';
}

function failure(error: unknown) {
  if (capacityReached(error)) return '当前账号已达 10,000 次草稿保存上限。输入已保留，请联系管理员。';
  const { status, code } = (error ?? {}) as { status?: number; code?: keyof typeof reasons };
  if (code && Object.hasOwn(reasons, code)) return reasons[code];
  if (status === 401 || status === 403) return '当前账号无权访问，请确认登录状态和材料授权。';
  if (status === 404) return '项目或所选版本不可用，请核对链接和账号。';
  if (status === 409) return '保存请求已变更，请重新打开项目并核对最新内容。';
  if (status === 422) return '请核对材料版本、研究问题和研究时点。';
  return '';
}

export function ResearchDrafts({ entry, children }: Props) {
  const hash = useSyncExternalStore(subscribe, currentHash, () => '');
  const account = useSyncExternalStore(subscribe, resolveCurrentAccountId, () => '');
  if (!globalThis.window?.location) return <>{children}</>;
  if (entry === 'reports' && hash && !/^#\/reports(?:[/?]|$)/.test(hash)) return null;
  const params = new URLSearchParams(hash.slice(hash.indexOf('?') + 1));
  const detail = entry === 'reports' && (params.has('source_id') || params.has('version'));
  // A partial or ambiguous historical link must never open the device directory.
  const single = (name: string) => params.getAll(name).length === 1 ? params.get(name)! : '';
  const source = detail ? { source_id: single('source_id'), version: single('version') } : undefined;
  return <>
    <DraftPanel key={JSON.stringify([account, hash])} entry={entry} account={account} hash={hash} source={source} />
    {!detail && children}
  </>;
}

export function PdfUploadControl({ current, onUploaded }: {
  current: () => boolean;
  onUploaded?: (source: Source) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const active = useRef<AbortController | null>(null);
  const [uploading, setUploading] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');
  useEffect(() => () => active.current?.abort(), []);

  async function handleFile(file: File | undefined) {
    if (!file || uploading || !current()) return;
    setFeedback('');
    setError('');
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError('仅支持上传 PDF 原件（.pdf）。');
      return;
    }
    if (file.size <= 0) {
      setError('所选 PDF 文件为空。');
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError('单个 PDF 不得超过 30 MB。');
      return;
    }
    const controller = active.current = new AbortController();
    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const result = await request<UploadResponse>('/uploads', controller.signal, form, 'POST');
      if (controller.signal.aborted || !current()) return;
      setFeedback(`已上传 ${result.source.title} · 版本 ${result.source.version.slice(0, 12)}`);
      onUploaded?.(result.source);
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      const { status, code, message } = (err ?? {}) as { status?: number; code?: string; message?: string };
      if (status === 403 && code === 'upload_identity_required') {
        setError('上传真实原件需要已核实的独立账号。');
      } else {
        setError(message || failure(err) || '上传 PDF 失败，请核对文件后重试。');
      }
    } finally {
      active.current = null;
      if (!controller.signal.aborted && current()) setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  }

  return <div className="rsi-upload-control" data-rsi-upload="">
    <input
      ref={inputRef}
      type="file"
      accept="application/pdf,.pdf"
      className="rsi-upload-input"
      aria-label="上传研报 PDF"
      data-rsi-upload-input=""
      onChange={event => { void handleFile(event.currentTarget.files?.[0]); }}
    />
    <div className="rwb-draft-actions">
      <Button
        size="sm"
        variant="secondary"
        pending={uploading}
        disabled={uploading}
        data-rsi-upload-btn=""
        onClick={() => inputRef.current?.click()}
      >
        {uploading ? '正在上传…' : '上传 PDF'}
      </Button>
    </div>
    {feedback && <StatusBanner tone="success" data-rsi-upload-feedback="">{feedback}</StatusBanner>}
    {error && <StatusBanner tone="danger" data-rsi-upload-error="">{error}</StatusBanner>}
  </div>;
}

function DraftPanel({ entry, account, hash, source }: Props & { account: string; hash: string; source?: Reference }) {
  const [screen, setScreen] = useState<Screen>({ kind: 'loading' });
  const [uploadNotice, setUploadNotice] = useState('');
  const [adminDrawerOpen, setAdminDrawerOpen] = useState(false);
  const active = useRef<AbortController | null>(null);
  const current = () => account === resolveCurrentAccountId() && hash === currentHash();

  async function load(read: (signal: AbortSignal) => Promise<Screen>) {
    if (!current()) return;
    active.current?.abort();
    const controller = active.current = new AbortController();
    setScreen({ kind: 'loading' });
    try {
      const next = await read(controller.signal);
      if (!controller.signal.aborted && current()) setScreen(next);
    } catch (error) {
      if (!controller.signal.aborted && current()) {
        const { status, code } = (error ?? {}) as { status?: number; code?: string };
        if (status === 403 && (code === 'draft_identity_required' || (!source && !code?.startsWith('source_')))) {
          setScreen({ kind: 'unavailable' });
        } else {
          setScreen({ kind: 'error', message: failure(error) || '暂时无法读取研究项目，请重试。' });
        }
      }
    }
  }

  const listSources = (forceSources = false) => load(async signal => ({
    kind: entry === 'today' && !forceSources ? 'ready' : 'sources',
    items: (await request<{ items: Source[] }>('/sources', signal)).items,
  }));
  const handleUploaded = (uploaded: Source) => {
    setUploadNotice(`已上传 ${uploaded.title} · 版本 ${uploaded.version.slice(0, 12)}`);
    if (entry === 'projects') {
      void openPreview(uploaded, 'preview');
    } else {
      void listSources(true);
    }
  };
  const handleLocalImported = (imported: Source) => {
    setUploadNotice(`已导入 ${imported.title} · 版本 ${imported.version.slice(0, 12)}`);
    if (entry === 'projects') {
      void openPreview(imported, 'preview');
    } else {
      void listSources(true);
    }
  };
  const openPreview = (ref: Reference, kind: 'preview' | 'report') => load(async signal => {
    if (!ref.source_id || !ref.version) return { kind: 'error', message: '研报链接缺少唯一的来源或版本，请核对链接。' };
    const preview = await request<Preview>('/preview', signal, reference(ref));
    return { kind, preview };
  });
  const resume = (id: string) => load(async signal => {
    const draft = await request<Draft | Restricted>(detailPath(id), signal);
    return 'reason' in draft ? { kind: 'error', restricted: draft, message: reasons[draft.reason] } : { kind: 'edit', draft };
  });
  function reset() {
    active.current?.abort();
    if (source) return openPreview(source, 'report');
    // Preview and tenant pages share the same account fields. Let the server confirm access.
    if (entry !== 'projects') return listSources();
    return load(async signal => ({
      kind: 'projects', items: (await request<{ items: (Draft | Restricted)[] }>('', signal)).items,
    }));
  }
  useEffect(() => {
    void reset();
    return () => active.current?.abort();
  }, []); // The parent remounts for each account and route.

  const editor = (material: Source, draft?: Draft) => <DraftEditor
    source={material} draft={draft} current={current} onCancel={reset} onResult={setScreen}
  />;
  const rows = (items: (Draft | Restricted)[]) => items.map(item => (
    <div className="rwb-draft-row" key={item.id} data-draft-id={item.id}>
      <div className="rwb-draft-copy">
        {'reason' in item ? <strong>{reasons[item.reason]}</strong> : <>
          <strong>{item.question}</strong>
          <span>{item.source.title} · 版本 {item.source.version} · {item.as_of} · 下一步 {item.next_step}</span>
        </>}
        <span>草稿 · {item.id}</span>
      </div>
      {!('reason' in item) && <a href={stageUrl('evidence', item.id)}>原文证据</a>}
      <Button size="sm" disabled={'reason' in item} onClick={() => resume(item.id)}>续接</Button>
    </div>
  ));
  return <section className={entry === 'projects' ? 'rwb-drafts rwb-sp-ops-section rwb-drafts-projects-v3' : 'rwb-drafts'} data-research-drafts={entry} aria-label="研究草稿">
    {entry === 'projects' && <div className="rwb-sp-ops-sec-head rwb-drafts-v3-head">
      <h2 className="rwb-sp-ops-sec-title">
        策略研究草稿
        {screen.kind === 'projects' && screen.items.length > 0 && (
          <span className="rwb-sp-ops-sec-sub">{screen.items.length} 项</span>
        )}
      </h2>
      <div className="rwb-drafts-v3-actions">
        <a href="#/fingpt?view=projects&rsi=evidence" data-rsi-open-workbench="">进入策略研究</a>
        <details className="rwb-projects-v3-popover" data-rsi-drafts-more="">
          <summary
            className="rwb-button rwb-button-ghost rwb-button-sm rwb-projects-v3-icon-trigger"
            aria-label="策略草稿更多操作"
            data-tooltip="更多操作"
          >
            <ShellIcon name="more" className="ui-icon" />
          </summary>
          <div className="rwb-projects-v3-popover-panel rwb-drafts-v3-menu">
            <Button
              size="sm"
              variant="ghost"
              data-rsi-projects-admin-grants=""
              onClick={() => setAdminDrawerOpen(true)}
            >
              授权与数据绑定
            </Button>
            {!source && screen.kind !== 'unavailable' && <>
              <PdfUploadControl current={current} onUploaded={handleUploaded} />
              <LocalReportImportControl current={current} onImported={handleLocalImported} />
            </>}
            {screen.kind === 'projects' && <a href="#/overview">从总览页选择研报</a>}
          </div>
        </details>
      </div>
    </div>}
    {entry === 'reports' && <div className="rwb-draft-row">
      <h2>{source ? '研报详情' : '研究项目 · 可用研报'}</h2>
      <div className="rwb-draft-actions">
        {!source && screen.kind !== 'unavailable' && <>
          <PdfUploadControl current={current} onUploaded={handleUploaded} />
          <LocalReportImportControl current={current} onImported={handleLocalImported} />
        </>}
        {source ? <a href={directory}>返回目录</a> : null}
      </div>
    </div>}
    {uploadNotice && <StatusBanner tone="success" onDismiss={() => setUploadNotice('')} data-rsi-upload-notice="">{uploadNotice}</StatusBanner>}
    {screen.kind === 'unavailable' && <span role="status">当前账号暂不能使用研究草稿，请联系管理员确认访问权限。</span>}
    {screen.kind === 'ready' && !screen.items.length && <div className="rwb-draft-row">
      <span>暂无可用研报。</span>
      <div className="rwb-draft-actions">
        <PdfUploadControl current={current} onUploaded={handleUploaded} />
        <LocalReportImportControl current={current} onImported={handleLocalImported} />
      </div>
    </div>}
    {screen.kind === 'ready' && screen.items.length > 0 && <div className="rwb-draft-row">
      <div className="rwb-draft-copy"><strong>新建研究项目</strong><span>从研报保存问题，稍后核验原文。</span></div>
      <div className="rwb-draft-actions">
        <PdfUploadControl current={current} onUploaded={handleUploaded} />
        <LocalReportImportControl current={current} onImported={handleLocalImported} />
        <Button size="sm" variant="primary" onClick={() => setScreen({ kind: 'sources', items: screen.items })}>选择研报</Button>
      </div>
    </div>}
    {screen.kind === 'loading' && <span role="status">正在核对访问权限…</span>}
    {screen.kind === 'error' && <StatusBanner tone="warning" actions={<Button size="sm" onClick={reset}>返回</Button>}>
      {screen.restricted && <>草稿 · {screen.restricted.id} · </>}{screen.message}
    </StatusBanner>}
    {screen.kind === 'sources' && <>
      {entry === 'today' && <div className="rwb-draft-actions">
        <PdfUploadControl current={current} onUploaded={handleUploaded} />
        <LocalReportImportControl current={current} onImported={handleLocalImported} />
      </div>}
      {!screen.items.length && <span>暂无可用研报。</span>}
      {screen.items.map(item => <div className="rwb-draft-row" key={item.href}>
        <div className="rwb-draft-copy"><strong>{item.title}</strong><span>{item.sample ? '样例' : '研报'} · {item.origin} · 版本 {item.version}</span></div>
        {entry === 'today' ? <Button size="sm" onClick={() => openPreview(item, 'preview')}>选择版本 {item.version}</Button>
          : <a href={reportLink(item)}>查看版本 {item.version}</a>}
      </div>)}
      {entry === 'today' && <Button size="sm" variant="ghost" onClick={reset}>取消</Button>}
    </>}
    {screen.kind === 'projects' && (screen.items.length ? rows(screen.items) : <span className="rwb-muted-sm">暂无研究草稿。</span>)}
    {(screen.kind === 'report' || screen.kind === 'preview' || screen.kind === 'new') && <>
      {screen.kind !== 'report' && <strong>研究项目预览</strong>}
      <Material source={screen.preview.source} alternatives={screen.preview.alternatives} />
      {screen.kind === 'report' ? <div className="rwb-draft-actions">
        <Button variant="primary" onClick={() => openPreview(screen.preview.source, 'preview')}>研究项目预览</Button>
        <a href={projects}>研究项目</a>
      </div> : screen.kind === 'preview' && screen.preview.matches.length ? <>
        <strong>可续接的同版草稿</strong>
        {rows(screen.preview.matches)}
        <div className="rwb-draft-actions">
          <Button onClick={() => setScreen({ kind: 'new', preview: screen.preview })}>另建研究项目</Button>
          <Button variant="ghost" onClick={reset}>取消</Button>
        </div>
      </> : editor(screen.preview.source)}
    </>}
    {(screen.kind === 'edit' || screen.kind === 'saved') && <>
      <div className="rwb-draft-row" data-draft-id={screen.draft.id}>
        <strong>项目编号 · {screen.draft.id}</strong><Badge>草稿</Badge>
      </div>
      <Material source={screen.draft.source} />
      {screen.kind === 'edit' ? editor(screen.draft.source, screen.draft) : <>
        <StatusBanner tone="success" title="已保存草稿">{screen.draft.question}</StatusBanner>
        <span>研究时点 {screen.draft.as_of} · 下一步 {screen.draft.next_step}</span>
        <div className="rwb-draft-actions">
          <a href={stageUrl('evidence', screen.draft.id)}>原文证据</a>
          <Button size="sm" onClick={() => resume(screen.draft.id)}>续接</Button>
          <Button size="sm" onClick={reset}>{entry === 'projects' ? '返回列表' : '完成'}</Button>
          {entry !== 'projects' && <a href={projects}>研究项目</a>}
        </div>
      </>}
    </>}
    {entry === 'projects' && (
      <RsiAdminGrantDrawer
        open={adminDrawerOpen}
        onClose={() => setAdminDrawerOpen(false)}
        onChanged={() => void reset()}
      />
    )}
  </section>;
}

function previewHref(source: Source) {
  if (source.sample) return source.href;
  const base = withReportsBase(source.href);
  const pageUser = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (!pageUser) return base;
  const sep = base.includes('?') ? '&' : '?';
  return `${base}${sep}rwb_user=${encodeURIComponent(String(pageUser))}`;
}

function Material({ source, alternatives = [] }: { source: Source; alternatives?: Source[] }) {
  return <div className="rwb-draft-material">
    <div className="rwb-draft-row">
      <strong>{source.title}</strong>
      <Badge>版本 {source.version}</Badge>
    </div>
    {source.sample && <span>测试材料 · {source.sample_note} 仅作示范，不含卖方研报正文。</span>}
    <dl>
      <dt>来源</dt><dd>{source.origin} · {source.source_id}</dd>
      <dt>允许用途</dt><dd>{source.allowed_use}</dd>
      <dt>输出位置</dt><dd>{source.output_location}</dd>
    </dl>
    <div className="rwb-draft-actions">
      {currentHash() !== source.href && <a href={previewHref(source)} target={source.sample ? undefined : '_blank'} rel="noopener noreferrer">{source.sample ? '研报详情' : '查看原件'}</a>}
      {alternatives.map(other => <a href={reportLink(other)} key={other.href}>
        同名{source.source_id === other.source_id ? '异版' : '不同来源'} · {other.origin} · {other.source_id} · 版本 {other.version}
      </a>)}
    </div>
    {alternatives.length > 0 && <span>各版本分别保存，原项目引用保持不变。</span>}
  </div>;
}

function localDate() {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
}

function DraftEditor({ source, draft, current, onCancel, onResult }: {
  source: Source; draft?: Draft; current: () => boolean; onCancel: () => void; onResult: (screen: Screen) => void;
}) {
  const [question, setQuestion] = useState(draft?.question ?? '请核对原文月末减仓规则');
  const [asOf, setAsOf] = useState(draft?.as_of ?? localDate);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [saveCopy, setSaveCopy] = useState(false);
  const [atCapacity, setAtCapacity] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const requestId = useRef('');
  const saving = useRef<AbortController | null>(null);
  useEffect(() => () => saving.current?.abort(), []);

  function change() {
    requestId.current = '';
    if (!atCapacity) setError('');
  }
  async function save() {
    if (atCapacity || saving.current || !current()) return;
    const controller = saving.current = new AbortController();
    const { signal } = controller;
    setPending(true);
    setError('');
    try {
      requestId.current ||= crypto.randomUUID();
      const body = { question: question.trim(), as_of: asOf, request_id: requestId.current };
      const result = draft && !saveCopy
        ? await request<Draft>(detailPath(draft.id), signal, body, 'PATCH')
        : await request<Draft>('', signal, { ...reference(source), ...body });
      if (!current() || signal.aborted) return;
      // A late replay may refer to a draft that was subsequently edited elsewhere.
      const latest = await request<Draft | Restricted>(detailPath(result.id), signal);
      if (!current() || signal.aborted) return;
      onResult('reason' in latest
        ? { kind: 'error', message: reasons[latest.reason], restricted: latest }
        : { kind: 'saved', draft: latest });
    } catch (err) {
      if (!current() || signal.aborted) return;
      if (draft && !saveCopy && (err as { code?: string })?.code === 'draft_running') {
        requestId.current = '';
        setSaveCopy(true);
        setError('原项目仍有未结束、在途或未对账的模拟。可另存为新项目，或取消修改，完成善后后再编辑。');
        return;
      }
      const message = failure(err);
      if (message && ![409, 422].includes((err as { status: number }).status)) {
        onResult({ kind: 'error', message });
      } else {
        setAtCapacity(capacityReached(err));
        setError(message || '未能确认保存结果。输入已保留，可重试原请求。');
      }
    } finally {
      saving.current = null;
      if (!signal.aborted && current()) setPending(false);
    }
  }
  return <form aria-label="研究项目预览" method="post" onSubmit={event => { event.preventDefault(); void save(); }}>
    <Field label="研究问题" required error={invalid ? '请填写研究问题。' : undefined}>
      {attrs => <textarea {...attrs} className="rwb-textarea" name="question" rows={2} maxLength={2000}
        required value={question} disabled={pending} onInvalid={() => setInvalid(true)} onChange={event => {
          const value = event.currentTarget.value;
          event.currentTarget.setCustomValidity(value.trim() ? '' : '请填写研究问题。');
          if (value.trim()) setInvalid(false);
          setQuestion(value);
          change();
        }} />}
    </Field>
    <Field label="研究时点" required>
      {attrs => <input {...attrs} className="rwb-input" name="as_of" required disabled={pending}
        type={draft?.as_of.includes('T') ? 'text' : 'date'} value={asOf}
        onChange={event => { setAsOf(event.currentTarget.value); change(); }} />}
    </Field>
    <span className="rwb-muted-sm">下一步 · {draft?.next_step ?? '原文核验'}　仅保存草稿，不启动研究。</span>
    {error && <StatusBanner tone="danger">{error}</StatusBanner>}
    <div className="rwb-draft-actions">
      <Button type="submit" variant="primary" pending={pending} disabled={atCapacity}>
        {atCapacity ? '已达保存上限' : pending ? '正在保存…' : saveCopy ? '另存为新项目' : error ? '重试保存' : draft ? '保存修改' : '保存草稿'}
      </Button>
      <Button variant="ghost" disabled={pending} onClick={onCancel}>取消</Button>
    </div>
  </form>;
}
