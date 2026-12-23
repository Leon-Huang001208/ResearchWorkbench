import assert from 'node:assert/strict';
import test from 'node:test';
import { parseRoute, sessionHash, createController, createAPI } from '../../app/research_web/ui/core.mjs';
import { fingptReplacement, isQASession, isSpecialistSession, qaEnabled, visibleResearchSessions } from '../../app/research_web/ui/qa-navigation.mjs';
import { renderComposer } from '../../app/research_web/ui/composer.mjs';
import { primaryRailModel, renderPrimaryRail } from '../../app/research_web/ui/shell.mjs';
import { localQuery, readTerminalData } from '../../app/research_web/ui/fingpt-terminal.mjs';
import { projectTurns } from '../../app/research_web/qa_frontend/lib/aiStream.ts';

test('gateway failures without a message distinguish reads from uncertain writes without resending', async () => {
  let calls=0;
  const api=createAPI({logger(){},fetcher:async()=>{calls++;return new Response(calls===3?'{}':'Bad Gateway',{status:502});}});
  await assert.rejects(api.sessions(),{status:502,message:/重新读取/});
  await assert.rejects(api.request('/test',{method:'POST'}),{status:502,message:/避免重复提交/});
  await assert.rejects(api.request('/test',{method:'POST',readOnly:true}),{status:502,message:/重新读取/});
  assert.equal(calls,3);
});

const legacy = { id: 'legacy', mode: 'fingpt', research_mode: 'deep' };
const qa = { id: 'qa', mode: 'fingpt', research_mode: 'deep', execution_engine: 'alphadesk' };
const specialist = { id: 'specialist', mode: 'fingpt', research_mode: 'specialist', execution_engine: 'dsh' };
const claw = { id: 'claw', mode: 'claw' };

test('the FinGPT terminal precedes market and round-trips separately from retired sessions', async () => {
  const session = { id: 'dsh-chat', mode: 'fingpt', fingpt_terminal: true };
  const rail = renderPrimaryRail({ route: {page: 'fingpt',terminal:true} });
  assert.ok(rail.indexOf('#/fingpt?view=ask') >= 0);
  assert.deepEqual(primaryRailModel({ page:'fingpt' }).links.slice(0,2).map(x=>x.href),['#/fingpt?view=ask','#/market']);
  const hash = sessionHash(session);
  assert.equal(fingptReplacement(session, session.id), hash);
  assert.equal(parseRoute(hash).terminal, true);
  assert.deepEqual(visibleResearchSessions([legacy,session,qa],true),[session,qa]);
  const requests=[];
  const ctl=createController({api:{create:async payload=>{ requests.push(payload);return session; }}});
  await ctl.open(parseRoute('#/fingpt?view=ask'));
  ctl.setResearchMode('agent');
  await ctl.create('fingpt');
  assert.equal(requests[0].fingpt_terminal,true);
  assert.equal(requests[0].research_mode,'agent');
  assert.deepEqual(requests[0].source_scope,['datahub','uploads']);
});

test('terminal local search uses one authenticated DataHub request and fails closed', async () => {
  const requests=[];
  const api={request:async (url,opts)=>{ requests.push([url,opts]);return {data_success:false}; }};
  const [name,args]=localQuery('什么是 ETF？');
  await assert.rejects(readTerminalData(api,name,args),/DataHub/);
  assert.equal(requests.length,1);
  assert.equal(requests[0][0],'/data/tools/query_external_dataset/execute');
  assert.deepEqual(requests[0][1].body.arguments,{source:'ext_alphadesk',dataset:'search_glossary',arguments_json:{query:'ETF',limit:8}});
  assert.equal(localQuery('600000 行情')[0],'get_stock_quote');
  assert.equal(localQuery('半导体研报')[0],'search_research_reports');
  assert.equal(localQuery('半导体快讯')[0],'get_financial_news');
});

