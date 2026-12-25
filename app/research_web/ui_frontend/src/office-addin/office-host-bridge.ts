import type {
  OfficeDocumentContext,
  OfficeHostKind,
  OfficeOperation,
  OfficeSelectionPayload,
} from '../report-editor-api';

export type NativeOfficeApp = 'word' | 'excel' | 'powerpoint';

export interface OfficeSnapshot {
  host: NativeOfficeApp;
  mode: 'native' | 'mock';
  docKey: string;
  selection: OfficeSelectionPayload | null;
  documentContext: OfficeDocumentContext;
}

export interface OfficeApplyResult {
  ok: boolean;
  opId: string;
  message: string;
}

export interface OfficeHostBridge {
  host: NativeOfficeApp;
  mode: 'native' | 'mock';
  readDocument(): Promise<OfficeSnapshot>;
  applyOperation(op: OfficeOperation): Promise<OfficeApplyResult>;
  locateTarget(op: OfficeOperation): Promise<boolean>;
}

interface OfficeGlobal {
  onReady?: (cb?: (info: { host?: string | null; platform?: string | null }) => void) => Promise<{
    host?: string | null;
    platform?: string | null;
  }>;
  HostType?: {
    Word?: string;
    Excel?: string;
    PowerPoint?: string;
  };
}

interface WordContextLike {
  document: {
    changeTrackingMode?: string;
    properties?: { title?: string; load?: (props: string) => void };
    getSelection: () => {
      text: string;
      load: (props: string) => void;
      insertText: (text: string, loc: string) => unknown;
      insertComment?: (text: string) => unknown;
    };
    body: {
      paragraphs: {
        items: Array<{
          text: string;
          insertText: (text: string, loc: string) => unknown;
          insertParagraph: (text: string, loc: string) => unknown;
          insertComment?: (text: string) => unknown;
          select: () => void;
        }>;
        load: (props: string) => void;
      };
      tables: {
        items: Array<{ values: string[][] }>;
        load: (props: string) => void;
      };
    };
  };
  sync: () => Promise<void>;
}

interface ExcelContextLike {
  workbook: {
    name?: string;
    load?: (props: string) => void;
    worksheets: {
      getActiveWorksheet: () => {
        name: string;
        activate?: () => void;
        load: (props: string) => void;
        getRange: (address: string) => {
          values: unknown[][];
          formulas: unknown[][];
          select: () => void;
        };
      };
      getItem: (name: string) => {
        activate: () => void;
        getRange: (address: string) => {
          values: unknown[][];
          select: () => void;
        };
      };
    };
    getSelectedRange: () => {
      address: string;
      values: unknown[][];
      formulas: unknown[][];
      load: (props: string) => void;
    };
    comments?: {
      add: (cellAddress: unknown, content: string) => unknown;
    };
  };
  sync: () => Promise<void>;
}

interface PowerPointContextLike {
  presentation: {
    getSelectedSlides?: () => {
      items: Array<{
        id: string;
        shapes: {
          items: Array<{
            id: string;
            textFrame?: { textRange?: { text: string } };
          }>;
          load: (props: string) => void;
        };
      }>;
      load: (props: string) => void;
    };
    slides: {
      items: Array<{
        id: string;
        shapes: {
          items: Array<{
            id: string;
            textFrame?: { textRange?: { text: string } };
          }>;
          load: (props: string) => void;
        };
      }>;
      load: (props: string) => void;
    };
  };
  sync: () => Promise<void>;
}

function resolveRequestedMockHost(): NativeOfficeApp {
  if (typeof window === 'undefined') return 'word';
  const params = new URLSearchParams(window.location.search);
  const raw = (params.get('host') || '').trim().toLowerCase();
  if (raw === 'excel' || raw === 'xlsx') return 'excel';
  if (raw === 'powerpoint' || raw === 'ppt' || raw === 'pptx') return 'powerpoint';
  return 'word';
}

