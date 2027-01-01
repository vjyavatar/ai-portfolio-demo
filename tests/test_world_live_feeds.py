import asyncio, datetime, json, sys, time, unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world_live_feeds import DEPTH, Budget, Feeds
from world_live_site import attach_world_live
SAMPLES = (ROOT / 'tests' / 'world_live_samples.json').read_text(encoding='utf-8')

class Upstream:
    """Recorded replies from the real feeds, with ship times moved to now."""
    def __init__(self): self.calls, self.down = [], set()
    async def __call__(self, url):
        self.calls.append(url)
        name = next(n for k, n in (('usgs', 'quakes'), ('algolia', 'hn'), ('huggingface', 'hf'), ('gdacs', 'alerts'), ('wheretheiss', 'iss'), ('vessels', 'vessels'), ('locations', 'ships'), ('adsb', 'planes'), ('wikipedia', 'news'), ('weather.gov', 'warnings')) if k in url)
        if name in self.down: raise OSError('down')
        if name == 'warnings':
            return {'features': [{'properties': {'event': e, 'areaDesc': 'Here; There', 'ends': '2027-01-02T00:00:00Z', 'geocode': {'UGC': u}}} for e, u in
                                 (('Blizzard Warning', ['NVZ001', 'CAZ002']), ('Tornado Warning', ['OKC001']), ('Dense Fog Advisory', ['OKC001']), ('Tornado Warning', ['XXC001']))]}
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
        self.assertEqual(len(self.up.calls), 10)  # quakes, hazards, station, two for ships, three days of news, warnings, planes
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
    def test_warnings_are_grouped_by_state_tornadoes_first(self):
        w = self.c.get('/live/api/world').json()['warnings']['data']
        self.assertEqual([(x['event'], x['state']) for x in w], [('Tornado Warning', 'Oklahoma'), ('Blizzard Warning', 'California'), ('Blizzard Warning', 'Nevada')])
    def water(self, rows, city='hyderabad'):
        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).date()
        async def get(url):
            if 'a125aa1f' in url: return {'result': {'records': [{'Station': 'Saroornagar_1', 'District': 'RANGA REDDY', 'Data Acquisition Time': '01-01-2026 00:00', DEPTH: '-15.0'}]}}
            if '137d0a1c' in url: return {'result': {'records': []}}
            return {'result': {'records': [{'Station': s, 'District': 'X', 'Data Acquisition Time': (today - datetime.timedelta(days=d)).strftime('%d-%m-%Y 00:00'), DEPTH: v} for s, d, v in rows]}}
        return asyncio.run(Feeds(get).water(city))
    def test_water_keeps_sound_wells_and_drops_faulty_ones(self):
        w = self.water([('Ameerpet_1', 1, '-9.5'), ('Ameerpet_1', 0, '-9.7'), ('Maredpally(S)', 0, '70.677'), ('Kondapur_2', 0, '-102.4'), ('Saroornagar_1', 0, '-38.6'),
                        ('Serilingampally_2', 5, '-24.5'), ('Serilingampally_2', 0, '-7.3'), ('Far Village', 0, '-5'), ('Kphb', 0, '-48.0'), ('Kapra_1', 0, None)])
        self.assertEqual([(x['name'], x['m']) for x in w['wells']], [('KPHB Colony', 48.0), ('Ameerpet', 9.7)])
        self.assertEqual(w['wells'][1]['p'], [78.448, 17.437])
    def test_water_reads_states_that_file_depth_as_positive(self):
        w = self.water([('Sunder Nursery Pz', 0, '4.925'), ('vivek vihar(Pz)_1', 0, '24.9')], 'delhi')
        self.assertEqual([(x['name'], x['m'], x['p']) for x in w['wells']], [('Vivek Vihar', 24.9, None), ('Sunder Nursery', 4.9, None)])
    def test_water_unknown_place_never_reaches_upstream(self):
        self.assertEqual(self.c.get('/live/api/water/atlantis').status_code, 404); self.assertEqual(self.up.calls, [])
    def test_air_needs_four_outdoor_sensors_and_no_key_means_no_india_call(self):
        calls = []
        async def get(url):
            calls.append(url); return [{'location': {'latitude': '51.5', 'longitude': '-0.1', 'indoor': i == 9}, 'sensordatavalues': [{'value_type': 'P2', 'value': str(v)}]} for i, v in enumerate((5, 7, 9, 11, 0, 0, 0, 0, 0, 800))] + [{'location': {'latitude': '48.86', 'longitude': '2.35'}, 'sensordatavalues': [{'value_type': 'P2', 'value': '3'}]}]
        a = asyncio.run(Feeds(get).air()); self.assertEqual([(x['name'], x['pm'], x['n']) for x in a['world']], [('London', 8, 4)]); self.assertEqual((a['india'], len(calls)), ([], 1))
    def test_ai_keeps_ai_headlines_from_publishers_and_drops_adult_models(self):
        d = self.c.get('/live/api/ai').json()['data']
        self.assertEqual([n['points'] for n in d['news']], [726, 561, 190, 153, 86, 85])
        self.assertEqual(d['news'][0]['host'], 'notebookcheck.net')
        self.assertEqual(len(d['models']), 6)
    def test_ai_still_answers_when_one_source_is_down(self):
        self.up.down = {'hn'}
        d = self.c.get('/live/api/ai').json()['data']
        self.assertEqual([len(d['news']), len(d['models'])], [0, 6])
    def test_page_still_served(self):
        self.assertEqual(self.c.get('/live/').status_code, 200)

if __name__ == '__main__': unittest.main()
