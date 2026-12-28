// All levels describe the index. A feed snapshot cannot establish executable premiums.
export const symbols=['NIFTY','BANKNIFTY','SENSEX'];
const positive=x=>Number.isFinite(x)&&x>0;
const recent=(t,now,limit)=>positive(t)&&t<=now&&now-t<limit;
const day=t=>new Date((t+19800)*1000).toISOString().slice(0,10);
export function spotOK(r,s,now){
  return symbols.includes(s)&&r?.symbol===s&&r.region==='IN'&&r.currency==='INR'&&
    positive(r.session_start)&&positive(r.session_end)&&r.market_status==='OPEN'&&r.session_start<=now&&now<r.session_end&&
    r.quote_time>=r.session_start&&recent(r.quote_time,now,90)&&positive(r.price)&&
    r.price_kind==='SOURCE_QUOTE'&&typeof r.quote_source==='string'&&!!r.quote_source.trim()&&!r.stale_cache&&!r.quote_stale;
}
export function chainOK(c,s,now){
  return c?.symbol===s&&c.region==='IN'&&c.currency==='INR'&&c.status==='SNAPSHOT'&&
    Array.isArray(c.rows)&&c.rows.length>0&&c.rows.every(x=>positive(x?.strike))&&
    new Set(c.rows.map(x=>x.strike)).size===c.rows.length&&
    /^\d{4}-\d{2}-\d{2}$/.test(c.expiry)&&Number.isFinite(Date.parse(c.expiry))&&
    new Date(c.expiry).toISOString().slice(0,10)===c.expiry&&c.expiry>=day(now);
}
// A partial, one-sided chain cannot identify the nearest listed strike.
export function referenceStrike(rows,spot,chainSpot){
  if(!positive(spot)||!positive(chainSpot)||!rows?.length)return null;
  if(!rows.some(x=>x.strike<=spot)||!rows.some(x=>x.strike>=spot))return null;
  const nearest=price=>{
    const ordered=[...rows].sort((a,b)=>Math.abs(a.strike-price)-Math.abs(b.strike-price));
    if(ordered.length>1&&Math.abs(ordered[0].strike-price)===Math.abs(ordered[1].strike-price))return null;
    return ordered[0];
  };
  const selected=nearest(spot);
  return selected===nearest(chainSpot)?selected:null;
}
export function usableBook(leg,now){
  return recent(leg?.feed_time,now,90)&&positive(leg.bid)&&positive(leg.ask)&&leg.ask>=leg.bid;
}
// The separate event/contract review stays unresolved even on a paper watch.
const required=['Data steward','Session guard','Trend analyst','Setup analyst','Risk critic','Quote guard','Research coordinator'];
export function assess(r,c,s,now){
  const gates=[false,false,false,false];
  const result=(title,why,plan=null)=>({title,why,plan,gates});
  if(!r||r.symbol!==s||r.region!=='IN'||r.currency!=='INR')return result('No setup','Waiting for matching index data.');
  if(r.market_status==='CLOSED'||(positive(r.session_end)&&r.session_end<=now)||r.session_start>now)return result('Outside session','Check again during regular hours. A fresh quote and completed candles are required.');
  if(!spotOK(r,s,now))return result('No entry','The session or index quote is unverified. Check the source time before using any price.');
  gates[0]=true;
  const up=r.verdict==='LONG_RESEARCH',p=r.scenario;
  if(!recent(r.bar_close_time,now,300)||
    r.bar_close_time>r.quote_time||r.bar_close_time<r.session_start||r.candle_stale||!r.candle_source)
    return result('Wait','A fresh completed five-minute candle and a quote at or after its close are required.');
  if(r.bias!=null&&(up||r.verdict==='BEARISH_RESEARCH')&&r.bias!==(up?'BULLISH':'BEARISH'))
    return result('Wait','The reported trend and setup direction disagree. Wait for a consistent update.');
  if(!(up||r.verdict==='BEARISH_RESEARCH')||
    !Array.isArray(r.stages)||!required.every(name=>r.stages.some(x=>x?.name===name&&x.status==='pass'))||
    r.stages.some(x=>x?.status!=='pass'&&!(x?.name==='Independent review'&&x.status==='watch')))
    return result('Wait',(Array.isArray(r.stages)&&r.stages.find(x=>x?.status==='blocked')?.detail)||'Waiting for a confirmed five-minute setup.');
  if(p?.kind!=='UNDERLYING_ONLY'||p.entry!==r.price||![p.stop,p.target,p.entry].every(positive)||
    !(up?p.stop<p.entry&&p.entry<p.target:p.target<p.entry&&p.entry<p.stop))
    return result('No entry','The risk levels could not be verified.');
  gates[1]=true;
  if(!chainOK(c,s,now)||c.source!=='Angel One SmartAPI'||!positive(c.spot)||!recent(c.spot_feed_time,now,90)||c.spot_feed_time<r.bar_close_time)
    return result('Wait for chain','A current options snapshot with an exchange timestamp is missing.');
  if(Math.abs(c.spot/r.price-1)>0.0025)return result('Prices disagree','Index and chain spot differ by more than 0.25%. Refresh both feeds.');
  const atm=referenceStrike(c.rows,r.price,c.spot);
  if(!atm)return result('Wait for chain','The available strikes do not confirm one nearest strike for both prices. Refresh the chain.');
  gates[2]=true;
  const leg=atm[up?'call':'put'];
  if(!usableBook(leg,now)||leg.feed_time<r.bar_close_time)
    return result('Wait for liquidity','The selected strike lacks a recent, valid bid and ask after the candle close.');
  if(leg.ask/leg.bid>1.03)return result('Wait for liquidity','The bid and ask are too far apart. Check the spread again.');
  if(!positive(leg.volume)||!positive(leg.oi))return result('Wait for liquidity','Volume or open interest is missing or zero at the selected strike.');
  gates[3]=true;
  return result(up?'CE watch':'PE watch','The index setup passed. Event risk and executable premiums remain unverified. Confirm both with your broker.',
    {symbol:s,up,entry:p.entry,stop:p.stop,target:p.target,end:r.session_end,expiry:c.expiry,strike:atm.strike,time:r.quote_time});
}
export function monitor(p,r,now){
  if(now>=p.end)return 'Session ended';
  if(!spotOK(r,p.symbol,now)||r.quote_time<p.time)return 'Monitoring paused';
  if(p.up?r.price<=p.stop:r.price>=p.stop)return 'Stop reached';
  if(p.up?r.price>=p.target:r.price<=p.target)return 'Target reached';
  if(r.verdict===(p.up?'BEARISH_RESEARCH':'LONG_RESEARCH'))return 'Trend reversed';
  return 'Tracking index';
}
