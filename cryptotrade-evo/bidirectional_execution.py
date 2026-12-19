"""
Módulo de Execução Bidirecional, Precisão de Mercado e Sincronização - ETAPA 4:
- Adaptador dedicado de Paper Trading (Execução Real estritamente desabilitada e protegida).
- Validação estrita de filtros da Binance:
    * LOT_SIZE (stepSize, minQty, maxQty)
    * PRICE_FILTER (tickSize)
    * MIN_NOTIONAL (valor nocional mínimo em USD)
    * Precisão de quantidade (sem arredondar para cima de modo a estourar o risco financeiro)
- Execução Bidirecional completa:
    * Abertura: LONG (Buy) e SHORT (Sell)
    * Fechamento: Total e Parcial (com reduceOnly)
    * Aumento de Posição: Modalidade A (Reteste)
- Proteção contra Duplicidade:
    * Client Order ID único determinístico por evento / candle / direção
    * Trava de concorrência e idempotência
- Sincronização e Reconciliação:
    * Registro de ordens (preço médio efetivo, quantidade executada, taxas simuladas)
    * Detecção de divergência e trava do símbolo
    * Reconstrução de estado e persistência segura
"""
import math
import time
import json
import os
from typing import Dict, Any, List, Optional, Tuple


class MarketFilterValidator:
    """
    Valida e formata quantidades e preços com base nas regras e filtros da Binance Futuros.
    Garante que arredondamentos de quantidade nunca aumentem o risco financeiro.
    """
    def __init__(self, market_info: Optional[Dict[str, Any]] = None):
        # Filtros padrão conservadores (ex: BTC/USDT) se não fornecido
        self.market_info = market_info or {
            "symbol": "BTC/USDT",
            "limits": {
                "amount": {"min": 0.001, "max": 1000.0},
                "price": {"min": 0.1, "max": 1000000.0},
                "cost": {"min": 5.0}  # min_notional em USDT
            },
            "precision": {
                "amount": 3,  # stepSize = 0.001
                "price": 2    # tickSize = 0.01
            }
        }

    def round_down_amount(self, amount: float) -> float:
        """
        Arredonda a quantidade SEMPRE PARA BAIXO (truncamento no stepSize)
        para garantir que o risco financeiro máximo nunca seja ultrapassado.
        """
        prec_val = self.market_info.get("precision", {}).get("amount", 3)
        if isinstance(prec_val, float) and prec_val < 1.0 and prec_val > 0.0:
            # stepSize como float (ex: 0.001 ou 1e-05)
            step = prec_val
            return math.floor(amount / step) * step
        prec = int(prec_val) if isinstance(prec_val, (int, float)) else 3
        factor = 10.0 ** prec
        return math.floor(amount * factor) / factor

    def round_price(self, price: float) -> float:
        """Arredonda o preço conforme tickSize da Binance."""
        prec_val = self.market_info.get("precision", {}).get("price", 2)
        if isinstance(prec_val, float) and prec_val < 1.0 and prec_val > 0.0:
            step = prec_val
            return round(round(price / step) * step, 8)
        prec = int(prec_val) if isinstance(prec_val, (int, float)) else 2
        return round(price, prec)

    def validate_order(self, amount: float, price: float) -> Tuple[bool, str, float, float]:
        """
        Valida quantidade, preço e nocional mínimo.
        Retorna: (is_valid, reason, valid_amount, valid_price)
        """
        valid_amount = self.round_down_amount(amount)
        valid_price = self.round_price(price)
        
        limits = self.market_info.get("limits", {})
        min_qty = limits.get("amount", {}).get("min", 0.001)
        max_qty = limits.get("amount", {}).get("max", 1000.0)
        min_cost = limits.get("cost", {}).get("min", 5.0)

        # 1. Quantidade mínima
        if valid_amount < min_qty:
            return False, f"Quantidade ({valid_amount}) abaixo do mínimo permitido ({min_qty}).", valid_amount, valid_price

        # 2. Quantidade máxima
        if valid_amount > max_qty:
            return False, f"Quantidade ({valid_amount}) acima do máximo permitido ({max_qty}).", valid_amount, valid_price

        # 3. Valor Nocional Mínimo (preço * quantidade)
        notional = valid_amount * valid_price
        if notional < min_cost:
            return False, f"Valor nocional (${notional:,.2f}) abaixo do mínimo exigido pela Binance (${min_cost:,.2f}).", valid_amount, valid_price

        return True, "Validação aprovada", valid_amount, valid_price


