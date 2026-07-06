import os
import asyncio
import json
import random
from datetime import datetime, timedelta
from typing import List, Dict
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.database import Database
from backend.simulator import FlowSimulator, TICKERS
from backend.analyzer import MarketAnalyzer
from backend.backtester import FlowBacktester

app = FastAPI(title="Options Flow Analyzer")

# CORS setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize project instances
db = Database()
simulator = FlowSimulator(db)
analyzer = MarketAnalyzer(db)
backtester = FlowBacktester(db)

# Connection Manager for WebSockets
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_text(json.dumps(message))
            except Exception:
                # Connection might be dead
                pass

manager = ConnectionManager()

# Queue for forcing specific patterns (Merger Arbitrage, etc.)
event_queue = []

# Pydantic Schemas for API Requests
class TradeRequest(BaseModel):
    username: str = "detective_anon"
    symbol: str
    option_type: str
    strike: float
    expiration: str
    price: float
    contracts: int
    action: str # 'BUY' or 'SELL'

class EventTriggerRequest(BaseModel):
    symbol: str
    event_type: str # 'LOTTERY_TICKET', 'SMART_HEDGE', 'MERGER_ARBITRAGE', 'EARNINGS_WHISPER'

class BacktestRequest(BaseModel):
    symbol: str = "ALL"
    min_zscore: float = 2.0
    min_premium: float = 50000.0
    option_types: List[str] = ["C", "P"]
    min_dte: int = 0
    max_dte: int = 60
    sizing_method: str = "fixed"
    position_size_pct: float = 0.02
    profit_target: float = 0.80
    stop_loss: float = 0.40
    max_hold_days: int = 10

# REST Endpoints

@app.get("/api/market-prices")
def get_market_prices():
    """Returns the current simulated stock prices."""
    return simulator.stock_prices

@app.get("/api/player")
def get_player(username: str = "detective_anon"):
    """Returns the user detective HUD profile details."""
    player = db.get_player(username)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
        
    # Calculate current portfolio value in real-time
    positions = db.get_positions(username)
    portfolio_value = player["balance"]
    
    for pos in positions:
        S = simulator.stock_prices.get(pos["symbol"], pos["strike"])
        # Calculate approximate current option price
        # T in years (approximated)
        try:
            exp_date = datetime.strptime(pos["expiration"], "%Y-%m-%d")
            days_left = max(0, (exp_date - datetime.now()).days)
        except ValueError:
            days_left = 10
            
        T = max(1/365.0, days_left / 365.0)
        # Using BS price with a baseline IV of 30%
        from backend.analytics import black_scholes_price
        opt_price = black_scholes_price(S, pos["strike"], T, 0.05, 0.30, pos["option_type"])
        portfolio_value += opt_price * pos["contracts"] * 100
        
    db.update_player(username, {"portfolio_value": round(portfolio_value, 2)})
    player["portfolio_value"] = round(portfolio_value, 2)
    return player

@app.get("/api/positions")
def get_positions(username: str = "detective_anon"):
    """Returns all active paper trading positions."""
    return db.get_positions(username)

@app.get("/api/history")
def get_history(username: str = "detective_anon"):
    """Returns paper trading transaction logs."""
    return db.get_transactions(username)

