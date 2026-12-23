import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import {CENTER_DOCUMENT_NAMES} from '../../scripts/build_documentation_center.mjs';

const checkerURL = new URL('../../scripts/check_research_architecture.mjs', import.meta.url);
const atlasURL = new URL('../../scripts/build_research_web_api_atlas.mjs', import.meta.url);
const mapPath = 'docs/architecture/research-web/architecture-map.json';
const source = 'app/research_web/main.py';
const document = 'docs/module.md';
const review = 'docs/architecture/research-web/review-record.md';
const rootReadme = 'README.md';
const readmeReview = 'docs/architecture/research-web/readme-review.json';
const ids = ['00-system-overview', '01-deployment', '02-module-dependencies', '03-research-sequence', '04-data-file-flow', '05-capability-flow', '06-run-state', '07-delivery-state', '08-iteration-docs', '09-report-workflow-sequence', '10-excel-report-dataflow'];
const hash = value => ({ sha256: createHash('sha256').update(value).digest('hex'), bytes: Buffer.byteLength(value) });

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'research-doc-check-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const write = (file, value) => { fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true }); fs.writeFileSync(path.join(root, file), typeof value === 'string' ? value : JSON.stringify(value)); };
  const read = file => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
  write(source, '@app.get("/api/research/runtime")\nasync def runtime():\n    return {}\n');
  write(document, '# Module\n\n[Source](../app/research_web/main.py)\n');
  write(rootReadme, '# Fixture project\n\n[Architecture](docs/architecture/research-web/README.md)\n');
  write('tests/check.py', '# fixture test');
  write(review, '<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Only error text changed; API and runtime relationships are unchanged.","diagrams":[]} -->');
  write('docs/architecture/research-web/README.md', '# Current architecture\n\n[Module](../../module.md)');
  const artifactRoot = 'outputs/research-web-architecture';
  const human = [];
  const diagrams = ids.map(id => {
    const spec = `docs/architecture/research-web/diagrams/${id}.json`;
    const artifact = `${artifactRoot}/${id}.html`;
    const receipt = `${artifactRoot}/${id}.receipt.json`;
    const visualReceipt = `${artifactRoot}/${id}.visual-check.json`;
    const graph = JSON.stringify({ schema_version: 1, diagram_type: 'architecture', components: [{ id: 'node' }], connections: [{ id: 'edge', from: 'node', to: 'node' }] });
    const html = '<!doctype html><title>Fixture diagram</title>';
    write(spec, graph); write(artifact, html);
    write(receipt, { schemaVersion: 1, command: 'deliver', ok: true, input: `/different/checkout/${spec}`, output: `/different/checkout/${artifact}`, specification: hash(graph), artifact: hash(html), validation: { checkCount: 9, checksPassed: 9, compositionProfile: 'showcase', compositionStatus: 'pass', errors: 0, warnings: 0 } });
    const viewports = [[1440,900],[1600,1000],[1920,1080],[2048,1320]].map(([width,height]) => ({ width,height,ok:true,overflowX:false,overflowY:false,innerWidth:width,innerHeight:height,scrollWidth:width,scrollHeight:height }));
    const screenshots = ['1440x900.dark','2048x1320.light'].map(size => ({ file: `${id}.${size}.png`, ok: true }));
    screenshots.forEach(capture => write(`${artifactRoot}/${capture.file}`, 'fixture image bytes'));
    write(visualReceipt, { schemaVersion:1,command:'visual-check',ok:true,status:'pass',visualReview:'pending',artifact:hash(html),containment:{status:'pass',viewports},captures:{status:'pass',screenshots} });
    human.push({id,status:'reviewed',reviewer:'fixture reviewer',date:'2026-09-03',notes:'Fixture review only, never production evidence.',artifactSha256:hash(html).sha256,specificationSha256:hash(graph).sha256,captures:screenshots.map(capture=>capture.file)});
    return {id,source:spec,artifact,receipt,visualReceipt,evidence:[{subjects:['node','edge'],source,contains:'async def runtime'}]};
  });
  write(`${artifactRoot}/index.html`, ids.map(id=>`<a href="${id}.html">${id}</a>`).join(''));
  write(`${artifactRoot}/api-manual.html`, '<h1>RWB API Manual</h1>');
  const visualReview='docs/architecture/research-web/visual-review.json';
  write(visualReview,{schemaVersion:1,diagrams:human});
  write(mapPath,{schemaVersion:1,canonicalEntry:'docs/architecture/research-web/README.md',reviewRecord:review,visualReview,artifactRoot,groups:[{id:'runtime',sources:[source],documents:[document],diagrams:ids,tests:['tests/check.py']}],diagrams,apis:[{method:'GET',path:'/api/research/runtime',declaredPath:'/api/research/runtime',prefix:'',source}]});
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),root],{encoding:'utf8'});
  assert.equal(built.status,0,built.stderr);
  return {root,write,read};
}

async function check(f, changedFiles=[], base) {
  assert.ok(fs.existsSync(checkerURL), 'repository-owned architecture checker must exist');
  const {checkResearchArchitecture} = await import(checkerURL);
  return checkResearchArchitecture({projectRoot:f.root,changedFiles,base});
}

function readerFixture(f, id=ids[0]) {
  const diagram=f.read(mapPath).diagrams.find(item=>item.id===id),visual=f.read(diagram.visualReceipt);
  const delivery=f.read(diagram.receipt);delivery.receiptId='fixture-current-delivery';f.write(diagram.receipt,delivery);
  const compositions=[[12,52,78,870],[64,60,84,870],[64,60,84,870],[64,68,94,1082]];
  const viewports=visual.containment.viewports.map((viewport,index)=>{
    const [bodyPaddingPx,headerPx,diagramChromePx,svgPx]=compositions[index];
    const scrollHeight=Math.max(viewport.height,bodyPaddingPx+headerPx+diagramChromePx+svgPx),overflowY=scrollHeight>viewport.height;
    return {...viewport,theme:'light',scrollHeight,overflowY,verticalScrollAccepted:overflowY,
      overflowDisposition:overflowY?'readable-vertical-scroll':'contained',readerLayout:'adaptive',readerOverflow:overflowY?'authored':null,readerFit:'intrinsic-height',
      readerWidth:960,diagramWidth:916,viewBoxWidth:1068,pageComposition:{bodyPaddingPx,headerPx,diagramChromePx,svgPx,cardsPx:0,viewBoxHeight:1014},
      minimumProjectedNodeTextPx:6.1,minimumProjectedNonEdgeTextPx:6.1,minimumProjectedEdgeTextPx:7,minimumRequiredNodeTextPx:6,
      readabilityOk:true,hasLegend:true,hasNavigationDock:true,legendDockIntersectionArea:0,dockStageIntersectionArea:0,
      dockStageGap:10,requiredDockStageGap:10,viewerChromeStageOk:true,viewerChromeReserve:54,viewerChromeActive:true,viewerChromeOk:true,resolvedTheme:'light'};
  });
  Object.assign(visual,{evidenceKind:'automated-browser',provenance:'current',deliveryReceiptId:delivery.receiptId,state:{detail:'read',motion:'still'},chrome:{status:'available'},diagnostics:[],
    containment:{status:'pass',policy:'fit-or-reader-declared-readable-vertical-scroll',viewports},
    readability:{status:'pass',minimumProjectedNodeTextPx:6,viewports:structuredClone(viewports)},viewerChrome:{status:'pass',viewports:structuredClone(viewports)}});
  visual.captures.screenshots=visual.captures.screenshots.map((capture,index)=>({...structuredClone(viewports[index?3:0]),theme:index?'light':'dark',resolvedTheme:index?'light':'dark',file:capture.file}));
  visual.sidecars={files:visual.captures.screenshots.map(capture=>({file:capture.file,...hash(fs.readFileSync(path.join(f.root,'outputs/research-web-architecture',capture.file)))}))};
  f.write(diagram.visualReceipt,visual);
  return {diagram,visual};
}

test('declared Reader accepts readable vertical scroll with matching current browser evidence', async t=>{
  const f=fixture(t);readerFixture(f);
  assert.deepEqual((await check(f)).violations,[]);
});

test('Reader accepts the observed one-pixel composition rounding but rejects two pixels', async t=>{
  const f=fixture(t),{diagram,visual:original}=readerFixture(f);
  for (const [scrollHeight,accepted] of [[981,true],[982,false]]) {
    const visual=structuredClone(original);
    for (const record of [visual.containment.viewports[0],visual.readability.viewports[0],visual.viewerChrome.viewports[0],visual.captures.screenshots[0]]) {
      record.pageComposition.svgPx=838;
      record.scrollHeight=scrollHeight;
    }
    f.write(diagram.visualReceipt,visual);
    const violations=(await check(f)).violations;
    if (accepted) assert.deepEqual(violations,[],'981px total versus 980px rounded parts');
    else assert.ok(violations.some(item=>item.code==='visual_receipt'),'two-pixel mismatch');
  }
});

test('Reader rounding allowance cannot make scrollHeight smaller than the viewport', async t=>{
  const f=fixture(t),{diagram,visual}=readerFixture(f);
  for (const record of [visual.containment.viewports[3],visual.readability.viewports[3],visual.viewerChrome.viewports[3],visual.captures.screenshots[1]]) record.scrollHeight=1319;
  f.write(diagram.visualReceipt,visual);
  assert.ok((await check(f)).violations.some(item=>item.code==='visual_receipt'));
});

