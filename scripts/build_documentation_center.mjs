import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

export const API_DOMAINS = ['sessions','datahub','assets','capabilities','mcp','events','ai-news','report-workflows','legacy-reports','automation','hot','knowledge','frameworks','operations','integrations','local-integrations','strategy','documentation'];
export const MCP_SUBPAGES = [
  'stock','fund','index','bond','docs','economic','analytics','derivatives','industry-alt','quant-factor',
  'search-assets','get-trading-calendar','get-stock-quote','get-stock-kline','get-stock-profile','get-stock-financials','get-stock-holders-events','get-stock-flow-margin','get-stock-board','get-stock-consensus','get-stock-risk-metrics',
  'get-fund-quote','get-fund-kline','get-fund-detail',
  'get-index-quote','get-index-kline','get-index-profile','get-index-constituents','get-industry-classification',
  'get-bond-market-data','get-bond-basicinfo','get-bond-issuer-financials',
  'search-announcements','get-financial-news','get-intel-feed','search-research-reports','read-research-report','get-earnings-transcript','search-wechat-articles',
  'get-economic-series','get-economic-calendar','get-macro-allocation-signals',
  'get-database-schema','query-database-table','query-external-dataset',
  'get-futures-kline','get-futures-positions','get-option-chain','get-commodity-spot','get-commodity-fundamentals',
  'get-industry-chain-metrics','get-prediction-market-odds','get-global-fund-flows',
  'search-quant-factors','get-quant-factor-values','get-risk-model','get-quant-portfolios-signals','search-quant-papers',
];
export const SKILL_CATEGORIES = [
  'document-research',
  'company',
  'industry',
  'fund',
  'market',
  'factor-research',
  'reports-and-materials',
  'events-and-policy',
  'industries-and-themes',
  'corporate-earnings',
  'macro-and-assets',
  'research-frameworks',
  'market-monitoring',
  'portfolio',
  'quantitative-research',
  'investors-international',
  'investors-domestic',
  'research-packs',
  'workflows',
  'methods',
];
export const CENTER_DOCUMENT_NAMES = ['architecture','getting-started','guide-data','guide-skills','guide-mcp','reference-data','reference-data-sources','reference-skills','reference-datahub-tools','reference-api','architecture-guide','design-weknora-datahub','operations-guide','troubleshooting','glossary','documentation-version',...SKILL_CATEGORIES.map(name=>'reference-skills-'+name),...API_DOMAINS.map(name=>'reference-api-'+name),...MCP_SUBPAGES.map(name=>'reference-datahub-tools-'+name)];

export function renderDocumentationCenter(root, legacyArtifacts) {
  if(!fs.existsSync(path.join(root,'docs/manual/navigation.json')))return {};
  const generated=spawnSync(process.env.RWB_TEST_PYTHON || 'python3',['-X','utf8',fileURLToPath(new URL('./documentation_center.py',import.meta.url)),root],{input:JSON.stringify(legacyArtifacts)+'\n',encoding:'utf8',maxBuffer:128*1024*1024});
  if(generated.error || generated.status!==0)throw new Error('Documentation center generation failed: '+(generated.stderr || generated.error?.message || 'unknown error'));
  const result=JSON.parse(generated.stdout);
  const expected=new Set(['index.html','api-manual.html',...CENTER_DOCUMENT_NAMES.map(name=>name+'.html')]);
  const names=Object.keys(result);
  if(names.length!==expected.size || names.some(name=>!expected.has(name) || typeof result[name]!=='string'))throw new Error('Documentation center inventory mismatch');
  return Object.fromEntries(names.map(name=>['outputs/research-web-architecture/'+name,result[name]]));
}
