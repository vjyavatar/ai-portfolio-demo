import re, sys, unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world_live_site import attach_world_live

class WorldLiveTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        @self.app.get('/')
        def home(): return {'home': True}
        self.assertTrue(attach_world_live(self.app))
        self.client = TestClient(self.app)
    def test_page_and_files(self):
        r = self.client.get('/live/'); self.assertEqual(r.status_code, 200)
        for name in re.findall(r'(?:src|href)="(live\.[a-z]+)(?:\?v=\w+)?"', r.text):
            self.assertEqual(self.client.get('/live/' + name).status_code, 200, name)
        self.assertNotRegex(r.text, r'<script(?![^>]*src=)')
        self.assertIn("script-src 'self'", r.headers['content-security-policy'])
    def test_street_map_library_is_served_and_only_map_hosts_are_allowed(self):
        for name in ('maplibre-gl-csp.js', 'maplibre-gl-csp-worker.js'):
            self.assertEqual(self.client.get('/live/' + name).status_code, 200)
        csp = self.client.get('/live/').headers['content-security-policy']
        self.assertIn("connect-src 'self' https://tiles.openfreemap.org https://gibs.earthdata.nasa.gov https://elevation-tiles-prod.s3.amazonaws.com;", csp)
    def test_redirect_without_slash(self):
        self.assertEqual(self.client.get('/live', follow_redirects=True).status_code, 200)
    def test_missing_and_traversal(self):
        self.assertEqual(self.client.get('/live/nope.js').status_code, 404)
        self.assertEqual(self.client.get('/live/%2e%2e/api.py').status_code, 404)
    def test_home_untouched_and_no_double_mount(self):
        self.assertEqual(self.client.get('/').json(), {'home': True})
        with self.assertRaises(RuntimeError): attach_world_live(self.app)

if __name__ == '__main__': unittest.main()