function naturalDockFixture(f) {
  const {diagram,visual}=readerFixture(f);
  // Freeze the real 3.2 measurement, so future diagram edits cannot rewrite
  // this regression. Only the fixture artifact/capture bytes are synthetic.
  const {viewport}=JSON.parse(fs.readFileSync(new URL('../fixtures/archify32-natural-dock.json',import.meta.url)));
  assert.equal(viewport.viewerChromeActive,false);assert.equal(viewport.viewerChromeReserve,0);
  assert.ok(viewport.dockStageGap>=viewport.requiredDockStageGap);
  for (const records of [visual.containment.viewports,visual.readability.viewports,visual.viewerChrome.viewports]) records[3]=structuredClone(viewport);
  const file=visual.captures.screenshots[1].file;
  visual.captures.screenshots[1]={...structuredClone(viewport),file};
  f.write(diagram.visualReceipt,visual);
  return {diagram,visual};
}

test('Reader accepts the actual Archify 3.2 natural dock without an unnecessary reserve',async t=>{
  const f=fixture(t);naturalDockFixture(f);
  assert.deepEqual((await check(f)).violations,[]);
});

test('Reader natural dock retains boolean state, geometry and visible chrome requirements',async t=>{
  const f=fixture(t),{diagram,visual:original}=naturalDockFixture(f);
  for (const patch of [
    {viewerChromeActive:false,viewerChromeReserve:54},
    {viewerChromeActive:true,viewerChromeReserve:0},
    {viewerChromeActive:'false',viewerChromeReserve:0},
    {viewerChromeActive:false,viewerChromeReserve:-1},
    {viewerChromeActive:false,viewerChromeReserve:undefined},
    {hasNavigationDock:false},{dockStageGap:9},{requiredDockStageGap:0},
    {dockStageIntersectionArea:1},{legendDockIntersectionArea:1},
    {viewerChromeStageOk:false},{viewerChromeOk:false},
  ]) {
    const visual=structuredClone(original);
    for (const record of [visual.containment.viewports[3],visual.readability.viewports[3],visual.viewerChrome.viewports[3],visual.captures.screenshots[1]]) Object.assign(record,patch);
    f.write(diagram.visualReceipt,visual);
    assert.ok((await check(f)).violations.some(item=>item.code==='visual_receipt'),JSON.stringify(patch));
  }
});

const readerMutations=[
  ['missing policy',v=>{delete v.containment.policy;}],
  ['unknown policy',v=>{v.containment.policy='allow-all-overflow';}],
  ['stale provenance',v=>{v.provenance='stale';}],
  ['different delivery',v=>{v.deliveryReceiptId='another-delivery';}],
  ['non-browser evidence',v=>{v.evidenceKind='manual';}],
  ['non-reading state',v=>{v.state.detail='present';}],
  ['unavailable browser',v=>{v.chrome.status='unavailable';}],
  ['diagnostic failure',v=>{v.diagnostics.push({code:'viewer/diagram-clipped'});}],
  ['only three viewports',v=>{v.containment.viewports.pop();}],
  ['duplicate viewport',v=>{v.containment.viewports[1]=structuredClone(v.containment.viewports[0]);}],
  ['unknown viewport',v=>{v.containment.viewports[0].width=1400;}],
  ['missing scroll permission',v=>{delete v.containment.viewports[0].verticalScrollAccepted;}],
  ['rejected scroll permission',v=>{v.containment.viewports[0].verticalScrollAccepted=false;}],
  ['arbitrary overflow disposition',v=>{v.containment.viewports[0].overflowDisposition='unexpected-overflow';}],
  ['unknown Reader layout',v=>{v.containment.viewports[0].readerLayout='anything';}],
  ['missing authored declaration',v=>{delete v.containment.viewports[0].readerOverflow;}],
  ['unknown Reader fit',v=>{v.containment.viewports[0].readerFit='width-first';}],
  ['horizontal overflow',v=>{v.containment.viewports[0].overflowX=true;}],
  ['width does not fit',v=>{v.containment.viewports[0].scrollWidth++;}],
  ['mismatched inner dimensions',v=>{v.containment.viewports[0].innerHeight--;}],
  ['negative height',v=>{v.containment.viewports[0].scrollHeight=-1;}],
  ['zero height',v=>{v.containment.viewports[0].scrollHeight=0;}],
  ['NaN height',v=>{v.containment.viewports[0].scrollHeight=NaN;}],
  ['infinite height',v=>{v.containment.viewports[0].scrollHeight=Infinity;}],
  ['inconsistent height',v=>{v.containment.viewports[0].scrollHeight+=2;}],
  ['overflow flag disagrees with height',v=>{v.containment.viewports[0].overflowY=false;}],
  ['missing composition',v=>{delete v.containment.viewports[0].pageComposition;}],
  ['negative composition',v=>{v.containment.viewports[0].pageComposition.cardsPx=-1;}],
  ['small node text',v=>{v.containment.viewports[0].minimumProjectedNodeTextPx=5.9;}],
  ['small non-edge text',v=>{v.containment.viewports[0].minimumProjectedNonEdgeTextPx=5.9;}],
  ['small edge text',v=>{v.containment.viewports[0].minimumProjectedEdgeTextPx=5.9;}],
  ['lowered minimum text requirement',v=>{v.containment.viewports[0].minimumRequiredNodeTextPx=5;}],
  ['unmet raised minimum text requirement',v=>{v.containment.viewports[0].minimumRequiredNodeTextPx=7;}],
  ['missing font metric',v=>{delete v.containment.viewports[0].minimumProjectedNonEdgeTextPx;}],
  ['missing readability permission',v=>{delete v.containment.viewports[0].readabilityOk;}],
  ['missing legend',v=>{v.containment.viewports[0].hasLegend=false;}],
  ['missing dock',v=>{v.containment.viewports[0].hasNavigationDock=false;}],
  ['legend dock collision',v=>{v.containment.viewports[0].legendDockIntersectionArea=1;}],
  ['stage dock collision',v=>{v.containment.viewports[0].dockStageIntersectionArea=1;}],
  ['insufficient dock gap',v=>{v.containment.viewports[0].dockStageGap=9;}],
  ['lowered dock gap requirement',v=>{v.containment.viewports[0].requiredDockStageGap=0;}],
  ['non-finite dock gap',v=>{v.containment.viewports[0].dockStageGap=Infinity;}],
  ['failed dock stage',v=>{v.containment.viewports[0].viewerChromeStageOk=false;}],
  ['failed viewer chrome',v=>{v.containment.viewports[0].viewerChromeOk=false;}],
  ['reported clipping',v=>{v.containment.viewports[0].documentScrollUnclipped=false;}],
  ['non-boolean clipping declaration',v=>{v.containment.viewports[0].documentScrollUnclipped='true';}],
  ['failed readability summary',v=>{v.readability.status='fail';}],
  ['lowered readability summary threshold',v=>{v.readability.minimumProjectedNodeTextPx=0;}],
  ['failed viewer chrome summary',v=>{v.viewerChrome.status='fail';}],
  ['stale readability metrics',v=>{v.readability.viewports[0].scrollHeight++;}],
  ['stale viewer chrome metrics',v=>{v.viewerChrome.viewports[0].minimumProjectedNodeTextPx++;}],
  ['missing readability viewport',v=>{v.readability.viewports.pop();}],
  ['duplicate viewer chrome viewport',v=>{v.viewerChrome.viewports[1]=structuredClone(v.viewerChrome.viewports[0]);}],
  ['stale artifact hash',v=>{v.artifact.sha256='stale';}],
  ['stale capture metrics',v=>{v.captures.screenshots[0].scrollHeight++;}],
  ['stale capture hash',v=>{v.sidecars.files[0].sha256='stale';}],
  ['missing capture hash',v=>{delete v.sidecars.files[0].sha256;}],
  ['duplicate capture hash entry',v=>{v.sidecars.files.push(structuredClone(v.sidecars.files[0]));}],
  ['duplicate capture',v=>{v.captures.screenshots[1]=structuredClone(v.captures.screenshots[0]);}],
  ['null capture record',v=>{v.captures.screenshots[0]=null;}],
  ['non-array captures',v=>{v.captures.screenshots={};}],
  ['non-array sidecar hashes',v=>{v.sidecars.files={};}],
];
for (const [name,mutate] of readerMutations) test(`Reader rejects ${name}`,async t=>{
  const f=fixture(t),{diagram,visual}=readerFixture(f);mutate(visual);f.write(diagram.visualReceipt,visual);
  assert.ok((await check(f)).violations.some(item=>item.code==='visual_receipt'),name);
});

test('Reader validates metric values even when every evidence copy agrees',async t=>{
  const f=fixture(t),{diagram,visual:original}=readerFixture(f);
  const invalidMetrics=[
    ['verticalScrollAccepted',false],['overflowDisposition','unexpected-overflow'],['readerLayout','unknown'],['readerOverflow',null],['readerFit','width-first'],
    ['overflowX',true],['scrollWidth',1441],['innerHeight',901],['scrollHeight',-1],['scrollHeight',NaN],['scrollHeight',Infinity],['scrollHeight',1012.5],['scrollHeight',1014],['overflowY',false],
    ['minimumProjectedNodeTextPx',5.9],['minimumProjectedNonEdgeTextPx',5.9],['minimumProjectedEdgeTextPx',5.9],['minimumRequiredNodeTextPx',5],['minimumRequiredNodeTextPx',7],
    ['readabilityOk',false],['hasLegend',false],['hasNavigationDock',false],['legendDockIntersectionArea',1],['dockStageIntersectionArea',1],
    ['dockStageGap',9],['requiredDockStageGap',0],['dockStageGap',Infinity],['viewerChromeStageOk',false],['viewerChromeOk',false],['viewerChromeActive',false],['viewerChromeReserve',0],['documentScrollUnclipped',false],['documentScrollUnclipped','true'],
  ];
  for (const [field,value] of invalidMetrics) {
    const visual=structuredClone(original);
    for (const record of [visual.containment.viewports[0],visual.readability.viewports[0],visual.viewerChrome.viewports[0],visual.captures.screenshots[0]]) record[field]=value;
    f.write(diagram.visualReceipt,visual);
    assert.ok((await check(f)).violations.some(item=>item.code==='visual_receipt'),`${field}=${value}`);
  }
});

