"""Small cached read-only feeds for the /live page: planes, ships, earthquakes, hazards, space station, world news,
weather, US storm warnings and Indian groundwater.

Isolated from trading code. No keys, no database, no background work: an upstream is called only when a
visitor asks and the cached copy has expired. If it fails, the last good copy is served with its real age.
"""
import asyncio, datetime, json, logging, math, os, re, statistics, time
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urlsplit
import httpx
from starlette.responses import JSONResponse

log = logging.getLogger(__name__)
MAX_BYTES = 8_000_000
HEADERS = {'User-Agent': 'CelesysLiveWorld/1.0 (https://celesys.ai/live/)', 'Digitraffic-User': 'celesys.ai/live', 'Accept': 'application/json'}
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


AI_WORDS = re.compile(r"\b(AI|A\.I\.|AGI|LLMs?|GPT\S*|ChatGPT|OpenAI|Anthropic|Claude|Gemini|Grok|DeepSeek|Qwen\S*|Llama\S*|Mistral|Hugging Face|superintelligence|robots?|humanoids?|neural networks?|machine learning)\b")
SOCIAL = {'x.com', 'twitter.com', 'reddit.com', 'imgur.com', 'facebook.com', 'instagram.com', 'youtube.com', 'youtu.be', 'archive.ph'}
MODEL = re.compile(r'^[\w.-]{1,60}/[\w.-]{1,90}$')
ADULT = re.compile(r'nsfw|not-for-all|uncensor|abliterat|porn|erotic|hentai|undress|nud(e|ify)', re.I)


def text(v, n=60):
    return ' '.join(str(v or '').split())[:n]


CITIES = [('Hyderabad', 78.47, 17.38), ('Delhi', 77.21, 28.61), ('Mumbai', 72.88, 19.08), ('Bengaluru', 77.59, 12.97), ('Chennai', 80.27, 13.08),
          ('Kolkata', 88.36, 22.57), ('Jaipur', 75.79, 26.91), ('Srinagar', 74.8, 34.08), ('Dubai', 55.3, 25.2), ('London', -0.13, 51.51), ('Paris', 2.35, 48.86),
          ('Berlin', 13.4, 52.52), ('Oslo', 10.75, 59.91), ('Reykjavik', -21.9, 64.15), ('Moscow', 37.62, 55.76), ('Istanbul', 28.98, 41.01), ('Cairo', 31.24, 30.04),
          ('Lagos', 3.38, 6.52), ('Nairobi', 36.82, -1.29), ('Johannesburg', 28.05, -26.2), ('Tokyo', 139.69, 35.69), ('Sapporo', 141.35, 43.06), ('Seoul', 126.98, 37.57),
          ('Beijing', 116.4, 39.9), ('Singapore', 103.82, 1.35), ('Jakarta', 106.85, -6.21), ('Sydney', 151.21, -33.87), ('Auckland', 174.76, -36.85),
          ('New York', -74.01, 40.71), ('Toronto', -79.38, 43.65), ('Chicago', -87.63, 41.88), ('Denver', -104.99, 39.74), ('Los Angeles', -118.24, 34.05),
          ('Anchorage', -149.9, 61.22), ('Mexico City', -99.13, 19.43), ('São Paulo', -46.63, -23.55), ('Buenos Aires', -58.38, -34.6)]
