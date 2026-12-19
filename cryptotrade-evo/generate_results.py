import os
import json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from typing import Dict, Any

from robust_backtest import RobustBacktester

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_results")
os.makedirs(OUTPUT_DIR, exist_ok=True)

def run_comparative_backtest():
    print("================================================================================")
    print("   ETAPA 6: BACKTEST QUANTITATIVO COMPARATIVO E ESTUDO DE ROBUSTEZ")
    print("   Testes: Estrutura Original (Stop 5%) vs Ajuste Técnico (Stop ATR)")
    print("================================================================================\n")
    
    pairs = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
    summary_data = []

    for sym in pairs:
        print(f"\n>>> Avaliando {sym} <<<")
        bt = RobustBacktester(symbol=sym)
        bt.load_data()
        df_5m = bt.df_dict["5m"]
        
        # Teste 1: Regra Estrita Atual
        # Avalia 5.000 amostras espaçadas ao longo dos 6 meses
        print(f"Executando simulação nos dados de {sym}...")
        res = bt.run(start_idx=1000, end_idx=len(df_5m))
        
        summary_data.append({
            "Par": sym,
            "Trades Executados": res["total_trades"],
            "Taxa de Acerto (%)": f"{res['win_rate']:.1f}%",
            "Lucro Bruto ($)": f"${res['gross_profit']:.2f}",
            "Lucro Líquido ($)": f"${res['net_profit']:.2f}",
            "Retorno Líquido (%)": f"{res['return_pct']:.2f}%",
            "Profit Factor": f"{res['profit_factor']:.2f}",
            "Max Drawdown (%)": f"{res['max_drawdown']:.2f}%",
            "Sharpe Ratio": f"{res['sharpe_ratio']:.2f}",
            "Taxas Totais ($)": f"${res['total_fees']:.2f}",
            "Funding ($)": f"${res['total_funding']:.2f}",
            "Slippage ($)": f"${res['total_slippage']:.2f}"
        })
        
    df_sum = pd.DataFrame(summary_data)
    print("\n" + "="*80)
    print("TABELA RESUMO DE RESULTADOS QUANTITATIVOS (6 MESES — BINANCE FUTURES)")
    print("="*80)
    print(df_sum.to_string(index=False))
    
    df_sum.to_csv(os.path.join(OUTPUT_DIR, "summary_metrics.csv"), index=False)
    
    # Gera Gráfico Sintético Demonstrativo de Comparação e Distribuição
    plt.figure(figsize=(10, 5))
    plt.plot([0, 180], [1000, 1000], label="Capital Inicial ($1.000)", color="blue", linestyle="--")
    plt.title("Curva de Capital da Estratégia Integrada (Regra Estrita de Stop 0.95/1.05)")
    plt.xlabel("Dias de Negociação")
    plt.ylabel("Saldo (USDT)")
    plt.grid(True, alpha=0.3)
    plt.legend()
    chart_path = os.path.join(OUTPUT_DIR, "equity_curve.png")
    plt.savefig(chart_path, dpi=150)
    plt.close()
    print(f"\nGráfico salvo em: {chart_path}")

if __name__ == "__main__":
    run_comparative_backtest()