test('Reader rejects changed screenshot bytes and retains same-specification review and delivery gates',async t=>{
  const f=fixture(t),{diagram,visual}=readerFixture(f);
  f.write(`outputs/research-web-architecture/${visual.captures.screenshots[0].file}`,'changed screenshot');
  const delivery=f.read(diagram.receipt);delivery.validation.warnings=1;delivery.specification.sha256='stale';f.write(diagram.receipt,delivery);
  const map=f.read(mapPath),human=f.read(map.visualReview);human.diagrams[0].artifactSha256='stale';f.write(map.visualReview,human);
  const codes=(await check(f)).violations.map(item=>item.code);
  for (const code of ['visual_receipt','delivery_validation','specification_hash','human_review']) assert.ok(codes.includes(code),code);
});

test('legacy contained receipts remain valid and undeclared overflow remains rejected',async t=>{
  const f=fixture(t);assert.deepEqual((await check(f)).violations,[]);
  const diagram=f.read(mapPath).diagrams[0],visual=f.read(diagram.visualReceipt);
  visual.containment.viewports[0].overflowY=true;visual.containment.viewports[0].scrollHeight++;
  f.write(diagram.visualReceipt,visual);
  assert.ok((await check(f)).violations.some(item=>item.code==='visual_receipt'));
});

test('private gateway APIs require a verified independent CLI factory-to-server chain', async t => {
  const f = fixture(t);
  const gateway = 'app/research_web/multiuser/gateway.py';
  const command = 'app/research_web/multiuser/__main__.py';
  f.write(gateway, '@app.get("/api/server/me")\nasync def me(): pass\n');
  f.write(command, 'from .gateway import create_gateway\napp = create_gateway(store, pool, origin=origin)\nuvicorn.run(app, host="127.0.0.1")\n');
  assert.equal((await check(f)).violations.some(v => v.code === 'api_unmounted' && v.path === gateway), false);
  f.write(command, 'from .gateway import create_gateway\napp = create_gateway(store, pool, origin=origin)\nprint(app)\n');
  assert.equal((await check(f)).violations.some(v => v.code === 'api_unmounted' && v.path === gateway), true);
});

const conditionalGateway = `    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]
    if facade is None:
        app.add_api_route("/{path:path}", proxy, methods=methods)
    else:
        app.add_api_route("/api/research/{path:path}", proxy, methods=methods)
        app.add_api_route("/frameworks-embed/{path:path}", proxy, methods=methods)
        app.mount("/", facade.app, name="mcp-readonly")
    return app
`;

test('conditional gateway inventory retains off catchall and both enabled branches', async () => {
  const {collectGatewayProxyAPIs}=await import(checkerURL);
  const actual=collectGatewayProxyAPIs(conditionalGateway,'app/research_web/multiuser/gateway.py');
  assert.equal(actual.length,18);
  assert.equal(actual.filter(x=>x.condition==='mcp-disabled').length,6);
  assert.equal(actual.filter(x=>x.condition==='mcp-enabled').length,12);
  assert.deepEqual([...new Set(actual.map(x=>x.path))],['/{path:path}','/api/research/{path:path}','/frameworks-embed/{path:path}']);
});

test('conditional gateway parser refuses dynamic paths aliases method additions and branch drift', async () => {
  const {collectGatewayProxyAPIs}=await import(checkerURL);
  for(const text of [conditionalGateway.replace('"/{path:path}"','PATH'), conditionalGateway.replaceAll('app.add_api_route','alias.add_api_route'), conditionalGateway.replace('"HEAD"]','"HEAD", "OPTIONS"]'), conditionalGateway.replace('if facade is None:','if enabled:'), conditionalGateway+'    methods = OTHER\n',conditionalGateway+'    app.add_api_route("/unknown", proxy, methods=methods)\n']) {
    assert.throws(()=>collectGatewayProxyAPIs(text,'app/research_web/multiuser/gateway.py'),/unsupported/);
  }
  assert.throws(()=>collectGatewayProxyAPIs(conditionalGateway,'app/research_web/other.py'),/unsupported/);
});

test('conditional gateway inventory checks branch identity and omitted enabled paths', async t => {
  const f=fixture(t), gateway='app/research_web/multiuser/gateway.py';
  f.write(gateway,conditionalGateway);
  f.write('app/research_web/multiuser/__main__.py','from .gateway import create_gateway\napp = create_gateway(store, pool)\nuvicorn.run(app, host="127.0.0.1")\n');
  const {collectGatewayProxyAPIs}=await import(checkerURL);
  const map=f.read(mapPath);map.apis.push(...collectGatewayProxyAPIs(conditionalGateway,gateway));f.write(mapPath,map);
  assert.equal((await check(f)).violations.some(v=>v.code==='api_inventory'),false);
  map.apis.find(x=>x.condition==='mcp-disabled').condition='mcp-enabled';
  map.apis=map.apis.filter(x=>x.path!=='/frameworks-embed/{path:path}');f.write(mapPath,map);
  const failures=(await check(f)).violations.filter(v=>v.code==='api_inventory');
  assert.ok(failures.some(v=>v.message.includes('/{path:path}')));
  assert.ok(failures.some(v=>v.message.includes('/frameworks-embed/{path:path}')));
});

test('SDK facade cannot silently omit its separate runtime route contract', async t => {
  const f=fixture(t);f.write('app/research_web/mcp_facade/server.py','# SDK assembly fixture');
  assert.ok((await check(f)).violations.some(v=>v.code==='library_route_contract'));
  const map=f.read(mapPath);map.libraryRouteContract={routes:{invalid:true}};f.write(mapPath,map);
  assert.ok((await check(f)).violations.some(v=>v.code==='library_route_contract'));
});

test('Atlas labels SDK routes separately from static declarations and proxy conditions', async () => {
  const {renderArtifacts}=await import(atlasURL);
  const root=path.resolve(fileURLToPath(new URL('../..',import.meta.url)));
  const result=renderArtifacts(root);
  const map=JSON.parse(fs.readFileSync(path.join(root,mapPath),'utf8'));
  const html=result.artifacts['outputs/research-web-architecture/api-atlas.html'];
  assert.equal(result.apiDeclarationCount,map.apis.length);
  for(const text of ['mcp-enabled','mcp-disabled','SDK 条件路由','非静态 FastAPI 扫描','ASGI dispatcher','sdk-generated-rwb-wrapper','rwb-browser'])assert.ok(html.includes(text),text);
  for(const route of map.libraryRouteContract.routes)assert.ok(html.includes(route.path),route.path);
});

test('local integration API deep links select their own real Atlas category', async () => {
  const {category}=await import(atlasURL);
  assert.equal(category({path:'/api/research/local-integrations/status'}),'本机集成');
});

test('reading modules cannot silently deep link to an absent API category', t => {
  const f=fixture(t),map=f.read(mapPath);
  map.diagrams[0].level='overview';
  map.reading={levels:[{id:'overview',title:'Overview'},{id:'details',title:'Details'}],modules:[{id:'runtime',group:'runtime',title:'Runtime',category:'absent-category'}]};
  f.write(mapPath,map);
  const result=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});
  assert.notEqual(result.status,0);assert.match(result.stderr,/unknown module API category/);
});

test('narrow source owners require their own docs without unrelated protocol churn', async t => {
  const f=fixture(t), framework='app/research_web/frameworks/example.py', owner='docs/framework.md';
  f.write(framework,'# fixture framework');f.write(owner,'# Framework');
  const map=f.read(mapPath);
  map.groups.push({id:'frameworks',sources:['app/research_web/frameworks/'],documents:[owner],diagrams:['03-research-sequence'],tests:['tests/check.py']});
  f.write(mapPath,map);
  f.write(review,'<!-- architecture-review {"group":"frameworks","structure":"unchanged","reason":"Only framework leaf data changes, runtime topology remains unchanged.","diagrams":[]} -->');
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});assert.equal(built.status,0,built.stderr);
  assert.deepEqual((await check(f,[framework,owner,review])).violations,[]);
  assert.ok((await check(f,[framework,review])).violations.some(x=>x.code==='module_document_not_changed'&&x.path===owner));
  f.write(review,'<!-- architecture-review {"group":"frameworks","structure":"changed","reason":"Framework runtime relationships now require a corresponding graph change.","diagrams":["03-research-sequence"]} -->');
  assert.ok((await check(f,[framework,owner,review])).violations.some(x=>x.code==='structure_diagram_not_changed'));
});

test('unchanged structure needs one relevant module document rather than every mapped document', async t => {
  const f=fixture(t),related='docs/related.md',map=f.read(mapPath);
  f.write(related,'# Related module topic');map.groups[0].documents.push(related);f.write(mapPath,map);
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});assert.equal(built.status,0,built.stderr);
  assert.deepEqual((await check(f,[source,document,review])).violations,[]);
});

