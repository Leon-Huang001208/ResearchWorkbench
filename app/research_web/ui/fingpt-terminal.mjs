/** FinGPT uses the same authenticated API as the rest of the workbench. */
import { executeDataTool } from './datahub-client.mjs';
import { isRunning, sessionHash, terminalEngineFor } from './core.mjs';
import { deskHealthReady } from './qa-mount.mjs';
import {
  BUILTIN_TO_EXTERNAL_TOOLTIP,
  EXTERNAL_TO_BUILTIN_TOOLTIP,
  applyHarnessEvent,
  cleanHarnessDisplayName,
  createFingptM2Client,
  createFingptM3Client,
  harnessesAuthorized,
  normalizeCollaborationPayload,
  projectHarnessSession,
  resolveSessionFamily,
} from './fingpt-harness-client.mjs';

const list = value => Array.isArray(value) ? value : [];
const label = value => typeof value === 'string' ? value : '';
const localDataset = (dataset, args = {}) => ({
  source: 'ext_alphadesk', dataset, arguments_json: args,
});

export async function readTerminalData(api, name, args, signal) {
  const result = await executeDataTool(api, name, args, {
    scope: 'intel', signal, userAction: true, refresh: args.dataset === 'recorded_case',
  });
  if (!result?.data_success || !Array.isArray(result.rows) || !result.rows.length) {
    throw new Error(result?.status === 'empty' ? '已检索，未找到匹配记录。' :
      'DataHub 暂无可用数据，请在数据源设置中检查连接或授权。');
  }
  return result;
}

export function localQuery(question) {
  const q = question.trim();
  const term = q.match(/^(?:什么是|术语[：: ]*|解释一下|解释)\s*(.+?)[？?。]*$/u)
    || q.match(/^(.+?)(?:是什么意思|是什么|的定义)[？?。]*$/u);
  if (term) return ['query_external_dataset', localDataset('search_glossary', {query: term[1], limit: 8})];
  const code = q.match(/(?:^|\D)(\d{6}(?:\.(?:SH|SZ|BJ))?)(?:$|[^0-9])/i)?.[1];
  const cn = code && (code.includes('.') ? code.toUpperCase() : code + (/^[569]/.test(code)?'.SH':/^[48]/.test(code)?'.BJ':'.SZ'));
  if(/指数.*估值|指数.*分位/.test(q) && code)return ['query_external_dataset',localDataset('get_index_valuation',{code:code.slice(0,6)})];
  if(cn && /财报|利润|营收|毛利率|财务|基本面/.test(q))return ['get_stock_financials',{asset:cn,dataset:'financial_highlights'}];
  if(cn && /估值|市盈率|市净率|PE|PB|贵吗/i.test(q))return ['get_stock_quote',{assets:[cn],fields:['price','pe_ttm','pb','change_pct']}];
  if(cn && /技术面|走势|K线|均线|行情回顾/.test(q)){
    const day=d=>new Date(d+8*3600000).toISOString().slice(0,10);
    const today=Date.now();
    return ['get_stock_kline',{asset:cn,start_date:day(today-90*86400000),end_date:day(today-86400000)}];
  }
  if(cn && /股价|行情|报价|现价/.test(q))return ['get_stock_quote',{assets:[cn]}];
  const keyword = q.replace(/最新|最近|查一下|公告|新闻|快讯|研报|资讯|[？?。，]/g, '').trim();
  if (/知识库|研究洞察/.test(q))return ['query_external_dataset',localDataset('info_search_finance_db',{query:keyword.replace(/知识库|研究洞察/g,'').trim()||q,limit:8})];
  if (/研报|行业前景|产业前景|应用的?前景/.test(q)) return ['search_research_reports', {query: keyword, limit: 8}];
  if (/公告/.test(q)) return ['search_announcements', {query: keyword, limit: 8}];
  if (/新闻|快讯|资讯/.test(q)) return ['get_financial_news', {query: keyword, limit: 8}];
  if (/黄金.*(信号|评分)/.test(q)) return ['query_external_dataset', localDataset('get_gold_signal_score')];
  if (/策略.*回测/.test(q)) return ['query_external_dataset', localDataset('list_strategy_backtests')];
  return ['search_assets', {query: code || q.replace(/估值|现在|贵吗|行情|股价|市盈率|市净率|报价|现价|[？?。]/g,'').trim(), limit: 8}];
}

