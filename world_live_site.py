"""New Year 2027 live page and world events calendar, served at /live/. Static files only."""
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
            "default-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
            "img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'none'")
        return response

def attach_world_live(app):
    if any(getattr(route, 'path', None) == '/live' for route in app.routes):
        raise RuntimeError('World live path already registered')
    if not (ASSET_DIRECTORY / 'index.html').is_file():
        return False
    app.mount('/live', WorldLiveFiles(directory=str(ASSET_DIRECTORY), html=True), name='world-live')
    return True