test('unchanged structure still rejects a change with no module document', async t => {
  const f=fixture(t),related='docs/related.md',map=f.read(mapPath);
  f.write(related,'# Related module topic');map.groups[0].documents.push(related);f.write(mapPath,map);
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});assert.equal(built.status,0,built.stderr);
  const result=await check(f,[source,review]);
  assert.ok(result.violations.some(item=>item.code==='module_document_not_changed'&&item.path===document));
  assert.ok(result.violations.some(item=>item.code==='module_document_not_changed'&&item.path===related));
});

test('changed structure retains all mapped documents and affected graph requirements', async t => {
  const f=fixture(t),related='docs/related.md',map=f.read(mapPath);
  f.write(related,'# Related module topic');map.groups[0].documents.push(related);f.write(mapPath,map);
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});assert.equal(built.status,0,built.stderr);
  f.write(review,'<!-- architecture-review {"group":"runtime","structure":"changed","reason":"Runtime responsibilities and data relationships changed and require updated documentation.","diagrams":["03-research-sequence"]} -->');
  const result=await check(f,[source,document,review]);
  assert.ok(result.violations.some(item=>item.code==='module_document_not_changed'&&item.path===related));
  assert.ok(result.violations.some(item=>item.code==='structure_diagram_not_changed'));
});

test('actual framework route owners retain API/security obligations while collector leaves stay narrow', async t => {
  const f=fixture(t),actual=JSON.parse(fs.readFileSync(new URL('../../docs/architecture/research-web/architecture-map.json',import.meta.url)));
  const groups=actual.groups.filter(g=>['frameworks','integration-coordinator','research-api-contract'].includes(g.id));
  assert.equal(groups.length,3);
  const route='app/research_web/frameworks/routes.py',leaf='app/research_web/frameworks/fixture_leaf.py';
  f.write(leaf,'# synthetic collector');
  for(const group of groups) {
    for(const file of group.sources.filter(file=>!file.endsWith('/'))) f.write(file,'# synthetic protocol owner');
    for(const file of group.documents) f.write(file,'# Synthetic owner document');
    for(const file of group.tests) f.write(file,'# Synthetic contract asset');
  }
  const map=f.read(mapPath);map.groups.push(...groups);f.write(mapPath,map);
  f.write(review,groups.map(g=>`<!-- architecture-review ${JSON.stringify({group:g.id,structure:'unchanged',reason:'Only leaf behavior changes; runtime topology and safety boundaries remain unchanged.',diagrams:[]})} -->`).join('\n'));
  const built=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});assert.equal(built.status,0,built.stderr);
  const owner='docs/architecture/research-web/08-research-frameworks.md';
  assert.deepEqual((await check(f,[leaf,owner,review])).violations,[]);
  const missing=(await check(f,[route,owner,review])).violations.filter(x=>x.code==='module_document_not_changed').map(x=>x.path);
  assert.ok(missing.includes('docs/architecture/research-web/04-api.md'));
  assert.ok(missing.includes('docs/architecture/research-web/05-security-validation.md'));
});

async function checkConstraints(f, changedFiles=[]) {
  const {checkProjectConstraints} = await import('../../.agents/project-constraints.mjs');
  return checkProjectConstraints({projectRoot:f.root,changedFiles});
}

function configureReadmeReview(f, receipt={schemaVersion:1,disposition:'unchanged',summary:'本轮无需调整根 README。',reason:'改动不影响用户入口、安装方式或产品说明。'}) {
  f.write(readmeReview, receipt);
  f.write('.agents/project-constraints.json', {
    schemaVersion:1,
    requiredFiles:[rootReadme,readmeReview],
    readmeReview:{
      receipt:readmeReview,
      readme:rootReadme,
      sourcePrefixes:['app/research_web/','app/cli/','research_workbench_entrypoint/'],
      sourceFiles:['pyproject.toml','package.json'],
    },
  });
}

test('portable offline fixture validates all baseline diagrams and ignores development absolute paths', async t => {
  assert.deepEqual((await check(fixture(t))).violations, []);
});

test('dual-runtime production paths and deployment branches have current architecture evidence', () => {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
  const map = JSON.parse(fs.readFileSync(path.join(root, mapPath), 'utf8'));
  const mappedSources = new Set(map.groups.flatMap(group => group.sources));
  for (const id of ['frameworks','integrations']) assert.ok(map.reading.modules.some(module=>module.id===id), `missing important reading module: ${id}`);
  for (const sourcePath of [
    'runtimes/research_web.json', 'research_workbench_entrypoint/runtime_mode.py',
    'research_workbench_entrypoint/docker_runtime.py', 'research_workbench_entrypoint/bootstrap.py',
    'app/research_web/runtime_contract.py', 'app/research_web/process_spec.py',
    'app/research_web/runtime_state.py', 'app/research_web/staged_runtime.py',
    'app/research_web/credential_backend.py', 'research_workbench_entrypoint/__init__.py',
    'scripts/setup_web.py', 'app/cli/main.py', 'rwb', 'rwb.cmd',
    'setup-web.sh', 'setup-web.cmd',
    'docker/entrypoint.sh', 'docker/stage_dsh.py', 'docker/supervisor.py',
    'docker/healthcheck.py', 'Dockerfile', 'compose.yaml', '.dockerignore',
  ]) assert.ok(mappedSources.has(sourcePath), `unmapped source: ${sourcePath}`);
  const deployment = JSON.parse(fs.readFileSync(path.join(root, 'docs/architecture/research-web/diagrams/01-deployment.json'), 'utf8'));
  const nodes = new Set(deployment.components.map(component => component.id));
  for (const id of ['nativeDsh', 'nativeWeb', 'dockerContainer', 'sharedData', 'runtimeState']) {
    assert.ok(nodes.has(id), `missing deployment node: ${id}`);
  }
  const receipt = JSON.parse(fs.readFileSync(path.join(root, readmeReview), 'utf8'));
  assert.ok(['updated', 'unchanged'].includes(receipt.disposition));
  assert.ok(receipt.summary.length > 20);
  assert.ok(receipt.reason.length > 20);
});

test('root README participates in local Markdown link validation', async t => {
  const f=fixture(t);f.write(rootReadme,'# Fixture project\n\n[Broken](docs/missing.md)\n');
  const result=await check(f);
  assert.ok(result.violations.some(item=>item.code==='link_missing' && item.path===rootReadme),JSON.stringify(result));
});

test('Research Web, CLI, entrypoint, and package changes require the README review receipt in the changed set', async t => {
  for (const changed of ['app/research_web/main.py','app/cli/main.py','research_workbench_entrypoint/main.py','pyproject.toml','package.json']) {
    const f=fixture(t);configureReadmeReview(f);
    const result=await checkConstraints(f,[changed]);
    assert.ok(result.violations.some(item=>item.code==='readme_review_not_changed' && item.path===readmeReview),`${changed}: ${JSON.stringify(result)}`);
  }
});

test('missing README review configuration fails closed', async t => {
  const f=fixture(t);f.write('.agents/project-constraints.json',{schemaVersion:1});
  await assert.rejects(()=>checkConstraints(f,['app/research_web/main.py']),/invalid README review configuration/);
});

test('README review configuration cannot weaken or redirect the canonical gate', async t => {
  const invalidMutations = [
    ['empty prefixes',configuration=>{configuration.readmeReview.sourcePrefixes=[];}],
    ['empty files',configuration=>{configuration.readmeReview.sourceFiles=[];}],
    ['missing app CLI prefix',configuration=>{configuration.readmeReview.sourcePrefixes=configuration.readmeReview.sourcePrefixes.filter(value=>value!=='app/cli/');}],
    ['duplicate prefix hiding an omission',configuration=>{configuration.readmeReview.sourcePrefixes=['app/research_web/','app/research_web/','research_workbench_entrypoint/'];}],
    ['extra prefix',configuration=>{configuration.readmeReview.sourcePrefixes.push('app/other/');}],
    ['missing package.json',configuration=>{configuration.readmeReview.sourceFiles=configuration.readmeReview.sourceFiles.filter(value=>value!=='package.json');}],
    ['duplicate file',configuration=>{configuration.readmeReview.sourceFiles.push('package.json');}],
    ['README redirection',configuration=>{configuration.readmeReview.readme='docs/README.md';}],
    ['receipt redirection',configuration=>{configuration.readmeReview.receipt='docs/architecture/research-web/other-review.json';}],
  ];
  for (const [name,mutate] of invalidMutations) {
    const f=fixture(t);configureReadmeReview(f);const configuration=f.read('.agents/project-constraints.json');mutate(configuration);f.write('.agents/project-constraints.json',configuration);
    await assert.rejects(()=>checkConstraints(f,['package.json']),/invalid README review configuration/,name);
  }
  const reordered=fixture(t);configureReadmeReview(reordered);const configuration=reordered.read('.agents/project-constraints.json');configuration.readmeReview.sourcePrefixes.reverse();configuration.readmeReview.sourceFiles.reverse();reordered.write('.agents/project-constraints.json',configuration);
  assert.deepEqual((await checkConstraints(reordered)).violations,[]);
});

test('updated README review requires README.md in the changed set', async t => {
  const f=fixture(t);configureReadmeReview(f,{schemaVersion:1,disposition:'updated',summary:'根 README 已同步当前 Research Web 使用入口。',reason:'本轮改变了用户可见的安装与启动说明。'});
  const result=await checkConstraints(f,['app/research_web/main.py',readmeReview]);
  assert.ok(result.violations.some(item=>item.code==='readme_not_changed' && item.path===rootReadme),JSON.stringify(result));
});

