import ccxt
import pandas as pd
from typing import Dict, Any, Optional

class ExchangeService:
    def __init__(self, settings: Dict[str, Any]):
        self.settings = settings
        self.is_paper = (settings.get("mode", "paper").lower() == "paper")
        self.market_type = settings.get("market_type", "future").lower() # "future" ou "spot"
        self.leverage = int(settings.get("leverage", 10))
        
        self.paper_balance = {
            "USD": 1000.0,
            "CRYPTO": 0.0
        }

        api_key = settings.get("api_key", "").strip()
        api_secret = settings.get("api_secret", "").strip()

        exchange_params = {
            "enableRateLimit": True,
            "options": {
                "defaultType": "future" if self.market_type == "future" else "spot"
            }
        }
        if api_key and api_secret:
            exchange_params["apiKey"] = api_key
            exchange_params["secret"] = api_secret

        self.exchange = ccxt.binance(exchange_params)

        # Se for modo real de futuros, define a alavancagem
        if not self.is_paper and api_key and api_secret:
            try:
                symbol = settings.get("symbol", "BTC/USDT")
                self.set_leverage(symbol, self.leverage)
            except Exception as e:
                print(f"Erro ao setar alavancagem inicial: {e}")

    def update_settings(self, settings: Dict[str, Any]):
        self.settings = settings
        self.is_paper = (settings.get("mode", "paper").lower() == "paper")
        self.market_type = settings.get("market_type", "future").lower()
        self.leverage = int(settings.get("leverage", 10))

        api_key = settings.get("api_key", "").strip()
        api_secret = settings.get("api_secret", "").strip()
        if api_key and api_secret:
            self.exchange.apiKey = api_key
            self.exchange.secret = api_secret

        self.exchange.options["defaultType"] = "future" if self.market_type == "future" else "spot"

        if not self.is_paper and api_key and api_secret:
            try:
                symbol = settings.get("symbol", "BTC/USDT")
                self.set_leverage(symbol, self.leverage)
            except Exception as e:
                print(f"Erro ao atualizar alavancagem: {e}")

    def set_leverage(self, symbol: str, leverage: int):
        """Configura a alavancagem no Binance Futuros."""
        try:
            # Binance futuros usa símbolos como BTC/USDT:USDT ou BTC/USDT dependendo do método
            clean_symbol = symbol.split(":")[0]
            return self.exchange.set_leverage(leverage, clean_symbol)
        except Exception as e:
            print(f"Erro ao ajustar alavancagem na Binance: {e}")
            return None

    def fetch_ohlcv(self, symbol: Optional[str] = None, timeframe: Optional[str] = None, limit: int = 200) -> pd.DataFrame:
        """Busca velas (OHLCV) históricas da Binance (Spot ou Futuros)."""
        symbol = symbol or self.settings.get("symbol", "BTC/USDT")
        timeframe = timeframe or self.settings.get("timeframe", "15m")

        raw_ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
        df = pd.DataFrame(raw_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df

    def fetch_ticker(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Busca a cotação em tempo real com variação e volume."""
        symbol = symbol or self.settings.get("symbol", "BTC/USDT")
        ticker = self.exchange.fetch_ticker(symbol)
        return {
            "symbol": symbol,
            "last": ticker.get("last"),
            "high": ticker.get("high"),
            "low": ticker.get("low"),
            "percentage": ticker.get("percentage"), # variação 24h em %
            "baseVolume": ticker.get("baseVolume"),
            "quoteVolume": ticker.get("quoteVolume")
        }

    def execute_buy(self, symbol: str, margin_usd: float, current_price: float) -> Dict[str, Any]:
        """
        Executa entrada em LONG (compra alavancada).
        margin_usd: margem usada (ex: 50 USD)
        alavancagem: multiplica o poder de compra (ex: 50 USD * 10x = 500 USD de contrato)
        """
        total_position_usd = margin_usd * self.leverage
        crypto_amount = total_position_usd / current_price

        if self.is_paper:
            if self.paper_balance["USD"] < margin_usd:
                raise ValueError(f"Margem simulada insuficiente: ${self.paper_balance['USD']:.2f} < ${margin_usd:.2f}")

            self.paper_balance["USD"] -= margin_usd
            self.paper_balance["CRYPTO"] += crypto_amount
            return {
                "order_id": "PAPER_FUT_BUY_" + str(int(pd.Timestamp.now().timestamp())),
                "symbol": symbol,
                "side": "buy",
                "price": current_price,
                "margin_usd": margin_usd,
                "leverage": self.leverage,
                "position_usd": total_position_usd,
                "amount": crypto_amount,
                "paper": True
            }
        else:
            # Modo Binance Futuros Real
            try:
                self.set_leverage(symbol, self.leverage)
            except Exception:
                pass
            order = self.exchange.create_market_buy_order(symbol, crypto_amount)
            return order

    def execute_sell(self, symbol: str, crypto_amount: float, current_price: float, margin_usd: float, entry_price: float) -> Dict[str, Any]:
        """
        Executa fechamento de posição em LONG (venda de fechamento).
        Retorna a margem inicial + lucro/prejuízo alavancado.
        """
        pnl_usd = (current_price - entry_price) * crypto_amount

        if self.is_paper:
            returned_usd = margin_usd + pnl_usd
            self.paper_balance["USD"] = max(0.0, self.paper_balance["USD"] + returned_usd)
            self.paper_balance["CRYPTO"] = max(0.0, self.paper_balance["CRYPTO"] - crypto_amount)
            return {
                "order_id": "PAPER_FUT_SELL_" + str(int(pd.Timestamp.now().timestamp())),
                "symbol": symbol,
                "side": "sell",
                "price": current_price,
                "amount": crypto_amount,
                "margin_returned": returned_usd,
                "pnl_usd": pnl_usd,
                "paper": True
            }
        else:
            order = self.exchange.create_market_sell_order(symbol, crypto_amount, {"reduceOnly": True})
            return order

    def get_balance(self) -> Dict[str, Any]:
        """Retorna o saldo."""
        if self.is_paper:
            return self.paper_balance.copy()
        else:
            try:
                bal = self.exchange.fetch_balance()
                return bal
            except Exception as e:
                return {"error": str(e)}
