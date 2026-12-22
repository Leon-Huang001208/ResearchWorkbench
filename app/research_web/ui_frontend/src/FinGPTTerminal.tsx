import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button, GlassSurface, GlassModal, notifyToast, SegmentedControl, Select, Tabs } from './components';
import { ShellIcon } from './icons';
import { wordDocument } from './FinGPTWord';
import { exportImage, exportName, printReport, reportTitle, type ResearchExport } from './FinGPTExport';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type { FinGPTWorkspaceProps } from './workspace-types';

type Source = {
  id:string; title:string; url?:string; provider?:string; asof?:string;
  excerpt?:string; channel?:string; datasetId?:string; row_offset?:number; cached?:boolean; count?:number;
};
type Step = {
  title:string; detail?:string; args?:string; status:string; kind?:string; name?:string;
  sourceIds?:string[]; callId?:string; at?:number; ms?:number; subId?:string;
  seq?:number; reason?:string; hint?:string; group?:string; pct?:number;
};
type Note = {title:string;body:string;at?:number;subId?:string};
type SkillField={type:string;description?:string;enum?:string[];default?:unknown;unit?:string;maxLength?:number;items?:{type:string}};
type DeskSkill={execution?:string;id:string;name:string;desc:string;mode:string;category:string;available:boolean;inputSchema:{properties:Record<string,SkillField>;required?:string[]};steps:{tool:string}[]};
type SkillChoice={id:string;arguments:Record<string,unknown>};
type ResearchRound={id:number;mode:string;status:string;plan:Step[];steps:Step[];sources:Source[];notes:Note[];pct?:number;stage:string;duration?:number;suggestions:string[];skill?:string;answer:string};
type Turn = {turn?:ResearchRound;id:string;seq?:number;role:string;text:string;streaming?:boolean;feedback?:string;intermediate?:boolean};
type Recording = {rec:string;title:string;prompt:string};
type Answer = {
  local?:boolean;sessionId?:string;mode?:string;
  question:string; answer:string; sources:Source[]; steps:Step[]; questions:string[];
  suggestions:string[]; timeline?:Step[]; notes?:Note[];
};
type Study = {id:string; title:string; href:string; running:boolean; mode:string; time:number; model?:string; status:string; progress?:number};
type Choice = {id:string; name:string; description:string; availability:string; kind?:string};
type DataResult = {rows: Record<string,unknown>[]; tool_name:string; source:string; provider:string; as_of:string; retrieved_at:string; limitations:string[]; export_url?:string};
type Domain = {name:string; tools:{name:string; description:string; input_schema:{properties:Record<string,unknown>; required?:string[]}}[]};

export interface TerminalModel {
  engine:string;desk?:ResearchRound;recipe?:SkillChoice;
  options:(engine:string,skill?:SkillChoice)=>void;
  skills:(signal:AbortSignal)=>Promise<DeskSkill[]>;
  methods:(signal:AbortSignal)=>Promise<DeskSkill[]>;
  ready:boolean; model:string; lastMode:string; running:boolean; canStop:boolean; status:string; duration:number; skillName:string;
  messages:Turn[]; runError:string; errorReading:boolean; reopen:()=>Promise<void>;
  queryRows:(id:string,historyId?:string,offset?:number)=>Promise<Record<string,unknown>[]>;
  refreshHistory:()=>Promise<void>;
  history:Study[]; sources:Source[]; steps:Step[]; plan:Step[]; notes:string[]; report:string;
  issues:string[]; quality?:string; files:{url:string;name:string}[];
  tools:Choice[]; capabilities:Choice[]; toolIds:string[]; methodIds:string[]; formats:string[]|null;
  directory:()=>Promise<Domain[]>;
  cases:(signal:AbortSignal)=>Promise<Recording[]>;
  replayStudy:(id:string,signal:AbortSignal)=>Promise<Answer>;
  replay:(rec:string,signal:AbortSignal)=>Promise<Answer>;
  summarize:(question:string,result:DataResult)=>Answer;
  lookup:(question:string,signal:AbortSignal)=>Promise<DataResult>;
  query:(name:string,args:Record<string,unknown>,signal:AbortSignal)=>Promise<DataResult>;
  send:(question:string)=>Promise<void>; cancel:()=>Promise<void>; reset:()=>Promise<void>;
  setDraft:(text:string)=>void; upload:(files:File[])=>Promise<void>; remove:(id:string)=>void;
  rename:(id:string,title:string)=>Promise<void>; trash:(id:string)=>Promise<void>;
  choose:(kind:string,id:string)=>void; format:(formats:string[]|null)=>void;
  vote:(id:string,value:string)=>void; save:(text:string)=>Promise<void>;
  track:(q:string)=>void; log:(event:string)=>void;
}

const examples = [
  {value:'quick', label:'快速问答', time:'~15s', text:'中际旭创现在估值贵吗？', sub:'实时行情 + 历史 PE/PB 分位核查', icon:'zap'},
  {value:'deep', label:'研究模式', time:'~60s', text:'深度研究江波龙的基本面、估值与技术面', sub:'子问题并行检索 + 盈利预期验证', icon:'book'},
  {value:'agent', label:'Agent 模式', time:'~120s', text:'对比中际旭创和江波龙，谁更值得配置？', sub:'反思补数 + 结构化投资备忘录', icon:'network'},
];
const labels:Record<string,string> = {completed:'已完成',done:'已完成',success:'已完成',failed:'失败',running:'执行中',in_progress:'执行中',pending:'待处理',cancelled:'已停止',passed:'核验通过',incomplete:'有待核实',invalid:'检查未通过',unavailable:'不可用',limited:'受限',available:'可用',credential_required:'需要授权',blocked_config:'待配置'};
const formats = ['md','html','docx','xlsx','pptx','png','pdf'];
const errorText = (err:unknown)=>err instanceof Error ? err.message : '操作未完成，请重试。';
function sourceNumber(s:Source,i:number) {
  return /^S[1-9]\d*$/.test(s.id)?Number(s.id.slice(1)):i+1;
}

function SourceCard({item,n,t,focused,historyId}:{item:Source;n:number;t:TerminalModel;focused:boolean;historyId?:string}) {
  const [rows,setRows]=useState<Record<string,unknown>[]>();
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const [expanded,setExpanded]=useState(false);
  const url=sanitizeHref(item.url);
  async function inspect() {
    if(rows || !item.datasetId){setExpanded(!expanded);return;}
    setLoading(true);setError('');
    try{
      const result=await t.queryRows(item.datasetId,historyId,item.row_offset);
      if(!result.length)throw new Error('这条快照记录暂时无法读取。');
      setRows(result);setExpanded(true);
    }
    catch(e){setError(errorText(e));t.log('source_unavailable');}
    finally{setLoading(false);}
  }
  const label=item.provider==='ext_alphadesk'?'AlphaDesk':item.provider;
  return <li id={'fg-source-'+n} tabIndex={-1} data-active={focused}>
    <span className="fg-source-id" aria-label={'S'+n}>{n}</span>
    <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
      <small className="fg-ref-meta">{[item.channel,label].filter(Boolean).join(' · ') || '参考来源'}<time>{(item.asof||'').replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3').slice(5,10)}</time></small>
      <strong>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{item.title || item.id}<ShellIcon name="externalLink"/></a> : item.title || item.id}</strong>

      {item.excerpt && <p>{item.excerpt}</p>}
      {item.datasetId && <Button size="sm" variant="ghost" className="fg-preview-data" aria-label={expanded?'收起数据':'查看数据'} data-tooltip={expanded?'收起数据':'查看数据'} pending={loading} onClick={()=>void inspect()}>
        <ShellIcon name="database"/></Button>}
      {error && <small role="alert">{error}</small>}
      {expanded && rows && <div className="fg-source-rows"><small>{item.row_offset===undefined?'快照前 '+rows.length+' 条':'原始快照第 '+(item.row_offset+1)+' 条'}</small>
        <pre>{JSON.stringify(rows,null,2)}</pre></div>}
    </div>
  </li>;
}

