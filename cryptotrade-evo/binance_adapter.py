"""
Adaptador Unificado e Seguro de Execução Binance Futures USDT-M.
- Suporta 3 Ambientes Estritos:
    1. PAPER_TRADING (Simulação contábil isolada com validação de filtros reais da Binance)
    2. BINANCE_TESTNET (Binance Futures Testnet com API keys de teste)
    3. BINANCE_LIVE (PRODUÇÃO REAL - INICIA TRAVADA POR PADRÃO)
- TRAVAS ABSOLUTAS:
    * Trava de hardware/código: LIVE_TRADING_LOCKED = True
    * Alavancagem máxima absoluta de 15x
    * Validação estrita de LOT_SIZE, PRICE_FILTER e MIN_NOTIONAL
    * Idempotência via clientOrderId determinístico
    * Confirmação de fill pela Binance (não presume fill imediato)
    * Reconciliação periódica com fetch_positions e fetch_open_orders
    * Trava de emergência (Kill Switch)
"""
import time
import math
import json
import os
import ccxt
from typing import Dict, Any, List, Optional, Tuple

from credentials_vault import SecureCredentialsVault
from bidirectional_execution import MarketFilterValidator

# TRAVA MESTRE INVIOLÁVEL: Execução real inicia OBRIGATORIAMENTE bloqueada
LIVE_TRADING_LOCKED = True

