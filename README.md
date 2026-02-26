# Project Poly

Real-time Polymarket trading system — EV-Kelly decision engine, paper trading, and analytics dashboard.

![Dashboard Preview](assets/dashboard-preview.png)

## What It Does

Project Poly is a two-part system for analyzing and paper-trading Polymarket's BTC Up/Down prediction markets. It collects real-time BTC prices via Chainlink Data Streams, computes 10 technical indicators, runs a 6-stage EV-Kelly decision engine, and executes paper trades with full position lifecycle management.

The system handles both 15-minute and 5-minute markets simultaneously, each with independently tuned parameters derived from backtesting. A NiceGUI dashboard provides 21 real-time panels for monitoring prices, indicators, engine state, and paper trading performance.

A companion scraper (PolyScraper) provides leaderboard analysis of top Polymarket traders — useful for understanding market behavior and validating strategies.

## Architecture

```
Chainlink Data Streams (WebSocket)
        │
        ▼
  ┌─────────────┐     ┌──────────────────┐
  │  Collectors  │────▶│  SQLite (aiosqlite)│
  │  (BTC + CLOB)│     └────────┬─────────┘
  └─────────────┘              │
                               ▼
                    ┌─────────────────────┐
                    │  10 Indicator Funcs  │  (pure, no side effects)
                    └────────┬────────────┘
                             │
                             ▼
                    ┌─────────────────────┐
                    │  EV-Kelly Engine     │
                    │  6-stage pipeline:   │
                    │  1. Probability est. │
                    │  2. Hysteresis FSM   │
                    │  3. Gap confirmation │
                    │  4. Hold logic       │
                    │  5. YES-only + gates │
                    │  6. Liquidity check  │
                    └────────┬────────────┘
                             │
                             ▼
                    ┌─────────────────────┐
                    │  Paper Trader        │
                    │  Position lifecycle  │
                    │  Market resolution   │
                    └────────┬────────────┘
                             │
                             ▼
                    ┌─────────────────────┐
                    │  NiceGUI Dashboard   │
                    │  21 real-time panels │
                    └─────────────────────┘
```

## PolyAnalysis

Real-time analytics and paper trading for BTC prediction markets.

- **Chainlink Data Streams** WebSocket for oracle-grade BTC/USD prices with sub-second latency
- **10 indicator functions** — ES probability, vol-adjusted distance, momentum, historical volatility, EMA tracking, spread analysis, probability decay, and more. All pure functions with no side effects.
- **EV-Kelly decision engine** — Black-Scholes probability estimation with momentum log-odds adjustment, model-to-market blending, hysteresis state machine (prevents signal flipping on noise), gap confirmation window, first-entry hold-to-resolution, YES-only gate, and liquidity verification
- **Paper trader** — full position lifecycle with entry/exit execution, fee modeling (Polymarket's dynamic taker fee), market resolution via CLOB ground truth with Chainlink fallback, per-market entry caps to prevent churning
- **Per-duration config** — 15-minute and 5-minute markets have structurally different strategies (different vol scaling, confirmation windows, gap thresholds) derived from backtesting
- **NiceGUI dashboard** — 21 real-time panels updated every second via event-driven engine loop, async state management, pipeline health monitoring with degraded/error detection

## PolyScraper

Polymarket leaderboard scraping and trader analysis.

- Fetch top traders by PNL or volume across categories (Crypto, Sports, Politics)
- View open and closed positions for any trader
- AG Grid tables with sorting, filtering, and pagination
- CSV export for leaderboard and position data
- NiceGUI web UI with unified dark theme

## Tech Stack

- **Python 3.10** — async throughout (asyncio, aiosqlite, websockets)
- **NiceGUI** — dashboard UI with Tailwind CSS, dark theme
- **aiosqlite** — async SQLite for time-series storage
- **websockets** — Chainlink Data Streams connection
- **eth-abi** — decoding Chainlink V3 report payloads
- **pytest** — 445 tests

## Project Structure

```
Project_Poly/
├── PolyAnalysis/
│   ├── config.py                    # All configuration (dataclass)
│   ├── main.py                      # Entry point
│   ├── scheduler.py                 # Market discovery + collection scheduling
│   ├── collectors/
│   │   ├── chainlink_ds.py          # Chainlink Data Streams WebSocket client
│   │   ├── polymarket.py            # CLOB + Gamma API client
│   │   └── price_collector.py       # Unified price collection
│   ├── indicators/
│   │   ├── calculator.py            # 10 pure indicator functions
│   │   ├── ev_kelly.py              # EV-Kelly decision engine
│   │   └── readiness.py             # Hysteresis state machine
│   ├── paper_trader/
│   │   ├── decision_pipeline.py     # 6-stage pipeline orchestrator
│   │   ├── engine.py                # Paper trading engine + resolution
│   │   ├── models.py                # Trade/position data models
│   │   ├── position_manager.py      # Position lifecycle management
│   │   ├── liquidity_checker.py     # CLOB orderbook depth check
│   │   ├── market_resolver.py       # CLOB + Chainlink resolution
│   │   └── storage.py               # Paper trade persistence
│   ├── dashboard/
│   │   ├── app.py                   # Dashboard layout + lifecycle
│   │   ├── state.py                 # Shared state + DB polling
│   │   ├── pipeline.py              # Pipeline manager + lockfile
│   │   ├── alerts.py                # Alert system
│   │   ├── components/              # Reusable chart components
│   │   └── panels/                  # 21 dashboard panels
│   └── storage/
│       └── database.py              # Schema management + queries
├── PolyScraper/
│   ├── main.py                      # Entry point
│   ├── config.py                    # Scraper configuration
│   ├── api/                         # Polymarket API client
│   ├── ui/                          # NiceGUI pages + theme
│   └── utils/                       # CSV export utilities
├── tests/                           # 445 tests (mirrors source structure)
├── conftest.py                      # Shared test fixtures
├── pytest.ini                       # Test configuration
├── requirements.txt                 # Python dependencies
└── .env.example                     # Credential template
```

## Setup

```bash
# Clone and set up virtual environment
git clone <repo-url> && cd Project_Poly
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Configure Chainlink Data Streams credentials
cp .env.example .env
# Edit .env with your API key and secret from https://data.chain.link

# Run PolyAnalysis dashboard
python -m PolyAnalysis.dashboard          # http://localhost:8080

# Run PolyScraper
cd PolyScraper && python main.py          # http://localhost:8080

# Run tests
PYTHONPATH=. pytest tests/ -v
```

## Tests

445 tests covering indicators, decision engine, paper trader, position management, and API models.

```bash
PYTHONPATH=. pytest tests/ -v
```

## License

This project is shared for portfolio and educational purposes only. All rights reserved — viewing permitted, reuse or redistribution is not authorized without explicit permission.