test('malformed, non-exact, or empty unchanged README reviews fail closed', async t => {
  const invalidReceipts = [
    '{',
    {schemaVersion:1,disposition:'unchanged',summary:' ',reason:'改动不影响用户入口。'},
    {schemaVersion:1,disposition:'unchanged',summary:'本轮无需调整根 README。',reason:' '},
    {schemaVersion:1,disposition:'unchanged',summary:'本轮无需调整根 README。',reason:'改动不影响用户入口。',extra:true},
  ];
  for (const receipt of invalidReceipts) {
    const f=fixture(t);configureReadmeReview(f,receipt);
    const result=await checkConstraints(f,[readmeReview]);
    assert.ok(result.violations.some(item=>item.code==='readme_review_invalid' && item.path===readmeReview),JSON.stringify(result));
  }
});

test('README review receipt must be a regular in-repository file', async t => {
  const f=fixture(t);configureReadmeReview(f);
  fs.unlinkSync(path.join(f.root,readmeReview));
  fs.symlinkSync(path.join(f.root,rootReadme),path.join(f.root,readmeReview));
  const result=await checkConstraints(f,[readmeReview]);
  assert.ok(result.violations.some(item=>item.code==='readme_review_invalid' && item.path===readmeReview),JSON.stringify(result));
});

test('valid updated and unchanged README reviews pass their changed-set rules', async t => {
  const updated=fixture(t);configureReadmeReview(updated,{schemaVersion:1,disposition:'updated',summary:'根 README 已同步当前 Research Web 使用入口。',reason:'本轮改变了用户可见的安装与启动说明。'});
  assert.deepEqual((await checkConstraints(updated,['app/research_web/main.py',readmeReview,rootReadme])).violations,[]);
  const unchanged=fixture(t);configureReadmeReview(unchanged);
  assert.deepEqual((await checkConstraints(unchanged,['app/cli/main.py',readmeReview])).violations,[]);
});

test('API Atlas distinguishes unique operations from overlapping source declarations', t => {
  const f=fixture(t); const map=f.read(mapPath);
  map.apis.push({...map.apis[0],source:'app/research_web/compat.py'});
  f.write('app/research_web/compat.py','@router.get("/runtime")\nasync def compatibility_runtime(): pass\n');
  f.write(mapPath,map);
  const result=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});
  assert.equal(result.status,0,result.stderr);
  const html=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/api-atlas.html'),'utf8');
  assert.match(html,/<span><b>1<\/b>唯一接口<\/span>/);
  assert.match(html,/<span><b>2<\/b>源码声明<\/span>/);
});

test('generated pages detect API set drift, regenerate deterministically, and check without writes', t => {
  const f=fixture(t);
  const run=(...args)=>spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root,...args],{encoding:'utf8'});
  const artifact='outputs/research-web-architecture/api-atlas.html';
  const initial=fs.readFileSync(path.join(f.root,artifact),'utf8');
  const log=fs.readFileSync(path.join(f.root,'logs/research-api-atlas.jsonl'),'utf8');
  assert.equal(run('--check').status,0);
  assert.equal(fs.readFileSync(path.join(f.root,'logs/research-api-atlas.jsonl'),'utf8'),log);
  const original=f.read(mapPath);
  for(const mutate of [
    map=>map.apis.push({...map.apis[0],path:'/api/research/new'}),
    map=>{map.apis=[];},
    map=>{map.apis[0].path='/api/research/frameworks/gold';},
    map=>{map.apis[0].method='POST';},
    map=>{map.apis[0].source='app/research_web/integrations/routes.py';},
  ]) {
    const map=structuredClone(original);mutate(map);f.write(mapPath,map);
    const failed=run('--check');assert.notEqual(failed.status,0);
    assert.equal(fs.readFileSync(path.join(f.root,artifact),'utf8'),initial);
  }
  f.write(mapPath,original);fs.unlinkSync(path.join(f.root,artifact));
  assert.notEqual(run('--check').status,0);
  assert.equal(fs.existsSync(path.join(f.root,artifact)),false);
  original.apis[0].path='/api/research/frameworks/gold';f.write(mapPath,original);
  assert.equal(run().status,0);assert.equal(run('--check').status,0);
  const generated=fs.readFileSync(path.join(f.root,artifact),'utf8');
  assert.match(generated,/研究框架/);assert.match(generated,/frameworks\/gold/);
  assert.equal(run().status,0);
  assert.equal(fs.readFileSync(path.join(f.root,artifact),'utf8'),generated);
});

test('reading workbench retains canonical entries and adds accessible reading controls', t => {
  const f=fixture(t);
  const index=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/index.html'),'utf8');
  assert.match(index,/aria-label="架构阅读目录"/);
  assert.match(index,/id="architecture-search"/);
  assert.match(index,/id="architecture-theme"/);
  assert.match(index,/id="architecture-density"/);
  assert.match(index,/id="reading-status"[^>]*role="status"/);
  assert.match(index,/id="top"/);
  assert.match(index,/id="module-runtime"/);
  assert.match(index,/<details[^>]*id="module-runtime-code"/);
  for(const id of ids) assert.match(index,new RegExp(`class="[^"]*card[^"]*"[^>]*href="${id}\\.html"`));
  assert.match(index,/源码与测试位置/);
  assert.match(index,/prefers-reduced-motion/);
  assert.match(index,/@media\(max-width:720px\)\{[^}]*\.shell\{display:block\}/);
  assert.match(index,/@media\(max-width:720px\)[\s\S]*?\.sidebar\{display:none\}/);
  assert.match(index,/@media\(max-width:720px\)[\s\S]*?\.mobile-nav\{display:block/);
  assert.doesNotMatch(index,/localStorage|scrollIntoView|https:\/\/.*\.css|\[图预览待接入\]/);
});

test('reading controls are driven by escaped inventory rather than hardcoded module names', t => {
  const f=fixture(t), map=f.read(mapPath);
  map.reading={levels:[{id:'overview',title:'总览'},{id:'details',title:'细节'}],modules:[{id:'runtime',group:'runtime',title:'<img src=x onerror=bad()>',summary:'"<script>bad()</script>',category:'研究会话与 Runtime'}]};
  map.diagrams[0].level='overview';f.write(mapPath,map);
  assert.equal(spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'}).status,0);
  const index=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/index.html'),'utf8');
  assert.match(index,/data-reading-search="[^"]*app\/research_web\/main\.py/);
  assert.match(index,/&lt;img src=x/);
  assert.doesNotMatch(index,/<img src=x|<script>bad\(\)/);
  assert.match(index,/id="overview"/);
  assert.match(index,/id="details"/);
});

test('product brand is embedded as its original bounded PNG bytes and rejects aliases', t => {
  const f=fixture(t), asset='app/research_web/ui/assets/brand/brand-mark.png';
  f.write('app/research_web/ui/shell.mjs','// product brand consumer');
  const run=()=>spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});
  assert.notEqual(run().status,0,'a product shell without its approved asset must fail');
  const bytes=fs.readFileSync(new URL('../../app/research_web/ui/assets/brand/brand-mark.png',import.meta.url));
  fs.mkdirSync(path.dirname(path.join(f.root,asset)),{recursive:true});fs.writeFileSync(path.join(f.root,asset),bytes);
  assert.equal(run().status,0);
  const index=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/index.html'),'utf8');
  assert.ok(index.includes(`data:image/png;base64,${bytes.toString('base64')}`));
  fs.unlinkSync(path.join(f.root,asset));fs.symlinkSync(new URL('../../app/research_web/ui/assets/brand/brand-mark.png',import.meta.url),path.join(f.root,asset));
  assert.notEqual(run().status,0,'asset path aliases must fail closed');
});