test('activation hides retired FinGPT history while primary rail stays focused on core modules', () => {
  assert.equal(qaEnabled(undefined), false);
  assert.equal(qaEnabled({ execution_engine: 'alphadesk' }), true);
  const rail = renderPrimaryRail({ route: { page: 'qa' }, qaEnabled: true });
  assert.doesNotMatch(rail, /href="#\/fingpt"|href="#\/qa"|href="#\/specialist"/);
  assert.match(rail, /href="#\/market"/);
  assert.deepEqual(visibleResearchSessions([legacy, qa, specialist, claw], true), [qa, specialist, claw]);
});

test('primary rail keeps retired FinGPT and Research Bot out of top-level navigation', () => {
  const qaOptions = { route: { page: 'qa' }, qaEnabled: true };
  const available = { research_bot: { configuration: 'available' } };
  const native = renderPrimaryRail({ ...qaOptions, runtime: available });
  assert.doesNotMatch(native, /href="#\/qa"|href="#\/research-bots"/);
});

test('legacy links resolve to the new chat or the correct accessible session', () => {
  assert.equal(fingptReplacement(legacy, 'legacy'), '#/qa');
  assert.equal(fingptReplacement(qa, 'qa'), '#/qa?session=qa');
  assert.equal(fingptReplacement(specialist, 'specialist'), '#/specialist?session=specialist');
  assert.deepEqual(parseRoute(sessionHash(qa)), { page: 'qa', sessionId: 'qa' });
  assert.deepEqual(parseRoute(sessionHash(specialist)), { page: 'specialist', sessionId: 'specialist' });
  assert.equal(isQASession(specialist), false);
  assert.equal(isSpecialistSession(qa), false);
});

test('QA uses the existing composer and specialist creation retains budget confirmation', async () => {
  const markup = renderComposer({ page: 'qa', draft: '问题', researchMode: 'deep' });
  assert.match(markup, /id="composer"/);
  assert.match(markup, /添加附件/);
  assert.doesNotMatch(markup, /id="research-depth"/);
  assert.doesNotMatch(markup, /FinGPT/);
  const requests = [];
  const controller = createController({ api: { create: payload => { requests.push(payload); return specialist; } } });
  await controller.open(parseRoute('#/specialist'));
  assert.equal(controller.state.researchMode, 'specialist');
  assert.match(renderComposer({ page: 'specialist', researchMode: controller.state.researchMode, draft: '' }), /预算/);
  assert.equal(await controller.create('fingpt'), null);
  assert.deepEqual(requests, []);
});

test('duplicate stream sequences do not duplicate answer text and a new turn clears the old status', () => {
  const events = [
    { seq: 1, event: 'question', data: { content: '第一轮', mode: 'deep' } },
    { seq: 2, event: '_qa', data: { content: '部分答案' } },
    { seq: 2, event: '_qa', data: { content: '部分答案' } },
    { seq: 3, event: 'task_end', data: { status: 'interrupted' } },
    { seq: 4, event: 'question', data: { content: '下一轮', mode: 'agent' } },
    { seq: 5, event: 'update', data: { id: 'work_note', content: { title: '真实笔记', body: '笔记正文' } } },
    { seq: 6, event: '_qa', data: { content: '下一轮答案 [S1]' } },
    { seq: 7, event: 'answer_source', data: { content: [{ id: 'S1', title: '原件', asof: '2026-11-13' }] } },
    { seq: 8, event: 'task_end', data: { status: 'completed' } },
  ];
  const [first, second] = projectTurns(events, '测试模型');
  assert.equal(first.ai.message, '部分答案');
  assert.equal(first.ai.generating, false);
  assert.match(first.ai.error, /中断/);
  assert.equal(second.ai.message, '下一轮答案 [S1]');
  assert.equal(second.ai.notes[0].title, '真实笔记');
  assert.equal(second.ai.sources[0].title, '原件');
  assert.equal(second.ai.error, undefined);
});