function createNativeWordBridge(): OfficeHostBridge {
  const WordApi = (globalThis as unknown as {
    Word?: {
      run: <T>(fn: (context: WordContextLike) => Promise<T>) => Promise<T>;
      ChangeTrackingMode?: { trackAll?: string };
      InsertLocation?: { replace?: string; after?: string };
    };
  }).Word;

  return {
    host: 'word',
    mode: 'native',
    async readDocument(): Promise<OfficeSnapshot> {
      if (!WordApi?.run) throw new Error('Word.js 运行时不可用');
      return WordApi.run(async (context) => {
        const selection = context.document.getSelection();
        selection.load('text');
        const paragraphs = context.document.body.paragraphs;
        paragraphs.load('text');
        const tables = context.document.body.tables;
        tables.load('values');
        context.document.properties?.load?.('title');
        await context.sync();

        const paraItems = paragraphs.items
          .map((p, index) => ({ index, text: String(p.text || '').trim() }))
          .filter((p) => p.text.length > 0);
        const selText = String(selection.text || '').trim();
        const matchedPara = selText
          ? paraItems.find((p) => p.text.includes(selText) || selText.includes(p.text))
          : undefined;

        const title =
          String(context.document.properties?.title || '').trim() ||
          paraItems[0]?.text.slice(0, 60) ||
          'Microsoft Word 文档';

        const selectionPayload: OfficeSelectionPayload | null = selText
          ? {
              text: selText,
              location: matchedPara
                ? `第 ${matchedPara.index + 1} 段 (${selText.length} 字)`
                : `选中文本 (${selText.length} 字)`,
              paragraph_index: matchedPara ? matchedPara.index : null,
            }
          : null;

        return {
          host: 'word',
          mode: 'native',
          docKey: `office-word-${title.slice(0, 32).replace(/[^a-zA-Z0-9\u4e00-\u9fa5_-]+/g, '-')}`,
          selection: selectionPayload,
          documentContext: {
            title,
            paragraphs: paraItems.slice(0, 120),
            tables: tables.items.slice(0, 12).map((t, index) => ({
              index,
              rows: Array.isArray(t.values) ? t.values.slice(0, 30) : [],
            })),
          },
        };
      });
    },

    async applyOperation(op: OfficeOperation): Promise<OfficeApplyResult> {
      if (!WordApi?.run) throw new Error('Word.js 运行时不可用');
      return WordApi.run(async (context) => {
        const trackAll = WordApi.ChangeTrackingMode?.trackAll || 'TrackAll';
        if (op.kind === 'word_replace_paragraph' || op.kind === 'word_insert_after') {
          context.document.changeTrackingMode = trackAll;
        }
        const paragraphs = context.document.body.paragraphs;
        paragraphs.load('text');
        await context.sync();

        if (op.kind === 'word_replace_paragraph') {
          const target = paragraphs.items[op.target_index];
          if (target) {
            target.insertText(op.new_text, WordApi.InsertLocation?.replace || 'Replace');
          } else {
            context.document
              .getSelection()
              .insertText(op.new_text, WordApi.InsertLocation?.replace || 'Replace');
          }
          await context.sync();
          return { ok: true, opId: op.op_id, message: '已开启 Word 修订并写入替换' };
        }

        if (op.kind === 'word_insert_after') {
          const target = paragraphs.items[op.target_index];
          if (target) {
            target.insertParagraph(op.new_text, WordApi.InsertLocation?.after || 'After');
          } else {
            context.document
              .getSelection()
              .insertText(`\n${op.new_text}`, WordApi.InsertLocation?.after || 'After');
          }
          await context.sync();
          return { ok: true, opId: op.op_id, message: '已开启 Word 修订并插入段落' };
        }

        if (op.kind === 'word_add_comment') {
          const target = paragraphs.items[op.target_index];
          if (target && typeof target.insertComment === 'function') {
            target.insertComment(op.comment_text);
          } else {
            context.document.getSelection().insertComment?.(op.comment_text);
          }
          await context.sync();
          return { ok: true, opId: op.op_id, message: '已插入原生 Word 批注' };
        }

        return { ok: false, opId: op.op_id, message: '操作不适用于 Word 宿主' };
      });
    },

    async locateTarget(op: OfficeOperation): Promise<boolean> {
      if (!WordApi?.run) return false;
      if (
        op.kind !== 'word_replace_paragraph' &&
        op.kind !== 'word_insert_after' &&
        op.kind !== 'word_add_comment'
      ) {
        return false;
      }
      return WordApi.run(async (context) => {
        const paragraphs = context.document.body.paragraphs;
        paragraphs.load('text');
        await context.sync();
        const target = paragraphs.items[op.target_index];
        if (!target) return false;
        target.select();
        await context.sync();
        return true;
      });
    },
  };
}