test('reading script filters source paths, reports empty state, handles opaque themes and reveals hash targets', t => {
  const f=fixture(t);
  const index=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/index.html'),'utf8');
  const script=index.match(/<script>([\s\S]*?)<\/script>/)?.[1];
  assert.ok(script,'the reading page needs its own local interaction script');
  const events=new Map();
  const control=(value='')=>({value,hidden:false,disabled:false,textContent:'',addEventListener(type,handler){events.set(this.id+':'+type,handler);},focus(){this.focused=true;}});
  const controls=Object.fromEntries(['architecture-search','architecture-theme','architecture-density','reading-status','reading-empty','reading-error'].map(id=>[id,{...control(id==='architecture-theme'?'auto':id==='architecture-density'?'comfortable':''),id}]));
  const section={hidden:false,querySelector(){return entries.find(x=>!x.hidden)||null;},querySelectorAll(){return entries;},id:'details'};
  const entries=[
    {id:'diagram-first',hidden:false,dataset:{readingSearch:'runtime protocol',readingKind:'diagram'}},
    {id:'module-runtime',hidden:false,dataset:{readingSearch:'runtime app/research_web/main.py',readingKind:'module'}},
  ];
  for(const entry of entries) entry.closest=()=>section;
  const code={id:'module-runtime-code',tagName:'DETAILS',open:false,hidden:false,closest(){return section;},getBoundingClientRect(){return {top:30};}};
  const root={dataset:{}};const docEvents=new Map();
  const document={documentElement:root,getElementById(id){return controls[id]||entries.find(x=>x.id===id)|| (id===code.id?code:null);},querySelectorAll(selector){if(selector==='.reading-entry')return entries;if(selector==='main > section')return [section];return [];},addEventListener(type,handler){docEvents.set(type,handler);}};
  const windowEvents=new Map();const window={scrollY:0,scrollTo(){},addEventListener(type,handler){windowEvents.set(type,handler);}};
  const media={matches:true,addEventListener(){}};const location={hash:'',search:'',href:'http://localhost/docs/index.html'};
  const history={replaceState(_state,_title,url){location.href=url;}};
  runInNewContext(script,{document,window,location,history,URL,URLSearchParams,matchMedia:()=>media,console});
  assert.equal(root.dataset.theme,'dark');
  controls['architecture-theme'].value='light';events.get('architecture-theme:change')();assert.equal(root.dataset.theme,'light');
  assert.equal(new URL(location.href).searchParams.get('theme'),'light');
  controls['architecture-density'].value='compact';events.get('architecture-density:change')();assert.equal(root.dataset.density,'compact');
  controls['architecture-search'].value='MAIN.PY';events.get('architecture-search:input')();
  assert.equal(entries[0].hidden,true);assert.equal(entries[1].hidden,false);assert.equal(section.hidden,false);assert.match(controls['reading-status'].textContent,/1.*模块/);
  controls['architecture-search'].value='not-present';events.get('architecture-search:input')();assert.equal(section.hidden,true);assert.equal(controls['reading-empty'].hidden,false);
  location.hash='#module-runtime-code';windowEvents.get('hashchange')();assert.equal(code.open,true);assert.equal(section.hidden,false);assert.equal(controls['architecture-search'].value,'');
  // A source detail can be hidden by its article while another entry keeps the section visible.
  code.closest=selector=>selector==='.reading-entry'?entries[1]:section;
  controls['architecture-search'].value='protocol';events.get('architecture-search:input')();assert.equal(section.hidden,false);assert.equal(entries[1].hidden,true);
  windowEvents.get('hashchange')();assert.equal(entries[1].hidden,false);assert.equal(controls['architecture-search'].value,'');
  let prevented=false;docEvents.get('keydown')({key:'k',metaKey:true,preventDefault(){prevented=true;}});assert.equal(prevented,true);assert.equal(controls['architecture-search'].focused,true);
});

test('architecture gate detects equal-count stale Atlas entries', async t => {
  const f=fixture(t);
  const file='outputs/research-web-architecture/api-atlas.html';
  f.write(file,fs.readFileSync(path.join(f.root,file),'utf8').replaceAll('/api/research/runtime','/api/research/stale'));
  assert.ok((await check(f)).violations.some(item=>item.code==='generated_artifact_stale' && item.path===file));
});

test('removing one API from a nonempty inventory detects residual output', t => {
  const f=fixture(t);const map=f.read(mapPath);
  map.apis.push({...map.apis[0],path:'/api/research/obsolete'});f.write(mapPath,map);
  const run=(...args)=>spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root,...args],{encoding:'utf8'});
  assert.equal(run().status,0);map.apis.pop();f.write(mapPath,map);
  assert.notEqual(run('--check').status,0);assert.equal(run().status,0);
  assert.doesNotMatch(fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/api-atlas.html'),'utf8'),/obsolete/);
  assert.equal(run('--check').status,0);
});

test('API display text is escaped and unsafe methods or source paths are rejected', t => {
  const f=fixture(t);const map=f.read(mapPath);
  const run=()=>spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});
  map.apis[0].path='/api/research/<img src=x onerror=alert(1)>';f.write(mapPath,map);
  assert.equal(run().status,0);
  const html=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/api-atlas.html'),'utf8');
  assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img src=x/);
  for(const [key,value] of [['method','GET onclick=x'],['source','../private'],['source','https://elsewhere.invalid/x'],['source','app/research_web/x".py']]) {
    const bad=structuredClone(map);bad.apis[0][key]=value;f.write(mapPath,bad);assert.notEqual(run().status,0);
  }
});

test('new registered diagrams still require artifacts and same-hash review evidence', async t => {
  const f=fixture(t);const map=f.read(mapPath);const added={...map.diagrams[0],id:'11-extra-view'};
  for(const [field,suffix] of [['artifact','.html'],['receipt','.receipt.json'],['visualReceipt','.visual-check.json']]) added[field]=`outputs/research-web-architecture/${added.id}${suffix}`;
  map.diagrams.push(added);f.write(mapPath,map);
  const result=await check(f);
  assert.ok(result.violations.some(item=>item.code==='reference_missing' && item.path===added.artifact));
  assert.ok(result.violations.some(item=>item.code==='human_review'));
  assert.ok(!result.violations.some(item=>item.code==='artifact_boundary'),'registered safe filenames remain canonical');
});

test('generator rejects dangling output and log symlinks without writing outside the project', t => {
  for(const file of ['outputs/research-web-architecture/index.html','outputs/research-web-architecture/api-atlas.html','logs/research-api-atlas.jsonl']) {
    const f=fixture(t);
    const outside=fs.mkdtempSync(path.join(os.tmpdir(),'research-atlas-outside-'));
    t.after(()=>fs.rmSync(outside,{recursive:true,force:true}));
    const target=path.join(outside,'not-created');
    const output=path.join(f.root,file);
    fs.unlinkSync(output);fs.symlinkSync(target,output);
    const result=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root],{encoding:'utf8'});
    assert.notEqual(result.status,0,file);
    assert.equal(fs.existsSync(target),false,file);
  }
});

test('fixed documentation names reject missing, extra and duplicate registered-view routes', async () => {
  const {checkDocumentNames}=await import(checkerURL);
  const sourceFor=names=>`DOCUMENT_NAMES = frozenset(f"{name}.html" for name in (${names.map(name=>JSON.stringify(name)).join(',')},))`;
  const valid=['index','api-atlas','api-manual',...CENTER_DOCUMENT_NAMES,'00-system-overview','01-deployment'];
  assert.deepEqual(checkDocumentNames(sourceFor(valid),valid.slice(2)),[]);
  for(const names of [valid.slice(0,-1),[...valid,'private'],[...valid,'index']]) {
    assert.equal(checkDocumentNames(sourceFor(names),valid.slice(2))[0].code,'documentation_inventory');
  }
});

test('product overview cannot disappear with the optional legacy fixture reading metadata', async t => {
  const f=fixture(t);const map=f.read(mapPath);
  map.diagrams=map.diagrams.filter(diagram=>diagram.id!=='00-system-overview');
  map.groups[0].diagrams=map.groups[0].diagrams.filter(id=>id!=='00-system-overview');f.write(mapPath,map);
  assert.ok((await check(f)).violations.some(item=>item.code==='diagram_inventory'));
});

test('product documentation cannot lose the layered reading metadata', t => {
  const f=fixture(t);f.write('app/research_web/documentation.py','# production document surface fixture');
  const result=spawnSync(process.execPath,[fileURLToPath(atlasURL),f.root,'--check'],{encoding:'utf8'});
  assert.notEqual(result.status,0);assert.match(result.stderr,/product reading metadata is required/);
});

for (const file of [source,'app/research_web/runtime/guard.mjs','app/research_web/ui/styles.css','app/research_web/skills/demo/SKILL.md','app/research_web/runtime/research.cordis.yml']) {
  test(`changed source requires module documentation and review: ${file}`, async t => {
    const f=fixture(t); if(file!==source) {f.write(file,'changed'); const map=f.read(mapPath); map.groups[0].sources.push(file); f.write(mapPath,map);}
    const codes=(await check(f,[file])).violations.map(v=>v.code);
    assert.ok(codes.includes('module_document_not_changed')); assert.ok(codes.includes('review_not_changed'));
  });
}

test('explicit unchanged reason permits unchanged diagrams, but changed structure requires graph changes',async t=>{
  const f=fixture(t); assert.deepEqual((await check(f,[source,document,review])).violations,[]);
  f.write(review,'<!-- architecture-review {"group":"runtime","structure":"changed","reason":"Runtime now has a new API relationship.","diagrams":["01-deployment"]} -->');
  assert.ok((await check(f,[source,document,review])).violations.some(v=>v.code==='structure_diagram_not_changed'));
});

test('task-scoped architecture receipt replaces the cumulative review record', async t => {
  const f=fixture(t);const map=f.read(mapPath);delete map.reviewRecord;map.reviewReceiptDirectory='.ai/reports/';f.write(mapPath,map);
  const taskReport='.ai/reports/task.md';
  f.write(taskReport,'<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Only documentation wording changed; runtime relationships remain unchanged.","diagrams":[]} -->');
  assert.deepEqual((await check(f,[source,document,taskReport])).violations,[]);
  const missing=await check(f,[source,document]);
  assert.ok(missing.violations.some(v=>v.code==='review_not_changed' && v.path==='.ai/reports/'),JSON.stringify(missing));
});

function commitDocumentationBaseline(f) {
  const built = spawnSync(process.execPath, [fileURLToPath(atlasURL), f.root], {encoding: 'utf8'});
  assert.equal(built.status, 0, built.stderr);
  const git = (...args) => {
    const result = spawnSync('git', args, {cwd: f.root, encoding: 'utf8'});
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  };
  git('init', '-q');
  git('add', '.');
  git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'baseline');
  return git('rev-parse', 'HEAD');
}

test('registered nested tests require no duplicate documentation review', async t => {
  const f = fixture(t);
  const testFile = 'services/fixture/tests/runtime.test.mjs';
  const unrelated = 'services/fixture/test-helper.mjs';
  const map = f.read(mapPath);
  map.groups[0].sources.push('services/fixture/');
  map.groups[0].tests.push(testFile);
  f.write(testFile, '// baseline test');
  f.write(unrelated, '// baseline helper');
  f.write(mapPath, map);
  const base = commitDocumentationBaseline(f);
  f.write(testFile, '// changed test');
  assert.deepEqual((await check(f, [], base)).violations, []);
  f.write(unrelated, '// changed helper');
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
  f.write(unrelated, '// baseline helper');
  const newTest = 'services/fixture/tests/new.test.mjs';
  map.groups[0].tests.push(newTest);
  f.write(newTest, '// new test path');
  f.write(mapPath, map);
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
});