// Display only the fields returned by DataHub, without a model or example values.
export function localRecording(question,result) {
  const rows=list(result.rows);
  if(!rows.length || result.data_success!==true)throw new Error('未取得可用快照。');
  const tool=result.tool_name || localQuery(question)[0];
  const labels={get_stock_quote:'行情与估值',get_stock_financials:'财务指标',get_stock_kline:'历史行情',
    search_announcements:'公司公告',search_assets:'证券目录',get_financial_news:'财经资讯',
    search_research_reports:'研报',query_external_dataset:'研究资料'};
  const name=labels[tool]||tool;
  const refs=list(rows[0]?.sources);
  const date=result.as_of||result.retrieved_at||'';
  const source={id:'S1',title:refs[0]?.title||name,provider:refs[0]?.provider||result.provider||result.source,
    channel:result.source==='ext_alphadesk'?'AlphaDesk 补充':'DataHub',asof:refs[0]?.asof||date,
    url:refs[0]?.url,count:rows.length};
  const clean=v=>String(v??'').replace(/[\r\n|\x60*#<>\[\]\\]/g,' ').trim().slice(0,240);
  const content=rows.flatMap(r=>Array.isArray(r.data)?r.data:[r.data??r]).slice(0,8);
  const fields={asset_id:'证券代码',asset:'证券',name:'名称',price:'价格',change_pct:'涨跌幅',pe_ttm:'PE TTM',pb:'PB',
    date:'日期',trade_date:'交易日',close:'收盘',title:'标题',published_at:'发布时间',summary:'摘要',term:'术语',definition:'释义'};
  const lines=[];
  for(const row of content){
    if(!row || typeof row!=='object'){lines.push(clean(row));continue;}
    const entries=Object.entries(row).filter(([k,v])=>typeof v!=='object' && v!=='' && !/url|^id$|token|key|secret|phone|email|payload/i.test(k));
    const priority=entries.filter(([k])=>Object.hasOwn(fields,k));
    const pairs=[...priority,...entries.filter(([k])=>!Object.hasOwn(fields,k))].slice(0,7);
    if(pairs.length)lines.push(pairs.map(([k,v])=>clean(fields[k]||k)+' '+clean(v)).join(' · '));
  }
  const answer=['## '+name,'本地检索取得 '+rows.length+' 条记录，以下为原始快照摘录 [S1]。',...lines.filter(Boolean).map(v=>'- '+v),
    ...list(result.limitations).slice(0,3).map(v=>'口径说明 · '+clean(v))].join('\n\n');
  const step={title:name,name:tool,hint:question,kind:'tool',status:'completed',sourceIds:['S1']};
  return {mode:'quick',local:true,question,answer,steps:[step],questions:[],suggestions:[],notes:[],sources:[source]};
}

export function projectSources(detail) {
  const sources = new Map();
  const datasets = list(detail.datasets);
  const datasetById = new Map(datasets.map(d=>[d.dataset_id || d.id,d]));
  const add = (s, d) => {
    const id = s.id || (d && 'dataset:' + (d.dataset_id || d.id));
    if (!id || sources.has(id) || (d && ['failed','empty'].includes(d.status))) return;
    const source = label(d?.source || s.provider || s.source);
    sources.set(id,{
      id, datasetId:d?.dataset_id || d?.id, title:label(s.title || s.name || d?.name || d?.capability || source || id),
      url:label(s.url), excerpt:label(s.excerpt), provider:label(d?.provider) || source,
      channel:source === 'ext_alphadesk' ? 'AlphaDesk 补充' : d ? 'DataHub' : id.startsWith('file:') ? '会话文件' : '参考资料',
      asof:label(s.as_of || d?.as_of || d?.retrieved_at), count:d?.row_count, cached:d?.cache_hit,
    });
  };
  for (const s of [...list(detail.research_sources), ...list(detail.research_report?.sources)]) {
    add(s,datasetById.get(s.dataset_id || String(s.id).replace(/^dataset:/,'')));
  }
  for (const d of datasets) {
    if (![...sources.values()].some(s=>s.datasetId===(d.dataset_id || d.id))) add({},d);
  }
  return [...sources.values()];
}

function parseObject(value) {
  if (value && typeof value === 'object') return value;
  try {return JSON.parse(value) || {};} catch {return {};}
}

export function actionTrail(detail,tools,sources) {
  const actions = list(detail.activities).filter(a=>a.type==='tool').map(a=>{
    const tool = a.tool || a.title || '工具';
    const args = parseObject(a.arguments);
    const result = parseObject(a.result || a.detail);
    const source = sources.find(s=>s.datasetId && s.datasetId===result.dataset_id);
    const dataset = list(detail.datasets).find(x=>x.dataset_id && x.dataset_id===result.dataset_id);
    const error = String(a.detail||'')+' '+JSON.stringify(a.error || '')+' '+list(dataset?.limitations).join(' ');
    const reason = a.status!=='failed' ? '' : /deadline|timeout/i.test(error)?'超时':/redirect_denied/.test(error)?'重定向被拒绝':
      /not_equivalent|unsupported|invalid|argument|HTTP 400/.test(error)?'参数或口径不匹配':
      /unavailable|HTTP 503/.test(error)?'来源暂不可用':/forbidden|unauthorized|denied/i.test(error)?'未获授权':'未取到数据';
    const readable = tools.find(t=>t.id===tool)?.name?.split(' · ')[0] ||
      ({skill:'加载研究技能',subagent:'委派研究任务',research_check_quality:'复核证据',ask_user_question:'等待确认',
        todo_write:'更新研究计划',research_read_knowledge:'阅读知识库',research_search_knowledge:'检索知识库',
        rwb_record_method_use:'记录研究方法',research_document_operation:'处理文档'})[tool] || tool;
    const ext = parseObject(args.arguments_json);
    const query = args.query || args.asset || args.assets || args.name || args.keyword || args.code ||
      args.index || args.codes || args.series || args.metric || args.feed || ext.query || ext.code || args.dataset || readable;
    return {seq:a.seq, name:tool, title:readable, reason, status:a.status, kind:tool==='research_check_quality'?'review':tool==='todo_write'?'plan':'tool',
      args:typeof a.arguments === 'object' ? JSON.stringify(a.arguments,null,2) : label(a.arguments),
      detail:label(a.detail || a.error || a.summary).slice(0,3500), hint:[a.agent_id?'子任务':'',String(query).slice(0,90)].filter(Boolean).join(' · '),
      sourceIds:source?[source.id]:[],ms:a.duration_ms};
  });
  for(const m of list(detail.messages)) {
    const next = list(detail.messages).find(n=>n.seq>m.seq && n.role==='user')?.seq ?? Infinity;
    if (m.role==='assistant' && m.text && actions.some(a=>a.seq>m.seq && a.seq<next)) {
      actions.push({seq:m.seq,title:'阶段进展',kind:'summary',status:'completed',detail:m.text});
    }
  }
  const sorted = actions.sort((a,b)=>a.seq-b.seq);
  let active = '';
  for (const event of sorted) {
    if (event.kind==='plan') {
      const args=parseObject(event.args);
      const items=list(args.todos || args.items);
      const i=items.findIndex(row=>row.status==='in_progress');
      active=i<0?'':String(i+1);
    } else if(active) event.subId=active;
  }
  return sorted;
}

// Fold each AlphaDesk turn independently. S1 belongs to that turn, not the
// current ordering of the session's dataset list.
export function projectDesk(detail,tools,feedback) {
  const messages=[], steps=[], turns=[];
  let turn;
  const byDataset=new Map(list(detail.datasets).map(d=>[d.dataset_id,d]));
  function addSources(rows){
    for(const row of list(rows)){
      if(!/^S[1-9]\d*$/.test(row.id)||turn.sources.some(s=>s.id===row.id))continue;
      const did=row.evidence_id?.startsWith('dataset:')?row.evidence_id.slice(8):undefined;
      const ds=byDataset.get(did);
      turn.sources.push({...row,datasetId:ds?.dataset_id, provider:row.provider || ds?.provider,
        asof:row.asof || ds?.as_of || ds?.retrieved_at, count:ds?.row_count, cached:ds?.cache_hit,
        channel:ds?.source==='ext_alphadesk'?'AlphaDesk 补充':ds?'DataHub':'参考资料'});
    }
  }
  for(const e of list(detail.qa_events)) {
    const a=e.data || {},value=a.content,subId=String(a.sub_id || '');
    if(e.event==='question'){
      turn={id:e.seq,mode:a.mode,plan:[],notes:[],sources:[],steps:[],answer:'',suggestions:[],stage:'准备研究',skill:'',status:'running'};
      turns.push(turn);
      messages.push({id:'user-'+e.seq,seq:e.seq,role:'user',text:label(value),turn});
      continue;
    }
    if(!turn)continue;
    const put=(item)=>{const step={seq:e.seq,subId,status:'completed',...item};steps.push(step);turn.steps.push(step);};
    if(e.event==='_qa')turn.answer+=label(value);
    if(e.event==='error')turn.error=label(a.message);
    if(e.event==='step_start'){
      turn.stage=label(value);
      const entry=turn.plan.find(x=>x.subId===subId);
      if(entry && a.id==='sub_question_start')entry.status='in_progress';
    }
    if(e.event==='tool_call'){
      const name=a.tool_name;
      const readable=tools.find(t=>t.id===name)?.name?.split(' · ')[0] || name;
      put({kind:'tool',callId:a.tool_call_id,name,title:readable,group:a.group,args:JSON.stringify(a.args||{}),status:'running'});
    }
    if(e.event==='tool_call_result'){
      addSources(a.sources);
      const entry=turn.steps.find(x=>x.callId===a.tool_call_id);
      if(entry)Object.assign(entry,{endSeq:e.seq,status:a.ok?'completed':'failed',ms:a.ms,detail:a.summary,
        sourceIds:list(a.source_ids),reason:a.ok?'':({desk_asset_ambiguous:'名称无法匹配',data_row_too_large:'单条数据过大',data_empty:'无匹配记录',
          timeout:'超时',deadline:'超时',provider_timeout:'超时',data_query_deadline:'超时',
          provider_busy:'数据源繁忙',vendor_busy:'数据源繁忙',datahub_busy:'数据源繁忙',vendor_unreachable:'数据源连接失败',
          data_source_unavailable:'来源不可用',data_capability_unavailable:'暂不可用',data_pit_unavailable:'无该时点数据',
          qa_tool_budget_exhausted:'本轮调用已达上限',qa_tool_rejected:'请求被拒'})[a.code] || '缺少可用结果'});
    }
    if(e.event==='answer_source')addSources(value);
    if(e.event==='update')switch(a.id){
      case '_qa_retract':turn.answer='';break;
      case 'phase_gap':put({kind:'review',status:'failed',title:label(value)});break;
      case 'skill':turn.skill=value.name;put({kind:'file',title:'研究技能 · '+value.name});break;
      case 'calculation':put({kind:'file',title:'计算组合绩效',detail:JSON.stringify(value,null,2)});break;
      case 'intro':put({kind:'summary',title:'研究计划',detail:label(value)});break;
      case 'plans':
      case 'sub_question_list':turn.plan=list(value).map(item=>({subId:String(item.id),title:item.question,status:'pending'}));break;
      case 'sub_question_start':{const item=turn.plan.find(x=>x.subId===subId);if(item)item.status='in_progress';break;}
      case 'sub_question_done':{
        const item=turn.plan.find(x=>x.subId===subId);
        if(item)item.status='completed';
        if(!turn.notes.some(n=>n.subId===subId)){
          turn.notes.push({seq:e.seq,subId,title:item?.title || '研究笔记',body:label(value)});
          put({kind:'note',title:item?.title || '研究笔记',detail:label(value)});
        }break;
      }
      case 'work_note':turn.notes.push({seq:e.seq,subId,title:value.title,body:value.body});put({kind:'note',title:value.title,detail:value.body});break;
      case 'file_op':{
        const name=label(value?.name);
        const title=/^todo-\d+\.md$/.test(name)?'todo.md':
          /^研究笔记-\d+\.md$/.test(name)?(turn.plan.find(x=>x.subId===subId)?.title.split(/[：:，,（(。]/)[0]?.slice(0,18) || '研究笔记')+'.md':name;
        put({kind:'file',title:(value?.op==='create'?'新建 ':'更新 ')+title,detail:name});
        break;
      }
      case 'report_writing_plan':put({kind:'review',title:'写作计划',detail:list(value.sections).map(s=>s.title).join(' / ')});break;
      case 'reflection':put({kind:'review',title:value?.sufficient?'复核通过':'复核发现待补充项',detail:list(value?.gaps).join('\n')});break;
      case 'progress':turn.pct=value?.pct;turn.stage=label(value?.text);break;
      case 'summary':put({kind:'summary',title:'研究小结',detail:label(value)});break;
      case 'suggestions':turn.suggestions=list(value);break;
      case '_final':turn.duration=value?.elapsed_ms;break;
    }
    if(e.event==='task_end')turn.status=a.status;
  }
  for(let i=turns.length-1;i>=0;i--){
    const current=turns[i];
    if(current.status==='running' && (i<turns.length-1 || (detail.status && !isRunning(detail.status) && !detail.can_cancel))){
      current.status='interrupted';
    }
    if(current.status!=='running'){
      for(const step of current.steps)if(step.status==='running')Object.assign(step,{status:'failed',reason:'未确认完成'});
      for(const item of current.plan)if(item.status==='in_progress')item.status='interrupted';
    }
    current.sources.sort((a,b)=>Number(a.id.slice(1))-Number(b.id.slice(1)));
    if(current.answer){
      const id='desk-answer-'+(detail.id || 'local')+'-'+current.id;
      messages.splice(i+1,0,{id,seq:current.id+.5,role:'assistant',text:current.answer,turn:current,
        feedback:feedback?.get(id),streaming:current.status==='running'});
    }
  }
  return {turns,messages,steps,current:turn};
}

// Replay a completed turn in recorded sequence. The compact ledger stores
// ordering, not a wall clock. Reuse the final answer after any retractions.
export function recordedStudy(detail, tools=[]) {
  const unavailable = () => {throw new Error('当前研究没有可回放的完整回答。');};
  if (!detail?.fingpt_terminal || detail.deleted_at || isRunning(detail.status) || detail.can_cancel) unavailable();
  const desk = detail.execution_engine === 'alphadesk';
  const projection = desk ? projectDesk(detail,tools) : null;
  const round = projection?.turns.findLast(t=>t.status==='completed' && t.answer.trim());
  if (desk && !round) unavailable();
  const messages = projection?.messages || list(detail.messages);
  const user = messages.findLast(m=>m.role==='user' && (!desk || m.turn===round));
  if (!user) unavailable();
  const answer = round?.answer ?? messages.findLast(m=>m.role==='assistant' && m.seq>user.seq && !m.streaming)?.text;
  if (!answer?.trim() || (!desk && ['cancelled','blocked','failed','interrupted'].includes(detail.status))) unavailable();
  const sources = round?.sources ?? projectSources(detail);
  const steps = round?.steps ?? actionTrail(detail,tools,sources).filter(s=>s.seq>user.seq);
  const plan = round?.plan ?? list(detail.research_plan?.items).map(item=>({title:item.content}));
  const timeline = [];
  for (const step of steps) {
    if (step.callId && step.endSeq) {
      timeline.push({...step,status:'running',detail:'',reason:'',sourceIds:[],ms:undefined});
    }
    timeline.push({...step,seq:step.endSeq ?? step.seq});
  }
  const notes = (round?.notes || []).map(n=>({...n}));
  if(round) {
    for (const e of list(detail.qa_events)) {
      if(e.seq<=round.id) continue;
      if(e.event==='task_end' || e.event==='question') break;
      const a=e.data || {};
      if(e.event==='update' && a.id==='progress')timeline.push({seq:e.seq,kind:'progress',title:a.content.text,pct:a.content.pct});
      if(e.event==='update' && a.id==='sub_question_done')timeline.push({seq:e.seq,kind:'plan',title:'子问题 '+a.sub_id+' 已完成',subId:String(a.sub_id)});
    }
  }
  timeline.sort((a,b)=>a.seq-b.seq);
  for(const [i,step] of timeline.entries()){
    step.at=Math.floor(80*i/Math.max(1,timeline.length));
    for(const n of notes)if(n.seq===step.seq)n.at=step.at;
  }
  // Reveal only the saved, public reply. Never replay discarded drafts.
  const chars=Array.from(answer);
  const stride=Math.max(1,Math.ceil(chars.length/10));
  for(let i=0;i<chars.length;i+=stride)timeline.push({kind:'answer',at:80+Math.floor(20*i/chars.length),detail:chars.slice(i,i+stride).join('')});
  return {sessionId:detail.id,mode:round?.mode || detail.research_mode,question:user.text,answer,steps,
    sources,notes,suggestions:round?.suggestions || [],questions:plan.map(p=>p.title),timeline};
}

export function terminalModel({api, catalog, controller, researchBots, loadCatalog, ensureSession, openReferences,
  showRoute, render, uploadFiles, sendBlockReason, safeLog, answerFeedback}) {
  const s = controller.state;
  const d = s.detail || {};
  const sid = d.id;
  const isExternalSession = resolveSessionFamily(d) === 'external_harness';
  const terminal = s.route.page === 'fingpt' && (s.detail ? (d.fingpt_terminal === true || isExternalSession) : s.route.terminal);
  if (!terminal) return undefined;
  const enabled = list(catalog.capabilities).filter(c => c.enabled && Number.isInteger(c.version));
  const tools = list(catalog.tools).filter(t => t.selectable && t.id !== 'web_search');
  const session = () => {
    if (!sid || s.detail?.id !== sid || (!s.detail.fingpt_terminal && s.detail.session_family !== 'external_harness')) throw new Error('研究会话已切换，请重新打开。');
    return sid;
  };
  const change = callback => { callback(); render(); };
  const read = (dataset, args, signal) => readTerminalData(api, 'query_external_dataset', localDataset(dataset, args), signal);
  const harnessProj = isExternalSession ? projectHarnessSession(d, answerFeedback) : null;
  const desk = !isExternalSession && d.execution_engine==='alphadesk'?projectDesk(d,tools,answerFeedback):null;
  const sources = harnessProj?.sources ?? desk?.current?.sources ?? projectSources(d);
  const actions = harnessProj?.steps ?? desk?.steps ?? actionTrail(d,tools,sources);
  const toolSources=new Map(tools.flatMap(tool=>list(tool.source_bindings).map(item=>[item.source_id,item.source_name])));
  for (const source of (harnessProj ? harnessProj.sources : desk ? desk.turns.flatMap(turn=>turn.sources) : sources))source.provider=toolSources.get(source.provider)||source.provider;
  const validReport = d.research_quality?.status !== 'invalid' && ['checked','passed','incomplete'].includes(d.research_report?.quality);
  const harnessesAllowed = harnessesAuthorized(catalog);
  const isExternalSelected = isExternalSession || (!sid && Boolean(s.selectedHarnessId) && harnessesAllowed);
  const m2Api = harnessesAllowed || isExternalSession ? createFingptM2Client() : null;
  const m3Api = harnessesAllowed || isExternalSession ? createFingptM3Client() : null;
  const externalHistory = list(catalog.harnessSessions).filter(t => !t.deleted_at).map(t => {
    const active = t.id === sid;
    const status = active ? d.status : t.status;
    const running = isRunning(status) || Boolean(active && d.can_cancel);
    const cleanName = cleanHarnessDisplayName(t.harness_name || t.harness_id);
    const harnessLabel = [cleanName, t.model].filter(Boolean).join(' · ');
    const org = active ? (d.organization || {}) : (t.organization || {});
    return {
      id: t.id, title: t.title || '外置研究', mode: active ? (d.mode || d.research_mode || 'quick') : (t.mode || t.research_mode || 'quick'),
      model: harnessLabel || t.model, harnessId: t.harness_id || '', harnessName: cleanName,
      running, status, sessionFamily: 'external_harness',
      pinned: Boolean(org.pinned ?? t.pinned),
      archived: Boolean(org.archived ?? t.archived),
      folderId: (org.folder_id ?? t.folder_id) || null,
      time: Number(t.updated_at) || Date.parse(t.updated_at) / 1000 || 0,
      href: sessionHash({ ...t, session_family: 'external_harness' }),
    };
  });
  const externalIds = new Set(externalHistory.map((item) => item.id));
  const builtinHistory = list(catalog.sessions).filter(
    t => t.fingpt_terminal && !t.deleted_at && t.session_family !== 'external_harness' && t.execution_engine !== 'external_harness' && !externalIds.has(t.id),
  ).map(t => {
    const active=t.id===sid;
    const status=active?d.status:t.status;
    const running=isRunning(status) || Boolean(active && d.can_cancel);
    const pct=active?desk?.current?.pct:t.fingpt_progress;
    const org = active ? (d.organization || {}) : (t.organization || {});
    return {id:t.id,title:t.title,mode:active?d.research_mode:t.research_mode,
      model:t.model,running,status,sessionFamily:'builtin',progress:running && Number.isInteger(pct) && pct>=0 && pct<=100?pct:undefined,
      pinned: Boolean(org.pinned ?? t.pinned),
      archived: Boolean(org.archived ?? t.archived),
      folderId: (org.folder_id ?? t.folder_id) || null,
      time:Number(t.updated_at)||Date.parse(t.updated_at)/1000,href:sessionHash(t)};
  });
  const mergedHistory = [...externalHistory, ...builtinHistory].sort((a, b) => (b.time || 0) - (a.time || 0));
  const sessionFamily = resolveSessionFamily(d);
  const boundaryHint = sessionFamily === 'external_harness'
    ? EXTERNAL_TO_BUILTIN_TOOLTIP
    : sessionFamily === 'builtin'
      ? BUILTIN_TO_EXTERNAL_TOOLTIP
      : '';
  const ensureExternalSession = async (fallbackTitle = '新研究') => {
    if (sid && isExternalSession) return sid;
    const harnessId = s.selectedHarnessId || d.harness_id || catalog?.harnesses?.preference?.effective_harness_id || catalog?.harnesses?.preference?.harness_id;
    const model = s.selectedHarnessModel || d.model || catalog?.harnesses?.preference?.effective_model || catalog?.harnesses?.preference?.model || undefined;
    const reasoningEffort = s.selectedReasoningEffort || d.reasoning_effort || catalog?.harnesses?.preference?.reasoning_effort || undefined;
    const mode = s.researchMode || 'quick';
    const asOf = s.researchAsOf || undefined;
    if (!harnessId || typeof api?.createFingptHarnessSession !== 'function') {
      throw new Error('请先选择一个外置 Harness。');
    }
    const created = await api.createFingptHarnessSession({
      title: fallbackTitle,
      harness_id: harnessId,
      model,
      reasoning_effort: reasoningEffort,
      mode,
      as_of: asOf,
    });
    if (!created?.id) throw new Error('创建外置 Harness 会话失败。');
    history.pushState(null, '', sessionHash({ ...created, session_family: 'external_harness' }));
    await showRoute();
    void loadCatalog(['harnessSessions']);
    return created.id;
  };
  const syncInputFilesToState = (nextInputFiles) => {
    if (s.detail && (!sid || s.detail.id === sid)) {
      s.detail = {
        ...s.detail,
        input_files: nextInputFiles.map((f) => ({
          path: f.path, name: f.name, category: f.category, size_bytes: f.sizeBytes,
          mime_type: f.mimeType, modified_at: f.modifiedAt, preview_url: f.previewUrl,
          download_url: f.downloadUrl, included_in_turn: f.includedInTurn,
          source_type: f.sourceType, source_id: f.sourceId, version: f.version, title: f.title,
        })),
      };
      render();
    }
  };
  const syncNotesToState = (userNotes, aiNotes) => {
    if (s.detail && (!sid || s.detail.id === sid)) {
      s.detail = {
        ...s.detail,
        user_notes: {
          content: userNotes.content,
          inject_to_context: userNotes.injectToContext,
          updated_at: userNotes.updatedAt,
        },
        ...(Array.isArray(aiNotes) ? {
          ai_notes: aiNotes.map((n) => ({
            id: n.id, turn_id: n.turnId, title: n.title, content: n.content,
            created_at: n.createdAt, harness_name: n.harnessName,
          })),
        } : {}),
      };
      render();
    }
  };
  const m2 = m2Api ? {
    uploadFiles: async (files) => {
      const targetId = sid && isExternalSession ? sid : await ensureExternalSession(files?.[0]?.name?.replace(/\.[^.]+$/, '') || '资料研究');
      const res = await m2Api.uploadFiles(targetId, files);
      syncInputFilesToState(res.inputFiles);
      return res;
    },
    toggleInputInclusion: async (relPath, included) => {
      const targetId = session();
      const res = await m2Api.toggleInputInclusion(targetId, relPath, included);
      syncInputFilesToState(res.inputFiles);
      return res;
    },
    deleteInputFile: async (relPath) => {
      const targetId = session();
      const res = await m2Api.deleteInputFile(targetId, relPath);
      syncInputFilesToState(res.inputFiles);
      return res;
    },
    searchKnowledge: (q, limit) => m2Api.searchKnowledge(q, limit),
    searchReports: (q, limit) => m2Api.searchReports(q, limit),
    addReference: async (payload) => {
      const targetId = sid && isExternalSession ? sid : await ensureExternalSession(payload?.title || '资料研究');
      const res = await m2Api.addReference(targetId, payload);
      syncInputFilesToState(res.inputFiles);
      return res;
    },
    previewFile: (relPath, opts) => m2Api.previewFile(session(), relPath, opts),
    getNotes: () => m2Api.getNotes(session()),
    saveNotes: async (payload) => {
      const res = await m2Api.saveNotes(session(), payload);
      syncNotesToState(res.userNotes, res.aiNotes);
      return res;
    },
    excerptToNotes: async (payload) => {
      const res = await m2Api.excerptToNotes(session(), payload);
      syncNotesToState(res.userNotes, res.aiNotes);
      return res;
    },
    notesExportUrl: (format) => (sid ? m2Api.notesExportUrl(sid, format) : ''),
    listFolders: () => m2Api.listFolders(),
    createFolder: (name) => m2Api.createFolder(name),
    renameFolder: (folderId, name) => m2Api.renameFolder(folderId, name),
    deleteFolder: (folderId) => m2Api.deleteFolder(folderId),
    updateOrganization: async (sessionId, payload) => {
      const res = await m2Api.updateOrganization(sessionId, payload);
      if (sessionId === s.detail?.id) {
        s.detail = {
          ...s.detail,
          ...(res.title ? { title: res.title } : {}),
          organization: {
            pinned: res.organization.pinned,
            archived: res.organization.archived,
            folder_id: res.organization.folderId,
          },
        };
        render();
      }
      void loadCatalog(harnessesAllowed ? ['sessions', 'harnessSessions'] : ['sessions']);
      return res;
    },
    searchSessions: (opts) => m2Api.searchSessions(opts),
    listSkills: (q) => m2Api.listSkills(q),
    updateContext: async (payload) => {
      const targetId = session();
      const updated = await m2Api.updateContext(targetId, payload);
      if (updated && updated.id === s.detail?.id) {
        s.detail = { ...s.detail, ...updated };
      }
      if (payload?.clearAsOf) controller.setResearchAsOf?.('');
      else if (payload?.asOf) controller.setResearchAsOf?.(payload.asOf);
      render();
      return updated;
    },
  } : undefined;
  const m3 = m3Api ? {
    exportSession: (payload) => m3Api.exportSession(session(), payload),
    listLinkageTargets: () => m3Api.listLinkageTargets(),
    saveToKnowledge: (payload) => m3Api.saveToKnowledge(session(), payload),
    sendToDelivery: (payload) => m3Api.sendToDelivery(session(), payload),
    handoffToReportProject: (payload) => m3Api.handoffToReportProject(session(), payload),
    getAutomationPrefill: (payload) => m3Api.getAutomationPrefill(session(), payload),
    steerTurn: (payload) => m3Api.steerTurn(session(), payload),
    resumeTurn: (payload) => m3Api.resumeTurn(session(), payload),
    resumeStream: (opts) => m3Api.resumeStream(session(), opts),
    startCrossReviewStream: async (payload = {}) => {
      const targetId = session();
      const userOnEvent = payload?.onEvent;
      const userOnDone = payload?.onDone;
      const prevStatus = s.detail?.id === targetId ? s.detail.status : null;
      const prevCanCancel = s.detail?.id === targetId ? s.detail.can_cancel : false;
      if (s.detail && s.detail.id === targetId) {
        s.detail = { ...s.detail, status: 'running', can_cancel: true };
        render();
      }
      try {
        return await m3Api.startCrossReviewStream(targetId, {
          ...payload,
          onEvent: (eventType, eventPayload, seq) => {
            if (s.detail && s.detail.id === targetId && eventPayload && typeof eventPayload === 'object') {
              s.detail = applyHarnessEvent(s.detail, eventType, eventPayload);
              if (!['done', 'turn_end', 'cancelled', 'error'].includes(eventType)) {
                s.detail.status = 'running';
                s.detail.can_cancel = true;
              }
              render();
            }
            userOnEvent?.(eventType, eventPayload, seq);
          },
          onDone: (finalEvt) => {
            void loadCatalog(['harnessSessions']);
            userOnDone?.(finalEvt);
          },
        });
      } catch (err) {
        if (s.detail && s.detail.id === targetId && prevStatus !== null) {
          s.detail = { ...s.detail, status: prevStatus, can_cancel: prevCanCancel };
          render();
        }
        throw err;
      }
    },
    startTurnStream: (payload) => m3Api.startTurnStream(session(), payload),
  } : undefined;
  return {
    openReferences,
    sessionFamily,
    boundaryHint,
    mountedCapabilities: harnessProj?.mountedCapabilities,
    turns: harnessProj?.turns || desk?.turns || [],
    workspaceFiles: harnessProj?.workspaceFiles || [],
    inputFiles: harnessProj?.inputFiles || [],
    artifactFiles: harnessProj?.artifactFiles || [],
    userNotes: harnessProj?.userNotes || { content: '', injectToContext: true, updatedAt: 0 },
    aiNotes: harnessProj?.aiNotes || [],
    todoProgress: harnessProj?.todoProgress || null,
    aiNoteGroups: harnessProj?.aiNoteGroups || [],
    notifyOnComplete: Boolean(harnessProj?.notifyOnComplete),
    notifyChannelIds: harnessProj?.notifyChannelIds || [],
    organization: harnessProj?.organization || { pinned: false, archived: false, folderId: null },
    qualitySummary: harnessProj?.qualitySummary || { sourceCount: sources.length, datahubCount: 0, webCount: 0, documentCount: 0, gaps: [] },
    m2,
    m3,
    engine: isExternalSession ? 'external_harness' : (d.execution_engine || s.terminalEngine || 'alphadesk'),
    model: isExternalSession ? [cleanHarnessDisplayName(d.harness_name || d.harness_id), d.model].filter(Boolean).join(' · ') : (d.model || ''),
    recipe:s.deskSkill || undefined,
    options:(engine,recipe)=>controller.setTerminalOptions(engine,recipe),
    desk: harnessProj?.current || desk?.current,
    lastMode: d.mode || d.research_mode || '',
    ready: isExternalSelected || deskHealthReady(catalog.runtime) || (catalog.runtime?.connected === true && catalog.runtime.credential_configured !== false),
    runError: harnessProj ? label(d.error) : (desk?.current?.error || label(d.error) || ({blocked:'该轮任务被中止，已保留成功取得的数据。请新建研究重试。',failed:'本次执行未成功，请检查模型和工具状态。',interrupted:'本轮连接中断，已保留研究记录。',incomplete:'本轮内容未生成完，可继续追问。'})[d.status] || ''),
    duration: Number(harnessProj?.current?.duration || desk?.current?.duration || d.duration_ms || 0), skillName:label(desk?.current?.skill || d.capability?.id),
    running: isRunning(d.status) || Boolean(d.can_cancel) || Boolean(isExternalSession && d.active_turn_id),
    status: d.status, canStop: Boolean(d.can_cancel || isRunning(d.status) || (isExternalSession && d.active_turn_id)),
    history: mergedHistory,
    refreshHistory:()=>loadCatalog(harnessesAuthorized(catalog) ? ['sessions', 'harnessSessions'] : ['sessions']),
    loading: Boolean(s.loading || (s.route.sessionId && s.detail?.id !== s.route.sessionId && !s.error)),
    sources, steps:actions, errorReading: Boolean(s.route.sessionId && !s.loading && !s.detail),
    messages: harnessProj?.messages || desk?.messages || list(d.messages).filter(m=>m.text && (m.role==='user'||m.role==='assistant')).map(m=>({
      id:m.id,seq:m.seq,role:m.role,text:m.text,streaming:m.streaming,
      feedback:answerFeedback.get(m.id),intermediate:actions.some(a=>a.kind==='summary' && m.seq===a.seq),
    })),
    queryRows: async (datasetId,historyId,offset) => {
      const exact=Number.isSafeInteger(offset) && offset>=0 && offset<20;
      const page=exact?[offset,1]:[0,10];
      if(historyId && historyId!==sid){
        const item=list(catalog.sessions).find(row=>row.fingpt_terminal && row.id===historyId && !row.deleted_at);
        if(!item)throw new Error('当前研究无法读取来源。');
        const detail=await api.detail(item.id);
        if(detail.id!==item.id || !detail.fingpt_terminal || !list(detail.datasets).some(ds=>ds.dataset_id===datasetId))throw new Error('该次研究无此来源。');
        return (await api.datasetRows(item.id,datasetId,...page)).items;
      }
      const id=session();
      if(!list(d.datasets).some(ds=>ds.dataset_id===datasetId) && !list(d.sources).some(src=>(src.dataset_id || src.datasetId)===datasetId)) throw new Error('当前会话无此来源。');
      const result = await api.datasetRows(id,datasetId,...page);
      return result.items;
    },
    plan: harnessProj?.plan || desk?.current?.plan || (d.research_plan?.status === 'available' ? list(d.research_plan.items).map(t=>({title:t.content,status:t.status})) : []),
    notes: validReport ? list(d.research_report.notes).map(n => label(n.text)).filter(Boolean) : [],
    report: validReport ? list(d.research_report.sections).map(n => [label(n.title),label(n.text || n.content)].filter(Boolean).join('\n')).join('\n\n') : '',
    quality: d.research_quality?.status,
    issues: list(d.research_quality?.issues).map(x => label(x) || x.message || x.code),
    files: list(d.files).filter(f=>f.url).map(f=>({name:f.name,url:f.url})),
    toolIds:s.toolIds, methodIds:s.methodIds, formats:s.expectedFormats,
    tools: tools.map(t=>({id:t.id,name:t.name,description:t.description,availability:t.availability})),
    capabilities: enabled.map(c=>({id:c.id,name:c.name,kind:c.kind,description:c.description,availability:c.readiness?.status})),
    skills: async signal => (await read('skill_library',{},signal)).rows,
    methods: async signal => (await read('research_skills',{},signal)).rows.filter(
      item=>item.execution==='method-reference' && item.nativeExecution===false && item.available===true &&
        /^ext_[0-9a-f]{24}$/.test(item.id)
    ),
    directory: async () => (await api.dataTools()).domains,
    cases: async signal => (await read('featured_cases',{},signal)).rows,
    replay: async (rec,signal) => (await read('recorded_case',{rec},signal)).rows[0],
    async replayStudy(id,signal) {
      const allowed=()=>list(catalog.sessions).some(item=>item.fingpt_terminal && item.id===id && !item.deleted_at && !isRunning(item.status));
      if(!allowed())throw new Error('当前研究无法回放。');
      const detail = await api.detail(id);
      if(signal.aborted || !allowed() || detail.id!==id)throw new Error('研究已切换。');
      const recording=recordedStudy(detail,tools);
      for(const s of recording.sources)s.provider=toolSources.get(s.provider)||s.provider;
      return recording;
    },
    lookup: async (q,signal) => {
      const [name,args] = localQuery(q);
      const first=await readTerminalData(api,name,args,signal);
      if(name==='search_assets' && /股价|估值|市盈率|市净率|报价|现价|贵吗/.test(q)){
        const matches=first.rows.filter(r=>r.name===args.query && /^[0-9]{6}\.(?:SH|SZ|BJ)$/.test(r.asset_id||r.asset));
        if(matches.length===1){
          return readTerminalData(api,'get_stock_quote',{assets:[matches[0].asset_id||matches[0].asset],fields:['price','change_pct','pe_ttm','pb']},signal);
        }
      }
      return first;
    },
    summarize: localRecording,
    query: async (name,args,signal) => readTerminalData(api,name,args,signal),
    prefill: (text,replace)=>controller.prefillTerminal(text,replace),
    setDraft: value=>controller.setDraft(value),
    async send(text, sendOpts = {}) {
      if (s.route.page!=='fingpt' || !s.route.terminal || (sid && sid!==s.detail?.id)) throw new Error('会话已切换，未发送。');
      if (!text.trim()) return;
      if (isExternalSelected) {
        const harnessId = s.selectedHarnessId || d.harness_id;
        const model = s.selectedHarnessModel || d.model || undefined;
        const reasoningEffort = s.selectedReasoningEffort || d.reasoning_effort || undefined;
        const mode = s.researchMode || 'quick';
        const asOf = (sendOpts?.asOf !== undefined ? sendOpts.asOf : s.researchAsOf) || undefined;
        const selectedSkills = Array.isArray(sendOpts?.selectedSkills) && sendOpts.selectedSkills.length
          ? sendOpts.selectedSkills
          : undefined;
        const pinnedSkills = Array.isArray(sendOpts?.pinnedSkills) && sendOpts.pinnedSkills.length
          ? sendOpts.pinnedSkills
          : undefined;
        const rawFocus = sendOpts?.focusSelection;
        const focusSelection = rawFocus && typeof rawFocus === 'object' && String(rawFocus.text || '').trim()
          ? {
              text: String(rawFocus.text).trim().slice(0, 8000),
              ...(rawFocus.heading ? { heading: String(rawFocus.heading).trim() } : {}),
              ...(rawFocus.turnId || rawFocus.turn_id ? { turn_id: String(rawFocus.turnId || rawFocus.turn_id).trim() } : {}),
            }
          : undefined;
        const collaboration = normalizeCollaborationPayload(sendOpts?.collaboration, mode);
        if (!harnessId) throw new Error('请先选择一个外置 Harness。');
        let targetId = sid;
        if (!targetId) {
          const title = Array.from(text.trim().replace(/\s+/g, ' ')).slice(0, 55).join('');
          const created = await api.createFingptHarnessSession({
            title,
            harness_id: harnessId,
            model,
            reasoning_effort: reasoningEffort,
            mode,
            as_of: asOf,
            ...(pinnedSkills ? { pinned_skills: pinnedSkills } : {}),
          });
          if (!created?.id) throw new Error('创建外置 Harness 会话失败。');
          targetId = created.id;
          history.pushState(null, '', sessionHash({ ...created, session_family: 'external_harness' }));
          await showRoute();
        }
        const turnRes = await api.sendFingptHarnessTurn(targetId, {
          prompt: text.trim(),
          harness_id: harnessId,
          model,
          reasoning_effort: reasoningEffort,
          mode,
          as_of: asOf,
          ...(selectedSkills ? { selected_skills: selectedSkills } : {}),
          ...(pinnedSkills ? { pinned_skills: pinnedSkills } : {}),
          ...(focusSelection ? { focus_selection: focusSelection } : {}),
          ...(collaboration ? { collaboration } : {}),
          ...(s.attachments?.length ? { attachments: s.attachments.map(a => a.id) } : {}),
        });
        controller.setDraft('');
        if (turnRes?.session && s.route.sessionId === targetId) {
          s.detail = turnRes.session;
          render();
        } else {
          await controller.refresh();
        }
        void loadCatalog(['harnessSessions']);
        return;
      }
      const intended = terminalEngineFor(s);
      const deskSkill = s.deskSkill;
      const reason = sendBlockReason(intended);
      if (reason) throw new Error(reason);
      controller.setDraft(text);
      if (!await ensureSession(intended)) throw new Error(s.error || '无法打开研究，请从左侧新建研究。');
      if (!s.detail?.fingpt_terminal || s.detail.execution_engine!==intended ||
          s.route.sessionId!==s.detail.id || (sid && sid !== s.detail.id)) throw new Error('会话已切换，未发送。');
      if (s.draft!==text || JSON.stringify(s.deskSkill)!==JSON.stringify(deskSkill)) {
        throw new Error('草稿已更新，请确认最新问题后发送。');
      }
      await controller.send(deskSkill);
      if (s.error) throw new Error(s.error);
      await loadCatalog(['sessions']);
    },
    reopen: showRoute,
    cancel: () => controller.cancel(),
    upload: async (files) => {
      if (isExternalSelected && m2) {
        await m2.uploadFiles(files);
        return;
      }
      await uploadFiles(files);
    },
    remove: id => controller.removeAttachment(id),
    reset: async () => {
      history.pushState(null,'','#/fingpt?view=ask');
      await showRoute();
      if (!s.route.terminal || s.route.sessionId) return;
      controller.setTerminalOptions('alphadesk');
      controller.setDraft(''); controller.setCapability(null); controller.setTools([]);
      controller.setMethods([]); controller.setFormats(null); controller.setResearchAsOf('');
      controller.setResearchMode('quick'); render();
    },
    async rename(id,title) {
      await api.rename(id,title);
      if (id === s.detail?.id) await controller.refresh();
      await loadCatalog(harnessesAuthorized(catalog) ? ['sessions', 'harnessSessions'] : ['sessions']);
    },
    async trash(id) {
      await api.deleteSession(id);
      if (id === s.detail?.id) {history.pushState(null,'','#/fingpt?view=ask'); await showRoute();}
      await loadCatalog(harnessesAuthorized(catalog) ? ['sessions', 'harnessSessions'] : ['sessions']);
    },
    choose(kind,id) {
      if (kind === 'tool') {
        if (!tools.some(t=>t.id===id)) throw new Error('当前工具不可选。');
        const next = s.toolIds.includes(id) ? s.toolIds.filter(i=>i!==id) : [...s.toolIds,id];
        if (next.length>3) throw new Error('每轮最多指定 3 个优先工具，其他工具仍由 DSH 按需调用。');
        change(()=>controller.setTools(next));
      } else if (kind === 'method' && s.methodIds.includes(id)) {
        change(()=>controller.setMethods(s.methodIds.filter(i=>i!==id)));
      } else {
        const item = enabled.find(c=>c.id===id);
        if (!item) throw new Error('当前技能不可选。');
        change(()=>controller.setCapability(s.capability?.id===id ? null : item));
      }
    },
    format: formats=>change(()=>controller.setFormats(formats)),
    vote: (id,value)=>change(()=>answerFeedback.set(id,answerFeedback.get(id)===value?'':value)),
    async save(text) {
      const id = session();
      await api.upload(id,[new File([text],'FinGPT-'+Date.now()+'.md',{type:'text/markdown'})]);
      if (s.detail?.id===id) await controller.refresh();
    },
    track(question) {
      if (researchBots.state.draft) throw new Error('跟踪页有未保存的草稿，请先完成它。');
      researchBots.state.draft = {requestId:crypto.randomUUID(),name:question.slice(0,70),config:{objective:question.slice(0,3000)}};
      location.hash='#/research-bots';
    },
    log: (event)=>safeLog('fingpt_terminal_'+event),
  };
}
