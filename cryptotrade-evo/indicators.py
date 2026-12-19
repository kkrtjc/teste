import pandas as pd
import numpy as np
from typing import Dict, Any, List

def calculate_ema(series: pd.Series, period: int) -> pd.Series:
    """Calcula a Média Móvel Exponencial (EMA)."""
    return series.ewm(span=period, adjust=False).mean()

def calculate_sma(series: pd.Series, period: int) -> pd.Series:
    """Calcula a Média Móvel Simples (SMA)."""
    return series.rolling(window=period).mean()

def calculate_bollinger_bands(series: pd.Series, period: int = 20, num_std: float = 2.0):
    """Calcula as Bandas de Bollinger (Superior, Média, Inferior)."""
    middle = series.rolling(window=period).mean()
    std = series.rolling(window=period).std()
    upper = middle + (std * num_std)
    lower = middle - (std * num_std)
    return upper, middle, lower

def calculate_fibonacci_levels(
    df: pd.DataFrame,
    level_1: float = 0.382,
    level_2: float = 0.500,
    level_3: float = 0.618,
    lookback: int = 80,
    manual_high: float = 0.0,
    manual_low: float = 0.0
) -> Dict[str, Any]:
    """
    Calcula os 3 níveis principais de Fibonacci a partir do topo e fundo recentes
    ou dos valores manuais configurados.
    
    Retorna:
    - high: Topo recente
    - low: Fundo recente
    - diff: Amplitude (High - Low)
    - level_1_price, level_2_price, level_3_price
    - current_zone: Entre quais níveis o preço está transitando
    """
    if manual_high > 0 and manual_low > 0 and manual_high > manual_low:
        high = float(manual_high)
        low = float(manual_low)
    else:
        recent_df = df.tail(lookback) if len(df) >= lookback else df
        high = float(recent_df['high'].max())
        low = float(recent_df['low'].min())

    diff = high - low
    if diff <= 0:
        diff = 1.0

    # Níveis clássicos de retração a partir do fundo até o topo
    # Ex: Nível 0.382 = Low + (diff * 0.382)
    fib_1 = low + (diff * level_1)
    fib_2 = low + (diff * level_2)
    fib_3 = low + (diff * level_3)

    curr_price = float(df.iloc[-1]['close'])

    # Determina onde o preço está em relação a Fibonacci
    if curr_price >= high:
        zone = "ACIMA_DO_TOPO"
    elif curr_price >= fib_3:
        zone = f"ENTRE_NIVEL_3_E_TOPO ({level_3*100:.1f}% - 100%)"
    elif curr_price >= fib_2:
        zone = f"ENTRE_NIVEL_2_E_3 ({level_2*100:.1f}% - {level_3*100:.1f}%)"
    elif curr_price >= fib_1:
        zone = f"ENTRE_NIVEL_1_E_2 ({level_1*100:.1f}% - {level_2*100:.1f}%)"
    elif curr_price >= low:
        zone = f"ENTRE_FUNDO_E_NIVEL_1 (0% - {level_1*100:.1f}%)"
    else:
        zone = "ABAIXO_DO_FUNDO"

    return {
        "high": high,
        "low": low,
        "diff": diff,
        "level_1_ratio": level_1,
        "level_2_ratio": level_2,
        "level_3_ratio": level_3,
        "level_1_price": round(fib_1, 4),
        "level_2_price": round(fib_2, 4),
        "level_3_price": round(fib_3, 4),
        "zone": zone
    }

def analyze_market_trend(df: pd.DataFrame, ma_configs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Identifica a tendência principal do mercado com base no alinhamento
    e inclinação das médias móveis ativas.
    """
    curr = df.iloc[-1]
    prev = df.iloc[-2]
    curr_price = float(curr['close'])

    active_mas = [ma for ma in ma_configs if ma.get('enabled', False)]
    if not active_mas:
        return {"trend": "NEUTRA", "score": 0, "description": "Nenhuma média móvel ativada"}

    bullish_votes = 0
    bearish_votes = 0

    ma_values = []
    for ma in active_mas:
        col_name = f"ma_{ma['id']}_{ma['type'].lower()}_{ma['period']}"
        if col_name in curr:
            val_curr = float(curr[col_name])
            val_prev = float(prev[col_name])

            # Preço acima da média = voto altista
            if curr_price > val_curr:
                bullish_votes += 1
            else:
                bearish_votes += 1

            # Inclinação da média subindo = voto extra altista
            if val_curr > val_prev:
                bullish_votes += 0.5
            elif val_curr < val_prev:
                bearish_votes += 0.5

            ma_values.append({
                "id": ma['id'],
                "label": f"{ma['type']} {ma['period']}",
                "value": round(val_curr, 4),
                "price_above": curr_price > val_curr
            })

    total_possible = len(active_mas) * 2.0
    bullish_ratio = bullish_votes / total_possible if total_possible > 0 else 0.5

    if bullish_ratio >= 0.75:
        trend = "FORTE ALTA"
    elif bullish_ratio >= 0.55:
        trend = "ALTA"
    elif bullish_ratio <= 0.25:
        trend = "FORTE BAIXA"
    elif bullish_ratio <= 0.45:
        trend = "BAIXA"
    else:
        trend = "LATERAL / CONSOLIDAÇÃO"

    return {
        "trend": trend,
        "bullish_ratio": round(bullish_ratio * 100, 1),
        "active_mas": ma_values
    }

def attach_technical_indicators(df: pd.DataFrame, settings: Dict[str, Any]) -> pd.DataFrame:
    """Calcula todas as médias móveis configuradas e Bandas de Bollinger no DataFrame."""
    df = df.copy()

    # 1. Até 5 Médias Móveis
    for ma in settings.get("moving_averages", []):
        if ma.get("enabled", False):
            col_name = f"ma_{ma['id']}_{ma['type'].lower()}_{ma['period']}"
            period = int(ma.get("period", 9))
            if ma.get("type", "EMA").upper() == "EMA":
                df[col_name] = calculate_ema(df['close'], period)
            else:
                df[col_name] = calculate_sma(df['close'], period)

    # 2. Bandas de Bollinger
    bb_cfg = settings.get("bollinger_bands", {})
    if bb_cfg.get("enabled", True):
        period = int(bb_cfg.get("period", 20))
        std_dev = float(bb_cfg.get("std_dev", 2.0))
        upper, middle, lower = calculate_bollinger_bands(df['close'], period, std_dev)
        df['bb_upper'] = upper
        df['bb_middle'] = middle
        df['bb_lower'] = lower

    return df
