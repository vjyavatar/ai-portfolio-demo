import asyncio, json, sys, time, unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world_live_feeds import Budget, Feeds
from world_live_site import attach_world_live
SAMPLES = (ROOT / 'tests' / 'world_live_samples.json').read_text(encoding='utf-8')

class Upstream:
    """Recorded replies from the real feeds, with ship times moved to now."""
    def __init__(self): self.calls, self.down = [], set()
    async def __call__(self, url):
        self.calls.append(url)
        name = next(n for k, n in (('usgs', 'quakes'), ('gdacs', 'alerts'), ('wheretheiss', 'iss'), ('vessels', 'vessels'), ('locations', 'ships'), ('adsb', 'planes'), ('wikipedia', 'news')) if k in url)
        if name in self.down: raise OSError('down')
        if name == 'iss':
            return [{'timestamp': int(t), 'longitude': i * 4.0, 'latitude': 1.0, 'altitude': 414.2, 'velocity': 27604.1} for i, t in enumerate(url.split('timestamps=')[1].split(','))]
        d = json.loads(SAMPLES)[name]
        if name == 'ships':
            for f in d['features']: f['properties']['timestampExternal'] = time.time() * 1000 - 5000
        return d

class FeedTests(unittest.TestCase):
    def setUp(self):
        self.up = Upstream(); self.feeds = Feeds(self.up); self.app = FastAPI()
        attach_world_live(self.app, self.feeds); self.c = TestClient(self.app)
    def test_world(self):
        d = self.c.get('/live/api/world').json()
        self.assertEqual([len(d['quakes']['data']) > 0, len(d['hazards']['data']) > 0, len(d['station']['data']['path'])], [True, True, 10])
        ships = d['ships']['data']; self.assertTrue(ships)
        for s in ships: self.assertIn(s[5], (6, 7, 8)); self.assertGreater(s[2], .5)
    def test_cached_and_shared(self):
        for _ in range(5): self.c.get('/live/api/world'); self.c.get('/live/api/planes/newyork')
        self.assertEqual(len(self.up.calls), 9)  # quakes, hazards, station, two for ships, three days of news, planes
    def test_planes_are_airline_flights_only(self):
        d = self.c.get('/live/api/planes/newyork').json()
        self.assertEqual(d['name'], 'New York'); self.assertTrue(d['data'])
        for p in d['data']: self.assertRegex(p[4], r'^[A-Z]{3}\d')
        raw = {(a.get('flight') or '').strip(): a for a in json.loads(SAMPLES)['planes']['ac']}
        self.assertTrue(all(raw[p[4]].get('alt_baro') != 'ground' for p in d['data']))
    def test_unknown_city_never_reaches_upstream(self):
        self.assertEqual(self.c.get('/live/api/planes/atlantis').status_code, 404); self.assertEqual(self.up.calls, [])
    def test_one_feed_down_leaves_the_rest(self):
        self.up.down = {'quakes', 'ships'}; r = self.c.get('/live/api/world'); d = r.json()
        self.assertEqual(r.status_code, 200); self.assertIsNone(d['quakes']['data']); self.assertIsNone(d['ships']['data']); self.assertTrue(d['hazards']['data'])
        n = len(self.up.calls); self.c.get('/live/api/world'); self.assertEqual(len(self.up.calls), n)  # waits before retrying
    def test_old_copy_is_served_with_its_age_then_dropped(self):
        self.c.get('/live/api/world'); self.up.down = {'quakes'}
        d, at = self.feeds.cache['quakes']; self.feeds.cache['quakes'] = (d, at - 300)
        self.assertGreaterEqual(self.c.get('/live/api/world').json()['quakes']['age'], 300)
        self.feeds.cache['quakes'] = (d, at - 5000); self.assertIsNone(self.c.get('/live/api/world').json()['quakes']['data'])
    def test_plane_budget_stays_under_daily_limit(self):
        b = Budget(); self.assertLess(b.burst + 86400 / b.every, 500)
        b.tokens = 1; self.assertTrue(b.take()); self.assertFalse(b.take())
        b.tokens = 5; b.paused = time.monotonic() + 60; self.assertFalse(b.take())
    def test_bad_upstream_rows_do_not_break_or_leak(self):
        async def junk(url): return {'features': [{'id': '<b>x</b>', 'properties': {'mag': 5, 'type': 'earthquake', 'time': 1, 'place': 'a' * 500}, 'geometry': {'coordinates': [999, 0, 1]}}]}
        self.assertEqual(asyncio.run(Feeds(junk).quakes()), [])
    def test_news_has_topic_source_and_plain_text(self):
        n = self.c.get('/live/api/world').json()['news']['data']
        self.assertEqual([x['topic'] for x in n[:4]], ['Business and economy', 'Sports', 'Science and technology', 'Disasters and accidents'])
        self.assertEqual((n[0]['head'], n[0]['src'], n[0]['url']), ('Economy of Bangladesh', 'The Daily Star', 'https://example.com/a'))
        for x in n: self.assertNotRegex(x['text'], r'[<>]|\(The Daily'); self.assertTrue(x['url'].startswith('https://'))
    def test_news_skips_a_day_with_no_page(self):
        async def none(url): return {'error': {'code': 'missingtitle'}}
        with self.assertRaises(ValueError): asyncio.run(Feeds(none).news())
    def test_page_still_served(self):
        self.assertEqual(self.c.get('/live/').status_code, 200)

if __name__ == '__main__': unittest.main()