test('a restored interrupted snapshot settles a running turn even when there is no terminal event', () => {
  const events = [{ seq: 1, event: 'question', data: { content: '部分研究', mode: 'agent' } }];
  const [turn] = projectTurns(events, '模型', 'interrupted');
  assert.equal(turn.ai.generating, false);
  assert.match(turn.ai.error, /中断/);
});

test('expired terminal returns to new research and retains only unsent text',async()=>{
  let moved=0;
  const session={id:'old',mode:'fingpt',fingpt_terminal:true,source_scope:['datahub','uploads'],messages:[]};
  const api={detail:async()=>session};
  const ctl=createController({api,onExpiredTerminal:()=>{moved++;}});
  await ctl.open(parseRoute(sessionHash(session)));
  ctl.setDraft('未发送');
  ctl.addAttachments([{id:'test-old-file',name:'old.txt'}]);
  api.detail=async()=>{throw Object.assign(new Error('deleted'),{status:410});};
  await ctl.refresh();
  assert.equal(moved,1);
  assert.equal(ctl.state.route.sessionId,null);
  assert.equal(ctl.state.draft,'未发送');
  assert.equal(ctl.state.attachments.length,0);
  assert.equal(ctl.state.error,'');
});

test('FinGPT separates exhausted calls, invalid input, timeout and busy sources',async()=>{
  const {projectDesk}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const events=[{event:'question',data:{content:'研究',mode:'agent'}}];
  for(const code of ['qa_tool_budget_exhausted','qa_tool_rejected','timeout','provider_busy']){
    events.push({event:'tool_call',data:{tool_call_id:code,tool_name:'get_stock_quote'}},
      {event:'tool_call_result',data:{tool_call_id:code,ok:false,code}});
  }
  const r=projectDesk({qa_events:events.map((e,i)=>({...e,seq:i+1}))},[]);
  assert.deepEqual(r.messages[0].turn.steps.map(s=>s.reason),['本轮调用已达上限','请求被拒','超时','数据源繁忙']);
});

test('S1 and retracted text are isolated per AlphaDesk turn',async()=>{
  const {projectDesk}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const events=[];
  for(const v of ['a','b']){
    events.push({event:'question',data:{content:v,mode:'quick'}},{event:'_qa',data:{content:'discard'}},
      {event:'update',data:{id:'_qa_retract'}},{event:'_qa',data:{content:'回答'+v}},
      {event:'answer_source',data:{content:[{id:'S1',title:v,evidence_id:'dataset:'+v}]}},{event:'task_end',data:{status:'completed'}});
  }
  const r=projectDesk({qa_events:events.map((e,i)=>({...e,seq:i+1})),datasets:[{dataset_id:'a'},{dataset_id:'b'}]},[]);
  assert.deepEqual(r.messages.map(m=>m.text),['a','回答a','b','回答b']);
  assert.deepEqual(r.messages.filter(m=>m.role==='assistant').map(m=>m.turn.sources[0].datasetId),['a','b']);
});

