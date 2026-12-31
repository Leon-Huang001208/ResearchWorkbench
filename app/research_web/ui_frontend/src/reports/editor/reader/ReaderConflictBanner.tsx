import { Button, Select } from '../../../components';
import type { Period } from '../../../report-editor-api';
import type { ReaderOfficeController } from './reader-office-state';
import type { OfficeChange } from './reader-types';

export function ReaderConflictBanner({
  office,
  onRunChange,
  onPerform,
}: {
  office: ReaderOfficeController;
  onRunChange: (next: Period) => void;
  onPerform: (action: () => Promise<unknown>) => void;
}) {
  const { file, collision, nativeConflict, changes, resolutions } = office;
  if (!collision) return null;
  const changedItems = Object.values(changes);
  const latestItems = new Map(collision.items.map((item) => [item.id, item]));
  const conflicts = changedItems.filter((edit) => {
    const before = file?.items.find((i) => i.id === edit.id);
    const latest = latestItems.get(edit.id);
    if (!before || !latest || latest.kind !== before.kind) return true;
    return (['value', 'bold', 'align', 'size', 'after'] as const).some(
      (key) =>
        edit[key] !== undefined &&
        edit[key] !== before[key] &&
        latest[key] !== before[key] &&
        latest[key] !== edit[key],
    );
  });

  if (nativeConflict) {
    return (
      <section className="rwb-stack-sm rwb-re-conflict-box">
        <h3>Office 已回传新版，请重新核对修改位置</h3>
        <Button
          size="sm"
          onClick={() => {
            office.setChanges({});
            office.setCollision(undefined);
            onPerform(() => office.readOffice(true));
          }}
        >
          放弃本轮修改并打开新版
        </Button>
      </section>
    );
  }

  return (
    <section className="rwb-stack-sm rwb-re-conflict-box">
      <h3>稿件已有新版本，请核对改动</h3>
      {conflicts.map((edit) => (
        <div key={edit.id} className="rwb-stack-xs">
          <p>当前版本 · {latestItems.get(edit.id)?.value ?? '对象已移除'}</p>
          <p>我的修改 · {edit.value}</p>
          <Select
            value={resolutions[edit.id] || ''}
            onChange={(e) => office.setResolutions((r) => ({ ...r, [edit.id]: e.target.value }))}
          >
            <option value="">选择处理方式</option>
            <option value="current">保留当前版本</option>
            {latestItems.has(edit.id) && <option value="mine">采用我的修改</option>}
          </Select>
        </div>
      ))}
      <Button
        size="sm"
        disabled={conflicts.some((edit) => !resolutions[edit.id])}
        onClick={() => {
          const merged: Record<string, OfficeChange> = {};
          for (const edit of changedItems) {
            const before = file?.items.find((i) => i.id === edit.id);
            const latest = latestItems.get(edit.id);
            if (!before || !latest || resolutions[edit.id] === 'current') continue;
            merged[edit.id] = { ...edit };
          }
          office.setFile(collision);
          onRunChange(collision.run);
          office.setChanges(merged);
          office.setCollision(undefined);
        }}
      >
        合并到草稿
      </Button>
    </section>
  );
}
