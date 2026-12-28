"""On-demand, read-only NSE research. Never a trading or quote fallback."""
import json
import math
import re
from datetime import datetime, date
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
INDEX = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}
VERSION = "2025-03-26"


def rpc(path, tool, args):
    url = "https://mcp.nseindia.in/" + path + "/mcp"
    headers = {"Accept": "application/json, text/event-stream"}
    with requests.Session() as client:
        def send(method, params, seq=None):
            body = {"jsonrpc": "2.0", "method": method, "params": params}
            if seq:
                body["id"] = seq
            with client.post(url, json=body, headers=headers, stream=True,
                             timeout=(4, 12), allow_redirects=False) as r:
                if r.status_code not in ((200,) if seq else (200, 202, 204)):
                    raise ValueError("NSE unavailable")
                if not seq:
                    return
                if method == "initialize" and r.headers.get("Mcp-Session-Id"):
                    headers["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
                data = bytearray()
                for chunk in r.iter_content(8192):
                    data.extend(chunk)
                    if len(data) > 512000:
                        raise ValueError("Oversize response")
                reply = json.loads(data)
                if reply.get("id") != seq or reply.get("jsonrpc") != "2.0" or "error" in reply:
                    raise ValueError("Invalid MCP reply")
                return reply["result"]

        hello = send("initialize", {"protocolVersion": VERSION, "capabilities": {},
                     "clientInfo": {"name": "CelesysResearch", "version": "1.0"}}, 1)
        if hello["protocolVersion"] != VERSION or "tools" not in hello["capabilities"]:
            raise ValueError("Unsupported MCP server")
        headers["MCP-Protocol-Version"] = VERSION
        send("notifications/initialized", {})
        result = send("tools/call", {"name": tool, "arguments": args}, 2)
        if result.get("isError") or result["content"][0]["type"] != "text":
            raise ValueError("NSE tool failed")
        return json.loads(result["content"][0]["text"])


def positive(n):
    if type(n) not in (int, float) or not math.isfinite(n) or n <= 0:
        raise ValueError("Invalid price")
    return n


def research(symbol, series="quote"):
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9&-]{0,19}", symbol) or symbol == "SENSEX":
        raise ValueError("Expected NSE symbol")
    if series == "history" and symbol not in INDEX:
        data = rpc("bhavcopy/cm", "get_stock_history",
                   {"symbol": symbol, "months": 1, "endDate": "today"})
        rows = data["data"]
        if not rows or len(rows) != data["trading_days"] or data["symbol"] != symbol:
            raise ValueError("Incomplete history")
        dates = [date.fromisoformat(x["date"]) for x in rows]
        if dates != sorted(set(dates)) or dates[-1] > datetime.now(IST).date() or any(
                r["symbol"] != symbol or r["series"] != "EQ" for r in rows):
            raise ValueError("Unexpected series")
        return {"symbol": symbol, "series": series, "dates": dates,
                "closes": [positive(x["close"]) for x in rows]}
    if series != "quote":
        raise ValueError("Unsupported series")
    if symbol in INDEX:
        data = rpc("cmmkt", "cm_get_index_quote", {"indexName": INDEX[symbol]})
        row = data["index"]
        if row["indexName"] != INDEX[symbol]:
            raise ValueError("Wrong index")
        stamp = datetime.strptime(data["nseTimestamp"], "%d-%b-%Y %H:%M:%S")
        price, prev = row["last"], row["previousClose"]
    else:
        row = rpc("cmmkt", "cm_get_stock_quote", {"symbol": symbol})["stock"]
        if row["symbol"] != symbol or row["series"] != "EQ":
            raise ValueError("Wrong equity")
        stamp = datetime.strptime(row["latestTimestamp"], "%Y-%m-%d %H:%M:%S")
        price, prev = row["lastTradedPrice"], row["preClosePrice"]
    stamp = stamp.replace(tzinfo=IST)
    if stamp > datetime.now(IST):
        raise ValueError("Future timestamp")
    return {"symbol": symbol, "series": series, "price": positive(price),
            "previous": positive(prev), "as_of": stamp.isoformat(), "quality": "DELAYED"}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol")
    parser.add_argument("--history", action="store_true")
    opts = parser.parse_args()
    print(json.dumps(research(opts.symbol.upper(), "history" if opts.history else "quote"), default=str))