test('FinGPT personal playback only uses the selected completed turn and its final answer', async()=>{
  const {terminalModel,recordedStudy}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const detail={id:'owned',fingpt_terminal:true,execution_engine:'alphadesk',status:'completed',qa_events:[
    ['question',{content:'之前的问题'}],['_qa',{content:'旧答案'}],['task_end',{status:'completed'}],
    ['question',{content:'问题',mode:'agent'}],['update',{id:'plans',content:[{id:1,question:'查数据'}]}],
    ['tool_call',{tool_call_id:'1',tool_name:'get_stock_quote',sub_id:1,args:{assets:['600000.SH']}}],
    ['tool_call_result',{tool_call_id:'1',ok:true,sources:[{id:'S1',title:'报价'}],source_ids:['S1']}],
    ['update',{id:'work_note',content:{title:'笔记',body:'数据已记录'},sub_id:1}],
    ['update',{id:'sub_question_done',sub_id:1}],['_cot',{content:'隐藏'}],
    ['_qa',{content:'撤销'}],['update',{id:'_qa_retract'}],['_qa',{content:'完成 [S1]'}],['task_end',{status:'completed'}],
    ['question',{content:'中断'}],['task_end',{status:'failed'}],
  ].map(([event,data],i)=>({seq:i+1,event,data}))};
  const r=recordedStudy(detail);
  assert.equal(r.question,'问题');
  assert.deepEqual(r.questions,['查数据']);
  assert.equal(r.notes[0].body,'数据已记录');
  assert.equal(r.timeline[0].status,'running');
  assert.deepEqual(r.timeline[1].sourceIds,['S1']);
  assert.equal(r.timeline.filter(s=>s.kind==='answer').map(s=>s.detail).join(''),r.answer);
  assert.doesNotMatch(JSON.stringify(r),/中断|旧答案|撤销|隐藏/);
  const api={detail:async id=>{assert.equal(id,'owned');return detail;}};
  const state={route:{page:'fingpt',terminal:true}};
  const t=terminalModel({api,controller:{state},catalog:{sessions:[detail]}});
  const {signal}=new AbortController();
  await assert.rejects(t.replayStudy('other',signal),/无法回放/);
  assert.equal((await t.replayStudy('owned',signal)).answer,'完成 [S1]');
  detail.deleted_at='now';
  await assert.rejects(t.replayStudy('owned',signal),/无法回放/);
});

test('DSH event reconnect does not disable the independent FinGPT worker',async()=>{
  const {qaSendBlockReason}=await import('../../app/research_web/ui/qa-mount.mjs');
  const runtime={connected:false,owned_runtime:true,health_check_passed:true,credential_configured:true};
  const state={route:{page:'fingpt',terminal:true}};
  const props={catalog:{pending:new Set(),runtime},state,engine:'alphadesk'};
  assert.equal(qaSendBlockReason(props),'');
  assert.ok(qaSendBlockReason({...props,engine:'dsh'}));
  assert.ok(qaSendBlockReason({...props,state:{...state,busy:true}}));
  for(const key of ['health_check_passed','owned_runtime','credential_configured']){
    assert.ok(qaSendBlockReason({...props,catalog:{...props.catalog,runtime:{...runtime,[key]:false}}}));
  }
});

test('FinGPT local lookup resolves a company through DataHub and renders an attributed snapshot',async()=>{
  const {terminalModel,localRecording}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const calls=[];
  const api={request:async(url,options)=>{
    calls.push([url,options.body.arguments]);
    if(calls.length===1)return {data_success:true,rows:[{name:'中际旭创',asset_id:'300308.SZ'}]};
    return {tool_name:'get_stock_quote',data_success:true,provider:'测试行情',rows:[{price:3,pb:1.1}],as_of:'2026-12-21'};
  }};
  const model=terminalModel({api,catalog:{},controller:{state:{route:{page:'fingpt',terminal:true}}}});
  const q='中际旭创现在估值贵吗？';
  const rec=model.summarize(q,await model.lookup(q));
  assert.deepEqual(calls[1][1].assets,['300308.SZ']);
  assert.equal(rec.local,true);
  assert.match(rec.answer,/价格 3/);assert.equal(rec.sources[0].provider,'测试行情');
  assert.equal(localQuery('000300 指数估值')[1].dataset,'get_index_valuation');
  assert.equal(localQuery('600000 财报')[0],'get_stock_financials');
  assert.throws(()=>localRecording(q,{data_success:true,rows:[]}),/快照/);
});

test('background progress and feedback are isolated by study and turn',async()=>{
  const {terminalModel,projectDesk}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const detail={id:'first',mode:'fingpt',fingpt_terminal:true,execution_engine:'alphadesk',status:'running',
    qa_events:[{seq:1,event:'question',data:{content:'当前任务',mode:'agent'}},
      {seq:2,event:'update',data:{id:'progress',content:{pct:82}}},{seq:3,event:'_qa',data:{content:'正文'}}]};
  const state={route:{page:'fingpt',terminal:true},detail};
  const sessions=[detail,{...detail,id:'second',fingpt_progress:44},{...detail,id:'old',status:'completed',fingpt_progress:100}];
  const first=projectDesk(detail,[]);
  const answerFeedback=new Map([[first.messages[1].id,'up']]);
  const t=terminalModel({api:{},catalog:{sessions},controller:{state},answerFeedback});
  assert.deepEqual(t.history.map(x=>x.progress),[82,44,undefined]);
  assert.equal(t.messages[1].feedback,'up');
  assert.equal(projectDesk(sessions[1],[],answerFeedback).messages[1].feedback,undefined);
});

