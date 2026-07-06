import React, { useState, useEffect, useRef } from 'react';
import { Bar, Line } from 'react-chartjs-2';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler
} from 'chart.js';

// Register ChartJS elements
ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler
);

// API Helpers
const getAPIHost = () => {
  const isDev = window.location.port === '5173';
  return isDev ? 'http://localhost:8000' : '';
};

const getWSHost = () => {
  const isDev = window.location.port === '5173';
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return isDev ? `${proto}//localhost:8000` : `${proto}//${window.location.host}`;
};

// Types
interface Trade {
  timestamp: string;
  symbol: string;
  strike: number;
  expiration: string;
  option_type: string;
  trade_price: number;
  trade_size: number;
  exchange: string;
  aggressive_side: string;
  z_score?: number;
}

interface AlertSignal {
  signal_id: number;
  timestamp: string;
  symbol: string;
  signal_type: string;
  confidence_score: number;
  volume_zscore: number;
  details: {
    strike: number;
    expiration: string;
    option_type: string;
    size: number;
    premium: number;
    cluster: string;
    direction_pred_up: number;
  };
}

interface Position {
  position_id: number;
  username: string;
  symbol: string;
  option_type: string;
  strike: number;
  expiration: string;
  avg_price: number;
  contracts: number;
  timestamp: string;
}

interface Transaction {
  tx_id: number;
  symbol: string;
  strike: number;
  expiration: string;
  option_type: string;
  action: string;
  price: number;
  contracts: number;
  pnl: number;
  timestamp: string;
}

interface Player {
  username: string;
  level: number;
  xp: number;
  balance: number;
  portfolio_value: number;
  badges: string[];
  roi: number;
  predictions_correct: number;
  predictions_total: number;
}

interface GexProfile {
  spot_price: number;
  gamma_flip: number;
  net_gex: number;
  gex_by_strike: Record<string, number>;
}

interface BacktestResults {
  metrics: {
    total_return_pct: number;
    sharpe_ratio: number;
    win_rate_pct: number;
    profit_factor: number;
    max_drawdown_pct: number;
    total_trades: number;
  };
  trades: Array<{
    symbol: string;
    strike: number;
    expiration: string;
    option_type: string;
    entry_date: string;
    exit_date: string;
    entry_price: number;
    exit_price: number;
    contracts: number;
    pnl: number;
    pnl_pct: number;
    reason: string;
  }>;
  equity_curve: Array<{
    date: string;
    portfolio_value: number;
  }>;
}

