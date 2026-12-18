import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mkdtemp, mkdir, realpath, writeFile, chmod, symlink, link, unlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomUUID } from 'node:crypto';
import { pathToFileURL } from 'node:url';

const moduleURL = new URL('../../app/research_web/runtime/public-data.mjs', import.meta.url);
const manifest = JSON.parse(
  readFileSync(new URL('../../app/research_web/runtime/datahub-tools-schema.json', import.meta.url), 'utf8'),
);
const reply = data => new Response(JSON.stringify(data), { headers: { 'content-type': 'application/json' } });
const BUSINESS_TOOL_IDS = Object.keys(manifest.tools);
const dataset = {dataset_id:randomUUID(),source:'fund_nav',status:'complete',row_count:243,
  retrieved_at:'2026-09-02T00:00:00Z',as_of:'2025-12-31',pagination_complete:true,
  requested_range:{start_date:'2025-01-01',end_date:'2025-12-31'},actual_range:{start_date:'2025-01-02',end_date:'2025-12-31'},
  files:[{name:'rows.json',path:'inputs/datasets/id/rows.json',sha256:'a'.repeat(64)}],sample:[{date:'2025-12-31',unit_nav:1.2}],limitations:[],missing:[],cache_hit:false};

async function fixture(options = {}) {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'rwb-datahub-bridge-')));
  const sid = randomUUID(); const cwd = join(root,'sessions',sid);
  await mkdir(cwd,{recursive:true}); await mkdir(join(root,'.control'),{mode:0o700});
  const control = join(root,'.control','datahub.json');
  await writeFile(control,JSON.stringify({url:'http://127.0.0.1:18088',token:'t'.repeat(43)}),{mode:0o600});
  const tools=new Map(); let approvalReads=0; let approvalRequests=0;
  const ctx={tools:{register(value){tools.set(value.name,value);}},sessions:{get(){}},get(){approvalReads++;return {async request(){approvalRequests++;return 'allowed-once';}};},logger:{info(){},warn(){},error(){}}};
  const {apply}=await import(moduleURL);
  const config=options.omitEnabledTools ? {researchRoot:root} : {researchRoot:root,enabledTools:options.enabledTools ?? BUSINESS_TOOL_IDS};
  apply(ctx,config);
  const exec={agent:{session:{header:{id:sid,cwd}}},signal:new AbortController().signal,callId:'call-1'};
  return {root,sid,cwd,control,tool:tools.get('get_fund_detail'),tools,ctx,exec,
    approvalReads(){return approvalReads;},approvalRequests(){return approvalRequests;}};
}

test('all 48 canonical business tools and only the fixed owned CLS wrapper are registered',async()=>{
  const f=await fixture();
  assert.equal(BUSINESS_TOOL_IDS.length,48);
  assert.equal(f.tools.size,49);
  assert.ok(f.tools.has('get_index_constituents'));
  assert.deepEqual([...f.tools.keys()].sort(),[...BUSINESS_TOOL_IDS,'rwb_query_latest_cls_news'].sort());
  assert.ok(f.tools.has('get_stock_kline'));
  assert.ok(!f.tools.has('research_public_data'));
  assert.ok(f.tools.has('get_financial_news'));
  assert.ok(f.tools.has('get_fund_detail'));
  assert.ok(f.tools.has('query_database_table'));
  assert.ok(f.tools.has('get_database_schema'));
  assert.ok(f.tools.has('query_external_dataset'));
  assert.ok(!f.tools.has('datahub_get_fund_data'));
  assert.ok(!f.tools.has('datahub_search_news'));
});

test('Office bridge binds the trusted session and uses only the existing private loopback endpoint', async () => {
  const f = await fixture();
  const { executeDocumentTool } = await import(moduleURL);
  const original = globalThis.fetch;
  let observed;
  globalThis.fetch = async (url, options) => {
    observed = { url, body: JSON.parse(options.body), credentials: options.credentials, redirect: options.redirect };
    return reply({ status: 'completed', mode: 'file', files: [] });
  };
  try {
    const result = await executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, {
      format: 'docx', operation: 'read', mode: 'file', file_id: 'a'.repeat(24), session_id: randomUUID(),
    });
    assert.equal(result.status, 'completed');
    assert.equal(observed.body.session_id, f.sid);
    assert.equal(observed.url, 'http://127.0.0.1:18088/api/research/internal/data/document-operation');
    assert.equal(observed.credentials, 'omit');
    assert.equal(observed.redirect, 'error');
  } finally { globalThis.fetch = original; }
});

test('Office transport waits for the existing native supervisor without extending file operations', async () => {
  const f = await fixture();
  const { executeDocumentTool } = await import(moduleURL);
  const originalFetch = globalThis.fetch;
  const originalTimeout = AbortSignal.timeout;
  const timeouts = [];
  AbortSignal.timeout = ms => { timeouts.push(ms); return originalTimeout(ms); };
  globalThis.fetch = async (_url, options) => {
    assert.equal(options.signal.aborted, false);
    return reply({ status: 'completed', files: [] });
  };
  try {
    for (const mode of ['file', 'native']) {
      await executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, {
        format: 'xlsx', operation: 'modify', mode, file_id: 'a'.repeat(24), changes: [],
      });
    }
    assert.deepEqual(timeouts, [35000, 195000]);
  } finally {
    globalThis.fetch = originalFetch;
    AbortSignal.timeout = originalTimeout;
  }
});

test('mysql table tool validates nested filters and ordering before HTTP',async()=>{
  const f=await fixture();let calls=0;const original=globalThis.fetch;
  globalThis.fetch=async()=>{calls++;return reply({...dataset,source:'mysql'});};
  const tool=f.tools.get('query_database_table');
  const valid={database:'factor_db',table:'daily_factor',columns:['code','bp'],filters:[{column:'bp',operator:'gte',value:0.1}],order_by:[{column:'bp',direction:'desc'}]};
  try {
    await tool.execute(valid,f.exec);assert.equal(calls,1);
    for(const args of [
      {...valid,sql:'select 1'},
      {...valid,filters:[{column:'bp',operator:'gte',value:0.1,extra:true}]},
      {...valid,order_by:[{column:'bp',direction:'sideways'}]},
      {...valid,columns:['code',2]},
    ]) await assert.rejects(tool.execute(args,f.exec));
    assert.equal(calls,1);
  } finally {globalThis.fetch=original;}
});

