# Options Flow Detective & Analyzer 🕵️‍♂️📈

A premium, quantitative options flow tracking terminal, real-time market simulator, and gamified paper trading dashboard. Built using **FastAPI (Python)** on the backend, **React (TypeScript + Vite)** on the frontend, and backed by a **PostgreSQL** relational database database stack.

---

## Key Features

1. **Real-Time Flow Ticker Feed**:
   - Simulated asset paths (AAPL, TSLA, NVDA, MSFT, SPY) using Geometric Brownian Motion.
   - Continuous baseline order generation and smart money event pattern injectors (Lottery Frenzy, Tail Risk Puts Hedging, Merger Sweeps, and Earnings Whispers).
   - Instant WebSocket broadcasting to connected dashboard clients.
   
2. **Quantitative Analytics Module**:
   - Native implementations of **Black-Scholes options pricing model**.
   - Live calculations of analytical Greeks: Delta ($\Delta$), Gamma ($\Gamma$), Vega ($\nu$), and Theta ($\Theta$).
   - High-performance Newton-Raphson numerical solvers for **Implied Volatility (IV)**.
   - Real-time market-wide **Gamma Exposure (GEX)** profiles and Gamma Flip level calculation.

3. **Machine Learning & Positioning Engine**:
   - **K-Means Clustering**: Unsupervised grouping of option trade sizes, premiums, and side aggressiveness into behavioral clusters.
   - **Isolation Forest**: Anomalous pattern scoring of daily aggregated option contract activity.
   - **Random Forest Classifier**: Directional short-term price predictions trained on volume ratios, sweep ratios, net delta/gamma, and z-score features.

4. **Gamified Paper Trading**:
   - Real-time portfolio valuation and mark-to-market performance.
   - XP-based levelling system, unlockable achievement badges (e.g. Whale Spotter, GEX Master), and a live competitor leaderboard.

5. **Historical Backtesting Laboratory**:
   - Event-driven options strategy backtester utilizing daily aggregates.
   - Dynamic parameters: custom volume Z-scores, entry premium thresholds, profit targets, and stop-loss boundaries.
   - Custom position-sizing configurations (Fixed Sizing vs. **Kelly Criterion** sizing).
   - Full metrics dashboards (Sharpe Ratio, Win Rate, Drawdowns) and interactive equity performance curve timelines.

---

## Mathematical Formulations

### 1. Black-Scholes Pricing Model
For non-dividend paying stocks, the Call ($C$) and Put ($P$) option values are calculated as:

\[C = S_0 N(d_1) - K e^{-r T} N(d_2)\]
\[P = K e^{-r T} N(-d_2) - S_0 N(-d_1)\]

Where:
\[d_1 = \frac{\ln(S_0 / K) + \left(r + \frac{\sigma^2}{2}\right) T}{\sigma \sqrt{T}}\]
\[d_2 = d_1 - \sigma \sqrt{T}\]

*   $S_0$: Current Spot Price of the asset
*   $K$: Strike Price of the contract
*   $T$: Time to Expiration (in years)
*   $r$: Risk-Free Interest Rate
*   $\sigma$: Asset Volatility
*   $N(x)$: Cumulative Standard Normal Distribution function

### 2. Gamma Exposure (GEX)
GEX evaluates the net options gamma exposure of market makers per point change in the spot price:

\[\text{GEX} = \text{Open Interest} \times \text{Gamma} \times 100 \times S_0 \times \text{Sign}\]

Where $\text{Sign}$ is $+1$ for Call options and $-1$ for Put options.

---

## Tech Stack

*   **Backend**: Python, FastAPI, Uvicorn, PostgreSQL (`psycopg2`), Scikit-Learn, Pandas, NumPy, Python-Dotenv
*   **Frontend**: React (TypeScript + Vite), CSS3 (Glassmorphism Dark Theme Design), Chart.js (`react-chartjs-2`), Lucide Icons
*   **Database Container Stack**: Docker, Docker Compose (PostgreSQL 15 image)

---

## Project Structure

```
options-flow-analyzer/
├── backend/
│   ├── analytics.py        # Black-Scholes pricing models & analytical Greeks
│   ├── analyzer.py         # ML anomaly classification, GEX, and RF models
│   ├── backtester.py       # Historical event-driven simulation engine
│   ├── database.py         # Thread-safe PostgreSQL connection pooling & schemas
│   ├── main.py             # FastAPI server routing, portfolios, & WebSockets
│   └── simulator.py        # GBM paths, institutional sweeps, & historical seeding
├── frontend/
│   ├── src/
│   │   ├── App.tsx         # Main TSX SPA state manager & charts
│   │   ├── index.css       # Styling rules & height bounded scroll containers
│   │   └── main.tsx        # React client entry point
│   ├── index.html          # HTML client markup template
│   └── vite.config.ts      # Vite dev settings & API proxies
├── docker-compose.yml      # Docker container recipe for PostgreSQL
├── run.py                  # Entrypoint runner script
├── requirements.txt        # Backend dependencies list
└── .env                    # System environment configuration
```

---

## Getting Started

### Prerequisites
*   [Docker](https://www.docker.com/) & Docker Compose
*   *(Optional)* [Node.js](https://nodejs.org/) & [Python 3.10+](https://www.python.org/) (only if developing locally without containers)

### Running with Docker Compose (Recommended)

1.  **Clone the Repository** and open a terminal in the root directory.

2.  **Launch the Entire Stack**:
    Build and start all services (PostgreSQL database + React-TSX compilation + Python FastAPI server) in detached mode:
    ```bash
    docker-compose up --build -d
    ```
    *Note: The FastAPI container automatically waits for the PostgreSQL container to pass health checks before booting and running auto-seeding/ML model training.*

3.  **Access the Dashboard**:
    -   **Web Dashboard**: [http://127.0.0.1:8000](http://127.0.0.1:8000)
    -   **REST API Specs**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

4.  **Shutdown**:
    To stop the containers:
    ```bash
    docker-compose down
    ```

---

### Local Development Setup (Alternative)

If you wish to run the backend and frontend separately for development:

1.  **Spin up PostgreSQL DB only**:
    ```bash
    docker-compose up db -d
    ```

2.  **Run Backend Server**:
    Create a virtual environment and run the startup script:
    ```powershell
    python -m venv env
    .\env\Scripts\activate
    pip install -r requirements.txt
    python run.py
    ```

3.  **Run Frontend Dev Server**:
    Start the Vite server with live hot-reloading (proxies requests to backend port `8000`):
    ```bash
    cd frontend
    npm install
    npm run dev
    ```
    Access the dev client at [http://localhost:5173](http://localhost:5173).
