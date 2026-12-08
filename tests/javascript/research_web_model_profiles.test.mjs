import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createModelSettings,
  matchingModelProviders,
  renderModelProfileList,
  renderModelProfileForm,
  renderModelProviderPicker,
  renderModelProviderChoices,
} from '../../app/research_web/ui/model-settings.mjs';
import {createAPI} from '../../app/research_web/ui/core.mjs';

test('provider directory searches names/domains and filters without making up providers',()=>{
 assert.equal(matchingModelProviders().length,2);
 assert.equal(matchingModelProviders('deepseek.com')[0].id,'deepseek-official');
 assert.equal(matchingModelProviders('本机','custom')[0].id,'openai-compatible');
 assert.deepEqual(matchingModelProviders('本机','official'),[]);
 assert.deepEqual(matchingModelProviders('unknown'),[]);
});
test('provider cards escape names, include brand icon and preserve uncertain truth',()=>{
 const html=renderModelProfileList({runtime:{owned_runtime:true,connected:true},items:[{id:'a'.repeat(32),name:'<script>canary</script>',provider:'deepseek-official',model:'deepseek-flash',active:true,uncertain:true}]});
 assert.match(html,/assets\/providers\/deepseek.svg/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);assert.match(html,/提交结果未知/);assert.match(html,/使用中/);assert.match(html,/生成验证 · 未测试/);
});
test('editor keeps key out of markup and disables hidden protocol fields',()=>{
 const html=renderModelProfileForm({item:{provider:'deepseek-official',model:'deepseek-flash',name:'One',api_key:'synthetic-secret-canary'},runtime:{owned_runtime:true}});
 assert.doesNotMatch(html,/synthetic-secret-canary/);assert.match(html,/id="api-key"[^>]*type="password"/);assert.doesNotMatch(html,/id="api-key"[^>]*value=/);assert.match(html,/id="profile-base-url"[^>]*disabled/);
 const keyless=renderModelProfileForm({item:{provider:'openai-compatible',model:'local',credential_mode:'none',base_url:'http:\/\/127.0.0.1:8000/v1'},runtime:{owned_runtime:true}});
 assert.match(keyless,/id="api-key"[^>]*disabled/);assert.match(keyless,/data-mp-key hidden/);
});
test('model profile API is scoped and does not expose arbitrary credentials operations',async()=>{
 const calls=[];const api=createAPI({fetcher:async(url,options)=>{calls.push({url,method:options?.method});return{ok:true,json:async()=>({items:[]})};}});
 await api.modelProfiles();await api.saveModelProfile('a'.repeat(32),{name:'One'});await api.activateModelProfile('a'.repeat(32));await api.archiveModelProfile('a'.repeat(32));
 assert.deepEqual(calls.map(item=>item.method||'GET'),['GET','PUT','POST','DELETE']);
 assert.match(calls[2].url,/model-profiles\/a{32}\/activate$/);
});

test('critical unknown submission remains outside collapsed diagnostics',()=>{
 const html=renderModelProfileForm({item:{provider:'deepseek-official',model:'deepseek-flash',name:'One',uncertain:true},runtime:{owned_runtime:true}});
 assert.ok(html.indexOf('此连接的凭据提交结果未知')>=0);assert.ok(html.indexOf('此连接的凭据提交结果未知')<html.indexOf('<details'));
});

test('provider identity is a hidden input, independent of model option availability',()=>{
 const html=renderModelProfileForm({item:{provider:'openai-compatible',model:'MiniMax-M3.1-Flash',name:'MiniMax'},runtime:{owned_runtime:true}});
 assert.match(html,/<input type="hidden" id="provider" name="provider" value="openai-compatible">/);
 assert.doesNotMatch(html,/<select[^>]*id="provider"/);
});

