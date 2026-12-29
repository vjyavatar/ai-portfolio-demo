"""Offline Chromium layout checks. Run from the repository root with Python Playwright."""
import ast
import asyncio
import json
import mimetypes
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.responses import HTMLResponse
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import discovery_site as discover

SECTIONS = json.loads((ROOT / 'qa/sections.json').read_text())
ORIGIN = 'https://offline.invalid'
STATIC = {'/': 'index.html', '/india': 'live_markets/india.html',
          '/markets': 'live_markets/markets.html', '/trading/': 'trading/index.html',
          '/decide/options': 'trading/decide.html', '/marginradar/': 'marginradar/index.html'}


def page_functions(filename, names):
    # Import only pure page renderers. Starting the full API would start provider jobs.
    tree = ast.parse((ROOT / filename).read_text())
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name in names]
    for node in tree.body:
        node.decorator_list = []
    scope = {'HTMLResponse': HTMLResponse, 'check_premium_gate': lambda *_: (False, '')}
    exec(compile(tree, filename, 'exec'), scope)
    return scope


async def templates():
    pages = {p: (ROOT / f).read_text() for p, f in STATIC.items()}
    pages['/research'] = pages['/']
    pages['/trading-next/'] = page_functions('openalgo_site.py', {'page'})['page']().body.decode()
    pages.update({'/agents': discover.agents_page(), '/methodology': discover.methodology(),
                  '/learn': discover.learn()})
    pages.update({'/learn/' + k: discover.guide(k) for k in discover.GUIDES})
    pages.update({'/options/' + k: discover.options_page(k) for k in ('us', 'india')})
    handlers = {path: path[1:] + '_page' for path in [*SECTIONS['Company'], '/today']}
    scope = page_functions('api.py', {'_page_shell', *handlers.values()})
    for path, name in handlers.items():
        result = await scope[name]()
        pages[path] = result.body.decode() if isinstance(result, HTMLResponse) else result
    assert set(pages) == {'/research', *(p for group in SECTIONS.values() for p in group)}
    return pages


PROFILE = """() => {
 const email='qa@example.invalid';
 for (const k of ['full_access','trades','picks','dream']) window.CELESYS_TIERS[k].push(email);
 const field=document.getElementById('email'); field.value=field.dataset.real=email;
 window._verifiedEmail=email;window._isPremiumUser=window._isDreamUser=true;window._isTradingOnly=false;
 field.dispatchEvent(new Event('blur'));
}"""
OPEN = """() => {
 const stock={ticker:'AAPL',company_name:'QA fixture',currency:'USD',current_price:100,
 previous_close:99,market_cap:1000000000,pe_ratio:20,price_history:[95,96,98,99,100],data_source:'QA_FIXTURE'};
 window.displayReport({success:true,live_data:stock,report:'QA fixture report',
 fund_holdings:{institutions:[],funds:[],summary:{}}});
}"""
DISPLAYED = """tab => {
 if(tab==='_active') return !!document.querySelector('#activeTradingOverlay')?.offsetHeight;
 if(tab==='_today') return !!document.querySelector('#ws-embedded')?.offsetHeight;
 const shared=['dreamportfolio','multibagger','momentumradar','highprob','optionspulse','tradeticket',
 'microcap','pms','mchunter','intraday','positioning','diamond','smartmoney','smv3','analyst'];
 const target=shared.includes(tab)?'decision':tab;
 return [...document.querySelectorAll('#report [data-tab="'+target+'"]')].some(
 e=>e.getBoundingClientRect().height>0 && e.textContent.trim().length>10);
}"""
INSPECT = """() => {
 const width=document.documentElement.scrollWidth;
 const overflow=width-innerWidth;
 const details=overflow>2?[...document.querySelectorAll('body *')].filter(e=>{
 const r=e.getBoundingClientRect();return r.height>0 && r.right>innerWidth+2;
 }).slice(0,4).map(e=>e.id||e.className||e.tagName):[];
 return {overflow,details,chars:document.body.innerText.trim().length,
 title:document.title,heading:document.getElementById('ws-legacy-title')?.innerText};
}"""


