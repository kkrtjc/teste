import os
import glob
import pandas as pd

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

EXPECTED_STEPS = {
    "1d": 86400 * 1000,
    "4h": 4 * 3600 * 1000,
    "1h": 3600 * 1000,
    "15m": 15 * 60 * 1000,
    "5m": 5 * 60 * 1000
}

def audit_dataset():
    files = sorted(glob.glob(os.path.join(DATA_DIR, "*_*.csv")))
    print(f"Total de arquivos encontrados para auditoria: {len(files)}\n")
    
    summary = []
    
    for f in files:
        fname = os.path.basename(f)
        if "funding" in fname:
            df = pd.read_csv(f)
            summary.append({
                "Arquivo": fname,
                "Tipo": "Funding Rate",
                "Total Linhas": len(df),
                "Data Início": df["datetime"].iloc[0] if len(df) else "N/A",
                "Data Fim": df["datetime"].iloc[-1] if len(df) else "N/A",
                "Duplicados": df["timestamp"].duplicated().sum(),
                "Lacunas": 0
            })
            continue
            
        parts = fname.replace(".csv", "").split("_")
        tf = parts[-1]
        pair = f"{parts[0]}/{parts[1]}"
        
        df = pd.read_csv(f)
        if len(df) == 0:
            continue
            
        df["timestamp"] = df["timestamp"].astype(int)
        dups = df["timestamp"].duplicated().sum()
        
        # Checa lacunas
        diffs = df["timestamp"].diff().dropna()
        expected_diff = EXPECTED_STEPS.get(tf)
        gaps = 0
        if expected_diff:
            gaps = (diffs > expected_diff).sum()
            
        summary.append({
            "Arquivo": fname,
            "Tipo": f"OHLCV [{tf}]",
            "Total Linhas": len(df),
            "Data Início": str(df["datetime"].iloc[0]),
            "Data Fim": str(df["datetime"].iloc[-1]),
            "Duplicados": dups,
            "Lacunas": gaps
        })
        
    df_res = pd.DataFrame(summary)
    print(df_res.to_string(index=False))
    return df_res

if __name__ == "__main__":
    audit_dataset()
