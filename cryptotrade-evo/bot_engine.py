import time
import json
import os
import threading
from datetime import datetime
from typing import Dict, Any, List

from indicators import attach_technical_indicators
from strategy import SmartStrategy
from risk_manager import RiskManager
from exchange import ExchangeService

SETTINGS_FILE = os.path.join(os.path.dirname(__file__), "settings.json")
HISTORY_FILE = os.path.join(os.path.dirname(__file__), "trade_history.json")

class BotEngine:
    def __init__(self):
        self.settings = self.load_settings()
        self.exchange = ExchangeService(self.settings)
        self.strategy = SmartStrategy(self.settings)
        self.risk_manager = RiskManager(self.settings.get("risk_management", {}))

        self.is_running = False
        self._thread = None
        self._stop_event = threading.Event()

        self.state: Dict[str, Any] = {
            "status": "STOPPED",
            "symbol": self.settings.get("symbol", "BTC/USDT"),
            "timeframe": self.settings.get("timeframe", "15m"),
            "mode": self.settings.get("mode", "paper"),
            "market_type": self.settings.get("market_type", "future"),
            "leverage": self.settings.get("leverage", 10),
            "current_price": 0.0,
            "price_change_24h": 0.0,
            "trend": "AGUARDANDO DADOS",
            "trend_score": 50,
            "active_mas": [],
            "fib_levels": {},
            "bollinger": {},
            "position": None,
            "balance": {"USD": 1000.0, "CRYPTO": 0.0},
            "last_signal": "HOLD",
            "last_reason": "Iniciando...",
            "last_updated": ""
        }

        self.last_trigger_id = None
        self._mtf_cache: Dict[Any, Any] = {}
        self.logs: List[Dict[str, str]] = []
        self.trade_history: List[Dict[str, Any]] = self.load_trade_history()

    def log(self, message: str, level: str = "INFO"):
        now_str = datetime.now().strftime("%H:%M:%S")
        entry = {"time": now_str, "message": message, "level": level}
        self.logs.insert(0, entry)
        if len(self.logs) > 100:
            self.logs.pop()
        print(f"[{now_str}] [{level}] {message}")

    def load_settings(self) -> Dict[str, Any]:
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Erro ao carregar settings.json: {e}")
        return {
            "symbol": "BTC/USDT",
            "timeframe": "15m",
            "mode": "paper",
            "market_type": "future",
            "leverage": 10,
            "risk_management": {
                "position_size_usd": 50.0,
                "stop_loss_pct": 1.5,
                "take_profit_pct": 3.0,
                "trailing_stop_enabled": true,
                "trailing_stop_activation_pct": 1.5,
                "trailing_stop_callback_pct": 0.7
            }
        }

    def save_settings(self, new_settings: Dict[str, Any]):
        self.settings = new_settings
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(new_settings, f, indent=2, ensure_ascii=False)

        self.exchange.update_settings(new_settings)
        self.strategy.update_settings(new_settings)
        self.risk_manager.update_config(new_settings.get("risk_management", {}))
        self.state["symbol"] = new_settings.get("symbol", "BTC/USDT")
        self.state["timeframe"] = new_settings.get("timeframe", "15m")
        self.state["mode"] = new_settings.get("mode", "paper")
        self.state["market_type"] = new_settings.get("market_type", "future")
        self.state["leverage"] = int(new_settings.get("leverage", 10))
        self.log(f"Configurações salvas: {self.state['symbol']} | Alavancagem: {self.state['leverage']}x", "SUCCESS")

    def load_trade_history(self) -> List[Dict[str, Any]]:
        """Carrega o histórico permanente de trades do disco."""
        if os.path.exists(HISTORY_FILE):
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Erro ao carregar trade_history.json: {e}")
        return []

    def save_trade_history(self):
        """Salva o histórico de trades permanentemente em JSON."""
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.trade_history, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Erro ao salvar trade_history.json: {e}")

    def add_trade_record(self, record: Dict[str, Any]):
        self.trade_history.insert(0, record)
        if len(self.trade_history) > 200:
            self.trade_history.pop()
        self.save_trade_history()

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self.state["status"] = "RUNNING"
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.log(f"Robô iniciado no par {self.settings.get('symbol')} ({self.state.get('leverage')}x Futuros) [{self.settings.get('timeframe')}]", "SUCCESS")

    def stop(self):
        if not self.is_running:
            return
        self.is_running = False
        self.state["status"] = "STOPPED"
        self._stop_event.set()
        self.log("Robô pausado pelo usuário.", "WARNING")

    def close_current_position_market(self):
        if not self.risk_manager.has_position():
            self.log("Nenhuma posição aberta para fechar.", "WARNING")
            return {"success": False, "message": "Nenhuma posição aberta"}

        pos = self.risk_manager.close_position()
        curr_price = self.state["current_price"]
        symbol = self.settings.get("symbol", "BTC/USDT")
        margin_usd = float(pos.get("margin_usd", pos.get("cost_usd", 50.0)))
        entry_price = float(pos.get("entry_price", curr_price))
        amount = float(pos.get("amount", 0.0))

        try:
            self.exchange.execute_sell(symbol, amount, curr_price, margin_usd, entry_price)
            pnl_usd = (curr_price - entry_price) * amount
            pnl_pct = ((curr_price - entry_price) / entry_price) * 100.0 * float(pos.get("leverage", 1))

            trade_record = {
                "id": f"TR_{int(time.time())}",
                "type": "FECHAMENTO MANUAL",
                "symbol": symbol,
                "side": "LONG",
                "leverage": pos.get("leverage", self.state.get("leverage", 10)),
                "entry_price": entry_price,
                "exit_price": curr_price,
                "margin_usd": round(margin_usd, 2),
                "amount": amount,
                "pnl_usd": round(pnl_usd, 2),
                "pnl_pct": round(pnl_pct, 2),
                "opened_at": pos.get("opened_at", ""),
                "closed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            self.add_trade_record(trade_record)
            self.state["position"] = None
            self.state["balance"] = self.exchange.get_balance()
            self.log(f"Posição fechada a mercado em ${curr_price:.2f} | PnL: {pnl_usd:+.2f} USD ({pnl_pct:+.2f}%)", "SUCCESS")
            return {"success": True, "trade": trade_record}
        except Exception as e:
            self.log(f"Erro ao fechar posição: {str(e)}", "ERROR")
            return {"success": False, "message": str(e)}

    def compute_mtf(self, df_main, symbol: str, timeframe: str) -> Dict[str, Any]:
        """Lê cada tempo gráfico selecionado (estrutura + médias + volume), com cache por TTL."""
        from analysis import analyze_timeframe
        order = ["1d", "4h", "1h", "30m", "15m", "5m", "3m", "1m"]
        ttl = {"1d": 300, "4h": 120, "1h": 60, "30m": 45, "15m": 30, "5m": 15, "3m": 10, "1m": 8}
        wanted = {timeframe, *(self.settings.get("mtf_timeframes") or ["1d", "4h", "1h"])}
        sig = str(self.settings.get("moving_averages")) + str(self.settings.get("bollinger_bands"))
        result: Dict[str, Any] = {}
        for tf in sorted(wanted, key=lambda t: order.index(t) if t in order else 99):
            if tf == timeframe:
                d = df_main
            else:
                key = (symbol, tf, sig)
                cached = self._mtf_cache.get(key)
                now = time.time()
                if cached and now - cached[0] < ttl.get(tf, 30):
                    d = cached[1]
                else:
                    try:
                        d = attach_technical_indicators(self.exchange.fetch_ohlcv(symbol=symbol, timeframe=tf, limit=200), self.settings)
                        self._mtf_cache[key] = (now, d)
                    except Exception as e:
                        d = cached[1] if cached else None
                        self.log(f"Falha ao ler {tf}: {e}", "WARNING")
            if d is None or len(d) < 30:
                continue
            a = analyze_timeframe(tf, d, self.settings)
            a["selected"] = (tf == timeframe)
            result[tf] = a
        return result

    def refresh_market_data(self):
        """Atualiza a cotação e indicadores mesmo com o robô pausado para exibir na interface."""
        try:
            symbol = self.settings.get("symbol", "BTC/USDT")
            timeframe = self.settings.get("timeframe", "15m")

            df = self.exchange.fetch_ohlcv(symbol=symbol, timeframe=timeframe, limit=200)
            df = attach_technical_indicators(df, self.settings)

            ticker = self.exchange.fetch_ticker(symbol)
            curr_price = float(ticker.get("last") or df.iloc[-1]['close'])
            change_24h = float(ticker.get("percentage") or 0.0)

            mtf = self.compute_mtf(df, symbol, timeframe)
            signal, meta = self.strategy.evaluate(df, mtf)

            self.state.update({
                "current_price": curr_price,
                "price_change_24h": round(change_24h, 2),
                "trend": meta.get("trend", "NEUTRA"),
                "trend_score": meta.get("trend_score", 50),
                "active_mas": meta.get("active_mas", []),
                "fib_levels": meta.get("fib_levels", {}),
                "bollinger": {
                    "upper": meta.get("bb_upper"),
                    "middle": meta.get("bb_middle"),
                    "lower": meta.get("bb_lower")
                },
                "mtf": list(mtf.values()),
                "checklist": meta.get("checklist", []),
                "last_signal": signal,
                "last_reason": meta.get("reason", ""),
                "balance": self.exchange.get_balance(),
                "last_updated": datetime.now().strftime("%H:%M:%S")
            })

            # Atualiza dados da posição se estiver em operação
            if self.risk_manager.has_position():
                pos = self.risk_manager.current_position
                lev = float(pos.get("leverage", self.state.get("leverage", 10)))
                raw_pct = ((curr_price - pos['entry_price']) / pos['entry_price']) * 100.0
                pnl_pct = raw_pct * lev
                pnl_usd = (curr_price - pos['entry_price']) * pos['amount']
                pos_display = pos.copy()
                pos_display["current_price"] = curr_price
                pos_display["pnl_pct"] = round(pnl_pct, 2)
                pos_display["pnl_usd"] = round(pnl_usd, 2)
                self.state["position"] = pos_display
            else:
                self.state["position"] = None

            return df, curr_price, signal, meta
        except Exception as e:
            self.log(f"Erro ao buscar dados da Binance: {str(e)}", "ERROR")
            return None, 0.0, "HOLD", {}

    def _loop(self):
        while not self._stop_event.is_set():
            interval = int(self.settings.get("poll_interval_seconds", 15))
            try:
                df, curr_price, signal, meta = self.refresh_market_data()

                if df is not None and curr_price > 0:
                    symbol = self.settings.get("symbol", "BTC/USDT")
                    risk_cfg = self.settings.get("risk_management", {})
                    leverage = int(self.settings.get("leverage", 10))

                    # 1. Se estiver posicionado, monitora Stop Loss, Take Profit e Trailing Stop
                    if self.risk_manager.has_position():
                        exit_trigger = self.risk_manager.check_exit_triggers(curr_price)
                        if exit_trigger:
                            pos = self.risk_manager.close_position()
                            margin_usd = float(pos.get("margin_usd", pos.get("cost_usd", 50.0)))
                            entry_price = float(pos.get("entry_price", curr_price))
                            amount = float(pos.get("amount", 0.0))

                            self.exchange.execute_sell(symbol, amount, curr_price, margin_usd, entry_price)

                            pnl_usd = (curr_price - entry_price) * amount
                            pnl_pct = ((curr_price - entry_price) / entry_price) * 100.0 * float(pos.get("leverage", leverage))

                            trade_record = {
                                "id": f"TR_{int(time.time())}",
                                "type": exit_trigger["trigger"],
                                "symbol": symbol,
                                "side": "LONG",
                                "leverage": pos.get("leverage", leverage),
                                "entry_price": entry_price,
                                "exit_price": curr_price,
                                "margin_usd": round(margin_usd, 2),
                                "amount": amount,
                                "pnl_usd": round(pnl_usd, 2),
                                "pnl_pct": round(pnl_pct, 2),
                                "reason": exit_trigger["reason"],
                                "opened_at": pos.get("opened_at", ""),
                                "closed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            }
                            self.add_trade_record(trade_record)
                            self.state["position"] = None
                            self.state["balance"] = self.exchange.get_balance()
                            self.log(f"Saída Futuros: {exit_trigger['reason']} | PnL: ${pnl_usd:+.2f} ({pnl_pct:+.2f}%)", "SUCCESS" if pnl_usd >= 0 else "WARNING")
                            self._stop_event.wait(interval)
                            continue

                    # 2. Se não estiver posicionado e tiver sinal de COMPRA (BUY / LONG)
                    if signal == "BUY" and not self.risk_manager.has_position() and meta.get("trigger_id") != self.last_trigger_id:
                        margin_size = float(risk_cfg.get("position_size_usd", 50.0))
                        order = self.exchange.execute_buy(symbol, margin_size, curr_price)
                        
                        pos_dict = self.risk_manager.open_position(
                            symbol, 
                            curr_price, 
                            order['amount'], 
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            metadata=meta
                        )
                        pos_dict["leverage"] = leverage
                        pos_dict["margin_usd"] = margin_size
                        self.last_trigger_id = meta.get("trigger_id")
                        for item in meta.get("checklist", []):
                            self.risk_manager.add_decision_log("CHECK", f"{'✓' if item['met'] else '✗'} {item['label']}: {item['detail']}")
                        
                        self.state["balance"] = self.exchange.get_balance()
                        self.log(f"FUTUROS LONG ({leverage}x)! {meta.get('breakout_event', meta.get('reason'))} | Margem: ${margin_size:.2f} | Preço: ${curr_price:.2f}", "SUCCESS")

                    # 3. Se estiver posicionado e tiver sinal de VENDA técnica
                    elif signal == "SELL" and self.risk_manager.has_position():
                        pos = self.risk_manager.close_position()
                        margin_usd = float(pos.get("margin_usd", pos.get("cost_usd", 50.0)))
                        entry_price = float(pos.get("entry_price", curr_price))
                        amount = float(pos.get("amount", 0.0))

                        self.exchange.execute_sell(symbol, amount, curr_price, margin_usd, entry_price)

                        pnl_usd = (curr_price - entry_price) * amount
                        pnl_pct = ((curr_price - entry_price) / entry_price) * 100.0 * float(pos.get("leverage", leverage))

                        trade_record = {
                            "id": f"TR_{int(time.time())}",
                            "type": "SELL (Sinal Técnico)",
                            "symbol": symbol,
                            "side": "LONG",
                            "leverage": pos.get("leverage", leverage),
                            "entry_price": entry_price,
                            "exit_price": curr_price,
                            "margin_usd": round(margin_usd, 2),
                            "amount": amount,
                            "pnl_usd": round(pnl_usd, 2),
                            "pnl_pct": round(pnl_pct, 2),
                            "reason": meta.get("reason"),
                            "opened_at": pos.get("opened_at", ""),
                            "closed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        }
                        self.add_trade_record(trade_record)
                        self.state["position"] = None
                        self.state["balance"] = self.exchange.get_balance()
                        self.log(f"Fechamento Técnico Futuros: {meta.get('reason')} | PnL: ${pnl_usd:+.2f} ({pnl_pct:+.2f}%)", "INFO")

            except Exception as e:
                self.log(f"Erro no ciclo do robô: {str(e)}", "ERROR")

            self._stop_event.wait(interval)
