import os
import pandas as pd
import numpy as np

CSV_RECON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_etapa_7", "reconstructed_trades.csv")
OUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_etapa_7", "hypothesis_simulation.csv")

def run_hypothetical_experiments():
    df = pd.read_csv(CSV_RECON)
    
    print("================================================================================")
    print("   EXPERIMENTOS QUANTITATIVOS DE HIPÓTESES DE TENDÊNCIA E HIERARQUIA MTF")
    print("================================================================================")
    
    # 1. Baseline Real (Estratégia Atual)
    base_trades = len(df)
    base_pnl = df["pnl_net"].sum()
    base_fees = df["fees"].sum()
    base_slip = df["slippage"].sum()
    base_wins = (df["result"] == "WIN_TP").sum()
    base_wr = (base_wins / base_trades * 100) if base_trades else 0
    
    # 2. Hipótese 1: Bloquear qualquer LONG quando 1D for BAIXA
    # (Não operar LONG contra a tendência macro de 1D)
    h1_df = df[~((df["side"] == "LONG") & (df["tr_1d"] == "BAIXA"))]
    h1_pnl = h1_df["pnl_net"].sum()
    h1_wr = ((h1_df["result"] == "WIN_TP").sum() / len(h1_df) * 100) if len(h1_df) else 0
    
    # 3. Hipótese 2: Exigir Alinhamento Estrito com a Tendência Principal (1D e 4H)
    # LONG somente se 1D==ALTA ou 4H==ALTA (e nenhum for BAIXA)
    # SHORT somente se 1D==BAIXA ou 4H==BAIXA (e nenhum for ALTA)
    h2_df = df[
        ((df["side"] == "LONG") & (df["tr_1d"] == "ALTA") & (df["tr_4h"] != "BAIXA")) |
        ((df["side"] == "SHORT") & (df["tr_1d"] == "BAIXA") & (df["tr_4h"] != "ALTA"))
    ]
    h2_pnl = h2_df["pnl_net"].sum()
    h2_wr = ((h2_df["result"] == "WIN_TP").sum() / len(h2_df) * 100) if len(h2_df) else 0
    
    # 4. Hipótese 3: Bloquear Operações em Lateralização Indefinida (Macro State == LATERAL_MISTO ou LATERAL_AMBOS)
    h3_df = df[~df["macro_state"].isin(["LATERAL_AMBOS", "LATERAL_MISTO"])]
    h3_pnl = h3_df["pnl_net"].sum()
    h3_wr = ((h3_df["result"] == "WIN_TP").sum() / len(h3_df) * 100) if len(h3_df) else 0

    # 5. Hipótese 4: Filtro de Confirmação Intermediária (1H e 15m)
    # Rejeitar entradas em 5m cujo 1H esteja em direção oposta à entrada
    h4_df = df[
        ((df["side"] == "LONG") & (df["tr_1h"] != "BAIXA")) |
        ((df["side"] == "SHORT") & (df["tr_1h"] != "ALTA"))
    ]
    h4_pnl = h4_df["pnl_net"].sum()
    h4_wr = ((h4_df["result"] == "WIN_TP").sum() / len(h4_df) * 100) if len(h4_df) else 0

    results = [
        {"Cenário": "Baseline (Estratégia Atual)", "Trades": base_trades, "Win Rate": f"{base_wr:.1f}%", "PnL Líquido ($)": f"${base_pnl:.2f}", "Taxas ($)": f"${base_fees:.2f}", "Delta PnL ($)": "$0.00"},
        {"Cenário": "Hipótese 1: Bloquear LONG em 1D=BAIXA", "Trades": len(h1_df), "Win Rate": f"{h1_wr:.1f}%", "PnL Líquido ($)": f"${h1_pnl:.2f}", "Taxas ($)": f"${h1_df['fees'].sum():.2f}", "Delta PnL ($)": f"${h1_pnl - base_pnl:+.2f}"},
        {"Cenário": "Hipótese 2: Alinhamento Estrito Macro 1D/4H", "Trades": len(h2_df), "Win Rate": f"{h2_wr:.1f}%", "PnL Líquido ($)": f"${h2_pnl:.2f}", "Taxas ($)": f"${h2_df['fees'].sum():.2f}", "Delta PnL ($)": f"${h2_pnl - base_pnl:+.2f}"},
        {"Cenário": "Hipótese 3: Bloquear Operações em Lateralização", "Trades": len(h3_df), "Win Rate": f"{h3_wr:.1f}%", "PnL Líquido ($)": f"${h3_pnl:.2f}", "Taxas ($)": f"${h3_df['fees'].sum():.2f}", "Delta PnL ($)": f"${h3_pnl - base_pnl:+.2f}"},
        {"Cenário": "Hipótese 4: Filtro 1H Não Oposto", "Trades": len(h4_df), "Win Rate": f"{h4_wr:.1f}%", "PnL Líquido ($)": f"${h4_pnl:.2f}", "Taxas ($)": f"${h4_df['fees'].sum():.2f}", "Delta PnL ($)": f"${h4_pnl - base_pnl:+.2f}"},
    ]

    df_res = pd.DataFrame(results)
    print(df_res.to_string(index=False))
    df_res.to_csv(OUT_FILE, index=False)
    print(f"\nResultados salvos em: {OUT_FILE}")

if __name__ == "__main__":
    run_hypothetical_experiments()
