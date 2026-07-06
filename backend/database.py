import os
import json
import time
from datetime import datetime
from contextlib import contextmanager
from dotenv import load_dotenv
import psycopg2
from psycopg2.pool import ThreadedConnectionPool
from psycopg2.extras import RealDictCursor

# Load environment variables
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/options_flow")

class Database:
    def __init__(self, db_url=DATABASE_URL):
        self.db_url = db_url
        self.pool = None
        self.connect_with_retry()
        self.init_db()

    def connect_with_retry(self):
        """Tries to connect to PostgreSQL database with retry loop (essential for Docker boot)."""
        retries = 12
        while retries > 0:
            try:
                self.pool = ThreadedConnectionPool(1, 20, dsn=self.db_url)
                # Test connection
                conn = self.pool.getconn()
                self.pool.putconn(conn)
                print("Successfully connected to PostgreSQL database pool.")
                break
            except Exception as e:
                retries -= 1
                print(f"Failed to connect to PostgreSQL: {e}. Retrying in 2.5 seconds... ({retries} retries left)")
                time.sleep(2.5)
        if not self.pool:
            raise Exception("Could not establish PostgreSQL connection pool.")

    @contextmanager
    def get_connection(self):
        """Context manager to lease and return connections from the pool."""
        conn = self.pool.getconn()
        conn.autocommit = False
        try:
            yield conn
        except Exception:
            conn.rollback()
            raise
        finally:
            self.pool.putconn(conn)

    def init_db(self):
        """Creates the tables if they don't exist in PostgreSQL."""
        with self.get_connection() as conn:
            with conn.cursor() as cursor:
                # 1. Options Trades Table (Tick-level data)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS options_trades (
                        trade_id BIGSERIAL PRIMARY KEY,
                        timestamp TIMESTAMPTZ NOT NULL,
                        symbol VARCHAR(10) NOT NULL,
                        strike DECIMAL(10,2) NOT NULL,
                        expiration DATE NOT NULL,
                        option_type CHAR(1) NOT NULL, -- 'C' or 'P'
                        trade_price DECIMAL(10,4) NOT NULL,
                        trade_size INTEGER NOT NULL,
                        exchange VARCHAR(10),
                        aggressive_side CHAR(1) -- 'A' (Ask), 'B' (Bid), or 'M' (Midpoint)
                    )
                """)

                # 2. Options Daily Table (Daily aggregates & metrics)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS options_daily (
                        id BIGSERIAL PRIMARY KEY,
                        date DATE NOT NULL,
                        symbol VARCHAR(10) NOT NULL,
                        strike DECIMAL(10,2) NOT NULL,
                        expiration DATE NOT NULL,
                        option_type CHAR(1) NOT NULL,
                        total_volume INTEGER,
                        open_interest INTEGER,
                        oi_change INTEGER,
                        implied_volatility DECIMAL(8,4),
                        delta DECIMAL(6,4),
                        gamma DECIMAL(8,6),
                        vega DECIMAL(8,4),
                        theta DECIMAL(8,4)
                    )
                """)

                # 3. Unusual Signals Table (Flagged anomalies)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS unusual_signals (
                        signal_id BIGSERIAL PRIMARY KEY,
                        timestamp TIMESTAMPTZ NOT NULL,
                        symbol VARCHAR(10) NOT NULL,
                        signal_type VARCHAR(50) NOT NULL, -- e.g., 'Sweep Alert', 'Block Trade'
                        confidence_score DECIMAL(5,4),
                        volume_zscore DECIMAL(8,4),
                        details JSONB, -- PostgreSQL JSONB type
                        status VARCHAR(20) -- 'Active', 'Resolved'
                    )
                """)

                # 4. Player State Table (Gamification HUD)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS player_state (
                        player_id SERIAL PRIMARY KEY,
                        username VARCHAR(50) NOT NULL UNIQUE,
                        level INTEGER DEFAULT 1,
                        xp INTEGER DEFAULT 0,
                        balance DOUBLE PRECISION DEFAULT 100000.0, -- Virtual paper trading funds
                        portfolio_value DOUBLE PRECISION DEFAULT 100000.0,
                        badges JSONB DEFAULT '[]'::jsonb, -- JSON array of earned badge IDs
                        roi DOUBLE PRECISION DEFAULT 0.0,
                        predictions_correct INTEGER DEFAULT 0,
                        predictions_total INTEGER DEFAULT 0
                    )
                """)

                # 5. Paper Trading Positions Table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS paper_positions (
                        position_id SERIAL PRIMARY KEY,
                        username VARCHAR(50) NOT NULL REFERENCES player_state(username) ON DELETE CASCADE,
                        symbol VARCHAR(10) NOT NULL,
                        option_type CHAR(1) NOT NULL,
                        strike DECIMAL(10,2) NOT NULL,
                        expiration DATE NOT NULL,
                        avg_price DECIMAL(10,4) NOT NULL,
                        contracts INTEGER NOT NULL,
                        timestamp TIMESTAMPTZ NOT NULL
                    )
                """)

                # 6. Paper Trading Transaction History
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS paper_transactions (
                        tx_id SERIAL PRIMARY KEY,
                        username VARCHAR(50) NOT NULL REFERENCES player_state(username) ON DELETE CASCADE,
                        symbol VARCHAR(10) NOT NULL,
                        option_type CHAR(1) NOT NULL,
                        strike DECIMAL(10,2) NOT NULL,
                        expiration DATE NOT NULL,
                        action VARCHAR(10) NOT NULL, -- 'BUY' or 'SELL'
                        price DECIMAL(10,4) NOT NULL,
                        contracts INTEGER NOT NULL,
                        pnl DOUBLE PRECISION DEFAULT 0.0, -- P&L realized (if SELL)
                        timestamp TIMESTAMPTZ NOT NULL
                    )
                """)

                # Indices for performance
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON options_trades(timestamp)")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_symbol ON options_trades(symbol, timestamp)")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_date_symbol ON options_daily(date, symbol)")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_signals_timestamp ON unusual_signals(timestamp)")

                # Seed default player if not exists
                cursor.execute("SELECT COUNT(*) FROM player_state WHERE username = 'detective_anon'")
                if cursor.fetchone()[0] == 0:
                    cursor.execute("""
                        INSERT INTO player_state (username, level, xp, balance, portfolio_value, badges, roi, predictions_correct, predictions_total)
                        VALUES ('detective_anon', 1, 0, 100000.0, 100000.0, '[]'::jsonb, 0.0, 0, 0)
                    """)
                
                conn.commit()

    def get_player(self, username="detective_anon"):
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT * FROM player_state WHERE username = %s", (username,))
                row = cursor.fetchone()
                if row:
                    # psycopg2 handles json conversion automatically for jsonb
                    return dict(row)
        return None

    def update_player(self, username, fields):
        """Updates specific fields in player state.
        fields is a dict: {'xp': 100, 'level': 2, ...}
        """
        set_parts = []
        params = []
        for k, v in fields.items():
            if k == 'badges' and isinstance(v, list):
                v = json.dumps(v)
            set_parts.append(f"{k} = %s")
            params.append(v)
        params.append(username)
        
        query = f"UPDATE player_state SET {', '.join(set_parts)} WHERE username = %s"
        with self.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query, tuple(params))
            conn.commit()

    def get_positions(self, username="detective_anon"):
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT * FROM paper_positions WHERE username = %s", (username,))
                rows = cursor.fetchall()
                # Need to convert DECIMAL strike/avg_price to floats for JSON serialization compatibility
                results = []
                for r in rows:
                    d = dict(r)
                    d['strike'] = float(d['strike'])
                    d['avg_price'] = float(d['avg_price'])
                    if isinstance(d['expiration'], (datetime, datetime.date)):
                        d['expiration'] = d['expiration'].strftime("%Y-%m-%d")
                    results.append(d)
                return results

    def add_position(self, username, symbol, option_type, strike, expiration, price, contracts):
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                # Check if position already exists to average down or aggregate
                cursor.execute("""
                    SELECT * FROM paper_positions 
                    WHERE username = %s AND symbol = %s AND option_type = %s AND strike = %s AND expiration = %s
                """, (username, symbol, option_type, strike, expiration))
                existing = cursor.fetchone()

                now_str = datetime.now()

                if existing:
                    total_contracts = existing['contracts'] + contracts
                    new_avg = ((float(existing['avg_price']) * existing['contracts']) + (price * contracts)) / total_contracts
                    cursor.execute("""
                        UPDATE paper_positions 
                        SET contracts = %s, avg_price = %s, timestamp = %s
                        WHERE position_id = %s
                    """, (total_contracts, new_avg, now_str, existing['position_id']))
                else:
                    cursor.execute("""
                        INSERT INTO paper_positions (username, symbol, option_type, strike, expiration, avg_price, contracts, timestamp)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """, (username, symbol, option_type, strike, expiration, price, contracts, now_str))

                # Record transaction
                cursor.execute("""
                    INSERT INTO paper_transactions (username, symbol, option_type, strike, expiration, action, price, contracts, timestamp)
                    VALUES (%s, %s, %s, %s, %s, 'BUY', %s, %s, %s)
                """, (username, symbol, option_type, strike, expiration, price, contracts, now_str))
                
            conn.commit()

    def close_position(self, username, symbol, option_type, strike, expiration, price, contracts_to_sell):
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT * FROM paper_positions 
                    WHERE username = %s AND symbol = %s AND option_type = %s AND strike = %s AND expiration = %s
                """, (username, symbol, option_type, strike, expiration))
                existing = cursor.fetchone()

                if not existing or existing['contracts'] < contracts_to_sell:
                    return False, "Not enough contracts to close."

                now_str = datetime.now()
                realized_pnl = (price - float(existing['avg_price'])) * contracts_to_sell * 100  # Options control 100 shares

                remaining_contracts = existing['contracts'] - contracts_to_sell
                if remaining_contracts == 0:
                    cursor.execute("DELETE FROM paper_positions WHERE position_id = %s", (existing['position_id'],))
                else:
                    cursor.execute("""
                        UPDATE paper_positions 
                        SET contracts = %s, timestamp = %s
                        WHERE position_id = %s
                    """, (remaining_contracts, now_str, existing['position_id']))

                # Record transaction with realized P&L
                cursor.execute("""
                    INSERT INTO paper_transactions (username, symbol, option_type, strike, expiration, action, price, contracts, pnl, timestamp)
                    VALUES (%s, %s, %s, %s, %s, 'SELL', %s, %s, %s, %s)
                """, (username, symbol, option_type, strike, expiration, price, contracts_to_sell, realized_pnl, now_str))

                # Update player balance
                cursor.execute("SELECT balance, predictions_correct, predictions_total FROM player_state WHERE username = %s", (username,))
                player = cursor.fetchone()
                
                new_balance = float(player['balance']) + (price * contracts_to_sell * 100)
                
                # Update predictions stats if sold for a profit
                predictions_correct = player['predictions_correct']
                predictions_total = player['predictions_total'] + 1
                if realized_pnl > 0:
                    predictions_correct += 1

                cursor.execute("""
                    UPDATE player_state 
                    SET balance = %s, predictions_correct = %s, predictions_total = %s
                    WHERE username = %s
                """, (new_balance, predictions_correct, predictions_total, username))

            conn.commit()
            return True, realized_pnl

    def get_transactions(self, username="detective_anon"):
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT * FROM paper_transactions 
                    WHERE username = %s 
                    ORDER BY timestamp DESC
                """, (username,))
                rows = cursor.fetchall()
                results = []
                for r in rows:
                    d = dict(r)
                    d['strike'] = float(d['strike'])
                    d['price'] = float(d['price'])
                    if isinstance(d['expiration'], (datetime, datetime.date)):
                        d['expiration'] = d['expiration'].strftime("%Y-%m-%d")
                    results.append(d)
                return results
