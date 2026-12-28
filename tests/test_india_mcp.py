import os
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from live_markets import nse_mcp as nse
from live_markets.router import router


class IndiaResearchTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.path = "/api/live/india/research?symbol=TCS"
        self.headers = {"origin":"https://celesys.ai"}

    def test_page_and_access(self):
        self.assertIn("India markets",self.client.get("/india").text)
        with patch.object(nse, "research") as call:
            self.assertEqual(self.client.get(self.path).status_code,405)
            self.assertEqual(self.client.post(self.path).status_code,403)
            self.assertEqual(self.client.post(self.path,headers=self.headers).status_code,401)
            call.assert_not_called()

    @patch("secure_access.require_user", return_value={"email":"test@example.org"})
    @patch.object(nse, "research", return_value={"symbol":"TCS"})
    def test_permission_and_isolation(self,call,user):
        with patch.dict(os.environ,CELESYS_NSE_DISPLAY_AUTHORIZED="false",CELESYS_NSE_RESEARCH_EMAIL="test@example.org"):
            self.assertEqual(self.client.post(self.path,headers=self.headers).status_code,403)
            os.environ["CELESYS_NSE_DISPLAY_AUTHORIZED"]="true"
            r=self.client.post(self.path,headers=self.headers)
            self.assertEqual(r.headers["Cache-Control"],"private, no-store")
            call.assert_called_once_with("TCS","quote")
            os.environ["CELESYS_NSE_RESEARCH_EMAIL"]="other@example.org"
            self.assertEqual(self.client.post(self.path,headers=self.headers).status_code,403)

    @patch.object(nse,"rpc")
    def test_allowlist(self,call):
        for symbol,mode in [("SENSEX","quote"),("TCS","order"),("../","history"),("NIFTY","history")]:
            with self.assertRaises(ValueError):
                nse.research(symbol,mode)
        call.assert_not_called()

    @patch.object(nse,"rpc")
    def test_exchange_clock_and_wrong_symbol(self,call):
        row={"symbol":"TCS","series":"EQ","lastTradedPrice":102,"preClosePrice":100,"latestTimestamp":"2025-01-02 15:30:00"}
        call.return_value={"updatedAt":"2025-01-05","stock":row}
        q=nse.research("TCS")
        self.assertEqual(q["as_of"],"2025-01-02T15:30:00+05:30")
        self.assertEqual(q["quality"],"DELAYED")
        with self.assertRaises(ValueError):
            nse.research("INFY")
        row["lastTradedPrice"]=float("nan")
        with self.assertRaises(ValueError):
            nse.research("TCS")

    @patch.object(nse,"rpc")
    def test_index_and_history(self,call):
        call.return_value={"index":{"indexName":"NIFTY 50","last":100,"previousClose":99},"nseTimestamp":"02-Jan-2025 15:30:00"}
        self.assertEqual(nse.research("NIFTY")["price"],100)
        with self.assertRaises(ValueError):
            nse.research("BANKNIFTY")
        row={"symbol":"TCS","series":"EQ","date":"2025-01-02","close":102}
        call.return_value={"symbol":"TCS","data":[row],"trading_days":1}
        self.assertEqual(nse.research("TCS","history")["closes"],[102])
        call.return_value={"symbol":"TCS","data":[row,row],"trading_days":2}
        with self.assertRaises(ValueError):
            nse.research("TCS","history")