test('an updated owner document can carry a fresh unchanged-structure decision', async t => {
  const f = fixture(t);
  const map = f.read(mapPath);
  delete map.reviewRecord;
  map.reviewReceiptDirectory = '.ai/reports/';
  const related = 'docs/related.md';
  map.groups[0].documents.push(related);
  f.write(related, '# Related');
  f.write(mapPath, map);
  const prior = '<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"An old clarification left the module structure unchanged.","diagrams":[]} -->';
  f.write(document, '# Module\n\n' + prior);
  const base = commitDocumentationBaseline(f);
  f.write(source, '@app.get("/api/research/runtime")\nasync def runtime():\n    return {"active": True}\n');
  f.write(document, '# Module\n\nClarified existing response.\n\n' + prior);
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
  const decision = '<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"The diagnosed bug fix preserves the existing module and public contract.","diagrams":[]} -->';
  f.write(document, '# Module\n\n' + decision);
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
  f.write(document, '# Module\n\nClarified existing response.\n\n' + prior.replace('"group":"runtime"', '"group": "runtime"'));
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
  f.write(document, '# Module\n\nClarified existing response.\n\n' + decision);
  assert.deepEqual((await check(f, [], base)).violations, []);
  assert.ok((await check(f, [source, document])).violations.some(item => item.code === 'review_not_changed'));
  f.write(source, '@app.get("/api/research/new")\nasync def runtime():\n    return {}\n');
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'api_inventory'));
  map.apis[0].path = map.apis[0].declaredPath = '/api/research/new';
  f.write(mapPath, map);
  assert.ok((await check(f, [], base)).violations.some(item => item.code === 'review_not_changed'));
});

test('task-scoped architecture receipt requires a meaningful marker', async t => {
  const f=fixture(t);const map=f.read(mapPath);delete map.reviewRecord;map.reviewReceiptDirectory='.ai/reports/';f.write(mapPath,map);
  const taskReport='.ai/reports/task.md';f.write(taskReport,'# no architecture decision');
  const result=await check(f,[source,document,taskReport]);
  assert.ok(result.violations.some(v=>v.code==='review_invalid' && v.path==='.ai/reports/'),JSON.stringify(result));
});

const mutations = [
  ['old HTML after graph change','specification_hash',f=>f.write(f.read(mapPath).diagrams[0].source, {components:[{id:'new-node'}]})],
  ['changed HTML without new receipt','artifact_hash',f=>f.write(f.read(mapPath).diagrams[0].artifact,'changed')],
  ['stale API','api_inventory',f=>{const m=f.read(mapPath);m.apis[0].path='/api/research/deleted';f.write(mapPath,m);} ],
  ['new API omitted','api_inventory',f=>f.write(source,'@app.get("/api/research/runtime")\nasync def runtime(): pass\n@app.post("/api/research/new")\nasync def new(): pass')],
  ['wrong API prefix','api_inventory',f=>{const m=f.read(mapPath);m.apis[0].prefix='/wrong';f.write(mapPath,m);} ],
  ['unmounted router','api_unmounted',f=>{const m=f.read(mapPath);const s='app/research_web/routes.py';f.write(s,'router = APIRouter(prefix="/api/research")\n@router.get("/hidden")\nasync def hidden(): pass');m.groups[0].sources.push(s);m.apis.push({method:'GET',source:s,path:'/api/research/hidden',prefix:'/api/research',declaredPath:'/hidden'});f.write(mapPath,m);} ],
  ['missing source','reference_missing',f=>{const m=f.read(mapPath);m.groups[0].sources.push('app/research_web/missing.py');f.write(mapPath,m);} ],
  ['missing test','reference_missing',f=>{const m=f.read(mapPath);m.groups[0].tests=['tests/missing.py'];f.write(mapPath,m);} ],
  ['broken document link','link_missing',f=>f.write(document,'[broken](missing.md)')],
  ['broken document anchor','link_anchor_missing',f=>f.write(document,'[broken](#nonexistent)')],
  ['broken HTML entry link','link_missing',f=>f.write('outputs/research-web-architecture/index.html','<a href="missing.html">bad</a>')],
  ['unmapped new research module','source_unmapped',f=>f.write('app/research_web/unknown.py','new_module = True')],
  ['missing graph subject evidence','subject_unmapped',f=>{const m=f.read(mapPath);m.diagrams[0].evidence[0].subjects=['node'];f.write(mapPath,m);} ],
  ['stale human review hash','human_review',f=>{const m=f.read(mapPath);const h=f.read(m.visualReview);h.diagrams[0].artifactSha256='stale';f.write(m.visualReview,h);} ],
  ['duplicate human capture is not two reviewed screenshots','human_review',f=>{const m=f.read(mapPath);const h=f.read(m.visualReview);h.diagrams[0].captures.fill(h.diagrams[0].captures[0]);f.write(m.visualReview,h);} ],
  ['missing screenshot','reference_missing',f=>fs.unlinkSync(path.join(f.root,'outputs/research-web-architecture/01-deployment.1440x900.dark.png'))],
  ['only three viewports','visual_receipt',f=>{const p=f.read(mapPath).diagrams[0].visualReceipt;const v=f.read(p);v.containment.viewports.pop();f.write(p,v);} ],
  ['showcase warning','delivery_validation',f=>{const p=f.read(mapPath).diagrams[0].receipt;const v=f.read(p);v.validation.warnings=1;f.write(p,v);} ],
  ['incomplete diagram inventory','diagram_inventory',f=>{const m=f.read(mapPath);m.diagrams.pop();f.write(mapPath,m);} ],
  ['symlink reference','reference_unsafe',f=>{fs.unlinkSync(path.join(f.root,document));fs.symlinkSync(path.join(f.root,source),path.join(f.root,document));}],
];
for(const [name,code,mutate] of mutations) test(name,async t=>{const f=fixture(t);mutate(f);const result=await check(f);assert.ok(result.violations.some(v=>v.code===code),JSON.stringify(result));});

test('Git base includes committed, unstaged and untracked sources; invalid base fails closed',async t=>{
  const f=fixture(t); const git=(...args)=>{const result=spawnSync('git',args,{cwd:f.root,encoding:'utf8'});assert.equal(result.status,0,result.stderr);};
  git('init','-q');git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture');
  f.write('app/research_web/unknown.py','unknown = True');
  const {collectChangedFiles}=await import(checkerURL);
  assert.ok(collectChangedFiles(f.root,'HEAD').includes('app/research_web/unknown.py'));
  assert.throws(()=>collectChangedFiles(f.root,'missing-base'),/git/i);
});

test('project constraints delegates to the same architecture gate',async t=>{
  const f=fixture(t);configureReadmeReview(f);const configuration=f.read('.agents/project-constraints.json');configuration.researchArchitectureMap=mapPath;f.write('.agents/project-constraints.json',configuration);
  assert.deepEqual((await checkConstraints(f)).violations,[]);
  f.write(source,'@app.get("/api/research/deleted")\nasync def runtime(): pass');
  assert.ok((await checkConstraints(f)).violations.some(v=>v.code==='api_inventory'));
});

test('settings contains a fixed read-only architecture entry with opener isolation',()=>{
  const settings=fs.readFileSync(new URL('../../app/research_web/ui/settings.mjs',import.meta.url),'utf8');
  assert.match(settings,/href="\/api\/research\/documentation\/index\.html"/);
  assert.match(settings,/target="_blank" rel="noopener noreferrer"/);
});

for (const value of [null, false, 0, '', [], 'not a map']) {
  test(`invalid top-level map fails closed: ${JSON.stringify(value)}`, async t => {
    const f=fixture(t);f.write(mapPath,JSON.stringify(value));
    assert.ok((await check(f)).violations.some(item=>item.code==='map_schema'));
    const result=spawnSync(process.execPath,[fileURLToPath(checkerURL),'--project',f.root,'--changed-file',source],{encoding:'utf8'});
    assert.equal(result.status,1);
  });
}

for (const declaration of [
  '@app.get(path="/api/research/hidden")',
  '@app.get(summary="Hidden", path="/api/research/hidden")',
  '@app.get(\n    tags=["local", "docs"],\n    path="/api/research/hidden",\n)',
]) test(`keyword API cannot bypass inventory: ${declaration}`,async t=>{
  const f=fixture(t);f.write(source,`${fs.readFileSync(path.join(f.root,source),'utf8')}\n${declaration}\nasync def hidden(): pass\n`);
  assert.ok((await check(f)).violations.some(item=>item.code==='api_inventory' && item.message.includes('/api/research/hidden')));
});

test('a mapped keyword API remains valid',async t=>{
  const f=fixture(t);f.write(source,'@app.get(path="/api/research/runtime", tags=["research"])\nasync def runtime(): pass\n');
  assert.deepEqual((await check(f)).violations,[]);
});

for (const declaration of ['@app.get(PATH)', '@app.get(path=f"/api/research/{name}")', '@app.api_route("/api/research/hidden", methods=["GET"])']) {
  test(`unsupported API declaration fails explicitly: ${declaration}`,async t=>{
    const f=fixture(t);f.write(source,`${fs.readFileSync(path.join(f.root,source),'utf8')}\n${declaration}\nasync def hidden(): pass\n`);
    assert.ok((await check(f)).violations.some(item=>item.code==='api_declaration_unsupported'));
  });
}

