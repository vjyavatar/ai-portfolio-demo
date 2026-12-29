"""Offline market comparison interaction and response-order checks."""
import asyncio
import os
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright
from page_matrix import ROOT, ORIGIN


async def exercise(browser, width):
    page = await browser.new_page(viewport={"width": width, "height": 900})
    release = asyncio.Event()
    delayed = asyncio.Event()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    async def fixture(route):
        url = urlsplit(route.request.url)
        if url.hostname != urlsplit(ORIGIN).hostname:
            return await route.abort()
        if url.path == "/markets":
            return await route.fulfill(path=ROOT / "live_markets/markets.html")
        if url.path == "/static/atlas.css":
            return await route.fulfill(path=ROOT / "static/atlas.css")
        if url.path == "/api/live/verdict":
            symbol = parse_qs(url.query)["symbol"][0]
            if symbol == "NVDA":
                delayed.set()
                await release.wait()
            if symbol == "MSFT":
                return await route.fulfill(status=503, json={})
            verdict = dict(coverage=.45 if symbol == "AAPL" else .75,
                           score=88, label="Constructive", pillars=[], reasons=[])
            return await route.fulfill(json=dict(success=True, symbol=symbol,
                                       verdict=verdict, price=100, quality="Sample"))
        await route.fulfill(json={})

    await page.route("**/*", fixture)
    await page.goto(ORIGIN + "/markets#compare")
    await page.get_by_text("Apple vs Microsoft").click()
    desk = page.locator("#desk")
    await desk.get_by_text("Research unavailable.", exact=False).wait_for()
    assert "Insufficient data" in await desk.inner_text()
    assert "88.0" not in await desk.inner_text()
    await page.get_by_text("NVIDIA vs AMD").click()
    await asyncio.wait_for(delayed.wait(), 5)
    await page.get_by_text("TCS vs Infosys").click()
    await desk.get_by_text("TCS.NS", exact=False).first.wait_for()
    release.set()
    await page.wait_for_load_state("networkidle")
    assert "INFY.NS" in await desk.inner_text() and "NVDA" not in await desk.inner_text()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
    await page.locator("#peer").fill("TCS.NS")
    await page.locator("#lookup button").click()
    await desk.locator("article").first.wait_for()
    assert await desk.locator("article").count() == 1
    assert not errors, errors
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        for width in (360, 390, 1440):
            await exercise(browser, width)
            print("PASS", width)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
