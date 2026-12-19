"""
Módulo de Validação e Quantização Numérica de Alta Precisão (Decimal).
Auditoria da Etapa 9:
- Substituição de ponto flutuante por decimal.Decimal para evitar erros de precisão IEEE 754.
- Quantização estrita em LOT_SIZE (stepSize) com ROUND_DOWN (truncamento conservador).
- Quantização em PRICE_FILTER (tickSize) com ROUND_HALF_EVEN ou ROUND_HALF_UP.
- Validação de MIN_NOTIONAL (ou NOTIONAL): valor nocional >= mínimo exigido.
- Validação de MARKET_LOT_SIZE (minQty, maxQty).
- Avaliação de risco e custos sem presumir garantia matemática apenas por truncamento.
"""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Dict, Any, Tuple, Optional

class DecimalMarketFilterValidator:
    """
    Validador e quantizador de ordens baseado em Decimal institucional.
    Garante aderência aos filtros da Binance Futures USDT-M.
    """
    def __init__(self, market_info: Optional[Dict[str, Any]] = None):
        self.market_info = market_info or {}
        self._extract_filters()

    def update_market_info(self, market_info: Dict[str, Any]):
        self.market_info = market_info
        self._extract_filters()

    def _extract_filters(self):
        limits = self.market_info.get("limits", {})
        prec = self.market_info.get("precision", {})
        info = self.market_info.get("info", {})
        filters = {f.get("filterType"): f for f in info.get("filters", [])}

        # Step size (LOT_SIZE)
        lot_filter = filters.get("LOT_SIZE", {})
        if "stepSize" in lot_filter:
            self.step_size = Decimal(str(lot_filter["stepSize"]))
            self.min_qty = Decimal(str(lot_filter.get("minQty", "0.001")))
            self.max_qty = Decimal(str(lot_filter.get("maxQty", "1000")))
        else:
            step_val = prec.get("amount", 0.001)
            self.step_size = Decimal(str(step_val)) if isinstance(step_val, (float, str)) else Decimal(10) ** -int(step_val)
            self.min_qty = Decimal(str(limits.get("amount", {}).get("min", "0.001")))
            self.max_qty = Decimal(str(limits.get("amount", {}).get("max", "1000")))

        # Market lot size
        mkt_filter = filters.get("MARKET_LOT_SIZE", {})
        if "maxQty" in mkt_filter:
            self.market_max_qty = Decimal(str(mkt_filter["maxQty"]))
        else:
            self.market_max_qty = self.max_qty

        # Tick size (PRICE_FILTER)
        price_filter = filters.get("PRICE_FILTER", {})
        if "tickSize" in price_filter:
            self.tick_size = Decimal(str(price_filter["tickSize"]))
            self.min_price = Decimal(str(price_filter.get("minPrice", "0.1")))
            self.max_price = Decimal(str(price_filter.get("maxPrice", "1000000")))
        else:
            tick_val = prec.get("price", 0.1)
            self.tick_size = Decimal(str(tick_val)) if isinstance(tick_val, (float, str)) else Decimal(10) ** -int(tick_val)
            self.min_price = Decimal(str(limits.get("price", {}).get("min", "0.1")))
            self.max_price = Decimal(str(limits.get("price", {}).get("max", "1000000")))

        # Min notional (MIN_NOTIONAL ou NOTIONAL)
        notional_filter = filters.get("MIN_NOTIONAL", filters.get("NOTIONAL", {}))
        if "notional" in notional_filter:
            self.min_notional = Decimal(str(notional_filter["notional"]))
        else:
            self.min_notional = Decimal(str(limits.get("cost", {}).get("min", "50.0") or "50.0"))

    def quantize_amount(self, amount: float) -> Decimal:
        """
        Quantiza a quantidade SEMPRE COM ROUND_DOWN (truncamento no stepSize)
        para garantir que o risco financeiro não seja elevado por arredondamento para cima.
        """
        d_amount = Decimal(str(amount))
        # Quociente inteiro multiplicado pelo step
        units = (d_amount / self.step_size).quantize(Decimal('1'), rounding=ROUND_DOWN)
        quantized = units * self.step_size
        # Normaliza casas decimais conforme o step_size
        return quantized.quantize(self.step_size, rounding=ROUND_DOWN)

    def quantize_price(self, price: float) -> Decimal:
        """Quantiza o preço no tickSize da Binance."""
        d_price = Decimal(str(price))
        units = (d_price / self.tick_size).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        quantized = units * self.tick_size
        return quantized.quantize(self.tick_size, rounding=ROUND_HALF_UP)

    def validate_order(self, amount: float, price: float) -> Tuple[bool, str, float, float]:
        """
        Valida quantidade, preço e nocional mínimo.
        Retorna: (is_valid, reason, valid_amount_float, valid_price_float)
        """
        try:
            q_amount = self.quantize_amount(amount)
            q_price = self.quantize_price(price)

            if q_amount < self.min_qty:
                return False, f"Quantidade {q_amount} menor que mínima {self.min_qty}", float(q_amount), float(q_price)

            if q_amount > self.market_max_qty:
                return False, f"Quantidade {q_amount} maior que limite a mercado {self.market_max_qty}", float(q_amount), float(q_price)

            if q_price < self.min_price or q_price > self.max_price:
                return False, f"Preço {q_price} fora da faixa [{self.min_price}, {self.max_price}]", float(q_amount), float(q_price)

            notional = q_amount * q_price
            if notional < self.min_notional:
                return False, f"Valor nocional ${notional:.2f} inferior ao mínimo exigido de ${self.min_notional:.2f}", float(q_amount), float(q_price)

            return True, "Filtros Binance aprovados com sucesso.", float(q_amount), float(q_price)
        except Exception as e:
            return False, f"Erro na validação decimal: {str(e)}", 0.0, 0.0
