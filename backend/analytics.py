import math

def erf_cdf(x):
    """Cumulative distribution function for standard normal distribution using math.erf."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def erf_pdf(x):
    """Probability density function for standard normal distribution."""
    return math.exp(-0.5 * x**2) / math.sqrt(2.0 * math.pi)

def black_scholes_price(S, K, T, r, sigma, option_type='C'):
    """Calculates the Black-Scholes price of an option.
    S: Stock price
    K: Strike price
    T: Time to expiration in years (e.g. 30/365)
    r: Risk-free rate (e.g. 0.05)
    sigma: Volatility (e.g. 0.20)
    option_type: 'C' or 'P'
    """
    if T <= 0:
        if option_type == 'C':
            return max(0.0, S - K)
        else:
            return max(0.0, K - S)
            
    # Bound sigma to avoid zero division
    sigma = max(0.0001, sigma)
    
    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    
    if option_type == 'C' or option_type == 'c':
        return S * erf_cdf(d1) - K * math.exp(-r * T) * erf_cdf(d2)
    else:
        return K * math.exp(-r * T) * erf_cdf(-d2) - S * erf_cdf(-d1)

def black_scholes_greeks(S, K, T, r, sigma, option_type='C'):
    """Calculates Option Greeks.
    Returns a dict: {'delta': ..., 'gamma': ..., 'vega': ..., 'theta': ...}
    """
    if T <= 0:
        # Expiration case
        if option_type == 'C':
            delta = 1.0 if S > K else 0.0
        else:
            delta = -1.0 if S < K else 0.0
        return {'delta': delta, 'gamma': 0.0, 'vega': 0.0, 'theta': 0.0}

    sigma = max(0.0001, sigma)
    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    
    pdf_d1 = erf_pdf(d1)
    
    # Gamma (same for Call and Put)
    gamma = pdf_d1 / (S * sigma * math.sqrt(T))
    
    # Vega (same for Call and Put)
    # Note: Annualized Vega is divided by 100 to show price change per 1% change in IV
    vega = (S * math.sqrt(T) * pdf_d1) / 100.0
    
    if option_type == 'C' or option_type == 'c':
        delta = erf_cdf(d1)
        # Theta Call
        # Divided by 365 to express theta per calendar day
        term1 = -(S * pdf_d1 * sigma) / (2.0 * math.sqrt(T))
        term2 = -r * K * math.exp(-r * T) * erf_cdf(d2)
        theta = (term1 + term2) / 365.0
    else:
        delta = erf_cdf(d1) - 1.0
        # Theta Put
        term1 = -(S * pdf_d1 * sigma) / (2.0 * math.sqrt(T))
        term2 = r * K * math.exp(-r * T) * erf_cdf(-d2)
        theta = (term1 + term2) / 365.0
        
    return {
        'delta': delta,
        'gamma': gamma,
        'vega': vega,
        'theta': theta
    }

def implied_volatility(market_price, S, K, T, r, option_type='C', max_iterations=100, tolerance=1e-5):
    """Calculates Implied Volatility using Newton-Raphson method."""
    if T <= 0:
        return 0.0
        
    # Check intrinsic value bounds
    intrinsic_val = max(0.0, S - K) if option_type == 'C' else max(0.0, K - S)
    if market_price <= intrinsic_val:
        return 0.01  # Minimum baseline

    # Initial guess: 30% volatility
    sigma = 0.30
    
    for i in range(max_iterations):
        price = black_scholes_price(S, K, T, r, sigma, option_type)
        diff = price - market_price
        
        if abs(diff) < tolerance:
            return sigma
            
        greeks = black_scholes_greeks(S, K, T, r, sigma, option_type)
        # Vega in Greeks is divided by 100, so multiply back to get derivative with respect to raw sigma
        vega_raw = greeks['vega'] * 100.0
        
        # If vega is too close to zero, break to prevent division by zero
        if abs(vega_raw) < 1e-6:
            break
            
        # Newton-Raphson update
        sigma = sigma - diff / vega_raw
        
        # Keep sigma within realistic bounds (1% to 500%)
        if sigma <= 0.01:
            sigma = 0.01
        elif sigma > 5.0:
            sigma = 5.0

    return sigma

def calculate_gex(open_interest, gamma, S, option_type='C', multiplier=100):
    """Calculates Gamma Exposure (GEX) for a single strike.
    GEX_total = OI * Gamma * 100 * S * multiplier
    For a Call, GEX is positive. For a Put, GEX is negative (dealers short put gamma to retail).
    """
    sign = 1.0 if option_type == 'C' else -1.0
    return open_interest * gamma * 100 * S * sign