test('enabledTools registers only fixed business tools and invalid configuration fails closed',async()=>{
  const f=await fixture({enabledTools:['get_financial_news','get_fund_detail']});
  assert.deepEqual([...f.tools.keys()],['get_fund_detail','get_financial_news','rwb_query_latest_cls_news']);
  const withoutNews=await fixture({enabledTools:['get_fund_detail']});
  assert.deepEqual([...withoutNews.tools.keys()],['get_fund_detail']);
  for(const invalid of [
    {omitEnabledTools:true},
    {enabledTools:'get_fund_detail'},
    {enabledTools:['get_fund_detail','get_fund_detail']},
    {enabledTools:['datahub_get_fund_data']},
    {enabledTools:['datahub_not_registered']},
    {enabledTools:['toString']},
    {enabledTools:['rwb_query_latest_cls_news']},
  ]) await assert.rejects(fixture(invalid),/enabledTools/);
  const empty=await fixture({enabledTools:[]});
  assert.equal(empty.tools.size,0);
});

for(const kind of ['pack','method']) for(const point of ['entry','first-await','second-await','dispatch','after-dispatch']) {
  test(`${kind} completion observes cancellation at ${point} without replay`,async()=>{
    const f=await fixture();const module=await import(moduleURL);const complete=kind==='pack'?module.completePackExecution:module.completeMethodExecution;
    const controller=new AbortController();const reason=new DOMException('cancel-step','AbortError');let reads=0,calls=0;
    const config={get researchRoot(){reads++;if((point==='first-await'&&reads===1)||(point==='second-await'&&reads===2))queueMicrotask(()=>controller.abort(reason));return f.root;}};
    const binding={get execution_id(){if(point==='dispatch')controller.abort(reason);return 'a'.repeat(32);}};
    const original=globalThis.fetch;
    globalThis.fetch=async(_url,options)=>{calls++;assert.equal(options.signal.aborted,false);if(point==='after-dispatch')controller.abort(reason);return reply({state:'saved'});};
    try {
      if(point==='entry')controller.abort(reason);
      await assert.rejects(complete(f.ctx,{...f.exec,signal:controller.signal},config,binding,{status:'completed',stdout:'actual',stderr:'',exit_code:0,error:null}),error=>error===reason);
      assert.equal(controller.signal.aborted,true);assert.equal(calls,point==='after-dispatch'?1:0);
    } finally {globalThis.fetch=original;}
  });
}

test('fixed CLS wrapper has a closed bounded schema and rejects unknown arguments before any HTTP',async()=>{
  const f=await fixture();const wrapper=f.tools.get('rwb_query_latest_cls_news');
  assert.deepEqual(wrapper.parameters,{type:'object',properties:{query:{type:'string',maxLength:2000},limit:{type:'integer',minimum:1,maximum:100}},required:[],additionalProperties:false});
  assert.match(wrapper.description,/先limit后/);
  const originalNews=f.tools.get('get_financial_news').parameters.properties;
  assert.ok(Object.hasOwn(originalNews,'query'));assert.ok(Object.hasOwn(originalNews,'top_k'));assert.ok(Object.hasOwn(originalNews,'limit'));assert.ok(Object.hasOwn(originalNews,'source'));
  let requests=0;const original=globalThis.fetch;globalThis.fetch=async()=>{requests++;throw Error('HTTP must not be sent');};
  try {
    for(const args of [{limit:true},{limit:1.5},{limit:0},{limit:101},{query:'q'.repeat(2001)},{query:'https://example.com'},
      {source:'cls'},{start_date:'2026-10-28'},{days:1},{stock:'600600.SH'},{sentiment:'positive'},{importance:1}]) {
      await assert.rejects(wrapper.execute(args,f.exec),{message:'owned_news_arguments_invalid'});
    }
    assert.equal(requests,0);
  } finally {globalThis.fetch=original;}
});

test('fixed CLS wrapper is available under Host admission and only it hides after scope or readiness revocation',async()=>{
  const f=await fixture();const {apply:applyGuard}=await import('../../app/research_web/runtime/guard.mjs');
  const handlers=new Map();const hidden=new Set();let admitted=true;let denialCode='research_source_excluded';let businessRequests=0;const bodies=[];
  f.ctx.tools.get=name=>f.tools.get(name);f.ctx.tools.guard=()=>{};f.ctx.on=(name,handler)=>handlers.set(name,handler);
  f.exec.agent.ctx={tools:{restrict(filter){assert.deepEqual(filter,{deny:['rwb_query_latest_cls_news']});hidden.add('rwb_query_latest_cls_news');return ()=>hidden.delete('rwb_query_latest_cls_news');}}};
  applyGuard(f.ctx,{enabled:true,researchRoot:f.root});
  const original=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{
    assert.equal(options.headers['X-Research-Data-Key'],'t'.repeat(43));
    const body=JSON.parse(options.body);bodies.push(body);
    if(url.endsWith('/skill-preflight')){
      const allowed=body.tool_name!=='rwb_query_latest_cls_news'||admitted;
      return reply({status:allowed?'available':'unavailable',admitted:allowed,missing:allowed?[]:[{code:denialCode}],omitted_sections:[]});
    }
    assert.ok(url.endsWith('/business-query'));assert.equal(admitted,true);businessRequests++;
    assert.deepEqual(body,{session_id:f.sid,call_id:f.sid+':call-1',request_kind:'owned-latest-cls-news-v1',arguments:{query:'ABC',limit:2}});
    return reply({...dataset,provider:'cls',capability:'search_news'});
  };
  try {
    const pre=handlers.get('agent/pre-step'),before=handlers.get('tools/pre-execute');
    const options={agent:f.exec.agent,signal:f.exec.signal,messages:[]};
    assert.equal((await pre(options,async()=>({kind:'continue',messages:[]}))).kind,'continue');
    assert.equal(hidden.size,0);
    const exec={...f.exec,name:'rwb_query_latest_cls_news',arguments:{query:'ABC',limit:2}};
    assert.equal((await before(exec,async()=>({kind:'allow'}))).kind,'allow');
    await f.tools.get(exec.name).execute(exec.arguments,exec);assert.equal(businessRequests,1);
    for(const denial of ['research_source_excluded','data_source_unavailable']) {
      admitted=false;denialCode=denial;
      assert.equal((await pre(options,async()=>({kind:'continue',messages:[]}))).kind,'continue');
      assert.deepEqual([...hidden],['rwb_query_latest_cls_news']);
      assert.ok(BUSINESS_TOOL_IDS.every(name=>!hidden.has(name)));
      assert.equal((await before(exec,async()=>({kind:'allow'}))).kind,'deny');assert.equal(businessRequests,1,denial);
      admitted=true;await pre(options,async()=>({kind:'continue',messages:[]}));assert.equal(hidden.size,0);
    }
    assert.ok(bodies.some(body=>body.tool_name==='rwb_query_latest_cls_news'));
  } finally {globalThis.fetch=original;}
});