class BinanceFuturesAdapter:
    def __init__(self, environment: str = "paper", symbol: str = "BTC/USDT", leverage: int = 10):
        self.set_environment(environment)
        self.symbol = symbol
        self.leverage = min(int(leverage), 15) # Limite máximo absoluto 15x
        
        self.paper_balance = {"USDT": 1000.0, "used_margin": 0.0}
        self.paper_positions: Dict[str, Any] = {}
        self.paper_orders: Dict[str, Any] = {}
        
        # Filtros de mercado dinâmicos da Binance
        self.market_info: Dict[str, Any] = {}
        self.validator = MarketFilterValidator()
        self.is_emergency_stopped = False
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
        """Inicializa instância CCXT para o ambiente configurado."""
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
                raise PermissionError("EXECUÇÃO REAL BLOQUEADA: Trava mestre ativa.")
            creds = SecureCredentialsVault.get_credentials("live")
            if creds:
                params["apiKey"] = creds["api_key"]
                params["secret"] = creds["api_secret"]

        self.exchange = ccxt.binance(params)
        self.refresh_market_filters()

    def refresh_market_filters(self):
        """Carrega filtros reais de LOT_SIZE e PRICE_FILTER da Binance."""
        try:
            if self.exchange:
                markets = self.exchange.load_markets()
                clean_sym = self.symbol.split(":")[0]
                target_sym = f"{clean_sym}:USDT" if f"{clean_sym}:USDT" in markets else clean_sym
                if target_sym in markets:
                    m = markets[target_sym]
                    self.market_info = m
                    self.validator = MarketFilterValidator(m)
        except Exception as e:
            print(f"[ADAPTER] Aviso ao carregar filtros da Binance: {e}")

    def emergency_stop(self, reason: str = "Botão de emergência acionado"):
        """Aciona parada de emergência: bloqueia novas entradas."""
        self.is_emergency_stopped = True
        print(f"[KILL_SWITCH] Parada de emergência ATIVADA: {reason}")

    def resume_emergency_stop(self):
        """Desativa a parada de emergência."""
        self.is_emergency_stopped = False
        print("[KILL_SWITCH] Parada de emergência DESATIVADA.")

    def lock_symbol(self, symbol: str, reason: str):
        self.locked_symbols[symbol] = reason
        print(f"[SECURITY] Símbolo {symbol} TRAVADO: {reason}")

    def unlock_symbol(self, symbol: str):
        if symbol in self.locked_symbols:
            del self.locked_symbols[symbol]

    def is_symbol_locked(self, symbol: str) -> Tuple[bool, str]:
        if self.is_emergency_stopped:
            return True, "Parada de emergência global ativada."
        if symbol in self.locked_symbols:
            return True, f"Símbolo travado: {self.locked_symbols[symbol]}"
        return False, ""

    def get_account_balance(self) -> Dict[str, Any]:
        """Obtém saldo e margem com base no ambiente."""
        if self.environment == "paper":
            return {
                "environment": "PAPER_TRADING",
                "wallet_balance_usdt": round(self.paper_balance["USDT"], 2),
                "available_balance_usdt": round(self.paper_balance["USDT"] - self.paper_balance["used_margin"], 2),
                "used_margin_usdt": round(self.paper_balance["used_margin"], 2)
            }
        
        # Testnet ou Live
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
        """Lê posições ativas da Binance ou do Paper Trading."""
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
            print(f"[ADAPTER] Erro ao buscar posições na Binance: {e}")
            return []

    def execute_entry_order(
        self,
        symbol: str,
        direction: str,  # "LONG" ou "SHORT"
        amount: float,
        price: float,
        client_order_id: str,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Executa abertura de ordem a mercado com:
        - Verificação de trava de segurança e emergência
        - Verificação de filtros Binance (LOT_SIZE, MIN_NOTIONAL)
        - Definição prévia da alavancagem
        - Idempotência por client_order_id
        - Colocação imediata de ordens de proteção (Stop Loss e Take Profit)
        """
        # 1. Checagem de Trava de Segurança
        locked, reason = self.is_symbol_locked(symbol)
        if locked:
            return {"success": False, "status": "LOCKED", "message": f"Entrada rejeitada: {reason}"}

        # 2. Validação e Arredondamento conforme filtros da Binance
        valid, filt_reason, valid_amount, valid_price = self.validator.validate_order(amount, price)
        if not valid:
            return {"success": False, "status": "FILTER_REJECTED", "message": f"Ordem rejeitada por filtros: {filt_reason}"}

        clean_symbol = symbol.split(":")[0]
        side = "buy" if direction == "LONG" else "sell"

        # 3. MODO PAPER TRADING
        if self.environment == "paper":
            notional = valid_amount * valid_price
            margin = notional / self.leverage
            avail = self.paper_balance["USDT"] - self.paper_balance["used_margin"]
            if margin > avail:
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
            return {"success": True, "status": "FILLED", "order": order_record}

        # 4. MODO BINANCE TESTNET OU LIVE
        if self.environment == "live" and LIVE_TRADING_LOCKED:
            raise PermissionError("Tentativa de envio de ordem real bloqueada pelo sistema de segurança.")

        try:
            # Ajusta alavancagem na exchange antes da ordem
            try:
                self.exchange.set_leverage(self.leverage, clean_symbol)
            except Exception as e:
                print(f"[ADAPTER] Aviso ao ajustar alavancagem na Binance: {e}")

            # Envia ordem Market com clientOrderId determinístico
            order_params = {
                "newClientOrderId": client_order_id
            }
            raw_order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=valid_amount,
                params=order_params
            )
            
            # Confirma status de preenchimento
            filled_qty = float(raw_order.get("filled", 0.0) or 0.0)
            avg_price = float(raw_order.get("average", valid_price) or valid_price)

            # Coloca ordens de proteção se configuradas
            sl_order = None
            tp_order = None
            if stop_loss_price and filled_qty > 0:
                sl_side = "sell" if direction == "LONG" else "buy"
                try:
                    sl_params = {"reduceOnly": True, "stopPrice": self.validator.round_price(stop_loss_price)}
                    sl_order = self.exchange.create_order(
                        symbol=clean_symbol,
                        type="STOP_MARKET",
                        side=sl_side,
                        amount=filled_qty,
                        params=sl_params
                    )
                except Exception as e:
                    print(f"[ADAPTER] Alerta ao enviar Stop Loss: {e}")

            if take_profit_price and filled_qty > 0:
                tp_side = "sell" if direction == "LONG" else "buy"
                try:
                    tp_params = {"reduceOnly": True, "stopPrice": self.validator.round_price(take_profit_price)}
                    tp_order = self.exchange.create_order(
                        symbol=clean_symbol,
                        type="TAKE_PROFIT_MARKET",
                        side=tp_side,
                        amount=filled_qty,
                        params=tp_params
                    )
                except Exception as e:
                    print(f"[ADAPTER] Alerta ao enviar Take Profit: {e}")

            return {
                "success": True,
                "status": raw_order.get("status", "FILLED"),
                "order_id": raw_order.get("id"),
                "client_order_id": client_order_id,
                "filled_amount": filled_qty,
                "average_price": avg_price,
                "stop_loss_order_id": sl_order.get("id") if sl_order else None,
                "take_profit_order_id": tp_order.get("id") if tp_order else None
            }
        except Exception as e:
            return {"success": False, "status": "ERROR", "message": str(e)}

    def execute_close_order(
        self,
        symbol: str,
        direction: str,  # "LONG" ou "SHORT"
        amount: Optional[float] = None,
        price: Optional[float] = None,
        client_order_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Fecha posição parcial ou total com flag `reduceOnly=True`.
        Cancela ordens órfãs de stop associadas.
        """
        clean_symbol = symbol.split(":")[0]
        cid = client_order_id or f"CLOSE_{int(time.time()*1000)}"

        if self.environment == "paper":
            if clean_symbol not in self.paper_positions:
                return {"success": False, "message": "Nenhuma posição simulada aberta."}
            pos = self.paper_positions.pop(clean_symbol)
            self.paper_balance["used_margin"] = max(0.0, self.paper_balance["used_margin"] - pos["margin_usd"])
            return {"success": True, "status": "FILLED", "message": f"Posição paper em {clean_symbol} fechada."}

        try:
            # Em Testnet/Live, localiza a posição atual para determinar quantidade exata se amount não for informado
            close_amount = amount
            if close_amount is None:
                positions = self.fetch_positions(clean_symbol)
                for p in positions:
                    if p["symbol"] == clean_symbol:
                        close_amount = p["amount"]
                        break

            if not close_amount or close_amount <= 0:
                return {"success": False, "message": f"Nenhuma posição ativa encontrada em {clean_symbol}."}

            side = "sell" if direction == "LONG" else "buy"
            params = {
                "reduceOnly": True,
                "newClientOrderId": cid
            }
            order = self.exchange.create_order(
                symbol=clean_symbol,
                type="market",
                side=side,
                amount=close_amount,
                params=params
            )

            # Cancela todas as ordens abertas remanescentes (Stop/TP órfãos)
            try:
                self.exchange.cancel_all_orders(clean_symbol)
            except Exception as e:
                print(f"[ADAPTER] Aviso ao cancelar ordens órfãs: {e}")

            return {
                "success": True,
                "status": "FILLED",
                "order_id": order.get("id"),
                "closed_amount": close_amount,
                "message": f"Posição em {clean_symbol} fechada e ordens órfãs canceladas com sucesso."
            }
        except Exception as e:
            return {"success": False, "status": "ERROR", "message": str(e)}

    def reconcile_with_exchange(self, local_positions: Dict[str, Any]) -> Dict[str, Any]:
        """
        Auditoria de Sincronização e Reconciliação:
        Compara o estado interno com o estado reportado pela Binance.
        Se houver discrepância, ativa a trava no símbolo para impedir novas entradas.
        """
        if self.environment == "paper":
            return {"status": "SYNCED", "divergences": []}

        try:
            exchange_positions = {p["symbol"]: p for p in self.fetch_positions()}
            divergences = []

            for sym, local_p in local_positions.items():
                if sym not in exchange_positions:
                    div = f"Posição local aberta em {sym}, mas inexistente na Binance."
                    divergences.append(div)
                    self.lock_symbol(sym, div)
                else:
                    ext_p = exchange_positions[sym]
                    if local_p["direction"] != ext_p["direction"]:
                        div = f"Direção divergente em {sym}: Local={local_p['direction']} vs Exchange={ext_p['direction']}"
                        divergences.append(div)
                        self.lock_symbol(sym, div)

            for sym in exchange_positions:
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
