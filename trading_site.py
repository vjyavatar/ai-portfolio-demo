"""Isolated, read-only Trading Desk. Charts come from the market-data provider."""
from pathlib import Path
import os
from market_request_cache import legacy_cache
import json, re, threading, time, math
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from trading_research import analyze_chart, VERSION

ROOT=Path(__file__).resolve().parent/'trading'
router=APIRouter()
_cache={}
_failures={}
_lock=threading.Lock()
_slots=threading.BoundedSemaphore(1)
_provider_state={'retry_after':0,'checked_at':None,'code':'NOT_CHECKED','failures':0,'requests':0,'cache_hits':0,'stale_served':0,'cache_rechecks':0,'cooldown_hits':0,'singleflight_hits':0}
MIN_REQUEST_GAP=15
CACHE_TTL=60
STALE_TTL=15*60

def retry_delay(exc,now,default):
    value=(getattr(exc,'headers',None) or {}).get('Retry-After','')
    try:
        delay=float(value) if str(value).isdigit() else parsedate_to_datetime(value).timestamp()-now
        if math.isfinite(delay): return max(default,delay)
    except (ValueError,TypeError,OverflowError,AttributeError): pass
    return default

def provider_snapshot():
    with _lock:
        state=dict(_provider_state)
    state['scope']='Trading Desk / one server process'
    state['cooling_down']=time.time()<state['retry_after']
    return state
INDEX_MAP={'NIFTY':'^NSEI','BANKNIFTY':'^NSEBANK','SENSEX':'^BSESN','SPX':'^GSPC','NDX':'^NDX'}

def market_symbol(symbol,region):
    s=symbol.strip().upper()
    if region not in ('US','IN') or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,19}',s):
        raise ValueError('Use a valid ticker and US or IN region.')
    if s in INDEX_MAP:
        if (s in ('NIFTY','BANKNIFTY','SENSEX')) != (region=='IN'):
            raise ValueError('Index does not match selected region.')
        return s,INDEX_MAP[s]
    if region=='US' and s.endswith(('.NS','.BO')):
        raise ValueError('Select India for .NS or .BO symbols.')
    return s,s if region=='US' or s.endswith(('.NS','.BO')) else s+'.NS'

@router.get('/decide/options', include_in_schema=False)
async def decide_options(request: Request):
    return await DeskFiles(directory=str(ROOT)).get_response('decide.html', request.scope)


@router.get('/api/trading-desk/status')
def status():
    from private_options import ready,provider_name
    from secure_access import configured,enforced
    return dict(version=VERSION,mode='research_and_local_paper',execution_enabled=False,
        source='Finnhub, Angel One and TradingView',live_latency_guaranteed=False,provider=provider_snapshot(),
        legacy_requests=legacy_cache.snapshot(),background_prefetch_enabled=os.getenv('CELESYS_PREFETCH','').lower()=='true',
        cadence_seconds=300,requires_visible_tab=True,
        options_accounts={region:dict(provider=provider_name(region),
            configured=bool(ready(region)),connection_verified=False) for region in ('IN','US')},
        authentication=dict(configured=bool(configured()),enforced=enforced()),
        note='Configuration is not a successful live-feed test. Public snapshots may be available separately.')

def provider_failure(exc):
    if isinstance(exc,HTTPError):
        code='RATE_LIMITED' if exc.code==429 else ('ACCESS_DENIED' if exc.code in (401,403) else 'HTTP_ERROR')
        return dict(code=code,http_status=exc.code)
    if isinstance(exc,(TimeoutError,URLError)): return dict(code='CONNECTION_FAILURE')
    if isinstance(exc,(ValueError,KeyError,TypeError,IndexError)): return dict(code='INVALID_RESPONSE')
    return dict(code='PROVIDER_FAILURE')

def failed_report(clean,region,now,details):
    data=analyze_chart({},clean,region,now)
    data['provider_status']=details
    data['stale_cache']=False
    data['reason']='Market data unavailable ('+details['code']+'). No substitute prices or buy signal.'
    return data

def count(name):
    with _lock: _provider_state[name]=_provider_state.get(name,0)+1

