const $ = id => document.getElementById(id);
const set = (id, text) => { $(id).textContent = text; };
const num = Number.isFinite;
const fmt = v => num(v) ? v.toLocaleString("en-IN", {maximumFractionDigits:2}) : "—";
const money = v => num(v) ? "₹" + fmt(v) : "—";
const pct = v => num(v) ? (v>0?"+":"") + fmt(v) + "%" : "—";
const ist = v => new Date(v).toLocaleString("en-IN",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Kolkata"})+" IST";
const valid = s => /^[A-Z][A-Z0-9-]{0,19}$/.test(s);
const indices = ["NIFTY","BANKNIFTY","SENSEX"];
const stocks = ["RELIANCE","HDFCBANK","TCS","INFY","SBIN"];
const params = new URLSearchParams(location.search);
let trading = params.get("mode")==="trading", symbol, seq=0, snapshot, active, researchId=0;
function fields(id, rows) {
  $(id).replaceChildren(...rows.map(([label,value])=>{
    const row=document.createElement("div"), b=document.createElement("b");
    b.textContent=value; row.append(label,b); return row;
  }));
}
function quoteTime(q){
  if(q.as_of_estimated || typeof q.as_of!=="string" || !/(Z|[+-]\d\d:\d\d)$/.test(q.as_of))return null;
  const time=Date.parse(q.as_of);
  return num(time)&&time<=Date.now()?time:null;
}
function freshness(q) {
  if(q.quality==="STALE") return "Cached · stale";
  if(q.quality==="LAST_CLOSE") return "Last close";
  if(q.quality==="DELAYED" || q.delay_seconds>0 || q.provider_quality==="DELAYED") return "Delayed";
  const time=quoteTime(q);
  if(time===null)return "Time unverified";
  const age=Date.now()-time;
  if(age>=90000) return "Stale snapshot";
  return q.quality==="LIVE" && q.provider_quality==="LIVE" && q.session==="OPEN" ? "Recent quote" : "Unverified";
}
const measureNames={trend:"Trend",valuation:"Valuation",momentum:"Momentum",risk:"Risk"};
const known=item=>item?.used===true&&num(item.score)&&item.score>=0&&item.score<=100;
function assessment(q){
  const v=q.verdict||{};
  const rows=Array.isArray(v.pillars)?v.pillars:[];
  const measures=Object.keys(measureNames).map(key=>rows.find(item=>item?.key===key));
  const used=measures.filter(known);
  const missing=measures.map((item,i)=>known(item)?null:Object.values(measureNames)[i]).filter(Boolean);
  const validWeights=rows.length===4&&measures.every(m=>num(m?.weight)&&m.weight>0);
  const sum=items=>items.reduce((total,m)=>total+m.weight,0);
  const weight=validWeights?sum(used)/sum(measures):null;
  const coverage=validWeights&&num(v.coverage)&&Math.abs(weight-v.coverage)<0.005&&v.coverage<=1&&v.coverage>=0?weight:null;
  const score=used.length?used.reduce((total,m)=>total+m.weight*m.score,0)/sum(used):null;
  // The backend labels unrounded scores and publishes one decimal place.
  const bands={Constructive:[72,100],Balanced:[58,72],Cautious:[45,58],Defensive:[0,45]};
  const enough=coverage!==null&&coverage>=.75&&num(v.score)&&v.score>=0&&v.score<=100&&num(score)&&Math.abs(score-v.score)<=.11&&
    Object.hasOwn(bands,v.label)&&v.score>=bands[v.label][0]&&v.score<=bands[v.label][1];
  const recent=freshness(q)==="Recent quote";
  const lastClose=q.quality==="LAST_CLOSE"&&q.session!=="OPEN"&&quoteTime(q)!==null;
  const index=indices.includes(q.symbol);
  let rating="Limited evidence";
  if(index)rating="Index overview";
  else if(enough&&recent)rating=v.label+" · "+fmt(v.score)+" / 100";
  else if(enough&&lastClose)rating="At last close · "+v.label+" · "+fmt(v.score)+" / 100";
  const weakest=used.slice().sort((a,b)=>a.score-b.score)[0];
  let focus=index?"Check the underlying index and contract expiry.":missing.length?"Missing measures · "+missing.join(", "):
    weakest?"Lowest score · "+measureNames[weakest.key]+" ("+fmt(weakest.score)+"/100)":"Measures unavailable";
  if(!index&&coverage===null)focus="The supplied measures do not confirm coverage.";
  let next="Review the lowest score and compare it with a peer before drawing conclusions.";
  if(!recent)next=lastClose?"Closing prices are historical. Refresh when the market opens.":"Refresh the snapshot and verify the exchange timestamp before using the price.";
  else if(index)next="Open Options decision for the contract and risk checks.";
  else if(!enough)next="Score withheld. Check missing or inconsistent measures in the source report.";
  else if(missing.length)next="Check the missing inputs against the company report.";
  return {rating,focus,next,coverage,recent};
}
function quoteAge(q){
  const stamp=quoteTime(q);
  if(stamp===null)return "";
  const seconds=Math.floor((Date.now()-stamp)/1000);
  if(seconds<120)return seconds+"s ago";
  if(seconds<3600)return Math.floor(seconds/60)+"m ago";
  if(seconds<86400)return Math.floor(seconds/3600)+"h ago";
  return Math.floor(seconds/86400)+"d ago";
}
function reviewState(q,a){
  if(!a.recent)return a.rating.startsWith("At last close")
    ?"Historical review only · Refresh after the next open."
    :"Current view unavailable · "+freshness(q)+". Verify a current quote before using the price.";
  if(a.rating==="Limited evidence")return "Rating withheld · The available measures do not support a consistent score.";
  if(a.rating==="Index overview")return "Index context only · Check the contract separately.";
  return a.coverage<1?"Partial rating · Some measures are unavailable.":"";
}
function updateEvidence(q){
  const a=assessment(q);
  set("rating",a.rating);
  set("quote-age",quoteAge(q));
  const notice=reviewState(q,a);
  if($("review-state").textContent!==notice)set("review-state",notice);
  set("focus",a.focus);
  set("next-check",a.next);
  $("quality").dataset.recent=String(a.recent);
  set("quality",freshness(q));
  set("coverage",indices.includes(q.symbol)?"Index points · Stock ratings do not apply.":(a.coverage===null?"Coverage unverified":fmt(100*a.coverage)+"% of model weight covered")+" · Expand a measure for its inputs. Scores are research summaries, not win probabilities.");
}
let pinned=null;
function compare(q){
  const active=!!pinned;
  $("pinned").hidden=!active;
  set("pinned-name",active?pinned.symbol+(pinned.symbol===q.symbol?" pinned · Choose another company to compare":" compared with "+q.symbol):"");
  set("pin",active?"Pin "+q.symbol+" instead":"Compare with another stock");
  $("pin").hidden=indices.includes(q.symbol)||pinned?.symbol===q.symbol;
  const visible=active&&pinned.symbol!==q.symbol&&!indices.includes(q.symbol);
  $("comparison").hidden=!visible;
  $("peers").hidden=active||indices.includes(q.symbol);
  $("peer-choices").replaceChildren(...stocks.filter(s=>s!==q.symbol).map(s=>{
    const b=document.createElement("button");
    b.textContent=s;
    b.setAttribute("aria-label","Compare "+q.symbol+" with "+s);
    b.onclick=()=>{pinned=q;load(s)};
    return b;
  }));
  if(!visible)return;
  set("compare-title","Snapshot comparison");
  const grid=$("compare-grid");grid.replaceChildren();
  const rows=[["Measure",pinned.symbol,q.symbol],["Price",money(pinned.price),money(q.price)],
    ["Vs. 200-day average",...[pinned,q].map(x=>num(x.features?.sma200)&&x.features.sma200>0?pct((x.price/x.features.sma200-1)*100):"—")]];
  for(const [key,label,format] of [["perf_w","1 week",pct],["perf_1m","1 month",pct],["pe","P/E",fmt],["rsi","RSI",fmt]]){
    rows.push([label,format(pinned.features?.[key]),format(q.features?.[key])]);
  }
  for(const row of rows)for(const v of row){const cell=document.createElement("span");cell.textContent=v;grid.append(cell)}
  comparisonTime(q);
}
function comparisonTime(q){
  if(!pinned||$("comparison").hidden)return;
  const note="Captured separately. "+[pinned,q].map(x=>x.symbol+" · "+freshness(x)+" · "+(quoteTime(x)!==null?ist(x.as_of):"time unverified")).join(" / ");
  if($("compare-note").textContent!==note)set("compare-note",note);
}
$("pin").onclick=()=>{if(snapshot){pinned=snapshot;compare(snapshot)}};
$("clear-pin").onclick=()=>{pinned=null;$("pinned").hidden=true;if(snapshot)compare(snapshot)};
function overview(q){
  const f=q.features||{},v=q.verdict||{},index=indices.includes(q.symbol);
  const returns=$("returns");returns.replaceChildren();
  for(const [label,value] of [["Session",q.change_pct],["1 week",f.perf_w],["1 month",f.perf_1m]]){
    const box=document.createElement("div"),n=document.createElement("strong");
    n.textContent=pct(value);n.className=value>0?"positive":value<0?"negative":"";
    box.append(label,n);returns.append(box);
  }
  updateEvidence(q);
  const avg=num(f.sma50)&&num(f.sma200)&&f.sma50>0&&f.sma200>0;
  const trend=!avg?"Moving averages unavailable.":q.price>Math.max(f.sma50,f.sma200)?"Above both the 50-day and 200-day averages.":q.price<Math.min(f.sma50,f.sma200)?"Below both the 50-day and 200-day averages.":"Between the 50-day and 200-day averages.";
  set("summary",trend+(num(f.perf_1m)?" Monthly move "+pct(f.perf_1m)+".":""));
  const group=$("pillars");group.replaceChildren();
  if(!index&&Array.isArray(v.pillars))for(const item of v.pillars){
    const card=document.createElement("details"),label=document.createElement("summary"),bar=document.createElement("progress");
    if(!item||!Object.hasOwn(measureNames,item.key))continue;
    label.textContent=measureNames[item.key]+" · "+(known(item)?fmt(item.score):"Missing");
    card.append(label);
    if(known(item)){bar.max=100;bar.value=item.score;bar.setAttribute("aria-label",item.label);label.append(bar)}
    card.append(document.createTextNode(item.note||"Input unavailable."));group.append(card);
  }
  compare(q);
}
function paint(q) {
  overview(q);
  const f=q.features||{}, p=q.price, index=indices.includes(symbol);
  const price=index?fmt:money;
  set("exchange",q.provider_symbol+"  /  "+(index?"INDEX POINTS":"INR"));
  set("name",q.name || symbol);set("price",price(p));set("change",index?fmt(q.change):num(q.change)?(q.change>0?"+":q.change<0?"−":"")+money(Math.abs(q.change)):"");
  $("change").style.color=q.change_pct<0?"#ffb5ac":"#93f1d4";
  set("source",[q.provider||"Provider unknown",q.session||"Session unknown",q.delay_seconds>0?fmt(q.delay_seconds/60)+" min delay":""].filter(Boolean).join(" · "));
  set("stamp",quoteTime(q)!==null?"Quote time · "+ist(q.as_of):"Exchange time unavailable");
  const gap=x=>num(x)&&x>0?pct((p/x-1)*100):"—";
  const relative=num(f.avg_volume)&&f.avg_volume>0&&num(q.volume)?fmt(q.volume/f.avg_volume)+"×":"—";
  set("kind",trading?"TRADING · READ ONLY":"STOCK RESEARCH");
  set("heading",trading?"Session context":"Trend and valuation");
  fields("facts",trading?[
    ["Previous close",num(q.change)?price(p-q.change):"—"],["Volume",fmt(q.volume)],["Volume / average",relative],["RSI",fmt(f.rsi)]
  ]:[["50-day average",price(f.sma50)],["200-day average",price(f.sma200)],["P/E ratio",fmt(f.pe)],["Volume / average",relative]]);
  set("note",trading?"Volume compares the session so far with a full-day average. Verify broker prices before acting.":"Each average uses daily prices. A dash means the provider did not supply a usable value.");
  const lo=f.low_52w,hi=f.high_52w,ok=num(lo)&&num(hi)&&lo>0&&hi>lo&&lo<=p&&p<=hi;
  $("track").hidden=!ok;
  if(ok) $("track").firstElementChild.style.left=(p-lo)/(hi-lo)*100+"%";
  $("range").replaceChildren();
  if(ok) for(const x of [lo,hi]) { const el=document.createElement("b");el.textContent=price(x);$("range").append(el); }
  set("position",ok?fmt((1-p/hi)*100)+"% below the 52-week high":"Range unavailable for this snapshot.");
  fields("more",trading?[["Vs. 50-day average",gap(f.sma50)],["Vs. 200-day average",gap(f.sma200)]]:[["Vs. 200-day average",gap(f.sma200)],["RSI",fmt(f.rsi)]]);
  $("result").hidden=false;
}
function controls(){
  $("research").setAttribute("aria-pressed",!trading);$("trading").setAttribute("aria-pressed",trading);
  $("chips").replaceChildren(...(trading?[...indices,...stocks.slice(0,2)]:stocks).map(s=>{
    const b=document.createElement("button");b.textContent=s;b.setAttribute("aria-pressed",s===symbol);b.onclick=()=>load(s);return b;
  }));
  const dest=new URLSearchParams({region:"IN",sym:symbol});
  $("detail").href=(trading?"/trading/":"/")+"?"+dest;
  set("detail",trading?"Open trading desk →":"Open company research →");
  $("decide").textContent=indices.includes(symbol)?symbol+" options →":"Index options →";
  $("decide").href="/decide/options"+(indices.includes(symbol)?"?sym="+symbol:"");
  $("history").hidden=indices.includes(symbol);
  $("connector").hidden=symbol==="SENSEX";
  $("pinned").hidden=!pinned||indices.includes(symbol);
}
function reset(){
  active?.abort();seq++;researchId++;snapshot=null;
  $("result").hidden=true;$("series").replaceChildren();$("connector").hidden=true;$("links").hidden=true;
  set("message","Private access requires verified sign-in and display permission.");
}
async function load(s){
  reset();
  if(!valid(s)){set("status","Enter an NSE symbol such as RELIANCE.");return;}
  symbol=s;$("symbol").value=s;controls();$("links").hidden=false;
  history.replaceState(null,"","?"+new URLSearchParams({mode:trading?"trading":"research",sym:s}));
  const id=seq;active=new AbortController();
  const timer=setTimeout(()=>{if(id===seq)active.abort()},40000);
  set("status","Checking "+s+"…");
  try{
    const r=await fetch("/api/live/verdict?"+new URLSearchParams({symbol:s,region:"IN"}),{signal:active.signal,cache:"no-store"});
    const q=await r.json();
    if(id!==seq)return;
    if(!r.ok||!q.success||q.region!=="IN"||q.currency!=="INR"||q.symbol!==s||!num(q.price)||q.price<=0||
        q.provider_symbol!==(s==="SENSEX"?"BSE:":"NSE:")+s)throw Error();
    snapshot=q;paint(q);set("status","");
  }catch{if(id===seq)set("status","No verified snapshot for "+s+". Check the symbol or retry.")}
  finally{clearTimeout(timer)}
}
async function check(series){
  const id=++researchId;
  $("series").replaceChildren();set("message","Checking private access…");
  try {
    const r=await fetch("/api/live/india/research?"+new URLSearchParams({symbol,series}),{method:"POST",cache:"no-store",signal:AbortSignal.timeout(45000)});
    if(id!==researchId)return;
    if([401,403].includes(r.status)){set("message","Private feed unavailable. Use the personal MCP setup below for research.");$("connector").querySelector("details").open=true;return}
    const q=await r.json();
    if(id!==researchId)return;
    if(!r.ok||q.symbol!==symbol||q.series!==series)throw Error();
    if(series==="history"){
      fields("series",q.dates.map((d,i)=>[d,money(q.closes[i])]).reverse());
      set("message","NSE Bhavcopy · daily closes · "+symbol);
    }else{
      const format=indices.includes(symbol)?fmt:money;
      fields("series",[["Recorded price",format(q.price)],["Previous close",format(q.previous)]]);
      set("message","NSE MCP · delayed · "+symbol+" · "+ist(q.as_of));
    }
  }catch{if(id===researchId)set("message","NSE research unavailable. No substitute was used.")}
}
$("quote").onclick=()=>check("quote");$("history").onclick=()=>check("history");
$("symbol").oninput=()=>{reset();set("status","Select View snapshot to check this symbol.")};
document.querySelector("form").onsubmit=e=>{e.preventDefault();load($("symbol").value.trim().toUpperCase())};
$("trading").onclick=()=>{trading=true;load(symbol||"NIFTY")};
$("research").onclick=()=>{trading=false;load(indices.includes(symbol)?"RELIANCE":symbol||"RELIANCE")};
function tick(){
  if(document.hidden)return;
  const stamp=ist(Date.now());
  if($("time").textContent!==stamp)set("time",stamp);
  if(!snapshot)return;
  const age=quoteAge(snapshot);
  if($("quote-age").textContent!==age)set("quote-age",age);
  if($("quality").textContent!==freshness(snapshot))updateEvidence(snapshot);
  if(pinned)comparisonTime(snapshot);
}
tick();setInterval(tick,1000);document.addEventListener("visibilitychange",tick);
load(valid(params.get("sym")||"")?params.get("sym"):trading?"NIFTY":"RELIANCE");