@app.post("/api/player/trade")
def execute_trade(req: TradeRequest):
    """Handles paper trading execution (BUY or SELL options)."""
    player = db.get_player(req.username)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
        
    cost = req.price * req.contracts * 100
    
    if req.action.upper() == "BUY":
        if player["balance"] < cost:
            raise HTTPException(status_code=400, detail="Insufficient cash balance")
            
        # Deduct balance
        db.update_player(req.username, {"balance": player["balance"] - cost})
        # Add position
        db.add_position(
            req.username, req.symbol, req.option_type, 
            req.strike, req.expiration, req.price, req.contracts
        )
        
        # Award XP for trade discovery
        new_xp = player["xp"] + 25
        level = player["level"]
        badges = player["badges"]
        
        # Check level up
        xp_needed = level * 100
        if new_xp >= xp_needed:
            new_xp -= xp_needed
            level += 1
            
        # Check badge unlock (e.g. First Trade)
        if "novice_trader" not in badges:
            badges.append("novice_trader")
            
        db.update_player(req.username, {"xp": new_xp, "level": level, "badges": badges})
        return {"status": "success", "message": f"Successfully bought {req.contracts} contracts of {req.symbol}"}
        
    elif req.action.upper() == "SELL":
        success, res = db.close_position(
            req.username, req.symbol, req.option_type,
            req.strike, req.expiration, req.price, req.contracts
        )
        if not success:
            raise HTTPException(status_code=400, detail=res)
            
        # Realized PNL is returned
        pnl = res
        new_xp = player["xp"] + (50 if pnl > 0 else 10)
        level = player["level"]
        badges = player["badges"]
        
        # Level up logic
        xp_needed = level * 100
        if new_xp >= xp_needed:
            new_xp -= xp_needed
            level += 1
            
        # Unlock badge for a profitable trade
        if pnl > 1000 and "whale_rider" not in badges:
            badges.append("whale_rider")
            
        db.update_player(req.username, {"xp": new_xp, "level": level, "badges": badges})
        return {"status": "success", "message": f"Closed position with P&L: ${pnl:.2f}"}
        
    raise HTTPException(status_code=400, detail="Invalid action")

@app.get("/api/gex/{symbol}")
def get_gex(symbol: str):
    """Returns the Gamma Exposure profile and flip level for a ticker."""
    if symbol not in simulator.stock_prices:
        raise HTTPException(status_code=404, detail="Symbol not found")
    spot = simulator.stock_prices[symbol]
    return analyzer.calculate_gex_profile(symbol, spot)

@app.post("/api/trigger-event")
def trigger_event(req: EventTriggerRequest):
    """Manually injects an unusual option flow pattern."""
    if req.symbol not in simulator.stock_prices:
        raise HTTPException(status_code=404, detail="Symbol not found")
        
    event_queue.append((req.symbol, req.event_type))
    return {"status": "success", "message": f"Queued unusual event {req.event_type} for {req.symbol}"}