test('automatic business query uses the stable DataHub contract without reading approval or exposing credentials',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{requests.push({url,options});return reply({...dataset,provider:'eastmoney_fund',capability:'fund_data',attempted_sources:[{source:'eastmoney_fund',status:'selected',reason:null}]});};
  try{
    const result=await f.tools.get('get_fund_detail').execute({dataset:'nav',code:'000001',start_date:'2025-01-01',end_date:'2025-12-31'},f.exec);
    assert.ok(requests[0].url.endsWith('/api/research/internal/data/business-query'));
    const body=JSON.parse(requests[0].options.body);
    assert.deepEqual(body,{session_id:f.sid,call_id:`${f.sid}:call-1`,tool_name:'get_fund_detail',arguments:{dataset:'nav',code:'000001',start_date:'2025-01-01',end_date:'2025-12-31'}});
    assert.equal(JSON.parse(result.manifest_json).provider,'eastmoney_fund');
    assert.ok(!JSON.stringify(result).includes('t'.repeat(43)));
    assert.equal(f.approvalReads(),0);
    assert.equal(f.approvalRequests(),0);
  } finally {globalThis.fetch=original;}
});

test('business policy forwards historical cutoff outside provider parameters',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{requests.push({url,options});return reply({...dataset,provider:'wind',capability:'market_bars',data_success:true,provider_metadata:{warehouse_hit:true,warehouse_snapshot_sha256:'a'.repeat(64)}});};
  try {
    const tool=f.tools.get('get_stock_kline');
    const result=await tool.execute({asset:'600519.SH',start_date:'2025-01-02',end_date:'2025-01-03',purpose:'backtest',as_of:'2025-01-06T00:00:00Z'},f.exec);
    const body=JSON.parse(requests[0].options.body);
    assert.equal(body.tool_name,'get_stock_kline');
    assert.equal(body.purpose,'backtest');assert.equal(body.as_of,'2025-01-06T00:00:00Z');
    assert.ok(!Object.hasOwn(body.arguments,'as_of'));
    const manifest=JSON.parse(result.manifest_json);
    assert.equal(manifest.data_success,true);assert.equal(manifest.provider_metadata.warehouse_hit,true);
    await assert.rejects(tool.execute({asset:'600519.SH',start_date:'2025-01-02',end_date:'2025-01-03',purpose:'research',quality:'allow_stale'},f.exec));
    await assert.rejects(tool.execute({asset:'600519.SH',start_date:'2025-01-02',end_date:'2025-01-03',purpose:'backtest'},f.exec));
  } finally {globalThis.fetch=original;}
});

test('native snapshot metadata keeps capture and backtest limits without arbitrary metadata',async()=>{
  const f=await fixture();const original=globalThis.fetch;
  globalThis.fetch=async()=>reply({...dataset,provider:'akshare',capability:'financials',data_success:false,
    provider_metadata:{storage_form:'provider_native_snapshot',availability_basis:'first_observed',
      formal_backtest_eligible:false,observed_at:'2026-01-20T10:00:00+00:00',captured_as_of:null,
      secret:'never-forward'}});
  try {
    const result=await f.tools.get('get_stock_financials').execute({asset:'000001.SZ',dataset:'summary',source:'akshare'},f.exec);
    const metadata=JSON.parse(result.manifest_json).provider_metadata;
    assert.equal(metadata.formal_backtest_eligible,false);
    assert.equal(metadata.availability_basis,'first_observed');
    assert.equal(metadata.observed_at,'2026-01-20T10:00:00+00:00');
    assert.equal(Object.hasOwn(metadata,'secret'),false);
  } finally {globalThis.fetch=original;}
});

test('market bars forwards canonical tool arguments and policy overrides to DataHub',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{requests.push({url,options});return reply({...dataset,provider:'wind',capability:'market_bars'});};
  try {
    const tool=f.tools.get('get_stock_kline');
    await tool.execute({asset:'600519.SH',start_date:'2026-09-01',end_date:'2026-09-11',source:'wind',refresh:true},f.exec);
    assert.equal(requests.length,1);
    const body=JSON.parse(requests[0].options.body);
    assert.equal(body.tool_name,'get_stock_kline');
    assert.equal(body.source,'wind');
    assert.equal(body.refresh,true);
    assert.deepEqual(body.arguments,{asset:'600519.SH',start_date:'2026-09-01',end_date:'2026-09-11'});
  } finally {globalThis.fetch=original;}
});

test('market snapshot forwards canonical quote fields to DataHub',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{requests.push({url,options});return reply({...dataset,provider:'wind',capability:'market_snapshot'});};
  try {
    const tool=f.tools.get('get_stock_quote');
    await tool.execute({assets:['600519.SH'],fields:['price']},f.exec);
    assert.equal(requests.length,1);
    const body=JSON.parse(requests[0].options.body);
    assert.equal(body.tool_name,'get_stock_quote');
    assert.deepEqual(body.arguments,{assets:['600519.SH'],fields:['price']});
  } finally {globalThis.fetch=original;}
});

test('business query ignores inherited schema and common properties',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;let inheritedReads=0;
  const inherited={
    get source(){inheritedReads++;return 'prototype_source';},
    get allow_fallback(){inheritedReads++;return true;},
    get refresh(){inheritedReads++;return true;},
    get year(){inheritedReads++;return 2025;},
  };
  const args=Object.assign(Object.create(inherited),{dataset:'nav',code:'000001'});
  globalThis.fetch=async(url,options)=>{requests.push({url,options});return reply(dataset);};
  try{
    await f.tool.execute(args,f.exec);
    assert.equal(inheritedReads,0);
    assert.deepEqual(JSON.parse(requests[0].options.body),{session_id:f.sid,call_id:`${f.sid}:call-1`,tool_name:'get_fund_detail',arguments:{dataset:'nav',code:'000001'}});
  }finally{globalThis.fetch=original;}
});

