import React from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { SafeMarkdown } from './workspace-utils';

type ReportSource={id:string;title:string;provider?:string;asof?:string;datasetId?:string};
export type ResearchExport={question:string;markdown:string;model:string;sources:ReportSource[];date?:Date};

// Standalone printed page, independent of the active Web theme.
const reportCSS = `
.fg-paper{--ink:#16182B;--sub:#6B6E80;--ind:#2D1FD1;color:#16182B;background:#fff;font-family:"PingFang SC","Noto Sans SC","Source Han Sans SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;font-size:14px;line-height:1.85;letter-spacing:.01em;-webkit-font-smoothing:antialiased}
.fg-paper *{box-sizing:border-box}
.fg-paper .cover{padding:56px 64px 40px;border-bottom:1px solid #E1DFDA;background:#FAFAF8;position:relative}
.fg-paper .cover:before{content:"";position:absolute;left:0;top:0;bottom:0;width:6px;background:#2D1FD1}
.fg-paper .wordmark{font-family:"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif;font-size:15px;letter-spacing:.04em;color:#16182B}
.fg-paper .wordmark small{display:block;margin-top:4px;font-family:"PingFang SC","Noto Sans SC","Source Han Sans SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;font-size:10px;letter-spacing:.28em;color:#2D1FD1;font-weight:600}
.fg-paper .kicker{margin-top:44px;font-size:10.5px;letter-spacing:.3em;color:#2D1FD1;font-weight:600}
.fg-paper .cover h1{margin:12px 0 0;font-family:"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif;font-size:30px;line-height:1.35;font-weight:700;color:#16182B;letter-spacing:.01em}
.fg-paper .q{margin-top:18px;padding-left:14px;border-left:2px solid #E1DFDA;color:#4A4D63;font-size:13.5px}
.fg-paper .meta{margin-top:28px;display:flex;gap:28px;flex-wrap:wrap;font-size:11.5px;color:#6B6E80}
.fg-paper .meta b{display:block;font-weight:500;color:#16182B;font-size:12.5px;margin-top:2px}
.fg-paper .doc{padding:36px 64px 56px}
.fg-paper h2{font-family:"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif;font-size:20px;font-weight:700;margin:40px 0 14px;padding-bottom:8px;border-bottom:1px solid #E1DFDA;color:#16182B;break-after:avoid}
.fg-paper h2 .no{color:#2D1FD1;margin-right:4px}
.fg-paper h3{font-size:15.5px;font-weight:600;margin:24px 0 8px;color:#3A2BA3;break-after:avoid}
.fg-paper h4{font-size:14px;font-weight:600;margin:16px 0 6px}
.fg-paper p{margin:8px 0}
.fg-paper strong{font-weight:600;color:#16182B}
.fg-paper ul,.fg-paper ol{margin:8px 0;padding-left:22px}
.fg-paper li{margin:3px 0}
.fg-paper li::marker{color:#2D1FD1}
.fg-paper blockquote{margin:12px 0;padding:8px 16px;border-left:2px solid #2D1FD1;background:#F1F0FC;color:#4A4D63}
.fg-paper code{font-family:ui-monospace,Menlo,monospace;font-size:12px;background:#F6F6F3;padding:1px 4px}
.fg-paper table{width:100%;border-collapse:collapse;margin:14px 0 18px;font-size:12.5px;line-height:1.6;break-inside:auto}
.fg-paper thead th{background:#16182B;color:#fff;font-weight:500;text-align:left;padding:8px 10px;border:0}
.fg-paper td{padding:7px 10px;border-bottom:1px solid #E1DFDA;vertical-align:top}
.fg-paper tbody tr:nth-child(even) td{background:#F6F6F3}
.fg-paper tr{break-inside:avoid}
.fg-paper td.num,.fg-paper th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.fg-paper sup.cite+sup.cite:before{content:","}
.fg-paper sup.cite{font-size:9.5px;color:#2D1FD1;font-weight:600;margin-left:1px;vertical-align:super;line-height:0}
.fg-paper .sec-core{margin:28px 0;padding:6px 24px 14px;background:#F1F0FC;border-left:4px solid #2D1FD1}
.fg-paper .sec-core h2{border-bottom-color:rgba(45,31,209,.18);margin-top:18px}
.fg-paper .sec-risk{margin:28px 0;padding:6px 24px 14px;background:#FBF3F0;border-left:4px solid #A4432C}
.fg-paper .sec-risk h2,.fg-paper .sec-risk h2 .no{color:#A4432C;border-bottom-color:rgba(164,67,44,.2)}
.fg-paper .sec-src{font-size:12px;color:#4A4D63}
.fg-paper .sec-src ul,.fg-paper .sec-src ol{list-style:none;padding-left:0;counter-reset:s}
.fg-paper .sec-src li{padding:5px 0 5px 34px;border-bottom:1px dashed #E1DFDA;position:relative}
.fg-paper .sec-src li .sid{position:absolute;left:0;top:5px;min-width:26px;font-size:10.5px;color:#2D1FD1;font-weight:600}
.fg-paper .foot{margin-top:40px;padding-top:12px;border-top:1px solid #E1DFDA;font-size:10.5px;color:#6B6E80;display:flex;justify-content:space-between}
@media print{
  @page{size:A4;margin:20mm 16mm 18mm;
    @top-left{content:var(--pdf-title,"FinGPT 研究报告");font:9px "PingFang SC","Noto Sans SC","Source Han Sans SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;color:#6B6E80}
    @top-right{content:"FinGPT";font:9px "Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif;color:#6B6E80}
    @bottom-center{content:"第 " counter(page) " 页 / 共 " counter(pages) " 页";font:9px "PingFang SC","Noto Sans SC","Source Han Sans SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;color:#6B6E80}}
  @page:first{margin-top:0;@top-left{content:none}@top-right{content:none}}

  .fg-paper .cover{padding:72px 10mm 40px;min-height:250mm;display:flex;flex-direction:column}
  .fg-paper .cover .meta{margin-top:auto}
  .fg-paper .doc{padding:20px 0 0}
  .fg-paper .cover{break-after:page}
  .fg-paper .foot{display:none}
}
.fg-paper{overflow-wrap:anywhere;print-color-adjust:exact;-webkit-print-color-adjust:exact}.fg-paper table{table-layout:auto}.fg-paper pre{white-space:pre-wrap}.fg-paper .sec-src p .sid{position:static;margin-right:5px}`;

