import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
import existing_engines as ee
from trading_site import attach_trading_desk

class DecideTests(unittest.TestCase):
    def test_instrument_directory_is_get_only(self):
        import angel_session as session
        self.assertTrue(session.is_angel_url(session.MASTER_URL))
        self.assertFalse(session.is_angel_url(session.MASTER_URL+'?other=1'))
        with patch.object(session, '_http') as http:
            for args in [dict(payload={}),dict(headers={'Authorization':'test'})]:
                with self.assertRaises(ValueError):
                    session.request_bytes(session.MASTER_URL,**args)
            http.assert_not_called()

    def test_page(self):
        app=FastAPI()
        attach_trading_desk(app)
        client=TestClient(app)
        response=client.get('/decide/options')
        self.assertIn('Options decision',response.text)
        self.assertIn("script-src 'self'",response.headers['content-security-policy'])
        for asset in ('decide.css','decide.mjs','plan.mjs'):
            self.assertEqual(client.get('/trading/'+asset).status_code,200)

    def test_bse_feed_time_is_not_bid_time(self):
        app=FastAPI()
        app.include_router(ee.router)
        raw=dict(symbol='SENSEX',source='angel_one',success=True,expiry='2099-02-01',spot_feed_time=120,
                 chain_near_atm=[dict(strike=80000,ce_bid=45,ce_ask=46,ce_feed_time=121)])
        with patch('angel_options.index_snapshot',return_value=raw):
            data=TestClient(app).get('/api/existing-option-chain?region=IN&symbol=SENSEX').json()
        self.assertEqual(data['spot_feed_time'],120)
        self.assertEqual(data['rows'][0]['call']['feed_time'],121)
        self.assertIsNone(data['rows'][0]['call']['bid_time'])
        self.assertFalse(ee.option_snapshot(raw,'NIFTY','IN')['rows'])
