"""
Varredura de Sinais Reais na Binance Futuros (BTC/USDT 5m)
Simula a identificação das Modalidades A e B com candles reais de mercado.
"""
from exchange import ExchangeService
import structure
import trend_and_retest
from tabulate import tabulate

def scan_btc_signals():
    print("Buscando 200 candles de 5m de BTC/USDT na Binance Futuros...")
    exch = ExchangeService({"symbol": "BTC/USDT", "mode": "paper", "market_type": "future"})
    df = exch.fetch_ohlcv("BTC/USDT", "5m", limit=200)
    
    atr_series = structure.compute_historical_atr(df, period=14)
    # Filtro ATR 1.5 aprovado na Etapa 1
    swings = structure.find_swings(df, left=3, right=3, atr_multiplier=1.5)
    
    print(f"Total de velas analisadas: {len(df)} | Pivôs confirmados com ATR 1.5: {len(swings)}")
    
    sm_a = trend_and_retest.StateMachineModalidadeA(allow_retest_add=True)
    sm_b = trend_and_retest.StateMachineModalidadeB(max_wait_bars=20, retest_tol_atr=0.5)
    
    signals_a = []
    signals_b = []
    
    # Processa barra por barra sequencialmente (causalidade temporal estrita)
    for i in range(30, len(df)):
        atr_val = float(atr_series.iloc[i])
        tls = trend_and_retest.build_trendlines(swings, current_idx=i, atr_val=atr_val)
        
        # Modalidade A
        evt_a = sm_a.process_candle(df, candle_idx=i, trendlines=tls, atr_val=atr_val)
        if evt_a["action"] in ("ENTER_POSITION", "ADD_POSITION_RETEST"):
            signals_a.append({
                "candle": i,
                "time": df.iloc[i]["datetime"].strftime("%d/%m %H:%M"),
                "action": evt_a["action"],
                "side": evt_a.get("side", evt_a.get("direction")),
                "price": f"${evt_a['price']:,.2f}",
                "details": evt_a["details"]
            })
            
        # Modalidade B
        evt_b = sm_b.process_candle(df, candle_idx=i, swings=swings, atr_val=atr_val)
        if evt_b["action"] in ("BREAKOUT_DETECTED", "ENTER_POSITION"):
            signals_b.append({
                "candle": i,
                "time": df.iloc[i]["datetime"].strftime("%d/%m %H:%M"),
                "action": evt_b["action"],
                "direction": evt_b.get("direction"),
                "level": f"${evt_b.get('level', evt_b.get('level_retested', 0.0)):,.2f}",
                "details": evt_b["details"]
            })
            
    print("\n" + "="*80)
    print("SINAIS IDENTIFICADOS NA MODALIDADE A (REVERSÃO DE TENDÊNCIA - LTA / LTB)")
    print("="*80)
    if signals_a:
        print(tabulate(signals_a, headers="keys", tablefmt="grid"))
    else:
        print("Nenhum rompimento recente de LTA/LTB no trecho analisado.")
        
    print("\n" + "="*80)
    print("SINAIS IDENTIFICADOS NA MODALIDADE B (CONTINUAÇÃO - ROMPIMENTO + RETESTE)")
    print("="*80)
    if signals_b:
        print(tabulate(signals_b, headers="keys", tablefmt="grid"))
    else:
        print("Nenhum reteste confirmado no trecho analisado.")

if __name__ == "__main__":
    scan_btc_signals()
