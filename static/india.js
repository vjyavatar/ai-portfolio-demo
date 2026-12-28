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
function freshness(q) {
  if(q.quality==="STALE") return "Cached · stale";
  if(q.quality==="LAST_CLOSE") return "Last close";
  if(q.quality==="DELAYED" || q.delay_seconds>0 || q.provider_quality==="DELAYED") return "Delayed";
  const age=Date.now()-Date.parse(q.as_of);
  if(q.as_of_estimated || !num(age) || age<0) return "Time unverified";
  if(age>90000) return "Stale snapshot";
  return q.quality==="LIVE" && q.provider_quality==="LIVE" && q.session==="OPEN" ? "Recent quote" : "Unverified";
}
function paint(q) {
  const f=q.features||{}, p=q.price, index=indices.includes(symbol);
  const price=index?fmt:money;
  set("exchange",q.provider_symbol+"  /  "+(index?"INDEX POINTS":"INR"));
  set("name",q.name || symbol);set("price",price(p));set("change",pct(q.change_pct));
  $("change").style.color=q.change_pct<0?"#ffb5ac":"#93f1d4";
  set("quality",freshness(q));
  set("source",[q.provider||"Provider unknown",q.session||"Session unknown",q.delay_seconds>0?fmt(q.delay_seconds/60)+" min delay":""].filter(Boolean).join(" · "));
  set("stamp",q.as_of && !q.as_of_estimated && num(Date.parse(q.as_of))?"Quote time · "+ist(q.as_of):"Exchange time unavailable");
  const gap=x=>num(x)&&x>0?pct((p/x-1)*100):"—";
  const relative=num(f.avg_volume)&&f.avg_volume>0&&num(q.volume)?fmt(q.volume/f.avg_volume)+"×":"—";
  set("kind",trading?"TRADING · READ ONLY":"STOCK RESEARCH");
  set("heading",trading?"Session context":"Trend and valuation");
  fields("facts",trading?[
    ["Session change",pct(q.change_pct)],["Volume",fmt(q.volume)],["Volume / average",relative],["RSI",fmt(f.rsi)]
  ]:[["50-day average",price(f.sma50)],["200-day average",price(f.sma200)],["P/E ratio",fmt(f.pe)],["One-month return",pct(f.perf_1m)]]);
  set("note",trading?"Volume compares the session so far with a full-day average. Verify broker prices before acting.":"Each average uses daily prices. A dash means the provider did not supply a usable value.");
  const lo=f.low_52w,hi=f.high_52w,ok=num(lo)&&num(hi)&&lo>0&&hi>lo&&lo<=p&&p<=hi;
  $("track").hidden=!ok;
  if(ok) $("track").firstElementChild.style.left=(p-lo)/(hi-lo)*100+"%";
  $("range").replaceChildren();
  if(ok) for(const x of [lo,hi]) { const el=document.createElement("b");el.textContent=price(x);$("range").append(el); }
  set("position",ok?fmt((1-p/hi)*100)+"% below the 52-week high":"Range unavailable for this snapshot.");
  fields("more",trading?[["Vs. 50-day average",gap(f.sma50)],["Week",pct(f.perf_w)]]:[["Vs. 200-day average",gap(f.sma200)],["RSI",fmt(f.rsi)]]);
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
  $("decide").href="/decide/options"+(indices.includes(symbol)?"?sym="+symbol:"");
  $("history").hidden=indices.includes(symbol);
  $("connector").hidden=symbol==="SENSEX";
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
  const timer=setTimeout(()=>{if(id===seq)active.abort()},24000);
  set("status","Checking "+s+"…");
  try{
    const r=await fetch("/api/live/quote?"+new URLSearchParams({symbol:s,region:"IN"}),{signal:active.signal,cache:"no-store"});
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
function tick(){set("time",ist(Date.now()));if(snapshot)set("quality",freshness(snapshot))}
tick();setInterval(tick,10000);
load(valid(params.get("sym")||"")?params.get("sym"):trading?"NIFTY":"RELIANCE");