@app.post("/api/backtest")
def run_backtest(req: BacktestRequest):
    """Executes strategy backtest on historical options flow."""
    try:
        results = backtester.run_backtest(
            symbol=req.symbol,
            min_zscore=req.min_zscore,
            min_premium=req.min_premium,
            option_types=req.option_types,
            min_dte=req.min_dte,
            max_dte=req.max_dte,
            sizing_method=req.sizing_method,
            position_size_pct=req.position_size_pct,
            profit_target=req.profit_target,
            stop_loss=req.stop_loss,
            max_hold_days=req.max_hold_days
        )
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/signals")
def get_signals(limit: int = 50):
    """Returns the most recent unusual options signals flagged by database."""
    from psycopg2.extras import RealDictCursor
    with db.get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT * FROM unusual_signals
                ORDER BY timestamp DESC
                LIMIT %s
            """, (limit,))
            rows = cursor.fetchall()
            results = []
            for r in rows:
                d = dict(r)
                d['confidence_score'] = float(d['confidence_score']) if d['confidence_score'] is not None else 0.0
                d['volume_zscore'] = float(d['volume_zscore']) if d['volume_zscore'] is not None else 0.0
                if isinstance(d['timestamp'], datetime):
                    d['timestamp'] = d['timestamp'].isoformat()
                results.append(d)
            return results

# WebSocket Server

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # Sockets can keep active. We only broadcast to them.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# Background Data Pipeline task
async def simulation_loop():
    """Loops infinitely in the background generating stock ticks, normal flows,
    and alert checking. Broadcasts events to the WebSocket dashboard in real-time.
    """
    print("Starting background market simulator pipeline...")
    while True:
        try:
            # 1. Step stock prices
            simulator.step_prices()
            
            # Broadcast current price feed
            await manager.broadcast({
                "type": "prices",
                "data": simulator.stock_prices
            })
            
            # 2. Check if a special event was triggered via Admin Panel
            if event_queue:
                symbol, event_type = event_queue.pop(0)
                print(f"Injecting pattern {event_type} for {symbol}...")
                
                # Broadcast simulation alert info
                await manager.broadcast({
                    "type": "system_info",
                    "message": f"SYSTEM EVENT: Smart Money injecting aggressive {event_type} flow in {symbol}..."
                })
                
                # Generate a cluster of 6-12 aggressive trades
                for _ in range(random.randint(6, 12)):
                    trade = simulator.generate_single_trade(symbol, is_unusual=True, forced_pattern=event_type)
                    trade_id = simulator.insert_trade_to_db(trade)
                    trade["trade_id"] = trade_id
                    
                    # Calculate stats and classify cluster
                    zscore, percentile = analyzer.calculate_trade_zscore(
                        symbol, trade["option_type"], trade["strike"], trade["expiration"], trade["trade_size"]
                    )
                    cluster = analyzer.classify_trade_cluster(trade)
                    trade["cluster"] = cluster
                    trade["z_score"] = round(zscore, 2)
                    
                    # Broadcast tick
                    await manager.broadcast({
                        "type": "trade",
                        "data": trade
                    })
                    
                    # Log alert in database if highly unusual
                    premium = trade["trade_price"] * trade["trade_size"] * 100
                    if premium > 50000 or zscore > 3.0:
                        # Directional Prediction
                        pred_prob = analyzer.predict_direction({
                            "volume_ratio": zscore,
                            "call_put_ratio": 2.0 if trade["option_type"] == "C" else 0.5,
                            "net_delta": 10.0 if trade["option_type"] == "C" else -10.0,
                            "net_gamma": 5.0,
                            "sweep_count": 5,
                            "block_count": 2,
                            "avg_zscore": zscore
                        })
                        
                        details = {
                            "trade_id": trade_id,
                            "strike": trade["strike"],
                            "expiration": trade["expiration"],
                            "option_type": trade["option_type"],
                            "size": trade["trade_size"],
                            "premium": premium,
                            "cluster": cluster,
                            "direction_pred_up": round(pred_prob, 2)
                        }
                        
                        now_dt = datetime.now()
                        with db.get_connection() as conn:
                            with conn.cursor() as cursor:
                                cursor.execute("""
                                    INSERT INTO unusual_signals (timestamp, symbol, signal_type, confidence_score, volume_zscore, details, status)
                                    VALUES (%s, %s, %s, %s, %s, %s, 'Active')
                                    RETURNING signal_id
                                """, (now_dt, symbol, f"Aggressive {cluster}", pred_prob, zscore, json.dumps(details)))
                                signal_id = cursor.fetchone()[0]
                            conn.commit()
                            
                        # Broadcast alert
                        await manager.broadcast({
                            "type": "alert",
                            "data": {
                                "signal_id": signal_id,
                                "timestamp": now_dt.isoformat(),
                                "symbol": symbol,
                                "signal_type": f"Aggressive {cluster}",
                                "confidence_score": round(pred_prob, 2),
                                "volume_zscore": round(zscore, 2),
                                "details": details
                            }
                        })
                    
                    # Small sleep between event ticks to simulate natural flow
                    await asyncio.sleep(0.3)
                    
            # 3. Generate standard organic trades
            else:
                # 1 to 3 trades across random tickers
                for _ in range(random.randint(1, 3)):
                    symbol = random.choice(list(TICKERS.keys()))
                    # 5% chance of organic unusual trade
                    is_unusual = random.random() < 0.05
                    
                    trade = simulator.generate_single_trade(symbol, is_unusual=is_unusual)
                    trade_id = simulator.insert_trade_to_db(trade)
                    trade["trade_id"] = trade_id
                    
                    # Compute Z-score & classify
                    zscore, percentile = analyzer.calculate_trade_zscore(
                        symbol, trade["option_type"], trade["strike"], trade["expiration"], trade["trade_size"]
                    )
                    cluster = analyzer.classify_trade_cluster(trade)
                    trade["cluster"] = cluster
                    trade["z_score"] = round(zscore, 2)
                    
                    # Broadcast trade tick
                    await manager.broadcast({
                        "type": "trade",
                        "data": trade
                    })
                    
                    # Flag alert if Z-score is very high or trade size is huge
                    premium = trade["trade_price"] * trade["trade_size"] * 100
                    if premium > 50000 or zscore > 3.0:
                        pred_prob = analyzer.predict_direction({
                            "volume_ratio": zscore,
                            "call_put_ratio": 1.5 if trade["option_type"] == "C" else 0.7,
                            "net_delta": 5.0 if trade["option_type"] == "C" else -5.0,
                            "net_gamma": 1.0,
                            "sweep_count": 1,
                            "block_count": 1,
                            "avg_zscore": zscore
                        })
                        
                        details = {
                            "trade_id": trade_id,
                            "strike": trade["strike"],
                            "expiration": trade["expiration"],
                            "option_type": trade["option_type"],
                            "size": trade["trade_size"],
                            "premium": premium,
                            "cluster": cluster,
                            "direction_pred_up": round(pred_prob, 2)
                        }
                        
                        now_dt = datetime.now()
                        with db.get_connection() as conn:
                            with conn.cursor() as cursor:
                                cursor.execute("""
                                    INSERT INTO unusual_signals (timestamp, symbol, signal_type, confidence_score, volume_zscore, details, status)
                                    VALUES (%s, %s, %s, %s, %s, %s, 'Active')
                                    RETURNING signal_id
                                """, (now_dt, symbol, f"Organic {cluster}", pred_prob, zscore, json.dumps(details)))
                                signal_id = cursor.fetchone()[0]
                            conn.commit()
                            
                        await manager.broadcast({
                            "type": "alert",
                            "data": {
                                "signal_id": signal_id,
                                "timestamp": now_dt.isoformat(),
                                "symbol": symbol,
                                "signal_type": f"Organic {cluster}",
                                "confidence_score": round(pred_prob, 2),
                                "volume_zscore": round(zscore, 2),
                                "details": details
                            }
                        })
                        
        except Exception as e:
            print(f"Error in background simulator tick: {e}")
            
        # Step every 1.5 seconds
        await asyncio.sleep(1.5)

# Serve Front-end React Built files
from fastapi.responses import HTMLResponse
dist_path = "frontend/dist"
os.makedirs(dist_path, exist_ok=True)
os.makedirs(os.path.join(dist_path, "assets"), exist_ok=True)

app.mount("/assets", StaticFiles(directory="frontend/dist/assets"), name="assets")

@app.get("/")
def get_dashboard():
    """Serves the React single page application, falling back to a building page if build is missing."""
    index_file = "frontend/dist/index.html"
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return HTMLResponse("""
        <html>
            <head>
                <title>Building Options Flow Detective...</title>
                <meta http-equiv="refresh" content="3">
                <style>
                    body { background: #0d0f14; color: #f0f4f9; font-family: 'Outfit', sans-serif; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; margin: 0; }
                    .container { text-align: center; border: 1px solid rgba(255,255,255,0.08); background: rgba(18,22,32,0.65); padding: 40px; border-radius: 16px; box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37); }
                    h1 { margin-bottom: 12px; }
                    p { color: #90a4ae; }
                </style>
            </head>
            <body>
                <div class="container">
                    <h1>Building React Application...</h1>
                    <p>Compiling TSX components. This page will refresh automatically.</p>
                </div>
            </body>
        </html>
    """)

# Startup event handler
@app.on_event("startup")
async def on_startup():
    # 1. Seed historical option chain daily stats if empty
    simulator.seed_historical_data(days=90)
    # 2. Train models on seeded historical data
    analyzer.train_models()
    # 3. Spawn real-time simulation background task
    asyncio.create_task(simulation_loop())