test('T5-GAP-02: restricted multiuser picker omits custom count badge and disables openai-compatible synchronously',()=>{
 const prevDoc=Object.getOwnPropertyDescriptor(globalThis,'document');
 const prevAccount=Object.getOwnPropertyDescriptor(globalThis,'__RWB_ACCOUNT__');
 try{
  const soloHtml=renderModelProviderPicker('','all');
  assert.match(soloHtml,/data-mp-category="all"[^>]*>全部<span>2<\/span>/);
  assert.match(soloHtml,/data-mp-category="custom"[^>]*>自定义连接<span>1<\/span>/);
  const soloCompatBtn=renderModelProviderChoices('openai','all');
  assert.doesNotMatch(soloCompatBtn,/disabled/);

  Object.defineProperty(globalThis,'document',{configurable:true,value:{documentElement:{dataset:{rwbPrimary:'false',rwbModelPolicy:'official-only'}}}});
  globalThis.__RWB_ACCOUNT__={username:'bob',role:'member',primary:false};

  const restrictedHtml=renderModelProviderPicker('','all');
  assert.match(restrictedHtml,/data-mp-category="all"[^>]*>全部<span>1<\/span>/);
  assert.match(restrictedHtml,/data-mp-category="official"[^>]*>模型厂商<span>1<\/span>/);
  assert.doesNotMatch(restrictedHtml,/data-mp-category="custom"/);
  assert.doesNotMatch(restrictedHtml,/自定义连接1/);

  const restrictedChoices=renderModelProviderChoices('openai','all');
  assert.match(restrictedChoices,/data-mp-provider="openai-compatible"[^>]*disabled[^>]*aria-hidden="true"/);
  assert.match(restrictedChoices,/没有匹配的服务商。/);

  // Primary admin with no official-only policy retains custom compatible providers
  Object.defineProperty(globalThis,'document',{configurable:true,value:{documentElement:{dataset:{rwbPrimary:'true'}}}});
  globalThis.__RWB_ACCOUNT__={username:'admin',role:'admin',primary:true};
  const primaryHtml=renderModelProviderPicker('','all');
  assert.match(primaryHtml,/data-mp-category="custom"[^>]*>自定义连接<span>1<\/span>/);
  const primaryChoices=renderModelProviderChoices('openai','all');
  assert.doesNotMatch(primaryChoices,/disabled/);
 }finally{
  if(prevDoc)Object.defineProperty(globalThis,'document',prevDoc);else delete globalThis.document;
  if(prevAccount)Object.defineProperty(globalThis,'__RWB_ACCOUNT__',prevAccount);else delete globalThis.__RWB_ACCOUNT__;
 }
});