function createNativeExcelBridge(): OfficeHostBridge {
  const ExcelApi = (globalThis as unknown as {
    Excel?: {
      run: <T>(fn: (context: ExcelContextLike) => Promise<T>) => Promise<T>;
    };
  }).Excel;

  return {
    host: 'excel',
    mode: 'native',
    async readDocument(): Promise<OfficeSnapshot> {
      if (!ExcelApi?.run) throw new Error('Excel.js 运行时不可用');
      return ExcelApi.run(async (context) => {
        const sheet = context.workbook.worksheets.getActiveWorksheet();
        sheet.load('name');
        const range = context.workbook.getSelectedRange();
        range.load('address,values,formulas');
        context.workbook.load?.('name');
        await context.sync();

        const sheetName = String(sheet.name || 'Sheet1');
        const address = String(range.address || `${sheetName}!A1`);
        const values = Array.isArray(range.values) ? range.values.slice(0, 40) : [];
        const formulas = Array.isArray(range.formulas) ? range.formulas.slice(0, 40) : [];
        const title = String(context.workbook.name || `${sheetName} 工作簿`);

        return {
          host: 'excel',
          mode: 'native',
          docKey: `office-excel-${sheetName.slice(0, 32)}`,
          selection: {
            text: values
              .slice(0, 5)
              .map((row) => row.join('\t'))
              .join('\n'),
            location: address,
          },
          documentContext: {
            title,
            excel_sheet: {
              name: sheetName,
              address,
              values,
              formulas,
            },
          },
        };
      });
    },

    async applyOperation(op: OfficeOperation): Promise<OfficeApplyResult> {
      if (!ExcelApi?.run) throw new Error('Excel.js 运行时不可用');
      return ExcelApi.run(async (context) => {
        if (op.kind === 'excel_set_values') {
          const sheet = op.sheet_name
            ? context.workbook.worksheets.getItem(op.sheet_name)
            : context.workbook.worksheets.getActiveWorksheet();
          const range = sheet.getRange(op.address);
          range.values = op.values;
          range.select();
          await context.sync();
          return { ok: true, opId: op.op_id, message: `已写入 ${op.sheet_name}!${op.address}` };
        }
        if (op.kind === 'excel_add_note') {
          const sheet = op.sheet_name
            ? context.workbook.worksheets.getItem(op.sheet_name)
            : context.workbook.worksheets.getActiveWorksheet();
          const range = sheet.getRange(op.address);
          context.workbook.comments?.add(range, op.note_text);
          await context.sync();
          return { ok: true, opId: op.op_id, message: `已在 ${op.address} 添加批注` };
        }
        return { ok: false, opId: op.op_id, message: '操作不适用于 Excel 宿主' };
      });
    },

    async locateTarget(op: OfficeOperation): Promise<boolean> {
      if (!ExcelApi?.run) return false;
      if (op.kind !== 'excel_set_values' && op.kind !== 'excel_add_note') return false;
      return ExcelApi.run(async (context) => {
        const sheet = op.sheet_name
          ? context.workbook.worksheets.getItem(op.sheet_name)
          : context.workbook.worksheets.getActiveWorksheet();
        sheet.activate?.();
        sheet.getRange(op.address).select();
        await context.sync();
        return true;
      });
    },
  };
}