def cached_report(key,now,stale=False,details=None):
    with _lock: hit=_cache.get(key)
    if not hit or not 0<=now-hit[0]<(STALE_TTL if stale else CACHE_TTL): return None
    try:
        data=analyze_chart(hit[1],key[0],key[1],now)
        if not data.get('bars') and not data.get('price'): return None
        data['fetched_at']=hit[0]
        data['stale_cache']=stale
        data['provider_status']=dict(details or {},cached=True,checked_at=(details or {}).get('checked_at',hit[0]))
        if stale:
            data.update(verdict='WAIT',paper_eligible=False)
            data.pop('scenario',None)
            data['stages'].append(dict(name='Provider availability',status='blocked',detail='Last-good cached snapshot; a new source response is unavailable.'))
            data['reason']='Last-good cached snapshot only. Provider unavailable or busy; current entry readiness is blocked.'
        else: data['provider_status']['code']='RESPONSE_RECEIVED'
        count('stale_served' if stale else 'cache_hits')
        return data
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        with _lock:
            if _cache.get(key) is hit: _cache.pop(key,None)
        return None

def research_response(data,now,next_at=None):
    status=data.setdefault('provider_status',{})
    next_at=max(now+1,next_at or now+MIN_REQUEST_GAP,status.get('retry_after') or 0)
    data['next_refresh_at']=next_at
    status['retry_after']=next_at
    return JSONResponse(data,headers={'Cache-Control':'no-store','Retry-After':str(max(1,math.ceil(next_at-now)))})

def unavailable(key,now,details):
    data=cached_report(key,now,stale=True,details=details)
    return research_response(data or failed_report(key[0],key[1],now,details),now)

class _ChartResponse:
    def __init__(self, raw: bytes):
        self._raw = raw
    def read(self, limit=-1):
        return self._raw if limit is None or limit < 0 else self._raw[:limit]
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False

def open_chart(provider_symbol: str):
    """Five-minute chart payload from the provider layer. Raises on an empty read."""
    from market_data.layer import chart_payload
    from market_data.layer import classify
    from trading_source_clock import normalize
    region=classify(provider_symbol)["region"]
    payload=chart_payload(provider_symbol, range="5d", interval="5m",region=region)
    payload=normalize(payload,region,time.time())
    raw = json.dumps(payload).encode()
    if len(raw) > 2_000_000:
        raise ValueError("Oversized source response")
    return _ChartResponse(raw)

@router.get('/api/trading-desk/research')
def research(symbol: str='SPY',region: str='US'):
    try: clean,provider_symbol=market_symbol(symbol,region)
    except ValueError as e: raise HTTPException(422,str(e))
    now=time.time();key=(clean,region)
    data=cached_report(key,now)
    if data: return research_response(data,now,data['fetched_at']+CACHE_TTL)
    if not _slots.acquire(blocking=False):
        count('singleflight_hits')
        return unavailable(key,now,dict(code='REQUEST_IN_PROGRESS',retry_after=now+MIN_REQUEST_GAP))
    try:
        # Another caller may have finished between our first cache read and gate acquisition.
        now=time.time();count('cache_rechecks')
        data=cached_report(key,now)
        if data: return research_response(data,now,data['fetched_at']+CACHE_TTL)
        with _lock:
            state=dict(_provider_state)
            failure=_failures.get(key)
        if now<state['retry_after']:
            count('cooldown_hits');return unavailable(key,now,state)
        if failure and now<failure['retry_after']:
            count('cooldown_hits');return unavailable(key,now,failure)
        count('requests')
        with open_chart(provider_symbol) as response:
            raw=response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('Oversized source response')
        payload=json.loads(raw)
        fetched=time.time()
        data=analyze_chart(payload,clean,region,fetched)
        if not data.get('bars') and not data.get('price'):
            raise ValueError('No usable source history')
        if not data.get('bars'):
            data['verdict']='WAIT'
            data['paper_eligible']=False
            data.pop('scenario', None)
            data['reason']='No verified session candles yet. Available price is for research only. No trade signal.'
        data.update(fetched_at=fetched,stale_cache=False)
        data['provider_status']=dict(code='RESPONSE_RECEIVED',cached=False,checked_at=fetched)
        with _lock:
            if len(_cache)>=100 and key not in _cache: _cache.pop(next(iter(_cache)))
            _cache[key]=(fetched,payload)
            _failures.pop(key,None)
            _provider_state.pop('http_status',None)
            _provider_state.update(retry_after=fetched+MIN_REQUEST_GAP,checked_at=fetched,code='LOCAL_PACING',failures=0)
        return research_response(data,fetched,fetched+CACHE_TTL)
    except Exception as exc:
        failed_at=time.time()
        info=provider_failure(exc)
        with _lock: previous=_provider_state['failures']
        rate_limited=info['code']=='RATE_LIMITED'
        delay=min(3600,300*2**min(previous,4)) if rate_limited else (900 if info['code']=='ACCESS_DENIED' else 60)
        delay=retry_delay(exc,failed_at,delay)
        details=dict(info,checked_at=failed_at,retry_after=failed_at+delay)
        with _lock:
            if len(_failures)>=100: _failures.pop(next(iter(_failures)))
            _failures[key]=details
            _provider_state.update(details,failures=previous+1 if rate_limited else 0)
        return unavailable(key,failed_at,details)
    finally: _slots.release()