test('T5-GAP-02: createModelSettings blocks synthetic click and synchronous Enter race on restricted provider',async()=>{
 const prevDoc=Object.getOwnPropertyDescriptor(globalThis,'document');
 const prevWin=Object.getOwnPropertyDescriptor(globalThis,'window');
 const prevAccount=Object.getOwnPropertyDescriptor(globalThis,'__RWB_ACCOUNT__');
 try{
  const listeners=new Map();
  let html='';
  let choicesHtml='';
  const parseProviderButtons=(markup)=>{
   const buttons=[];
   const re=/<button[^>]*data-mp-provider="([^"]+)"([^>]*)>/g;
   let m;
   while((m=re.exec(markup))!==null){
    const attrs=m[2]||'';
    const disabled=/\bdisabled\b/.test(attrs);
    const ariaHidden=attrs.includes('aria-hidden="true"')?'true':null;
    const hidden=/\bhidden\b/.test(attrs);
    let clicked=false;
    const btn={
     dataset:{mpProvider:m[1]},
     disabled,
     hidden,
     tabIndex:attrs.includes('tabindex="-1"')?-1:0,
     getAttribute:(k)=>(k==='aria-hidden'?ariaHidden:null),
     setAttribute(){},
     closest:(sel)=>(sel==='[data-mp-provider]'?btn:null),
     click(){clicked=true;listeners.get('click')?.({stopPropagation(){},target:btn});},
     get wasClicked(){return clicked;},
    };
    buttons.push(btn);
   }
   return buttons;
  };
  const choicesEl={
   get innerHTML(){return choicesHtml;},
   set innerHTML(v){choicesHtml=String(v);},
  };
  const el={
   className:'',
   dataset:{},
   get innerHTML(){return html;},
   set innerHTML(v){html=String(v);choicesHtml=v;},
   getBoundingClientRect:()=>({left:0,right:640}),
   addEventListener:(t,fn)=>listeners.set(t,fn),
   querySelector:(sel)=>{
    if(sel==='[data-mp-choices]')return choicesEl;
    if(sel==='[data-mp-provider]')return parseProviderButtons(choicesHtml)[0]||null;
    if(sel==='#settings-form'){
     if(!html.includes('id="settings-form"'))return null;
     const stubNode=()=>({value:'',hidden:false,disabled:false,querySelectorAll:()=>[],querySelector:()=>null});
     return {querySelector:()=>stubNode(),querySelectorAll:()=>[],closest:()=>null};
    }
    return null;
   },
   querySelectorAll:(sel)=>{
    if(sel==='[data-mp-provider]')return parseProviderButtons(choicesHtml);
    return [];
   },
   focus(){},
  };
  Object.defineProperty(globalThis,'document',{
   configurable:true,
   value:{
    documentElement:{dataset:{rwbPrimary:'false',rwbModelPolicy:'official-only'}},
    activeElement:null,
    createElement:()=>el,
    addEventListener(){},
    removeEventListener(){},
   },
  });
  Object.defineProperty(globalThis,'window',{
   configurable:true,
   value:{innerWidth:1280,addEventListener(){},removeEventListener(){}},
  });
  globalThis.__RWB_ACCOUNT__={username:'bob',role:'member',primary:false};

  const api={modelProfiles:async()=>({items:[]})};
  const panel=createModelSettings({api,runtime:{owned_runtime:true},models:[]});
  await new Promise(r=>setTimeout(r,10));

  // Open picker
  const addBtn={dataset:{mpAction:'add'},disabled:false,closest:(sel)=>(sel==='[data-mp-action]'?addBtn:null)};
  listeners.get('click')({stopPropagation(){},target:addBtn});
  assert.doesNotMatch(html,/id="settings-form"/);

  // Synthetic click on restricted openai-compatible button (even if caller strips disabled!)
  const compatBtn={
   dataset:{mpProvider:'openai-compatible'},
   disabled:true,
   hidden:true,
   getAttribute:(k)=>(k==='aria-hidden'?'true':null),
   closest:(sel)=>(sel==='[data-mp-provider]'?compatBtn:null),
  };
  listeners.get('click')({stopPropagation(){},target:compatBtn});
  assert.doesNotMatch(html,/id="settings-form"/,'disabled+aria-hidden synthetic click must not open settings form');

  // Even if DOM attribute was tampered to disabled=false, synchronous policy blocks it
  const tamperedCompat={
   dataset:{mpProvider:'openai-compatible'},
   disabled:false,
   hidden:false,
   getAttribute:()=>null,
   closest:(sel)=>(sel==='[data-mp-provider]'?tamperedCompat:null),
  };
  listeners.get('click')({stopPropagation(){},target:tamperedCompat});
  assert.doesNotMatch(html,/id="settings-form"/,'synchronous policy must block restricted provider even if attributes tampered');

  // Same-tick input='openai' + keydown Enter race
  const searchInput={value:'openai',matches:(s)=>s==='[data-mp-search]'};
  listeners.get('input')({stopPropagation(){},target:searchInput});
  listeners.get('keydown')({stopPropagation(){},preventDefault(){},isComposing:false,key:'Enter',target:searchInput});
  assert.doesNotMatch(html,/id="settings-form"/,'same-tick input=openai + Enter must not select openai-compatible');

  // Allowed official provider works once search is cleared
  searchInput.value='';
  listeners.get('input')({stopPropagation(){},target:searchInput});
  const officialBtn=el.querySelectorAll('[data-mp-provider]').find(b=>b.dataset.mpProvider==='deepseek-official');
  assert.ok(officialBtn && !officialBtn.disabled);
  officialBtn.click();
  assert.match(html,/id="settings-form"/,'allowed deepseek-official must still open settings form');
  panel.dispose();
 }finally{
  if(prevDoc)Object.defineProperty(globalThis,'document',prevDoc);else delete globalThis.document;
  if(prevWin)Object.defineProperty(globalThis,'window',prevWin);else delete globalThis.window;
  if(prevAccount)Object.defineProperty(globalThis,'__RWB_ACCOUNT__',prevAccount);else delete globalThis.__RWB_ACCOUNT__;
 }
});
