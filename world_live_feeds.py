"""Small cached read-only feeds for the /live page: planes, ships, earthquakes, hazards, space station.

Isolated from trading code. No keys, no database, no background work: an upstream is called only when a
visitor asks and the cached copy has expired. If it fails, the last good copy is served with its real age.
"""
import asyncio, logging, math, re, time
import httpx
from starlette.responses import JSONResponse

log = logging.getLogger(__name__)
MAX_BYTES = 8_000_000
HEADERS = {'User-Agent': 'celesys.ai live world page', 'Digitraffic-User': 'celesys.ai/live', 'Accept': 'application/json'}
HUBS = {'london': ('London', 51.47, -0.45), 'newyork': ('New York', 40.64, -73.78), 'tokyo': ('Tokyo', 35.55, 139.78),
        'dubai': ('Dubai', 25.25, 55.36), 'losangeles': ('Los Angeles', 33.94, -118.41), 'frankfurt': ('Frankfurt', 50.03, 8.56),
        'sydney': ('Sydney', -33.95, 151.18), 'chicago': ('Chicago', 41.98, -87.90)}
AIRLINE = re.compile(r'^(?!EJA|EJM|LXJ|VJT|JTL|XOJ|TWY)[A-Z]{3}\d[A-Z0-9]{0,4}$')  # minus business-jet operators
HAZARDS = {'TC': 'cyclone', 'FL': 'flood', 'VO': 'volcano', 'WF': 'wildfire'}


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def point(lon, lat):
    lon, lat = num(lon), num(lat)
    return None if lon is None or lat is None or abs(lon) > 180 or abs(lat) > 90 else [round(lon, 3), round(lat, 3)]


def text(v, n=60):
    return ' '.join(str(v or '').split())[:n]


