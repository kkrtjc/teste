"""Leitura completa de UM tempo gráfico: estrutura + médias + volume => viés e validade."""
import pandas as pd
from typing import Dict, Any

from structure import analyze_structure


def volume_info(df: pd.DataFrame) -> Dict[str, Any]:
    vol = df["volume"].astype(float)
    if len(vol) < 30:
        return {"ratio": 1.0, "strength": "NORMAL", "buy_pressure": 50}
    base = float(vol.iloc[-24:-4].mean())
    recent = float(vol.iloc[-4:-1].mean())  # 3 velas fechadas
    ratio = recent / base if base > 0 else 1.0
    last = df.iloc[-11:-1]
    total = float(last["volume"].sum())
    bull = float(last.loc[last["close"] >= last["open"], "volume"].sum())
    buy_pct = int(round(bull / total * 100)) if total > 0 else 50
    strength = "FORTE" if ratio >= 1.5 else ("NORMAL" if ratio >= 1.0 else "FRACO")
    return {"ratio": round(ratio, 2), "strength": strength, "buy_pressure": buy_pct}


def ma_bias(df: pd.DataFrame, settings: Dict[str, Any]) -> Dict[str, Any]:
    curr, prev = df.iloc[-1], df.iloc[-2]
    price = float(curr["close"])
    votes, total, active = 0.0, 0.0, []
    for ma in settings.get("moving_averages", []):
        if not ma.get("enabled"):
            continue
        col = f"ma_{ma['id']}_{ma['type'].lower()}_{ma['period']}"
        if col not in df.columns or pd.isna(curr[col]) or pd.isna(prev[col]):
            continue
        v, pv = float(curr[col]), float(prev[col])
        above = price > v
        votes += (1.0 if above else 0.0) + (0.5 if v > pv else 0.0)
        total += 1.5
        active.append({"id": ma["id"], "label": f"{ma['type']} {ma['period']}", "value": round(v, 4), "price_above": bool(above)})
    if total == 0:
        return {"trend": "LATERAL", "score": 50.0, "active": []}
    ratio = votes / total
    trend = "ALTA" if ratio >= 0.65 else ("BAIXA" if ratio <= 0.35 else "LATERAL")
    return {"trend": trend, "score": round(ratio * 100, 1), "active": active}


def analyze_timeframe(tf: str, df: pd.DataFrame, settings: Dict[str, Any]) -> Dict[str, Any]:
    st = analyze_structure(df)
    vol = volume_info(df)
    ma = ma_bias(df, settings)
    s_tr, m_tr = st["trend"], ma["trend"]
    vol_ok = vol["ratio"] >= 1.0

    if s_tr == m_tr and s_tr != "LATERAL":
        bias, strength = s_tr, ("FORTE" if vol["ratio"] >= 1.2 else "MODERADA")
    elif st["pattern"] == "CHOCH_ALTA" and st["fresh"]:
        bias, strength = "ALTA", "EM TRANSIÇÃO"
    elif st["pattern"] == "CHOCH_BAIXA" and st["fresh"]:
        bias, strength = "BAIXA", "EM TRANSIÇÃO"
    elif s_tr != "LATERAL" and m_tr == "LATERAL":
        bias, strength = s_tr, "MODERADA"
    elif m_tr != "LATERAL" and s_tr == "LATERAL":
        bias, strength = m_tr, "FRACA"
    elif s_tr != m_tr and "LATERAL" not in (s_tr, m_tr):
        bias, strength = "LATERAL", "CONFLITO"
    else:
        bias, strength = "LATERAL", "INDEFINIDA"

    valid = bool(vol_ok and bias != "LATERAL")
    summary = (f"{bias} {strength.lower()} · estrutura {s_tr.lower()} · médias {m_tr.lower()} · "
               f"volume {vol['strength'].lower()} ({vol['ratio']:.1f}x a média, {vol['buy_pressure']}% compradores) → "
               f"leitura {'válida ✓' if valid else 'sem confirmação ✗'}")

    return {
        "tf": tf,
        "price": float(df.iloc[-1]["close"]),
        "bias": bias,
        "strength": strength,
        "valid": valid,
        "ma": ma,
        "structure": st,
        "structure_text": st["description"],
        "pattern": st["pattern"],
        "pattern_label": st["pattern_label"],
        "volume": vol,
        "summary": summary,
    }