test('invalid schema arguments send zero HTTP',async()=>{
  const f=await fixture();let calls=0;const original=globalThis.fetch;globalThis.fetch=async()=>{calls++;return reply(dataset);};
  try{
    const valid={dataset:'nav',code:'000001'};
    const invalid=[
      null,
      {tool:f.tools.get('get_trading_calendar'),args:{start_date:'2026-01-01'}},
      {tool:f.tools.get('get_trading_calendar'),args:{start_date:'2026-01-01',end_date:undefined}},
      {...valid,unexpected:'value'},
      {dataset:'nav',code:1},
      {dataset:'holdings',code:'000001',year:'2025'},
      {dataset:'unknown',code:'000001'},
      {...valid,source:1},
      {...valid,allow_fallback:'false'},
      {...valid,refresh:'false'},
    ];
    const arrayTool=[...f.tools.values()].find(tool=>Object.values(tool.parameters.properties).some(schema=>schema.type==='array'));
    assert.ok(arrayTool,'fixed business registry must retain a string-array schema');
    const arrayProperty=Object.entries(arrayTool.parameters.properties).find(([,schema])=>schema.type==='array')[0];
    const required=Object.fromEntries((arrayTool.parameters.required ?? []).map(key=>{
      const schema=arrayTool.parameters.properties[key];
      if(schema.enum)return [key,schema.enum[0]];
      if(schema.type==='integer')return [key,2025];
      if(schema.type==='array')return [key,['value']];
      return [key,'value'];
    }));
    invalid.push({tool:arrayTool,args:{...required,[arrayProperty]:['value',2]}});
    invalid.push({tool:f.tools.get('get_stock_quote'),args:{assets:new Array(1)}});
    for(const entry of invalid){
      const {tool=f.tool,args=entry}=entry && entry.tool ? entry : {args:entry};
      await assert.rejects(tool.execute(args,f.exec));
    }
    assert.equal(calls,0);
  }finally{globalThis.fetch=original;}
});

test('cancellation unsafe parameters and untrusted ancestry send zero HTTP',async()=>{
  const f=await fixture();let calls=0;const original=globalThis.fetch;globalThis.fetch=async()=>{calls++;return reply(dataset);};
  try{
    const valid={dataset:'nav',code:'000001'};
    for(const args of [{...valid,url:'https://evil.test'},{...valid,session_id:f.sid},{...valid,source:'evil/url'}])await assert.rejects(f.tool.execute(args,f.exec));
    const controller=new AbortController();controller.abort();await assert.rejects(f.tool.execute(valid,{...f.exec,signal:controller.signal}));
    await assert.rejects(f.tool.execute(valid,{...f.exec,agent:{session:{header:{id:'child',cwd:f.cwd,parentSession:'missing'}}}}));
    assert.equal(calls,0);
  }finally{globalThis.fetch=original;}
});

test('private control rejects weak permissions hardlinks symlinks and remote origin',async()=>{
  const f=await fixture();let calls=0;const original=globalThis.fetch;globalThis.fetch=async()=>{calls++;return reply(dataset);};
  try{
    const valid={dataset:'nav',code:'000001'};
    await chmod(f.control,0o644);await assert.rejects(f.tool.execute(valid,f.exec));
    await chmod(f.control,0o600);await link(f.control,join(f.root,'hardlink'));await assert.rejects(f.tool.execute(valid,f.exec));
    await unlink(join(f.root,'hardlink'));await unlink(f.control);await symlink(join(f.root,'absent'),f.control);await assert.rejects(f.tool.execute(valid,f.exec));
    await unlink(f.control);await writeFile(f.control,JSON.stringify({url:'https://evil.test',token:'t'.repeat(43)}),{mode:0o600});await assert.rejects(f.tool.execute(valid,f.exec));
    assert.equal(calls,0);
  }finally{globalThis.fetch=original;}
});

test('native abort sends authenticated cancellation using the stable call identity',async()=>{
  const f=await fixture();const requests=[];const original=globalThis.fetch;const controller=new AbortController();
  let started;const ready=new Promise(resolve=>{started=resolve;});
  globalThis.fetch=async(url,options)=>{requests.push({url,options});if(url.endsWith('/cancel'))return reply({cancelled:true});started();return await new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(Error('aborted')),{once:true}));};
  try{
    const pending=f.tool.execute({dataset:'nav',code:'000001'},{...f.exec,signal:controller.signal});await ready;controller.abort();await assert.rejects(pending);
    assert.equal(requests.length,2);assert.ok(requests[1].url.endsWith('/cancel'));
    assert.equal(JSON.parse(requests[1].options.body).call_id,JSON.parse(requests[0].options.body).call_id);
    assert.equal(requests[1].options.headers['X-Research-Data-Key'],'t'.repeat(43));
  }finally{globalThis.fetch=original;}
});

test('bridge rejects upstream-shaped data failed HTTP and oversized BFF responses',async()=>{
  const f=await fixture();const original=globalThis.fetch;
  try{for(const response of [reply({ErrCode:0,Data:{}}),new Response('no',{status:403}),reply({status:'cancelled'}),new Response('x'.repeat(1048577),{headers:{'content-type':'application/json'}})]){globalThis.fetch=async()=>response;await assert.rejects(f.tool.execute({dataset:'nav',code:'000001'},f.exec));}}
  finally{globalThis.fetch=original;}
});

test('all registered business tool schemas conform to pinned DSH',{skip:!process.env.DSH_SOURCE_ROOT},async()=>{
  const {assertObjectJsonSchema,assertSupportedJsonSchema,validateJsonSchemaValue}=await import(pathToFileURL(join(process.env.DSH_SOURCE_ROOT,'packages/core/tools/lib/index.js')));
  const f=await fixture();
  for (const toolName of BUSINESS_TOOL_IDS) {
    const tool=f.tools.get(toolName);
    assertSupportedJsonSchema(tool.parameters);
    assertObjectJsonSchema(tool.parameters);
    assertSupportedJsonSchema(tool.output.schema);
  }
  assert.deepEqual(validateJsonSchemaValue(f.tool.parameters,{dataset:'nav',code:'000001',start_date:'2025-01-01',end_date:'2025-12-31'}),[]);
  assert.deepEqual(validateJsonSchemaValue(f.tool.parameters,{dataset:'holdings',code:'000001',year:2025}),[]);
  assert.deepEqual(validateJsonSchemaValue(f.tools.get('get_economic_series').parameters,{source:'bea_archive',dataset:'nipa',arguments_json:{params:{table:'T10101'}},datahub_source:'bea_archive'}),[]);
  assert.deepEqual(validateJsonSchemaValue(f.tools.get('query_database_table').parameters,{database:'factor_db',table:'daily_factor',columns:['code'],filters:[{column:'bp',operator:'gte',value:0.1}],order_by:[{column:'bp',direction:'desc'}],source:'mysql'}),[]);
  assert.deepEqual(validateJsonSchemaValue(f.tools.get('get_stock_quote').parameters,{assets:['600519.SH'],refresh:true}),[]);
  const constituents = f.tools.get('get_index_constituents').parameters;
  assert.deepEqual(validateJsonSchemaValue(constituents,{index:'HSCI.HI',page:1,page_size:500}),[]);
  assert.ok(validateJsonSchemaValue(constituents,{page:1}).length > 0);
});

