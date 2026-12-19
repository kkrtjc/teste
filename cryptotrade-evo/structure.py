"""
Leitura de ESTRUTURA DE MERCADO (price action) - ETAPA 1:
- Detecta topos e fundos (swings) confirmados temporalmente (sem look-ahead bias)
- Filtro de relevância estrutural baseado em ATR dinâmico/configurável (calculado sem dados futuros)
- Classifica HH / HL / LH / LL
- Identifica CHoCH (mudança de estrutura) e BOS (rompimento de estrutura)
- Rastreamento dos pivôs estruturais recentes para suporte às modalidades de Reversão e Continuação
"""
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional


def compute_true_range(df: pd.DataFrame) -> pd.Series:
    """
    Calcula o True Range (TR) de cada candle usando estritamente
    as informações até aquele instante:
    TR = max(High - Low, |High - Close_anterior|, |Low - Close_anterior|)
    """
    hi = df["high"].astype(float)
    lo = df["low"].astype(float)
    prev_close = df["close"].astype(float).shift(1)
    
    tr1 = hi - lo
    tr2 = (hi - prev_close).abs()
    tr3 = (lo - prev_close).abs()
    
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    tr.iloc[0] = hi.iloc[0] - lo.iloc[0]
    return tr


def compute_historical_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Calcula o ATR clássico (Wilder / EMA móvel) para cada linha do DataFrame.
    Garante causalidade estrita: o valor no índice i depende única e exclusivamente
    dos candles de 0 até i (sem look-ahead bias).
    """
    tr = compute_true_range(df)
    # Suavização de Wilder: alpha = 1 / period
    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean()
    return atr


def _alternate(swings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Garante a alternância estrita entre Topos (H) e Fundos (L).
    Em caso de dois topos consecutivos, mantém o mais alto.
    Em caso de dois fundos consecutivos, mantém o mais baixo.
    """
    out: List[Dict[str, Any]] = []
    for s in swings:
        if out and out[-1]["type"] == s["type"]:
            last = out[-1]
            if (s["type"] == "H" and s["price"] > last["price"]) or (s["type"] == "L" and s["price"] < last["price"]):
                out[-1] = s
        else:
            out.append(s)
    return out


def filter_swings_by_atr(
    swings: List[Dict[str, Any]],
    atr_series: pd.Series,
    atr_multiplier: float = 1.5,
    min_bars_distance: int = 2
) -> List[Dict[str, Any]]:
    """
    Aplica filtro de relevância estrutural:
    1. Distância mínima em barras entre pivôs.
    2. Amplitude do movimento: a oscilação entre o pivô atual e o pivô de referência
       deve ser >= atr_multiplier * ATR no momento da formação/confirmação do pivô.
    
    IMPORTANTE:
    - Se atr_multiplier <= 0, o filtro de volatilidade é desativado (mantém todos os alternados).
    - O ATR utilizado é indexado no momento da confirmação (conf_idx) ou formação (idx),
      garantindo que nenhuma informação futura seja utilizada.
    """
    if not swings or atr_multiplier <= 0:
        return swings

    filtered: List[Dict[str, Any]] = []
    
    for s in swings:
        if not filtered:
            filtered.append(s)
            continue
        
        last = filtered[-1]
        bars_diff = s["idx"] - last["idx"]
        price_diff = abs(s["price"] - last["price"])
        
        # O ATR de referência é medido estritamente no candle do pivô em análise
        piv_idx = min(s["idx"], len(atr_series) - 1)
        ref_atr = float(atr_series.iloc[piv_idx]) if piv_idx < len(atr_series) else 0.0
        
        min_required_move = ref_atr * atr_multiplier
        
        # Se for do mesmo tipo (H após H ou L após L)
        if s["type"] == last["type"]:
            if s["type"] == "H" and s["price"] > last["price"]:
                filtered[-1] = s
            elif s["type"] == "L" and s["price"] < last["price"]:
                filtered[-1] = s
        else:
            # Alternância de tipo (H após L ou L após H)
            if price_diff >= min_required_move and bars_diff >= min_bars_distance:
                filtered.append(s)
            else:
                # Oscilação insuficiente para representar pivô de estrutura relevante
                pass

    return filtered