@router.get('/api/trading-desk/options')
def options(symbol: str='SPY', region: str='US'):
    from secure_access import require_user
    require_user()  # Credential-backed contract tickets always require verified full access.
    from trading_options import option_research
    if region != 'US' or symbol not in ('SPY', 'QQQ'):
        raise HTTPException(422, 'Options research supports SPY and QQQ in US only.')
    underlying = research(symbol, region)
    report = json.loads(underlying.body)
    data=option_research(report);data['next_refresh_at']=report.get('next_refresh_at')
    return JSONResponse(data, headers={'Cache-Control':'no-store','Retry-After':underlying.headers['Retry-After']})

@router.get('/api/trading-desk/india-intelligence')
def india_intelligence(symbol: str='NIFTY'):
    """Account-protected, read-only summary. No public strategy internals."""
    from secure_access import require_user
    require_user()
    if symbol not in ('NIFTY','BANKNIFTY','SENSEX'):
        raise HTTPException(422,'Choose NIFTY, BANKNIFTY or SENSEX.')
    from private_options import chain
    from trading_chain_intel import evaluate
    report_response=research(symbol,'IN')
    report=json.loads(report_response.body)
    snapshot=chain(symbol=symbol,region='IN')
    data=evaluate(report,snapshot)
    return JSONResponse(data,headers={'Cache-Control':'no-store','X-Robots-Tag':'noindex'})

# Reuse the existing provider single-flight gate and cooldown; no separate credentials.
from trading_opportunity_scan import RegionalScanner
def _opportunity_report(symbol,region):
    return json.loads(research(symbol,region).body)
_regional_scanner=RegionalScanner(_opportunity_report,provider_snapshot)

@router.get('/api/trading-desk/opportunities')
def opportunities(region: str='US'):
    if region not in ('US','IN'):
        raise HTTPException(422,'Choose US or IN.')
    return JSONResponse(_regional_scanner.snapshot(region),headers={'Cache-Control':'no-store'})

class DeskFiles(StaticFiles):
    async def get_response(self,path,scope):
        r=await super().get_response(path,scope)
        r.headers.update({'Cache-Control':'no-cache','X-Content-Type-Options':'nosniff',
          'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
          'Referrer-Policy':'same-origin'})
        return r

def attach_trading_desk(app):
    if any(getattr(r,'path',None)=='/trading' for r in app.routes): return
    app.include_router(router)
    from openalgo_site import router as openalgo_router
    app.include_router(openalgo_router)
    app.mount('/trading',DeskFiles(directory=str(ROOT),html=True),name='trading-desk')
    # Preserve the original lifespan, including any custom application startup.
    from contextlib import asynccontextmanager
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def scanner_lifespan(application):
        async with previous(application) as state:
            _regional_scanner.start()
            try:
                yield state
            finally:
                _regional_scanner.close()
    app.router.lifespan_context=scanner_lifespan
