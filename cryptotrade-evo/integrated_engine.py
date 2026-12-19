"""
Gerenciador Integrado de Execução — ETAPA 10.
- Coordena ordens convencionais (/fapi/v1/order) e Algo Orders (/fapi/v1/algoOrder)
- Garante separação estrita entre cancelamento de entradas vs proteções
- Kill Switch inteligente: não desprotege posições abertas
- Reconciliação completa com Binance Futures Testnet
- Preserva integralmente a estratégia existente e a trava LIVE_TRADING_LOCKED = True
"""
import time
import ccxt
from typing import Dict, Any, List, Optional, Tuple

from credentials_vault import SecureCredentialsVault
from decimal_filter import DecimalMarketFilterValidator
from unified_idempotency import UnifiedIdempotencyManager
from algo_service import BinanceAlgoExecutionService

LIVE_TRADING_LOCKED = True

class IntegratedExecutionEngine:
    def __init__(self, environment: str = "paper", symbol: str = "BTC/USDT", leverage: int = 10):
        self.set_environment(environment)
        self.symbol = symbol
        self.leverage = min(int(leverage), 15)
        
        self.paper_balance = {"USDT": 1000.0, "used_margin": 0.0}
        self.paper_positions: Dict[str, Any] = {}
        self.paper_orders: Dict[str, Any] = {}
        
        self.validator = DecimalMarketFilterValidator()
        self.idempotency = UnifiedIdempotencyManager()
        self.locked_symbols: Dict[str, str] = {}
        
        self.kill_switch_state = {
            "block_new_entries": False,
            "cancel_pending_entries": False,
            "cancel_protection_orders": False,
            "close_all_positions": False
        }
        
        self.exchange: Optional[ccxt.binance] = None
        self._init_exchange()
        self.algo_service = BinanceAlgoExecutionService(self.exchange, self.environment)

    def set_environment(self, environment: str):
        env = environment.lower().strip()
        if env in ["paper", "paper_trading"]:
            self.environment = "paper"
        elif env in ["testnet", "binance_testnet"]:
            self.environment = "testnet"
        elif env in ["live", "binance_live", "real"]:
            if LIVE_TRADING_LOCKED:
                raise PermissionError("EXECUÇÃO REAL BLOQUEADA: Trava mestre ativa.")
            self.environment = "live"
        else:
            raise ValueError(f"Ambiente desconhecido: {environment}")

    def _init_exchange(self):
        params: Dict[str, Any] = {
            "enableRateLimit": True,
            "options": {
                "defaultType": "future",
                "adjustForTimeDifference": True
            }
        }
        if self.environment == "testnet":
            params["urls"] = {
                "api": {
                    "fapiPublic": "https://testnet.binancefuture.com/fapi/v1",
                    "fapiPrivate": "https://testnet.binancefuture.com/fapi/v1",
                }
            }
            creds = SecureCredentialsVault.get_credentials("testnet")
            if creds:
                params["apiKey"] = creds["api_key"]
                params["secret"] = creds["api_secret"]
        elif self.environment == "live":
            if LIVE_TRADING_LOCKED:
                raise PermissionError("EXECUÇÃO REAL BLOQUEADA.")
            creds = SecureCredentialsVault.get_credentials("live")
            if creds:
                params["apiKey"] = creds["api_key"]
                params["secret"] = creds["api_secret"]

        self.exchange = ccxt.binance(params)
        self.refresh_market_filters()

    def refresh_market_filters(self):
        try:
            if self.exchange:
                markets = self.exchange.load_markets()
                clean_sym = self.symbol.split(":")[0]
                target_sym = f"{clean_sym}:USDT" if f"{clean_sym}:USDT" in markets else clean_sym
                if target_sym in markets:
                    m = markets[target_sym]
                    self.validator.update_market_info(m)
        except Exception as e:
            print(f"[ENGINE] Aviso ao atualizar filtros da Binance: {e}")

    # --- CONSULTAS SEPARADAS ---
    def fetch_open_conventional_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Consulta ordens convencionais abertas (GET /fapi/v1/openOrders)."""
        if self.environment == "paper":
            return [o for o in self.paper_orders.values() if o.get("status") == "NEW"]
        try:
            clean_sym = symbol.split(":")[0] if symbol else None
            return self.exchange.fetch_open_orders(clean_sym)
        except Exception as e:
            print(f"[ENGINE] Erro ao buscar ordens convencionais: {e}")
            return []

    def fetch_open_algo_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Consulta ordens Algo / Condicionais abertas (GET /fapi/v1/openAlgoOrders)."""
        return self.algo_service.fetch_open_algo_orders(symbol)

    # --- CANCELAMENTOS SEPARADOS ---
    def cancel_pending_entry_orders(self, symbol: str) -> Dict[str, Any]:
        """Cancela APENAS ordens convencionais de entrada sem remover proteções."""
        if self.environment == "paper":
            return {"success": True, "message": "Ordens convencionais paper canceladas."}
        try:
            clean_sym = symbol.split(":")[0]
            # Na Binance, cancel_all_orders afeta apenas ordens convencionais do endpoint /fapi/v1/allOpenOrders
            res = self.exchange.cancel_all_orders(clean_sym)
            return {"success": True, "result": res}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def cancel_protection_algo_orders(self, symbol: str) -> Dict[str, Any]:
        """Cancela APENAS ordens Algo de proteção (DELETE /fapi/v1/algoOpenOrders)."""
        return self.algo_service.cancel_all_open_algo_orders(symbol)

    # --- ENVIOS E EXECUÇÃO ---
    def execute_entry(
        self,
        symbol: str,
        direction: str, # "LONG" ou "SHORT"
        amount: float,
        price: float,
        candle_timestamp: int,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Ciclo completo com Idempotência Unificada:
        1. Gera clientOrderId determinístico.
        2. Valida filtros Decimais.
        3. Executa abertura a mercado convencional.
        4. Registra Stop Loss via Algo Order oficial.
        5. Registra Take Profit via Algo Order oficial.
        """
        # Checagem de Trava de Símbolo ou Kill Switch
        if self.kill_switch_state.get("block_new_entries"):
            return {"success": False, "status": "LOCKED", "message": "Kill Switch: Novas entradas bloqueadas."}
        if symbol in self.locked_symbols:
            return {"success": False, "status": "LOCKED", "message": f"Símbolo travado: {self.locked_symbols[symbol]}"}

        client_ord_id = UnifiedIdempotencyManager.generate_conventional_client_id(symbol, direction, candle_timestamp, "ENTRY")

        # 1. Checagem de idempotência convencional
        if self.idempotency.is_order_registered(client_ord_id):
            rec = self.idempotency.get_record(client_ord_id)
            if rec.get("status") in ["FILLED", "FAILED"]:
                return {
                    "success": rec.get("status") == "FILLED",
                    "status": "DUPLICATE_IGNORED",
                    "message": "Ordem já processada previamente.",
                    "order": rec
                }
            # Se estava pendente, consulta na exchange antes de retransmitir
            if self.environment != "paper":
                try:
                    clean_sym = symbol.split(":")[0]
                    ext_order = self.exchange.fetch_order(client_ord_id, clean_sym)
                    if ext_order and ext_order.get("status") in ["closed", "filled"]:
                        self.idempotency.confirm_order(client_ord_id, ext_order["id"], "FILLED", ext_order.get("filled", amount), ext_order.get("average", price))
                        return {"success": True, "status": "FILLED_RECONCILED", "order": ext_order}
                except Exception:
                    pass

        # 2. Validação Decimal
        valid, filt_reason, valid_amount, valid_price = self.validator.validate_order(amount, price)
        if not valid:
            self.idempotency.register_conventional_sent(client_ord_id, symbol, direction, amount, price)
            self.idempotency.fail_order(client_ord_id, filt_reason)
            return {"success": False, "status": "FILTER_REJECTED", "message": filt_reason}

        clean_symbol = symbol.split(":")[0]
        side = "buy" if direction == "LONG" else "sell"

        # Registra envio pendente
        self.idempotency.register_conventional_sent(client_ord_id, clean_symbol, direction, valid_amount, valid_price)

        # 3. Modo Paper Trading
        if self.environment == "paper":
            notional = valid_amount * valid_price
            margin = notional / self.leverage
            avail = self.paper_balance["USDT"] - self.paper_balance["used_margin"]
            if margin > avail:
                self.idempotency.fail_order(client_ord_id, "Margem insuficiente")
                return {"success": False, "status": "INSUFFICIENT_MARGIN", "message": "Margem simulada insuficiente."}

            self.paper_balance["used_margin"] += margin
            order_record = {
                "order_id": f"PAPER_{client_ord_id}",
                "client_order_id": client_ord_id,
                "symbol": clean_symbol,
                "direction": direction,
                "amount": valid_amount,
                "price": valid_price,
                "notional": notional,
                "margin_usd": margin,
                "leverage": self.leverage,
                "status": "FILLED",
                "timestamp": time.time()
            }
            self.paper_positions[clean_symbol] = order_record
            self.idempotency.confirm_order(client_ord_id, order_record["order_id"], "FILLED", valid_amount, valid_price)

            # Registra ordens Algo de proteção no paper
            sl_res = None
            tp_res = None
            if stop_loss_price:
                sl_cid = UnifiedIdempotencyManager.generate_algo_client_id(clean_symbol, direction, candle_timestamp, "SL")
                sl_side = "SELL" if direction == "LONG" else "BUY"
                sl_res = self.algo_service.create_algo_protection(clean_symbol, sl_side, "STOP_MARKET", stop_loss_price, valid_amount, sl_cid, self.validator)
            if take_profit_price:
                tp_cid = UnifiedIdempotencyManager.generate_algo_client_id(clean_symbol, direction, candle_timestamp, "TP")
                tp_side = "SELL" if direction == "LONG" else "BUY"
                tp_res = self.algo_service.create_algo_protection(clean_symbol, tp_side, "TAKE_PROFIT_MARKET", take_profit_price, valid_amount, tp_cid, self.validator)

            return {
                "success": True,
                "status": "FILLED",
                "order": order_record,
                "stop_loss_algo": sl_res,
                "take_profit_algo": tp_res
            }

        # 4. Modo Binance Testnet ou Live
        if self.environment == "live" and LIVE_TRADING_LOCKED:
            raise PermissionError("Execução real permanentemente travada.")

        try:
            try:
                self.exchange.set_leverage(self.leverage, clean_symbol)
            except Exception:
                pass

            # Abertura a mercado convencional
            raw_order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=valid_amount,
                params={"newClientOrderId": client_ord_id}
            )

            filled_qty = float(raw_order.get("filled", 0.0) or 0.0)
            avg_price = float(raw_order.get("average", valid_price) or valid_price)
            order_id = str(raw_order.get("id"))
            self.idempotency.confirm_order(client_ord_id, order_id, "FILLED", filled_qty, avg_price)

            # Submissão de Algo Orders oficiais
            sl_side = "SELL" if direction == "LONG" else "BUY"
            sl_res = None
            tp_res = None
            
            if stop_loss_price and filled_qty > 0:
                sl_cid = UnifiedIdempotencyManager.generate_algo_client_id(clean_symbol, direction, candle_timestamp, "SL")
                self.idempotency.register_algo_sent(sl_cid, clean_symbol, direction, filled_qty, stop_loss_price, "STOP_LOSS")
                sl_res = self.algo_service.create_algo_protection(clean_symbol, sl_side, "STOP_MARKET", stop_loss_price, filled_qty, sl_cid, self.validator)
                if sl_res.get("success"):
                    self.idempotency.confirm_order(sl_cid, sl_res.get("algoId"), "NEW")
                else:
                    self.idempotency.fail_order(sl_cid, sl_res.get("error"))

            if take_profit_price and filled_qty > 0:
                tp_cid = UnifiedIdempotencyManager.generate_algo_client_id(clean_symbol, direction, candle_timestamp, "TP")
                self.idempotency.register_algo_sent(tp_cid, clean_symbol, direction, filled_qty, take_profit_price, "TAKE_PROFIT")
                tp_res = self.algo_service.create_algo_protection(clean_symbol, sl_side, "TAKE_PROFIT_MARKET", take_profit_price, filled_qty, tp_cid, self.validator)
                if tp_res.get("success"):
                    self.idempotency.confirm_order(tp_cid, tp_res.get("algoId"), "NEW")
                else:
                    self.idempotency.fail_order(tp_cid, tp_res.get("error"))

            return {
                "success": True,
                "status": "FILLED",
                "order_id": order_id,
                "client_order_id": client_ord_id,
                "filled_amount": filled_qty,
                "average_price": avg_price,
                "stop_loss_algo": sl_res,
                "take_profit_algo": tp_res
            }
        except Exception as e:
            err_msg = str(e)
            self.idempotency.fail_order(client_ord_id, err_msg)
            return {"success": False, "status": "ERROR", "message": err_msg}

    def execute_close(self, symbol: str, direction: str, amount: Optional[float] = None) -> Dict[str, Any]:
        """
        Fechamento seguro de posição com cancelamento posterior de ordens Algo órfãs.
        """
        clean_symbol = symbol.split(":")[0]

        if self.environment == "paper":
            if clean_symbol in self.paper_positions:
                pos = self.paper_positions.pop(clean_symbol)
                self.paper_balance["used_margin"] = max(0.0, self.paper_balance["used_margin"] - pos["margin_usd"])
            self.algo_service.cancel_all_open_algo_orders(clean_symbol)
            return {"success": True, "status": "FILLED", "message": f"Posição paper em {clean_symbol} fechada."}

        try:
            close_amount = amount
            if close_amount is None:
                positions = self.fetch_positions(clean_symbol)
                for p in positions:
                    if p["symbol"] == clean_symbol:
                        close_amount = p["amount"]
                        break

            if not close_amount or close_amount <= 0:
                return {"success": False, "message": f"Nenhuma posição ativa para fechar em {clean_symbol}."}

            side = "sell" if direction == "LONG" else "buy"
            order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=close_amount,
                params={"reduceOnly": True}
            )

            # Após confirmação do fechamento, cancela ordens convencionais e Algo órfãs
            self.cancel_pending_entry_orders(clean_symbol)
            self.cancel_protection_algo_orders(clean_symbol)

            return {
                "success": True,
                "status": "FILLED",
                "order_id": order.get("id"),
                "closed_amount": close_amount,
                "message": f"Posição em {clean_symbol} fechada e proteções canceladas."
            }
        except Exception as e:
            return {"success": False, "status": "ERROR", "message": str(e)}

    def fetch_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.environment == "paper":
            return [pos for sym, pos in self.paper_positions.items() if symbol is None or sym == symbol]

        try:
            if not self.exchange.apiKey:
                return []
            raw_pos = self.exchange.fetch_positions([symbol] if symbol else None)
            active = []
            for p in raw_pos:
                contracts = float(p.get("contracts", 0.0) or 0.0)
                if abs(contracts) > 0.0:
                    side = "LONG" if contracts > 0 else "SHORT"
                    active.append({
                        "symbol": p.get("symbol", "").split(":")[0],
                        "direction": side,
                        "amount": abs(contracts),
                        "entry_price": float(p.get("entryPrice", 0.0) or 0.0),
                        "unrealized_pnl": float(p.get("unrealizedPnl", 0.0) or 0.0),
                        "leverage": int(p.get("leverage", self.leverage) or self.leverage)
                    })
            return active
        except Exception as e:
            print(f"[ENGINE] Erro ao buscar posições: {e}")
            return []

    # --- KILL SWITCH COM SALVAGUARDA INSTITUCIONAL ---
    def set_kill_switch(self, mode: str, enable: bool = True):
        """
        Salvaguarda: Não cancela proteções se houver posição aberta sem substituição.
        """
        if mode == "cancel_protection_orders" and enable:
            positions = self.fetch_positions()
            if positions and not self.kill_switch_state.get("close_all_positions"):
                print("[KILL_SWITCH_GUARD] Alerta: Proteções não foram canceladas porque existem posições ativas abertas!")
                return {"success": False, "message": "Operação bloqueada: existem posições ativas desprotegidas."}

        self.kill_switch_state[mode] = enable
        if mode == "close_all_positions" and enable:
            positions = self.fetch_positions()
            for p in positions:
                self.execute_close(p["symbol"], p["direction"], p["amount"])
        return {"success": True, "mode": mode, "enabled": enable}
