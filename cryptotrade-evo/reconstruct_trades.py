import os
import pandas as pd
import numpy as np

import structure
import trend_and_retest
from strategy import SmartStrategy

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CSV_TRADES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_results_new_stop", "all_trades_new_stop.csv")
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_etapa_7")
os.makedirs(OUT_DIR, exist_ok=True)

def load_pair_data(symbol: str):
    clean_sym = symbol.replace("/", "_")
    dfs = {}
    for tf in ["1d", "4h", "1h", "15m", "5m"]:
        p = os.path.join(DATA_DIR, f"{clean_sym}_{tf}.csv")
        df = pd.read_csv(p)
        df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df.sort_values(by="timestamp", inplace=True)
        df.reset_index(drop=True, inplace=True)
        dfs[tf] = df
    return dfs

def audit_all_trades():
    df_trades = pd.read_csv(CSV_TRADES)
    print(f"Iniciando reconstrucao do estado dos {len(df_trades)} trades...")
    
    # Cache de dados de mercado por par
    pairs_data = {}
    for sym in df_trades["symbol"].unique():
        pairs_data[sym] = load_pair_data(sym)
        
    strategy = SmartStrategy({"atr_multiplier": 1.5})
    
    reconstructed_rows = []
    
    for idx, row in df_trades.iterrows():
        sym = row["symbol"]
        side = row["side"]
        entry_time = pd.to_datetime(row["entry_time"])
        entry_price = float(row["entry_price"])
        pnl_net = float(row["pnl_net"])
        result = row["result"]
        
        dfs = pairs_data[sym]
        df_5m = dfs["5m"]
        df_15m = dfs["15m"]
        df_1h = dfs["1h"]
        df_4h = dfs["4h"]
        df_1d = dfs["1d"]
        
        # Encontra o candle de 5m exato da entrada
        # A entrada ocorreu na abertura do candle cujo timestamp == entry_time
        match_5m = df_5m[df_5m["datetime"] == entry_time]
        if match_5m.empty:
            # Busca o mais proximo anterior
            i_entry = df_5m["datetime"].searchsorted(entry_time)
        else:
            i_entry = match_5m.index[0]
            
        # O sinal foi gerado no fechamento do candle imediatamente anterior: i_signal = i_entry - 1
        i_signal = max(0, i_entry - 1)
        t_closed = df_5m.iloc[i_signal]["timestamp"]
        
        # Recorta timeframes estritamente ate t_closed (sem lookahead)
        w_5m = df_5m.iloc[max(0, i_entry - 300):i_entry].copy()
        
        idx_15m = df_15m["timestamp"].searchsorted(t_closed, side="right")
        w_15m = df_15m.iloc[max(0, idx_15m - 200):idx_15m].copy()
        
        idx_1h = df_1h["timestamp"].searchsorted(t_closed, side="right")
        w_1h = df_1h.iloc[max(0, idx_1h - 200):idx_1h].copy()
        
        idx_4h = df_4h["timestamp"].searchsorted(t_closed, side="right")
        w_4h = df_4h.iloc[max(0, idx_4h - 150):idx_4h].copy()
        
        idx_1d = df_1d["timestamp"].searchsorted(t_closed, side="right")
        w_1d = df_1d.iloc[max(0, idx_1d - 100):idx_1d].copy()
        
        # 1. Avalia estrutura individual de cada timeframe
        st_1d = structure.analyze_structure(w_1d, atr_multiplier=1.5)
        st_4h = structure.analyze_structure(w_4h, atr_multiplier=1.5)
        st_1h = structure.analyze_structure(w_1h, atr_multiplier=1.5)
        st_15m = structure.analyze_structure(w_15m, atr_multiplier=1.5)
        st_5m = structure.analyze_structure(w_5m, atr_multiplier=1.5)
        
        tr_1d = st_1d["trend"]
        tr_4h = st_4h["trend"]
        tr_1h = st_1h["trend"]
        tr_15m = st_15m["trend"]
        tr_5m = st_5m["trend"]
        
        # Avalia classificacao da SmartStrategy
        macro_trend, macro_desc = strategy.evaluate_macro_trend(w_1d, w_4h)
        conf_trend, conf_desc = strategy.evaluate_confirmation(w_1h, w_15m)
        
        # Classificacao da relacao com a macro tendencia (1D e 4H)
        # Se 1D e 4H concordam em ALTA:
        if tr_1d == "ALTA" and tr_4h == "ALTA":
            macro_state = "ALTA_CONFIRMADA"
        elif tr_1d == "BAIXA" and tr_4h == "BAIXA":
            macro_state = "BAIXA_CONFIRMADA"
        elif tr_1d == "LATERAL" and tr_4h == "LATERAL":
            macro_state = "LATERAL_AMBOS"
        elif "LATERAL" in [tr_1d, tr_4h]:
            macro_state = "LATERAL_MISTO"
        else:
            macro_state = "DIVERGENCIA_OPOSICAO" # ALTA vs BAIXA
            
        # Classificacao especifica solicitada no item 4 para LONG:
        # A. LONG a favor da tendência de alta em 1D e 4H.
        # B. LONG durante correção de uma tendência de baixa em 1D e 4H.
        # C. LONG contra uma tendência de baixa confirmada.
        # D. LONG durante lateralização ou ausência de tendência clara.
        # E. LONG em cenário de conflito entre 1D e 4H.
        # F. LONG em cenário no qual a tendência não pôde ser determinada com segurança.
        cat = "F"
        if side == "LONG":
            if macro_state == "ALTA_CONFIRMADA":
                cat = "A_A_FAVOR_ALTA"
            elif macro_state == "BAIXA_CONFIRMADA":
                # Verifica se 1H ou 15m mostravam repique/alta (correcao)
                if tr_1h == "ALTA" or tr_15m == "ALTA":
                    cat = "B_CORRECAO_DE_BAIXA"
                else:
                    cat = "C_CONTRA_BAIXA_CONFIRMADA"
            elif macro_state in ["LATERAL_AMBOS", "LATERAL_MISTO"]:
                cat = "D_LATERALIZACAO"
            elif macro_state == "DIVERGENCIA_OPOSICAO":
                cat = "E_CONFLITO_1D_4H"
            else:
                cat = "F_INDETERMINADA"
        else: # SHORT
            if macro_state == "BAIXA_CONFIRMADA":
                cat = "A_A_FAVOR_BAIXA"
            elif macro_state == "ALTA_CONFIRMADA":
                if tr_1h == "BAIXA" or tr_15m == "BAIXA":
                    cat = "B_CORRECAO_DE_ALTA"
                else:
                    cat = "C_CONTRA_ALTA_CONFIRMADA"
            elif macro_state in ["LATERAL_AMBOS", "LATERAL_MISTO"]:
                cat = "D_LATERALIZACAO"
            elif macro_state == "DIVERGENCIA_OPOSICAO":
                cat = "E_CONFLITO_1D_4H"
            else:
                cat = "F_INDETERMINADA"

        reconstructed_rows.append({
            "id": row["id"],
            "symbol": sym,
            "side": side,
            "mode": row["mode"],
            "entry_time": str(entry_time),
            "exit_time": row["exit_time"],
            "entry_price": entry_price,
            "exit_price": float(row["exit_price"]),
            "pnl_net": pnl_net,
            "result": result,
            "fees": float(row["fees"]),
            "slippage": float(row["slippage"]),
            "tr_1d": tr_1d,
            "tr_4h": tr_4h,
            "tr_1h": tr_1h,
            "tr_15m": tr_15m,
            "tr_5m": tr_5m,
            "macro_trend": macro_trend,
            "conf_trend": conf_trend,
            "macro_state": macro_state,
            "category": cat
        })
        
    df_reconstructed = pd.DataFrame(reconstructed_rows)
    out_csv = os.path.join(OUT_DIR, "reconstructed_trades.csv")
    df_reconstructed.to_csv(out_csv, index=False)
    print(f"Reconstrucao concluida! Salvo em: {out_csv}")
    
    # Resumo para LONG
    df_long = df_reconstructed[df_reconstructed["side"] == "LONG"]
    print("\n" + "="*80)
    print("CATEGORIZAÇÃO DAS 78 OPERAÇÕES LONG")
    print("="*80)
    sum_long = df_long.groupby("category").agg(
        trades=("id", "count"),
        wins=("result", lambda s: (s == "WIN_TP").sum()),
        losses=("result", lambda s: (s != "WIN_TP").sum()),
        pnl_net=("pnl_net", "sum"),
        fees=("fees", "sum"),
        slippage=("slippage", "sum")
    ).reset_index()
    sum_long["win_rate"] = (sum_long["wins"] / sum_long["trades"] * 100.0).round(1)
    print(sum_long.to_string(index=False))
    sum_long.to_csv(os.path.join(OUT_DIR, "long_categories_summary.csv"), index=False)

    # Resumo para SHORT
    df_short = df_reconstructed[df_reconstructed["side"] == "SHORT"]
    print("\n" + "="*80)
    print("CATEGORIZAÇÃO DAS 59 OPERAÇÕES SHORT")
    print("="*80)
    sum_short = df_short.groupby("category").agg(
        trades=("id", "count"),
        wins=("result", lambda s: (s == "WIN_TP").sum()),
        losses=("result", lambda s: (s != "WIN_TP").sum()),
        pnl_net=("pnl_net", "sum"),
        fees=("fees", "sum"),
        slippage=("slippage", "sum")
    ).reset_index()
    sum_short["win_rate"] = (sum_short["wins"] / sum_short["trades"] * 100.0).round(1)
    print(sum_short.to_string(index=False))
    sum_short.to_csv(os.path.join(OUT_DIR, "short_categories_summary.csv"), index=False)

    return df_reconstructed

if __name__ == "__main__":
    audit_all_trades()