class Budget:
    """Token bucket that keeps plane lookups under adsb.lol's 500 a day for one address."""
    def __init__(self, burst=40, every=190.0):
        self.burst, self.every, self.tokens, self.at, self.paused = burst, every, float(burst), time.monotonic(), 0.0

    def take(self):
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.at) / self.every)
        self.at = now
        if now < self.paused or self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Feeds:
    def __init__(self, get=None):
        self.cache, self.locks, self.failed, self.budget = {}, {}, {}, Budget()
        self.get = get or self._get

    async def _get(self, url):
        async with httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5), headers=HEADERS, follow_redirects=False) as c:
            async with c.stream('GET', url) as r:
                if r.status_code == 429 and 'adsb.lol' in url:
                    wait = r.headers.get('retry-after', '')
                    self.budget.paused = time.monotonic() + (min(int(wait), 86400) if wait.isdigit() else 900)
                r.raise_for_status()
                body = bytearray()
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_BYTES:
                        raise ValueError('feed too large')
        import json
        return json.loads(bytes(body))

    async def cached(self, key, ttl, make, allow=lambda: True, keep=1800):
        """Return (data, age in seconds), or (None, None) when there is nothing recent enough to show."""
        async with self.locks.setdefault(key, asyncio.Lock()):
            hit, now = self.cache.get(key), time.monotonic()
            if (not hit or now - hit[1] > ttl) and now - self.failed.get(key, -1e9) > 45 and allow():
                try:
                    hit = (await make(), time.monotonic())
                    self.cache[key] = hit
                except Exception as e:
                    self.failed[key] = time.monotonic()
                    log.warning('live feed %s unavailable: %s', key, type(e).__name__)
            age = time.monotonic() - hit[1] if hit else None
            return (hit[0], round(age)) if hit and age <= keep else (None, None)

    async def quakes(self):
        d = await self.get('https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson')
        out = []
        for f in d['features']:
            p, c = f['properties'], f['geometry']['coordinates']
            at, mag = point(c[0], c[1]), num(p.get('mag'))
            if at and mag is not None and p.get('type') == 'earthquake':
                out.append({'id': text(f.get('id')), 'p': at, 'mag': round(mag, 1), 'km': round(num(c[2]) or 0),
                            'place': text(p.get('place'), 90), 't': int(p['time']), 'tsunami': bool(p.get('tsunami'))})
        return sorted(out, key=lambda q: -q['t'])[:40]

    async def hazards(self):
        d = await self.get('https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP')
        out = []
        for f in d['features']:
            p, c = f['properties'], f['geometry']['coordinates']
            at = point(c[0], c[1])
            if at and p.get('eventtype') in HAZARDS and str(p.get('iscurrent')).lower() == 'true':
                out.append({'id': '%s%s' % (p['eventtype'], text(p.get('eventid'), 20)), 'p': at, 'kind': HAZARDS[p['eventtype']],
                            'name': text(p.get('eventname') or '', 40), 'country': text(p.get('country'), 60),
                            'level': text(p.get('alertlevel'), 10).lower(), 'from': text(p.get('fromdate'), 19),
                            'to': text(p.get('todate'), 19), 'size': text((p.get('severitydata') or {}).get('severitytext'), 90)})
        rank = {'red': 0, 'orange': 1}
        out.sort(key=lambda h: h['to'], reverse=True)
        out.sort(key=lambda h: rank.get(h['level'], 2))
        return out[:80]

    async def station(self):
        t = int(time.time())
        d = await self.get('https://api.wheretheiss.at/v1/satellites/25544/positions?units=kilometers&timestamps='
                           + ','.join(str(t + 60 * i) for i in range(-3, 7)))
        out = [[int(x['timestamp']), *point(x['longitude'], x['latitude'])] for x in d]
        return {'path': sorted(out), 'km': round(d[3]['altitude']), 'kmh': round(d[3]['velocity'])}

    async def vessels(self):
        d = await self.get('https://meri.digitraffic.fi/api/ais/v1/vessels')
        return {v['mmsi']: (text(v.get('name'), 24), v['shipType'] // 10, text(v.get('destination'), 24))
                for v in d if isinstance(v.get('shipType'), int) and 60 <= v['shipType'] < 90}

    async def ships(self):
        """Passenger ships, cargo ships and tankers under way. Smaller and private boats are left out."""
        names, _ = await self.cached('vessels', 3600, self.vessels, keep=86400)
        if not names:
            raise ValueError('no ship register')
        d, now, out = await self.get('https://meri.digitraffic.fi/api/ais/v1/locations'), time.time() * 1000, []
        for f in d['features']:
            p, who = f['properties'], names.get(f.get('mmsi'))
            at, speed, course, seen = point(*f['geometry']['coordinates'][:2]), num(p.get('sog')), num(p.get('cog')), num(p.get('timestampExternal'))
            if who and at and speed is not None and course is not None and seen and 0.5 < speed < 60 and now - seen < 1_200_000:
                out.append([*at, round(speed, 1), round(course % 360), who[0], who[1], who[2], round((now - seen) / 1000)])
        return out[:1500]

    async def planes(self, hub):
        """Airline flights only. Private, business and military aircraft are left out on purpose."""
        _, lat, lon = HUBS[hub]
        d, out = await self.get('https://api.adsb.lol/v2/point/%s/%s/250' % (lat, lon)), []
        for a in d.get('ac') or []:
            at, name = point(a.get('lon'), a.get('lat')), text(a.get('flight'), 9)
            speed, track, seen = num(a.get('gs')), num(a.get('track')), num(a.get('seen_pos')) or 0
            if at and speed and track is not None and seen < 90 and a.get('alt_baro') != 'ground' and AIRLINE.match(name) \
                    and a.get('category') in ('A3', 'A4', 'A5') and not int(a.get('dbFlags') or 0) & 1:
                out.append([*at, round(speed), round(track), name, text(a.get('t'), 4), round(num(a.get('alt_baro')) or 0), round(seen)])
        return out[:900]


def attach_world_live_feeds(app, feeds=None):
    feeds = feeds or Feeds()

    def reply(body, seconds):
        return JSONResponse(body, headers={'Cache-Control': 'public, max-age=%d' % seconds, 'X-Content-Type-Options': 'nosniff'})

    async def world():
        jobs = (('quakes', 90, feeds.quakes), ('hazards', 600, feeds.hazards), ('station', 240, feeds.station), ('ships', 120, feeds.ships))
        got = await asyncio.gather(*(feeds.cached(k, ttl, make, keep=420 if k == 'station' else 1200) for k, ttl, make in jobs))
        return reply({'now': round(time.time() * 1000), **{j[0]: {'data': g[0], 'age': g[1]} for j, g in zip(jobs, got)}}, 30)

    async def planes(hub: str):
        hubs = list(HUBS)
        key = hubs[int(time.time() // 600) % len(hubs)] if hub == 'auto' else hub
        if key not in HUBS:
            return JSONResponse({'error': 'Unknown city'}, status_code=404)
        data, age = await feeds.cached('planes:' + key, 300, lambda: feeds.planes(key), feeds.budget.take, 720)
        name, lat, lon = HUBS[key]
        return reply({'hub': key, 'name': name, 'p': [lon, lat], 'data': data, 'age': age}, 30)

    app.add_api_route('/live/api/world', world, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/planes/{hub}', planes, methods=['GET'], include_in_schema=False)
    return feeds
