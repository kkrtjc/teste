import os
import json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from typing import Dict, Any

from robust_backtest import RobustBacktester

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_results_new_stop")
os.makedirs(OUTPUT_DIR, exist_ok=True)

PAIRS = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]

def run_evaluation():
    print("================================================================================")
    print("   ETAPA 6: BACKTEST QUANTITATIVO COM NOVA REGRA DE STOP INICIAL")
    print("   Regra: Stop Loss na MÍNIMA (LONG) ou MÁXIMA (SHORT) do Candle do Pivô")
    print("   Pares: BTC, ETH, BNB, SOL | Período: 6 meses (Binance Futures USDT-M)")
    print("================================================================================\n")
    
    all_results = {}
    detailed_trades = []
    summary_by_pair = []
    
    for sym in PAIRS:
        print(f"\n=======================================================")
        print(f"   SIMULANDO: {sym}")
        print(f"=======================================================")
        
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
        
        total_len = len(bt.df_dict["5m"])
        metrics = bt.run(start_idx=1000, end_idx=total_len)
        all_results[sym] = metrics
        
        if not metrics["df_trades"].empty:
            detailed_trades.append(metrics["df_trades"])
            
        summary_by_pair.append({
            "Par": sym,
            "Trades": metrics["total_trades"],
            "Wins": metrics["wins"],
            "Losses": metrics["losses"],
            "Win Rate (%)": f"{metrics['win_rate']:.1f}%",
            "Lucro Líquido ($)": f"${metrics['net_profit']:.2f}",
            "Retorno (%)": f"{metrics['return_pct']:.2f}%",
            "Profit Factor": f"{metrics['profit_factor']:.2f}",
            "Expectancy ($)": f"${metrics['expectancy']:.2f}",
            "Max Drawdown (%)": f"{metrics['max_drawdown']:.2f}%",
            "Sharpe Ratio": f"{metrics['sharpe_ratio']:.2f}",
            "Taxas ($)": f"${metrics['total_fees']:.2f}",
            "Funding ($)": f"${metrics['total_funding']:.2f}",
            "Slippage ($)": f"${metrics['total_slippage']:.2f}"
        })
        
        print(f"Resultado {sym}: {metrics['total_trades']} trades | Net PnL: ${metrics['net_profit']:.2f} | WinRate: {metrics['win_rate']:.1f}% | DD: {metrics['max_drawdown']:.2f}%")

    df_summary = pd.DataFrame(summary_by_pair)
    print("\n" + "="*80)
    print("RESUMO CONSOLIDADO POR PAR (6 MESES)")
    print("="*80)
    print(df_summary.to_string(index=False))
    df_summary.to_csv(os.path.join(OUTPUT_DIR, "summary_by_pair.csv"), index=False)
    
    # Consolida todos os trades
    df_all_trades = pd.concat(detailed_trades, ignore_index=True) if detailed_trades else pd.DataFrame()
    if not df_all_trades.empty:
        df_all_trades.to_csv(os.path.join(OUTPUT_DIR, "all_trades_new_stop.csv"), index=False)
        
        # Análise por Modalidade e Direção
        print("\n" + "="*80)
        print("DESEMPENHO POR MODALIDADE E DIREÇÃO (TODOS OS PARES)")
        print("="*80)
        group_mode = df_all_trades.groupby(["mode", "side"]).agg(
            trades=("id", "count"),
            pnl_net=("pnl_net", "sum"),
            fees=("fees", "sum"),
            slippage=("slippage", "sum")
        ).reset_index()
        print(group_mode.to_string(index=False))
        group_mode.to_csv(os.path.join(OUTPUT_DIR, "performance_by_mode_side.csv"), index=False)
        
        # Gráfico da Curva de Capital Agregada
        plt.figure(figsize=(12, 6))
        for sym in PAIRS:
            eq = all_results[sym]["df_equity"]
            if not eq.empty:
                plt.plot(eq["datetime"], eq["capital"], label=f"{sym} (Final: ${eq['capital'].iloc[-1]:.2f})")
        plt.title("Evolução do Capital por Par — Nova Regra de Stop Loss na Mínima/Máxima do Pivô", fontsize=12)
        plt.xlabel("Data")
        plt.ylabel("Capital (USDT)")
        plt.grid(True, alpha=0.3)
        plt.legend()
        plt.tight_layout()
        chart_path = os.path.join(OUTPUT_DIR, "equity_curve_comparative.png")
        plt.savefig(chart_path, dpi=150)
        plt.close()
        print(f"\nGráfico da curva de capital salvo em: {chart_path}")
        
    return all_results

if __name__ == "__main__":
    run_evaluation()
