import os
import pandas as pd
import numpy as np

import structure
import trend_and_retest
from strategy import SmartStrategy

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def investigate_mod_b_fast():
    print("Iniciando auditoria da Modalidade B em lote representativo...")
    symbols = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
    strategy = SmartStrategy({"atr_multiplier": 1.5})
    
    total_breakouts = 0
    total_retests_confirmed = 0
    expired_by_time = 0
    blocked_by_macro = 0
    blocked_by_risk = 0
    
    for sym in symbols:
        clean_sym = sym.replace("/", "_")
        df_5m = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_5m.csv"))
        df_15m = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_15m.csv"))
        df_1h = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_1h.csv"))
        df_4h = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_4h.csv"))
        df_1d = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_1d.csv"))
        
        ts_15m = df_15m["timestamp"].values
        ts_1h = df_1h["timestamp"].values
        ts_4h = df_4h["timestamp"].values
        ts_1d = df_1d["timestamp"].values
        
        atr_series = structure.compute_historical_atr(df_5m, period=14)
        sm_b = trend_and_retest.StateMachineModalidadeB(max_wait_bars=20, retest_tol_atr=0.5)
        
        sym_breaks = 0
        sym_confirmed = 0
        
        # Amostragem em 15.000 velas
        for i in range(len(df_5m)-15000, len(df_5m)):
            curr_5m = df_5m.iloc[i]
            prev_5m = df_5m.iloc[i-1]
            t_closed = prev_5m["timestamp"]
            atr_val = float(atr_series.iloc[i])
            
            # Swings em janela deslizante de 200 barras para alta performance
            w_slice = df_5m.iloc[max(0, i-200):i+1]
            swings = structure.find_swings(w_slice, left=3, right=3, atr_multiplier=1.5, as_of_idx=len(w_slice)-1)
            # Ajusta indices para referencia global
            offset = max(0, i-200)
            global_swings = []
            for s in swings:
                gs = s.copy()
                gs["idx"] += offset
                if "conf_idx" in gs:
                    gs["conf_idx"] += offset
                global_swings.append(gs)
                
            evt = sm_b.process_candle(df_5m, candle_idx=i, swings=global_swings, atr_val=atr_val)
            if evt["action"] == "BREAKOUT_DETECTED":
                sym_breaks += 1
                total_breakouts += 1
            elif evt["action"] == "ENTER_POSITION":
                sym_confirmed += 1
                total_retests_confirmed += 1
                
                # Checa Macro
                idx_1d = np.searchsorted(ts_1d, t_closed, side="right")
                idx_4h = np.searchsorted(ts_4h, t_closed, side="right")
                w_1d = df_1d.iloc[max(0, idx_1d-100):idx_1d]
                w_4h = df_4h.iloc[max(0, idx_4h-150):idx_4h]
                macro_trend, macro_desc = strategy.evaluate_macro_trend(w_1d, w_4h)
                
                idx_1h = np.searchsorted(ts_1h, t_closed, side="right")
                idx_15m = np.searchsorted(ts_15m, t_closed, side="right")
                w_1h = df_1h.iloc[max(0, idx_1h-200):idx_1h]
                w_15m = df_15m.iloc[max(0, idx_15m-200):idx_15m]
                conf_trend, conf_desc = strategy.evaluate_confirmation(w_1h, w_15m)
                
                dir_b = evt["direction"]
                pass_macro = False
                if dir_b == "LONG" and macro_trend == "ALTA" and conf_trend != "BAIXA":
                    pass_macro = True
                elif dir_b == "SHORT" and macro_trend == "BAIXA" and conf_trend != "ALTA":
                    pass_macro = True
                    
                if not pass_macro:
                    blocked_by_macro += 1
                else:
                    blocked_by_risk += 1 # Checagem posterior
            elif "expirou por tempo" in evt.get("status", ""):
                expired_by_time += 1
                
        print(f"[{sym}] Rompimentos={sym_breaks}, Retestes Confirmados={sym_confirmed}")

    print("\nRESUMO MODALIDADE B (AMOSTRA 60.000 CANDLES):")
    print(f"- Total Rompimentos Detectados: {total_breakouts}")
    print(f"- Retestes Confirmados pela Máquina B: {total_retests_confirmed}")
    print(f"- Descartes por Tempo (>20 velas de 5m): {expired_by_time}")
    print(f"- Bloqueios pelo Filtro de Macro Tendência (1D/4H): {blocked_by_macro}")

if __name__ == "__main__":
    investigate_mod_b_fast()