test('reference card uses the selected publication offset and only the active dataset',async()=>{
  const {terminalModel}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const state={route:{page:'fingpt',terminal:true},detail:{id:'current',fingpt_terminal:true,datasets:[{dataset_id:'batch'}]}};
  const calls=[];
  const api={datasetRows:async(...v)=>{calls.push(v);return {items:[{title:'second'}]};}};
  const t=terminalModel({api,catalog:{},controller:{state}});
  assert.deepEqual(await t.queryRows('batch',undefined,1),[{title:'second'}]);
  await assert.rejects(t.queryRows('other',undefined,1),/无此来源/);
  assert.deepEqual(calls,[['current','batch',1,1]]);
});

test('an attachment-first terminal draft retains its recipe, scope and submission identity across remounts',async()=>{
  const {createUploadHandler}=await import('../../app/research_web/ui/uploads.mjs');
  const {terminalModel}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const store=new Map(), sent=[],created=[];
  const draftStorage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)};
  const home=parseRoute('#/fingpt?view=ask');
  let hash;
  const api={
    create:async body=>{created.push(body);return {id:'mine',mode:'fingpt',fingpt_terminal:true};},
    detail:async id=>({id,mode:'fingpt',fingpt_terminal:true,execution_engine:'alphadesk',messages:[],source_scope:['datahub','uploads']}),
    message:async(id,body,key)=>{
      sent.push({id,body,key});
      if(sent.length===1)throw new Error('受理状态未知');
      return {accepted:true};
    },
  };
  const mount=(owner='local-researcher')=>createController({api,draftStorage,getAccount:()=>owner,onNavigate:h=>{hash=h;},logger(){}});
  const ctl=mount();await ctl.open(home);
  const recipe={id:'company-snapshot',arguments:{code:'300308'}};
  ctl.setTerminalOptions('alphadesk',recipe);
  ctl.setDraft('按原技能研究');ctl.setResearchMode('agent');
  const upload=createUploadHandler({
    state:ctl.state,ensureSession:async()=>{await ctl.create('fingpt');await ctl.open(parseRoute(hash));return true;},
    upload:async id=>({items:[{id:'doc-1',name:'测试文件.md'}]}),
    accept:(id,rows)=>ctl.addAttachmentsForSession(id,rows),
    notify:message=>assert.fail(message),
  });
  await upload([{name:'测试文件.md'}]);
  assert.equal(created[0].fingpt_engine,'alphadesk');
  assert.deepEqual(ctl.state.deskSkill,recipe);
  assert.deepEqual(ctl.state.attachments.map(x=>x.id),['doc-1']);
  const terminal=terminalModel({api,controller:ctl,catalog:{},answerFeedback:new Map(),sendBlockReason:()=>'',ensureSession:async()=>true,loadCatalog:async()=>{}});
  await assert.rejects(terminal.send(ctl.state.draft),/未知/);
  assert.deepEqual(sent[0].body.desk_skill,recipe);
  assert.equal(sent[0].body.research_mode,'agent');
  assert.deepEqual(sent[0].body.attachment_ids,['doc-1']);
  const reload=mount();await reload.open(parseRoute(hash));
  assert.equal(sent.length,1);
  assert.deepEqual(reload.state.deskSkill,recipe);
  await reload.send();
  assert.deepEqual(sent[1],sent[0]);
  assert.equal(reload.state.deskSkill,null);
  assert.equal(reload.state.draft,'');
  await reload.open(home);
  assert.equal(reload.state.deskSkill,null);
  assert.equal(reload.state.draft,'');
  const other=mount('colleague');await other.open(parseRoute(hash));
  assert.equal(other.state.deskSkill,null);
  assert.equal(other.state.draft,'');
  assert.equal(other.state.attachments.length,0);
});

