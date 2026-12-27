# India workspace

Use /india for stock analysis or /india?mode=trading&sym=NIFTY for an index snapshot. The public workspace uses /api/live/quote and shows the provider separately. Empty fields remain unknown. Trading Desk handoff opens research only.

## NSE MCP for personal research

[Official setup and usage](https://www.nseindia.in/nse-mcp). The HTTP connectors are https://mcp.nseindia.in/cmmkt/mcp and https://mcp.nseindia.in/bhavcopy/cm/mcp. Intraday data is delayed by 1–3 minutes and may be older when closed. No automatic collection, signal generation or order routing uses these tools.

From the repository root with Python 3.10+ and requests installed, run one read at a time.

    python -m live_markets.nse_mcp NIFTY
    python -m live_markets.nse_mcp RELIANCE
    python -m live_markets.nse_mcp RELIANCE --history

The hosted POST endpoint requires the existing verified full-account session, the configured site origin, a matching CELESYS_NSE_RESEARCH_EMAIL and CELESYS_NSE_DISPLAY_AUTHORIZED=true. Leave disabled until permitted for the intended use. Never expose account details to the remote MCP servers. The service sends only the requested symbol or index and fixed research parameters. SENSEX is BSE and is excluded.

    python -m unittest discover -s tests -p test_india_mcp.py
