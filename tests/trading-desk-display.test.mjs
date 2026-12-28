import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {classify} from '../trading/decision-state.mjs';
import {fresh} from '../trading/paper.mjs';

const js=readFileSync(new URL('../trading/desk.js',import.meta.url),'utf8');
const display=js.slice(js.indexOf('function explainDecision('),js.indexOf('function renderGuidance('));
function fixture(){
 const nodes={};
 const now=Date.now()/1000;
 const report={region:'IN',symbol:'NIFTY',market_status:'OPEN',session_start:now-500,session_end:now+600,
   bars:[{close:100}],price:100,quote_time:now-10,bar_close_time:now-15,verdict:'LONG_RESEARCH',
   stages:['Data steward','Session guard','Trend analyst','Setup analyst','Risk critic','Quote guard'].map(name=>({name,status:'pass'}))};
 const context={report,busy:false,sample:false,fresh,$:id=>nodes[id]??={}};
 runInNewContext(display,context);
 function render(extra={}){
   const d=classify({region:report.region,symbol:report.symbol,report,now,...extra});
   context.refreshEvidence(d);
   return Object.fromEntries(Object.entries(nodes).map(([id,n])=>[id,n.textContent]));
 }
 return {report,render};
}
test('desk distinguishes underlying price direction from verified option evidence',()=>{
 const {report,render}=fixture();
 assert.equal(render()['guided-underlying'],'Bullish bias');
 assert.equal(render()['guided-contract'],'Entry unconfirmed');
 report.verdict='BEARISH_RESEARCH';
 assert.equal(render()['guided-underlying'],'Bearish bias');
 report.stages[4].status='blocked';
 assert.equal(render()['guided-underlying'],'Risk critic blocked');
 assert.match(render()['guided-next'],/underlying stop/);
});
test('desk clears confidence and session context when a recent cached quote is stale or the session closes',()=>{
 const {report,render}=fixture();
 assert.equal(render().freshness,'Recent timestamp');
 report.stale_cache=true;
 assert.equal(render().freshness,'Stale / unknown');
 assert.equal(render()['guided-contract'],'No current review');
 assert.equal(render()['guided-underlying'],'Data unverified');
 report.stale_cache=false;
 const closed=render({closed:true});
 assert.equal(closed.session,'Market closed');
 assert.equal(closed['guided-contract'],'No entry check');
 assert.equal(closed.freshness,'Session closed');
});
