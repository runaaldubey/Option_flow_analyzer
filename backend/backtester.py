import json
import math
from datetime import datetime, timedelta
from backend.database import Database
from backend.analytics import black_scholes_price

class FlowBacktester:
    def __init__(self, db: Database):
        self.db = db

    def run_backtest(self, symbol="ALL", min_zscore=2.0, min_premium=50000, 
                     option_types=["C", "P"], min_dte=0, max_dte=60, 
                     sizing_method="fixed", position_size_pct=0.02, 
                     profit_target=0.80, stop_loss=0.40, max_hold_days=10):
        """Simulates trading options flow signals from database options_trades.
        Returns performance metrics and equity curve.
        """
        # 1. Load historical trades that match premium/type criteria
        query = """
            SELECT t.trade_id, t.timestamp, t.symbol, t.strike, t.expiration, t.option_type, 
                   t.trade_price, t.trade_size, t.aggressive_side
            FROM options_trades t
            WHERE 1=1
        """
        params = []
        if symbol != "ALL":
            query += " AND t.symbol = %s"
            params.append(symbol)
            
        if len(option_types) == 1:
            query += " AND t.option_type = %s"
            params.append(option_types[0])
            
        # Order by timestamp so we simulate sequentially
        query += " ORDER BY t.timestamp ASC"
        
        from psycopg2.extras import RealDictCursor
        from datetime import date as dt_date
        with self.db.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(query, tuple(params))
                trades = []
                for r in cursor.fetchall():
                    d = dict(r)
                    d["strike"] = float(d["strike"])
                    d["trade_price"] = float(d["trade_price"])
                    if isinstance(d["timestamp"], datetime):
                        d["timestamp"] = d["timestamp"].isoformat()
                    if isinstance(d["expiration"], (datetime, dt_date)):
                        d["expiration"] = d["expiration"].strftime("%Y-%m-%d")
                    trades.append(d)
            
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT date, symbol, strike, delta
                    FROM options_daily
                    ORDER BY date ASC
                """)
                stock_prices_rows = []
                for r in cursor.fetchall():
                    stock_prices_rows.append({
                        "date": r[0].strftime("%Y-%m-%d") if isinstance(r[0], (datetime, dt_date)) else r[0],
                        "symbol": r[1],
                        "strike": float(r[2]),
                        "delta": float(r[3]) if r[3] is not None else 0.0
                    })
            
        # Build stock price mapping: {date: {symbol: price}}
        # We calculate the price as the strike where delta is closest to 0.50 (for Calls) or -0.50 (for Puts)
        stock_prices = {}
        for r in stock_prices_rows:
            date_str = r["date"]
            sym = r["symbol"]
            strike = r["strike"]
            delta = r["delta"]
            
            if date_str not in stock_prices:
                stock_prices[date_str] = {}
                
            # If we don't have price for symbol or this delta is closer to 0.5 than previous
            curr_best = stock_prices[date_str].get(sym)
            if curr_best is None:
                stock_prices[date_str][sym] = (strike, abs(abs(delta) - 0.50))
            else:
                dist = abs(abs(delta) - 0.50)
                if dist < curr_best[1]:
                    stock_prices[date_str][sym] = (strike, dist)
                    
        # Clean up mapping to keep only price
        for date_str in stock_prices:
            for sym in list(stock_prices[date_str].keys()):
                stock_prices[date_str][sym] = stock_prices[date_str][sym][0]

        # 2. Filter trades based on volume Z-score (since trades table doesn't store z-score directly, we compute it on the fly)
        signals = []
        for t in trades:
            trade_date = t["timestamp"][:10]
            premium = t["trade_price"] * t["trade_size"] * 100
            
            # Premium filter
            if premium < min_premium:
                continue
                
            # Calculate DTE
            try:
                t_dt = datetime.strptime(t["timestamp"][:10], "%Y-%m-%d")
                exp_dt = datetime.strptime(t["expiration"], "%Y-%m-%d")
                dte = (exp_dt - t_dt).days
            except ValueError:
                continue
                
            if dte < min_dte or dte > max_dte:
                continue
                
            # Compute historical Z-score
            # Query last 60 days daily totals for this specific contract
            with self.db.get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("""
                        SELECT total_volume FROM options_daily
                        WHERE symbol = %s AND option_type = %s AND strike = %s AND expiration = %s AND date < %s
                        ORDER BY date DESC LIMIT 60
                    """, (t["symbol"], t["option_type"], t["strike"], t["expiration"], trade_date))
                    hist_vols = cursor.fetchall()
                
            if len(hist_vols) >= 5:
                vols = [v[0] for v in hist_vols]
                mean_v = sum(vols) / len(vols)
                std_v = math.sqrt(sum((x - mean_v)**2 for x in vols) / len(vols))
                if std_v < 1.0:
                    std_v = 1.0
                z_score = (t["trade_size"] - mean_v) / std_v
            else:
                z_score = 1.0  # default baseline
                
            if z_score < min_zscore:
                continue
                
            t["premium"] = premium
            t["dte"] = dte
            t["z_score"] = z_score
            signals.append(t)

        # 3. Run Simulation
        initial_capital = 100000.0
        capital = initial_capital
        portfolio_value = initial_capital
        
        active_trades = []
        completed_trades = []
        equity_curve = []
        
        # Sort signals by time
        signals.sort(key=lambda x: x["timestamp"])
        
        # Track daily dates in history to plot portfolio value
        if not signals:
            return {
                "metrics": {
                    "total_return_pct": 0.0,
                    "sharpe_ratio": 0.0,
                    "win_rate_pct": 0.0,
                    "profit_factor": 0.0,
                    "max_drawdown_pct": 0.0,
                    "total_trades": 0
                },
                "trades": [],
                "equity_curve": []
            }
            
        start_date = datetime.strptime(signals[0]["timestamp"][:10], "%Y-%m-%d")
        end_date = datetime.now()
        
        current_sim_date = start_date
        
        while current_sim_date <= end_date:
            date_str = current_sim_date.strftime("%Y-%m-%d")
            
            # Skip weekends
            if current_sim_date.weekday() >= 5:
                current_sim_date += timedelta(days=1)
                continue
                
            # A. Process exits for active trades based on current stock price
            still_active = []
            for position in active_trades:
                # Check current stock price on this date
                day_prices = stock_prices.get(date_str, {})
                S_t = day_prices.get(position["symbol"])
                
                # If we don't have price, use entry price as fallback
                if S_t is None:
                    # Find closest price in mapping
                    S_t = position["entry_stock_price"]
                    
                # Calculate current option value
                days_elapsed = (current_sim_date - position["entry_date"]).days
                exp_dt = datetime.strptime(position["expiration"], "%Y-%m-%d")
                days_left = max(0, (exp_dt - current_sim_date).days)
                
                T_left = days_left / 365.0
                
                # Current option value
                if days_left == 0:
                    # At expiration
                    if position["option_type"] == "C":
                        option_val = max(0.0, S_t - position["strike"])
                    else:
                        option_val = max(0.0, position["strike"] - S_t)
                else:
                    # Approximate pricing with Black-Scholes using constant 30% IV
                    option_val = black_scholes_price(S_t, position["strike"], T_left, 0.05, 0.30, position["option_type"])
                
                pnl_pct = (option_val - position["entry_opt_price"]) / position["entry_opt_price"] if position["entry_opt_price"] > 0 else 0.0
                
                # Exit conditions
                exit_triggered = False
                exit_reason = ""
                
                if pnl_pct >= profit_target:
                    exit_triggered = True
                    exit_reason = "Profit Target"
                elif pnl_pct <= -stop_loss:
                    exit_triggered = True
                    exit_reason = "Stop Loss"
                elif days_left == 0:
                    exit_triggered = True
                    exit_reason = "Expiration"
                elif days_elapsed >= max_hold_days:
                    exit_triggered = True
                    exit_reason = "Time Stop"
                    
                if exit_triggered:
                    # Execute sell
                    exit_price = option_val
                    contracts = position["contracts"]
                    
                    # Transaction costs ($0.50/contract) and slippage (1% of price)
                    cost_exit = contracts * 0.50
                    slip_exit = contracts * exit_price * 0.01 * 100
                    
                    realized_pnl = (exit_price - position["entry_opt_price"]) * contracts * 100 - cost_exit - slip_exit
                    capital += (exit_price * contracts * 100) - cost_exit - slip_exit
                    
                    position.update({
                        "exit_date": date_str,
                        "exit_price": round(exit_price, 2),
                        "exit_reason": exit_reason,
                        "realized_pnl": round(realized_pnl, 2),
                        "pnl_pct": round(pnl_pct * 100, 2)
                    })
                    completed_trades.append(position)
                else:
                    still_active.append(position)
                    
            active_trades = still_active
            
            # B. Enter new trades if any signals match today
            today_signals = [s for s in signals if s["timestamp"][:10] == date_str]
            for sig in today_signals:
                # Get current stock price
                day_prices = stock_prices.get(date_str, {})
                S_t = day_prices.get(sig["symbol"])
                if S_t is None:
                    continue
                    
                # Position sizing
                if sizing_method == "fixed":
                    risk_capital = capital * position_size_pct
                else:
                    # Kelly sizing: f = (p * b - q) / b. Mock win rate p = 55%, loss q = 45%, reward ratio b = 1.5
                    risk_capital = capital * max(0.01, (0.55 * 1.5 - 0.45) / 1.5)
                    
                opt_price = sig["trade_price"]
                # Safeguard against zero price
                if opt_price <= 0:
                    opt_price = 0.05
                    
                contract_cost = opt_price * 100
                contracts = int(risk_capital / contract_cost)
                
                if contracts > 0:
                    cost_entry = contracts * 0.50
                    slip_entry = contracts * opt_price * 0.01 * 100
                    total_entry_cost = (contracts * contract_cost) + cost_entry + slip_entry
                    
                    if capital >= total_entry_cost:
                        capital -= total_entry_cost
                        active_trades.append({
                            "symbol": sig["symbol"],
                            "option_type": sig["option_type"],
                            "strike": sig["strike"],
                            "expiration": sig["expiration"],
                            "entry_date": current_sim_date,
                            "entry_opt_price": opt_price,
                            "entry_stock_price": S_t,
                            "contracts": contracts,
                            "premium": sig["premium"],
                            "z_score": sig["z_score"]
                        })
                        
            # C. Calculate daily portfolio value
            daily_active_value = 0.0
            for position in active_trades:
                day_prices = stock_prices.get(date_str, {})
                S_t = day_prices.get(position["symbol"], position["entry_stock_price"])
                
                exp_dt = datetime.strptime(position["expiration"], "%Y-%m-%d")
                days_left = max(0, (exp_dt - current_sim_date).days)
                
                T_left = days_left / 365.0
                if days_left == 0:
                    if position["option_type"] == "C":
                        option_val = max(0.0, S_t - position["strike"])
                    else:
                        option_val = max(0.0, position["strike"] - S_t)
                else:
                    option_val = black_scholes_price(S_t, position["strike"], T_left, 0.05, 0.30, position["option_type"])
                    
                daily_active_value += option_val * position["contracts"] * 100
                
            portfolio_value = capital + daily_active_value
            equity_curve.append({
                "date": date_str,
                "portfolio_value": round(portfolio_value, 2)
            })
            
            # Increment date
            current_sim_date += timedelta(days=1)

        # 4. Compute Summary Metrics
        total_trades = len(completed_trades)
        wins = sum(1 for t in completed_trades if t["realized_pnl"] > 0)
        win_rate = (wins / total_trades * 100.0) if total_trades > 0 else 0.0
        
        gross_profits = sum(t["realized_pnl"] for t in completed_trades if t["realized_pnl"] > 0)
        gross_losses = sum(abs(t["realized_pnl"]) for t in completed_trades if t["realized_pnl"] < 0)
        profit_factor = (gross_profits / gross_losses) if gross_losses > 0 else (1.5 if gross_profits > 0 else 1.0)
        
        # Sharpe ratio calculation
        returns = []
        for i in range(1, len(equity_curve)):
            ret = (equity_curve[i]["portfolio_value"] - equity_curve[i-1]["portfolio_value"]) / equity_curve[i-1]["portfolio_value"]
            returns.append(ret)
            
        if len(returns) > 2:
            avg_ret = sum(returns) / len(returns)
            std_ret = math.sqrt(sum((x - avg_ret)**2 for x in returns) / len(returns))
            # Annualize (252 trading days)
            sharpe = (avg_ret / std_ret * math.sqrt(252)) if std_ret > 0 else 0.0
        else:
            sharpe = 0.0
            
        # Max Drawdown
        peak = initial_capital
        max_dd = 0.0
        for pt in equity_curve:
            val = pt["portfolio_value"]
            if val > peak:
                peak = val
            dd = (peak - val) / peak
            if dd > max_dd:
                max_dd = dd
                
        # Format completed trades for frontend
        formatted_completed = []
        for t in completed_trades:
            formatted_completed.append({
                "symbol": t["symbol"],
                "option_type": t["option_type"],
                "strike": t["strike"],
                "expiration": t["expiration"],
                "entry_date": t["entry_date"].strftime("%Y-%m-%d"),
                "exit_date": t["exit_date"],
                "entry_price": t["entry_opt_price"],
                "exit_price": t["exit_price"],
                "contracts": t["contracts"],
                "pnl": t["realized_pnl"],
                "pnl_pct": t["pnl_pct"],
                "reason": t["exit_reason"]
            })

        return {
            "metrics": {
                "total_return_pct": round(((portfolio_value - initial_capital) / initial_capital) * 100, 2),
                "sharpe_ratio": round(sharpe, 2),
                "win_rate_pct": round(win_rate, 2),
                "profit_factor": round(profit_factor, 2),
                "max_drawdown_pct": round(max_dd * 100, 2),
                "total_trades": total_trades
            },
            "trades": formatted_completed,
            "equity_curve": equity_curve
        }
