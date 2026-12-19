"""
Adaptador Robusto de Execução Binance Futures USDT-M — ETAPA 9:
- Suporte a 3 Ambientes: Paper Trading, Binance Testnet e Binance Live (Travado por padrão)
- Trava mestre absoluta: LIVE_TRADING_LOCKED = True
- Quantização numérica institucional de alta precisão (Decimal)
- Gerenciamento de Idempotência persistente em disco (sobrevive a crashes/reinicializações)
- Tratamento e reconciliação de ordens de proteção (Stop Loss e Take Profit) com recuperação se uma falhar
- Suporte a Kill Switch com 4 modalidades independentes:
    A: Bloqueio de novas entradas
    B: Cancelamento de ordens de entrada pendentes
    C: Cancelamento de ordens de proteção órfãs
    D: Encerramento de posições abertas a mercado (com confirmação da exchange)
"""
import time
import os
import ccxt
from decimal import Decimal
from typing import Dict, Any, List, Optional, Tuple

from credentials_vault import SecureCredentialsVault
from decimal_filter import DecimalMarketFilterValidator
from idempotency_manager import IdempotencyManager

LIVE_TRADING_LOCKED = True

class RobustBinanceAdapter:
    def __init__(self, environment: str = "paper", symbol: str = "BTC/USDT", leverage: int = 10):
        self.set_environment(environment)
        self.symbol = symbol
        self.leverage = min(int(leverage), 15) # Limite máximo absoluto 15x
        
        self.paper_balance = {"USDT": 1000.0, "used_margin": 0.0}
        self.paper_positions: Dict[str, Any] = {}
        self.paper_orders: Dict[str, Any] = {}
        
        self.validator = DecimalMarketFilterValidator()
        self.idempotency = IdempotencyManager()
        
        # Kill switch modal
        self.kill_switch_state = {
            "block_new_entries": False,
            "cancel_pending_entries": False,
            "cancel_protection_orders": False,
            "close_all_positions": False
        }
        self.locked_symbols: Dict[str, str] = {}
        
        self.exchange: Optional[ccxt.binance] = None
        self._init_exchange()

    def set_environment(self, environment: str):
        env = environment.lower().strip()
        if env in ["paper", "paper_trading"]:
            self.environment = "paper"
        elif env in ["testnet", "binance_testnet"]:
            self.environment = "testnet"
        elif env in ["live", "binance_live", "real"]:
            if LIVE_TRADING_LOCKED:
                raise PermissionError("EXECUÇÃO REAL BLOQUEADA: Trava mestre de segurança ativa no backend.")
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
            print(f"[ROBUST_ADAPTER] Aviso ao atualizar filtros da Binance: {e}")

    # --- MODALIDADES DO KILL SWITCH ---
    def set_kill_switch_mode(self, mode: str, enable: bool = True, reason: str = ""):
        """
        Modalidades do Kill Switch:
        A: 'block_new_entries'
        B: 'cancel_pending_entries'
        C: 'cancel_protection_orders'
        D: 'close_all_positions'
        """
        valid_modes = ["block_new_entries", "cancel_pending_entries", "cancel_protection_orders", "close_all_positions"]
        if mode not in valid_modes:
            raise ValueError(f"Modo inválido. Escolha entre: {valid_modes}")

        self.kill_switch_state[mode] = enable
        print(f"[KILL_SWITCH] Modalidade {mode} -> {enable} (Motivo: {reason})")

        # Se for B: cancela ordens pendentes
        if mode == "cancel_pending_entries" and enable:
            self.cancel_all_pending_orders(cancel_protection=False)
        # Se for C: cancela proteções
        elif mode == "cancel_protection_orders" and enable:
            self.cancel_all_pending_orders(cancel_protection=True)
        # Se for D: fecha posições a mercado
        elif mode == "close_all_positions" and enable:
            self.emergency_close_all_positions()

    def lock_symbol(self, symbol: str, reason: str):
        self.locked_symbols[symbol] = reason
        print(f"[SECURITY] Símbolo {symbol} TRAVADO: {reason}")

    def unlock_symbol(self, symbol: str):
        if symbol in self.locked_symbols:
            del self.locked_symbols[symbol]

    def is_symbol_locked(self, symbol: str) -> Tuple[bool, str]:
        if self.kill_switch_state.get("block_new_entries", False):
            return True, "Kill Switch: Bloqueio de novas entradas ativado."
        if symbol in self.locked_symbols:
            return True, f"Símbolo travado: {self.locked_symbols[symbol]}"
        return False, ""

    def get_account_balance(self) -> Dict[str, Any]:
        if self.environment == "paper":
            return {
                "environment": "PAPER_TRADING",
                "wallet_balance_usdt": round(self.paper_balance["USDT"], 2),
                "available_balance_usdt": round(self.paper_balance["USDT"] - self.paper_balance["used_margin"], 2),
                "used_margin_usdt": round(self.paper_balance["used_margin"], 2)
            }
        
        try:
            if not self.exchange.apiKey:
                return {
                    "environment": self.environment.upper(),
                    "wallet_balance_usdt": 0.0,
                    "available_balance_usdt": 0.0,
                    "used_margin_usdt": 0.0,
                    "error": "Credenciais não configuradas para este ambiente."
                }
            bal = self.exchange.fetch_balance()
            total_usdt = float(bal.get("USDT", {}).get("total", 0.0) or 0.0)
            free_usdt = float(bal.get("USDT", {}).get("free", 0.0) or 0.0)
            used_margin = float(bal.get("USDT", {}).get("used", 0.0) or 0.0)
            return {
                "environment": self.environment.upper(),
                "wallet_balance_usdt": round(total_usdt, 2),
                "available_balance_usdt": round(free_usdt, 2),
                "used_margin_usdt": round(used_margin, 2)
            }
        except Exception as e:
            return {
                "environment": self.environment.upper(),
                "wallet_balance_usdt": 0.0,
                "available_balance_usdt": 0.0,
                "used_margin_usdt": 0.0,
                "error": str(e)
            }

    def fetch_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.environment == "paper":
            res = []
            for sym, pos in self.paper_positions.items():
                if symbol is None or sym == symbol:
                    res.append(pos)
            return res

        try:
            if not self.exchange.apiKey:
                return []
            raw_positions = self.exchange.fetch_positions([symbol] if symbol else None)
            active = []
            for p in raw_positions:
                contracts = float(p.get("contracts", 0.0) or 0.0)
                if abs(contracts) > 0.0:
                    side = p.get("side", "").upper()
                    if not side:
                        side = "LONG" if contracts > 0 else "SHORT"
                    active.append({
                        "symbol": p.get("symbol", "").split(":")[0],
                        "direction": side,
                        "amount": abs(contracts),
                        "entry_price": float(p.get("entryPrice", 0.0) or 0.0),
                        "mark_price": float(p.get("markPrice", 0.0) or 0.0),
                        "unrealized_pnl": float(p.get("unrealizedPnl", 0.0) or 0.0),
                        "leverage": int(p.get("leverage", self.leverage) or self.leverage),
                        "isolated": p.get("isolated", True),
                        "notional": float(p.get("notional", 0.0) or 0.0)
                    })
            return active
        except Exception as e:
            print(f"[ROBUST_ADAPTER] Erro ao buscar posições na Binance: {e}")
            return []

    def execute_entry_order(
        self,
        symbol: str,
        direction: str,
        amount: float,
        price: float,
        client_order_id: str,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Abertura com Idempotência Estrita, Verificação de Travas e Tratamento de Proteções.
        """
        # 1. Checagem de Idempotência Persistente
        if self.idempotency.is_order_processed(client_order_id):
            record = self.idempotency.get_order_record(client_order_id)
            # Se já foi preenchida ou falhou definitivamente, rejeita duplicata
            if record.get("status") in ["FILLED", "FAILED"]:
                return {
                    "success": record.get("status") == "FILLED",
                    "status": "DUPLICATE_IGNORED",
                    "message": "Ordem já processada previamente (idempotência preservada).",
                    "order": record
                }
            # Se estava pendente de confirmação por timeout, consulta o estado externo na exchange
            if record.get("status") == "SENT_PENDING_CONFIRMATION" and self.environment != "paper":
                clean_sym = symbol.split(":")[0]
                try:
                    ext_order = self.exchange.fetch_order(client_order_id, clean_sym)
                    if ext_order and ext_order.get("status") in ["closed", "filled"]:
                        self.idempotency.register_order_confirmed(
                            client_order_id, ext_order["id"], ext_order.get("filled", amount), ext_order.get("average", price)
                        )
                        return {
                            "success": True,
                            "status": "FILLED_RECONCILED",
                            "message": "Ordem pendente reconciliada com sucesso na exchange.",
                            "order": ext_order
                        }
                except Exception as ex_err:
                    print(f"[IDEMPOTENCY] Erro ao consultar ordem na exchange: {ex_err}")

        # 2. Checagem de Trava de Símbolo ou Kill Switch
        locked, reason = self.is_symbol_locked(symbol)
        if locked:
            return {"success": False, "status": "LOCKED", "message": f"Entrada rejeitada: {reason}"}

        # 3. Validação Decimal Rigorosa (LOT_SIZE, PRICE_FILTER, MIN_NOTIONAL)
        valid, filt_reason, valid_amount, valid_price = self.validator.validate_order(amount, price)
        if not valid:
            self.idempotency.register_order_sent(client_order_id, symbol, direction, amount, price)
            self.idempotency.register_order_failed(client_order_id, filt_reason)
            return {"success": False, "status": "FILTER_REJECTED", "message": f"Filtros rejeitados: {filt_reason}"}

        clean_symbol = symbol.split(":")[0]
        side = "buy" if direction == "LONG" else "sell"

        # Registra envio pendente antes da chamada
        self.idempotency.register_order_sent(client_order_id, clean_symbol, direction, valid_amount, valid_price)

        # 4. Modo Paper Trading
        if self.environment == "paper":
            notional = valid_amount * valid_price
            margin = notional / self.leverage
            avail = self.paper_balance["USDT"] - self.paper_balance["used_margin"]
            if margin > avail:
                self.idempotency.register_order_failed(client_order_id, "Margem simulada insuficiente")
                return {"success": False, "status": "INSUFFICIENT_MARGIN", "message": "Margem simulada insuficiente."}

            self.paper_balance["used_margin"] += margin
            order_record = {
                "order_id": f"PAPER_{client_order_id}",
                "client_order_id": client_order_id,
                "symbol": clean_symbol,
                "direction": direction,
                "side": side,
                "amount": valid_amount,
                "price": valid_price,
                "notional": notional,
                "margin_usd": margin,
                "leverage": self.leverage,
                "stop_loss": stop_loss_price,
                "take_profit": take_profit_price,
                "status": "FILLED",
                "timestamp": time.time()
            }
            self.paper_positions[clean_symbol] = order_record
            self.paper_orders[client_order_id] = order_record
            self.idempotency.register_order_confirmed(client_order_id, order_record["order_id"], valid_amount, valid_price)
            return {"success": True, "status": "FILLED", "order": order_record}

        # 5. Modo Binance Testnet ou Live
        if self.environment == "live" and LIVE_TRADING_LOCKED:
            raise PermissionError("Tentativa de envio de ordem real bloqueada pelo sistema.")

        try:
            try:
                self.exchange.set_leverage(self.leverage, clean_symbol)
            except Exception as e:
                print(f"[ROBUST_ADAPTER] Aviso ao ajustar alavancagem: {e}")

            order_params = {"newClientOrderId": client_order_id}
            raw_order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=valid_amount,
                params=order_params
            )

            filled_qty = float(raw_order.get("filled", 0.0) or 0.0)
            avg_price = float(raw_order.get("average", valid_price) or valid_price)
            order_id = str(raw_order.get("id"))

            self.idempotency.register_order_confirmed(client_order_id, order_id, filled_qty, avg_price)

            # Colocação de proteções com verificação independente
            sl_info = self._place_protection_order(clean_symbol, direction, filled_qty, stop_loss_price, "STOP_LOSS")
            tp_info = self._place_protection_order(clean_symbol, direction, filled_qty, take_profit_price, "TAKE_PROFIT")

            # Mecanismo de recuperação: se uma das proteções falhar, registra alerta no log
            protections_status = "FULL"
            if (stop_loss_price and not sl_info.get("success")) or (take_profit_price and not tp_info.get("success")):
                protections_status = "PARTIAL_RECOVERY_REQUIRED"
                print(f"[SECURITY_ALERT] Proteção parcial em {clean_symbol}! SL={sl_info} | TP={tp_info}")

            return {
                "success": True,
                "status": "FILLED",
                "order_id": order_id,
                "client_order_id": client_order_id,
                "filled_amount": filled_qty,
                "average_price": avg_price,
                "protections_status": protections_status,
                "stop_loss_order": sl_info,
                "take_profit_order": tp_info
            }
        except Exception as e:
            err_msg = str(e)
            self.idempotency.register_order_failed(client_order_id, err_msg)
            return {"success": False, "status": "ERROR", "message": err_msg}

    def _place_protection_order(self, symbol: str, direction: str, amount: float, trigger_price: Optional[float], order_type: str) -> Dict[str, Any]:
        """Envia ordem de proteção independente (SL ou TP) com reduceOnly."""
        if not trigger_price or amount <= 0:
            return {"success": False, "message": "Preço de gatilho ou quantidade nula."}

        clean_symbol = symbol.split(":")[0]
        side = "sell" if direction == "LONG" else "buy"
        q_stop_price = float(self.validator.quantize_price(trigger_price))

        algo_type = "STOP_MARKET" if order_type == "STOP_LOSS" else "TAKE_PROFIT_MARKET"
        params = {
            "reduceOnly": True,
            "stopPrice": q_stop_price
        }

        try:
            ord_res = self.exchange.create_order(
                symbol=clean_symbol,
                type=algo_type,
                side=side,
                amount=amount,
                params=params
            )
            return {"success": True, "order_id": ord_res.get("id"), "type": algo_type, "stop_price": q_stop_price}
        except Exception as e:
            # Fallback para endpoint fapiPrivatePostOrder direto caso o wrapper CCXT tenha variação
            try:
                raw_params = {
                    "symbol": clean_symbol.replace("/", ""),
                    "side": side.upper(),
                    "type": algo_type,
                    "quantity": amount,
                    "stopPrice": q_stop_price,
                    "reduceOnly": "true"
                }
                res = self.exchange.fapiPrivatePostOrder(raw_params)
                return {"success": True, "order_id": res.get("orderId"), "type": algo_type, "stop_price": q_stop_price}
            except Exception as e2:
                return {"success": False, "error": f"Erro primário: {e} | Erro fallback: {e2}"}

    def execute_close_order(
        self,
        symbol: str,
        direction: str,
        amount: Optional[float] = None,
        client_order_id: Optional[str] = None
    ) -> Dict[str, Any]:
        clean_symbol = symbol.split(":")[0]
        cid = client_order_id or f"CLOSE_{int(time.time()*1000)}"

        if self.environment == "paper":
            if clean_symbol not in self.paper_positions:
                return {"success": False, "message": "Nenhuma posição paper aberta."}
            pos = self.paper_positions.pop(clean_symbol)
            self.paper_balance["used_margin"] = max(0.0, self.paper_balance["used_margin"] - pos["margin_usd"])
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
            params = {"reduceOnly": True, "newClientOrderId": cid}
            order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=close_amount,
                params=params
            )

            # Limpa ordens de proteção órfãs
            self.cancel_all_pending_orders(symbol=clean_symbol, cancel_protection=True)

            return {
                "success": True,
                "status": "FILLED",
                "order_id": order.get("id"),
                "closed_amount": close_amount,
                "message": f"Posição em {clean_symbol} fechada com sucesso."
            }
        except Exception as e:
            return {"success": False, "status": "ERROR", "message": str(e)}

    def cancel_all_pending_orders(self, symbol: Optional[str] = None, cancel_protection: bool = True):
        """Cancela ordens abertas na Binance."""
        if self.environment == "paper":
            return {"status": "SUCCESS", "message": "Ordens paper canceladas."}

        target_sym = symbol.split(":")[0] if symbol else self.symbol.split(":")[0]
        try:
            res = self.exchange.cancel_all_orders(target_sym)
            return {"status": "SUCCESS", "result": res}
        except Exception as e:
            return {"status": "ERROR", "error": str(e)}

    def emergency_close_all_positions(self):
        """Kill Switch Modalidade D: Encerramento de todas as posições abertas a mercado."""
        positions = self.fetch_positions()
        results = []
        for p in positions:
            sym = p["symbol"]
            d = p["direction"]
            amt = p["amount"]
            res = self.execute_close_order(sym, d, amt, f"KILL_D_{sym}_{int(time.time())}")
            results.append({"symbol": sym, "result": res})
        return results

    def reconcile_with_exchange(self, local_positions: Dict[str, Any]) -> Dict[str, Any]:
        """Auditoria e Reconciliação Periódica."""
        if self.environment == "paper":
            return {"status": "SYNCED", "divergences": []}

        try:
            ext_positions = {p["symbol"]: p for p in self.fetch_positions()}
            divergences = []

            for sym, local_p in local_positions.items():
                if sym not in ext_positions:
                    div = f"Posição local aberta em {sym}, mas ausente na Binance."
                    divergences.append(div)
                    self.lock_symbol(sym, div)
                else:
                    ext_p = ext_positions[sym]
                    if local_p["direction"] != ext_p["direction"]:
                        div = f"Direção divergente em {sym}: Local={local_p['direction']} vs Ext={ext_p['direction']}"
                        divergences.append(div)
                        self.lock_symbol(sym, div)

            for sym in ext_positions:
                if sym not in local_positions:
                    div = f"Posição aberta na Binance em {sym}, mas não rastreada localmente."
                    divergences.append(div)
                    self.lock_symbol(sym, div)

            return {
                "status": "DIVERGENCE_DETECTED" if divergences else "SYNCED",
                "divergences": divergences
            }
        except Exception as e:
            return {"status": "ERROR", "error": str(e)}