STATES = {k: (n, x, y) for k, n, x, y in (v.split('|') for v in (
    'AL|Alabama|-86.8|32.8;AK|Alaska|-152|64;AZ|Arizona|-111.7|34.3;AR|Arkansas|-92.4|34.8;CA|California|-119.5|37.2;CO|Colorado|-105.5|39;CT|Connecticut|-72.7|41.6;'
    'DE|Delaware|-75.5|39;FL|Florida|-81.7|28.1;GA|Georgia (US)|-83.4|32.7;HI|Hawaii|-157|20.3;ID|Idaho|-114.6|44.4;IL|Illinois|-89.2|40;IN|Indiana|-86.3|39.9;'
    'IA|Iowa|-93.5|42;KS|Kansas|-98.4|38.5;KY|Kentucky|-85.3|37.5;LA|Louisiana|-92|31;ME|Maine|-69.2|45.4;MD|Maryland|-76.8|39;MA|Massachusetts|-71.8|42.3;'
    'MI|Michigan|-84.7|44.3;MN|Minnesota|-94.3|46.3;MS|Mississippi|-89.7|32.7;MO|Missouri|-92.5|38.4;MT|Montana|-109.6|47;NE|Nebraska|-99.8|41.5;NV|Nevada|-116.6|39.3;'
    'NH|New Hampshire|-71.6|43.7;NJ|New Jersey|-74.7|40.2;NM|New Mexico|-106.1|34.4;NY|New York State|-75.5|42.9;NC|North Carolina|-79.4|35.5;ND|North Dakota|-100.5|47.5;'
    'OH|Ohio|-82.8|40.3;OK|Oklahoma|-97.5|35.6;OR|Oregon|-120.6|43.9;PA|Pennsylvania|-77.8|40.9;RI|Rhode Island|-71.5|41.7;SC|South Carolina|-80.9|33.9;SD|South Dakota|-100.2|44.4;'
    'TN|Tennessee|-86.3|35.9;TX|Texas|-99.3|31.5;UT|Utah|-111.7|39.3;VT|Vermont|-72.7|44.1;VA|Virginia|-78.8|37.5;WA|Washington State|-120.4|47.4;WV|West Virginia|-80.6|38.6;'
    'WI|Wisconsin|-89.8|44.6;WY|Wyoming|-107.6|43').split(';'))}
WARNINGS = {'Tornado Warning': 'tornado', 'Tornado Watch': 'tornado', 'Severe Thunderstorm Warning': 'thunder', 'Blizzard Warning': 'snow',
            'Winter Storm Warning': 'snow', 'Ice Storm Warning': 'snow', 'Snow Squall Warning': 'snow', 'Hurricane Warning': 'cyclone', 'Flash Flood Warning': 'flood'}
# Groundwater telemetry on India's National Water Data Portal. Coordinates in that file are wrong for many wells
# (Ameerpet and Tarnaka sit kilometres away), so Hyderabad areas are placed from this table and the file's are ignored.
NWDP = 'https://nwdp.nwic.gov.in/api/3/action/datastore_search?'
DEPTH = 'Groundwater Level Telemetry 6 Hourly (meter)'
TS, TS_OLD, CG = 'ce37832e-2783-423f-90e2-ab40eaa32ed1', 'a125aa1f-c813-4216-a313-4616740b2c27', '137d0a1c-8fe0-4bb1-97a8-983c28ec96db'
HYD = ['HYDERABAD', 'MEDCHAL', 'RANGA REDDY']
WATER = {'hyderabad': ('Hyderabad', 78.462, 17.412, [(TS, HYD), (CG, HYD)], (TS_OLD, HYD))}
for _n, _x, _y, _id in (v.split('|') for v in """Andhra Pradesh|80.0|15.9|1c162dd4-5376-412a-bcaa-135eecdece94
Arunachal Pradesh|94.7|28.2|6cb9710f-b898-401c-8f08-ed3955621c15
Assam|92.9|26.2|b9e460b1-84f9-42c3-b85c-ec51d696957b
Bihar|85.3|25.6|94975719-0754-4fc0-853d-435413e5b0ff
Chandigarh|76.78|30.73|0e479a80-ec78-4771-b7f7-7ffaca8dc26a
Chhattisgarh|81.9|21.3|40c11a45-e4ca-46a6-9af7-497844bf5267
Delhi|77.21|28.61|4fad50b3-1bce-43e0-a794-ffaf57d2a139
Goa|74.1|15.35|6a4a0630-f612-4d57-b340-51c151ab7562
Gujarat|71.6|22.7|b496e769-a678-4948-bd91-de3894fb9471
Haryana|76.1|29.1|bfc07a76-e85b-4e35-89d6-f707fb3a3128
Himachal Pradesh|77.2|31.8|619aec0d-d2f4-4229-a941-4a5fb78a614c
Jammu and Kashmir|75.3|33.8|64f88a38-4f7d-4ae0-b316-8ffc4fdb48da
Jharkhand|85.3|23.6|83339d36-e9b1-4734-8604-b5c5727e5e6e
Karnataka|76.1|14.7|b9a76d29-078e-4551-8092-e22f0e60bb45
Kerala|76.4|10.4|570f6e27-38e7-4cda-a855-ee63ed9c26bb
Madhya Pradesh|78.4|23.5|ad5b97a5-9c42-443b-8069-e1c33875239c
Maharashtra|75.9|19.4|53d52a41-1853-449a-b54c-566054a5ad58
Meghalaya|91.3|25.5|5839112c-afb1-472e-9326-6eaa23c9a12f
Nagaland|94.5|26.1|d66c54d5-db07-4d24-a751-16443f884228
Odisha|84.4|20.5|41c4bba1-a67d-421d-941f-b59e1c7691cd
Puducherry|79.81|11.94|c234c878-5111-459c-b425-b3baa4a0c08c
Punjab|75.4|30.9|8d6526d8-e33d-4401-bea1-e34d259d7070
Rajasthan|74.2|26.6|931ff862-f13e-4754-83f9-55e0dc894f2d
Tamil Nadu|78.4|11.1|3bd0c6d5-dd9b-4c07-9c60-6410c1c6bd56
Telangana|79.2|17.9|
Tripura|91.7|23.7|cd023229-a909-4b92-b5e0-5b2f5a34f850
Uttar Pradesh|80.9|27.1|4805b4dc-2d3d-4440-bfbd-968d749493e2
Uttarakhand|79.2|30.1|6a5836fd-03e8-449c-908f-b98e1f7ffa10
West Bengal|87.9|23.3|75641310-f255-4856-bbac-31306f464488""".splitlines()):
    WATER[_n.lower().replace(' ', '-')] = (_n, float(_x), float(_y), [(_id, None)] if _id else [(TS, None), (CG, None)], None)
