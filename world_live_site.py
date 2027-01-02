"""Live world page (globe, New Year map, events calendar) at /live/, with its small cached data feeds."""
import logging
from pathlib import Path
from starlette.staticfiles import StaticFiles

ASSET_DIRECTORY = Path(__file__).resolve().parent / 'world_live'

class WorldLiveFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers['Cache-Control'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; worker-src 'self' blob:; connect-src 'self' https://tiles.openfreemap.org https://gibs.earthdata.nasa.gov https://elevation-tiles-prod.s3.amazonaws.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
            "img-src 'self' data: blob: https://gibs.earthdata.nasa.gov https://sdo.gsfc.nasa.gov https://cdn.star.nesdis.noaa.gov https://radar.weather.gov https://noaadata.apps.nsidc.org; frame-src https://www.youtube-nocookie.com; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'none'")
        return response

def attach_world_live(app, feeds=None):
    if any(getattr(route, 'path', None) == '/live' for route in app.routes):
        raise RuntimeError('World live path already registered')
    if not (ASSET_DIRECTORY / 'index.html').is_file():
        return False
    try:  # the page still works if the feeds cannot load
        from world_live_feeds import attach_world_live_feeds
        attach_world_live_feeds(app, feeds)
    except Exception:
        logging.getLogger(__name__).exception('World live feeds unavailable; page stays active')
    app.mount('/live', WorldLiveFiles(directory=str(ASSET_DIRECTORY), html=True), name='world-live')
    return True
