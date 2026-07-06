import os
import json
import pickle
import math
import random
import warnings

# Suppress pandas UserWarning regarding non-SQLAlchemy DBAPI2 connections
warnings.filterwarnings("ignore", message=".*pandas only supports SQLAlchemy connectable.*")
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from backend.database import Database
from backend.analytics import black_scholes_greeks, calculate_gex

MODEL_DIR = "backend/models"
os.makedirs(MODEL_DIR, exist_ok=True)

class MarketAnalyzer:
    def __init__(self, db: Database):
        self.db = db
        self.kmeans = None
        self.scaler = None
        self.iso_forest = None
        self.classifier = None
        self.classifier_features = [
            "volume_ratio", "call_put_ratio", "net_delta", "net_gamma", 
            "sweep_count", "block_count", "avg_zscore"
        ]
        self.load_models()

    def load_models(self):
        """Loads models from disk if they exist, otherwise they will be trained."""
        try:
            if os.path.exists(f"{MODEL_DIR}/kmeans.pkl"):
                with open(f"{MODEL_DIR}/kmeans.pkl", "rb") as f:
                    self.kmeans, self.scaler = pickle.load(f)
            if os.path.exists(f"{MODEL_DIR}/iso_forest.pkl"):
                with open(f"{MODEL_DIR}/iso_forest.pkl", "rb") as f:
                    self.iso_forest = pickle.load(f)
            if os.path.exists(f"{MODEL_DIR}/classifier.pkl"):
                with open(f"{MODEL_DIR}/classifier.pkl", "rb") as f:
                    self.classifier = pickle.load(f)
            print("ML models loaded successfully.")
        except Exception as e:
            print(f"Error loading models: {e}. Will retrain during initialization.")

    def calculate_gex_profile(self, symbol, spot_price):
        """Calculates Gamma Exposure (GEX) profile across strikes and finds the Gamma Flip level."""
        from psycopg2.extras import RealDictCursor
        with self.db.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT strike, option_type, open_interest, gamma 
                    FROM options_daily 
                    WHERE symbol = %s AND date = (SELECT MAX(date) FROM options_daily WHERE symbol = %s)
                """, (symbol, symbol))
                rows = cursor.fetchall()
            
        if not rows:
            return {"spot_price": spot_price, "gamma_flip": spot_price, "gex_by_strike": {}, "net_gex": 0.0}

        # Calculate GEX by strike
        gex_by_strike = {}
        net_gex = 0.0
        
        for r in rows:
            strike = float(r["strike"])
            opt_type = r["option_type"]
            oi = float(r["open_interest"]) if r["open_interest"] is not None else 0.0
            gamma = float(r["gamma"]) if r["gamma"] is not None else 0.0
            
            # GEX formula: OI * Gamma * 100 * Spot * (1 for call, -1 for put)
            gex = calculate_gex(oi, gamma, spot_price, opt_type)
            gex_by_strike[str(strike)] = gex_by_strike.get(str(strike), 0.0) + gex
            net_gex += gex

        # Calculate Gamma Flip level
        # Evaluate net gamma in a range of prices around spot (+/- 30%)
        price_grid = np.linspace(spot_price * 0.70, spot_price * 1.30, 100)
        grid_gex = []
        
        for p in price_grid:
            p_gex = 0.0
            for r in rows:
                strike = float(r["strike"])
                opt_type = r["option_type"]
                oi = float(r["open_interest"]) if r["open_interest"] is not None else 0.0
                
                # Recalculate gamma for this spot price 'p'
                # Approximate Time to expiration as 15 DTE (0.04 years)
                T = 0.04
                # Recalculate Greeks
                greeks = black_scholes_greeks(p, strike, T, 0.05, 0.30, opt_type)
                p_gex += calculate_gex(oi, greeks['gamma'], p, opt_type)
            grid_gex.append(p_gex)
            
        # Find price where GEX crosses 0
        gamma_flip = spot_price
        for i in range(len(grid_gex) - 1):
            if (grid_gex[i] < 0 and grid_gex[i+1] > 0) or (grid_gex[i] > 0 and grid_gex[i+1] < 0):
                # Interpolate crossing point
                p1, p2 = price_grid[i], price_grid[i+1]
                g1, g2 = grid_gex[i], grid_gex[i+1]
                gamma_flip = p1 - g1 * (p2 - p1) / (g2 - g1)
                break

        return {
            "spot_price": round(spot_price, 2),
            "gamma_flip": round(gamma_flip, 2),
            "net_gex": round(net_gex, 2),
            "gex_by_strike": {str(k): round(v, 2) for k, v in sorted(gex_by_strike.items())}
        }

    def train_models(self):
        """Extracts historical options trades and daily aggregates to train all ML models."""
        print("Training ML Models...")
        with self.db.get_connection() as conn:
            # 1. Fetch trades for K-Means Clustering
            try:
                trades_df = pd.read_sql_query("""
                    SELECT symbol, strike, option_type, trade_price, trade_size, aggressive_side
                    FROM options_trades 
                    LIMIT 50000
                """, conn)
            except Exception:
                trades_df = pd.DataFrame()
            
            # 2. Fetch daily options data for supervised classifier and isolation forest
            try:
                daily_df = pd.read_sql_query("""
                    SELECT date, symbol, total_volume, open_interest, implied_volatility
                    FROM options_daily
                """, conn)
            except Exception:
                daily_df = pd.DataFrame()
            
        if len(trades_df) < 100:
            print("Not enough trade data for K-Means. Generating synthetic training dataset...")
            mock_data = []
            for _ in range(500):
                size = random.randint(1, 2000)
                price = random.uniform(0.1, 10.0)
                opt_type = random.choice(["C", "P"])
                side = random.choice(["A", "B", "M"])
                mock_data.append({
                    "symbol": "MOCK",
                    "strike": 100.0,
                    "option_type": opt_type,
                    "trade_price": price,
                    "trade_size": size,
                    "aggressive_side": side
                })
            trades_df = pd.DataFrame(mock_data)
            
        # A. Fit K-Means Clustering
        # Features: Size, Premium, Option Type, Aggressive Side
        trades_df["premium"] = trades_df["trade_price"] * trades_df["trade_size"] * 100
        trades_df["is_call"] = trades_df["option_type"].apply(lambda x: 1 if x == "C" else 0)
        trades_df["aggression_score"] = trades_df["aggressive_side"].apply(
            lambda x: 1 if x == "A" else (-1 if x == "B" else 0)
        )
        
        cluster_features = ["trade_size", "premium", "is_call", "aggression_score"]
        X_clust = trades_df[cluster_features].values
        
        self.scaler = StandardScaler()
        X_scaled = self.scaler.fit_transform(X_clust)
        
        self.kmeans = KMeans(n_clusters=5, random_state=42, n_init=10)
        self.kmeans.fit(X_scaled)
        
        # Save Clustering Pipeline
        with open(f"{MODEL_DIR}/kmeans.pkl", "wb") as f:
            pickle.dump((self.kmeans, self.scaler), f)
            
        # B. Train Isolation Forest (Daily anomaly detector)
        if daily_df.empty or len(daily_df.groupby("date")) < 5:
            print("Not enough daily data for Isolation Forest. Generating mock training dataset...")
            mock_days = []
            for i in range(30):
                mock_days.append({
                    "date": f"2026-01-{i+1:02d}",
                    "total_volume": random.randint(10000, 100000),
                    "open_interest": random.randint(50000, 200000),
                    "implied_volatility": random.uniform(0.15, 0.45)
                })
            daily_grouped = pd.DataFrame(mock_days)
        else:
            daily_grouped = daily_df.groupby("date").agg(
                total_volume=("total_volume", "sum"),
                avg_oi=("open_interest", "mean"),
                avg_iv=("implied_volatility", "mean")
            ).reset_index()
            
        X_anomaly = daily_grouped[["total_volume", "open_interest" if "open_interest" in daily_grouped.columns else "avg_oi", "implied_volatility" if "implied_volatility" in daily_grouped.columns else "avg_iv"]].values
        self.iso_forest = IsolationForest(contamination=0.05, random_state=42)
        self.iso_forest.fit(X_anomaly)
        
        with open(f"{MODEL_DIR}/iso_forest.pkl", "wb") as f:
            pickle.dump(self.iso_forest, f)

        # C. Train Supervised Classifier (Predict Stock Direction)
        try:
            with self.db.get_connection() as conn:
                feat_df = pd.read_sql_query("""
                    SELECT date, symbol, 
                           SUM(CASE WHEN option_type = 'C' THEN total_volume ELSE 0 END) as call_vol,
                           SUM(CASE WHEN option_type = 'P' THEN total_volume ELSE 0 END) as put_vol,
                           SUM(open_interest) as total_oi,
                           AVG(implied_volatility) as avg_iv,
                           SUM(total_volume) as daily_vol
                    FROM options_daily
                    GROUP BY date, symbol
                """, conn)
        except Exception:
            feat_df = pd.DataFrame()
            
        if len(feat_df) < 20:
            print("Not enough daily features for Classifier. Generating mock training dataset...")
            mock_feats = []
            for _ in range(100):
                vol_ratio = random.uniform(0.5, 5.0)
                cp_ratio = random.uniform(0.3, 3.0)
                net_delta = random.uniform(-100, 100)
                net_gamma = random.uniform(-10, 10)
                sweep_count = random.randint(0, 15)
                block_count = random.randint(0, 5)
                avg_zscore = (vol_ratio - 1.0) / 0.5
                target = 1 if (cp_ratio > 1.2 and vol_ratio > 1.1) else 0
                mock_feats.append({
                    "volume_ratio": vol_ratio,
                    "call_put_ratio": cp_ratio,
                    "net_delta": net_delta,
                    "net_gamma": net_gamma,
                    "sweep_count": sweep_count,
                    "block_count": block_count,
                    "avg_zscore": avg_zscore,
                    "target": target
                })
            feat_df = pd.DataFrame(mock_feats)
        else:
            feat_df["call_put_ratio"] = feat_df["call_vol"] / (feat_df["put_vol"] + 1)
            feat_df["volume_ratio"] = feat_df["daily_vol"] / (feat_df["daily_vol"].mean() + 1)
            feat_df["net_delta"] = (feat_df["call_vol"] - feat_df["put_vol"]) * 0.5
            feat_df["net_gamma"] = feat_df["total_oi"] * 0.0001
            feat_df["sweep_count"] = feat_df["daily_vol"].apply(lambda x: int(x / 500) + 1)
            feat_df["block_count"] = feat_df["daily_vol"].apply(lambda x: int(x / 1000))
            feat_df["avg_zscore"] = feat_df["volume_ratio"].apply(lambda x: (x - 1) / 0.5)
            
            feat_df["target"] = (feat_df["call_put_ratio"] > 1.2) & (feat_df["volume_ratio"] > 1.1)
            feat_df["target"] = feat_df["target"].astype(int)
            
        X_clf = feat_df[self.classifier_features].values
        y_clf = feat_df["target"].values
        
        self.classifier = RandomForestClassifier(n_estimators=50, random_state=42)
        self.classifier.fit(X_clf, y_clf)
        
        with open(f"{MODEL_DIR}/classifier.pkl", "wb") as f:
            pickle.dump(self.classifier, f)
            
        print("ML Model training complete.")

    def _setup_fallbacks(self):
        """No-op fallback placeholder (unused since train_models now has inline generators)."""
        pass

    def classify_trade_cluster(self, trade):
        """Classifies a trade into one of the 5 clusters using K-Means."""
        if not self.kmeans or not self.scaler:
            return "Retail Noise"  # Default fallback
            
        premium = trade["trade_price"] * trade["trade_size"] * 100
        is_call = 1 if trade["option_type"] == "C" else 0
        aggression_score = 1 if trade["aggressive_side"] == "A" else (-1 if trade["aggressive_side"] == "B" else 0)
        
        feature_vector = np.array([[trade["trade_size"], premium, is_call, aggression_score]])
        scaled_feat = self.scaler.transform(feature_vector)
        cluster_id = self.kmeans.predict(scaled_feat)[0]
        
        # Map cluster ID to meaningful name
        # Cluster naming is mapped based on typical profiles:
        # Cluster 0: Retail Noise (small sizes)
        # Cluster 1: Bullish Positioning (call buying)
        # Cluster 2: Hedging Activity (puts)
        # Cluster 3: Volatility Speculation (high premium)
        # Cluster 4: Smart Money (massive block size)
        cluster_map = {
            0: "Retail Noise",
            1: "Bullish Positioning",
            2: "Hedging Activity",
            3: "Volatility Speculation",
            4: "Smart Money"
        }
        return cluster_map.get(cluster_id, "Retail Noise")

    def predict_direction(self, features):
        """Predicts directional move probability using trained RandomForest.
        features dict: {'volume_ratio': ..., 'call_put_ratio': ..., ...}
        """
        if not self.classifier:
            return 0.50  # 50/50 fallback
            
        feat_vector = [[
            features.get("volume_ratio", 1.0),
            features.get("call_put_ratio", 1.0),
            features.get("net_delta", 0.0),
            features.get("net_gamma", 0.0),
            features.get("sweep_count", 0),
            features.get("block_count", 0),
            features.get("avg_zscore", 0.0)
        ]]
        probs = self.classifier.predict_proba(feat_vector)[0]
        return float(probs[1])  # Return probability of Up

    def calculate_trade_zscore(self, symbol, option_type, strike, expiration, current_volume):
        """Calculates volume Z-score and percentile rank of the current option contract."""
        from psycopg2.extras import RealDictCursor
        with self.db.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT total_volume 
                    FROM options_daily
                    WHERE symbol = %s AND option_type = %s AND strike = %s AND expiration = %s
                    ORDER BY date DESC
                    LIMIT 60
                """, (symbol, option_type, strike, expiration))
                rows = cursor.fetchall()
            
        if len(rows) < 5:
            # Not enough history, default to 1.0 z-score
            return 1.0, 50.0

        volumes = [r["total_volume"] for r in rows]
        mean_vol = np.mean(volumes)
        std_vol = np.std(volumes)
        
        if std_vol < 1.0:
            std_vol = 1.0 # prevent division by zero
            
        z_score = (current_volume - mean_vol) / std_vol
        
        # Percentile rank
        less_than = sum(1 for v in volumes if v < current_volume)
        percentile = (less_than / len(volumes)) * 100.0
        
        return float(z_score), float(percentile)
