import os
import sys
import time
import ccxt
import pandas as pd
from datetime import datetime, timezone

# Diretório base
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)

SYMBOLS = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
TIMEFRAMES = ["1d", "4h", "1h", "15m", "5m"]

# 6 meses em milissegundos (~180 dias)
# 180 dias * 24 horas * 3600 segundos * 1000 ms
DAYS = 180
NOW_MS = int(time.time() * 1000)
START_MS = NOW_MS - (DAYS * 24 * 3600 * 1000)

TF_MS = {
    "1d": 86400 * 1000,
    "4h": 4 * 3600 * 1000,
    "1h": 3600 * 1000,
    "15m": 15 * 60 * 1000,
    "5m": 5 * 60 * 1000
}

def fetch_history(symbol: str, timeframe: str):
    ex = ccxt.binance({
        "options": {"defaultType": "future"},
        "enableRateLimit": True
    })
    
    clean_sym = symbol.replace("/", "_")
    csv_file = os.path.join(DATA_DIR, f"{clean_sym}_{timeframe}.csv")
    
    if os.path.exists(csv_file):
        df_existing = pd.read_csv(csv_file)
        if len(df_existing) > 100:
            print(f"[CACHE] {symbol} {timeframe} já existe com {len(df_existing)} candles.")
            return df_existing

    print(f"[BAIXANDO] {symbol} [{timeframe}] dos últimos {DAYS} dias...")
    
    since = START_MS
    all_ohlcv = []
    step_ms = TF_MS[timeframe] * 1000 # limite max por chamada na Binance é 1000 ou 1500
    
    while since < NOW_MS:
        try:
            ohlcv = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=1000)
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            
            last_ts = ohlcv[-1][0]
            if last_ts == since:
                break
            since = last_ts + TF_MS[timeframe]
            
            # Rate limit cordial
            time.sleep(ex.rateLimit / 1000.0)
        except Exception as e:
            print(f"Erro ao baixar {symbol} {timeframe} em {since}: {e}")
            time.sleep(2)
            
    if not all_ohlcv:
        print(f"[ERRO] Nenhum dado obtido para {symbol} {timeframe}")
        return pd.DataFrame()
        
    df = pd.DataFrame(all_ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df.drop_duplicates(subset=["timestamp"], inplace=True)
    df.sort_values(by="timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    
    # Salva em CSV
    df.to_csv(csv_file, index=False)
    print(f"[OK] {symbol} {timeframe}: {len(df)} candles salvos em {csv_file}")
    return df

def fetch_funding_history(symbol: str):
    ex = ccxt.binance({
        "options": {"defaultType": "future"},
        "enableRateLimit": True
    })
    clean_sym = symbol.replace("/", "_")
    csv_file = os.path.join(DATA_DIR, f"{clean_sym}_funding.csv")
    
    if os.path.exists(csv_file):
        df_existing = pd.read_csv(csv_file)
        if len(df_existing) > 50:
            print(f"[CACHE] Funding para {symbol} já existe com {len(df_existing)} registros.")
            return df_existing
            
    unified_sym = f"{symbol}:USDT"
    print(f"[BAIXANDO] Histórico de Funding para {unified_sym}...")
    since = START_MS
    all_funding = []
    
    while since < NOW_MS:
        try:
            records = ex.fetch_funding_rate_history(unified_sym, since=since, limit=1000)
            if not records:
                break
            all_funding.extend(records)
            last_ts = records[-1]["timestamp"]
            if last_ts == since:
                break
            since = last_ts + (8 * 3600 * 1000)
            time.sleep(ex.rateLimit / 1000.0)
        except Exception as e:
            print(f"Erro ao baixar funding para {symbol}: {e}")
            break
            
    if all_funding:
        clean_rows = []
        for r in all_funding:
            clean_rows.append({
                "timestamp": r["timestamp"],
                "datetime": r["datetime"],
                "fundingRate": r["fundingRate"]
            })
        df_fund = pd.DataFrame(clean_rows)
        df_fund.drop_duplicates(subset=["timestamp"], inplace=True)
        df_fund.sort_values(by="timestamp", inplace=True)
        df_fund.to_csv(csv_file, index=False)
        print(f"[OK] Funding {symbol}: {len(df_fund)} registros salvos.")
        return df_fund
    return pd.DataFrame()

if __name__ == "__main__":
    print(f"Iniciando download histórico de 6 meses ({DAYS} dias) para os pares: {SYMBOLS}")
    for sym in SYMBOLS:
        fetch_funding_history(sym)
        for tf in TIMEFRAMES:
            fetch_history(sym, tf)
    print("\nDownload de dados históricos concluído com sucesso!")