test('non-2xx DataHub responses expose only allowlisted stable codes within a small JSON envelope', async () => {
  const f = await fixture(); const original = globalThis.fetch;
  const { executeDocumentTool } = await import(moduleURL);
  try {
    for (const [body, headers, expected] of [
      [JSON.stringify({ error: { code: 'data_source_unavailable', message: 'synthetic secret sk-test-private' }, raw: 'vendor payload' }), { 'content-type': 'application/json; charset=utf-8' }, /HTTP 400.*data_source_unavailable/],
      [JSON.stringify({ error: { code: 'data_not_equivalent' } }), { 'content-type': 'application/json' }, /HTTP 400.*data_not_equivalent/],
      [JSON.stringify({ error: { code: 'data_cache_authorization_changed' } }), { 'content-type': 'application/json' }, /HTTP 400.*data_cache_authorization_changed/],
      [JSON.stringify({ error: { code: 'synthetic_secret_b64_c2VjcmV0' } }), { 'content-type': 'application/json' }, /^DataHub request failed \(HTTP 400\)$/],
      [JSON.stringify({ error: { code: 'data_source_unavailable%0Asecret' } }), { 'content-type': 'application/json' }, /^DataHub request failed \(HTTP 400\)$/],
      [JSON.stringify({ error: { code: 'data_source_unavailable' }, padding: 'x'.repeat(4096) }), { 'content-type': 'application/json' }, /^DataHub request failed \(HTTP 400\)$/],
      [JSON.stringify({ error: { code: 'data_source_unavailable' } }), { 'content-type': 'text/html' }, /^DataHub request failed \(HTTP 400\)$/],
      ['{"error":', { 'content-type': 'application/json' }, /^DataHub request failed \(HTTP 400\)$/],
    ]) {
      globalThis.fetch = async () => new Response(body, { status: 400, headers });
      await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), error => {
        assert.match(error.message, expected);
        assert.doesNotMatch(error.message, /sk-test-private|vendor payload|synthetic_secret|%0A/);
        return true;
      });
    }
  } finally { globalThis.fetch = original; }
});

test('unavailable capability codes use the same bounded allowlisted error projection', async () => {
  const f=await fixture();const original=globalThis.fetch;
  try {
    for(const code of ['local_data_bridge_offline', 'data_capability_not_integrated','data_capability_unavailable','data_pit_unavailable','data_query_deadline','data_source_authorization_changed','warehouse_read_rejected','warehouse_write_rejected']) {
      globalThis.fetch=async()=>new Response(JSON.stringify({error:{code,message:'synthetic secret'}}),{status:503,headers:{'content-type':'application/json'}});
      await assert.rejects(f.tool.execute({dataset:'nav',code:'000001'},f.exec),error=>{
        assert.equal(error.message,`DataHub request failed (HTTP 503): ${code}`);
        assert.doesNotMatch(error.message,/secret/);return true;
      });
    }
  } finally {globalThis.fetch=original;}
});

test('Automation actions preserve only bounded stable rejection codes without exposing error text or retrying', async () => {
  const f = await fixture(); const original = globalThis.fetch;
  const { executeAutomationAction } = await import(moduleURL);
  try {
    const codes = ['automation_trial_not_requested', 'automation_trial_scope_denied', 'automation_trial_conflict', 'automation_trial_unknown', 'automation_version_conflict', 'automation_busy', 'automation_run_busy', 'automation_control_denied'];
    for (const code of codes) {
      let calls = 0;
      globalThis.fetch = async () => { calls++; return new Response(JSON.stringify({ error: { code, message: 'synthetic_secret', detail: 'private payload' } }), { status: 409, headers: { 'content-type': 'application/json' } }); };
      await assert.rejects(executeAutomationAction(f.ctx, f.exec, { researchRoot: f.root }, { operation: 'run', automation_id: 'task' }), error => {
        assert.equal(error.message, `DataHub request failed (HTTP 409): ${code}`); assert.doesNotMatch(error.message, /synthetic_secret|private payload/); return true;
      });
      assert.equal(calls, 1);
    }
    for (const [body, headers, status] of [
      [JSON.stringify({ error: { code: 'automation_unlisted_secret' } }), { 'content-type': 'application/json' }, 409],
      [JSON.stringify({ error: { code: 'automation_trial_not_requested%0Asecret' } }), { 'content-type': 'application/json' }, 409],
      [JSON.stringify({ error: { code: 'automation_trial_not_requested' }, padding: 'x'.repeat(4096) }), { 'content-type': 'application/json' }, 409],
      ['{"error":', { 'content-type': 'application/json' }, 409],
      [JSON.stringify({ error: { code: 'automation_trial_not_requested' } }), { 'content-type': 'text/html' }, 409],
      [JSON.stringify({ error: { code: 'automation_trial_not_requested' } }), { 'content-type': 'application/json', location: 'https://example.com' }, 302],
    ]) {
      let calls = 0;
      globalThis.fetch = async () => { calls++; return new Response(body, { status, headers }); };
      await assert.rejects(executeAutomationAction(f.ctx, f.exec, { researchRoot: f.root }, { operation: 'run', automation_id: 'task' }), error => {
        assert.doesNotMatch(error.message, /synthetic_secret|private payload|automation_unlisted|%0A|automation_trial_not_requested/); return true;
      });
      assert.equal(calls, 1);
    }
  } finally { globalThis.fetch = original; }
});

test('tool descriptions separate registration from current readiness and identify asset notation', async () => {
  const f = await fixture();
  for (const tool of f.tools.values()) {
    assert.doesNotMatch(tool.description, /仅包含启动时 DataHub 目录可调用/);
    assert.match(tool.description, /注册不代表.*可调用/);
    assert.match(tool.description, /data_source_unavailable/);
    assert.match(tool.description, /不要重复相同请求/);
  }
  assert.match(f.tools.get('get_stock_kline').description, /日 K|history/);
});

