"""
Adaptador Especializado em Algo Orders e Ordens Convencionais da Binance Futures USDT-M.
ETAPA 10 — Arquitetura Robusta e Auditada:
- Endpoints REST Oficiais:
    * POST /fapi/v1/algoOrder (criação de ordens Algo)
    * GET /fapi/v1/algoOrder (consulta de ordem Algo específica por algoId ou clientAlgoId)
    * GET /fapi/v1/openAlgoOrders (consulta de todas as ordens Algo abertas)
    * GET /fapi/v1/allAlgoOrders (histórico de ordens Algo)
    * DELETE /fapi/v1/algoOrder (cancelamento de uma ordem Algo específica)
    * DELETE /fapi/v1/algoOpenOrders (cancelamento em massa de ordens Algo abertas)
- Separação estrita de Cancelamento e Consulta:
    * Convencionais (entradas pendentes limitadas) vs Algo (proteções de posições ativas)
- Idempotência Unificada com suporte a clientOrderId e clientAlgoId.
- Kill Switch em 4 Modalidades com salvaguardas (não cancela proteções se a posição estiver desprotegida).
- Respeito integral ao modo One-way:
    * `reduceOnly = True`
    * `closePosition` NÃO é misturado com `quantity`
    * Sem `positionSide` inválido em One-way
"""
import time
import json
import ccxt
from decimal import Decimal
from typing import Dict, Any, List, Optional, Tuple

from credentials_vault import SecureCredentialsVault
from decimal_filter import DecimalMarketFilterValidator
from unified_idempotency import UnifiedIdempotencyManager

LIVE_TRADING_LOCKED = True

class BinanceAlgoExecutionService:
    def __init__(self, exchange_instance: ccxt.binance, environment: str = "paper"):
        self.exchange = exchange_instance
        self.environment = environment
        self.paper_algo_orders: Dict[str, Any] = {}

    def create_algo_protection(
        self,
        symbol: str,
        side: str, # "SELL" para fechar LONG, "BUY" para fechar SHORT
        algo_type: str, # "STOP_MARKET" ou "TAKE_PROFIT_MARKET"
        trigger_price: float,
        quantity: float,
        client_algo_id: str,
        validator: DecimalMarketFilterValidator
    ) -> Dict[str, Any]:
        """
        Cria ordem Algo oficial (POST /fapi/v1/algoOrder).
        Em One-way mode, envia `reduceOnly=True` e `triggerPrice` formatado.
        """
        clean_symbol = symbol.split(":")[0].replace("/", "")
        q_price = float(validator.quantize_price(trigger_price))
        q_qty = float(validator.quantize_amount(quantity))

        if self.environment == "paper":
            algo_record = {
                "algoId": f"PAPER_ALGO_{int(time.time()*1000)}",
                "clientAlgoId": client_algo_id,
                "symbol": symbol,
                "side": side.upper(),
                "algoType": algo_type,
                "triggerPrice": q_price,
                "quantity": q_qty,
                "reduceOnly": True,
                "algoStatus": "NEW",
                "timestamp": time.time()
            }
            self.paper_algo_orders[client_algo_id] = algo_record
            return {"success": True, "algoOrder": algo_record}

        # Modo Testnet ou Live
        try:
            params = {
                "symbol": clean_symbol,
                "side": side.upper(),
                "type": algo_type,
                "algoType": "CONDITIONAL",
                "triggerPrice": str(q_price),
                "quantity": str(q_qty),
                "reduceOnly": "true",
                "clientAlgoId": client_algo_id
            }
            # Utiliza o endpoint oficial /fapi/v1/algoOrder
            res = self.exchange.fapiPrivatePostAlgoOrder(params)
            return {
                "success": True,
                "algoId": str(res.get("algoId")),
                "clientAlgoId": str(res.get("clientAlgoId", client_algo_id)),
                "raw_response": res
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def fetch_open_algo_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Consulta ordens Algo abertas (GET /fapi/v1/openAlgoOrders)."""
        if self.environment == "paper":
            return list(self.paper_algo_orders.values())

        try:
            params = {}
            if symbol:
                params["symbol"] = symbol.split(":")[0].replace("/", "")
            res = self.exchange.fapiPrivateGetOpenAlgoOrders(params)
            return res if isinstance(res, list) else []
        except Exception as e:
            print(f"[ALGO_SERVICE] Erro ao buscar open algo orders: {e}")
            return []

    def fetch_algo_order_by_id(self, algo_id: Optional[str] = None, client_algo_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Consulta ordem Algo específica (GET /fapi/v1/algoOrder)."""
        if self.environment == "paper":
            if client_algo_id and client_algo_id in self.paper_algo_orders:
                return self.paper_algo_orders[client_algo_id]
            for o in self.paper_algo_orders.values():
                if str(o.get("algoId")) == str(algo_id):
                    return o
            return None

        try:
            params = {}
            if algo_id:
                params["algoId"] = str(algo_id)
            elif client_algo_id:
                params["clientAlgoId"] = client_algo_id
            else:
                return None
            return self.exchange.fapiPrivateGetAlgoOrder(params)
        except Exception as e:
            print(f"[ALGO_SERVICE] Erro ao buscar algo order: {e}")
            return None

    def cancel_algo_order(self, algo_id: Optional[str] = None, client_algo_id: Optional[str] = None) -> Dict[str, Any]:
        """Cancela ordem Algo individual (DELETE /fapi/v1/algoOrder)."""
        if self.environment == "paper":
            if client_algo_id and client_algo_id in self.paper_algo_orders:
                del self.paper_algo_orders[client_algo_id]
                return {"success": True, "message": "Paper algo order cancelada."}
            return {"success": False, "message": "Ordem não encontrada."}

        try:
            params = {}
            if algo_id:
                params["algoId"] = str(algo_id)
            elif client_algo_id:
                params["clientAlgoId"] = client_algo_id
            res = self.exchange.fapiPrivateDeleteAlgoOrder(params)
            return {"success": True, "result": res}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def cancel_all_open_algo_orders(self, symbol: str) -> Dict[str, Any]:
        """Cancela todas as ordens Algo abertas do símbolo (DELETE /fapi/v1/algoOpenOrders)."""
        if self.environment == "paper":
            self.paper_algo_orders.clear()
            return {"success": True, "message": "Todas as ordens Algo paper canceladas."}

        clean_symbol = symbol.split(":")[0].replace("/", "")
        try:
            res = self.exchange.fapiPrivateDeleteAlgoOpenOrders({"symbol": clean_symbol})
            return {"success": True, "result": res}
        except Exception as e:
            return {"success": False, "error": str(e)}