# Cities with several open Sensor.Community outdoor dust sensors. Places with fewer than 4 working sensors are not shown.
DUST = [('London', -0.12, 51.51), ('Paris', 2.35, 48.86), ('Berlin', 13.4, 52.52), ('Hamburg', 10, 53.55), ('Munich', 11.57, 48.14), ('Amsterdam', 4.9, 52.37), ('Brussels', 4.35, 50.85),
        ('Warsaw', 21.01, 52.23), ('Krakow', 19.94, 50.06), ('Prague', 14.43, 50.08), ('Vienna', 16.37, 48.21), ('Budapest', 19.04, 47.5), ('Sofia', 23.32, 42.7), ('Plovdiv', 24.75, 42.14),
        ('Belgrade', 20.46, 44.79), ('Skopje', 21.43, 42), ('Sarajevo', 18.41, 43.86), ('Bucharest', 26.1, 44.43), ('Athens', 23.73, 37.98), ('Rome', 12.5, 41.9), ('Milan', 9.19, 45.46),
        ('Madrid', -3.7, 40.42), ('Zurich', 8.54, 47.38), ('Stockholm', 18.07, 59.33), ('Dublin', -6.26, 53.35), ('Kyiv', 30.52, 50.45), ('Moscow', 37.62, 55.76), ('Saint Petersburg', 30.34, 59.93),
        ('Yerevan', 44.51, 40.18), ('Kathmandu', 85.32, 27.71), ('Bangkok', 100.5, 13.75), ('Lahore', 74.34, 31.55), ('Karachi', 67.01, 24.86), ('Tokyo', 139.69, 35.69), ('Sydney', 151.21, -33.87), ('Buenos Aires', -58.38, -34.6)]