async def audit(browser, pages, width, group, path, tab='', label=''):
    context = await browser.new_context(viewport=dict(width=width, height=844 if width < 600 else 1000),
                                        service_workers='block')
    page = await context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)[:140]))

    async def fixture(route):
        url = urlsplit(route.request.url)
        key = url.path
        if url.netloc != 'offline.invalid':
            return await route.abort()
        if key in pages:
            return await route.fulfill(content_type='text/html; charset=utf-8', body=pages[key],
                                       status=403 if key == '/today' else 200)
        if key.startswith('/api/'):
            full = bool(tab) and key in ('/api/auth/verify', '/api/validate-session')
            return await route.fulfill(json=dict(success=full, premium=full, authorized=full,
                dreamAccess=full, status='UNAVAILABLE', message='QA unavailable', data=[], rows=[]))
        file = (ROOT / key.lstrip('/')).resolve()
        if ROOT in file.parents and file.is_file() and file.suffix in {
                '.js', '.mjs', '.css', '.png', '.svg', '.ico', '.webp', '.woff2'}:
            return await route.fulfill(path=file, content_type=mimetypes.guess_type(str(file))[0])
        if route.request.resource_type in ('script','stylesheet'):
            errors.append('missing asset ' + key)
        await route.abort()

    await context.route('**/*', fixture)
    page.set_default_timeout(10000)
    result = dict(width=width, group=group, page=path, tab=tab, label=label, errors=errors)
    stage = 'load'
    try:
        await page.goto(ORIGIN + path, wait_until='domcontentloaded', timeout=12000)
        if not tab and path in ('/', '/research'):
            stage = 'home shortcut placement'
            await page.wait_for_selector('#home-paths')
            placement = await page.evaluate("""() => {
              const rect = id => document.querySelector(id).getBoundingClientRect();
              const links = rect('#home-paths');
              return links.top >= rect('.ws-topbar').bottom - 1 &&
                     links.top >= rect('#ws-account').bottom - 1 &&
                     links.bottom <= rect('#live-board').top + 1;
            }""")
            if not placement:
                errors.append('home shortcuts overlap navigation or research')
        if tab:
            stage = 'account bootstrap'
            await page.wait_for_function("document.getElementById('email')?._celesysPatched")
            stage = 'fixture login'
            await page.evaluate(PROFILE)
            await page.wait_for_function("window._userRole==='full'")
            stage = 'panel render'
            await page.evaluate(OPEN)
            # Let the report observer finish the initial Summary selection before navigating.
            await page.wait_for_function("window._userRole==='full' && window._isPremiumUser && window._isDreamUser")
            await page.wait_for_timeout(350)
            await page.evaluate("tab=>window.CelesysWorkspace.openTool(window.CelesysWorkspace.tools.find(t=>t.tab===tab))", tab)
            await page.wait_for_function(DISPLAYED, arg=tab)
        await page.wait_for_timeout(220)
        result.update(await page.evaluate(INSPECT))
        if result['overflow'] > 2:
            errors.append('overflow +' + str(result['overflow']) + 'px')
        if result['chars'] < 40 or not result['title']:
            errors.append('empty or untitled')
        if tab and not tab.startswith('_') and label not in (result['heading'] or ''):
            errors.append('wrong tool heading')
        if path == '/' and not tab:
            links = await page.locator('#home-paths a').evaluate_all('links=>links.map(a=>a.getAttribute("href"))')
            if links != ['/markets#compare', '/markets#watchlist', '/markets#screener']:
                errors.append('incorrect market links')
        if path == '/markets':
            for key in ['compare', 'watchlist', 'screener']:
                if not await page.locator('#' + key).is_visible():
                    errors.append('missing shortcut target ' + key)
        if tab in ('analysis', 'daily', 'toptrades', 'topinvest', 'education'):
            stage = 'related tools'
            button = page.locator('#ws-related')
            task = (await button.inner_text()).removeprefix('More in ')
            await button.click()
            selected = page.locator('#tool-filters [aria-pressed=true]')
            if (not await selected.is_visible() or task != await selected.inner_text()
                    or label not in await page.locator('#ws-tool-grid').inner_text()):
                errors.append('wrong related group')
            result['related'] = task
    except Exception as e:
        if tab:
            result['visible'] = await page.evaluate("""() => [...new Set([...document.querySelectorAll('#report [data-tab]')].filter(e=>e.offsetHeight).map(e=>e.dataset.tab))]""")
        errors.append(stage + ' ' + str(e).splitlines()[0][:150])
    finally:
        await context.close()
    return result


async def main():
    pages = await templates()
    menus = json.loads(subprocess.check_output(['node', 'qa/menu-inventory.cjs'], cwd=ROOT))
    targets = [(group, path) for group, paths in SECTIONS.items() for path in paths]
    targets.append(('Alias', '/research'))
    targets.extend((m['group'], '/', m['tab'], m['label']) for m in menus)
    if len(sys.argv) > 1:
        requested = set(sys.argv[1:])
        targets = [t for t in targets if (t[2] if len(t)>2 else t[1]) in requested]
        if len(targets) != len(requested):
            raise SystemExit('Unknown or ambiguous path or tool identifier')
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'))
        pool = asyncio.Semaphore(3)

        async def run(width, target):
            async with pool:
                r = await audit(browser, pages, width, *target)
                print(json.dumps(r), flush=True)
                return r

        results = await asyncio.gather(*(run(width, target) for target in targets for width in [390, 1440]))
        await browser.close()
    return int(any(row['errors'] for row in results))


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
