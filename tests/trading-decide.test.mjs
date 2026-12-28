import {test} from 'node:test';
import assert from 'node:assert/strict';
import {assess,monitor} from '../trading/plan.mjs';
const t=1798429801, symbol='NIFTY',identity={symbol,region:'IN',currency:'INR'};
const r={...identity,market_status:'OPEN',session_start:t-3600,session_end:t+7200,
 quote_time:t-1,price:25000,price_kind:'SOURCE_QUOTE',quote_source:'angel',candle_source:'angel',
 verdict:'LONG_RESEARCH',bar_close_time:t-2,scenario:{entry:25000,stop:24980,target:25040,kind:'UNDERLYING_ONLY'},
 stages:['Data steward','Session guard','Trend analyst','Setup analyst','Risk critic','Quote guard','Research coordinator']
 .map(name=>({name,status:'pass'})).concat({name:'Independent review',status:'watch'})};
const leg={feed_time:t-1,bid:80,ask:81,volume:450,oi:1234};
const c={...identity,source:'Angel One SmartAPI',status:'SNAPSHOT',spot:25002,spot_feed_time:t-1,
 expiry:'2027-01-05',rows:[{strike:25000,call:leg,put:leg}]};
const run=(a={},b={})=>assess({...r,...a},{...c,...b},symbol,t);
test('paper CE and PE use distinct stops and targets',()=>{
 const ce=run().plan;assert.equal(ce.up,true);
 const pe=run({verdict:'BEARISH_RESEARCH',scenario:{...r.scenario,target:24960,stop:25020}}).plan;
 assert.equal(pe.up,false);
 for(const p of [ce,pe]){
  assert.equal(monitor(p,{...r,price:p.target},t),'Target reached');
  assert.equal(monitor(p,{...r,price:p.stop},t),'Stop reached');
  assert.equal(monitor(p,r,t+100),'Monitoring paused');
  assert.equal(monitor(p,r,p.end),'Session ended');
 }
});
test('closed, stale or incomplete reports cannot produce a watch',()=>{
 for(const patch of [{market_status:'CLOSED'},{quote_time:t+1},{quote_time:t-100},{stale_cache:true},
  {price_kind:'LAST_CLOSED_BAR'},{symbol:'SENSEX'},{stages:[]},{bar_close_time:t-301},{candle_stale:true},
  {scenario:{...r.scenario,stop:r.price}},{verdict:'WAIT'}])assert.equal(run(patch).plan,null);
});
test('chain identity, timing and liquidity checks fail closed',()=>{
 for(const patch of [{source:'NSE'},{currency:'USD'},{symbol:'BANKNIFTY'},{spot:23000},{expiry:'2026-02-10'},
  {spot_feed_time:null},{rows:[]},{rows:c.rows.concat(c.rows)},{rows:[{strike:25000,call:null}]}])
  assert.equal(run({},patch).plan,null);
 for(const change of [{bid:0},{bid:90},{ask:90},{oi:null},{feed_time:t-100},{feed_time:t+3},{volume:0}])
  assert.equal(run({},{rows:[{strike:25000,call:{...leg,...change}}]}).plan,null);
});

test('incomplete and ambiguous strike coverage cannot start a watch',()=>{
 const rows=[25000,25050].map(strike=>({strike,call:leg,put:leg}));
 const at=price=>({price,scenario:{...r.scenario,entry:price}});
 assert.equal(run({},{rows:[{strike:30000,call:leg}]}).plan,null);
 assert.equal(run(at(25024),{rows,spot:25026}).plan,null);
 assert.equal(run(at(25025),{rows,spot:25025}).plan,null);
 assert.equal(run(at(25024),{rows,spot:25023}).plan.strike,25000);
});
test('conflicting directions and missing session bounds cannot start a watch',()=>{
 for(const patch of [{bias:'BEARISH'},{bias:'MIXED'},{session_start:null},{quote_source:' '}])
  assert.equal(run(patch).plan,null);
 assert.match(run({bar_close_time:t-300}).why,/five-minute/);
});
import {usableBook} from '../trading/plan.mjs';
test('displayed bids expire at 90s and reject crossed or malformed prices',()=>{
 assert.equal(usableBook({...leg,feed_time:t-89},t),true);
 for(const patch of [{feed_time:t-90},{feed_time:null},{feed_time:t+1},{bid:82},{bid:'80'},{ask:0}])
  assert.equal(usableBook({...leg,...patch},t),false);
});