function createNativePowerPointBridge(): OfficeHostBridge {
  const PptApi = (globalThis as unknown as {
    PowerPoint?: {
      run: <T>(fn: (context: PowerPointContextLike) => Promise<T>) => Promise<T>;
    };
  }).PowerPoint;

  return {
    host: 'powerpoint',
    mode: 'native',
    async readDocument(): Promise<OfficeSnapshot> {
      if (!PptApi?.run) throw new Error('PowerPoint.js 运行时不可用');
      return PptApi.run(async (context) => {
        const slides = context.presentation.slides;
        slides.load('items');
        await context.sync();
        const firstSlide = slides.items[0];
        if (firstSlide) {
          firstSlide.shapes.load('items/id,items/textFrame/textRange/text');
          await context.sync();
        }
        const shapes = (firstSlide?.shapes.items || []).map((s) => ({
          shape_id: String(s.id || ''),
          text: String(s.textFrame?.textRange?.text || '').trim(),
        }));
        return {
          host: 'powerpoint',
          mode: 'native',
          docKey: 'office-ppt-active',
          selection: shapes[0]
            ? { text: shapes[0].text, location: '第 1 页 · 主文本框' }
            : null,
          documentContext: {
            title: shapes[0]?.text.slice(0, 60) || 'PowerPoint 路演演示文稿',
            ppt_slide: { slide_index: 0, shapes },
          },
        };
      });
    },

    async applyOperation(op: OfficeOperation): Promise<OfficeApplyResult> {
      if (!PptApi?.run) throw new Error('PowerPoint.js 运行时不可用');
      if (op.kind !== 'ppt_replace_text') {
        return { ok: false, opId: op.op_id, message: '操作不适用于 PowerPoint 宿主' };
      }
      return PptApi.run(async (context) => {
        const slides = context.presentation.slides;
        slides.load('items');
        await context.sync();
        const slide = slides.items[op.slide_index] || slides.items[0];
        if (!slide) return { ok: false, opId: op.op_id, message: '未找到目标幻灯片' };
        slide.shapes.load('items/id,items/textFrame/textRange/text');
        await context.sync();
        const shape =
          slide.shapes.items.find((s) => s.id === op.shape_id) || slide.shapes.items[0];
        if (shape?.textFrame?.textRange) {
          shape.textFrame.textRange.text = op.new_text;
          await context.sync();
          return { ok: true, opId: op.op_id, message: `已更新第 ${op.slide_index + 1} 页文本框` };
        }
        return { ok: false, opId: op.op_id, message: '未找到可写文本框' };
      });
    },

    async locateTarget(): Promise<boolean> {
      return true;
    },
  };
}