const kinds:Record<string,string>={'金融数据库':'基础数据库','宏观数据库':'基础数据库','公告资讯':'研究调研','指标':'基础数据库'};
function toolGroup(s:Step) {
  if(s.group)return kinds[s.group]||s.group;
  if(/news|announcements|intel|reports|transcript|wechat/.test(s.name||''))return '研究调研';
  if(/skill|agent|strategy|glossary|framework|pressure|signal/.test((s.name||'')+(s.hint||'')))return '研究洞察';
  return '基础数据库';
}
function toolQuery(s:Step) {
  if(s.hint)return s.hint;
  try {
    const a=JSON.parse(s.args || '{}');
    const query=a.query || a.keyword || a.code || a.codes || a.asset || a.assets || a.symbol || a.series || a.index || a.metric || a.dataset || s.title;
    return Array.isArray(query)?query.join('、'):String(query);
  } catch {return s.title;}
}
function StepLine({step:s}:{step:Step}) {
  const [expanded,setExpanded]=useState(false);
  const failed=s.status==='failed';
  const query=toolQuery(s);
  const icon=s.kind==='file'?'document':s.kind==='review'?'shield':'search';
  const verb=failed?'检索失败':s.status==='running'?'正在检索':'完成检索';
  if(s.kind==='summary'||s.kind==='note')return <div className="fg-intro">{s.detail || s.title}</div>;
  const special=s.name && /^(research_|skill|subagent|ask_user|rwb_record)/.test(s.name);
  return <div className="fg-step" data-status={s.status}>
    <Button variant="ghost" size="sm" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}
      data-tooltip={[s.name,query,s.reason].filter(Boolean).join(' · ')}>
      <ShellIcon name={icon}/>
      {s.kind==='tool' && !special ? <>
        <span>{verb}</span><b>「{toolGroup(s)}」</b><span className="fg-step-query">{query}</span>
      </> : <span className="fg-step-query">{s.kind==='file'?'完成'+s.title.replace(/^新建 /,'创建文件 ').replace(/^更新 /,'修改文件 '):s.title}</span>}
      {s.reason && <span className="fg-reason">{s.reason}</span>}
    </Button>
    {expanded && <div className="fg-detail">
      <strong>{s.name || s.title}</strong> · {labels[s.status] || s.status}
      {s.ms!==undefined?' · '+(s.ms/1000).toFixed(1)+'s':''}
      {s.args && <pre>{s.args}</pre>}{s.detail && <div className="fg-step-body">{s.detail}</div>}
    </div>}
  </div>;
}
function Activity({steps}:{steps:Step[]}) {
  return <div className="fg-steps">{steps.map((s,i)=><StepLine key={s.callId||s.seq||i} step={s}/>)}</div>;
}
function ResearchTrail({steps,plan,running,agent,stage,percent,stop,backgroundTask=false}:{
  steps:Step[];plan:Step[];running:boolean;agent:boolean;stage?:string;percent?:number;stop?:()=>void;backgroundTask?:boolean
}) {
  const [expand,setExpand]=useState<boolean|null>(null);
  const expanded=expand??(agent||running);
  const completed=plan.filter(p=>p.status==='completed').length;
  const progress=percent ?? (plan.length?Math.floor(100*completed/plan.length):undefined);
  const body=useRef<HTMLDivElement>(null);
  const end=useRef(true);
  useLayoutEffect(()=>{const el=body.current;if(el&&end.current)el.scrollTop=el.scrollHeight;},[steps.length,expanded]);
  if(!steps.length && !running && !plan.length)return null;
  const grouped=new Set(plan.map((p,i)=>p.subId || String(i+1)));
  const items=steps.filter(s=>s.kind!=='plan' && s.title!=='研究完成');
  const loose=items.filter(s=>!s.subId||!grouped.has(s.subId));
  const intro=loose.filter(s=>s.kind==='summary' && s.title!=='研究小结');
  const other=loose.filter(s=>!intro.includes(s));
  return <section className="fg-trail" aria-label="研究过程" data-agent={agent} data-active={running}>
    {!agent && <Button variant="ghost" className="fg-think" size="sm" aria-expanded={expanded} onClick={()=>setExpand(!expanded)}>
      <ShellIcon name={running?'spinner':'checkCircle'}/>{running?'思考分析':'已完成分析'}
      <span>{steps.filter(s=>s.kind==='tool').length} 次工具调用</span>
      <ShellIcon name={expanded?'chevronUp':'chevronDown'}/>
    </Button>}
    {expanded && <div className="fg-think-body" ref={body} onScroll={e=>{const el=e.currentTarget;end.current=el.scrollTop+el.clientHeight>=el.scrollHeight-36;}}>
      {agent && !steps.length && !plan.length && running && <div className="fg-intro">正在理解您的需求并规划任务…</div>}
      {!agent && !steps.length && running && <div className="fg-intro">{stage || '资料搜集中…'}</div>}
      {agent && <Activity steps={intro}/>}
      {plan.map((p,i)=>{
        const matched=items.filter(s=>s.subId===(p.subId||String(i+1)));
        const note=matched.find(s=>s.kind==='note');
        return <section className="fg-task" key={i}>
          <div className="fg-task-q" data-status={p.status}>
            <span>{p.status==='completed'?<ShellIcon name="check"/>:p.status==='interrupted'?<ShellIcon name="stop"/>:p.status!=='pending'?<ShellIcon name="spinner"/>:null}</span>
            <strong>{!agent && (i+1)+'. '}{p.title}</strong>
          </div>
          <div className="fg-task-steps"><Activity steps={matched.filter(s=>s.kind!=='note')}/>
            {note?.detail && <p>{note.detail.replace(/\[S\d+\]|[*#|>]/g,'').replace(/\s+/g,' ').slice(0,90)}…</p>}
          </div>
        </section>;
      })}
      <Activity steps={agent?other:loose}/>
    </div>}
    {agent && running && <div className="fg-runbar" role="status">
      <ShellIcon name="spinner"/><div><strong>任务运行中 {progress===undefined?'':progress+'%'}</strong>
      <small>{stage || plan.find(p=>p.status==='in_progress')?.title || steps.at(-1)?.title || '正在拆解任务'}</small>
      {backgroundTask && <small>任务已在后台执行，可以切换至其他研究</small>}
      <progress aria-label="任务进度" value={progress} max={100}/></div>
      {stop && <Button variant="ghost" size="sm" aria-label="停止回答" data-tooltip="停止回答" onClick={stop}><ShellIcon name="stop"/></Button>}
    </div>}
  </section>;
}

function groupedSources(sources:Source[],steps:Step[],agent:boolean,question:string) {
  const seen=new Set<string>();
  const groups:{name:string;kind:string;items:Source[]}[]=[];
  if(agent)for(const step of steps.filter(s=>s.kind==='tool')){
    const items=sources.filter(s=>step.sourceIds?.includes(s.id)&&!seen.has(s.id));
    if(!items.length)continue;
    items.forEach(s=>seen.add(s.id));
    groups.push({name:toolQuery(step),kind:toolGroup(step),items});
  }
  const rest=sources.filter(s=>!seen.has(s.id));
  if(rest.length||!agent)groups.push({name:agent?'其他参考文件':question,kind:agent?'数据来源':'',items:rest});
  return groups;
}

function playback(record:Answer,shown:number) {
  const events=record.timeline || [];
  const visible=events.filter(e=>(e.at||0)<=shown);
  const result:Step[]=[];
  const calls=new Map<string,number>();
  const ids=new Set<string>();
  let body='',stage='',pct:number|undefined;
  for(const event of visible) {
    for(const id of event.sourceIds||[])ids.add(id);
    if(event.kind==='answer'){body+=event.detail || '';stage='撰写报告';continue;}
    if(event.kind==='progress'){stage=event.title;pct=event.pct;continue;}
    if(event.status==='running' && event.kind!=='tool'){stage=event.title;continue;}
    if(event.kind==='plan' && event.title==='拆解研究任务'){result.push({...event,kind:'summary'});continue;}
    const found=event.callId?calls.get(event.callId):undefined;
    if(found!==undefined) result[found]=event;
    else {
      if(event.callId)calls.set(event.callId,result.length);
      result.push(event);
    }
  }
  const complete=shown>=100;
  return {
    steps:events.length?result:record.steps.slice(0,Math.ceil(record.steps.length*shown/100)),
    plan:record.questions.map((q,i)=>{
      const subId=String(i+1);
      const done=complete || visible.some(e=>e.title==='子问题 '+subId+' 已完成');
      return {subId,title:q,status:done?'completed':visible.some(e=>e.subId===subId)?'in_progress':'pending'};
    }),
    sources:record.sources.filter(s=>complete || ids.has(s.id)),
    notes:(record.notes || []).filter(n=>complete || (n.at||0)<=shown),
    stage:complete?'研究过程':stage||'回放研究过程',pct:complete?100:pct,
    body:complete?record.answer:body,
  };
}

function Markdown({text,sources,open}:{text:string;sources:Source[];open:(index:number)=>void}) {
  const content = text.replace(/\[(S\d+|(?:dataset|file):[^\]\s]+)\](?!\()/g,(token:string,id:string)=>{
    const index = sources.findIndex((s,i)=>s.id===id || 'S'+sourceNumber(s,i)===id || (s.datasetId && 'dataset:'+s.datasetId===id));
    if(index<0)return token; const n=sourceNumber(sources[index],index);return '['+n+'](#fg-source-'+n+')';
  });
  return <div className="fg-body" onClick={event=>{
    const href=(event.target as HTMLElement).closest('a')?.getAttribute('href');
    if(href?.startsWith('#fg-source-')) {event.preventDefault(); open(Number(href.slice(11)));}
  }}><SafeMarkdown content={content}/></div>;
}

function NoteFile({name,body,refs,open}:{name:string;body:string;refs:Source[];open:(n:number)=>void}){
  const [expanded,setExpanded]=useState(false);
  const filename=name.replace(/[\\/:*?"<>|\r\n]/g,'_').slice(0,72).replace(/\.md$/i,'')+'.md';
  return <div className="fg-note">
    <Button size="sm" variant="ghost" className="fg-note-button" aria-expanded={expanded} onClick={()=>setExpanded(v=>!v)}>
      <ShellIcon name="document"/>{name}
    </Button>
    {expanded && <div className="fg-note-body">
      <Markdown text={body} sources={refs} open={open}/>
      <Button size="sm" onClick={()=>download(new Blob([body],{type:'text/markdown;charset=utf-8'}),filename)}>
        <ShellIcon name="download"/>下载
      </Button>
    </div>}
  </div>;
}

function studyStatus(status:string){
  const names:Record<string,string>={queued:'排队中',running:'运行中',completed:'已完成',failed:'失败',interrupted:'已中断',cancelled:'已停止',blocked:'受限',waiting_input:'待确认'};
  return names[status] || '';
}

function timeOf(seconds:number) {
  const d=new Date(seconds>1e12?seconds:seconds*1000);
  if(Number.isNaN(d.valueOf()))return '';
  return d.toDateString()===new Date().toDateString()
    ?d.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})
    :d.toLocaleDateString('zh-CN',{month:'numeric',day:'numeric'});
}

type FormProps = FinGPTWorkspaceProps & {terminal: TerminalModel;children:React.ReactNode};
export function FinGPTTerminal(p:FormProps) {
  const t=p.terminal;
  const [draft,setDraft]=useState(p.draft);
  const [panel,setPanel]=useState('');
  const [workspace,setWorkspace]=useState('refs');
  const [hideDesk,setHideDesk]=useState(false);
  const [narrow,setNarrow]=useState(()=>window.matchMedia('(max-width: 74rem)').matches);
  const [pending,setPending]=useState('');
  const [cases,setCases]=useState<Recording[]>([]);
  const [methods,setMethods]=useState<DeskSkill[]>([]);
  const [methodStatus,setMethodStatus]=useState('idle');
  const [methodRetry,setMethodRetry]=useState(0);
  const [featured,setFeatured]=useState<string[]>([]);
  const selectionKey='rwb.fingpt.featured.'+p.accountNamespace;
  useEffect(()=>{
    setCases([]);setSkills([]);setMethods([]);setMethodStatus('idle');setSelected(undefined);setRecord(undefined);
    try{
      const list=JSON.parse(localStorage.getItem(selectionKey)||'[]');
      setFeatured(Array.isArray(list)?list.filter(x=>typeof x==='string'):[]);
    }catch{setFeatured([]);t.log('featured_load_failed');}
  },[selectionKey]);
  function toggleFeatured(item:Study){
    if(!featured.includes(item.id) && !t.history.some(row=>row.id===item.id && !row.running))return;
    const next=featured.includes(item.id)?featured.filter(id=>id!==item.id):[item.id,...featured];
    try{localStorage.setItem(selectionKey,JSON.stringify(next));}
    catch{t.log('featured_save_failed');setProblem('无法保存个人精选，请检查浏览器存储。');return;}
    setFeatured(next);dismiss();
  }
  const [caseFailure,setCaseFailure]=useState(false);
  const [retry,setRetry]=useState(0);
  const [selected,setSelected]=useState<Study>();
  const [title,setTitle]=useState('');
  const [pinned,setPinned]=useState<number>();
  const [skills,setSkills]=useState<DeskSkill[]>([]);
  const recipe=t.recipe;
  const [editing,setEditing]=useState<DeskSkill>();
  const [fields,setFields]=useState<Record<string,string>>({});
  const [record,setRecord]=useState<Answer>();
  const [output,setOutput]=useState<DataResult>();
  const [problem,setProblem]=useState('');
  const [loading,setLoading]=useState(false);
  const [local,setLocal]=useState(false);
  const [search,setSearch]=useState('');
  const [side,setSide]=useState(false);
  const [view,setView]=useState('tool');
  const [focus,setFocus]=useState(0);
  const [shown,setShown]=useState(0);
  const [paused,setPaused]=useState(false);
  const [direct,setDirect]=useState('');
  const [args,setArgs]=useState('{}');
  const [domains,setDomains]=useState<Domain[]>([]);
  const terminal=useRef<HTMLDivElement>(null);
  const input=useRef<HTMLTextAreaElement>(null);
  const attach=useRef<HTMLInputElement>(null);
  const request=useRef<AbortController | null>(null);
  const feed=useRef<HTMLDivElement>(null);
  const follow=useRef(true);
  const mode=examples.find(x=>x.value===p.researchDepth) || examples[0];
  const home=!record && !pending && !t.messages.length && !p.sessionId && !t.running && !p.loading && !t.errorReading;
  const replay=record ? playback(record,shown):null;
  const currentRound=t.messages.find(m=>m.turn && m.turn.id===pinned)?.turn || t.desk;
  const refs=replay?.sources || currentRound?.sources || t.sources;
  const agent=(record?.mode || currentRound?.mode || t.lastMode || mode.value)==='agent';
  const deskSteps=replay?.steps || currentRound?.steps || t.steps;
  const grouped=agent || (record?.mode || currentRound?.mode || mode.value)==='deep';
  const [away,setAway]=useState(false);
  const [deskAway,setDeskAway]=useState(false);
  const deskScroll=useRef<HTMLDivElement>(null);
  const notesScroll=useRef(true);
  const [full,setFull]=useState<{report:ResearchExport;roundId?:number}>();
  const [downloadReport,setDownloadReport]=useState<ResearchExport>();
  const [saving,setSaving]=useState('');
  const [exportError,setExportError]=useState('');
  const readMode=record?.mode || mode.value;
  const notes:Note[]=replay?.notes || currentRound?.notes || t.notes.map((body,i)=>({title:'研究笔记 '+(i+1),body}));
  const deskOpen=!home && !hideDesk && !narrow;
  const running=record ? shown<100 : t.running || !!pending;
  const currentQuestion=record?.question || pending || t.messages.find(m=>m.role==='user' && m.turn && m.turn.id===pinned)?.text || t.messages.filter(m=>m.role==='user').at(-1)?.text || p.sessionTitle || '研究';
  const fileItems=record?[]:t.files;
  const latest=t.messages.filter(m=>m.role==='user').at(-1);
  const tasks=replay?.plan || currentRound?.plan || t.plan;
  const visibleNotes=notes.length+tasks.length;
  const noteReport=replay?.body ?? currentRound?.answer ?? t.report;
  const showWriting=!!replay ? shown<100 : t.running && currentRound===t.desk;
  const taskText=tasks.map(s=>'- ['+(s.status==='completed'?'x':' ')+'] '+s.title).join('\n');
  const showSidebar=(target:string)=>{
    setWorkspace(target);setHideDesk(false);
    if(narrow)setPanel('detail');
  };
  const enabled=!pending && !p.busy && !t.running && !p.loading && !loading;
  const picked=[...t.toolIds,...t.methodIds,p.selectedSkill].filter(Boolean);
  const modelValue=local?'local':p.model;

  const controls=examples.map(({value,label})=>({value,label}));

  const functions=[...t.tools,...t.capabilities];
  const openExport=(report:ResearchExport)=>{setExportError('');setDownloadReport(report);};
  async function saveReport(format:string){
    if(!downloadReport || saving)return;
    setSaving(format);setExportError('');
    const report=downloadReport;
    const file=exportName(report);
    try{
      if(format==='pdf')printReport(report);
      else if(format==='png')download(await exportImage(report),file+'.png');
      else if(format==='docx')download(wordDocument(report),file+'.docx');
      else download(new Blob([reportWithSources(report)],{type:'text/markdown;charset=utf-8'}),file+'.md');
      setDownloadReport(undefined);
    }catch(error){t.log('report_export_failed');setExportError(errorText(error));}
    finally{setSaving('');}
  }
  const openPanel=(name:string)=>{setPanel(name);setProblem('');setFocus(0);};
  function dismiss() {
    request.current?.abort();request.current=null;setLoading(false);setPanel('');
    if(!record?.local)setOutput(undefined);
    setProblem('');setFocus(0);setDirect('');
  }
  const failed=(err:unknown)=>{t.log('action_failed');setProblem(errorText(err));};
  async function run(action:()=>void|Promise<void>){
    try {setProblem('');await action();} catch(err){failed(err);}
  }
  function fill(text:string,append=false) {
    const next=append && draft.trim() && draft.trim()!==text ? draft.trim()+'\n\n'+text : text;
    setDraft(next);t.setDraft(next);
    requestAnimationFrame(()=>{input.current?.focus();});
  }
  function startNew(){
    setPinned(undefined);setLocal(false);
    dismiss();setRecord(undefined);setPending('');setSide(false);
    void run(async()=>{await t.reset();setDraft('');});
  }
  useEffect(()=>{
    const media=window.matchMedia('(max-width: 74rem)');
    const update=()=>{setNarrow(media.matches);if(!media.matches)setPanel(current=>current==='detail'?'':current);};
    media.addEventListener('change',update);
    return ()=>media.removeEventListener('change',update);
  },[]);
  useLayoutEffect(()=>{setDraft(p.draft);},[p.draft,p.sessionId]);
  useEffect(()=>{
    const consumePrefill=()=>{
      try{
        const raw=window.sessionStorage.getItem('rwb.fingpt.prefill.v1');
        if(!raw)return;
        window.sessionStorage.removeItem('rwb.fingpt.prefill.v1');
        const payload=JSON.parse(raw);
        const prompt=typeof payload?.prompt==='string'?payload.prompt.trim():'';
        if(!prompt)return;
        setPinned(undefined);setLocal(false);setRecord(undefined);setPending('');
        setDraft(prompt);t.setDraft(prompt);
        requestAnimationFrame(()=>{input.current?.focus();});
      }catch{
        t.log('prefill_load_failed');
      }
    };
    consumePrefill();
    window.addEventListener('rwb:fingpt-prefill',consumePrefill);
    return ()=>window.removeEventListener('rwb:fingpt-prefill',consumePrefill);
  },[p.sessionId]);
  useLayoutEffect(()=>{
    const container=terminal.current?.parentElement;
    const dock=document.querySelector('.rwb-icon-dock');
    if(!container || !dock)return;
    function resize() {
      if(!container || !dock)return;
      const inset=Math.max(0,dock.getBoundingClientRect().right-container.getBoundingClientRect().left);
      container.style.setProperty('--fg-dock-inset',inset+'px');
    }
    resize();
    const observer=new ResizeObserver(resize);
    observer.observe(dock);observer.observe(container);
    return ()=>{observer.disconnect();container.style.removeProperty('--fg-dock-inset');};
  },[]);
  useEffect(()=>{
    const abort=new AbortController();
    setCaseFailure(false);
    void t.skills(abort.signal).then(rows=>{if(!abort.signal.aborted)setSkills(rows);})
      .catch(()=>{if(!abort.signal.aborted)t.log('skills_unavailable');});
    void t.cases(abort.signal).then(items=>{if(!abort.signal.aborted)setCases(items);})
      .catch(()=>{if(!abort.signal.aborted){setCaseFailure(true);t.log('cases_unavailable');}});
    return ()=>abort.abort();
  },[retry,p.accountNamespace]);
  useEffect(()=>{
    if(panel!=='tools' || view!=='desk')return;
    const abort=new AbortController();
    setMethodStatus('loading');
    void t.methods(abort.signal).then(rows=>{
      if(abort.signal.aborted)return;
      setMethods(rows);setMethodStatus('loaded');
    }).catch(()=>{
      if(abort.signal.aborted)return;
      t.log('strategy_directory_unavailable');setMethods([]);setMethodStatus('failed');
    });
    return ()=>abort.abort();
  },[panel,view,methodRetry,p.accountNamespace]);
  const allSkills=[...skills,...methods];
  useEffect(()=>{follow.current=true;setFull(undefined);setDownloadReport(undefined);setRecord(undefined);setPinned(undefined);setHideDesk(false);setWorkspace('refs');setSide(false);dismiss();return ()=>request.current?.abort();},[p.sessionId]);
  useLayoutEffect(()=>{
    const el=feed.current;if(el && follow.current)el.scrollTop=el.scrollHeight;
  },[p.messages,t.steps.length,t.desk?.answer.length,shown]);
  useLayoutEffect(()=>{
    const el=deskScroll.current;
    if(el && notesScroll.current && !focus && running)el.scrollTop=el.scrollHeight;
  },[refs.length,notes.length,running,workspace,focus]);
  useEffect(()=>{
    if(!record || paused || shown>=100)return;
    const tick=window.setTimeout(()=>setShown(v=>Math.min(100,v+2)),140);
    return ()=>window.clearTimeout(tick);
  },[record,shown,paused]);
  useEffect(()=>{
    if(!focus)return;
    const frame=requestAnimationFrame(()=>{
      const node=document.getElementById('fg-source-'+focus);
      node?.scrollIntoView({block:'center'});node?.focus({preventScroll:true});
    });return ()=>cancelAnimationFrame(frame);
  },[focus,panel,workspace,hideDesk,pinned]);
  function source(n:number,turnId?:number){
    setPinned(turnId);
    showSidebar('refs');setFocus(n);
    if(focus===n)document.getElementById('fg-source-'+n)?.scrollIntoView({block:'center'});
  }
  async function fetchFor(name:string,task:(signal:AbortSignal)=>Promise<void>){
    request.current?.abort();
    const abort=new AbortController();request.current=abort;setLoading(true);openPanel(name);
    try {await task(abort.signal);} catch(err){if(!abort.signal.aborted)failed(err);}
    finally{if(request.current===abort)setLoading(false);}
  }
  function play(item:Recording|Study) {
    setRecord(undefined);
    void fetchFor('replay',async signal=>{
      const data='rec' in item?await t.replay(item.rec,signal):await t.replayStudy(item.id,signal);
      if(signal.aborted)return;
      setRecord(data);setPaused(false);setAway(false);setDeskAway(false);notesScroll.current=true;setPanel('');setWorkspace('refs');setHideDesk(false);follow.current=true;
      setShown(window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.motion==='reduced'?100:0);
    });
  }
  function submit(question=draft) {
    if(!enabled || !question.trim())return;
    if(local) {
      void fetchFor('lookup',async signal=>{
        const result=await t.lookup(question,signal);
        if(signal.aborted)return;
        const answer=t.summarize(question,result);
        setOutput(result);setWorkspace('refs');setHideDesk(false);setPanel('');setRecord(answer);setShown(100);
        setPaused(false);follow.current=true;setAway(false);
      });
      return;
    }
    follow.current=true;
    void run(async()=>{
      if(!t.ready)throw new Error('请先配置工作台模型，或选择「本地检索」直接查 DataHub。');
      setPending(question);setHideDesk(false);setWorkspace('refs');
      setPinned(undefined);
      try {await t.send(question);}
      finally{setPending('');}
    });
  }
  function chooseExample(item:typeof examples[number]) {
    p.onResearchDepthChange?.(item.value);fill(item.text,true);
    if(t.ready && !draft.trim() && !local)submit(item.text);
  }
  function chooseTool(id:string,kind:string){
    void run(()=>t.choose(kind,id));
  }
  function menu(kind='tool'){
    setEditing(undefined);setView(kind);setSearch('');openPanel('tools');
    if(!domains.length) void run(async()=>setDomains(await t.directory()));
  }
  function editSkill(skill:DeskSkill){
    setEditing(skill);setProblem('');
    const values=Object.fromEntries(Object.entries(skill.inputSchema.properties||{}).map(([id,f])=>{
      const initial=recipe?.id===skill.id?recipe.arguments[id]:f.default;
      if(Array.isArray(initial))return [id,initial.map(x=>f.unit==='percent'?Number(x)*100:x).join(', ')];
      return [id,id==='query'&&draft?draft:String(initial??'')];
    }));
    setFields(values);
  }
  function useSkill(){
    if(!editing)return;
    const args:Record<string,unknown>={};
    for(const [id,field] of Object.entries(editing.inputSchema.properties||{})){
      const text=fields[id]?.trim()||'';
      if(!text && editing.inputSchema.required?.includes(id)){setProblem('请填写'+(field.description||id));return;}
      if(field.type==='array'){
        const rows=text.split(/[,，\s]+/).filter(Boolean);
        if(field.items?.type==='number'){
          const values=rows.map(x=>Number(x)/(field.unit==='percent'?100:1));
          if(values.some(v=>!Number.isFinite(v))){setProblem('请输入数值序列');return;}
          args[id]=values;
        }else args[id]=rows;
      }else args[id]=field.type==='integer'?Number(text):text;
    }
    try{t.options('alphadesk',{id:editing.id,arguments:args});}
    catch(error){failed(error);return;}
    setLocal(false);p.onResearchDepthChange?.(editing.mode);
    if(!draft.trim())fill(editing.name+' · '+(fields.query || fields.codes || fields.code || fields.focus || '依据当前可用数据研究'));
    dismiss();
  }
  const background=t.history.some(item=>item.running && item.id!==p.sessionId);
  useEffect(()=>{
    if(!background)return;
    let stopped=false;
    let timer:number;
    async function refresh(){
      try{if(!document.hidden)await t.refreshHistory();}
      catch{t.log('history_refresh_failed');}
      finally{if(!stopped)timer=window.setTimeout(refresh,5000);}
    }
    timer=window.setTimeout(refresh,3000);
    return ()=>{stopped=true;window.clearTimeout(timer);};
  },[background,p.sessionId]);
  const history=<div className="fg-tasks">
    <div className="fg-create"><Button variant="primary" onClick={startNew}><ShellIcon name="plus"/>新建研究</Button></div>
    {[true,false].map(running=>{
      const items=t.history.filter(x=>x.running===running);
      return <section key={String(running)}>
        <header><span>{running?'正在研究':'历史研究'}</span><span className="is-num">{items.length}</span></header>
        {!items.length && <p>{running?'暂无运行中的任务':'暂无历史研究'}</p>}
        {items.map(item=><div className="fg-study" key={item.id} data-selected={item.id===p.sessionId}>
          <a href={item.href} data-tooltip={item.title} onClick={()=>{setRecord(undefined);setSide(false);}}>
            <strong>{item.title}</strong>
            <small className="fg-history-meta">
              <span>{examples.find(x=>x.value===item.mode)?.label}</span>
              {item.model && <span className="fg-history-model" data-tooltip={item.model}>{item.model}</span>}
              <time>{timeOf(item.time)}</time>
              <span className="is-num">{item.progress!==undefined?item.progress+'%':studyStatus(item.status)}</span>
            </small>
            {item.running && <progress aria-label={item.title+'进度'} max={100} value={item.progress}/>}
          </a>
          <Button size="sm" variant="ghost" aria-label="管理研究" data-tooltip="管理研究"
            onClick={()=>{setSelected(item);setTitle(item.title);setSide(false);openPanel('manage');}}><ShellIcon name="more"/></Button>
        </div>)}
      </section>;
    })}
    <div className="fg-task-bottom"><a href="#/history?mode=fingpt"><ShellIcon name="history"/>全部记录与回收站</a></div>
  </div>;
  const message=<div role="alert" className="fg-error">{problem}</div>;
  const modeToggle=<div className="fg-mode">
      <SegmentedControl label="问答模式" hideLegend options={controls} value={readMode} disabled={!enabled || Boolean(record)} onChange={v=>{setLocal(false);p.onResearchDepthChange?.(v);}}/>
    </div>;
  const composer=<div className="fg-compose" data-dropzone="" data-paste-support="">
    {home && modeToggle}
    <div className="fg-input">
      {(recipe || picked.length>0 || p.attachments?.length || t.formats || p.researchAsOf) ?
        <div className="fg-row fg-chips">
          {recipe && <Button size="sm" disabled={!!pending || p.busy} onClick={()=>void run(()=>t.options(t.engine))}>{allSkills.find(item=>item.id===recipe.id)?.name || recipe.id}<ShellIcon name="close"/></Button>}
          {picked.map(id=>{const item=functions.find(f=>f.id===id);return item?<Button size="sm" key={id} onClick={()=>chooseTool(item.id,item.kind || 'tool')}>{item.name}<ShellIcon name="close"/></Button>:null;})}
          {p.attachments?.map(a=><Button key={a.id} size="sm" onClick={()=>t.remove(a.id)}>{a.name}<ShellIcon name="close"/></Button>)}
          {t.formats && <Button size="sm" onClick={()=>t.format(null)}>{t.formats.join(' / ').toUpperCase() || '仅对话'}<ShellIcon name="close"/></Button>}
          {p.researchAsOf && <Button size="sm" onClick={()=>p.onResearchAsOfChange?.('')}>{p.researchAsOf}<ShellIcon name="close"/></Button>}
        </div>:null}
      <textarea ref={input} id="fingpt-question" aria-label="输入问题" rows={home?3:2} value={draft}
        placeholder={local?'输入资产名称、股票代码，或试试「什么是 ETF？」':mode.value==='agent'?'告诉我您在研究什么，剩下的交给我':'试试：'+mode.text}
        onChange={event=>{setDraft(event.target.value);t.setDraft(event.target.value);}}
        onKeyDown={event=>{if(event.key==='Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode!==229){
          event.preventDefault();event.stopPropagation();submit();
        }}}/>
      <div className="fg-row fg-bar">
        <Select aria-label="选择模型" value={modelValue} disabled={!enabled} onChange={e=>{
          setLocal(e.target.value==='local');if(e.target.value!=='local')p.onModelChange?.(e.target.value);
        }}>
          {p.modelOptions.map(m=><option key={m.value} value={m.value} disabled={m.disabled}>{m.label}</option>)}
          <option value="local">本地检索</option>
        </Select>
        <input hidden type="file" ref={attach} multiple onChange={e=>{
          const files=Array.from(e.target.files||[]);e.target.value='';if(files.length)void run(()=>t.upload(files));
        }}/>
        <Button variant="ghost" size="sm" disabled={!enabled || local} aria-label="上传资料" data-tooltip="上传资料" onClick={()=>attach.current?.click()}><ShellIcon name="paperclip"/></Button>
        <Button variant="ghost" size="sm" aria-label="工具与技能" data-tooltip="DataHub 工具、技能与研究方法" onClick={()=>menu()}><ShellIcon name="layers"/>工具</Button>
        <Button variant="ghost" size="sm" aria-label="AlphaDesk 技能" data-tooltip="选择 AlphaDesk 技能" onClick={()=>menu('desk')}><ShellIcon name="spark"/>技能</Button>
        <Button variant="ghost" size="sm" aria-label="研究设置"  data-tooltip="研究截止日期和交付格式" onClick={()=>openPanel('settings')}><ShellIcon name="slidersHorizontal"/></Button>
        <small className="fg-keys">{home?'Enter 发送 · Shift+Enter 换行':(t.engine==='alphadesk'?'AlphaDesk':'DSH')}</small>
        {t.canStop ? <Button variant="primary" disabled={p.busy} onClick={()=>void run(t.cancel)}><ShellIcon name="stop"/>停止</Button> :
          <Button variant="primary" disabled={!draft.trim() || !enabled || t.errorReading} onClick={()=>submit()}>{local?'检索':'发送'}<ShellIcon name="send"/></Button>}
      </div>
    </div>
    {!panel && problem && message}
    {p.error && <div className="fg-error">{p.error}</div>}
    {!t.ready && problem && <a href="#/settings/model">打开模型设置</a>}
  </div>;
  const starters=<>
    <div className="fg-examples">
      {examples.map(x=><GlassSurface interactive key={x.value}><Button className="fg-example" disabled={!enabled} onClick={()=>chooseExample(x)}>
        <span><ShellIcon name={x.icon}/>{x.label}<small data-tooltip="原版预计用时，实际取决于模型与工具">{x.time}</small></span>
        <strong>{x.text}</strong><small>{x.sub}</small>
      </Button></GlassSurface>)}
    </div>
    <div className="fg-cases">
      <span>精选回放</span>
      {featured.map(id=>t.history.find(item=>item.id===id && !item.running)).map(item=>item && <Button size="sm" key={item.id} data-tooltip={'个人精选 · '+item.title} disabled={loading} onClick={()=>play(item)}>{item.title.length>15?item.title.slice(0,15)+'…':item.title}<ShellIcon name="play"/></Button>)}
      {cases.map(c=><Button size="sm" data-tooltip={c.prompt} disabled={loading} key={c.rec} onClick={()=>play(c)}>{c.title}<ShellIcon name="play"/></Button>)}
      {caseFailure && <Button size="sm" variant="ghost" onClick={()=>setRetry(v=>v+1)}>原研究库未连接，重试</Button>}
      {!cases.length && !caseFailure && <small>正在读取案例…</small>}
    </div>
  </>;
  const referenceGroups=groupedSources(refs,deskSteps,agent,currentQuestion);
  const desk=<div className="fg-desk-content" key={[p.sessionId,record?.sessionId,record?.question,currentRound?.id].join(':')}>
    <div className="fg-row fg-desk-title">
      <strong>{agent?'Agent 工作空间':'参考文件'}</strong>
      <Button size="sm" variant="ghost" aria-label="关闭工作台" data-tooltip="关闭工作台" onClick={()=>{setHideDesk(true);dismiss();}}><ShellIcon name="close"/></Button>
    </div>
    {(grouped || visibleNotes>0) && <Tabs label="研究工作台" items={[{value:'refs',label:'参考文件'},{value:'notes',label:'工作笔记'}]} value={workspace} onChange={v=>{setFocus(0);setWorkspace(v);notesScroll.current=v==='refs';}}/>}
    <div className="fg-desk-scroll" key={workspace} ref={deskScroll} onScroll={e=>{const el=e.currentTarget;notesScroll.current=el.scrollHeight-el.clientHeight-el.scrollTop<65;setDeskAway(!notesScroll.current);}}>
      {workspace==='refs' || (!grouped && !visibleNotes)?<>
        {refs.length===0 && <p className="fg-empty">{running?'正在收集资料…':'暂无已获取的参考资料'}</p>}
        {referenceGroups.map((group,i)=><div key={i} className="fg-group">
          <div className="fg-query"><ShellIcon name="search"/><span>{group.name}</span>{group.kind && <b>{group.kind}</b>}</div>
          <ol className="fg-sources">{group.items.map(item=>{
            const n=sourceNumber(item,refs.indexOf(item));
            return <SourceCard key={[record?.sessionId||p.sessionId,record?.question,currentRound?.id,item.datasetId,item.id].join('/')} historyId={record?.sessionId} item={item} n={n} focused={focus===n} t={t}/>;
          })}</ol>
        </div>)}
        {fileItems.map(f=><a className="fg-row fg-file" key={f.url} href={sanitizeHref(f.url)} download><ShellIcon name="document"/>{f.name}<ShellIcon name="download"/></a>)}
      </>:<>
        {tasks.map((item,i)=>{
          const id=item.subId || String(i+1);
          const files=deskSteps.filter(s=>s.kind==='file' && s.subId===id && /^新建 /.test(s.title));
          const fileNames=files.map(file=>file.title.slice(3));
          const taskNotes=notes.filter(n=>n.subId===id);
          const noteTitle=fileNames.find(name=>name!=='最终报告.md' && name!=='todo.md' && name.endsWith('.md'));
          return <div key={id} className="fg-group">
            <div className="fg-query" data-tooltip={item.title}>{i+1}. {item.title.slice(0,40)}</div>
            {agent && item.status!=='pending' && deskSteps.some(s=>s.kind==='file' && s.title.endsWith('todo.md')) &&
              <NoteFile name="todo.md" body={taskText} refs={refs} open={n=>source(n,pinned)}/>}
            {taskNotes.map((n,j)=><NoteFile key={j} name={j===0 && noteTitle?noteTitle:n.title} body={n.body} refs={refs} open={n=>source(n,pinned)}/>)}
            {fileNames.includes('最终报告.md') && noteReport && !showWriting &&
              <NoteFile name="最终报告.md" body={noteReport} refs={refs} open={n=>source(n,pinned)}/>}
          </div>;
        })}
        {notes.filter(n=>!tasks.some((item,i)=>n.subId===(item.subId||String(i+1)))).map((n,i)=>
          <NoteFile key={i} name={n.title} body={n.body} refs={refs} open={n=>source(n,pinned)}/>)}
        {!visibleNotes && <p className="fg-empty">{running?'计划与笔记生成后会显示在这里。':'本次研究没有单独的工作笔记。'}</p>}
        {!record && t.quality && <p className="fg-file">{labels[t.quality] || t.quality}</p>}
        {!record && t.issues.map((item,i)=><p key={i}>{item}</p>)}
        {(!record && t.report) && <Markdown text={t.report} sources={refs} open={source}/>}
      </>}
    </div>
    {deskAway && <Button size="sm" variant="ghost" className="fg-bottom" onClick={()=>{notesScroll.current=true;setDeskAway(false);setFocus(0);if(deskScroll.current)deskScroll.current.scrollTop=deskScroll.current.scrollHeight;}}><ShellIcon name="arrowDown"/>回到底部</Button>}
  </div>;
  const exitReplay=(q='')=>{
    setRecord(undefined);setOutput(undefined);dismiss();setShown(0);setPinned(undefined);
    if(!q)return;
    if(p.sessionId && !draft.trim() && !p.attachments?.length){
      void run(async()=>{await t.reset();fill(q);});
    }else fill(q,true);
  };
  const desc=readMode==='agent'?'拆解子任务 → 检索与工作笔记 → 复核 → 最终报告':readMode==='deep'?'拆解子问题 → 逐个检索 → 写作计划 → 研究报告':'单轮检索直出 · 带出处';
  const requestHeader=<header className="fg-row fg-head">{modeToggle}
    <small>{record?.local?'本地检索 · DataHub 原始快照':record?(record.sessionId?'个人研究 · 按记录顺序回放':'精选回放 · 历史录制'):desc}</small>
    {!deskOpen && <Button variant="ghost" onClick={()=>showSidebar('refs')}><ShellIcon name="panel"/>参考文件 · {refs.length}</Button>}
  </header>;
  function answerBody(text:string,question:string,round?:ResearchRound,streaming=false){
    if(!text)return null;
    const report:ResearchExport={markdown:text,question,sources:round?.sources||refs,
      model:record?(record.local?'本地检索':'历史回放'):t.model};
    const body=<Markdown text={text} sources={report.sources} open={n=>source(n,round?.id)}/>;
    if(!(round?.mode?round.mode==='agent':agent))return body;
    const title=reportTitle(report);
    const incomplete=round ? !['completed','running'].includes(round.status) :
      !record && ['blocked','cancelled','failed','interrupted','incomplete'].includes(t.status);
    const blocked=streaming || (record && shown<100) || incomplete;
    return <section className="fg-report">
      <header className="fg-row"><ShellIcon name="document"/><strong>{title}</strong>
        <small>{incomplete?'未完成的草稿':blocked?'撰写中':'最终报告'}</small>
        <Button variant="ghost" size="sm" disabled={!!blocked} onClick={()=>setFull({report,roundId:round?.id})}><ShellIcon name="maximize"/>全屏</Button>
        <Button variant="ghost" size="sm" disabled={!!blocked} onClick={()=>download(new Blob([text],{type:'text/markdown;charset=utf-8'}),exportName(report)+'.md')}><ShellIcon name="download"/>Markdown</Button>
        <Button variant="ghost" size="sm" disabled={!!blocked} onClick={()=>openExport(report)}>导出</Button>
      </header>
      {body}
    </section>;
  }
  const prevSteps = (seq:number,next:number) => t.steps.filter(x=>x.seq!==undefined && x.seq>seq && x.seq<next);
  const realFeed=<>
    {t.messages.map((m,i)=>{
      if(m.intermediate || !m.text)return null;
      if(m.role==='user'){
        const next=t.messages.slice(i+1).find(x=>x.role==='user');
        const thisTurn=latest===m && (!pending || pending===m.text);
        const actionRows=prevSteps(m.seq??-1,next?.seq??Infinity);
        return <React.Fragment key={m.id}><article className="fg-msg fg-user">{m.text}</article>
          <ResearchTrail steps={m.turn?.steps||actionRows} plan={m.turn?.plan||(thisTurn?t.plan:[])} agent={m.turn?m.turn.mode==='agent':agent} stage={m.turn?.stage} percent={m.turn?.pct} backgroundTask={t.running && t.engine==='alphadesk'} running={thisTurn && running} stop={t.canStop?()=>void run(t.cancel):undefined}/>
        </React.Fragment>;
      }
      const question=t.messages.slice(0,i).reverse().find(x=>x.role==='user')?.text || currentQuestion;
      return <article key={m.id} className="fg-msg fg-assistant">
        {answerBody(m.text,question,m.turn,m.streaming)}
        {!m.streaming && i===t.messages.length-1 && <div className="fg-meta"><small>{[p.sessionModel,t.skillName,t.duration>0?(t.duration/1000).toFixed(1)+'s':''].filter(Boolean).join(' · ')}</small></div>}
        {!m.streaming && !running && (m.turn?m.turn.status==='completed':!t.runError && t.status!=='cancelled') && <AnswerActions t={t} onExport={openExport} text={m.text} question={question} sources={m.turn?.sources||refs} sessionId={p.sessionId}
          busy={!enabled} feedback={m.feedback} vote={v=>t.vote(m.id,v)} retry={()=>{if(draft.trim())fill(question,true);else submit(question);}}
          suggest={q=>fill(q,true)} run={run}/>}
        {!m.streaming && !running && !!m.turn?.sources?.length && <Button size="sm" variant="ghost" onClick={()=>{setPinned(m.turn?.id);showSidebar('refs');}}>参考 {m.turn.sources.length} 篇文档 · 生成 {m.turn.notes.length} 篇笔记</Button>}
        {!m.streaming && !running && m.turn?.suggestions.map((q,i)=><Button key={i} variant="ghost" onClick={()=>draft.trim()?fill(q,true):submit(q)}>{q}<ShellIcon name="arrowRight"/></Button>)}
      </article>;
    })}
    {(running && (!latest || (pending && latest.text!==pending))) && <>
      <article className="fg-msg fg-user">{currentQuestion}</article>
      <ResearchTrail steps={latest?[]:t.steps} plan={latest?[]:t.plan} agent={agent} running stage={pending?'正在提交研究':'正在收集资料'}/>
    </>}
    {!latest && !running && !!t.steps.length && <Activity steps={t.steps}/>}
    {t.runError && <div role="alert" className="fg-error">{t.runError}
      {!running && latest?.text && <Button variant="ghost" size="sm" onClick={()=>{setLocal(true);fill(latest.text);}}>改用本地检索</Button>}</div>}
    {t.errorReading && <div className="fg-row"><Button onClick={()=>void run(t.reopen)}>重新读取</Button><Button onClick={startNew}>新建研究</Button></div>}
    {t.status==='cancelled' && <p role="status">已停止研究</p>}
    {p.children}
  </>;
  const recordingFeed=record && replay && <>
    <article className="fg-msg fg-user">{record.question}</article>
    <article className="fg-recording">
      <ResearchTrail steps={replay.steps} plan={replay.plan} agent={agent} running={shown<100 && !paused} stage={replay.stage} percent={replay.pct} stop={()=>setPaused(true)}/>
      {answerBody(replay.body,record.question)}
    </article>
    {shown>=100 && <>
      <AnswerActions t={t} onExport={openExport} question={record.question} origin={record.local?'本地检索':undefined} text={record.answer} sources={record.sources} run={run} busy={!enabled} suggest={exitReplay}/>
      {record.suggestions.map((q,i)=><Button key={i} onClick={()=>exitReplay(q)}>{q}</Button>)}
    </>}
  </>;
  return <div ref={terminal} className="fg-terminal" data-home={home} data-desk={deskOpen}>
    <aside className="fg-history" aria-label="研究任务">{history}</aside>
    <div className="fg-main">
      <div className="fg-mobile"><Button variant="ghost" onClick={()=>setSide(true)}><ShellIcon name="sidebar"/>研究记录</Button><Button variant="ghost" onClick={startNew}><ShellIcon name="plus"/>新建研究</Button></div>
      {p.notices?.filter((n,i,a)=>a.findIndex(x=>x.text===n.text)===i).map((n,i)=><div className="fg-notice" key={i} role="status">{n.text}</div>)}
      {home?<div className="fg-home">
        <header className="fg-welcome">
          <div className="fg-logo" aria-label="FinGPT"><ShellIcon name="spark"/></div>
          <span>MULTI-AGENT RESEARCH DESK</span>
          <h1>今天，想研究什么？</h1>
          <p>实时查看研究进度、DataHub 工具调用与 [S1] 原始出处，成稿可保存或导出</p>
        </header>
        {composer}{starters}
      </div>:<>
        {requestHeader}
        <div className="fg-feed" ref={feed} onWheel={e=>{if(e.deltaY<0)follow.current=false;}}
          onTouchMove={()=>{follow.current=false;}} onScroll={e=>{const n=e.currentTarget;follow.current=n.scrollHeight-n.scrollTop-n.clientHeight<80;setAway(!follow.current);}}>
          {record ? recordingFeed:realFeed}
        </div>
        {away && <Button className="fg-bottom" size="sm" variant="ghost" onClick={()=>{follow.current=true;setAway(false);if(feed.current)feed.current.scrollTop=feed.current.scrollHeight;}}><ShellIcon name="arrowDown"/>回到底部</Button>}
        {record?.local?<div className="fg-row fg-controls">
          <Button variant="ghost" onClick={()=>openPanel('lookup')}>查看原始数据</Button>
          <Button variant="ghost" onClick={()=>exitReplay()}>返回提问</Button>
          <Button variant="primary" onClick={()=>{setLocal(false);exitReplay();}}>用模型研究</Button>
        </div>:record?<div className="fg-row fg-controls">
          <Button variant="ghost" onClick={()=>{if(shown>=100){setShown(0);follow.current=true;setFocus(0);}setPaused(shown>=100?false:!paused);}}>
            <ShellIcon name={paused||shown>=100?'play':'pause'}/>{shown>=100?'重播':paused?'继续':'暂停'}
          </Button>
          <progress aria-label="回放进度" max={100} value={shown}/>
          {shown<100?<Button variant="ghost" onClick={()=>setShown(100)}>查看完整回答</Button>:<Button variant="primary" onClick={()=>exitReplay(record.question)}>用这个问题新做研究</Button>}
          <Button variant="ghost" onClick={()=>exitReplay()}>退出回放</Button>
        </div>:composer}
      </>}
    </div>
    {deskOpen && <aside className="fg-desk" aria-label="研究工作台">{desk}</aside>}
    <GlassModal open={Boolean(full)} size="lg" className="fg-report-reader" title={full?reportTitle(full.report):'最终报告'} onClose={()=>setFull(undefined)}>
      {full && <>
        <div className="fg-row fg-reader-actions"><Button size="sm" variant="ghost" onClick={()=>openExport(full.report)}>
          <ShellIcon name="download"/>导出
        </Button></div>
        <Markdown text={full.report.markdown} sources={full.report.sources} open={n=>{setFull(undefined);source(n,full.roundId);}}/>
      </>}
    </GlassModal>
    <GlassModal open={!!downloadReport} size="sm" title="导出报告" onClose={()=>{if(!saving)setDownloadReport(undefined);}}>
      {downloadReport && <div className="fg-dialog fg-export-options">
        <strong>{reportTitle(downloadReport)}</strong>
        {Object.entries({docx:'Word 文档',pdf:'打印 / PDF',png:'长图 PNG',md:'Markdown'}).map(([format,name])=>
          <Button key={format} variant="ghost" disabled={!!saving} pending={saving===format} onClick={()=>void saveReport(format)}>
            <ShellIcon name={saving===format?'spinner':'download'}/>{saving===format?'导出中…':name}
          </Button>)}
        {exportError && <p className="fg-error" role="alert">{exportError}</p>}
      </div>}
    </GlassModal>
    <GlassModal open={side} title="研究任务" drawer onClose={()=>setSide(false)}>{side && history}</GlassModal>
    <GlassModal open={Boolean(panel)} size="lg" drawer={panel==='detail'} onClose={dismiss}
      title={({manage:'管理研究',trash:'删除研究',tools:'工具与技能',settings:'研究设置',detail:'研究详情',lookup:'DataHub 检索',replay:'精选回放 · 历史录制'} as Record<string,string>)[panel] || 'FinGPT'}>
      <div className="fg-dialog">
        {problem && message}
        {loading && <p role="status">正在读取 DataHub…</p>}
        {selected && panel==='manage' && <>
          <input className="rwb-input" aria-label="研究标题" value={title} onChange={e=>setTitle(e.target.value)} maxLength={80}/>
          <div className="fg-row">
            <Button variant="primary" disabled={!title.trim()} onClick={()=>void run(async()=>{await t.rename(selected.id,title.trim());dismiss();})}>重命名</Button>
            <Button disabled={selected.running || t.running} onClick={()=>play(selected)}><ShellIcon name="play"/>回放</Button>
            <Button disabled={selected.running} onClick={()=>void run(async()=>{if(!featured.includes(selected.id))await t.replayStudy(selected.id,new AbortController().signal);toggleFeatured(selected);})} data-tooltip="仅保存在当前浏览器和账号中">{featured.includes(selected.id)?'取消精选':'加入个人精选'}</Button>
            <Button disabled={selected.running} variant="danger" onClick={()=>openPanel('trash')}>删除</Button>
          </div>
        </>}
        {selected && panel==='trash' && <>
          <p>将「{selected.title}」移到回收站？</p>
          <div className="fg-row"><Button onClick={dismiss}>取消</Button><Button variant="danger" onClick={()=>void run(async()=>{await t.trash(selected.id);dismiss();})}>删除</Button></div>
        </>}
        {panel==='settings' && <>
          <SegmentedControl label="执行方式" options={[{value:'alphadesk',label:'AlphaDesk'},{value:'dsh',label:'DSH'}]} value={t.engine} disabled={Boolean(p.sessionId) || !enabled} onChange={value=>void run(()=>t.options(value))}/>
          <small>新会话默认使用制定计划、取证和成稿的 AlphaDesk 流程。原生脚本、数据库、指定文件交付和方法使用 DSH。执行方式随会话保留。</small>
          <label>研究截止日期 <input type="date" className="rwb-input" value={p.researchAsOf} onChange={e=>p.onResearchAsOfChange?.(e.target.value)}/></label>
          <h3>交付格式</h3><div className="fg-row">
            <Button pressed={t.formats===null} onClick={()=>t.format(null)}>自动</Button>
            <Button pressed={t.formats?.length===0} onClick={()=>t.format([])}>仅对话</Button>
            {formats.map(f=><Button key={f} disabled={Boolean(t.formats && t.formats.length>=5 && !t.formats.includes(f))} pressed={t.formats?.includes(f)} onClick={()=>t.format(t.formats?.includes(f)?t.formats.filter(x=>x!==f):[...(t.formats||[]),f])}>{f.toUpperCase()}</Button>)}
          </div><p>数据来自 DataHub 与本会话上传的资料。模型和工具沿用工作台授权。</p>
          <div className="fg-row"><a href="#/settings/model">模型设置</a><a href="#/settings/data">数据源设置</a><a href="#/skills">能力中心</a></div>
        </>}
        {panel==='tools' && <>
          <SegmentedControl label="能力类型" hideLegend value={view} onChange={v=>{setView(v);setSearch('');setDirect('');setEditing(undefined);setProblem('');}}
            options={[{value:'desk',label:'AlphaDesk · '+allSkills.length},{value:'tool',label:'工具 · '+t.tools.length},{value:'skill',label:'技能'},{value:'method',label:'方法'},{value:'apps',label:'工作台'}]}/>
          {view==='desk'?<>
            {editing?<div className="fg-direct">
              <strong>{editing.name}</strong><p>{editing.desc}</p>
              {editing.execution==='method-reference' && <small>从 DataHub 读取方法原文和标的行情，按实际证据核对。不会运行原生策略或交易。</small>}
              {Object.entries(editing.inputSchema.properties||{}).map(([id,f])=><label className="fg-param" key={id}>
                {f.description||({focus:'研究方向',query:'研究问题',periods:'年化期数',country:'国家地区'} as Record<string,string>)[id]||id}
                {f.enum?<Select value={fields[id]||''} onChange={e=>setFields({...fields,[id]:e.target.value})}>{f.enum.filter(v=>!(id==='period' && v==='5y')).map(v=><option key={v} value={v}>{v}</option>)}</Select>:
                <input className="rwb-input" maxLength={f.maxLength} value={fields[id]||''} onChange={e=>setFields({...fields,[id]:e.target.value})}/>}
              </label>)}
              <small>原版步骤 · {editing.steps.map(a=>a.tool).join(' → ')}</small>
              <div className="fg-row"><Button onClick={()=>setEditing(undefined)}>返回</Button><Button variant="primary" onClick={useSkill}>选用</Button></div>
            </div>:<>
              <input className="rwb-input" aria-label="搜索 AlphaDesk 技能" type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder="搜索技能、研究主题或分类"/>
              {p.sessionId && t.engine==='dsh' && <p>当前为 DSH 会话，请在新研究中选择 AlphaDesk 技能。</p>}
              {!skills.length && <p>原技能目录未连接，请检查 DataHub 中的本机研究库。</p>}
              <div className="fg-row">
                <small>{skills.length} 个固定技能 · {methodStatus==='loading'?'读取策略方法中…':methodStatus==='failed'?'本机策略库未连接':methods.length+' 个策略方法'}</small>
                {methodStatus==='failed' && <Button size="sm" variant="ghost" onClick={()=>setMethodRetry(v=>v+1)}>重试</Button>}
              </div>
              <div className="fg-options">{allSkills.filter(s=>(s.name+s.id+s.category+s.desc).toLowerCase().includes(search.trim().toLowerCase())).map(s=><section key={s.id}>
                <div className="fg-row"><strong>{s.name}</strong><small>{s.category} · {examples.find(x=>x.value===s.mode)?.label}</small><Button size="sm" disabled={!!p.sessionId && t.engine!=='alphadesk'} onClick={()=>editSkill(s)}>配置</Button></div>
                <small>{s.desc}{s.execution==='method-reference'?' · 方法参考，使用项目行情核对，不运行外部代码':''}{!s.available?' · 原 iFinD 步骤仅有部分替代':''}</small>
              </section>)}</div>
            </>}
          </>:view==='apps'?<div className="fg-links">{[['资产研究','assets'],['资讯发现','intel/discovery'],['研究框架','frameworks'],['策略','simulation/macro'],['报告','reports'],['跟踪任务','research-bots'],['能力中心','skills'],['知识库','settings/knowledge']].map(([name,href])=><a key={href} href={'#/'+href}>{name}<ShellIcon name="arrowRight"/></a>)}</div>:<>
            <input className="rwb-input" type="search" placeholder="搜索名称、用途或工具 ID" aria-label="搜索工具与技能" value={search} onChange={e=>setSearch(e.target.value)}/>
            <small>{view==='tool'?'DSH 按需调用，也可以指定最多 3 个优先工具。数据工具可直接检索。':view==='method'?'每次可选择 3 种研究方法。':'选择一项技能接入当前研究。'}</small>
            <div className="fg-options">
              {(view==='tool'?t.tools:t.capabilities.filter(c=>view==='method'?c.kind==='method':c.kind!=='method')).filter(item=>(item.id+item.name+item.description).toLowerCase().includes(search.toLowerCase().trim())).map(item=>{
                const schema=domains.flatMap(d=>d.tools).find(tool=>tool.name===item.id)?.input_schema;
                return <section key={item.id}>
                  <div className="fg-row"><strong>{item.name}</strong><small>{labels[item.availability] || ''}</small>
                    {schema && <Button size="sm" variant="ghost" onClick={()=>{setDirect(direct===item.id?'':item.id);setArgs('{}');}}>直接查</Button>}
                    <Button size="sm" pressed={picked.includes(item.id)} onClick={()=>chooseTool(item.id,item.kind||view)}>{picked.includes(item.id)?'移除':'选用'}</Button>
                  </div>
                  <small>{item.id} · {item.description}</small>
                  {direct===item.id && schema && <div className="fg-direct">
                    <small>参数 {Object.keys(schema.properties).filter(k=>k!=='request_id').join('、')}</small>
                    <textarea aria-label="业务参数 JSON" className="rwb-input" rows={3} value={args} onChange={e=>setArgs(e.target.value)}/>
                    <Button onClick={()=>void run(async()=>{
                      const values=JSON.parse(args);if(!values||Array.isArray(values)||typeof values!=='object')throw new Error('请输入 JSON 对象。');
                      await fetchFor('lookup',async signal=>{const r=await t.query(item.id,values,signal);if(!signal.aborted)setOutput(r);});
                    })}>从 DataHub 获取</Button>
                  </div>}
                </section>;
              })}
            </div>
            <div className="fg-row"><Button variant="primary" onClick={dismiss}>完成</Button><small>已选 {picked.length} 项</small></div>
          </>}
        </>}
        {panel==='detail' && !deskOpen && desk}
        {panel==='lookup' && output && <>
          <strong>{output.tool_name} · {output.provider || output.source}</strong><small>{output.as_of || output.retrieved_at}</small>
          {output.rows.map((r,i)=><pre key={i}>{JSON.stringify(r,null,2)}</pre>)}
          {output.limitations?.map((v,i)=><small key={i}>{v}</small>)}
          {output.export_url && <a href={sanitizeHref(output.export_url)} download>下载 CSV</a>}
        </>}

      </div>
    </GlassModal>
  </div>;
}

function download(blob:Blob,filename:string) {
  const href=URL.createObjectURL(blob);
  const a=document.createElement('a');a.href=href;a.download=filename;a.click();
  window.setTimeout(()=>URL.revokeObjectURL(href),1000);
}

function reportWithSources({question,markdown,sources}:ResearchExport){
  const citations=sources.map((s,i)=>'[S'+sourceNumber(s,i)+'] '+[s.title,s.provider,s.asof,(s as Source).url].filter(Boolean).join(' · '));
  return [question,markdown,...citations].join('\n\n');
}

function AnswerActions({t,question,text,sources,sessionId,feedback,vote,retry,suggest,run,busy,origin,onExport}:{
  onExport:(report:ResearchExport)=>void;
  t:TerminalModel;question:string;text:string;sources:Source[];sessionId?:string;feedback?:string;origin?:string;
  vote?:(v:string)=>void;retry?:()=>void;suggest:(q:string)=>void;
  run:(f:()=>Promise<void>|void)=>Promise<void>;busy:boolean;
}) {
  const report={question,markdown:text,sources,model:sessionId?t.model:origin||'历史回放'};
  const body=reportWithSources(report);
  const action=(icon:string,name:string,fn:()=>void|Promise<void>,pressed?:boolean)=>
    <Button size="sm" variant="ghost" aria-label={name} data-tooltip={name} pressed={pressed} onClick={()=>void run(fn)}><ShellIcon name={icon}/></Button>;
  return <div className="fg-row fg-actions">
    {action('copy','复制回答',async()=>{await navigator.clipboard.writeText(text);notifyToast('已复制回答');})}
    {action('share','分享含出处的回答',async()=>{
      if(navigator.share)await navigator.share({title:question,text:body});
      else {await navigator.clipboard.writeText(body);notifyToast('已复制回答与来源');}
    })}
    {action('download','导出',()=>onExport(report))}
    {sessionId && !busy && action('save','保存到会话文件',async()=>{await t.save(body);notifyToast('已保存到会话文件');})}
    {vote && action('thumbUp','有帮助',()=>vote('up'),feedback==='up')}
    {vote && action('thumbDown','没有帮助',()=>vote('down'),feedback==='down')}
    {retry && !busy && action('refresh','重新回答',retry)}
    {action('bell','创建跟踪草稿',()=>t.track(question))}
    <Button size="sm" variant="ghost" onClick={()=>suggest('请结合最新数据，复核「'+question+'」的关键假设和反例。')}>继续研究</Button>
    <Button size="sm" variant="ghost" onClick={()=>suggest('请将关于「'+question+'」的回答译为英文，保留数据和引用。')}>翻译</Button>
  </div>;
}
