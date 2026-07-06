import random
import math
import json
from datetime import datetime, timedelta
from backend.database import Database
from backend.analytics import black_scholes_price, black_scholes_greeks, implied_volatility

# Ticker Configurations
TICKERS = {
    "AAPL": {"price": 180.0, "iv": 0.22, "drift": 0.0002, "vol": 0.015, "type": "tech"},
    "TSLA": {"price": 250.0, "iv": 0.45, "drift": 0.0005, "vol": 0.025, "type": "high_beta"},
    "NVDA": {"price": 450.0, "iv": 0.40, "drift": 0.0008, "vol": 0.022, "type": "growth"},
    "MSFT": {"price": 350.0, "iv": 0.18, "drift": 0.0003, "vol": 0.012, "type": "tech_stable"},
    "SPY": {"price": 450.0, "iv": 0.14, "drift": 0.0001, "vol": 0.008, "type": "index"}
}

EXCHANGES = ["CBOE", "ISE", "NASDAQ", "AMEX", "PHLX", "ARCA", "EDGX"]

class FlowSimulator:
    def __init__(self, db: Database):
        self.db = db
        # Track current state of simulated stocks
        self.stock_prices = {symbol: config["price"] for symbol, config in TICKERS.items()}
        self.stock_ivs = {symbol: config["iv"] for symbol, config in TICKERS.items()}
        self.current_date = datetime.now()

    def step_prices(self):
        """Simulate a price tick using Geometric Brownian Motion for all stocks."""
        for symbol, config in TICKERS.items():
            S = self.stock_prices[symbol]
            mu = config["drift"]
            sigma = config["vol"]
            # Random step
            epsilon = random.normalvariate(0, 1)
            dS = S * (mu + sigma * epsilon)
            # Bound stock price
            self.stock_prices[symbol] = max(5.0, S + dS)

    def get_strikes(self, symbol):
        """Generate options strikes centered around the current stock price."""
        S = self.stock_prices[symbol]
        if S < 50:
            step = 1.0
        elif S < 200:
            step = 2.5
        else:
            step = 5.0
            
        center = round(S / step) * step
        # 8 strikes above, 8 strikes below
        strikes = [center + i * step for i in range(-8, 9)]
        return [s for s in strikes if s > 0]

    def get_expirations(self, start_date=None):
        """Generate options expirations (weekly, monthly, long-term)."""
        if start_date is None:
            start_date = self.current_date
            
        expirations = []
        # Find next Friday (Weekly)
        days_to_friday = (4 - start_date.weekday()) % 7
        if days_to_friday == 0:  # If today is Friday, include today and next Friday
            days_to_friday = 7
        next_friday = start_date + timedelta(days=days_to_friday)
        expirations.append((next_friday, "weekly"))
        
        # Second weekly
        expirations.append((next_friday + timedelta(days=7), "weekly"))
        
        # Monthly (approx 30 days)
        monthly_exp = next_friday + timedelta(days=21)
        expirations.append((monthly_exp, "monthly"))
        
        # Medium-term (approx 60 days)
        med_exp = next_friday + timedelta(days=56)
        expirations.append((med_exp, "monthly"))
        
        # LEAP (approx 180 days)
        leap_exp = next_friday + timedelta(days=182)
        expirations.append((leap_exp, "leap"))
        
        return expirations

    def generate_single_trade(self, symbol, is_unusual=False, forced_pattern=None):
        """Generates a single options trade tick.
        If is_unusual is True, we inject unusual order structures.
        """
        S = self.stock_prices[symbol]
        strikes = self.get_strikes(symbol)
        expirations = self.get_expirations()
        
        r = 0.05  # Risk-free rate
        
        # Default parameters
        strike = random.choice(strikes)
        exp_date, exp_type = random.choice(expirations)
        option_type = random.choice(["C", "P"])
        trade_size = random.randint(1, 40)  # Standard retail size
        exchange = random.choice(EXCHANGES)
        side = random.choice(["A", "B", "M"]) # Ask, Bid, Midpoint
        
        # Inject standard IV skew (Puts have higher IV, Calls lower, OTM puts higher IV)
        base_iv = self.stock_ivs[symbol]
        iv_skew = 0.0
        if option_type == "P" and strike < S:
            # Downside put protection skew
            iv_skew = ((S - strike) / S) * 0.30
        elif option_type == "C" and strike > S:
            # Upside call skew (usually decays in equity, unless call frenzy)
            iv_skew = -((strike - S) / S) * 0.10
        
        iv = max(0.05, base_iv + iv_skew + random.normalvariate(0, 0.01))
        
        # Expiration calculation in years
        T = max(1/365.0, (exp_date - self.current_date).days / 365.0)
        
        # Calculate theoretical price
        theor_price = black_scholes_price(S, strike, T, r, iv, option_type)
        
        # Spread is wider for illiquid/high IV options
        spread_pct = 0.01 + (iv * 0.05)
        spread = max(0.05, round(theor_price * spread_pct, 2))
        
        if side == "A":
            trade_price = round(theor_price + spread/2, 2)
        elif side == "B":
            trade_price = max(0.01, round(theor_price - spread/2, 2))
        else:
            trade_price = round(theor_price, 2)

        # Handle unusual patterns
        pattern_applied = None
        if is_unusual or forced_pattern:
            pattern = forced_pattern or random.choice(["LOTTERY_TICKET", "SMART_HEDGE", "MERGER_ARBITRAGE", "EARNINGS_WHISPER"])
            pattern_applied = pattern
            
            if pattern == "LOTTERY_TICKET":
                # TSLA or AAPL Call Buying, deep OTM, short duration, large trade count
                option_type = "C"
                # Select strike ~15-20% OTM
                otm_strikes = [s for s in strikes if s > S * 1.12]
                strike = otm_strikes[0] if otm_strikes else strikes[-1]
                # Expiration short-dated (Weekly)
                weeklies = [e for e in expirations if e[1] == "weekly"]
                exp_date, exp_type = weeklies[0] if weeklies else expirations[0]
                trade_size = random.randint(100, 499) # retail frenzy cluster
                side = "A" # aggressive buy
                trade_price = round(theor_price + spread/2 + 0.02, 2)
                exchange = "Sweep" # Flag as sweep
                
            elif pattern == "SMART_HEDGE":
                # SPY or Index Put Buying, large block size, medium to long duration
                option_type = "P"
                # Select strike slightly OTM (5-10% OTM)
                otm_strikes = [s for s in strikes if s < S * 0.95 and s > S * 0.88]
                strike = otm_strikes[-1] if otm_strikes else strikes[0]
                # Expiration monthly/leap
                longs = [e for e in expirations if e[1] in ["monthly", "leap"]]
                exp_date, exp_type = longs[-1] if longs else expirations[-1]
                trade_size = random.randint(1000, 2500) # Giant institutional size
                side = "A" # paid ask
                trade_price = round(theor_price + spread/2, 2)
                exchange = random.choice(EXCHANGES) # Block trade
                
            elif pattern == "MERGER_ARBITRAGE":
                # Buying calls above announced deal price
                option_type = "C"
                # 10% OTM strike
                otm_strikes = [s for s in strikes if s > S * 1.08]
                strike = otm_strikes[0] if otm_strikes else strikes[-1]
                # 30-60 DTE
                exp_date, exp_type = expirations[2] if len(expirations) > 2 else expirations[-1]
                trade_size = random.randint(1500, 5000)
                side = "A"
                trade_price = round(theor_price + spread/2 + 0.05, 2) # aggressive premium paid
                exchange = "Sweep"
                
            elif pattern == "EARNINGS_WHISPER":
                # Heavy buying 1 week prior to earnings
                option_type = random.choice(["C", "C", "P"]) # biased calls
                otm_strikes = [s for s in strikes if s > S * 1.05] if option_type == "C" else [s for s in strikes if s < S * 0.95]
                strike = otm_strikes[0] if otm_strikes else strikes[-1]
                exp_date, exp_type = expirations[0] # short dated (expires after earnings)
                trade_size = random.randint(500, 1200)
                side = "A"
                trade_price = round(theor_price + spread/2, 2)
                exchange = "Sweep"

        # Safe guard for positive pricing
        trade_price = max(0.01, trade_price)
        
        # Build trade details dict
        trade = {
            "timestamp": self.current_date.isoformat(),
            "symbol": symbol,
            "strike": float(strike),
            "expiration": exp_date.strftime("%Y-%m-%d"),
            "option_type": option_type,
            "trade_price": float(trade_price),
            "trade_size": int(trade_size),
            "exchange": exchange,
            "aggressive_side": side,
            "pattern": pattern_applied
        }
        
        return trade

    def seed_historical_data(self, days=90):
        """Generates historical options_daily aggregates and some options_trades to seed the database.
        This provides historical context for Z-score and ML model training.
        """
        print(f"Seeding {days} days of historical market data. Please wait...")
        
        # Start historical timeline
        hist_start = datetime.now() - timedelta(days=days)
        
        with self.db.get_connection() as conn:
            cursor = conn.cursor()
            
            # Check if we already have data
            cursor.execute("SELECT COUNT(*) FROM options_daily")
            if cursor.fetchone()[0] > 0:
                print("Database already has options_daily data. Skipping seeding.")
                return
                
            # For each day in history
            for d in range(days):
                day_date = hist_start + timedelta(days=d)
                # Skip weekends
                if day_date.weekday() >= 5:
                    continue
                    
                day_str = day_date.strftime("%Y-%m-%d")
                
                # Advance simulator time
                self.current_date = day_date
                
                # 1. Step stock prices
                self.step_prices()
                
                # Generate options daily metrics
                for symbol, price in self.stock_prices.items():
                    strikes = self.get_strikes(symbol)
                    expirations = self.get_expirations(day_date)
                    base_iv = self.stock_ivs[symbol]
                    
                    # Generate daily aggregate options chain
                    for strike in strikes:
                        for exp_date, exp_type in expirations:
                            T = max(1/365.0, (exp_date - day_date).days / 365.0)
                            
                            for opt_type in ["C", "P"]:
                                # Base Open Interest
                                base_oi = random.randint(100, 5000)
                                if abs(strike - price) / price > 0.20:
                                    base_oi = random.randint(10, 500) # low interest far OTM
                                    
                                # Calculate volume and OI change
                                vol = random.randint(0, int(base_oi * 0.15))
                                oi_change = random.randint(-int(base_oi * 0.05), int(base_oi * 0.05))
                                
                                # Greeks calculation
                                iv_skew = 0.0
                                if opt_type == "P" and strike < price:
                                    iv_skew = ((price - strike) / price) * 0.30
                                elif opt_type == "C" and strike > price:
                                    iv_skew = -((strike - price) / price) * 0.10
                                    
                                iv = max(0.05, base_iv + iv_skew + random.normalvariate(0, 0.01))
                                greeks = black_scholes_greeks(price, strike, T, 0.05, iv, opt_type)
                                
                                # Insert daily option stats
                                cursor.execute("""
                                    INSERT INTO options_daily (
                                        date, symbol, strike, expiration, option_type, 
                                        total_volume, open_interest, oi_change, 
                                        implied_volatility, delta, gamma, vega, theta
                                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                """, (
                                    day_str, symbol, strike, exp_date.strftime("%Y-%m-%d"), opt_type,
                                    vol, base_oi, oi_change, iv,
                                    greeks['delta'], greeks['gamma'], greeks['vega'], greeks['theta']
                                ))
                                
                # Inject a few historic trades (specifically unusual ones to trigger backtest signals)
                # Every 5 days, inject an unusual event
                if d % 6 == 0:
                    symbol = random.choice(list(TICKERS.keys()))
                    pattern = random.choice(["LOTTERY_TICKET", "SMART_HEDGE", "MERGER_ARBITRAGE", "EARNINGS_WHISPER"])
                    
                    # Generate 5-10 aggressive trades for this pattern on this day
                    for _ in range(random.randint(5, 12)):
                        trade = self.generate_single_trade(symbol, is_unusual=True, forced_pattern=pattern)
                        cursor.execute("""
                            INSERT INTO options_trades (
                                timestamp, symbol, strike, expiration, option_type, 
                                trade_price, trade_size, exchange, aggressive_side
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """, (
                            trade["timestamp"], trade["symbol"], trade["strike"], trade["expiration"],
                            trade["option_type"], trade["trade_price"], trade["trade_size"],
                            trade["exchange"], trade["aggressive_side"]
                        ))
                        
            conn.commit()
            print("Historical seeding complete!")
            
    def insert_trade_to_db(self, trade):
        """Inserts a generated trade tick into the database."""
        with self.db.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO options_trades (
                        timestamp, symbol, strike, expiration, option_type, 
                        trade_price, trade_size, exchange, aggressive_side
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING trade_id
                """, (
                    trade["timestamp"], trade["symbol"], trade["strike"], trade["expiration"],
                    trade["option_type"], trade["trade_price"], trade["trade_size"],
                    trade["exchange"], trade["aggressive_side"]
                ))
                trade_id = cursor.fetchone()[0]
            conn.commit()
            return trade_id