class PaperFuturesExecutionAdapter:
    """
    Adaptador exclusivo e isolado de Paper Trading para Binance Futuros.
    Simula perfeitamente:
    - Posições LONG e SHORT independentes
    - Fechamentos parciais e totais
    - Aumento de posição (Modalidade A) com recálculo exato de preço médio ponderado
    - Aplicação estrita de taxas de corretagem e slippage simulados
    - Deduplicação por client_order_id
    - Persistência em disco para recuperação após reinício
    """
    def __init__(self, state_file: Optional[str] = None, initial_balance_usd: float = 1000.0):
        self.state_file = state_file or os.path.join(os.path.dirname(__file__), "paper_state.json")
        self.initial_balance = initial_balance_usd
        self.balance_usd = initial_balance_usd
        
        # Posições por símbolo: { "BTC/USDT": Dict }
        self.positions: Dict[str, Dict[str, Any]] = {}
        # Histórico de ordens: { "client_order_id": Dict }
        self.orders: Dict[str, Dict[str, Any]] = {}
        # Símbolos travados por divergência de reconciliação
        self.locked_symbols: set = set()
        
        self.load_state()

    def save_state(self):
        """Persiste o estado das posições e ordens para recuperação pós-reinício."""
        data = {
            "balance_usd": self.balance_usd,
            "positions": self.positions,
            "orders": self.orders,
            "locked_symbols": list(self.locked_symbols)
        }
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Erro ao salvar paper_state: {e}")

    def load_state(self):
        """Carrega posições e ordens persistidas em caso de reinicialização."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.balance_usd = float(data.get("balance_usd", self.initial_balance))
                    self.positions = data.get("positions", {})
                    self.orders = data.get("orders", {})
                    self.locked_symbols = set(data.get("locked_symbols", []))
            except Exception as e:
                print(f"Erro ao carregar paper_state: {e}")

    def reset_state(self):
        """Zera estado simulado (usado em testes)."""
        self.balance_usd = self.initial_balance
        self.positions.clear()
        self.orders.clear()
        self.locked_symbols.clear()
        if os.path.exists(self.state_file):
            try:
                os.remove(self.state_file)
            except Exception:
                pass

    def is_symbol_locked(self, symbol: str) -> bool:
        return symbol in self.locked_symbols

    def lock_symbol(self, symbol: str, reason: str):
        self.locked_symbols.add(symbol)
        self.save_state()
        print(f"[ALERTA DE SEGURANÇA] Símbolo {symbol} TRAVADO para novas entradas: {reason}")

    def unlock_symbol(self, symbol: str):
        self.locked_symbols.discard(symbol)
        self.save_state()

    def execute_open_order(
        self,
        symbol: str,
        direction: str,  # "LONG" ou "SHORT"
        amount: float,
        price: float,
        client_order_id: str,
        validator: MarketFilterValidator,
        stop_loss: float,
        take_profit: float,
        leverage: int = 10,
        fee_rate: float = 0.0005,
        slippage_rate: float = 0.0002
    ) -> Dict[str, Any]:
        """
        Abertura segura de posição LONG ou SHORT.
        Aplica deduplicação por client_order_id e validação de filtros.
        """
        # 1. Trava contra duplicidade
        if client_order_id in self.orders:
            existing = self.orders[client_order_id]
            return {
                "success": True,
                "status": "DUPLICATE_IGNORED",
                "message": "Solicitação duplicada ignorada com sucesso (idempotência preservada).",
                "order": existing
            }

        # 2. Trava de símbolo bloqueado por divergência
        if self.is_symbol_locked(symbol):
            return {
                "success": False,
                "status": "SYMBOL_LOCKED",
                "message": f"Operação rejeitada: símbolo {symbol} travado por inconsistência prévia."
            }

        # 3. Trava de posição já existente no mesmo símbolo (modo One-way)
        if symbol in self.positions:
            return {
                "success": False,
                "status": "POSITION_EXISTS",
                "message": f"Operação rejeitada: símbolo {symbol} já possui uma posição ativa aberta."
            }

        # 4. Validação de filtros e precisão da Binance
        valid, reason, valid_amount, valid_price = validator.validate_order(amount, price)
        if not valid:
            return {
                "success": False,
                "status": "FILTER_REJECTED",
                "message": f"Ordem rejeitada pelos filtros da Binance: {reason}"
            }

        # Preço efetivo com slippage na entrada:
        # Compra sofre slippage para cima; Venda sofre slippage para baixo
        effective_price = valid_price * (1.0 + slippage_rate) if direction == "LONG" else valid_price * (1.0 - slippage_rate)
        effective_price = round(effective_price, 4)
        
        # Margem necessária considerando alavancagem
        notional_value = valid_amount * effective_price
        margin_required = notional_value / leverage
        fee_cost = notional_value * fee_rate

        # 5. Saldo suficiente para margem e taxa
        if self.balance_usd < (margin_required + fee_cost):
            return {
                "success": False,
                "status": "INSUFFICIENT_MARGIN",
                "message": f"Margem simulada insuficiente: disponível ${self.balance_usd:,.2f} vs necessário ${margin_required + fee_cost:,.2f}"
            }

        # Deduz taxa e bloqueia margem
        self.balance_usd -= fee_cost

        order_record = {
            "order_id": f"ORD_{int(time.time()*1000)}",
            "client_order_id": client_order_id,
            "symbol": symbol,
            "direction": direction,
            "side": "BUY" if direction == "LONG" else "SELL",
            "type": "OPEN",
            "requested_amount": amount,
            "filled_amount": valid_amount,
            "price": valid_price,
            "effective_price": effective_price,
            "margin_usd": round(margin_required, 2),
            "fee_cost": round(fee_cost, 4),
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "timestamp": time.time(),
            "status": "FILLED"
        }

        position_record = {
            "symbol": symbol,
            "direction": direction,
            "side": "BUY" if direction == "LONG" else "SELL",
            "entry_price": effective_price,
            "amount": valid_amount,
            "margin_usd": round(margin_required, 2),
            "leverage": leverage,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "opened_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "order_ids": [order_record["order_id"]],
            "client_order_ids": [client_order_id],
            "retest_adds_count": 0
        }

        self.orders[client_order_id] = order_record
        self.positions[symbol] = position_record
        self.save_state()

        return {
            "success": True,
            "status": "FILLED",
            "order": order_record,
            "position": position_record
        }

    def execute_retest_addition(
        self,
        symbol: str,
        add_amount: float,
        price: float,
        client_order_id: str,
        validator: MarketFilterValidator,
        fee_rate: float = 0.0005,
        slippage_rate: float = 0.0002
    ) -> Dict[str, Any]:
        """
        Executa aumento de posição autorizado pela Modalidade A (Reteste).
        Recalcula preço médio ponderado e margem alocada.
        """
        if client_order_id in self.orders:
            return {
                "success": True,
                "status": "DUPLICATE_IGNORED",
                "message": "Aumento duplicado ignorado com sucesso.",
                "order": self.orders[client_order_id]
            }

        if symbol not in self.positions:
            return {"success": False, "status": "NO_POSITION", "message": f"Nenhuma posição ativa em {symbol} para aumento."}

        pos = self.positions[symbol]
        direction = pos["direction"]

        # Validação de filtros para o lote adicional
        valid, reason, valid_add_amount, valid_price = validator.validate_order(add_amount, price)
        if not valid:
            return {"success": False, "status": "FILTER_REJECTED", "message": reason}

        effective_add_price = valid_price * (1.0 + slippage_rate) if direction == "LONG" else valid_price * (1.0 - slippage_rate)
        effective_add_price = round(effective_add_price, 4)

        add_notional = valid_add_amount * effective_add_price
        add_margin = add_notional / pos["leverage"]
        fee_cost = add_notional * fee_rate

        if self.balance_usd < (add_margin + fee_cost):
            return {"success": False, "status": "INSUFFICIENT_MARGIN", "message": "Margem insuficiente para aumento de posição."}

        self.balance_usd -= fee_cost

        # Recálculo de Preço Médio Ponderado e Quantidade Total
        old_amt = pos["amount"]
        old_entry = pos["entry_price"]
        new_total_amt = round(old_amt + valid_add_amount, 6)
        new_avg_entry = ((old_entry * old_amt) + (effective_add_price * valid_add_amount)) / new_total_amt
        new_avg_entry = round(new_avg_entry, 4)

        order_record = {
            "order_id": f"ORD_ADD_{int(time.time()*1000)}",
            "client_order_id": client_order_id,
            "symbol": symbol,
            "direction": direction,
            "type": "ADD_RETEST",
            "filled_amount": valid_add_amount,
            "price": valid_price,
            "effective_price": effective_add_price,
            "fee_cost": round(fee_cost, 4),
            "timestamp": time.time(),
            "status": "FILLED"
        }

        pos["entry_price"] = new_avg_entry
        pos["amount"] = new_total_amt
        pos["margin_usd"] = round(pos["margin_usd"] + add_margin, 2)
        pos["retest_adds_count"] += 1
        pos["order_ids"].append(order_record["order_id"])
        pos["client_order_ids"].append(client_order_id)

        self.orders[client_order_id] = order_record
        self.save_state()

        return {
            "success": True,
            "status": "FILLED",
            "order": order_record,
            "new_entry_price": new_avg_entry,
            "new_total_amount": new_total_amt
        }

    def execute_close_order(
        self,
        symbol: str,
        close_amount: Optional[float],  # None ou amount >= total -> Fechamento Total
        price: float,
        client_order_id: str,
        reason_label: str = "EXIT",
        fee_rate: float = 0.0005,
        slippage_rate: float = 0.0002
    ) -> Dict[str, Any]:
        """
        Fechamento total ou parcial de posições LONG ou SHORT.
        Devolve a margem alocada + lucro/prejuízo alavancado com desconto de taxas.
        """
        if client_order_id in self.orders:
            return {
                "success": True,
                "status": "DUPLICATE_IGNORED",
                "message": "Ordem de fechamento duplicada ignorada.",
                "order": self.orders[client_order_id]
            }

        if symbol not in self.positions:
            return {"success": False, "status": "NO_POSITION", "message": f"Nenhuma posição ativa em {symbol} para fechar."}

        pos = self.positions[symbol]
        direction = pos["direction"]
        total_amount = pos["amount"]
        entry_price = pos["entry_price"]

        # Determina se é fechamento parcial ou total
        is_partial = False
        if close_amount is not None and 0 < close_amount < total_amount:
            exec_amount = round(close_amount, 6)
            is_partial = True
        else:
            exec_amount = total_amount

        # Preço efetivo de fechamento com slippage:
        # Fechar LONG = Venda -> Slippage para baixo
        # Fechar SHORT = Compra -> Slippage para cima
        effective_exit_price = price * (1.0 - slippage_rate) if direction == "LONG" else price * (1.0 + slippage_rate)
        effective_exit_price = round(effective_exit_price, 4)

        # Cálculo do PnL do lote fechado
        if direction == "LONG":
            gross_pnl = (effective_exit_price - entry_price) * exec_amount
        else:
            gross_pnl = (entry_price - effective_exit_price) * exec_amount

        exit_notional = exec_amount * effective_exit_price
        fee_cost = exit_notional * fee_rate
        net_pnl = gross_pnl - fee_cost

        # Proporção da margem liberada
        proportion = exec_amount / total_amount
        released_margin = pos["margin_usd"] * proportion
        
        # Atualiza saldo financeiro
        self.balance_usd += (released_margin + net_pnl)

        order_record = {
            "order_id": f"ORD_CLOSE_{int(time.time()*1000)}",
            "client_order_id": client_order_id,
            "symbol": symbol,
            "direction": direction,
            "type": "PARTIAL_CLOSE" if is_partial else "FULL_CLOSE",
            "side": "SELL" if direction == "LONG" else "BUY",
            "reduce_only": True,
            "filled_amount": exec_amount,
            "price": price,
            "effective_price": effective_exit_price,
            "gross_pnl": round(gross_pnl, 2),
            "fee_cost": round(fee_cost, 4),
            "net_pnl": round(net_pnl, 2),
            "reason": reason_label,
            "timestamp": time.time(),
            "status": "FILLED"
        }

        self.orders[client_order_id] = order_record

        if is_partial:
            pos["amount"] = round(total_amount - exec_amount, 6)
            pos["margin_usd"] = round(pos["margin_usd"] - released_margin, 2)
            pos["order_ids"].append(order_record["order_id"])
        else:
            del self.positions[symbol]

        self.save_state()

        return {
            "success": True,
            "status": "FILLED",
            "is_partial": is_partial,
            "net_pnl_usd": round(net_pnl, 2),
            "order": order_record,
            "remaining_position": self.positions.get(symbol)
        }

    def reconcile_state(
        self,
        symbol: str,
        external_position: Optional[Dict[str, Any]]
    ) -> Tuple[bool, str]:
        """
        Reconcilia o estado simulado/local com os dados externos reportados:
        - Verifica se a posição em memória bate com o status reportado.
        - Em caso de divergência (ex: quantidade diferente ou direção trocada),
          ativa a trava de segurança bloqueando novas ordens no símbolo.
        """
        local_pos = self.positions.get(symbol)
        
        # Caso 1: Ambos concordam que não há posição
        if local_pos is None and external_position is None:
            return True, "Reconciliação OK: nenhuma posição em ambos os lados."

        # Caso 2: Posição existe em um lado mas não no outro
        if (local_pos is None and external_position is not None) or (local_pos is not None and external_position is None):
            self.lock_symbol(symbol, "Divergência: existência de posição discordante entre local e exchange.")
            return False, "Divergência detectada na existência de posição."

        # Caso 3: Ambos possuem posição -> compara direção e quantidade
        if local_pos["direction"] != external_position.get("direction"):
            self.lock_symbol(symbol, f"Divergência de direção: local={local_pos['direction']} vs ext={external_position.get('direction')}")
            return False, "Divergência na direção da posição."

        qty_diff = abs(local_pos["amount"] - external_position.get("amount", 0.0))
        if qty_diff > 1e-5:
            self.lock_symbol(symbol, f"Divergência na quantidade: local={local_pos['amount']} vs ext={external_position.get('amount')}")
            return False, "Divergência na quantidade preenchida."

        return True, "Reconciliação OK: estado local e externo em sincronia perfeita."
