import os
from dotenv import load_dotenv

# Carrega as variáveis do arquivo .env
load_dotenv()

class Config:
    EXCHANGE_ID = os.getenv("EXCHANGE_ID", "binance").lower()
    API_KEY = os.getenv("API_KEY", "")
    API_SECRET = os.getenv("API_SECRET", "")
    
    # Paper Trading (Simulação)
    PAPER_TRADING = os.getenv("PAPER_TRADING", "true").lower() in ("true", "1", "yes")
    INITIAL_PAPER_BALANCE = float(os.getenv("INITIAL_PAPER_BALANCE", "1000.0"))
    
    # Mercado
    SYMBOL = os.getenv("SYMBOL", "BTC/USDT")
    TIMEFRAME = os.getenv("TIMEFRAME", "15m")
    
    # Gestão de Risco
    STOP_LOSS_PCT = float(os.getenv("STOP_LOSS_PCT", "1.5")) / 100.0
    TAKE_PROFIT_PCT = float(os.getenv("TAKE_PROFIT_PCT", "3.0")) / 100.0
    POSITION_SIZE_USD = float(os.getenv("POSITION_SIZE_USD", "100.0"))
    
    # Loop
    POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "30"))

    # Configuração de Indicadores
    EMA_FAST = 9
    EMA_SLOW = 21
    RSI_PERIOD = 14
    RSI_OVERSOLD = 35
    RSI_OVERBOUGHT = 65
    BOLLINGER_PERIOD = 20
    BOLLINGER_STD = 2.0
