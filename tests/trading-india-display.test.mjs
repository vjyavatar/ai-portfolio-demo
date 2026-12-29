import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source=fs.readFileSync(new URL('../static/india.js',import.meta.url),'utf8');
function setup(){
  let now=Date.parse('2026-12-29T09:20:00+05:30');
  const context={URLSearchParams,location:{search:''},Date:class extends Date {static now(){return now}}};
  vm.runInNewContext(source.slice(0,source.indexOf('let pinned=')),vm.createContext(context));
  const q={symbol:'TCS',quality:'LIVE',session:'OPEN',provider_quality:'LIVE',as_of:new Date(now).toISOString(),
    verdict:{coverage:1,label:'Constructive',score:80,pillars:['trend','valuation','risk','momentum'].map(key=>({key,score:80,used:true,weight:.25}))}};
  return {q,read:()=>context.assessment(q),age:ms=>now+=ms};
}
test('stock research withdraws its verdict as an open snapshot ages',()=>{
  const {read,age}=setup();
  assert.match(read().rating,/Constructive/);
  age(90001);
  assert.equal(read().rating,'Limited evidence');
  assert.match(read().next,/Refresh/);
});
test('future, estimated, missing and ambiguous timestamps cannot support ratings',()=>{
  for(const as_of of [null,'bad','2026-12-28T14:00:00','2030-01-01T00:00:00Z']){
    const {q,read}=setup();q.as_of=as_of;
    assert.equal(read().rating,'Limited evidence');
  }
  const {q,read}=setup();q.as_of_estimated=true;
  assert.equal(read().rating,'Limited evidence');
});
test('partial ratings disclose gaps and inconsistent model values are withheld',()=>{
  const {q,read}=setup();
  q.verdict.pillars[2].used=false;
  assert.equal(read().rating,'Limited evidence');
  q.verdict.coverage=.75;
  assert.match(read().focus,/Risk/);
  assert.match(read().rating,/Constructive/);
  q.verdict.score=99;
  assert.equal(read().rating,'Limited evidence');
});
test('last closes are historical, delayed quotes and indices cannot grant current ratings',()=>{
  const {q,read}=setup();
  q.quality='LAST_CLOSE';q.session='CLOSED';
  assert.match(read().rating,/At last close/);
  q.quality='DELAYED';
  assert.equal(read().rating,'Limited evidence');
  q.symbol='NIFTY';
  assert.equal(read().rating,'Index overview');
});
test('contradictory rating label cannot override the evidence',()=>{
 const {q,read}=setup();
 q.verdict.label='Defensive';
 assert.equal(read().rating,'Limited evidence');
});
test('source age and rating notice agree at expiry and never label a future quote as recent',()=>{
  const now=Date.parse('2026-12-29T09:20:00+05:30');
  const context={URLSearchParams,location:{search:''},Date:class extends Date {static now(){return now}}};
  vm.runInNewContext(source.slice(0,source.indexOf('let pinned=')),vm.createContext(context));
  const {q}=setup();
  const message=()=>context.reviewState(q,context.assessment(q));
  assert.equal(message(),'');
  q.as_of=new Date(now-90000).toISOString();
  assert.equal(context.quoteAge(q),'90s ago');
  assert.match(message(),/Current view unavailable/);
  q.as_of=new Date(now+2000).toISOString();
  assert.equal(context.quoteAge(q),'');
  assert.match(message(),/Time unverified/);
});