AREAS = {k.strip(): (n.strip(), float(x), float(y)) for k, n, x, y in (v.split('|') for v in """Ali Café|Amberpet, Ali Cafe|78.512|17.390
Aliyabad_1|Aliabad|78.472|17.345
Ameerpet_1|Ameerpet|78.448|17.437
Bahadurpura_1|Bahadurpura|78.457|17.353
Barkas_1|Barkas|78.487|17.304
Boiguda|Bhoiguda|78.494|17.425
Bowenpally_2|Bowenpally|78.480|17.470
Bowenpally_1|Bowenpally, second well|78.474|17.474
Chandraingutta|Chandrayangutta|78.478|17.319
Chilkalguda|Chilkalguda|78.507|17.426
Cme Premises, Chinthalbasti|Chintal Basti|78.452|17.408
Darul Shifa|Darulshifa|78.482|17.371
Fever Hospital, Nallakunta|Nallakunta|78.502|17.397
Golconda Mandal|Golconda|78.401|17.384
Govt.Jr.College,West Maredpally|West Marredpally|78.502|17.446
West Maredpally_1|West Marredpally, second well|78.498|17.450
Govt. Polytechnic, Masab Tank.|Masab Tank|78.455|17.402
Gudimalkapur_1|Gudimalkapur|78.435|17.385
Himayanagar|Himayatnagar|78.485|17.402
Indira Park|Indira Park|78.487|17.413
Juvinile Home|Saidabad|78.510|17.357
Kishanbag And Pooranapool 2|Kishanbagh|78.455|17.362
Kulsanapur|Kulsumpura|78.455|17.376
Langer House_1|Langar Houz|78.418|17.377
Langarhouse_1|Langar Houz, second well|78.412|17.373
Maredpally(S)|East Marredpally|78.510|17.447
Musheerabad Mandal|Musheerabad|78.500|17.418
Nimh,Hasmathpet|Hasmathpet|78.482|17.480
Shalivahana Nagar|Shalivahana Nagar|78.520|17.369
S.R.Nagar|SR Nagar|78.443|17.443
Tarnaka_1|Tarnaka|78.538|17.428
Tirumalgiri_1|Tirumalagiri|78.505|17.475
Uppuguda|Uppuguda|78.488|17.330
Vengal Rao Park, Srinagar Colony|Srinagar Colony|78.440|17.425
Attapur_3|Attapur|78.429|17.366
Autonagar_1|Autonagar|78.572|17.343
Bhupesh Guptha Nagar Jillalguda|Jillelaguda|78.523|17.325
Gachibowli_1|Gachibowli|78.350|17.440
Gaganpahad|Gaganpahad|78.425|17.287
Gopanpally|Gopanpally|78.305|17.450
Hafeezpet_1|Hafeezpet|78.358|17.484
Hayathnagar_1|Hayathnagar|78.605|17.327
Himayath Sagar|Himayat Sagar|78.355|17.320
Kattedan, Rajendranagar|Katedan|78.438|17.310
Kharmanghat|Karmanghat|78.535|17.341
Kondapur_2|Kondapur|78.363|17.463
Madhapur_1|Madhapur|78.391|17.448
Mailardevpally|Mailardevpally|78.443|17.325
Mansoorabad_1|Mansoorabad|78.562|17.353
Miyapur_1|Miyapur|78.357|17.497
Miyapur-PZ_1|Miyapur, second well|78.351|17.502
Nanakramguda_1|Nanakramguda|78.345|17.417
Raidurgam|Raidurg|78.385|17.425
Rajendranagar_2|Rajendranagar|78.402|17.320
Rajendranagar_1|Rajendranagar, second well|78.408|17.326
Sahednagar Colony|Saheb Nagar|78.572|17.326
Saroornagar_1|Saroornagar|78.533|17.356
Saroornagar-pz_1|Saroornagar, second well|78.528|17.351
Serilingampally_2|Serilingampally|78.317|17.484
Serilingampally_1|Serilingampally, second well|78.323|17.479
Shivarampally|Shivarampally|78.432|17.335
Vanasthalipuram-Pz|Vanasthalipuram|78.560|17.334
Alwal_2|Alwal|78.503|17.502
Bollaram/ Alwal|Bolarum|78.517|17.528
Chengicherla|Chengicherla|78.609|17.436
Hasmathpet_1|Hasmathpet, second well|78.488|17.485
Jeedimetla/Peta Basheerabad|Jeedimetla|78.480|17.513
Kapra_1|Kapra|78.568|17.487
Kphb|KPHB Colony|78.391|17.493
Kukatpalli|Kukatpally|78.411|17.485
Mahendrahills|Mahendra Hills|78.525|17.456
Malkajgiri|Malkajgiri|78.532|17.447
Moula-Ali|Moula Ali|78.560|17.465
Moulali_1|Moula Ali, second well|78.566|17.460
Moulali-Pz_1|Moula Ali, third well|78.554|17.460
Nacharam_2|Nacharam|78.557|17.430
Nacharam (Mallapur)|Mallapur|78.577|17.447
Nagole_1|Nagole|78.566|17.374
Neredmet|Neredmet|78.535|17.478
Pirjadiguda (Medipally)|Peerzadiguda|78.600|17.399
Quthbullapur_1|Quthbullapur|78.458|17.500
Ramanthapur_1|Ramanthapur|78.532|17.394
Shaktinagar Moosapet|Moosapet|78.424|17.468
Uppal Ghmc|Uppal|78.560|17.401
Uppal_1|Uppal, second well|78.566|17.406
Amberpet_1|Amberpet|78.517|17.386
Bagh Lingampally-PZ_1|Baghlingampally|78.497|17.402
Begampet (Balkampet)|Balkampet|78.450|17.446
Begampet (IMD)|Begumpet|78.468|17.452
Erragadda-PZ_1|Erragadda|78.432|17.456
Falaknama_1|Falaknuma|78.474|17.331
Lalaguda-Pz_1|Lalaguda|78.520|17.437
Osmania University (Inhouse)|Osmania University|78.527|17.413
Shanti nagar_1|Shanti Nagar|78.456|17.397""".splitlines())}


