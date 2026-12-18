import { useEffect, useRef, useState } from 'react';
import { Button, Select, StatusBanner } from './components';
import { fileDigest, hasOfficeChangesSince, pickOfficeFile, reportRequest, writeOfficeCopy, type OfficeConflict, type OfficeHandle, type Period, type Revision } from './report-editor-api';

interface LinkedCopy {
  handle: OfficeHandle;
  base: string;
  last: string;
}

interface PendingMerge {
  file: File;
  base: string;
  revision: string;
  conflicts: OfficeConflict[];
}

export function ReportOfficeSync({ url, filename, revisions, disabled, saved, onBusy, onPending }: {
  url: string;
  filename: string;
  revisions: Revision[];
  disabled: boolean;
  saved: (period: Period) => Promise<void>;
  onBusy: (value: boolean) => void;
  onPending: (value: boolean) => void;
}) {
  const [linked, setLinked] = useState<LinkedCopy>();
  const [source, setSource] = useState('');
  const [error, setError] = useState('');
  const [merge, setMerge] = useState<PendingMerge>();
  const [choices, setChoices] = useState<Record<string, string>>({});
  const input = useRef<HTMLInputElement>(null);
  const working = useRef(false);
  const revision = revisions[revisions.length - 1].sha;
  const versionUrl = url + '/versions/' + revision;
  const needsReopen = linked && hasOfficeChangesSince(revisions, linked.base);

  useEffect(() => {
    onPending(!!merge || !!linked);
    return () => onPending(false);
  }, [merge, linked, onPending]);

  async function execute(task: () => Promise<void>) {
    if (working.current || disabled) return;
    working.current = true;
    onBusy(true);
    setError('');
    try {
      await task();
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError((e as Error).message);
    } finally {
      working.current = false;
      onBusy(false);
    }
  }

  async function link() {
    if (!pickOfficeFile) return;
    const handle = await pickOfficeFile({ suggestedName: filename });
    await writeOfficeCopy(handle, versionUrl, revision);
    setLinked({ handle, base: revision, last: revision });
  }

  async function sync(file: File, base: string, resolutions?: Record<string, string>) {
    if (!file.name.toLowerCase().endsWith('.' + filename.split('.').pop()?.toLowerCase())) {
      throw new Error('请回传相同格式的 Office 文件');
    }
    const form = new FormData();
    form.set('file', file);
    form.set('revision', merge?.revision || revision);
    form.set('base', base);
    form.set('resolutions', JSON.stringify(resolutions || {}));
    const result = await reportRequest<{run: Period; conflicts?: OfficeConflict[]}>(url + '/office', {method: 'POST', body: form})
      .catch(async error => {
        const latest = await reportRequest<{run: Period; revision: string}>(url);
        if (latest.revision !== form.get('revision')) {
          setMerge(undefined);
          setSource(base);
          await saved(latest.run);
          throw new Error('网页已有新版本，请重新回传或重试以核对冲突');
        }
        throw error;
      });
    if (result.conflicts) {
      setMerge({ file, base, revision, conflicts: result.conflicts });
      setChoices({});
      return;
    }
    setMerge(undefined);
    setSource('');
    const latest = result.run.editor!.versions[filename].at(-1)!.sha;
    if (linked) {
      const digest = await fileDigest(file);
      setLinked({ ...linked, last: digest, base: latest === digest ? latest : base });
    }
    await saved(result.run);
  }

  useEffect(() => {
    if (!linked || disabled || error || merge || needsReopen) return;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      if (working.current) return;
      try {
        const file = await linked.handle.getFile();
        if (!file.size || Date.now() - file.lastModified < 1000) return;
        const digest = await fileDigest(file);
        if (cancelled || working.current) return;
        if (digest !== linked.last) {
          await execute(() => sync(file, linked.base));
        } else if (revision !== linked.last) {
          await execute(async () => {
            if (await fileDigest(await linked.handle.getFile()) !== linked.last) return;
            await writeOfficeCopy(linked.handle, versionUrl, revision, linked.last);
            // A disk write doesn't change the copy already open in Office.
            setLinked({ ...linked, last: revision });
          });
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    }, 3500);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [linked, disabled, revision, error, merge, needsReopen]);

  return <section className="rwb-stack-sm">
    <h3>本机 Office</h3>
    {error && <StatusBanner tone="danger">{error}</StatusBanner>}
    {linked ? <>
      <span role="status">{error || merge || disabled || needsReopen ? '同步暂停' : '保存后自动同步，送审前请断开'}</span>
      {needsReopen && <StatusBanner tone="info">已合并或收到另一份 Office 修订。请保存本机修改并停止关联，重新打开最新副本。</StatusBanner>}
      <div className="rwb-action-row">
        {error && !needsReopen && <Button size="sm" onClick={() => setError('')}>重试</Button>}
        <Button size="sm" disabled={disabled || !!merge || needsReopen} onClick={() => execute(async () => {
          const local = await linked.handle.getFile();
          if (await fileDigest(local) !== linked.last) {
            await sync(local, linked.base);
            return;
          }
          if (revision !== linked.last) await writeOfficeCopy(linked.handle, versionUrl, revision, linked.last);
          setLinked(undefined);
        })}>同步并断开</Button>
        {(error || needsReopen) && <Button size="sm" disabled={disabled} onClick={() => { setLinked(undefined); setError(''); }}>停止关联</Button>}
      </div>
    </> : <>
      {pickOfficeFile && <Button size="sm" disabled={disabled || !!merge} onClick={() => execute(link)}>另存并关联副本</Button>}
      <label>回传所用版本<Select disabled={disabled || !!merge} value={source} onChange={e => setSource(e.target.value)}>
        <option value="">选择本机副本的来源版本</option>
        {revisions.map((v, i) => <option key={i} value={v.sha}>第 {i+1} 版 · {new Date(v.at*1000).toLocaleString('zh-CN')}</option>)}
      </Select></label>
      <input hidden ref={input} type="file" accept={'.' + filename.split('.').pop()} onChange={e => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (file && source) void execute(() => sync(file, source));
      }} />
      <Button size="sm" disabled={disabled || !!merge || !source} onClick={() => input.current?.click()}>手动回传</Button>
    </>}
    {merge && <div className="rwb-stack-sm">
      <h3>选择冲突内容</h3>
      {merge.conflicts.map(c => <div className="rwb-stack-xs" key={c.id}>
        <strong>{c.label}</strong>
        {(['web', 'office'] as const).map(side => <label key={side}>
          <input type="radio" name={c.id} checked={choices[c.id] === side}
            onChange={() => setChoices({ ...choices, [c.id]: side })} />
          {side === 'web' ? '网页' : 'Office'} · {c[side]}
        </label>)}
      </div>)}
      <div className="rwb-action-row">
        <Button size="sm" disabled={disabled} onClick={() => { setMerge(undefined); setLinked(undefined); }}>取消</Button>
        <Button size="sm" disabled={disabled || merge.conflicts.some(c => !choices[c.id])}
          onClick={() => execute(() => sync(merge.file, merge.base, choices))}>合并</Button>
      </div>
    </div>}
  </section>;
}
