import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

function board() {
  const base = new URL('../../app/research_web/frameworks/embeds/jznc/', import.meta.url);
  const notice = {textContent:''};
  const window = {location:{href:'https://example.test/'}, fetch:async url=>{
    assert.equal(url, './snapshots.json');
    return new Response(readFileSync(new URL(url, base)));
  }};
  vm.runInNewContext(readFileSync(new URL('snapshot-shim.js',base),'utf8'), {
    window, URL, Response, document:{getElementById:()=>notice},
  });
  return {notice, read:async path=>(await window.fetch('/api/fw/jznc/'+path)).json()};
}

test('historical series keeps its original date and visible offline status',async()=>{
  const {notice, read}=board();
  const result=await read('series?id=DGS10&years=1');
  assert.equal(result.stale,true);
  assert.ok(result.data.length);
  assert.match(notice.textContent,/离线.*2026-10-16/);
});
for(const path of ['series?id=DGS10&years=7','kline?secid=101.GC00Y&years=7']) {
  test('no substitute period for '+path,async()=>{
    const {notice,read}=board();
    const result=await read(path);
    assert.equal(result.data.length,0);
    assert.equal(result.updatedAt,null);
    await read('quotes');
    assert.match(notice.textContent,/缺失/);
  });
}
