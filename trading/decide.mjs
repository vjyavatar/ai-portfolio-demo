import {assess,monitor,chainOK,symbols,referenceStrike,usableBook,spotOK} from './plan.mjs?v=20261229-evidence';
const el=id=>document.getElementById(id);
const show=(id,v)=>{if(el(id).textContent!==v)el(id).textContent=v};
const fmt=x=>Number.isFinite(x)&&x>0?x.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const time=x=>Number.isFinite(x)&&x>0?new Date(x*1000).toLocaleString('en-IN',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',timeZone:'Asia/Kolkata',hour12:false})+' IST':'time unknown';
const now=()=>Date.now()/1000;
const query=new URLSearchParams(location.search).get('sym');
let lastAlert;
let sym=symbols.includes(query)?query:'NIFTY',report,chain,plan,ended,previous,controller,next=0,waiting=false;
const labels=['Index quote','5-minute setup','Chain & spot','Bid / ask quality'];
function alertChange(message){
  if(el('voice').checked&&window.speechSynthesis&&!document.hidden){
    speechSynthesis.cancel();speechSynthesis.speak(new SpeechSynthesisUtterance(sym+'. '+message));
  }
}
let tableKey;
function table(){
  const t=now(),valid=chainOK(chain,sym,t);
  const key=valid?JSON.stringify([sym,chain.expiry,chain.spot_feed_time,assess(report,chain,sym,t).gates[2],chain.rows.map(row=>[row.strike,...[row.call,row.put].map(l=>usableBook(l,t)?[l.bid,l.ask]:null)]),spotOK(report,sym,t)]):null;
  if(key&&key===tableKey)return;
  tableKey=key;

  el('table').hidden=!valid;
  show('expiry',valid?'Expiry · '+chain.expiry:'Option chain');
  show('feed',valid?chain.source+' · '+chain.rows.length+(chain.rows.length===1?' strike':' strikes')+' · Spot time '+time(chain.spot_feed_time)+' · Snapshot only':
    waiting?'Checking contract availability…':'No verified contracts. Premiums and strikes are unavailable.');
  const body=document.querySelector('tbody');body.replaceChildren();
  if(!valid)return;
  const spot=report?.price||chain.spot;
  const rows=[...chain.rows].sort((a,b)=>Math.abs(a.strike-spot)-Math.abs(b.strike-spot)).slice(0,5);
  const nearest=spotOK(report,sym,t)&&assess(report,chain,sym,t).gates[2]?referenceStrike(chain.rows,spot,chain.spot):null;
  function quoteCell(tr,leg){
    const cell=tr.insertCell();
    if(!usableBook(leg,t)){cell.textContent='—';return}
    cell.textContent=fmt(leg.bid)+' / '+fmt(leg.ask);
    const spread=100*(leg.ask/leg.bid-1);
    const detail=document.createElement('span');
    detail.className='spread';
    detail.textContent=(Number.isFinite(spread)?spread.toFixed(2)+'%':'Unavailable')+' spread';
    cell.append(detail);
  }
  for(const row of rows.sort((a,b)=>a.strike-b.strike)){
    const tr=body.insertRow();if(row===nearest&&spot)tr.className='near';
    quoteCell(tr,row.call);
    const strike=tr.insertCell();strike.textContent=fmt(row.strike);
    if(row===nearest){
      const ref=document.createElement('span');ref.className='spread';ref.textContent='Reference';
      strike.append(ref);
    }
    quoteCell(tr,row.put);
  }
}
function nextStep(title,state){
  if(ended)return 'Clear the watch before evaluating another setup.';
  if(title==='Monitoring paused')return 'Check the current index directly with your broker.';
  if(plan)return 'Watch the frozen stop and target. Refreshes can miss moves between checks.';
  if(waiting)return 'Waiting for the data sources to respond.';
  if(title==='Outside session')return 'Recheck during the next regular session after a five-minute candle closes.';
  return [
    'Refresh the index and verify the source time before considering a direction.',
    'Wait for the next completed five-minute candle, then check the setup again.',
    'Refresh the index and chain together. Check the expiry and available strikes.',
    'Check the current spread, volume and open interest with your broker.'
  ][state.gates.indexOf(false)]||'Track the index on paper. The stop and target apply to the index, not the option premium.';
}
let lastChecks='';
function paint(){
  const t=now(),state=assess(report,chain,sym,t),p=plan||state.plan;
  if(!report&&waiting){state.title='Checking index…';state.why='Waiting for the latest index quote and closed candles.'}
  if(!report&&!waiting){state.title='No entry';state.why='Index data unavailable. Refresh to check again.'}
  let title=state.title,why=state.why;
  if(plan){
    title=ended||monitor(plan,report,t);
    if(!['Tracking index','Monitoring paused'].includes(title))ended=title;
    why=ended?'Paper watch finished. Clear it to check a new setup.':
      title==='Monitoring paused'?'Fresh index quote missing. Check your broker directly.':
      'Watching the original index levels. Check your broker for actual option prices.';
  }
  if(title!==previous&&(plan||p)&&title!==lastAlert){
    alertChange(title);lastAlert=title;
  }
  if(!waiting&&!plan&&!p)lastAlert=null;
  previous=title;
  show('quality',plan?'PAPER WATCH':spotOK(report,sym,t)?'RECENT INDEX QUOTE':report?.price?'REFERENCE ONLY · NOT CURRENTLY VERIFIED':'NO VERIFIED PRICE');
  const elapsed=t-report?.quote_time;
  show('elapsed',Number.isFinite(report?.quote_time)&&report.quote_time>0&&elapsed>=0?
    (plan?'Index quote · ':'')+(elapsed<120?Math.floor(elapsed)+'s':elapsed<3600?Math.floor(elapsed/60)+'m':Math.floor(elapsed/3600)+'h')+' ago':'Quote time unavailable');
  show('instruction',nextStep(title,state));
  show('check-label',plan?'LATEST CHECKS · WATCH LEVELS FROZEN':'DECISION CHECKS');
  document.querySelector('.levels').hidden=!p;
  el('unit').hidden=!p;
  el('track').hidden=!p;
  show('progress',state.gates.filter(Boolean).length+' of 4 checks passed');
  const key=state.gates.join();
  if(key!==lastChecks){
    lastChecks=key;
    Array.from(el('meter').children).forEach((node,i)=>node.classList.toggle('ok',state.gates[i]));
    renderChecks(state);
  }
  show('title',title);show('why',why);
  el('decision').classList.toggle('ready',!!state.plan&&!plan);
  show('price',fmt(report?.price)+(report?.price&&!report?.quote_time?' *':''));show('market',sym+' · '+(sym==='SENSEX'?'BSE':'NSE')+' / POINTS');
  for(const k of ['entry','stop','target'])show(k,fmt(p?.[k]));
  const distance=el('distance');
  const showRisk=!!p&&!ended&&title!=='Monitoring paused';
  distance.hidden=!showRisk||!plan;
  el('risk-view').hidden=!showRisk;
  if(showRisk){
    const risk=Math.abs(p.entry-p.stop),reward=Math.abs(p.target-p.entry);
    const ratio=reward/risk;
    show('risk-summary',(plan?'At trigger · ':'')+'Risk '+fmt(risk)+' pts · Reward '+fmt(reward)+' pts · '+fmt(ratio)+'× risk');
    el('risk-view').hidden=!Number.isFinite(ratio);
    el('risk-bar').firstElementChild.style.width=(risk/(risk+reward)*100)+'%';
    if(plan)show('distance',fmt(Math.abs(report.price-p.stop))+' pts to stop · '+fmt(Math.abs(p.target-report.price))+' pts to target');
  }
  show('unit',p?(p.up?'CE':'PE')+' · '+fmt(p.strike)+' reference strike · '+p.expiry+' · Index levels only':'Index points only · No option premium forecast');
  el('track').disabled=!p||(!plan&&waiting);show('track',plan?'Clear watch':'Track paper setup');
  show('next',report?'Index · '+(report.quote_source||report.source||'Unverified')+' · '+(report.quote_time?time(report.quote_time):'* time unverified')+
    ' / Last 5m close · '+time(report.bar_close_time):'No verified source yet.');
  show('source',waiting?'Fetching chain…':chainOK(chain,sym,t)?'₹ per unit · Dashes mean missing, invalid or outdated quotes. Individual bid and ask times are unverified.':'No synthetic prices used.');
}
function renderChecks(state){
  el('checks').replaceChildren(...labels.map((label,i)=>{
    const li=document.createElement('li'),tag=document.createElement('b');
    const pending=state.gates.indexOf(false)===i;
    tag.className=state.gates[i]?'pass':pending?'hold':'';
    tag.textContent=state.gates[i]?'Passed':pending?'Wait':'Pending';
    li.append(label,tag);return li;
  }));
}
async function get(path,signal,timeout){
  try{
    const res=await fetch('/api/'+path,{cache:'no-store',signal:AbortSignal.any([signal,AbortSignal.timeout(timeout)])});
    const data=res.ok?await res.json():null;
    return data?.symbol===sym&&data.region==='IN'&&data.currency==='INR'?data:null;
  }catch{return null}
}
async function load(){
  controller?.abort();controller=new AbortController();const {signal}=controller;
  next=now()+60;waiting=true;el('refresh').disabled=true;
  if(!plan){report=chain=null;paint();table()}
  const suffix='?region=IN&symbol='+sym;
  fetch('/api/live/health',{signal:AbortSignal.any([signal,AbortSignal.timeout(9000)]),cache:'no-store'})
    .then(r=>r.ok?r.json():null).then(d=>{
      if(!signal.aborted)show('feed-status',d?.angel_login_ok===false?'Angel One login unavailable. Live premiums are unconfirmed.':d?.angel_one_configured===false?'Broker feed not configured.':'');
    }).catch(()=>{if(!signal.aborted)show('feed-status','Broker status unavailable.');});
  const request=get('existing-option-chain'+suffix,signal,55000);
  const data=await get('trading-desk/research'+suffix,signal,25000);
  if(signal.aborted)return;
  report=data; chain=null;tableKey=null;table();paint();
  const snapshot=await request;
  if(signal.aborted)return;
  chain=snapshot;waiting=false;el('refresh').disabled=false;paint();table();
}
function choose(s){
  window.speechSynthesis?.cancel();sym=s;report=chain=plan=ended=previous=lastAlert=null;
  show('feed-status','');
  history.replaceState(null,'','?sym='+s);
  el('desk').href='/trading/?region=IN&sym='+s;
  for(const b of el('tabs').children)b.setAttribute('aria-pressed',b.textContent===s);
  load();paint();table();
}
for(const b of el('tabs').children)b.onclick=()=>{if(sym!==b.textContent)choose(b.textContent)};
el('track').onclick=()=>{
  if(!plan&&waiting)return;
  plan=plan?null:assess(report,chain,sym,now()).plan;ended=null;paint();
};
el('refresh').onclick=load;
el('voice').disabled=!window.speechSynthesis;
el('voice').onchange=()=>{if(el('voice').checked)alertChange('Voice alerts on');else speechSynthesis.cancel()};
function tick(){
  if(document.hidden)return;
  if(chain)table();
  if(el('auto').checked&&!waiting&&now()>=next)load();
  show('clock',waiting?'Refreshing…':el('auto').checked?'Next check in '+Math.max(0,Math.ceil(next-now()))+'s':'Manual refresh');
  paint();
}
document.addEventListener('visibilitychange',tick);
choose(sym);tick();setInterval(tick,1000);
