import threading
import unittest
from unittest.mock import patch
import requests
import angel_session as auth
from live_markets import service, symbols


class TransportTests(unittest.TestCase):
    def test_exception_categories_never_include_request_data(self):
        for kind,label in [(requests.exceptions.ProxyError,'proxy connection'),
                           (requests.exceptions.SSLError,'TLS verification'),
                           (requests.exceptions.ConnectTimeout,'connect timeout'),
                           (requests.exceptions.ReadTimeout,'read timeout')]:
            with patch.object(auth,'_http') as client:
                client.return_value.request.side_effect=kind("sensitive.proxy.invalid")
                with self.assertRaises(ValueError) as seen:
                    auth.request_bytes(auth.LOGIN_URL)
                self.assertIn(label,str(seen.exception))
                self.assertNotIn("sensitive",str(seen.exception))

    def test_no_second_login_while_refresh_is_running(self):
        with auth._login_lock, patch.object(auth,'login_configured',return_value=True), patch.object(auth,'_login') as login:
            with self.assertRaisesRegex(ValueError,'in progress'):
                auth.jwt_token(force=True)
            login.assert_not_called()

    def test_slow_broker_does_not_hold_fallback_or_queue_more_requests(self):
        release=threading.Event()
        resolved=symbols.resolve('RELIANCE','IN')
        tv={'NSE:RELIANCE':dict(tv_symbol='NSE:RELIANCE',provider='tradingview',price=123)}
        def blocked(names):
            release.wait(3)
            return {}
        with patch.object(service,'_angel_nse_quotes',side_effect=blocked) as broker, patch.object(service,'_BROKER_GRACE',0.05), patch.object(service.providers,'fetch_tradingview',return_value=tv):
            try:
                for _ in range(2):
                    self.assertEqual(service._fetch_quote(resolved)['provider'],'tradingview')
                broker.assert_called_once()
            finally:
                release.set()
                service._broker_pool.submit(lambda: None).result(5)

    def test_no_timestamp_borrowed_from_a_different_feed(self):
        row=service._apply_angel(dict(as_of='2026-12-24',as_of_epoch=123),dict(price=500),'NSE:TCS')
        self.assertIsNone(row['as_of'])
        self.assertIsNone(row['as_of_epoch'])
