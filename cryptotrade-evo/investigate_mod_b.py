import os
import pandas as pd
import numpy as np

import structure
import trend_and_retest
from strategy import SmartStrategy

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def investigate_modalidade_b():
    print("================================================================================")
    print("   AUDITORIA DA MODALIDADE B (CONTINUAÇÃO) — POR QUE ZERO TRADES?")
    print("================================================================================")
    
    symbols = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
    strategy = SmartStrategy({"atr_multiplier": 1.5})
    
    total_breakouts = 0
    total_retests_attempted = 0
    total_retests_confirmed = 0
    expired_by_time = 0
    blocked_by_macro = 0
    blocked_by_risk = 0
    
    reasons_list = []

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
        
        # Monitora a máquina de estados B isoladamente em toda a série de 5m
        sm_b = trend_and_retest.StateMachineModalidadeB(max_wait_bars=20, retest_tol_atr=0.5)
        
        atr_series = structure.compute_historical_atr(df_5m, period=14)
        
        sym_breaks = 0
        sym_confirmed_retests = 0
        
        for i in range(1000, len(df_5m)):
            curr_5m = df_5m.iloc[i]
            prev_5m = df_5m.iloc[i-1]
            t_closed = prev_5m["timestamp"]
            atr_val = float(atr_series.iloc[i])
            
            # Swings até candle i
            swings_5m = structure.find_swings(df_5m, left=3, right=3, atr_multiplier=1.5, as_of_idx=i)
            
            evt_b = sm_b.process_candle(df_5m, candle_idx=i, swings=swings_5m, atr_val=atr_val)
            
            if evt_b["action"] == "BREAKOUT_DETECTED":
                sym_breaks += 1
                total_breakouts += 1
            elif evt_b["action"] == "ENTER_POSITION":
                sym_confirmed_retests += 1
                total_retests_confirmed += 1
                
                # Testa se passaria pelos filtros de macro e risco
                w_15m = df_15m.iloc[max(0, np.searchsorted(ts_15m, t_closed, side="right") - 200):np.searchsorted(ts_15m, t_closed, side="right")].copy()
                w_1h = df_1h.iloc[max(0, np.searchsorted(ts_1h, t_closed, side="right") - 200):np.searchsorted(ts_1h, t_closed, side="right")].copy()
                w_4h = df_4h.iloc[max(0, np.searchsorted(ts_4h, t_closed, side="right") - 150):np.searchsorted(ts_4h, t_closed, side="right")].copy()
                w_1d = df_1d.iloc[max(0, np.searchsorted(ts_1d, t_closed, side="right") - 100):np.searchsorted(ts_1d, t_closed, side="right")].copy()
                
                macro_trend, macro_desc = strategy.evaluate_macro_trend(w_1d, w_4h)
                conf_trend, conf_desc = strategy.evaluate_confirmation(w_1h, w_15m)
                
                direction = evt_b["direction"]
                # Filtro Modalidade B:
                # LONG: macro_trend == ALTA e conf_trend != BAIXA
                # SHORT: macro_trend == BAIXA e conf_trend != ALTA
                macro_pass = False
                if direction == "LONG" and macro_trend == "ALTA" and conf_trend != "BAIXA":
                    macro_pass = True
                elif direction == "SHORT" and macro_trend == "BAIXA" and conf_trend != "ALTA":
                    macro_pass = True
                    
                if not macro_pass:
                    blocked_by_macro += 1
                    reasons_list.append(f"[{sym} #{i}] Bloqueado por Macro MTF ({direction}): Macro={macro_desc}, Conf={conf_desc}")
                else:
                    # Avalia risco
                    valid_swings = [s for s in swings_5m if s.get("conf_idx", s["idx"] + 3) <= i]
                    if direction == "LONG":
                        lows = [s for s in valid_swings if s["type"] == "L" and s["price"] < curr_5m["close"]]
                        ref_pivot = lows[-1]["price"] if lows else None
                    else:
                        highs = [s for s in valid_swings if s["type"] == "H" and s["price"] > curr_5m["close"]]
                        ref_pivot = highs[-1]["price"] if highs else None
                        
                    if not ref_pivot:
                        blocked_by_risk += 1
                        reasons_list.append(f"[{sym} #{i}] Bloqueado por Risco: Sem pivô de ancoragem para {direction}")
                    else:
                        risk_eval = strategy.risk_manager.evaluate_entry_opportunity(
                            direction=direction,
                            entry_price=curr_5m["close"],
                            pivot_price=ref_pivot,
                            swings=swings_5m,
                            current_idx=i
                        )
                        if not risk_eval["approved"]:
                            blocked_by_risk += 1
                            reasons_list.append(f"[{sym} #{i}] Bloqueado por Risco: {risk_eval['reason']}")
                        else:
                            reasons_list.append(f"[{sym} #{i}] >>> ENTRADA MODALIDADE B APROVADA! <<<")
            elif "expirou por tempo" in evt_b.get("status", ""):
                expired_by_time += 1
                
        print(f"Par {sym}: {sym_breaks} Rompimentos Estruturais detectados, {sym_confirmed_retests} Retestes confirmados.")

    print("\n" + "="*80)
    print("CONSOLIDAÇÃO DA AUDITORIA DA MODALIDADE B")
    print("="*80)
    print(f"Total de Rompimentos Estruturais Detectados: {total_breakouts}")
    print(f"Retestes Confirmados (Rejeição + Retomada): {total_retests_confirmed}")
    print(f"Descartes por Expiração de Tempo (> 20 candles de 5m): {expired_by_time}")
    print(f"Bloqueios por Filtro de Macro Tendência (1D/4H): {blocked_by_macro}")
    print(f"Bloqueios pela Gestão de Risco (R:R < 1.5): {blocked_by_risk}")
    
    print("\nExemplos de motivos de bloqueio:")
    for r in reasons_list[:10]:
        print("  -", r)

if __name__ == "__main__":
    investigate_modalidade_b()