class CurrentEvents(HTMLParser):
    """Reads one day of Wikipedia's Current events portal into topic, story, summary and source link."""
    def __init__(self):
        super().__init__()
        self.items, self.topic, self.stack, self.bold, self.link, self.depth, self.on = [], '', [], None, None, 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'div':
            if self.on:
                self.depth += 1
            elif 'current-events-content' in (a.get('class') or '').split():
                self.on, self.depth = True, 1
        if not self.on:
            return
        if tag == 'b' and not self.stack:
            self.bold = ''
        elif tag == 'li':
            if self.stack:
                self.stack[-1]['leaf'] = False
            self.stack.append({'text': '', 'leaf': True, 'url': '', 'src': ''})
        elif tag == 'a' and self.stack and 'external' in (a.get('class') or '') and re.match(r'https?://', a.get('href') or ''):
            self.link = [a['href'], '']

    def handle_endtag(self, tag):
        if not self.on:
            return
        if tag == 'div':
            self.depth -= 1
            self.on = self.depth > 0
        elif tag == 'b' and self.bold is not None:
            self.topic, self.bold = text(self.bold, 50), None
        elif tag == 'a' and self.link:
            if not self.stack[-1]['url']:
                self.stack[-1]['url'], self.stack[-1]['src'] = self.link[0][:600], text(self.link[1].strip('() '), 40)
            self.link = None
        elif tag == 'li' and self.stack:
            x = self.stack.pop()
            body = text(x['text'], 420)
            if x['leaf'] and len(body) > 30 and x['url']:
                self.items.append({'topic': self.topic, 'head': text(self.stack[-1]['text'], 90) if self.stack else '',
                                   'text': body, 'url': x['url'], 'src': x['src']})

    def handle_data(self, data):
        if self.bold is not None:
            self.bold += data
        elif self.link:
            self.link[1] += data
        elif self.stack and self.on:
            self.stack[-1]['text'] += data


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
        self.air_key = os.environ.get('DATA_GOV_IN_KEY', '').strip()  # free key from data.gov.in, needed for India's official air quality
        self.plane_key = os.environ.get('ADSB_LOL_KEY', '').strip()  # optional free key from adsb.lol, 1,000 lookups a day
        if self.plane_key:
            self.budget = Budget(40, 92.0)
        self.get = get or self._get

    async def _get(self, url):
        slow = 'nwdp.nwic.gov.in' in url or 'data.gov.in' in url  # the portal searches hundreds of thousands of rows
        async with httpx.AsyncClient(timeout=httpx.Timeout(45 if slow else 10, connect=8), headers=HEADERS, follow_redirects=False) as c:
            async with c.stream('GET', url, headers={'x-api-key': self.plane_key} if self.plane_key and url.startswith('https://api.adsb.lol/') else None) as r:
                if r.status_code == 429 and 'adsb.lol' in url:
                    wait = r.headers.get('retry-after', '')
                    self.budget.paused = time.monotonic() + (min(int(wait), 86400) if wait.isdigit() else 900)
                r.raise_for_status()
                body = bytearray()
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_BYTES:
                        raise ValueError('feed too large')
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

    async def news(self):
        """Today and the two days before, newest first. Text is CC BY-SA, credited on the page."""
        out, day = [], datetime.datetime.now(datetime.timezone.utc).date()
        for back in range(3):
            d = day - datetime.timedelta(days=back)
            page = '%d_%s_%d' % (d.year, d.strftime('%B'), d.day)
            r = await self.get('https://en.wikipedia.org/w/api.php?action=parse&page=Portal:Current_events/' + page + '&prop=text&format=json&formatversion=2')
            if 'parse' in r:  # a new day has no page until someone writes it
                p = CurrentEvents()
                p.feed(r['parse']['text'])
                out += [{'day': d.isoformat(), **x} for x in p.items]
        if not out:
            raise ValueError('no stories')
        return out[:90]

    async def warnings(self):
        """US National Weather Service tornado, storm and winter warnings, one line per state and type."""
        d = await self.get('https://api.weather.gov/alerts/active?' + urlencode({'status': 'actual', 'event': ','.join(WARNINGS)}, quote_via=quote))
        got = {}
        for f in d['features']:
            p = f['properties']
            kind = WARNINGS.get(p.get('event'))
            for st in {u[:2] for u in (p.get('geocode') or {}).get('UGC') or []} if kind else ():
                if st in STATES:
                    x = got.setdefault((st, p['event']), {'id': st + p['event'].replace(' ', ''), 'kind': kind, 'event': p['event'], 'state': STATES[st][0],
                                                          'p': [float(STATES[st][1]), float(STATES[st][2])], 'areas': [], 'ends': ''})
                    x['areas'] += [a for a in dict.fromkeys(text(a, 60) for a in str(p.get('areaDesc') or '').split(';')) if a not in x['areas']]
                    x['ends'] = max(x['ends'], text(p.get('ends') or p.get('expires'), 25))
        order = list(WARNINGS)
        return [{**x, 'areas': x['areas'][:6], 'more': max(0, len(x['areas']) - 6)} for x in sorted(got.values(), key=lambda x: (order.index(x['event']), x['state']))][:40]

    async def weather(self):
        """Current conditions for a fixed list of cities from MET Norway (CC BY 4.0), a few at a time."""
        gate = asyncio.Semaphore(5)

        async def one(name, lon, lat):
            async with gate:
                d = await self.get('https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=%.2f&lon=%.2f' % (lat, lon))
            now = d['properties']['timeseries'][0]['data']
            i, n = now['instant']['details'], now.get('next_1_hours') or now.get('next_6_hours') or {}
            return {'name': name, 'p': [lon, lat], 'c': round(i['air_temperature']), 'wind': round(i['wind_speed'] * 3.6), 'wet': round(i['relative_humidity']),
                    'sky': re.sub(r'[^a-z]', '', str((n.get('summary') or {}).get('symbol_code', '')).split('_')[0])[:40], 'mm': num((n.get('details') or {}).get('precipitation_amount')) or 0}
        got = await asyncio.gather(*(one(*c) for c in CITIES), return_exceptions=True)
        out = [x for x in got if isinstance(x, dict)]
        if len(out) < 5:
            raise ValueError('weather unavailable')
        return out

    async def air(self):
        """PM2.5 from open citizen sensors by city, plus India's official station index when a data.gov.in key is set."""
        async def world():
            near = {c[0]: [] for c in DUST}
            for x in await self.get('https://data.sensor.community/static/v2/data.dust.min.json'):
                where = x.get('location') or {}
                if where.get('indoor'):
                    continue
                la, lo = float(where['latitude']), float(where['longitude'])
                for name, lon, lat in DUST:
                    if abs(la - lat) < .22 and abs(lo - lon) < .32:
                        near[name] += [float(v['value']) for v in x['sensordatavalues'] if v.get('value_type') == 'P2' and 0 < float(v['value']) < 900]
            return [{'name': n, 'p': [lon, lat], 'pm': round(statistics.median(near[n])), 'n': len(near[n])} for n, lon, lat in DUST if len(near[n]) >= 4]

        async def india():
            if not self.air_key:
                return []
            d = await self.get('https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69?' + urlencode({'api-key': self.air_key, 'format': 'json', 'limit': 6000}))
            got = {}
            for x in d['records']:
                v, at = str(x.get('avg_value')), point(float(x.get('longitude') or 999), float(x.get('latitude') or 999))
                if v.isdigit() and at:
                    s = got.setdefault(x['station'], {'name': text(re.sub(r',[^,]*$| - \w+$', '', x['station']), 50), 'city': text(x.get('city'), 40).replace('_', ' '), 'state': text(x.get('state'), 40).replace('_', ' '),
                                                      'p': at, 'aqi': 0, 'by': '', 'k': 0, 'at': text(x.get('last_update'), 20)})
                    s['k'] += 1
                    if int(v) > s['aqi']:
                        s['aqi'], s['by'] = int(v), text(x.get('pollutant_id'), 10)
            return sorted((s for s in got.values() if s['k'] >= 3 and 0 < s['aqi'] <= 500), key=lambda s: -s['aqi'])

        a, b = await asyncio.gather(world(), india(), return_exceptions=True)
        a, b = (x if isinstance(x, list) else [] for x in (a, b))
        if not a and not b:
            raise ValueError('air quality unavailable')
        return {'world': sorted(a, key=lambda x: -x['pm']), 'india': b[:900]}

    async def ai(self):
        """AI headlines readers voted up on Hacker News in the last three days, and open models trending on Hugging Face."""
        since = int(time.time()) - 3 * 86400
        q = urlencode({'tags': 'story', 'numericFilters': 'points>80,created_at_i>%d' % since, 'hitsPerPage': 200,
                       'attributesToRetrieve': 'title,url,points,num_comments,created_at_i,objectID', 'attributesToHighlight': 'none'})
        got = await asyncio.gather(self.get('https://hn.algolia.com/api/v1/search?' + q),
                                   self.get('https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=30'), return_exceptions=True)
        news, models = [], []
        for h in got[0]['hits'] if isinstance(got[0], dict) else []:
            url, title = str(h.get('url') or ''), text(h.get('title'), 140)
            host = (urlsplit(url).hostname or '').removeprefix('www.') if url.startswith('https://') else ''
            if host and AI_WORDS.search(title) and host not in SOCIAL and num(h.get('points')):
                news.append({'id': text(h['objectID'], 12), 'title': title, 'url': url[:500], 'host': host[:60], 'points': int(h['points']),
                             'talk': int(num(h.get('num_comments')) or 0), 't': int(h['created_at_i']) * 1000})
        for m in got[1] if isinstance(got[1], list) else []:
            if MODEL.match(str(m.get('id'))) and not m.get('private') and not ADULT.search(json.dumps([m['id'], m.get('tags')])):
                models.append({'id': m['id'], 'likes': int(num(m.get('likes')) or 0), 'task': text(m.get('pipeline_tag'), 40), 'day': text(m.get('createdAt'), 10)})
        if not news and not models:
            raise ValueError('no AI stories')
        news.sort(key=lambda n: -n['points'])
        once = set()  # the same headline is often posted twice
        news = [n for n in news if not (n['title'].lower() in once or once.add(n['title'].lower()))]
        return {'news': news[:30], 'models': models[:12]}

    async def water(self, city):
        """Latest depth to water at each telemetry well, in metres below ground, leaving out readings that cannot be right."""
        name, lon, lat, sources, old = WATER[city]
        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).date()

        async def rows(resource, districts, days):
            f = {'Data Acquisition Time': [d.strftime('%d-%m-%Y 00:00') for d in days], **({'District': districts} if districts else {})}
            q = urlencode({'resource_id': resource, 'limit': 8000, 'fields': 'Station,District,Data Acquisition Time,' + DEPTH, 'filters': json.dumps(f)}, quote_via=quote)
            d = await self.get(NWDP + q)
            return [((text(x['Station']), text(x.get('District'), 40)), datetime.datetime.strptime(x['Data Acquisition Time'][:10], '%d-%m-%Y').date(), float(x[DEPTH]))
                    for x in d['result']['records'] if x.get('Station') and re.fullmatch(r'-?\d+(\.\d+)?', str(x.get(DEPTH)))]

        wells = {}
        for got in await asyncio.gather(*(rows(r_, d_, [today - datetime.timedelta(days=i) for i in range(10 if city == 'hyderabad' else 5)]) for r_, d_ in sources)):
            sign = -1 if sum(v < 0 for _, _, v in got) * 2 >= len(got) else 1  # most states file depth as negative, Delhi as positive
            for station, day, v in got:
                wells.setdefault(station, {})[day] = v * sign
        before = {}
        if old:
            try:
                for station, day, v in await rows(old[0], old[1], [today - datetime.timedelta(days=365 + i) for i in range(3)]):
                    before.setdefault(station[0], -v)
            except Exception:
                log.warning('live feed water: no readings from last year')
        out = []
        for (station, district), by_day in wells.items():
            day = max(by_day)
            m, last, first = by_day[day], before.get(station), by_day[min(by_day)]
            if not 0.05 < m <= (60 if city == 'hyderabad' else 150) or m == 1 or abs(m - first) > 10 or (last is not None and abs(m - last) > 20):
                continue
            place = AREAS.get(station) if city == 'hyderabad' else (re.sub(r'\s+', ' ', re.sub(r'(?i)[ -]*\(?\bpz\b\)?|_\d+$|\(5hallow\)|[ -]+pz(?=_)', '', station)).strip(' _-'), None, None)
            if place and city != 'hyderabad':
                n = re.sub(r'\([^)]*$', '', place[0]).strip(' _-,')
                for end in (name, district, 'taluk', 'ow', 'ew', 'pz'):  # names repeat the district and state at the end
                    n = re.sub(r'(?i)[ _-]+%s$' % re.escape(end), '', n).strip(' _-,') if end else n
                place = (n.title() if n.isupper() or n.islower() else n, None, None)
            if place and place[0]:
                out.append({'name': place[0], 'd': None if city == 'hyderabad' else district.title(), 'p': [place[1], place[2]] if place[1] else None, 'm': round(m, 1), 'day': day.isoformat(),
                            'yr': round(m - last, 1) if last is not None and 0.05 < last <= 60 else None})
        if not out:
            raise ValueError('no wells')
        out.sort(key=lambda x: -x['m'])
        return {'wells': out[:700], 'median': round(statistics.median(x['m'] for x in out), 1), 'day': max(x['day'] for x in out)}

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
        jobs = (('quakes', 90, feeds.quakes), ('hazards', 600, feeds.hazards), ('station', 240, feeds.station), ('ships', 120, feeds.ships), ('news', 1200, feeds.news), ('warnings', 180, feeds.warnings))
        got = await asyncio.gather(*(feeds.cached(k, ttl, make, keep={'station': 420, 'news': 21600}.get(k, 1200)) for k, ttl, make in jobs))
        return reply({'now': round(time.time() * 1000), **{j[0]: {'data': g[0], 'age': g[1]} for j, g in zip(jobs, got)}}, 30)

    async def planes(hub: str):
        hubs = list(HUBS)
        key = hubs[int(time.time() // 600) % len(hubs)] if hub == 'auto' else hub
        if key not in HUBS:
            return JSONResponse({'error': 'Unknown city'}, status_code=404)
        data, age = await feeds.cached('planes:' + key, 300, lambda: feeds.planes(key), feeds.budget.take, 720)
        name, lat, lon = HUBS[key]
        return reply({'hub': key, 'name': name, 'p': [lon, lat], 'data': data, 'age': age}, 30)

    async def weather():
        data, age = await feeds.cached('weather', 1800, feeds.weather, keep=10800)
        return reply({'data': data, 'age': age}, 300)

    async def air():
        data, age = await feeds.cached('air', 1200, feeds.air, keep=7200)
        return reply({'data': data, 'age': age}, 300)

    async def ai():
        data, age = await feeds.cached('ai', 900, feeds.ai, keep=10800)
        return reply({'data': data, 'age': age}, 300)

    async def water(city: str):
        if city not in WATER:
            return JSONResponse({'error': 'Unknown city'}, status_code=404)
        data, age = await feeds.cached('water:' + city, 10800, lambda: feeds.water(city), keep=172800)
        name, lon, lat = WATER[city][:3]
        return reply({'city': city, 'name': name, 'p': [lon, lat], 'data': data, 'age': age}, 600 if data else 30)

    app.add_api_route('/live/api/weather', weather, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/air', air, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/ai', ai, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/water/{city}', water, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/world', world, methods=['GET'], include_in_schema=False)
    app.add_api_route('/live/api/planes/{hub}', planes, methods=['GET'], include_in_schema=False)
    return feeds
