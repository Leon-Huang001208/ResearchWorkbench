import type {
  ResearchChartItem,
  ResearchChartsPayload,
  ResearchDocDetail,
  ResearchDocsPayload,
} from './research-types';

export async function fetchResearchDocsApi(
  params: {
    asset: string;
    query: string;
    tab: string;
    negativeOnly: boolean;
    refresh: boolean;
  },
  signal: AbortSignal,
): Promise<ResearchDocsPayload> {
  const qs = new URLSearchParams();
  if (params.asset.trim()) qs.set('asset', params.asset.trim());
  if (params.query.trim()) qs.set('q', params.query.trim());
  if (params.tab === 'wechat' || params.tab === 'transcript') {
    qs.set('tab', params.tab);
  } else if (params.tab === 'watchlist') {
    qs.set('tab', 'portfolio');
  }
  if (params.negativeOnly) qs.set('negative_only', 'true');
  if (params.refresh) qs.set('refresh', 'true');
  const url = `/api/research/discovery/research-docs${qs.toString() ? `?${qs.toString()}` : ''}`;
  const resp = await fetch(url, { signal, headers: { Accept: 'application/json' } });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return (await resp.json()) as ResearchDocsPayload;
}

export async function fetchQuantDocsApi(
  params: { query: string; sortBy: 'date' | 'citations'; refresh: boolean },
  signal: AbortSignal,
): Promise<ResearchDocsPayload> {
  const qs = new URLSearchParams({ tab: 'quant', sort_by: params.sortBy });
  if (params.query.trim()) qs.set('q', params.query.trim());
  if (params.refresh) qs.set('refresh', 'true');
  const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
    signal,
    headers: { Accept: 'application/json' },
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return (await resp.json()) as ResearchDocsPayload;
}

export async function fetchOverseasDocsApi(
  params: { asset: string; query: string; refresh: boolean },
  signal: AbortSignal,
): Promise<ResearchDocsPayload> {
  const qs = new URLSearchParams({ tab: 'overseas' });
  if (params.asset.trim()) qs.set('asset', params.asset.trim());
  if (params.query.trim()) qs.set('q', params.query.trim());
  if (params.refresh) qs.set('refresh', 'true');
  const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
    signal,
    headers: { Accept: 'application/json' },
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return (await resp.json()) as ResearchDocsPayload;
}

export async function fetchResearchChartsApi(
  rawQ: string,
  refresh: boolean,
  signal: AbortSignal,
): Promise<ResearchChartsPayload> {
  const q = rawQ.trim() || 'AI算力';
  const qs = new URLSearchParams({ q, limit: '24' });
  if (refresh) qs.set('refresh', 'true');
  const resp = await fetch(`/api/research/discovery/research-charts?${qs.toString()}`, {
    signal,
    headers: { Accept: 'application/json' },
  });
  const payload = (await resp.json().catch(() => ({}))) as ResearchChartsPayload & {
    error?: { message?: string };
    detail?: string;
  };
  if (!resp.ok) {
    throw new Error(payload.error?.message || payload.detail || `HTTP ${resp.status}`);
  }
  return payload;
}

export async function fetchResearchDocDetailApi(
  kind: string,
  id: string,
  signal: AbortSignal,
): Promise<ResearchDocDetail> {
  const qs = new URLSearchParams({ kind, id });
  const resp = await fetch(`/api/research/discovery/research-docs/detail?${qs.toString()}`, {
    signal,
    headers: { Accept: 'application/json' },
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return (await resp.json()) as ResearchDocDetail;
}

export async function askResearchDocQaApi(attachId: string, question: string): Promise<string> {
  const resp = await fetch('/api/research/discovery/research-docs/docqa', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify({ attach_id: attachId, question }),
  });
  const payload = (await resp.json().catch(() => ({}))) as {
    answer?: string;
    detail?: string;
    message?: string;
    error?: { message?: string };
  };
  if (!resp.ok) {
    throw new Error(
      payload.error?.message || payload.detail || payload.message || `HTTP ${resp.status}`,
    );
  }
  const answer = String(payload.answer || '').trim();
  if (!answer) throw new Error('暂未获取到有效回答，请稍后重试。');
  return answer;
}

export async function downloadChartExcelFile(chart: ResearchChartItem): Promise<string> {
  const resp = await fetch(chart.excel_download_url);
  if (!resp.ok) {
    const errJson = (await resp.json().catch(() => ({}))) as {
      error?: { message?: string };
      detail?: string;
    };
    throw new Error(
      errJson.error?.message || errJson.detail || '该图表暂未附带原始 Excel 数据表',
    );
  }
  const blob = await resp.blob();
  const cd = resp.headers.get('content-disposition') || '';
  const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
  const fallbackName = `${(chart.title || `chart_${chart.pic_id}`).replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80)}.xlsx`;
  const downloadName = utf8Match?.[1] ? decodeURIComponent(utf8Match[1]) : fallbackName;
  const objUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objUrl;
  link.download = downloadName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objUrl), 2000);
  return downloadName;
}