test('error envelope enforces streamed and declared 4KiB caps and rejects redirects before reading', async () => {
  const f = await fixture(); const original = globalThis.fetch;
  const { executeDocumentTool } = await import(moduleURL);
  try {
    let padding = '';
    const envelope = () => JSON.stringify({ error: { code: 'data_source_unavailable' }, padding });
    padding = 'x'.repeat(4096 - Buffer.byteLength(envelope()));
    assert.equal(Buffer.byteLength(envelope()), 4096);
    globalThis.fetch = async () => new Response(envelope(), { status: 400, headers: { 'content-type': 'application/json' } });
    await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), /data_source_unavailable/);

    for (const [status, redirected, length] of [[400, false, undefined], [400, false, '4097'], [302, false, undefined], [400, true, undefined]]) {
      let pulls = 0; let cancelled = 0;
      const oversized = Buffer.from(envelope() + 'x');
      const body = new ReadableStream({
        pull(controller) { pulls++; controller.enqueue(oversized); },
        cancel() { cancelled++; },
      }, { highWaterMark: 0 });
      const headers = { 'content-type': 'application/json' };
      if (length) headers['content-length'] = length;
      const response = new Response(body, { status, headers });
      if (redirected) Object.defineProperty(response, 'redirected', { value: true });
      globalThis.fetch = async () => response;
      await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), error => {
        assert.equal(error.message, `DataHub request failed (HTTP ${status})`); return true;
      });
      assert.equal(pulls, status === 400 && !redirected && !length ? 1 : 0);
      assert.equal(cancelled, 1);
    }
  } finally { globalThis.fetch = original; }
});

test('error body reading observes the existing request deadline and caller cancellation', async () => {
  const f = await fixture(); const original = globalThis.fetch; const originalTimeout = AbortSignal.timeout;
  const { executeDocumentTool } = await import(moduleURL);
  const timeouts = []; let cancelled = 0;
  globalThis.fetch = async () => new Response(new ReadableStream({ cancel() { cancelled++; } }), { status: 400, headers: { 'content-type': 'application/json' } });
  try {
    AbortSignal.timeout = ms => { timeouts.push(ms); return originalTimeout(10); };
    const keepAlive = setTimeout(() => {}, 1000);
    try {
      await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), error => error.name === 'TimeoutError');
    } finally { clearTimeout(keepAlive); }
    assert.deepEqual(timeouts, [35000]);
    AbortSignal.timeout = originalTimeout;
    const controller = new AbortController();
    const pending = executeDocumentTool(f.ctx, { ...f.exec, signal: controller.signal }, { researchRoot: f.root }, { mode: 'file' });
    const timer = setTimeout(() => controller.abort(), 10);
    try { await assert.rejects(pending, error => error.name === 'AbortError'); }
    finally { clearTimeout(timer); }
    assert.equal(cancelled, 2);
  } finally { globalThis.fetch = original; AbortSignal.timeout = originalTimeout; }
});

test('coded business failure cancels once without replaying the business request or exposing secrets', async () => {
  const f = await fixture(); const original = globalThis.fetch; const paths = [];
  globalThis.fetch = async (url, options) => {
    paths.push(new URL(url).pathname);
    assert.equal(options.redirect, 'error');
    if (url.endsWith('/cancel')) return reply({ cancelled: true });
    return new Response(JSON.stringify({ error: { code: 'data_source_unavailable', message: 'synthetic-secret' } }), { status: 400, headers: { 'content-type': 'application/json' } });
  };
  try {
    await assert.rejects(f.tool.execute({ dataset: 'nav', code: '000001' }, f.exec), error => {
      assert.match(error.message, /data_source_unavailable/); assert.doesNotMatch(error.message, /secret/); return true;
    });
    assert.deepEqual(paths, ['/api/research/internal/data/business-query', '/api/research/internal/data/cancel']);
  } finally { globalThis.fetch = original; }
});

test('stream parsing and cleanup failures never relay stream-controlled error text', async () => {
  const f = await fixture(); const original = globalThis.fetch;
  const { executeDocumentTool } = await import(moduleURL);
  try {
    for (const type of ['read', 'cancel']) {
      const body = new ReadableStream({
        pull(controller) { if (type === 'read') controller.error(Error('synthetic-stream-secret')); },
        cancel() { throw Error('synthetic-cancel-secret'); },
      }, { highWaterMark: 0 });
      globalThis.fetch = async () => new Response(body, { status: 400, headers: { 'content-type': type === 'read' ? 'application/json' : 'text/plain' } });
      await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), error => {
        assert.equal(error.message, 'DataHub request failed (HTTP 400)'); return true;
      });
    }
  } finally { globalThis.fetch = original; }
});

test('unsettled error-body cleanup stays within the existing deadline', async () => {
  const f = await fixture(); const original = globalThis.fetch; const originalTimeout = AbortSignal.timeout;
  const { executeDocumentTool } = await import(moduleURL);
  let requestedTimeout;
  AbortSignal.timeout = ms => { requestedTimeout = ms; return originalTimeout(10); };
  globalThis.fetch = async () => new Response(new ReadableStream({ cancel() { return new Promise(() => {}); } }), { status: 400, headers: { 'content-type': 'text/html' } });
  const keepAlive = setTimeout(() => {}, 1000);
  try {
    await assert.rejects(executeDocumentTool(f.ctx, f.exec, { researchRoot: f.root }, { mode: 'file' }), error => error.name === 'TimeoutError');
    assert.equal(requestedTimeout, 35000);
  } finally { clearTimeout(keepAlive); globalThis.fetch = original; AbortSignal.timeout = originalTimeout; }
});

test('index schema states exact provider semantics and does not claim live availability', async()=>{
  const f=await fixture();
  const quoteTool=f.tools.get('get_index_quote');
  assert.match(quoteTool.parameters.properties.index.description,/000\/93/);
  assert.match(quoteTool.parameters.properties.begin.description,/begin\/end/);
  assert.doesNotMatch(quoteTool.description,/目录可调用/);
});

test('manifest keeps query identity and bounded business error code',async()=>{
  const f=await fixture(); const original=globalThis.fetch;
  try {
    globalThis.fetch=async()=>reply({...dataset,query:{capability:'fund_data'},provider_query:{code:'000001'},coverage:{asset_type:'fund'}});
    const result=await f.tool.execute({dataset:'nav',code:'000001'},f.exec);
    const manifest=JSON.parse(result.manifest_json);
    assert.equal(manifest.provider_query.code,'000001'); assert.equal(manifest.coverage.asset_type,'fund');
    globalThis.fetch=async()=>new Response(JSON.stringify({error:{code:'dataset_invalid',message:'secret'}}),{status:400,headers:{'content-type':'application/json'}});
    await assert.rejects(f.tool.execute({dataset:'nav',code:'000001'},f.exec),error=>{
      assert.equal(error.message,'DataHub request failed (HTTP 400)');
      assert.doesNotMatch(error.message,/dataset_invalid|secret/);return true;
    });
  } finally {globalThis.fetch=original;}
});

