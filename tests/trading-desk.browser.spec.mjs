import {test,expect} from "@playwright/test";

test("decision, five-minute refresh, instrument isolation and market closure", async ({page}) => {
  let now=Date.parse("2026-11-25T05:30:00Z")/1000;
  await page.clock.install({time:new Date(now*1000)});
  const calls=[];
  let verdict="WAIT", stale=false;
  await page.route("**/api/trading-desk/research?*", async route=>{
    const url=new URL(route.request().url());
    const symbol=url.searchParams.get("symbol"),region=url.searchParams.get("region");
    calls.push({region,symbol});
    const t=now;
    await route.fulfill({json:{symbol,region,mode:"RESEARCH_ONLY",source:"QA fixture",price:25000,
      market_status:"OPEN",session_start:t-3600,session_end:t+3600,
      quote_time:t-5,bar_close_time:t-10,stale_cache:stale,
      bars:[{time:t-310,close:25000,open:25000,high:25001,low:24999,volume:100}],
      stages:["Data steward","Session guard","Trend analyst","Setup analyst","Risk critic","Quote guard","Research coordinator"].map(name=>({name,status:"pass"})),
      verdict,bias:verdict==="BEARISH_RESEARCH"?"BEARISH":"BULLISH",reason:"Synthetic QA data only",paper_eligible:false}});
  });
  await page.route("**/api/trading-desk/options?*",route=>route.fulfill({json:{status:"WAIT",reason:"No contract"}}));
  await page.route("**/api/trading-desk/india-intelligence?*",route=>route.fulfill({json:{status:"WAIT",reason:"No verified contract",chain:{available:false},checks:[]}}));
  await page.goto("http://127.0.0.1:8765/trading/");
  await expect(page.locator("#guided-action")).toHaveText("MARKET CLOSED — NO TRADE");
  await page.locator('[data-region="IN"]').click();
  await expect(page.locator("#guided-action")).toHaveText("WAIT — NO ENTRY YET");
  await expect(page.locator("#auto-refresh")).toBeChecked();
  await expect(page.locator("#scan-cadence")).toHaveValue("5");
  await expect(page.locator(".duplicate-verdict")).toBeHidden();
  const previous=calls.filter(c=>c.region==="IN").length;
  verdict="LONG_RESEARCH";
  now+=300;
  await page.clock.fastForward(300000);
  await expect.poll(()=>calls.filter(c=>c.region==="IN").length).toBe(previous+1);
  await expect(page.locator("#guided-action")).toHaveText("WAIT — CE BIAS");
  await expect(page.locator("#evidence-track")).toContainText("Direction · passed");
  await expect(page.locator("#guided-confidence")).toContainText("ENTRY UNCONFIRMED");
  verdict="BEARISH_RESEARCH";
  await page.locator("#symbol").fill("BANKNIFTY");
  await page.locator("#scan-button").click();
  await expect(page.locator("#guided-action")).toHaveText("WAIT — PE BIAS");
  stale=true;
  await page.locator("#scan-button").click();
  await expect(page.locator("#guided-action")).toHaveText("NO TRADE — DATA UNVERIFIED");
  await page.clock.setSystemTime(new Date("2026-11-25T11:00:00Z"));
  await page.clock.runFor(1000);
  await expect(page.locator("#guided-action")).toHaveText("MARKET CLOSED — NO TRADE");
  await expect(page.locator("#options-contract")).toHaveText("");
});

test("regional shortlist is isolated and opens fresh single-symbol research", async ({page})=>{
  const now=Date.parse("2026-11-25T15:30:00Z")/1000;
  await page.clock.install({time:new Date(now*1000)});
  const seen=[];
  await page.route("**/api/trading-desk/opportunities?*",route=>{
    const region=new URL(route.request().url()).searchParams.get("region");
    return route.fulfill({json:{region,status:"RESEARCH_CANDIDATES",coverage:{attempted:10,universe_size:10},
      cycle_completed_at:now,next_cycle_at:now+3600,
      opportunities:[{rank:1,region,symbol:region==="US"?"AAPL":"RELIANCE",direction:"BULLISH",expires_at:now+100,status:"RESEARCH_ONLY"}],last_shortlist:[]}});
  });
  await page.route("**/api/trading-desk/research?*",route=>{
    const url=new URL(route.request().url());
    seen.push(url.searchParams.get("symbol"));
    return route.fulfill({json:{symbol:url.searchParams.get("symbol"),region:url.searchParams.get("region"),stages:[],bars:[],verdict:"WAIT",bias:"UNAVAILABLE",reason:"QA only"}});
  });
  await page.route("**/api/trading-desk/options?*",route=>route.fulfill({json:{status:"WAIT"}}));
  await page.route("**/api/trading-desk/india-intelligence?*",route=>route.fulfill({json:{status:"WAIT",checks:[]}}));
  await page.goto("http://127.0.0.1:8765/trading/");
  await expect(page.locator("#opportunity-list")).toContainText("AAPL");
  await page.locator('[data-region="IN"]').click();
  await expect(page.locator("#opportunity-list")).toContainText("RELIANCE");
  await expect(page.locator("#opportunity-list")).not.toContainText("AAPL");
  await page.locator('[data-opportunity-symbol="RELIANCE"]').click();
  await expect(page.locator("#symbol")).toHaveValue("RELIANCE");
  await expect.poll(()=>seen.includes("RELIANCE")).toBe(true);
});

test("India research compares two snapshots and rejects a mismatched response",async({page})=>{
  await page.setViewportSize({width:390,height:840});
  await page.route('**/api/live/verdict?*',route=>{
    let symbol=new URL(route.request().url()).searchParams.get('symbol');
    if(symbol==='INFY')symbol='WRONG';
    return route.fulfill({json:{success:true,region:'IN',currency:'INR',symbol,provider_symbol:'NSE:'+symbol,
      price:100,quality:'LAST_CLOSE',features:{perf_w:1,sma50:95,sma200:89},verdict:{coverage:.4,score:80,label:'Constructive'}}});
  });
  await page.goto('http://127.0.0.1:8765/live_markets/india.html');
  await expect(page.locator('#rating')).toHaveText('Limited evidence');
  await page.locator('#pin').click();
  await page.locator('#chips button',{hasText:'TCS'}).click();
  await expect(page.locator('#comparison')).toContainText('RELIANCE');
  await expect(page.locator('#comparison')).toContainText('TCS');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.locator('#chips button',{hasText:'INFY'}).click();
  await expect(page.locator('#status')).toContainText('No verified snapshot');
  await expect(page.locator('#result')).toBeHidden();
});

test("broker outage keeps the options paper watch disabled",async({page})=>{
  await page.route('**/api/**',route=>route.fulfill({json:{angel_login_ok:false,status:'UNAVAILABLE'}}));
  await page.goto('http://127.0.0.1:8765/trading/decide.html?sym=SENSEX');
  await expect(page.locator('#feed-status')).toContainText('login unavailable');
  await expect(page.locator('#market')).toContainText('SENSEX');
  await expect(page.locator('#track')).toBeDisabled();
  await expect(page.locator('#entry')).toHaveText('—');
});