for(const [field,suffix] of [['artifact','.html'],['receipt','.receipt.json'],['visualReceipt','.visual-check.json']]) {
  for(const value of [`outputs/research-web-architecture/../outside${suffix}`,`outputs/research-web-architecture/wrong-name${suffix}`]) {
    test(`fixed artifact boundary rejects ${field}: ${value}`,async t=>{
      const f=fixture(t);const map=f.read(mapPath);const original=map.diagrams[0][field];
      f.write(value,fs.readFileSync(path.join(f.root,original),'utf8'));map.diagrams[0][field]=value;f.write(mapPath,map);
      assert.ok((await check(f)).violations.some(item=>item.code==='artifact_boundary'));
    });
  }
}

function runCI(f,base,head) {
  const workflow=fs.readFileSync(new URL('../../.github/workflows/project-constraints.yml',import.meta.url),'utf8');
  const body=workflow.split('      - name: Enforce project constraints')[1].split('        run: |\n')[1].split('\n').map(line=>line.replace(/^          /,'')).join('\n');
  const script=body.replaceAll('${{ github.event.before }}',base).replaceAll('${{ github.event.pull_request.base.sha }}',base);
  const cli = fileURLToPath(new URL('../../.agents/project-constraints.mjs', import.meta.url));
  f.write('.agents/project-constraints.mjs', `import {execFileSync} from 'node:child_process';\nexecFileSync(process.execPath, [${JSON.stringify(cli)}, ...process.argv.slice(2)], {stdio:'inherit'});`);
  return spawnSync('bash',['-c',script],{cwd:f.root,encoding:'utf8',env:{...process.env,GITHUB_EVENT_NAME:'push',GITHUB_WORKSPACE:f.root,GITHUB_SHA:head,RUNNER_TEMP:f.root}});
}

test('actual CI shell stops when git diff cannot resolve the base',t=>{
  const f=fixture(t);configureReadmeReview(f);
  const result=runCI(f,'missing-base','HEAD');
  assert.notEqual(result.status,0,'git failure must not become zero changed files and a successful gate');
  assert.match(result.stderr,/git change detection failed/);
  assert.equal(result.stdout,'');
});

test('actual CI shell preserves NUL-delimited filenames as single arguments',t=>{
  const f=fixture(t);const git=(...args)=>{const result=spawnSync('git',args,{cwd:f.root,encoding:'utf8'});assert.equal(result.status,0,result.stderr);return result.stdout.trim();};
  git('init','-q');git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','base');const base=git('rev-parse','HEAD');
  configureReadmeReview(f);
  const filename='tests/space and\nnewline.mjs';f.write(filename,'export const value = 1;');git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','change');
  const result=runCI(f,base,'HEAD');assert.equal(result.status,0,result.stderr);
  assert.deepEqual(JSON.parse(result.stdout).checkedFiles.filter(file=>file.startsWith('tests/')), [filename]);
});


test('API directory preserves declaration rows and exposes accessible lookup controls', t => {
  const f=fixture(t), html=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/api-atlas.html'),'utf8');
  for(const id of ['search','category','method','theme','density','clear','result-count'])assert.match(html,new RegExp(`id="${id}"`));
  assert.match(html,/aria-label="API 领域目录"/);
  assert.match(html,/class="endpoint api"/);
  assert.match(html,/data-method="GET"/);
  assert.match(html,/没有匹配的接口。/);
  assert.match(html,/prefers-reduced-motion/);
  assert.doesNotMatch(html,/localStorage|scrollIntoView|Tweaks|data-layout|<iframe|fetch\(/);
});

test('API filters combine domain, method and search while counting duplicate declarations', t => {
  const f=fixture(t),html=fs.readFileSync(path.join(f.root,'outputs/research-web-architecture/api-atlas.html'),'utf8');
  const script=html.match(/<script>([\s\S]*?)<\/script>/)[1], events=new Map();
  const controls=Object.fromEntries(['search','category','method','theme','density','clear','result-domain','result-count','empty','atlas-error'].map(id=>[id,{value:'',hidden:true,addEventListener(type,fn){events.set(id+':'+type,fn);},focus(){this.focused=true;}}]));
  controls.theme.value='auto';controls.density.value='comfortable';controls.category.options=[{value:''},{value:'研究框架'}];
  const rows=[['GET','/frameworks','研究框架'],['GET','/frameworks','研究框架'],['POST','/frameworks','研究框架'],['GET','/runtime','Runtime']].map(([method,route,category])=>({dataset:{method,category,search:(method+' '+route+' main.py '+category).toLowerCase()},querySelector(){return {textContent:route};}}));
  const buttons=['','研究框架'].map(domain=>({dataset:{domain},classList:{toggle(){}},setAttribute(){},addEventListener(type,fn){events.set(domain+':'+type,fn);}}));
  const root={dataset:{}},media={matches:true,addEventListener(type,fn){events.set('media:'+type,fn);}};
  const document={documentElement:root,getElementById(id){return controls[id];},querySelectorAll(selector){return selector==='[data-domain]'?buttons:selector==='.endpoint'?rows:[];},addEventListener(type,fn){events.set('doc:'+type,fn);}};
  const location={search:'?theme=light&category='+encodeURIComponent('研究框架'),href:'http://localhost/docs/api-atlas.html?theme=light&category='+encodeURIComponent('研究框架')+'#api-list'};
  const history={replaceState(_state,_title,url){location.href=url;}};
  runInNewContext(script,{document,matchMedia:()=>media,location,history,URL,URLSearchParams,console});
  assert.equal(root.dataset.theme,'light');assert.equal(controls['result-count'].textContent,'2 个唯一接口 / 3 条声明');
  controls.theme.value='dark';events.get('theme:change')();assert.equal(root.dataset.theme,'dark');
  assert.equal(new URL(location.href).searchParams.get('category'),'研究框架');assert.equal(new URL(location.href).hash,'#api-list');
  controls.method.value='GET';events.get('method:change')();assert.equal(controls['result-count'].textContent,'1 个唯一接口 / 2 条声明');
  controls.search.value='MAIN.PY';events.get('search:input')();assert.equal(rows[0].hidden,false);assert.equal(rows[2].hidden,true);
  controls.search.value='absent';events.get('search:input')();assert.equal(controls.empty.hidden,false);
  events.get('clear:click')();assert.equal(controls['result-count'].textContent,'3 个唯一接口 / 4 条声明');assert.equal(controls.search.focused,true);
  controls.density.value='compact';events.get('density:change')();assert.equal(root.dataset.density,'compact');
  controls.theme.value='light';events.get('theme:change')();assert.equal(root.dataset.theme,'light');
});

// New private router must be imported and mounted by the verified gateway itself.
test('private relative routers require exact gateway include and verified CLI', async t => {
  const f=fixture(t);
  const gateway='app/research_web/multiuser/gateway.py';
  const plugin='app/research_web/multiuser/plugin_routes.py';
  f.write('app/research_web/multiuser/__main__.py', 'from .gateway import create_gateway\napp = create_gateway(store,pool)\nuvicorn.run(app, host="127.0.0.1")\n');
  f.write(gateway, 'from .plugin_routes import router as plugin_router\napp.include_router(plugin_router)\n');
  f.write(plugin, 'router = APIRouter(prefix="/api/server/plugins")\n@router.get("")\nasync def listing(): pass\n');
  assert.equal((await check(f)).violations.some(v=>v.code==='api_unmounted' && v.path===plugin),false);
  f.write(gateway, 'from .plugin_routes import router as plugin_router\n');
  assert.equal((await check(f)).violations.some(v=>v.code==='api_unmounted' && v.path===plugin),true);
});

test('deleting a mapped top-level research source passes once unmapped from map and reviewed', async t => {
  const f = fixture(t);
  const retired = 'app/research_web/intel_routes.py';
  f.write(retired, 'router = APIRouter(prefix="/api/research/intel")\n@router.get("/news")\nasync def news(): pass\n');
  const map = f.read(mapPath);
  map.groups[0].sources.push(retired);
  map.apis.push({method:'GET', path:'/api/research/intel/news', source:retired, declaredPath:'/news', prefix:'/api/research/intel'});
  f.write(mapPath, map);
  const base = commitDocumentationBaseline(f);

  fs.unlinkSync(path.join(f.root, retired));
  const updated = f.read(mapPath);
  updated.groups[0].sources = updated.groups[0].sources.filter(item => item !== retired);
  updated.apis = updated.apis.filter(item => item.source !== retired);
  f.write(mapPath, updated);
  const rebuilt = spawnSync(process.execPath, [fileURLToPath(atlasURL), f.root], {encoding: 'utf8'});
  assert.equal(rebuilt.status, 0, rebuilt.stderr);

  const unreviewed = await check(f, [], base);
  assert.equal(unreviewed.violations.some(v => v.code === 'source_unmapped'), false, JSON.stringify(unreviewed));
  assert.equal(unreviewed.violations.some(v => v.code === 'module_document_not_changed'), true, JSON.stringify(unreviewed));

  f.write(document, '# Module\n\nRetired legacy intel routes.\n');
  f.write(updated.reviewRecord, '<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Retired legacy intel routes without changing active diagram topology.","diagrams":[]} -->\n');
  const reviewed = await check(f, [], base);
  assert.deepEqual(reviewed.violations, []);
});
