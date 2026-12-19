"""
Script de Análise Comparativa Real: BTC/USDT (Binance Futuros)
Compara a identificação estrutural antes e depois do filtro de ATR:
- Coleta 200 candles de 15m e 5m de BTC/USDT
- Testa multiplicadores ATR: 0.0 (antigo), 0.5, 1.0, 1.5, 2.0, 2.5
- Mede quantidade de pivôs identificados, descartados, distâncias médias e durabilidade
- Imprime tabela quantitativa e visual dos pivôs preservados vs descartados
"""
import sys
import pandas as pd
from tabulate import tabulate

from exchange import ExchangeService
import structure

def run_btc_comparison():
    settings = {
        "symbol": "BTC/USDT",
        "timeframe": "15m",
        "mode": "paper",
        "market_type": "future",
        "leverage": 10
    }
    
    print("Conectando à Binance para obter 200 candles reais de BTC/USDT...")
    exchange = ExchangeService(settings)
    
    for tf in ["15m", "5m"]:
        print(f"\n" + "="*80)
        print(f"ANÁLISE COMPARATIVA DE ESTRUTURA BTC/USDT - TIMEFRAME {tf}")
        print("="*80)
        
        df = exchange.fetch_ohlcv("BTC/USDT", timeframe=tf, limit=200)
        atr_series = structure.compute_historical_atr(df, period=14)
        current_atr = float(atr_series.iloc[-1])
        current_price = float(df.iloc[-1]["close"])
        
        print(f"Preço Atual BTC: ${current_price:,.2f} | ATR Atual ({tf}): ${current_atr:,.2f} ({current_atr/current_price*100:.2f}%)")
        
        multipliers = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
        summary_table = []
        
        # Base de referência (0.0 = sem filtro ATR / modo legado)
        base_swings = structure.find_swings(df, left=3, right=3, atr_multiplier=0.0)
        total_base = len(base_swings)
        
        for mult in multipliers:
            swings = structure.find_swings(df, left=3, right=3, atr_multiplier=mult)
            discarded = total_base - len(swings)
            discarded_pct = (discarded / total_base * 100) if total_base > 0 else 0
            
            # Amplitude média entre swings
            amps = []
            bars_diffs = []
            for j in range(1, len(swings)):
                amps.append(abs(swings[j]["price"] - swings[j-1]["price"]))
                bars_diffs.append(swings[j]["idx"] - swings[j-1]["idx"])
                
            mean_amp = (sum(amps) / len(amps)) if amps else 0.0
            mean_bars = (sum(bars_diffs) / len(bars_diffs)) if bars_diffs else 0.0
            ratio_atr = (mean_amp / current_atr) if current_atr > 0 else 0.0
            
            summary_table.append([
                f"{mult:.1f}x ATR" if mult > 0 else "0.0x (Antigo/Sem Filtro)",
                len(swings),
                discarded,
                f"{discarded_pct:.1f}%",
                f"${mean_amp:,.2f}",
                f"{ratio_atr:.2f}x",
                f"{mean_bars:.1f} barras"
            ])
            
        print("\nRESUMO QUANTITATIVO POR MULTIPLICADOR:")
        print(tabulate(summary_table, headers=[
            "Configuração", "Pivôs Válidos", "Descartados", "% Descarte", 
            "Amplitude Média", "Amp/ATR", "Distância Média"
        ], tablefmt="grid"))
        
        # Exibe os últimos 8 pivôs comparando Sem Filtro vs 1.5x ATR
        swings_1_5 = structure.find_swings(df, left=3, right=3, atr_multiplier=1.5)
        
        print(f"\nCOMPARAÇÃO DETALHADA DOS ÚLTIMOS PIVÔS ({tf}):")
        print("\n--- [MODO ANTIGO - Sem Filtro ATR] (Detecta qualquer oscilação de 3 velas) ---")
        detail_old = []
        for s in base_swings[-8:]:
            detail_old.append([
                s["idx"], f"Candle #{s['idx']}", s["type"], s["label"], 
                f"${s['price']:,.2f}", f"Confirmado em #{s['conf_idx']}"
            ])
        print(tabulate(detail_old, headers=["Idx", "Posição", "Tipo", "Rótulo", "Preço", "Confirmação"], tablefmt="simple"))
        
        print("\n--- [NOVO MODO - Filtro 1.5x ATR] (Preserva apenas pivôs estruturalmente relevantes) ---")
        detail_new = []
        for s in swings_1_5[-8:]:
            detail_new.append([
                s["idx"], f"Candle #{s['idx']}", s["type"], s["label"], 
                f"${s['price']:,.2f}", f"Confirmado em #{s['conf_idx']}"
            ])
        print(tabulate(detail_new, headers=["Idx", "Posição", "Tipo", "Rótulo", "Preço", "Confirmação"], tablefmt="simple"))


if __name__ == "__main__":
    run_btc_comparison()
