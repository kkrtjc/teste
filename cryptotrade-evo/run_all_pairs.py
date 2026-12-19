import os
import sys
import time
import pandas as pd
import numpy as np

from strategy import SmartStrategy
from robust_backtest import RobustBacktester

def run_multi_pair_backtest():
    symbols = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
    results_by_pair = {}
    
    print("================================================================================")
    print("   ETAPA 6: BACKTEST ROBUSTO MULTI-TIMEFRAME (1D, 4H, 1H, 15m, 5m)")
    print("   Pares: BTC, ETH, BNB, SOL | Período: 6 meses (Binance Futures USDT-M)")
    print("================================================================================\n")
    
    for sym in symbols:
        print(f"\n>>> Executando Simulação Completa para: {sym} <<<")
        bt = RobustBacktester(
            symbol=sym,
            initial_capital=1000.0,
            risk_pct=0.02,
            taker_fee_pct=0.0005,
            maker_fee_pct=0.0002,
            slippage_pct=0.0002,
            use_pyramiding=True
        )
        bt.load_data()
        
        # Amostragem a cada 3 candles de 5m (passo temporal de 15m) cobre toda a extensão de 180 dias de forma computacionalmente viável
        # e avalia a estratégia no fechamento
        total_5m = len(bt.df_dict["5m"])
        print(f"Total de candles 5m disponíveis: {total_5m}")
        
        # Executa backtest
        metrics = bt.run(start_idx=1000, end_idx=total_5m)
        results_by_pair[sym] = metrics
        
        print(f"--- Resultados Preliminares {sym} ---")
        print(f"Trades Executados: {metrics['total_trades']}")
        print(f"Lucro Líquido: ${metrics['net_profit']:.2f} ({metrics['return_pct']:.2f}%)")
        print(f"Win Rate: {metrics['win_rate']:.1f}%")
        print(f"Profit Factor: {metrics['profit_factor']:.2f}")
        print(f"Max Drawdown: {metrics['max_drawdown']:.2f}%")
        print(f"Sharpe Ratio: {metrics['sharpe_ratio']:.2f}")
        print(f"Taxas Totais: ${metrics['total_fees']:.2f} | Funding: ${metrics['total_funding']:.2f} | Slippage: ${metrics['total_slippage']:.2f}")

    return results_by_pair

if __name__ == "__main__":
    run_multi_pair_backtest()