function element(tag:string,text='',name='') {
  const el=document.createElement(tag);
  el.textContent=text;
  if(name)el.className=name;
  return el;
}
const stamp = (value:Date) => value.toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'long',day:'numeric'});
export function reportTitle(r:ResearchExport){
  return (r.markdown.match(/^\s*#\s+(.+)$/m)?.[1]||r.question||'FinGPT 研究报告').replace(/\*\*/g,'').trim();
}
export function exportName(r:ResearchExport) {
  return reportTitle(r).replace(/[\\/:*?"<>|\s]+/g,'_').slice(0,60)||'FinGPT';
}
function reportBody(r:ResearchExport,body:HTMLElement) {
  const ids=new Map<string,number>();
  const references=new Map<number,ReportSource>();
  for(const [i,s] of r.sources.entries()){
    const n=/^S\d+$/.test(s.id)?Number(s.id.slice(1)):i+1;
    ids.set(s.id,n);ids.set('S'+n,n);
    if(s.datasetId)ids.set('dataset:'+s.datasetId,n);
    references.set(n,s);
  }
  const markdown=r.markdown.replace(/^\s*#\s+(.+)$/m,'').trim().replace(/\[(S\d+|(?:file|dataset):[^\]\s]+)\](?!\()/g,(token,id)=>ids.has(id)?'['+ids.get(id)+'](#cite-'+ids.get(id)+')':token);
  const container=element('div');
  const root=createRoot(container);
  try{
    flushSync(()=>root.render(<SafeMarkdown content={markdown}/>));
    const original=container.firstElementChild;
    if(!original)throw new Error('没有可导出的正文。');
    let section:HTMLElement=body;
    let sourceSection=false;
    const cited=new Set<number>();
    for(const item of Array.from(original.children)){
      let block=item.cloneNode(true) as HTMLElement;
      const level=Number(block.tagName.match(/^H(\d)$/)?.[1]);
      if(level){
        const title=block.textContent||'';
        const heading=element('h'+Math.max(2,level-1));
        heading.append(...Array.from(block.childNodes));
        block=heading;
        if(level<=3){
          const no=title.match(/^[一二三四五六七八九十]+、/)?.[0];
          if(no){block.replaceChildren(element('span',no,'no'),document.createTextNode(title.slice(no.length)));}
          const type=/核心|结论|投资建议/.test(title)?'sec-core':/风险/.test(title)?'sec-risk':/来源|参考/.test(title)?'sec-src':'';
          sourceSection=type==='sec-src';
          if(type){section=element('section','',type);body.append(section);}else section=body;
        }
      }
      if(block.querySelector('table'))block=block.querySelector('table')!;
      for(const anchor of Array.from(block.querySelectorAll('a'))){
        const number=anchor.getAttribute('href')?.match(/^#cite-(\d+)$/)?.[1];
        if(number){
          cited.add(Number(number));
          anchor.replaceWith(sourceSection?element('span','['+number+']','sid'):element('sup',number,'cite'));
        }else anchor.replaceWith(document.createTextNode(anchor.textContent||''));
      }
      for(const cell of block.querySelectorAll('td,th')){
        if(/^\s*[-+−]?[\d,]+(\.\d+)?\s*(%|pct|倍|x|亿元|亿|万元|万|元|GWh|bp)?\s*$/i.test(cell.textContent||''))cell.className='num';
      }
      section.append(block);
    }
    if(references.size && !body.querySelector('.sec-src')){
      const sources=element('section','','sec-src');sources.append(element('h2','来源'));
      const ul=element('ul');
      for(const [n,ref] of references){
        if(cited.size && !cited.has(n))continue;
        const li=element('li');
        li.append(element('span','['+n+']','sid'),document.createTextNode([ref.title,ref.provider,ref.asof].filter(Boolean).join(' · ')));
        ul.append(li);
      }
      sources.append(ul);body.append(sources);
    }
  } finally {root.unmount();}
}

export function exportPage(r:ResearchExport) {
  const article=element('article','','fg-paper');
  const style=element('style',reportCSS);
  const cover=element('header','','cover');
  const wordmark=element('div','FinGPT','wordmark');wordmark.append(element('small','金融工程分析工作台'));
  const title=reportTitle(r);
  cover.append(wordmark,element('div','RESEARCH REPORT · 研究报告','kicker'),element('h1',title));
  if(r.question!==title)cover.append(element('div',r.question,'q'));
  const meta=element('div','','meta');
  for(const [k,v] of [['日期',stamp(r.date||new Date())],['模型档位',r.model],['生成','FinGPT 投研 Agent']]){
    if(v){const entry=element('div',k);entry.append(element('b',v));meta.append(entry);}
  }
  cover.append(meta);
  const body=element('main','','doc');
  reportBody(r,body);
  const foot=element('div','','foot');
  foot.append(element('span','FinGPT'),element('span','本报告由 AI 根据本轮研究资料生成，仅供参考，不构成投资建议'));
  body.append(foot);
  article.append(style,cover,body);
  return article;
}

export function printReport(r:ResearchExport){
  const article=exportPage(r);
  const tab=window.open('','_blank');
  if(!tab)throw new Error('请允许打开打印预览。');
  tab.opener=null;tab.document.title=reportTitle(r);tab.document.documentElement.lang='zh-CN';
  tab.document.body.style.margin='0';
  tab.document.body.append(article);
  void tab.document.fonts.ready.then(()=>tab.print());
}

export async function exportImage(r:ResearchExport):Promise<Blob> {
  const paper=exportPage(r);
  const holder=element('div');
  Object.assign(holder.style,{position:'fixed',width:'900px',left:'-10000px',top:'0',pointerEvents:'none'});
  holder.append(paper);document.body.append(holder);
  try {
    await document.fonts.ready;
    const height=Math.ceil(paper.getBoundingClientRect().height);
    if(!height || height>30000)throw new Error('长图高度超出限制，请使用打印版。');
    const scale=Math.min(2,Math.floor(30000/height),Math.sqrt(55000000/(900*height)));
    const html=new XMLSerializer().serializeToString(paper);
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="900" height="'+height+'"><foreignObject width="900" height="'+height+'">'+html+'</foreignObject></svg>';
    const img=new Image();
    img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);
    await img.decode();
    const canvas=document.createElement('canvas');canvas.width=Math.floor(900*scale);canvas.height=Math.ceil(height*scale);
    const ctx=canvas.getContext('2d');
    if(!ctx)throw new Error('浏览器无法绘制报告长图。');
    ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(img,0,0,canvas.width,canvas.height);
    return await new Promise<Blob>((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('报告图片导出失败。')),'image/png'));
  } finally{holder.remove();}
}
