import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  RefreshButton,
  StateView,
  StatusBanner,
  type Tone,
} from '../../components';
import type { AccessTerminalItem } from './types';
import {
  formatDeviceType,
  formatFullTime,
  formatRelativeTime,
  showToast,
  withBase,
} from './utils';

export function AccessTerminalsPanel({
  refreshTick = 0,
  onCountChange,
}: {
  refreshTick?: number;
  onCountChange?: (count: number) => void;
}) {
  const [sessions, setSessions] = useState<AccessTerminalItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const onCountChangeRef = useRef(onCountChange);
  onCountChangeRef.current = onCountChange;
  const abortRef = useRef<AbortController | null>(null);
  const reqGenRef = useRef(0);

  const loadSessions = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    abortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    abortRef.current = controller;
    const reqGen = ++reqGenRef.current;
    setLoading(true);
    try {
      const res = await fetch(withBase('/api/server/me/sessions'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (reqGen !== reqGenRef.current || controller?.signal.aborted) return;
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: '读取在线访问终端失败，请稍后重试。' });
        return;
      }
      const data = (await res.json()) as { items?: AccessTerminalItem[]; active_sessions?: number };
      if (reqGen !== reqGenRef.current || controller?.signal.aborted) return;
      const list = Array.isArray(data.items) ? data.items : [];
      setSessions(list);
      onCountChangeRef.current?.(
        typeof data.active_sessions === 'number' ? data.active_sessions : list.length,
      );
    } catch (err) {
      if (
        reqGen !== reqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取在线访问终端失败，请稍后重试。' });
    } finally {
      if (reqGen === reqGenRef.current) {
        abortRef.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadSessions();
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
      reqGenRef.current += 1;
    };
  }, [loadSessions, refreshTick]);

  const handleRevokeOne = async (sessionId: string) => {
    if (revokingId) return;
    setRevokingId(sessionId);
    setFeedback(null);
    try {
      const res = await fetch(withBase(`/api/server/me/sessions/${encodeURIComponent(sessionId)}`), {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as {
        active_sessions?: number;
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '下线该终端失败，请重试。' });
        return;
      }
      if (!showToast('已下线指定终端会话', 'info')) {
        setFeedback({ tone: 'info', text: '已下线指定终端会话。' });
      }
      await loadSessions();
    } catch {
      setFeedback({ tone: 'danger', text: '下线该终端失败，请检查网络连接。' });
    } finally {
      setRevokingId(null);
    }
  };

  return (
    <section
      className="rwb-acct-group"
      aria-label="访问终端（已登录浏览器）"
      data-account-access-terminals=""
    >
      <div className="rwb-acct-group-head">
        <div className="rwb-terminal-head-left">
          <h2 className="rwb-acct-group-title">访问终端（已登录浏览器）</h2>
          {sessions.length > 0 ? (
            <span className="rwb-terminal-count">{sessions.length} 台</span>
          ) : null}
        </div>
        <RefreshButton loading={loading} onClick={() => void loadSessions()} />
      </div>
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}
      <div className="rwb-acct-card rwb-device-list rwb-terminal-list">
        {sessions.length === 0 ? (
          loading ? (
            <StateView variant="loading" title="正在读取在线访问终端…" />
          ) : (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">暂无其他活跃终端记录。</div>
            </div>
          )
        ) : (
          sessions.map((item) => (
            <div
              key={item.session_id}
              className={`rwb-acct-row rwb-device-item rwb-terminal-item${item.is_current ? ' is-current' : ''}`}
              data-terminal-session={item.session_id}
            >
              <div className="rwb-acct-row-main rwb-terminal-main">
                <div className="rwb-acct-row-title rwb-terminal-title">
                  <span className="rwb-terminal-name">{item.device_label}</span>
                  <Badge size="sm" tone={item.is_current ? 'success' : 'neutral'}>
                    {item.is_current ? '当前设备' : formatDeviceType(item.device_type)}
                  </Badge>
                </div>
                <div
                  className="rwb-acct-meta rwb-terminal-meta"
                  data-tooltip={`登录：${formatFullTime(item.created_at)} · 最近活跃：${formatFullTime(item.last_seen_at)}`}
                >
                  最近活跃 {formatRelativeTime(item.last_seen_at)} · 登录于{' '}
                  {formatRelativeTime(item.created_at)}
                </div>
              </div>
              <div className="rwb-acct-row-right rwb-terminal-actions">
                {item.is_current ? (
                  <span className="rwb-terminal-current-note">本机当前</span>
                ) : (
                  <button
                    type="button"
                    className="rwb-acct-revoke"
                    data-revoke-terminal={item.session_id}
                    disabled={revokingId === item.session_id}
                    onClick={() => void handleRevokeOne(item.session_id)}
                  >
                    {revokingId === item.session_id ? '下线中…' : '下线'}
                  </button>
                )}
              </div>
            </div>
          ))
        )}
      </div>
      {sessions.some((s) => s.device_type === 'unknown') ? (
        <p className="rwb-acct-meta rwb-terminal-hint">
          早于升级前登录的会话在对应设备刷新一次页面后将自动补全设备与浏览器名称。
        </p>
      ) : null}
    </section>
  );
}