test('native tools decide the engine before every upload path, and invalid recipes never acquire a session',async()=>{
  const store=new Map(),calls=[];
  const draftStorage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)};
  const api={create:async body=>{calls.push(body);return {id:'new',mode:'fingpt',fingpt_terminal:true};}};
  const mount=()=>createController({api,draftStorage,logger(){}});
  const home=parseRoute('#/fingpt?view=ask');
  const ctl=mount();await ctl.open(home);
  assert.throws(()=>ctl.setTerminalOptions('alphadesk',{id:'custom',arguments:{url:'https://example.test'}}),/参数/);
  ctl.setTerminalOptions('dsh');
  const reloaded=mount();await reloaded.open(home);
  assert.equal(reloaded.state.terminalEngine,'dsh');
  await reloaded.create('fingpt');
  assert.equal(calls[0].fingpt_engine,'dsh');
  const native=mount();await native.open(home);
  native.setTools(['query_database_table']);
  native.setTerminalOptions('alphadesk',{id:'portfolio-check',arguments:{returns:[0.1,0.03]}});
  assert.equal(await native.create('fingpt'),null);
  assert.match(native.state.error,/DSH/);
  assert.equal(calls.length,1);
  native.setTerminalOptions('alphadesk');
  await native.create('fingpt');
  assert.equal(calls[1].fingpt_engine,'dsh');
});

test('terminal prefill requires consent for saved draft, attachments or skill and resets only after consent',async()=>{
  const {terminalModel}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
  const store=new Map();
  const api={};
  const mount=()=>createController({api,draftStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},getAccount:()=>'owner',logger(){}});
  const home=parseRoute('#/fingpt?view=ask');
  const ctl=mount();await ctl.open(home);
  const terminal=terminalModel({api,controller:ctl,catalog:{}});
  assert.equal(terminal.prefill('资讯问题'),'applied');
  const recipe={id:'company-snapshot',arguments:{code:'300308'}};
  ctl.setTerminalOptions('alphadesk',recipe);
  ctl.setResearchMode('agent');
  ctl.state.attachments=[{id:'doc-1',name:'研报.md'}];
  ctl.setDraft('未发送');
  assert.equal(terminal.prefill('策略问题'),'confirm');
  assert.deepEqual(ctl.state.deskSkill,recipe);
  assert.equal(ctl.state.draft,'未发送');
  assert.equal(ctl.state.attachments.length,1);
  ctl.state.busy=true;
  assert.equal(terminal.prefill('策略问题',true),'blocked');
  ctl.state.busy=false;
  assert.equal(terminal.prefill('策略问题',true),'applied');
  const restored=mount();await restored.open(home);
  assert.equal(restored.state.draft,'策略问题');
  assert.deepEqual(restored.state.attachments,[]);
  assert.equal(restored.state.deskSkill,null);
  assert.equal(restored.state.researchMode,'quick');
  ctl.setDraft('');ctl.setTerminalOptions('alphadesk',recipe);
  assert.equal(terminal.prefill('问题'),'confirm');
});

test('terminal handoff is single-use, same account and short-lived', async () => {
  const {queuePrompt, takePrompt} = await import('../../app/research_web/ui_frontend/src/terminal-handoff.ts');
  queuePrompt('a', '  问题  ', 100);
  assert.equal(takePrompt('a', 101), '问题');
  assert.equal(takePrompt('a', 102), '');
  for (const [owner, time] of [['b', 101], ['a', 99], ['a', 120101]]) {
    queuePrompt('a', 'private', 100);
    assert.equal(takePrompt(owner, time), '');
    assert.equal(takePrompt('a', 101), '');
  }
});