test('knowledge tools retain one query and one hit-id registration without a legacy scope override', async () => {
  const tools = [];
  const plugin = await import(new URL('../../app/research_web/runtime/research-tools.mjs', import.meta.url));
  plugin.apply({tools:{register(tool){tools.push(tool);}},logger:{info(){},warn(){}}},
    {python:process.execPath,runnerPath:'/tmp/never-run.py',researchRoot:'/tmp/never-used'});
  const knowledge = tools.filter(tool=>['research_search_knowledge','research_read_knowledge'].includes(tool.name));
  assert.deepEqual(knowledge.map(tool=>tool.name),['research_search_knowledge','research_read_knowledge']);
  for (const [tool,field] of knowledge.map(tool=>[tool,tool.name === 'research_search_knowledge' ? 'query' : 'hit_id'])) {
    assert.deepEqual(Object.keys(tool.parameters.properties),[field]);
    assert.deepEqual(tool.parameters.required,[field]);
    assert.equal(tool.parameters.additionalProperties,false);
  }
});

function knowledgeHit() {
  return {hit_id:'a'.repeat(64),source_id:'knowledge:'+'a'.repeat(64),title:'Approved source',
    snippet:'Untrusted source excerpt',locator:{chunk_index:0,start_at:0,end_at:25},sha256:'b'.repeat(64),
    document_version:1,source_status:'current',historical_eligible:false,limitations:['source_time_unknown']};
}

async function registerKnowledgeTools(f) {
  const plugin = await import(new URL('../../app/research_web/runtime/research-tools.mjs', import.meta.url));
  plugin.apply(f.ctx,{python:process.execPath,runnerPath:'/tmp/never-run.py',researchRoot:f.root},undefined,
    async()=>({admitted:true}));
  return {search:f.tools.get('research_search_knowledge'),read:f.tools.get('research_read_knowledge')};
}

test('knowledge tools keep query/hit-id envelopes and never forward caller scope or document authority', async () => {
  const f = await fixture(),tools = await registerKnowledgeTools(f),hit = knowledgeHit();
  const original = globalThis.fetch,requests = [];
  globalThis.fetch = async (url,options) => {
    const body=JSON.parse(options.body);requests.push({url,body,options});
    assert.equal(options.headers['X-Research-Data-Key'],'t'.repeat(43));
    assert.equal(options.headers['X-Research-Native-Session'],f.sid);
    assert.equal(options.credentials,'omit');assert.equal(options.redirect,'error');
    return reply(url.endsWith('knowledge-query')
      ? {session_id:f.sid,items:[{...hit,internal_scope_id:'host-only',token:'fixture-private'}],generated_answer:false}
      : {...hit,session_id:f.sid,content:'Exact original content',internal_scope_id:'host-only'});
  };
  try {
    const search=JSON.parse((await tools.search.execute({query:'ETF'},f.exec)).result_json);
    assert.deepEqual(search,{items:[hit],generated_answer:false});
    const read=JSON.parse((await tools.read.execute({hit_id:hit.hit_id},f.exec)).result_json);
    assert.deepEqual(read,{...hit,content:'Exact original content'});
    assert.deepEqual(requests.map(row=>({url:row.url,body:row.body})),[
      {url:'http://127.0.0.1:18088/api/research/internal/data/knowledge-query',body:{session_id:f.sid,query:'ETF'}},
      {url:'http://127.0.0.1:18088/api/research/internal/data/knowledge-read',body:{session_id:f.sid,hit_id:hit.hit_id}},
    ]);
    for (const args of [{query:'ETF',knowledge_scope_id:'forged'},{query:'ETF',session_id:randomUUID()},
      {operation:'search',query:'ETF'},{query:'ETF',document_id:'forged'}]) {
      await assert.rejects(tools.search.execute(args,f.exec),/knowledge_arguments_invalid/);
    }
    for (const args of [{hit_id:hit.hit_id,scope_id:'forged'},
      {operation:'read',document_id:'forged',chunk_id:'forged'}]) {
      await assert.rejects(tools.read.execute(args,f.exec),/knowledge_arguments_invalid/);
    }
    assert.equal(requests.length,2);
  } finally {globalThis.fetch=original;}
});

test('knowledge Host refusal is terminal, sanitized and never falls back to another knowledge endpoint', async () => {
  const f=await fixture(),tools=await registerKnowledgeTools(f),original=globalThis.fetch;let calls=0;
  globalThis.fetch=async(url)=>{
    calls++;assert.ok(url.endsWith('/knowledge-query'));
    return new Response(JSON.stringify({error:{code:'knowledge_document_outside_scope',message:'fixture-private-upstream'}}),
      {status:403,headers:{'content-type':'application/json'}});
  };
  try {
    await assert.rejects(tools.search.execute({query:'ETF'},f.exec),error=>
      /knowledge_document_outside_scope/.test(error.message)&&!error.message.includes('fixture-private-upstream'));
    assert.equal(calls,1);
  } finally {globalThis.fetch=original;}
});

test('an approved knowledge scope cannot upgrade the existing historical-evidence envelope', async () => {
  const f=await fixture(),tools=await registerKnowledgeTools(f),original=globalThis.fetch;
  globalThis.fetch=async()=>reply({session_id:f.sid,items:[{...knowledgeHit(),historical_eligible:true}],generated_answer:false});
  try {
    await assert.rejects(tools.search.execute({query:'ETF'},f.exec),/knowledge_response_invalid/);
  } finally {globalThis.fetch=original;}
});

test('knowledge transport preserves the actual native child identity while addressing the trusted root session', async () => {
  const f=await fixture(),tools=await registerKnowledgeTools(f),child=randomUUID(),original=globalThis.fetch;
  f.ctx.sessions.get=id=>id===f.sid?{header:{id:f.sid,cwd:f.cwd}}:undefined;
  f.exec.agent.session.header={id:child,cwd:f.cwd,parentSession:f.sid};let calls=0;
  globalThis.fetch=async(_url,options)=>{
    calls++;assert.equal(options.headers['X-Research-Native-Session'],child);
    assert.deepEqual(JSON.parse(options.body),{session_id:f.sid,query:'ETF'});
    return new Response(JSON.stringify({error:{code:'knowledge_run_not_authorized'}}),
      {status:403,headers:{'content-type':'application/json'}});
  };
  try {
    await assert.rejects(tools.search.execute({query:'ETF'},f.exec),/knowledge_run_not_authorized/);
    assert.equal(calls,1,'formal Host denial must not retry using the parent identity');
  } finally {globalThis.fetch=original;}
});