function createMockOfficeBridge(host: NativeOfficeApp): OfficeHostBridge {
  const wordParagraphs = [
    { index: 0, object_id: 'p-0', text: '华安 ETF 周报（2026年第52周）：资金回流成长宽基，黄金配置价值延续' },
    {
      index: 1,
      object_id: 'p-1',
      text: '本周 A 股主要宽基指数震荡走强，沪深 300 上涨 1.42%，创业板 50 上涨 2.86%；全市场股票型 ETF 净流入 148.6 亿元，结构上明显向 AI 算力与创业板成长方向集中。',
    },
    {
      index: 2,
      object_id: 'p-2',
      text: '黄金 ETF（518880）最新规模达 312.4 亿元，周度净流入 18.2 亿元，在海外实际利率回落与央行购金延续背景下，继续作为组合核心压舱石。',
    },
    {
      index: 3,
      object_id: 'p-3',
      text: '风险提示：海外通胀韧性超预期、流动性边际收紧及行业估值快速抬升带来的阶段性波动风险。',
    },
  ];

  const excelValues: unknown[][] = [
    ['ETF 名称', '代码', '周涨跌幅(%)', '周净流入(亿元)', '最新规模(亿元)'],
    ['创业板50ETF', '159949', 2.86, 24.5, 298.4],
    ['黄金ETF', '518880', 1.15, 18.2, 312.4],
    ['上证180ETF', '510180', 1.38, 9.6, 214.0],
    ['科创芯片ETF', '588200', 4.12, 31.4, 186.7],
    ['合计 / 均值', '—', '=AVERAGE(C3:C6)', '=SUM(D3:D6)', '=SUM(E3:E6)'],
  ];

  const excelFormulas: unknown[][] = [
    ['ETF 名称', '代码', '周涨跌幅(%)', '周净流入(亿元)', '最新规模(亿元)'],
    ['创业板50ETF', '159949', 2.86, 24.5, 298.4],
    ['黄金ETF', '518880', 1.15, 18.2, 312.4],
    ['上证180ETF', '510180', 1.38, 9.6, 214.0],
    ['科创芯片ETF', '588200', 4.12, 31.4, 186.7],
    ['合计 / 均值', '—', '=AVERAGE(C3:C6)', '=SUM(D3:D6)', '=SUM(E3:E6)'],
  ];

  const pptShapes = [
    { shape_id: 'shape-title', text: '2026W52 华安 ETF 资金流向与核心配置建议' },
    {
      shape_id: 'shape-body-1',
      text: '成长宽基与科创芯片领跑：创业板50ETF 周涨 2.86%，周净流入 24.5 亿元。',
    },
    {
      shape_id: 'shape-body-2',
      text: '黄金 ETF（518880）周净流入 18.2 亿元，防御与通胀对冲属性持续凸显。',
    },
  ];

  return {
    host,
    mode: 'mock',
    async readDocument(): Promise<OfficeSnapshot> {
      if (host === 'excel') {
        return {
          host: 'excel',
          mode: 'mock',
          docKey: 'office-excel-sheet1',
          selection: {
            text: excelValues
              .slice(0, 5)
              .map((row) => row.join('\t'))
              .join('\n'),
            location: 'Sheet1!B2:F12',
          },
          documentContext: {
            title: '华安ETF周报底稿_2026W52.xlsx',
            excel_sheet: {
              name: 'Sheet1',
              address: 'Sheet1!B2:F12',
              values: excelValues,
              formulas: excelFormulas,
            },
          },
        };
      }
      if (host === 'powerpoint') {
        return {
          host: 'powerpoint',
          mode: 'mock',
          docKey: 'office-ppt-slide-2',
          selection: {
            text: pptShapes[1].text,
            location: '第 2 页 · 核心要点框',
          },
          documentContext: {
            title: '华安ETF投委会路演_2026W52.pptx',
            ppt_slide: { slide_index: 1, shapes: pptShapes },
          },
        };
      }
      const selectedPara = wordParagraphs[1];
      return {
        host: 'word',
        mode: 'mock',
        docKey: 'office-word-huaan-w52',
        selection: {
          text: selectedPara.text,
          location: `第 ${selectedPara.index + 1} 段 (${selectedPara.text.length} 字)`,
          object_id: selectedPara.object_id,
          paragraph_index: selectedPara.index,
        },
        documentContext: {
          title: '华安 ETF 周报（2026-W52）.docx',
          paragraphs: wordParagraphs.map((p) => ({ ...p })),
          tables: [
            {
              index: 0,
              rows: excelValues.slice(0, 5).map((r) => r.map((v) => String(v))),
            },
          ],
        },
      };
    },

    async applyOperation(op: OfficeOperation): Promise<OfficeApplyResult> {
      if (op.kind === 'word_replace_paragraph') {
        const target = wordParagraphs.find((p) => p.index === op.target_index);
        if (target) target.text = op.new_text;
        return { ok: true, opId: op.op_id, message: '已以 Word 修订模式写入替换' };
      }
      if (op.kind === 'word_insert_after') {
        wordParagraphs.splice(op.target_index + 1, 0, {
          index: op.target_index + 1,
          object_id: `p-ins-${Date.now().toString(36)}`,
          text: op.new_text,
        });
        return { ok: true, opId: op.op_id, message: '已以 Word 修订模式插入新段' };
      }
      if (op.kind === 'word_add_comment') {
        return { ok: true, opId: op.op_id, message: '已插入原生 Word 批注' };
      }
      if (op.kind === 'excel_set_values') {
        return { ok: true, opId: op.op_id, message: `已写入 ${op.sheet_name}!${op.address}` };
      }
      if (op.kind === 'excel_add_note') {
        return { ok: true, opId: op.op_id, message: `已在 ${op.address} 写入批注` };
      }
      if (op.kind === 'ppt_replace_text') {
        const shape = pptShapes.find((s) => s.shape_id === op.shape_id);
        if (shape) shape.text = op.new_text;
        return { ok: true, opId: op.op_id, message: `已更新第 ${op.slide_index + 1} 页文本` };
      }
      return { ok: false, opId: (op as OfficeOperation).op_id, message: '未识别操作' };
    },

    async locateTarget(): Promise<boolean> {
      return true;
    },
  };
}

export async function initOfficeHostBridge(): Promise<OfficeHostBridge> {
  const office = (globalThis as unknown as { Office?: OfficeGlobal }).Office;
  if (office && typeof office.onReady === 'function') {
    try {
      const info = await Promise.race([
        office.onReady(),
        new Promise<{ host?: string | null }>((resolve) => {
          setTimeout(() => resolve({ host: null }), 1200);
        }),
      ]);
      const hostName = String(info?.host || '').toLowerCase();
      if (hostName === 'word') return createNativeWordBridge();
      if (hostName === 'excel') return createNativeExcelBridge();
      if (hostName === 'powerpoint') return createNativePowerPointBridge();
    } catch {
      // Fall through cleanly to browser preview mock host.
    }
  }
  return createMockOfficeBridge(resolveRequestedMockHost());
}

export function hostDisplayName(host: OfficeHostKind): string {
  if (host === 'excel') return 'Excel';
  if (host === 'powerpoint') return 'PowerPoint';
  if (host === 'web_preview') return 'Web 阅读';
  return 'Word';
}
