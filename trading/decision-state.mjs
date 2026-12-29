export function classify({report=null,options=null,region,symbol,busy=false,sample=false,closed=false,now=Date.now()/1000}={}){
  const result=(state,title,reason,confidence="UNAVAILABLE",contract=null)=>({state,title,reason,confidence,contract});
  if(sample||report?.mode==="SAMPLE")return result("SAMPLE","SAMPLE — NOT TRADEABLE","Practice data only.");
  if(closed)return result("CLOSED","MARKET CLOSED — NO TRADE","Regular session closed. Last available data is for research only.");
  if(busy)return result("SCANNING","WAIT — SCANNING","Checking current market data and contract evidence.");
  if(!report||report.region!==region||report.symbol!==symbol)return result("UNAVAILABLE","NO TRADE — DATA UNAVAILABLE","No verified report for the selected instrument.");
  const validTime=t=>Number.isFinite(t)&&now>=t&&now-t<300;
  const freshQuote=!report.stale_cache&&!report.quote_stale&&report.market_status==="OPEN"&&Number.isFinite(report.session_start)&&Number.isFinite(report.session_end)&&report.session_start<=now&&now<report.session_end&&validTime(report.quote_time)&&report.quote_time>=report.session_start&&Number.isFinite(report.price)&&report.price>0;
  if(freshQuote&&!report.candle_stale&&report.warming_up===true&&report.verdict==="WAIT")return result("WAIT","WAIT — SESSION WARM-UP","Fresh quote received. Waiting for sufficient closed session candles.","LOW");
  const fresh=!report.stale_cache&&!report.quote_stale&&!report.candle_stale&&report.market_status==="OPEN"&&Number.isFinite(report.session_start)&&Number.isFinite(report.session_end)&&report.session_start<=now&&now<report.session_end&&report.session_end-report.session_start<=86400&&validTime(report.quote_time)&&validTime(report.bar_close_time)&&report.session_start<=report.bar_close_time&&report.bar_close_time<=report.quote_time&&Number.isFinite(report.price)&&report.price>0&&Array.isArray(report.bars)&&report.bars.length>0;
  if(!fresh||(report.price_kind!=null&&report.price_kind!=="SOURCE_QUOTE")){
    const code=report.provider_status?.code;
    const reasons={RATE_LIMITED:"Provider rate limit; retry scheduled.",ACCESS_DENIED:"Market-data access denied.",REQUEST_IN_PROGRESS:"Provider busy; waiting for a new source response.",LOCAL_PACING:"Provider request pacing active.",CONNECTION_FAILURE:"Market-data connection unavailable.",INVALID_RESPONSE:"Provider returned invalid or incomplete market data."};
    return result("UNAVAILABLE","NO TRADE — DATA UNVERIFIED",reasons[code]||(report.price_kind==="LAST_CLOSED_BAR"?"Last closed candle shown; no verified current quote.":report.price_kind==="UNVERIFIED_QUOTE_SNAPSHOT"?"Price snapshot available; exchange quote timestamp is unverified.":"Price, session or timestamp evidence is missing or expired."));
  }
  const side=report.verdict==="LONG_RESEARCH"?"CALL":report.verdict==="BEARISH_RESEARCH"?"PUT":null;
  const gates=Array.isArray(report.stages)?report.stages:[];
  const names=["Data steward","Session guard","Trend analyst","Setup analyst","Risk critic","Quote guard"];
  // Older unlabelled reports have six checks. Current research reports also carry a final verdict.
  if(report.mode==="RESEARCH_ONLY")names.push("Research coordinator");
  const seen=new Set();
  for(const gate of gates){
    const reviewOnly=gate?.name==="Independent review"&&gate.status==="watch";
    if(!gate?.name||seen.has(gate.name)||(!reviewOnly&&gate.status!=="pass"))
      return result("WAIT","WAIT — NO ENTRY YET","Checks are incomplete or inconsistent. Wait for the next scan.","LOW");
    seen.add(gate.name);
  }
  if(!side||report.warming_up||!names.every(n=>seen.has(n)))return result("WAIT","WAIT — NO ENTRY YET","No qualifying entry. The next scan will recheck.","LOW");
  if(report.bias!=null&&report.bias!==(side==="CALL"?"BULLISH":"BEARISH"))
    return result("WAIT","WAIT — NO ENTRY YET","Trend and setup direction disagree. Wait for a consistent update.","LOW");
  const label=region==="IN"?(side==="CALL"?"CE":"PE"):side;
  const c=options?.candidate;
  const match=region==="US"&&["SPY","QQQ"].includes(symbol)&&options?.status===`BUY_${side}_CANDIDATE`&&typeof c?.contract==="string"&&new RegExp(`^${symbol}[0-9]{6}${side[0]}[0-9]{8}$`).test(c.contract)&&Number.isFinite(c.expires_at)&&now<c.expires_at&&[c.bid_time,c.ask_time].every(t=>validTime(t)&&t>=report.bar_close_time)&&Number.isFinite(c.bid)&&Number.isFinite(c.ask)&&0<c.bid&&c.ask>=c.bid;
  return match?result("REVIEW",`WAIT — REVIEW ${label} CONTRACT`,"Contract snapshot qualifies for review; broker and event risk still require confirmation.","MODERATE — ENTRY UNCONFIRMED",c):result("BIAS",`WAIT — ${label} BIAS`,options?.reason||"Directional evidence aligns; option entry is not verified.","MODERATE — ENTRY UNCONFIRMED");
}