export default function App() {
  // App States
  const [activeTab, setActiveTab] = useState<'alerts' | 'positions' | 'gex' | 'backtest' | 'badges'>('alerts');
  const [prices, setPrices] = useState<Record<string, number>>({});
  const [trades, setTrades] = useState<Trade[]>([]);
  const [alerts, setAlerts] = useState<AlertSignal[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [player, setPlayer] = useState<Player | null>(null);
  
  // GEX State
  const [selectedGexSymbol, setSelectedGexSymbol] = useState<string>('AAPL');
  const [gexData, setGexData] = useState<GexProfile | null>(null);

  // Backtest State
  const [btSymbol, setBtSymbol] = useState<string>('ALL');
  const [btZscore, setBtZscore] = useState<number>(2.0);
  const [btPremium, setBtPremium] = useState<number>(50000);
  const [btSizing, setBtSizing] = useState<string>('fixed');
  const [btTarget, setBtTarget] = useState<number>(80);
  const [btStop, setBtStop] = useState<number>(40);
  const [btResults, setBtResults] = useState<BacktestResults | null>(null);
  const [btLoading, setBtLoading] = useState<boolean>(false);

  // UI States
  const [selectedAlertForTrade, setSelectedAlertForTrade] = useState<AlertSignal | null>(null);
  const [modalContracts, setModalContracts] = useState<number>(10);
  const [systemBanner, setSystemBanner] = useState<string | null>(null);
  const [tickerFilter, setTickerFilter] = useState<string>('ALL');

  // Ref for WebSocket
  const wsRef = useRef<WebSocket | null>(null);

  // 1. Initial Load & WebSocket Setup
  useEffect(() => {
    loadPlayerStats();
    loadPositions();
    loadHistory();
    loadGexProfile(selectedGexSymbol);
    loadRecentAlerts();

    // Setup WebSocket
    const connectWS = () => {
      const wsUrl = `${getWSHost()}/ws`;
      console.log("Connecting WebSocket to:", wsUrl);
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.type === 'prices') {
          setPrices(msg.data);
        } else if (msg.type === 'trade') {
          setTrades((prev) => [msg.data, ...prev.slice(0, 39)]);
        } else if (msg.type === 'alert') {
          setAlerts((prev) => [msg.data, ...prev]);
          triggerBanner(`ALERT DETECTED: Unusual flow in ${msg.data.symbol}!`);
          loadPlayerStats(); // Reload to update XP
        } else if (msg.type === 'system_info') {
          triggerBanner(msg.message);
        }
      };

      ws.onclose = () => {
        console.log("WebSocket connection closed. Retrying in 5 seconds...");
        setTimeout(connectWS, 5000);
      };
    };

    connectWS();

    return () => {
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  // Update GEX when symbol changes
  useEffect(() => {
    loadGexProfile(selectedGexSymbol);
  }, [selectedGexSymbol]);

  // Keep positions and stats updated
  useEffect(() => {
    const interval = setInterval(() => {
      loadPositions();
      loadPlayerStats();
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  // 2. Query/Mutate Handlers
  const loadPlayerStats = async () => {
    try {
      const res = await fetch(`${getAPIHost()}/api/player`);
      const data = await res.json();
      setPlayer(data);
    } catch (e) {
      console.error("Error loading player stats:", e);
    }
  };

  const loadPositions = async () => {
    try {
      const res = await fetch(`${getAPIHost()}/api/positions`);
      const data = await res.json();
      setPositions(data);
    } catch (e) {
      console.error("Error loading positions:", e);
    }
  };

  const loadHistory = async () => {
    try {
      const res = await fetch(`${getAPIHost()}/api/history`);
      const data = await res.json();
      setTransactions(data);
    } catch (e) {
      console.error("Error loading transaction history:", e);
    }
  };

  const loadGexProfile = async (symbol: string) => {
    try {
      const res = await fetch(`${getAPIHost()}/api/gex/${symbol}`);
      const data = await res.json();
      setGexData(data);
    } catch (e) {
      console.error("Error loading GEX profile:", e);
    }
  };

  const loadRecentAlerts = async () => {
    try {
      const res = await fetch(`${getAPIHost()}/api/signals?limit=30`);
      const data = await res.json();
      setAlerts(data);
    } catch (e) {
      console.error("Error loading alerts:", e);
    }
  };

  const triggerBanner = (msg: string) => {
    setSystemBanner(msg);
    setTimeout(() => setSystemBanner(null), 4500);
  };

  const injectPattern = async (symbol: string, eventType: string) => {
    try {
      const res = await fetch(`${getAPIHost()}/api/trigger-event`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol, event_type: eventType })
      });
      const data = await res.json();
      console.log(data.message);
    } catch (e) {
      console.error("Error injecting pattern:", e);
    }
  };

  const executeBuyTrade = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedAlertForTrade) return;

    const S = prices[selectedAlertForTrade.symbol] || selectedAlertForTrade.details.strike;
    const intrinsic = selectedAlertForTrade.details.option_type === 'C' 
      ? Math.max(0, S - selectedAlertForTrade.details.strike) 
      : Math.max(0, selectedAlertForTrade.details.strike - S);
    const askPrice = Math.max(0.10, intrinsic + 1.20);

    const payload = {
      symbol: selectedAlertForTrade.symbol,
      option_type: selectedAlertForTrade.details.option_type,
      strike: selectedAlertForTrade.details.strike,
      expiration: selectedAlertForTrade.details.expiration,
      price: askPrice,
      contracts: modalContracts,
      action: 'BUY'
    };

    try {
      const res = await fetch(`${getAPIHost()}/api/player/trade`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (res.ok) {
        triggerBanner(data.message);
        setSelectedAlertForTrade(null);
        loadPlayerStats();
        loadPositions();
        loadHistory();
      } else {
        alert(`Trade Error: ${data.detail}`);
      }
    } catch (error) {
      console.error("Buy order failed:", error);
    }
  };

  const executeSellTrade = async (pos: Position, currentPrice: number) => {
    const payload = {
      symbol: pos.symbol,
      option_type: pos.option_type,
      strike: pos.strike,
      expiration: pos.expiration,
      price: currentPrice,
      contracts: pos.contracts,
      action: 'SELL'
    };

    try {
      const res = await fetch(`${getAPIHost()}/api/player/trade`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (res.ok) {
        triggerBanner(data.message);
        loadPlayerStats();
        loadPositions();
        loadHistory();
      } else {
        alert(`Sell Error: ${data.detail}`);
      }
    } catch (error) {
      console.error("Sell order failed:", error);
    }
  };

  const runBacktest = async (e: React.FormEvent) => {
    e.preventDefault();
    setBtLoading(true);

    const payload = {
      symbol: btSymbol,
      min_zscore: btZscore,
      min_premium: btPremium,
      option_types: ["C", "P"],
      sizing_method: btSizing,
      profit_target: btTarget / 100,
      stop_loss: btStop / 100
    };

    try {
      const res = await fetch(`${getAPIHost()}/api/backtest`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      setBtResults(data);
    } catch (error) {
      console.error("Backtest execution failed:", error);
    } finally {
      setBtLoading(false);
    }
  };

  // Helper calculation for ask price in modal
  const getEstimatedAskPrice = () => {
    if (!selectedAlertForTrade) return 0.05;
    const S = prices[selectedAlertForTrade.symbol] || selectedAlertForTrade.details.strike;
    const intrinsic = selectedAlertForTrade.details.option_type === 'C' 
      ? Math.max(0, S - selectedAlertForTrade.details.strike) 
      : Math.max(0, selectedAlertForTrade.details.strike - S);
    return Math.max(0.10, intrinsic + 1.20);
  };

  // Filter Trades ticker
  const filteredTrades = trades.filter(t => tickerFilter === 'ALL' || t.symbol === tickerFilter);

  // Render Functions
  return (
    <>
      {/* Top HUD Header */}
      <header className="hud-header">
        <div className="hud-brand">
          <span className="hud-badge-icon">🕵️‍♂️</span>
          <div className="hud-title-block">
            <h1>OPTIONS FLOW DETECTIVE</h1>
            <span className="hud-subtitle">ZeTheta Algorithms Market Intelligence HUD</span>
          </div>
        </div>

        {player && (
          <div className="hud-player-stats">
            <div className="hud-stat-box">
              <span className="hud-stat-label">LEVEL</span>
              <span className="hud-stat-val" id="hud-level">{player.level}</span>
            </div>
            
            <div className="hud-xp-block">
              <div className="hud-xp-label">XP: <span id="hud-xp-val">{player.xp}/{player.level * 100}</span></div>
              <div className="hud-xp-bar-container">
                <div 
                  className="hud-xp-bar-fill" 
                  id="hud-xp-fill" 
                  style={{ width: `${(player.xp / (player.level * 100)) * 100}%` }}
                ></div>
              </div>
            </div>

            <div className="hud-stat-box">
              <span className="hud-stat-label">NET WORTH</span>
              <span className="hud-stat-val val-green" id="hud-net-worth">
                ${player.portfolio_value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </span>
            </div>

            <div className="hud-stat-box">
              <span className="hud-stat-label">CASH BALANCE</span>
              <span className="hud-stat-val" id="hud-cash">
                ${player.balance.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </span>
            </div>

            <div className="hud-stat-box">
              <span className="hud-stat-label">WIN RATE</span>
              <span className="hud-stat-val val-yellow" id="hud-winrate">
                {player.predictions_total > 0 
                  ? Math.round((player.predictions_correct / player.predictions_total) * 100)
                  : 0}%
              </span>
            </div>
          </div>
        )}
      </header>

      {/* Main Grid */}
      <main className="dashboard-grid">
        
        {/* Left Column: Flow scrolling Feed & Control Injectors */}
        <section className="left-feed-panel">
          
          {/* Admin Panel / Pattern Injector */}
          <div className="card glassmorphism admin-card">
            <div className="card-header">
              <h2>SIMULATION PATTERN INJECTOR</h2>
              <span className="header-tag alert-tag">ADMIN CONTROLS</span>
            </div>
            <div className="injector-grid">
              <button className="btn btn-primary" onClick={() => injectPattern('TSLA', 'LOTTERY_TICKET')}>
                🎟️ TSLA Lottery Call Frenzy
              </button>
              <button className="btn btn-secondary" onClick={() => injectPattern('SPY', 'SMART_HEDGE')}>
                🛡️ SPY Tail Risk Protection
              </button>
              <button className="btn btn-warning" onClick={() => injectPattern('NVDA', 'MERGER_ARBITRAGE')}>
                🤝 NVDA Merger Arbitrage Sweep
              </button>
              <button className="btn btn-success" onClick={() => injectPattern('MSFT', 'EARNINGS_WHISPER')}>
                🤫 MSFT Earnings Call Whisper
              </button>
            </div>
          </div>

          {/* Real-time Ticker Feed */}
          <div className="card glassmorphism ticker-card">
            <div className="card-header">
              <h2>LIVE OPTIONS FEED</h2>
              <div className="live-indicator">
                <span className="live-dot"></span> LIVE FEED
              </div>
            </div>
            <div className="ticker-filter">
              <span className="filter-label">Symbol:</span>
              <select value={tickerFilter} onChange={(e) => setTickerFilter(e.target.value)}>
                <option value="ALL">ALL TICKERS</option>
                <option value="AAPL">AAPL</option>
                <option value="TSLA">TSLA</option>
                <option value="NVDA">NVDA</option>
                <option value="MSFT">MSFT</option>
                <option value="SPY">SPY</option>
              </select>
            </div>
            <div className="ticker-table-container">
              <table className="ticker-table">
                <thead>
                  <tr>
                    <th>TIME</th>
                    <th>SYMBOL</th>
                    <th>STRIKE / EXP</th>
                    <th>TYPE</th>
                    <th>SIZE</th>
                    <th>PRICE</th>
                    <th>EXCH</th>
                    <th>PREMIUM</th>
                    <th>Z-SCORE</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredTrades.map((t, idx) => {
                    const premium = t.trade_price * t.trade_size * 100;
                    const premiumStr = premium >= 1000000 
                      ? `$${(premium / 1000000).toFixed(2)}M` 
                      : `$${premium.toLocaleString()}`;
                    const timeStr = new Date(t.timestamp).toLocaleTimeString();
                    const isSweep = t.exchange === 'Sweep';
                    const isBlock = t.trade_size >= 500 && !isSweep;

                    return (
                      <tr 
                        key={idx} 
                        className={`ticker-row ${isSweep ? 'sweep' : ''} ${isBlock ? 'block' : ''}`}
                      >
                        <td>{timeStr}</td>
                        <td className="font-mono">{t.symbol}</td>
                        <td>${t.strike} ({t.expiration})</td>
                        <td className={t.option_type === 'C' ? 'val-green font-mono' : 'val-red font-mono'}>
                          {t.option_type === 'C' ? 'CALL' : 'PUT'}
                        </td>
                        <td>{t.trade_size}</td>
                        <td className={t.aggressive_side === 'A' ? 'val-green' : (t.aggressive_side === 'B' ? 'val-red' : '')}>
                          {t.trade_price.toFixed(2)}
                        </td>
                        <td>{isSweep ? '⚡ SWEEP' : (isBlock ? '📦 BLOCK' : t.exchange)}</td>
                        <td className="font-mono">{premiumStr}</td>
                        <td className="val-yellow">{t.z_score ? `${t.z_score.toFixed(1)}x` : '1.0x'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {/* Right Column: Tab Panels & Config Labs */}
        <section className="right-tab-panel">
          
          {/* Tab Navigation */}
          <div className="tabs-nav">
            <button 
              className={`tab-btn ${activeTab === 'alerts' ? 'active' : ''}`} 
              onClick={() => setActiveTab('alerts')}
            >
              🚨 ACTIVE ALERTS
            </button>
            <button 
              className={`tab-btn ${activeTab === 'positions' ? 'active' : ''}`} 
              onClick={() => setActiveTab('positions')}
            >
              💼 PAPER POSITIONS
            </button>
            <button 
              className={`tab-btn ${activeTab === 'gex' ? 'active' : ''}`} 
              onClick={() => setActiveTab('gex')}
            >
              📊 DEALER POSITIONING (GEX)
            </button>
            <button 
              className={`tab-btn ${activeTab === 'backtest' ? 'active' : ''}`} 
              onClick={() => setActiveTab('backtest')}
            >
              🧪 BACKTESTING LAB
            </button>
            <button 
              className={`tab-btn ${activeTab === 'badges' ? 'active' : ''}`} 
              onClick={() => setActiveTab('badges')}
            >
              🏆 ACHIEVEMENTS
            </button>
          </div>

          {/* Alerts Tab */}
          {activeTab === 'alerts' && (
            <div className="tab-content active">
              <div className="card glassmorphism">
                <div className="card-header">
                  <h2>UNUSUAL FLOW ALERTS</h2>
                  <span className="header-indicator font-mono">Real-time Anomaly Detection</span>
                </div>
                <div className="alerts-list-container">
                  {alerts.length === 0 ? (
                    <div className="no-alerts">No anomalies detected yet. Use the Pattern Injector to generate flow.</div>
                  ) : (
                    alerts.map((a, idx) => {
                      const premium = a.details.premium;
                      const premiumStr = premium >= 1000000 
                        ? `$${(premium / 1000000).toFixed(2)}M` 
                        : `$${premium.toLocaleString()}`;
                      const dateStr = new Date(a.timestamp).toLocaleTimeString();
                      const typeClass = a.details.option_type === 'C' ? 'call' : 'put';

                      return (
                        <div key={idx} className="alert-item-card">
                          <div className={`alert-indicator-box ${typeClass}`}>
                            {a.details.option_type === 'C' ? '📈' : '📉'}
                          </div>
                          <div className="alert-detail-block">
                            <h3>{a.symbol.toUpperCase()} ${a.details.strike} {a.details.option_type === 'C' ? 'CALL' : 'PUT'} ({a.details.expiration})</h3>
                            <div className="alert-stats-inline">
                              <span>Type: {a.signal_type}</span>
                              <span>Premium: {premiumStr}</span>
                              <span>Z-Score: {a.volume_zscore ? `${a.volume_zscore.toFixed(1)}x` : 'N/A'}</span>
                              <span>ML Confidence: {a.confidence_score ? `${(a.confidence_score * 100).toFixed(0)}%` : '50%'}</span>
                            </div>
                          </div>
                          <div className="alert-action-block">
                            <span className="font-mono text-muted" style={{ fontSize: '0.7rem' }}>{dateStr}</span>
                            <button className="btn btn-primary" onClick={() => setSelectedAlertForTrade(a)}>
                              🕵️‍♂️ Follow Flow
                            </button>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Positions Tab */}
          {activeTab === 'positions' && (
            <div className="tab-content active">
              <div className="card glassmorphism">
                <div className="card-header">
                  <h2>ACTIVE OPTIONS POSITION BOOK</h2>
                </div>
                <div className="table-container">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>SYMBOL</th>
                        <th>STRIKE</th>
                        <th>EXPIRATION</th>
                        <th>TYPE</th>
                        <th>QTY</th>
                        <th>AVG ENTRY</th>
                        <th>CURR PRICE</th>
                        <th>REAL-TIME P&L</th>
                        <th>ACTION</th>
                      </tr>
                    </thead>
                    <tbody>
                      {positions.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="center-text">No active positions. Follow alerts to buy contracts.</td>
                        </tr>
                      ) : (
                        positions.map((pos) => {
                          const S = prices[pos.symbol] || pos.strike;
                          // Recalculate options value: intrinsic + time premium proxy
                          const intrinsic = pos.option_type === 'C' 
                            ? Math.max(0, S - pos.strike) 
                            : Math.max(0, pos.strike - S);
                          // approximate remaining days
                          let daysLeft = 5;
                          try {
                            const exp = new Date(pos.expiration);
                            daysLeft = Math.max(0, Math.ceil((exp.getTime() - Date.now()) / (1000 * 60 * 60 * 24)));
                          } catch (e) {}
                          const timePremium = Math.max(0.05, 0.50 * (daysLeft / 10));
                          const currentPrice = intrinsic + timePremium;

                          const entryCost = pos.avg_price * pos.contracts * 100;
                          const currentValue = currentPrice * pos.contracts * 100;
                          const pnl = currentValue - entryCost;
                          const pnlPct = (pnl / entryCost) * 100;

                          return (
                            <tr key={pos.position_id}>
                              <td className="font-mono">{pos.symbol}</td>
                              <td>${pos.strike}</td>
                              <td>{pos.expiration}</td>
                              <td className={pos.option_type === 'C' ? 'val-green font-mono' : 'val-red font-mono'}>
                                {pos.option_type === 'C' ? 'CALL' : 'PUT'}
                              </td>
                              <td>{pos.contracts}</td>
                              <td>${pos.avg_price.toFixed(2)}</td>
                              <td>${currentPrice.toFixed(2)}</td>
                              <td className={pnl >= 0 ? 'val-green font-mono' : 'val-red font-mono'}>
                                {pnl >= 0 ? '+' : ''}${pnl.toFixed(2)} ({pnl >= 0 ? '+' : ''}{pnlPct.toFixed(1)}%)
                              </td>
                              <td>
                                <button className="btn btn-secondary" onClick={() => executeSellTrade(pos, currentPrice)}>
                                  Sell / Close
                                </button>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Transactions list */}
              <div className="card glassmorphism margin-top">
                <div className="card-header">
                  <h2>TRANSACTION HISTORICAL LOG</h2>
                </div>
                <div className="table-container">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>TIMESTAMP</th>
                        <th>SYMBOL</th>
                        <th>STRIKE</th>
                        <th>EXP</th>
                        <th>TYPE</th>
                        <th>ACTION</th>
                        <th>PRICE</th>
                        <th>QTY</th>
                        <th>REALIZED P&L</th>
                      </tr>
                    </thead>
                    <tbody>
                      {transactions.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="center-text">No transactions executed yet.</td>
                        </tr>
                      ) : (
                        transactions.map((t) => (
                          <tr key={t.tx_id}>
                            <td style={{ fontSize: '0.72rem' }}>{new Date(t.timestamp).toLocaleString()}</td>
                            <td className="font-mono">{t.symbol}</td>
                            <td>${t.strike}</td>
                            <td>{t.expiration}</td>
                            <td className={t.option_type === 'C' ? 'val-green' : 'val-red'}>{t.option_type}</td>
                            <td className="font-mono">{t.action}</td>
                            <td>${t.price.toFixed(2)}</td>
                            <td>{t.contracts}</td>
                            <td>
                              {t.action === 'SELL' ? (
                                <span className={t.pnl >= 0 ? 'val-green font-mono' : 'val-red font-mono'}>
                                  {t.pnl >= 0 ? '+' : ''}${t.pnl.toFixed(2)}
                                </span>
                              ) : (
                                <span className="text-muted">-</span>
                              )}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* GEX Tab */}
          {activeTab === 'gex' && (
            <div className="tab-content active">
              <div className="card glassmorphism">
                <div className="card-header">
                  <h2>DEALER GAMMA EXPOSURE PROFILE</h2>
                  <div className="gex-ticker-selector">
                    <label htmlFor="gex-symbol-select" style={{ marginRight: '8px', fontSize: '0.85rem' }}>Select Ticker:</label>
                    <select 
                      id="gex-symbol-select" 
                      value={selectedGexSymbol} 
                      onChange={(e) => setSelectedGexSymbol(e.target.value)}
                    >
                      <option value="AAPL">AAPL</option>
                      <option value="TSLA">TSLA</option>
                      <option value="NVDA">NVDA</option>
                      <option value="MSFT">MSFT</option>
                      <option value="SPY">SPY</option>
                    </select>
                  </div>
                </div>

                {gexData && (
                  <>
                    <div className="gex-hud-grid">
                      <div className="gex-hud-stat">
                        <span className="label">CURRENT PRICE</span>
                        <span className="value font-mono">${gexData.spot_price.toFixed(2)}</span>
                      </div>
                      <div className="gex-hud-stat">
                        <span className="label">GAMMA FLIP PRICE</span>
                        <span className="value font-mono val-yellow">${gexData.gamma_flip.toFixed(2)}</span>
                      </div>
                      <div className="gex-hud-stat">
                        <span className="label">NET GAMMA (GEX)</span>
                        <span className={`value font-mono ${gexData.net_gex >= 0 ? 'val-green' : 'val-red'}`}>
                          ${(gexData.net_gex / 1000).toFixed(1)}K GEX/pt
                        </span>
                      </div>
                    </div>

                    <div className="chart-container">
                      <Bar
                        data={{
                          labels: Object.keys(gexData.gex_by_strike).map(parseFloat).sort((a,b)=>a-b),
                          datasets: [{
                            label: 'Dealer Gamma Exposure',
                            data: Object.keys(gexData.gex_by_strike)
                              .map(parseFloat)
                              .sort((a,b)=>a-b)
                              .map(strike => gexData.gex_by_strike[strike]),
                            backgroundColor: Object.keys(gexData.gex_by_strike)
                              .map(parseFloat)
                              .sort((a,b)=>a-b)
                              .map(strike => gexData.gex_by_strike[strike] >= 0 
                                ? 'rgba(0, 230, 118, 0.4)' 
                                : 'rgba(255, 23, 68, 0.4)'),
                            borderColor: Object.keys(gexData.gex_by_strike)
                              .map(parseFloat)
                              .sort((a,b)=>a-b)
                              .map(strike => gexData.gex_by_strike[strike] >= 0 
                                ? '#00e676' 
                                : '#ff1744'),
                            borderWidth: 1.5
                          }]
                        }}
                        options={{
                          responsive: true,
                          maintainAspectRatio: false,
                          plugins: {
                            legend: { display: false }
                          },
                          scales: {
                            y: {
                              grid: { color: 'rgba(255, 255, 255, 0.05)' },
                              ticks: { color: '#90a4ae' }
                            },
                            x: {
                              grid: { display: false },
                              ticks: { color: '#90a4ae' }
                            }
                          }
                        }}
                      />
                    </div>
                  </>
                )}
              </div>
            </div>
          )}

          {/* Backtest Tab */}
          {activeTab === 'backtest' && (
            <div className="tab-content active">
              <div className="card glassmorphism">
                <div className="card-header">
                  <h2>STRATEGY BACKTEST CONFIGURATOR</h2>
                </div>

                <form onSubmit={runBacktest} className="backtest-form-grid">
                  <div className="form-group">
                    <label htmlFor="bt-symbol">Symbol Filter</label>
                    <select id="bt-symbol" value={btSymbol} onChange={(e) => setBtSymbol(e.target.value)}>
                      <option value="ALL">All Tickers</option>
                      <option value="AAPL">AAPL</option>
                      <option value="TSLA">TSLA</option>
                      <option value="NVDA">NVDA</option>
                      <option value="MSFT">MSFT</option>
                      <option value="SPY">SPY</option>
                    </select>
                  </div>

                  <div className="form-group">
                    <label htmlFor="bt-zscore">Minimum Volume Z-Score</label>
                    <input 
                      type="number" 
                      id="bt-zscore" 
                      step="0.1" 
                      value={btZscore} 
                      onChange={(e) => setBtZscore(parseFloat(e.target.value))}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="bt-premium">Minimum Option Premium ($)</label>
                    <input 
                      type="number" 
                      id="bt-premium" 
                      value={btPremium} 
                      onChange={(e) => setBtPremium(parseInt(e.target.value))}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="bt-sizing">Position Sizing Method</label>
                    <select id="bt-sizing" value={btSizing} onChange={(e) => setBtSizing(e.target.value)}>
                      <option value="fixed">Fixed Size (2% of Portfolio)</option>
                      <option value="kelly">Kelly Criterion (Dynamic)</option>
                    </select>
                  </div>

                  <div className="form-group">
                    <label htmlFor="bt-target">Profit Target (%)</label>
                    <input 
                      type="number" 
                      id="bt-target" 
                      value={btTarget} 
                      onChange={(e) => setBtTarget(parseInt(e.target.value))}
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="bt-stop">Stop Loss (%)</label>
                    <input 
                      type="number" 
                      id="bt-stop" 
                      value={btStop} 
                      onChange={(e) => setBtStop(parseInt(e.target.value))}
                    />
                  </div>

                  <div className="form-group form-span-2">
                    <button type="submit" className="btn btn-primary btn-full" disabled={btLoading}>
                      {btLoading ? '⚡ Running Backtest Simulation...' : '🚀 Execute Historical Simulation'}
                    </button>
                  </div>
                </form>
              </div>

              {/* Backtest Results */}
              {btResults && (
                <>
                  <div className="card glassmorphism margin-top">
                    <div className="card-header">
                      <h2>BACKTEST METRIC RESULTS</h2>
                    </div>
                    <div className="gex-hud-grid">
                      <div className="gex-hud-stat">
                        <span className="label">TOTAL RETURN</span>
                        <span className={`value font-mono ${btResults.metrics.total_return_pct >= 0 ? 'val-green' : 'val-red'}`}>
                          {btResults.metrics.total_return_pct >= 0 ? '+' : ''}{btResults.metrics.total_return_pct.toFixed(1)}%
                        </span>
                      </div>
                      <div className="gex-hud-stat">
                        <span className="label">SHARPE RATIO</span>
                        <span className="value font-mono">{btResults.metrics.sharpe_ratio.toFixed(2)}</span>
                      </div>
                      <div className="gex-hud-stat">
                        <span className="label">WIN RATE</span>
                        <span className="value font-mono">{btResults.metrics.win_rate_pct.toFixed(0)}%</span>
                      </div>
                      <div className="gex-hud-stat">
                        <span className="label">MAX DRAWDOWN</span>
                        <span className="value font-mono val-red">{btResults.metrics.max_drawdown_pct.toFixed(1)}%</span>
                      </div>
                    </div>
                  </div>

                  <div className="card glassmorphism margin-top">
                    <div className="card-header">
                      <h2>CUMULATIVE PERFORMANCE EQUITY CURVE</h2>
                    </div>
                    <div className="chart-container">
                      <Line
                        data={{
                          labels: btResults.equity_curve.map(pt => pt.date),
                          datasets: [{
                            label: 'Account Equity ($)',
                            data: btResults.equity_curve.map(pt => pt.portfolio_value),
                            borderColor: '#00e676',
                            backgroundColor: 'rgba(0, 230, 118, 0.05)',
                            borderWidth: 2,
                            fill: true,
                            tension: 0.1,
                            pointRadius: 1
                          }]
                        }}
                        options={{
                          responsive: true,
                          maintainAspectRatio: false,
                          plugins: {
                            legend: { display: false }
                          },
                          scales: {
                            y: {
                              grid: { color: 'rgba(255, 255, 255, 0.05)' },
                              ticks: { color: '#90a4ae' }
                            },
                            x: {
                              grid: { display: false },
                              ticks: { color: '#90a4ae' }
                            }
                          }
                        }}
                      />
                    </div>
                  </div>

                  <div className="card glassmorphism margin-top">
                    <div className="card-header">
                      <h2>EXECUTED SIMULATION TRADES</h2>
                    </div>
                    <div className="table-container max-height-300">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>SYMBOL</th>
                            <th>STRIKE</th>
                            <th>EXP</th>
                            <th>TYPE</th>
                            <th>ENTRY DATE</th>
                            <th>EXIT DATE</th>
                            <th>PNL ($)</th>
                            <th>PNL (%)</th>
                            <th>REASON</th>
                          </tr>
                        </thead>
                        <tbody>
                          {btResults.trades.map((t, idx) => (
                            <tr key={idx}>
                              <td className="font-mono">{t.symbol}</td>
                              <td>${t.strike}</td>
                              <td>{t.expiration}</td>
                              <td className={t.option_type === 'C' ? 'val-green' : 'val-red'}>{t.option_type}</td>
                              <td>{t.entry_date}</td>
                              <td>{t.exit_date}</td>
                              <td className={t.pnl >= 0 ? 'val-green font-mono' : 'val-red font-mono'}>
                                {t.pnl >= 0 ? '+' : ''}${t.pnl.toFixed(2)}
                              </td>
                              <td className={t.pnl >= 0 ? 'val-green font-mono' : 'val-red font-mono'}>
                                {t.pnl >= 0 ? '+' : ''}{t.pnl_pct.toFixed(1)}%
                              </td>
                              <td>
                                <span className="header-tag alert-tag" style={{ background: 'rgba(255,255,255,0.03)', color: '#f0f4f9', borderColor: 'rgba(255,255,255,0.08)' }}>
                                  {t.reason}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </div>
          )}

          {/* Achievements Tab */}
          {activeTab === 'badges' && player && (
            <div className="tab-content active">
              <div className="card glassmorphism">
                <div className="card-header">
                  <h2>UNLOCKED INVESTIGATION BADGES</h2>
                </div>
                <div className="badges-grid">
                  <div className={`badge-card ${player.badges.includes('novice_trader') ? 'unlocked' : 'locked'}`}>
                    <span className="badge-icon">🕵️‍♀️</span>
                    <h3>Novice Detective</h3>
                    <p>Executed your first paper trade on unusual options flow.</p>
                  </div>
                  <div className={`badge-card ${player.badges.includes('whale_rider') ? 'unlocked' : 'locked'}`}>
                    <span className="badge-icon">🐋</span>
                    <h3>Whale Spotter</h3>
                    <p>Realized a profit of over $1,000 on a single transaction.</p>
                  </div>
                  <div className={`badge-card ${player.badges.includes('sharp_mind') ? 'unlocked' : 'locked'}`}>
                    <span className="badge-icon">🧠</span>
                    <h3>Sharp Mind</h3>
                    <p>Acquired 5 accurate options predictions in a row.</p>
                  </div>
                  <div className={`badge-card ${player.badges.includes('gex_master') ? 'unlocked' : 'locked'}`}>
                    <span className="badge-icon">📐</span>
                    <h3>GEX Calculator</h3>
                    <p>Unlocked the Dealer positioning charts and identified a Gamma Flip.</p>
                  </div>
                </div>
              </div>

              <div className="card glassmorphism margin-top">
                <div className="card-header">
                  <h2>DETECTIVE COMPETITOR LEADERBOARD</h2>
                </div>
                <div className="table-container">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>RANK</th>
                        <th>USERNAME</th>
                        <th>LEVEL</th>
                        <th>TOTAL XP</th>
                        <th>PAPER ROI</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="leader-first">
                        <td>🥇 1</td>
                        <td>QuantWhale_99</td>
                        <td>Level 8</td>
                        <td>780 XP</td>
                        <td className="val-green">+142.8%</td>
                      </tr>
                      <tr>
                        <td>🥈 2</td>
                        <td>GammaScalper</td>
                        <td>Level 5</td>
                        <td>450 XP</td>
                        <td className="val-green">+88.4%</td>
                      </tr>
                      <tr className="active-user-row">
                        <td>🥉 3</td>
                        <td>detective_anon (You)</td>
                        <td>Level {player.level}</td>
                        <td>{player.xp} XP</td>
                        <td className={player.roi >= 0 ? 'val-green' : 'val-red'}>
                          {player.roi >= 0 ? '+' : ''}{player.roi.toFixed(1)}%
                        </td>
                      </tr>
                      <tr>
                        <td>4</td>
                        <td>DeltaNeutral_Guy</td>
                        <td>Level 3</td>
                        <td>280 XP</td>
                        <td className="val-red">-12.3%</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </section>
      </main>

      {/* Trade Modal */}
      {selectedAlertForTrade && (
        <div className="modal active">
          <div className="modal-content glassmorphism">
            <div className="modal-header">
              <h2>INVESTIGATE & FOLLOW OPTIONS FLOW</h2>
              <span className="close-modal" onClick={() => setSelectedAlertForTrade(null)}>&times;</span>
            </div>
            <div className="modal-body">
              <div className="trade-info-grid">
                <div className="info-item">
                  <span className="label">SYMBOL</span>
                  <span className="value">{selectedAlertForTrade.symbol}</span>
                </div>
                <div className="info-item">
                  <span className="label">OPTION TYPE</span>
                  <span className="value">
                    {selectedAlertForTrade.details.option_type === 'C' ? 'CALL (Bullish)' : 'PUT (Bearish)'}
                  </span>
                </div>
                <div className="info-item">
                  <span className="label">STRIKE PRICE</span>
                  <span className="value font-mono">${selectedAlertForTrade.details.strike}</span>
                </div>
                <div className="info-item">
                  <span className="label">EXPIRATION</span>
                  <span className="value font-mono">{selectedAlertForTrade.details.expiration}</span>
                </div>
                <div className="info-item">
                  <span className="label">ASK PRICE</span>
                  <span className="value font-mono val-green">${getEstimatedAskPrice().toFixed(2)}</span>
                </div>
                <div className="info-item">
                  <span className="label">SIGNAL CONFIDENCE</span>
                  <span className="value font-mono val-yellow">
                    {(selectedAlertForTrade.confidence_score * 100).toFixed(0)}%
                  </span>
                </div>
              </div>

              <form onSubmit={executeBuyTrade} className="modal-form">
                <div className="form-group" style={{ marginBottom: '16px' }}>
                  <label htmlFor="modal-contracts" style={{ display: 'block', marginBottom: '8px', fontSize: '0.8rem' }}>
                    Number of Contracts (1 contract = 100 shares)
                  </label>
                  <input 
                    type="number" 
                    id="modal-contracts" 
                    value={modalContracts} 
                    min={1} 
                    onChange={(e) => setModalContracts(parseInt(e.target.value) || 1)}
                    style={{ width: '100%' }}
                  />
                </div>
                <div className="cost-estimate-block">
                  <span>ESTIMATED PREMIUM COST:</span>
                  <span id="modal-total-cost" className="font-mono">
                    ${(getEstimatedAskPrice() * modalContracts * 100).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </span>
                </div>
                <div className="modal-action-buttons">
                  <button type="button" className="btn btn-secondary" onClick={() => setSelectedAlertForTrade(null)}>
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary">
                    Confirm Purchase
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      )}

      {/* Alert Banner */}
      {systemBanner && (
        <div className="system-alert-banner">
          <span className="banner-icon">🔔</span>
          <span className="banner-text">{systemBanner}</span>
        </div>
      )}
    </>
  );
}
