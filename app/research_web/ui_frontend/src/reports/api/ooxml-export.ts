export interface OoxmlChartInfo {
  chart_part: string;
  chart_index: number;
  chart_type: string;
  title: string;
  embedded_workbook: string;
  external_workbook: string;
  series: Array<Record<string, unknown>>;
}

export interface InspectOoxmlChartsResponse {
  filename: string;
  chart_count: number;
  charts: OoxmlChartInfo[];
}

export interface ModernExportCapabilities {
  host_platform: string;
  pdf: {
    primary_engine: string;
    typst: { available: boolean; path?: string };
    weasyprint: { available: boolean };
    html_paged_soffice: { available: boolean; path?: string };
    reportlab: { available: boolean };
  };
  docx: {
    primary_engine: string;
    pandoc: { available: boolean; path?: string };
    python_docx: { available: boolean };
    default_zinc_reference_doc: boolean;
  };
}

export interface ModernExportRequest {
  format: 'pdf' | 'docx';
  filename?: string;
  markdown?: string;
  title?: string;
  subtitle?: string;
  period?: string;
  author?: string;
  prefer_engine?: string;
  reference_doc?: string;
  save_as_artifact?: boolean;
  download?: boolean;
}

export interface ModernExportMetadataResponse {
  ok: boolean;
  run_id: string;
  format: 'pdf' | 'docx';
  filename: string;
  size_bytes: number;
  sha256: string;
  saved_as_artifact: boolean;
  engine_used: string;
  fallback_used: boolean;
  degraded_reason?: string;
  available_engines?: ModernExportCapabilities;
}

export interface ModernExportDownloadResult {
  blob: Blob;
  filename: string;
  engineUsed: string;
  sha256: string;
}