def find_swings(
    df: pd.DataFrame,
    left: int = 3,
    right: int = 3,
    atr_multiplier: float = 0.0,
    atr_period: int = 14,
    min_bars_distance: int = 2,
    as_of_idx: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    Detecta topos e fundos respeitando estritamente a confirmação temporal.
    
    Parâmetros:
    - df: DataFrame com ['high', 'low', 'close', 'timestamp']
    - left: Janela à esquerda (barras necessárias antes do pivô)
    - right: Janela à direita (barras necessárias após o pivô para confirmá-lo)
    - atr_multiplier: Multiplicador do filtro de relevância por ATR (0.0 = desligado para compatibilidade)
    - atr_period: Período do cálculo do ATR histórico
    - min_bars_distance: Distância mínima de barras entre swings consecutivos
    - as_of_idx: Se informado, retorna apenas os pivôs confirmados temporalmente
                 até esse índice (isto é: idx + right <= as_of_idx). Previne look-ahead bias!
    """
    hi = df["high"].values
    lo = df["low"].values
    ts = df["timestamp"].values
    n = len(df)
    
    max_idx = as_of_idx if (as_of_idx is not None and as_of_idx < n) else (n - 1)
    
    raw: List[Dict[str, Any]] = []
    
    # Um candle no índice i só é confirmado como pivô quando chegamos no candle i + right.
    # Portanto, i + right <= max_idx => i <= max_idx - right
    limit_i = max_idx - right
    
    for i in range(left, limit_i + 1):
        # Topo confirmado: maior que os 'left' anteriores e >= que os 'right' posteriores
        if hi[i] > max(hi[i - left:i]) and hi[i] >= max(hi[i + 1:i + right + 1]):
            raw.append({
                "idx": i,
                "conf_idx": i + right,
                "price": float(hi[i]),
                "type": "H",
                "time": int(ts[i] / 1000),
                "conf_time": int(ts[i + right] / 1000)
            })
        # Fundo confirmado: menor que os 'left' anteriores e <= que os 'right' posteriores
        if lo[i] < min(lo[i - left:i]) and lo[i] <= min(lo[i + 1:i + right + 1]):
            raw.append({
                "idx": i,
                "conf_idx": i + right,
                "price": float(lo[i]),
                "type": "L",
                "time": int(ts[i] / 1000),
                "conf_time": int(ts[i + right] / 1000)
            })

    raw.sort(key=lambda s: s["idx"])
    swings = _alternate(raw)

    # Aplicação do filtro de relevância por ATR (se habilitado)
    if atr_multiplier > 0.0 and len(swings) > 0:
        atr_series = compute_historical_atr(df, period=atr_period)
        swings = filter_swings_by_atr(
            swings=swings,
            atr_series=atr_series,
            atr_multiplier=atr_multiplier,
            min_bars_distance=min_bars_distance
        )
        swings = _alternate(swings)

    # Classificação estrutural (HH, LH, HL, LL)
    prev = {"H": None, "L": None}
    for s in swings:
        p = prev[s["type"]]
        if p is None:
            s["label"] = s["type"]
        elif s["type"] == "H":
            s["label"] = "HH" if s["price"] > p else "LH"
        else:
            s["label"] = "HL" if s["price"] > p else "LL"
        prev[s["type"]] = s["price"]
        
    return swings


PATTERN_LABELS = {
    "CHOCH_ALTA": "CHoCH de ALTA (reversão)",
    "BOS_ALTA": "BOS de ALTA (continuação)",
    "CHOCH_BAIXA": "CHoCH de BAIXA (reversão)",
    "BOS_BAIXA": "BOS de BAIXA (continuação)",
    "FORMANDO_ALTA": "Reversão de alta em formação",
    "FORMANDO_BAIXA": "Reversão de baixa em formação",
}


def analyze_structure(
    df: pd.DataFrame,
    left: int = 3,
    right: int = 3,
    atr_multiplier: float = 0.0,
    atr_period: int = 14,
    as_of_idx: Optional[int] = None
) -> Dict[str, Any]:
    """
    Analisa a estrutura de mercado respeitando estritamente a confirmação temporal.
    Garante compatibilidade total com chamadas existentes do sistema.
    """
    empty = {
        "trend": "LATERAL", "pattern": None, "pattern_label": "", "fresh": False,
        "break_level": None, "last_high": None, "last_low": None, "sequence": [],
        "swings": [], "description": "Dados insuficientes para ler a estrutura.",
        "atr": 0.0
    }
    if len(df) < 30:
        return empty

    # Cálculo do ATR pontual para referência analítica
    atr_series = compute_historical_atr(df, period=atr_period)
    curr_atr = float(atr_series.iloc[-1]) if len(atr_series) > 0 else 0.0

    swings = find_swings(
        df=df,
        left=left,
        right=right,
        atr_multiplier=atr_multiplier,
        atr_period=atr_period,
        as_of_idx=as_of_idx
    )
    
    highs = [s for s in swings if s["type"] == "H"]
    lows = [s for s in swings if s["type"] == "L"]
    if len(highs) < 2 or len(lows) < 2:
        empty["swings"] = swings
        empty["atr"] = round(curr_atr, 4)
        return empty

    H1, H2 = highs[-1]["price"], highs[-2]["price"]
    L1, L2 = lows[-1]["price"], lows[-2]["price"]
    hh, lh = H1 > H2, H1 < H2
    hl, ll = L1 > L2, L1 < L2

    if hh and hl:
        trend = "ALTA"
    elif lh and ll:
        trend = "BAIXA"
    else:
        trend = "LATERAL"

    # Tendência prévia ao último par de swings (precisa de 3 topos/fundos)
    prior_down = prior_up = False
    if len(highs) >= 3:
        H3 = highs[-3]["price"]
        prior_down = H3 > H2
        prior_up = H3 < H2
        if len(lows) >= 3:
            L3 = lows[-3]["price"]
            prior_down = prior_down and L3 > L2
            prior_up = prior_up and L3 < L2

    close = df["close"].astype(float)
    target_idx = as_of_idx if (as_of_idx is not None and as_of_idx < len(close)) else (len(close) - 1)
    price = float(close.iloc[target_idx])
    
    ref_idx = max(0, target_idx - 3)
    ref = float(close.iloc[ref_idx]) if target_idx >= 3 else price
    
    fresh_up = price > H1 and ref <= H1
    fresh_down = price < L1 and ref >= L1

    pattern = None
    fresh = False
    break_level = None
    desc = ""

    if fresh_up and hl:
        fresh = True
        break_level = H1
        if lh and prior_down:
            pattern = "CHOCH_ALTA"
            desc = (f"Mudança de estrutura para ALTA: a queda deixou topo mais baixo (${H2:,.2f} → ${H1:,.2f}), "
                    f"formou fundo mais alto (${L2:,.2f} → ${L1:,.2f}) e o preço rompeu o último topo da queda em ${H1:,.2f}.")
        else:
            pattern = "BOS_ALTA"
            desc = (f"Rompimento de estrutura (BOS) de alta: o preço rompeu o topo de ${H1:,.2f} "
                    f"mantendo fundos ascendentes (${L2:,.2f} → ${L1:,.2f}).")
    elif fresh_down and lh:
        fresh = True
        break_level = L1
        if hl and prior_up:
            pattern = "CHOCH_BAIXA"
            desc = (f"Mudança de estrutura para BAIXA: a alta deixou fundo mais alto (${L2:,.2f} → ${L1:,.2f}), "
                    f"formou topo mais baixo (${H2:,.2f} → ${H1:,.2f}) e o preço perdeu o último fundo em ${L1:,.2f}.")
        else:
            pattern = "BOS_BAIXA"
            desc = (f"Rompimento de estrutura (BOS) de baixa: o preço perdeu o fundo de ${L1:,.2f} "
                    f"com topos descendentes (${H2:,.2f} → ${H1:,.2f}).")
    elif lh and hl and prior_down and price < H1:
        pattern = "FORMANDO_ALTA"
        break_level = H1
        desc = (f"Reversão de alta em formação: após a queda surgiu fundo mais alto (${L2:,.2f} → ${L1:,.2f}). "
                f"Falta romper o último topo da queda em ${H1:,.2f} para confirmar.")
    elif lh and hl and prior_up and price > L1:
        pattern = "FORMANDO_BAIXA"
        break_level = L1
        desc = (f"Reversão de baixa em formação: após a alta surgiu topo mais baixo (${H2:,.2f} → ${H1:,.2f}). "
                f"Falta perder o último fundo em ${L1:,.2f} para confirmar.")

    if not desc:
        if trend == "ALTA":
            desc = f"Estrutura de ALTA: topos e fundos ascendentes. Último topo ${H1:,.2f}, último fundo ${L1:,.2f}."
        elif trend == "BAIXA":
            desc = f"Estrutura de BAIXA: topos e fundos descendentes. Último topo ${H1:,.2f}, último fundo ${L1:,.2f}."
        else:
            desc = f"Estrutura LATERAL: sem sequência clara de topos/fundos (topo ${H1:,.2f}, fundo ${L1:,.2f})."

    return {
        "trend": trend,
        "pattern": pattern,
        "pattern_label": PATTERN_LABELS.get(pattern, ""),
        "fresh": bool(fresh),
        "break_level": float(break_level) if break_level is not None else None,
        "last_high": float(H1),
        "last_low": float(L1),
        "recent_highs": [float(h["price"]) for h in highs[-3:]],
        "recent_lows": [float(l["price"]) for l in lows[-3:]],
        "sequence": [s["label"] for s in swings[-6:]],
        "swings": swings[-12:],
        "description": desc,
        "atr": round(curr_atr, 4)
    }
