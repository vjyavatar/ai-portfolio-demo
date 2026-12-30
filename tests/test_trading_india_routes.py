"""Synthetic India chain routing. No broker or exchange access."""
import json
import unittest
from unittest.mock import patch
from live_markets import service
from market_data import layer
import option_chain


class IndiaRouting(unittest.TestCase):
    def setUp(self):
        for target, value in [
            ('live_markets.service._fresh_options', None),
            ('live_markets.service._stale_options', None),
            ('live_markets.service.CACHE.set', None),
            ('live_markets.service._angel_configured', True),
            ('live_markets.service.quote', {}),
            ('angel_options.configured', True),
        ]:
            self.enterContext(patch(target, return_value=value))
        self.angel = self.enterContext(patch('angel_options.chain', return_value={'status':'UNAVAILABLE'}))
        self.nse = self.enterContext(patch.object(service.options_chain, 'fetch_nse_chain', return_value=None))

    def test_single_angel_attempt_before_nse(self):
        for alias, root in [('^NSEI','NIFTY'), ('BANKNIFTY','BANKNIFTY')]:
            self.angel.reset_mock()
            self.nse.reset_mock()
            self.nse.return_value = dict(available=True, provider='nse', quality='DELAYED')
            self.assertEqual(service.options(alias, 'IN')['source'], 'nse')
            self.angel.assert_called_once_with(root)
            self.nse.assert_called_once_with(root)

    def test_bse_outage_never_queries_nse(self):
        self.angel.side_effect = TimeoutError()
        for alias in ('^BSESN','SENSEX','SENSEX.BO'):
            self.assertFalse(service.options(alias, 'IN')['success'])
            self.angel.assert_called_with('SENSEX')
        self.nse.assert_not_called()

    def test_sensex_snapshot_and_mismatch(self):
        self.angel.return_value = dict(status='SNAPSHOT',symbol='SENSEX',expiry='2099-01-01',
            rows=[dict(strike=80000,call=dict(bid=50),put=dict(bid=80))], freshness='UNVERIFIED_OR_STALE')
        self.assertEqual(layer.option_chain('^BSESN')['quality'], 'DELAYED')
        self.assertEqual(service.options('SENSEX')['chain']['quality'], 'DELAYED')
        def get(expiry):
            return json.loads(option_chain.chain('IN','SENSEX',expiry).body)
        self.assertEqual(get('2099-01-01')['rows'][0]['put']['bid'],80)
        self.assertFalse(get('2099-02-01')['rows'])
        self.angel.return_value['symbol']='NIFTY'
        self.assertFalse(get('')['rows'])
        self.assertFalse(service.options('SENSEX')['success'])
        self.assertFalse(layer.option_chain('SENSEX')['available'])
        self.nse.assert_not_called()
