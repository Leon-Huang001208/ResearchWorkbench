import React, { useCallback, useEffect, useState } from 'react';
import { Badge, Button, GlassModal, StateView, StatusBanner } from '../components';
import type { TeamWatchlistPoolItem } from '../workspace-types';
import type { AssetWorkspaceExtendedProps } from './asset-workspace-helpers';

export function TeamWatchlistPoolsModal({
  open,
  onClose,
  selectedListFilter,
  watchlists,
  onCreateWatchlist,
  onAddWatchlistSymbol,
  onPoolsCountChange,
}: {
  open: boolean;
  onClose: () => void;
  selectedListFilter: string;
  watchlists: Array<{ id: string; name: string }>;
  onCreateWatchlist?: AssetWorkspaceExtendedProps['onCreateWatchlist'];
  onAddWatchlistSymbol?: AssetWorkspaceExtendedProps['onAddWatchlistSymbol'];
  onPoolsCountChange?: (count: number) => void;
}) {
  const [teamPools, setTeamPools] = useState<TeamWatchlistPoolItem[]>([]);
  const [teamPoolsLoading, setTeamPoolsLoading] = useState(false);
  const [teamPoolsError, setTeamPoolsError] = useState('');
  const [teamCreating, setTeamCreating] = useState(false);
  const [teamPoolName, setTeamPoolName] = useState('');
  const [teamPoolSymbols, setTeamPoolSymbols] = useState('');
  const [teamPoolBusy, setTeamPoolBusy] = useState(false);

  const loadTeamPools = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    setTeamPoolsLoading(true);
    setTeamPoolsError('');
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${base}/api/server/team-watchlists`, {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) {
        setTeamPoolsError('读取团队共享标的池失败');
        return;
      }
      const body = (await res.json()) as { items?: TeamWatchlistPoolItem[] };
      const items = Array.isArray(body.items) ? body.items : [];
      setTeamPools(items);
      onPoolsCountChange?.(items.length);
    } catch {
      setTeamPoolsError('读取团队共享标的池失败');
    } finally {
      setTeamPoolsLoading(false);
    }
  }, [onPoolsCountChange]);

  useEffect(() => {
    if (open) {
      void loadTeamPools();
    }
  }, [open, loadTeamPools]);

  const handleCreateTeamPool = async (event: React.FormEvent) => {
    event.preventDefault();
    if (teamPoolBusy || !teamPoolName.trim()) return;
    setTeamPoolBusy(true);
    setTeamPoolsError('');
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const symbols = teamPoolSymbols
        .split(/[\s,，;；]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await fetch(`${base}/api/server/team-watchlists`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: teamPoolName.trim(),
          symbols,
        }),
      });
      if (!res.ok) {
        setTeamPoolsError('创建团队标的池失败，请检查输入');
        return;
      }
      setTeamPoolName('');
      setTeamPoolSymbols('');
      setTeamCreating(false);
      await loadTeamPools();
    } catch {
      setTeamPoolsError('创建团队标的池失败');
    } finally {
      setTeamPoolBusy(false);
    }
  };

  const handleDeleteTeamPool = async (poolId: string) => {
    if (teamPoolBusy) return;
    setTeamPoolBusy(true);
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${base}/api/server/team-watchlists/${encodeURIComponent(poolId)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      if (res.ok) await loadTeamPools();
    } finally {
      setTeamPoolBusy(false);
    }
  };

  const handleCopyTeamPoolToPersonal = async (pool: TeamWatchlistPoolItem) => {
    if (!onAddWatchlistSymbol || !pool.symbols.length) return;
    setTeamPoolBusy(true);
    try {
      let targetListId = selectedListFilter || watchlists[0]?.id || '';
      if (onCreateWatchlist) {
        const created = await onCreateWatchlist(pool.name);
        if (created && created.ok !== false && created.id) {
          targetListId = created.id;
        }
      }
      for (const sym of pool.symbols.slice(0, 50)) {
        await onAddWatchlistSymbol({
          watchlistId: targetListId || undefined,
          asset: sym.symbol,
          name: sym.name || sym.symbol,
        });
      }
      onClose();
    } finally {
      setTeamPoolBusy(false);
    }
  };

  const isAdmin = (globalThis as { __RWB_USER_ROLE__?: string }).__RWB_USER_ROLE__ === 'admin';

  return (
    <GlassModal open={open} onClose={onClose} title="团队共享标的池（只读）" size="md">
      <div className="rwb-settings-stack" data-team-watchlists-modal="true">
        {teamPoolsError ? <StatusBanner tone="danger">{teamPoolsError}</StatusBanner> : null}
        {isAdmin ? (
          <div className="rwb-acct-group-head">
            <span className="rwb-acct-meta">管理员发布的公共标的池对全部成员只读可见。</span>
            <Button size="sm" variant="secondary" onClick={() => setTeamCreating((v) => !v)}>
              {teamCreating ? '取消' : '+ 新建团队池'}
            </Button>
          </div>
        ) : null}
        {teamCreating ? (
          <form className="rwb-acct-card" onSubmit={(e) => void handleCreateTeamPool(e)}>
            <div className="rwb-acct-create">
              <input
                className="rwb-acct-input"
                type="text"
                required
                maxLength={80}
                placeholder="标的池名称（如：核心股票池）"
                value={teamPoolName}
                onChange={(e) => setTeamPoolName(e.target.value)}
              />
              <input
                className="rwb-acct-input"
                type="text"
                required
                placeholder="标的代码（空格或逗号分隔，如：600519.SH, 000858.SZ）"
                value={teamPoolSymbols}
                onChange={(e) => setTeamPoolSymbols(e.target.value)}
              />
              <div className="rwb-acct-row-right">
                <Button type="submit" size="sm" variant="primary" pending={teamPoolBusy}>
                  发布团队池
                </Button>
              </div>
            </div>
          </form>
        ) : null}
        {teamPoolsLoading ? (
          <StateView variant="loading" title="正在加载团队标的池…" />
        ) : teamPools.length === 0 ? (
          <StateView variant="empty" title="暂无团队共享标的池" />
        ) : (
          <div className="rwb-acct-card">
            {teamPools.map((pool) => (
              <div key={pool.id} className="rwb-acct-row">
                <div className="rwb-acct-row-main">
                  <div className="rwb-acct-row-title">
                    <span>{pool.name}</span>
                    <Badge size="sm" tone="neutral">
                      {pool.symbols.length} 只
                    </Badge>
                  </div>
                  <div className="rwb-acct-meta rwb-acct-mono">
                    {pool.symbols.slice(0, 12).map((s) => s.symbol).join(' · ') || '空'}
                  </div>
                </div>
                <div className="rwb-acct-row-right">
                  {onAddWatchlistSymbol && pool.symbols.length > 0 ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={teamPoolBusy}
                      onClick={() => void handleCopyTeamPoolToPersonal(pool)}
                    >
                      复制到我的自选
                    </Button>
                  ) : null}
                  {isAdmin ? (
                    <button
                      type="button"
                      className="rwb-acct-revoke"
                      disabled={teamPoolBusy}
                      onClick={() => void handleDeleteTeamPool(pool.id)}
                    >
                      删除
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
