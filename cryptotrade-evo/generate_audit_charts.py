import os
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CSV_RECON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_etapa_7", "reconstructed_trades.csv")
CHART_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_etapa_7", "charts")
os.makedirs(CHART_DIR, exist_ok=True)

def plot_case(trade_row, case_name: str):
    sym = trade_row["symbol"]
    side = trade_row["side"]
    entry_time = pd.to_datetime(trade_row["entry_time"])
    entry_price = float(trade_row["entry_price"])
    exit_price = float(trade_row["exit_price"])
    pnl = float(trade_row["pnl_net"])
    clean_sym = sym.replace("/", "_")
    
    # Carrega dados
    df_5m = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_5m.csv"))
    df_15m = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_15m.csv"))
    df_1h = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_1h.csv"))
    df_4h = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_4h.csv"))
    df_1d = pd.read_csv(os.path.join(DATA_DIR, f"{clean_sym}_1d.csv"))
    
    for df in [df_5m, df_15m, df_1h, df_4h, df_1d]:
        df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        
    i_entry = df_5m[df_5m["datetime"] == entry_time].index[0]
    t_closed = df_5m.iloc[i_entry - 1]["timestamp"]
    
    # Recortes
    s_5m = df_5m.iloc[max(0, i_entry - 40):min(len(df_5m), i_entry + 25)]
    s_15m = df_15m[df_15m["timestamp"] <= t_closed].iloc[-40:]
    s_1h = df_1h[df_1h["timestamp"] <= t_closed].iloc[-40:]
    s_4h = df_4h[df_4h["timestamp"] <= t_closed].iloc[-40:]
    s_1d = df_1d[df_1d["timestamp"] <= t_closed].iloc[-40:]
    
    fig, axes = plt.subplots(5, 1, figsize=(12, 16), sharex=False)
    fig.suptitle(f"Reconstrução Multi-Timeframe: Trade #{trade_row['id']} [{sym} {side}] - {case_name}\nPnL Líquido: ${pnl:.2f} | 1D: {trade_row['tr_1d']} | 4H: {trade_row['tr_4h']} | 1H: {trade_row['tr_1h']} | 15m: {trade_row['tr_15m']}", fontsize=12)
    
    # 1D
    axes[0].plot(s_1d["datetime"], s_1d["close"], color="purple", label=f"1D (Trend: {trade_row['tr_1d']})")
    axes[0].set_title("1D — Macro Tendência")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper left")
    
    # 4H
    axes[1].plot(s_4h["datetime"], s_4h["close"], color="blue", label=f"4H (Trend: {trade_row['tr_4h']})")
    axes[1].set_title("4H — Confirmação Macro")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="upper left")
    
    # 1H
    axes[2].plot(s_1h["datetime"], s_1h["close"], color="teal", label=f"1H (Trend: {trade_row['tr_1h']})")
    axes[2].set_title("1H — Contexto Intermediário")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="upper left")
    
    # 15m
    axes[3].plot(s_15m["datetime"], s_15m["close"], color="orange", label=f"15m (Trend: {trade_row['tr_15m']})")
    axes[3].set_title("15m — Confirmação Operacional")
    axes[3].grid(True, alpha=0.3)
    axes[3].legend(loc="upper left")
    
    # 5m Gatilho
    axes[4].plot(s_5m["datetime"], s_5m["close"], color="black", label="5m Close")
    axes[4].axvline(entry_time, color="green" if side == "LONG" else "red", linestyle="--", label=f"Entrada {side} (${entry_price:,.2f})")
    axes[4].scatter([entry_time], [entry_price], color="green" if side == "LONG" else "red", s=80, zorder=5)
    axes[4].set_title(f"5m — Gatilho Operacional (Entrada: ${entry_price:,.2f} -> Saída: ${exit_price:,.2f})")
    axes[4].grid(True, alpha=0.3)
    axes[4].legend(loc="upper left")
    
    plt.tight_layout()
    file_path = os.path.join(CHART_DIR, f"{case_name}_trade_{trade_row['id']}.png")
    plt.savefig(file_path, dpi=120)
    plt.close()
    print(f"Salvo: {file_path}")

def generate_all_case_charts():
    df = pd.read_csv(CSV_RECON)
    
    # Exemplos representativos solicitados:
    # 1. 3 LONG perdedores em macro BAIXA
    long_loss_down = df[(df["side"] == "LONG") & (df["pnl_net"] < 0) & (df["tr_1d"] == "BAIXA")].head(3)
    for i, (_, row) in enumerate(long_loss_down.iterrows()):
        plot_case(row, f"LONG_loss_macro_baixa_{i+1}")
        
    # 2. 3 LONG perdedores em macro ALTA
    long_loss_up = df[(df["side"] == "LONG") & (df["pnl_net"] < 0) & (df["tr_1d"] == "ALTA")].head(3)
    for i, (_, row) in enumerate(long_loss_up.iterrows()):
        plot_case(row, f"LONG_loss_macro_alta_{i+1}")
        
    # 3. 3 LONG perdedores em LATERAL ou CONFLITO
    long_loss_lat = df[(df["side"] == "LONG") & (df["pnl_net"] < 0) & (df["category"] == "D_LATERALIZACAO")].head(3)
    for i, (_, row) in enumerate(long_loss_lat.iterrows()):
        plot_case(row, f"LONG_loss_lateral_{i+1}")
        
    # 4. 3 SHORT com resultado positivo
    short_wins = df[(df["side"] == "SHORT") & (df["pnl_net"] > 0)].head(3)
    for i, (_, row) in enumerate(short_wins.iterrows()):
        plot_case(row, f"SHORT_win_positivo_{i+1}")
        
    # 5. LONG vencedor para comparacao
    long_wins = df[(df["side"] == "LONG") & (df["pnl_net"] > 0)].head(2)
    for i, (_, row) in enumerate(long_wins.iterrows()):
        plot_case(row, f"LONG_win_comparacao_{i+1}")

if __name__ == "__main__":
    generate_all_case_charts()