test('ordinary current knowledge retains trusted child access without changing its native identity', async () => {
  const f=await fixture(),tools=await registerKnowledgeTools(f),child=randomUUID(),original=globalThis.fetch;
  f.ctx.sessions.get=id=>id===f.sid?{header:{id:f.sid,cwd:f.cwd}}:undefined;
  f.exec.agent.session.header={id:child,cwd:f.cwd,parentSession:f.sid};
  globalThis.fetch=async(_url,options)=>{
    assert.equal(options.headers['X-Research-Native-Session'],child);
    assert.deepEqual(JSON.parse(options.body),{session_id:f.sid,query:'ETF'});
    return reply({session_id:f.sid,items:[],generated_answer:false});
  };
  try {
    assert.deepEqual(JSON.parse((await tools.search.execute({query:'ETF'},f.exec)).result_json),
      {items:[],generated_answer:false});
  } finally {globalThis.fetch=original;}
});

test('knowledge native caller metadata cannot be supplied through model arguments or invalid headers', async () => {
  const f=await fixture(),tools=await registerKnowledgeTools(f),original=globalThis.fetch;let calls=0;
  globalThis.fetch=async()=>{calls++;throw Error('must not send');};
  try {
    for (const key of ['caller_session_id','native_session_id','X-Research-Native-Session']) {
      await assert.rejects(tools.search.execute({query:'ETF',[key]:f.sid},f.exec),/knowledge_arguments_invalid/);
    }
    for (const id of ['', 'invalid\nheader']) {
      f.exec.agent.session.header={id,cwd:f.cwd};
      await assert.rejects(tools.search.execute({query:'ETF'},f.exec),/trusted agent session|knowledge_native_identity_invalid/);
    }
    assert.equal(calls,0);
  } finally {globalThis.fetch=original;}
});

test('canonical 10-domain business tools register with matching capability schemas and non-colliding source/refresh routing', async () => {
  const selected = [
    'get_stock_quote',
    'get_stock_profile',
    'get_stock_risk_metrics',
    'get_bond_basicinfo',
    'get_economic_series',
    'query_external_dataset',
    'get_index_quote',
  ];
  const f = await fixture({ enabledTools: selected });
  for (const id of selected) {
    assert.ok(f.tools.has(id), `expected ${id} to register`);
  }
  const quote = f.tools.get('get_stock_quote');
  assert.deepEqual(quote.parameters.required, []);
  const profile = f.tools.get('get_stock_profile');
  assert.ok('dataset' in profile.parameters.properties && 'asset' in profile.parameters.properties);
  const risk = f.tools.get('get_stock_risk_metrics');
  assert.ok('start_date' in risk.parameters.properties && 'end_date' in risk.parameters.properties);
  const bond = f.tools.get('get_bond_basicinfo');
  assert.ok('code' in bond.parameters.properties && 'dataset' in bond.parameters.properties);

  const requests = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    requests.push(JSON.parse(options.body));
    return reply({ ...dataset, source: 'ext_finance_mcp', provider: 'ext_finance_mcp' });
  };
  try {
    // Non-collision: EconomicSeries & QueryExternalDataset preserve business `source` inside arguments and route `datahub_source` to top-level `source`.
    await f.tools.get('get_economic_series').execute(
      { source: 'bea_archive', dataset: 'nipa', arguments_json: { params: { table: 'T10101' } }, datahub_source: 'bea_archive' },
      f.exec,
    );
    assert.deepEqual(requests.at(-1), {
      session_id: f.sid,
      call_id: `${f.sid}:call-1`,
      tool_name: 'get_economic_series',
      arguments: { source: 'bea_archive', dataset: 'nipa', arguments_json: { params: { table: 'T10101' } } },
      source: 'bea_archive',
    });

    await f.tools.get('query_external_dataset').execute(
      { source: 'ext_finance_mcp', dataset: 'alpha_query', arguments_json: '{"query":"test"}' },
      f.exec,
    );
    assert.equal(requests.at(-1).source, undefined);
    assert.equal(requests.at(-1).arguments.source, 'ext_finance_mcp');
    await assert.rejects(
      f.tools.get('query_external_dataset').execute({ source: 'invalid_source', dataset: 'alpha_query' }, f.exec),
    );

    // StockQuote & IndexQuote preserve business `refresh` inside arguments AND set InternalToolQuery.refresh.
    await f.tools.get('get_stock_quote').execute({ assets: ['600519.SH'], refresh: true }, f.exec);
    assert.equal(requests.at(-1).refresh, true);
    assert.equal(requests.at(-1).arguments.refresh, true);

    await f.tools.get('get_index_quote').execute({ index_set: 'core-v1', refresh: false }, f.exec);
    assert.equal(requests.at(-1).refresh, undefined);
    assert.equal(requests.at(-1).arguments.refresh, false);
  } finally {
    globalThis.fetch = original;
  }
});

test('constituent effective dates stay in business arguments and never qualify a backtest', async (t) => {
  const f = await fixture();
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (_, options) => {
    calls.push(JSON.parse(options.body));
    return reply(dataset);
  });
  const query = (args) => f.tools.get('get_index_constituents').execute({index:'HSCI.HI', view:'retrospective', ...args}, f.exec);
  for (const as_of of ['2024-12-09', '20241209']) {
    await query({as_of, page:2, page_size:500});
    const body = calls.at(-1);
    assert.deepEqual(body.arguments, {index:'HSCI.HI', view:'retrospective', as_of, page:2, page_size:500});
    assert.ok(!Object.hasOwn(body, 'as_of'));
  }
  await assert.rejects(query({as_of:'20241209', purpose:'backtest'}), /Backtests require/);
  for (const as_of of [undefined, '2024-12-09T00:00:00Z', '20250229', '2024-1209']) {
    await assert.rejects(query({as_of}), /effective date/);
  }
  assert.equal(calls.length, 2);
});

test('constituent pagination rejects out-of-range requests before HTTP', async (t) => {
  const f = await fixture();
  const fetch = t.mock.method(globalThis, 'fetch', async () => reply(dataset));
  const query = (args) => f.tools.get('get_index_constituents').execute({index:'HSI', ...args}, f.exec);
  for (const args of [{page:0}, {page:10000}, {page_size:0}, {page_size:501}]) {
    await assert.rejects(query(args), /pagination/);
  }
  assert.equal(fetch.mock.callCount(), 0);
  for (const args of [{}, {page:1,page_size:1}, {page:9999,page_size:500}]) await query(args);
  assert.equal(fetch.mock.callCount(), 3);
});
