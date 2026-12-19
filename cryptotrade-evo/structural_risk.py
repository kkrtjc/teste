"""
Módulo de Gestão de Risco Estrutural - ETAPA 3:
- Stop Loss estrutural exato:
    * LONG: SL = minima (low) do candle que formou o fundo estrutural confirmado
    * SHORT: SL = maxima (high) do candle que formou o topo estrutural confirmado
- Take Profit estrutural:
    * LONG: Próxima resistência estrutural relevante confirmada
    * SHORT: Próximo suporte estrutural relevante confirmado
- Relação Risco/Retorno (R:R) Líquida com cálculo real de taxas e slippage:
    * Taxa Binance Futuros USDT-M: Taker (0.05% = 0.0005) e Maker (0.02% = 0.0002)
    * Slippage estimado configurável (ex: 0.02% a 0.05%)
    * Rejeição obrigatória se R:R líquido < 1.5
- Dimensionamento de Posição baseado em Risco Financeiro Máximo (USD):
    * Quantidade calculada em função da distância do SL, nunca tamanho fixo arbitrário
- Recálculo de Aumento de Posição no Reteste (Modalidade A):
    * Preço Médio ponderado, Quantidade Total, Risco Financeiro total e novo R:R
    * Trava de risco máximo e trava contra aumento duplicado
- Preservação estrita das regras de Trailing Stop legadas sem alterações não autorizadas.
"""
from typing import Dict, Any, List, Optional, Tuple
import datetime


def calculate_structural_stop(
    direction: str,
    pivot_price: float
) -> float:
    """
    Calcula o Stop Loss estrutural exato vinculado diretamente ao candle do pivô confirmado:
    - LONG: Stop Loss = mínima (low) do candle que formou o fundo estrutural (pivot_price).
    - SHORT: Stop Loss = máxima (high) do candle que formou o topo estrutural (pivot_price).
    
    Substitui definitivamente a regra antiga de multiplicação por 0.95 / 1.05.
    Não aplica margem percentual adicional de 5% nem substitui por ATR.
    """
    if pivot_price <= 0:
        raise ValueError("O preço do pivô deve ser estritamente positivo.")
        
    if direction in ["LONG", "SHORT"]:
        return round(float(pivot_price), 4)
    else:
        raise ValueError(f"Direção inválida: {direction}. Use 'LONG' ou 'SHORT'.")


def find_structural_target(
    direction: str,
    current_price: float,
    swings: List[Dict[str, Any]],
    current_idx: int,
    min_distance_pct: float = 0.003
) -> Optional[Dict[str, Any]]:
    """
    Identifica o alvo estrutural relevante disponível e já confirmado até current_idx:
    - LONG: Próxima resistência estrutural (topo confirmado H com preço > current_price)
    - SHORT: Próximo suporte estrutural (fundo confirmado L com preço < current_price)
    
    Exige ausência estrita de look-ahead bias (conf_idx <= current_idx).
    Retorna None se nenhum nível estrutural válido for encontrado.
    """
    valid_swings = [s for s in swings if s.get("conf_idx", s["idx"] + 3) <= current_idx]
    
    if direction == "LONG":
        # Resistências são topos confirmados acima do preço atual + distância mínima
        min_price = current_price * (1.0 + min_distance_pct)
        candidates = [s for s in valid_swings if s["type"] == "H" and s["price"] >= min_price]
        if not candidates:
            return None
        # O alvo mais próximo e relevante acima do preço
        target_pivot = min(candidates, key=lambda s: s["price"])
        return {
            "target_price": float(target_pivot["price"]),
            "pivot_idx": target_pivot["idx"],
            "conf_idx": target_pivot.get("conf_idx", target_pivot["idx"] + 3),
            "type": "RESISTANCE",
            "distance_pct": round((target_pivot["price"] - current_price) / current_price * 100.0, 2)
        }
        
    elif direction == "SHORT":
        # Suportes são fundos confirmados abaixo do preço atual - distância mínima
        max_price = current_price * (1.0 - min_distance_pct)
        candidates = [s for s in valid_swings if s["type"] == "L" and s["price"] <= max_price]
        if not candidates:
            return None
        # O alvo mais próximo e relevante abaixo do preço
        target_pivot = max(candidates, key=lambda s: s["price"])
        return {
            "target_price": float(target_pivot["price"]),
            "pivot_idx": target_pivot["idx"],
            "conf_idx": target_pivot.get("conf_idx", target_pivot["idx"] + 3),
            "type": "SUPPORT",
            "distance_pct": round((current_price - target_pivot["price"]) / current_price * 100.0, 2)
        }
        
    return None


def calculate_net_risk_reward(
    direction: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    amount: float,
    fee_rate_entry: float = 0.0005,  # 0.05% Taker Binance
    fee_rate_exit: float = 0.0005,   # 0.05% Taker Binance
    slippage_rate: float = 0.0002    # 0.02% Slippage estimado
) -> Dict[str, Any]:
    """
    Calcula a relação risco/retorno líquida efetiva considerando:
    - Preço de entrada e saídas projetadas
    - Quantidade da posição
    - Taxas reais de entrada e saída
    - Slippage estimado
    """
    if amount <= 0:
        raise ValueError("Quantidade deve ser positiva.")
        
    # Custos de fricção proporcionais ao volume transacionado
    entry_notional = entry_price * amount
    tp_notional = take_profit * amount
    sl_notional = stop_loss * amount
    
    # Custo de entrada: taxa + slippage
    cost_entry = entry_notional * (fee_rate_entry + slippage_rate)
    
    if direction == "LONG":
        if stop_loss >= entry_price or take_profit <= entry_price:
            return {"valid": False, "rr_ratio": 0.0, "reason": "Preços inválidos para LONG (SL >= Entry ou TP <= Entry)"}
            
        gross_profit = (take_profit - entry_price) * amount
        cost_exit_tp = tp_notional * (fee_rate_exit + slippage_rate)
        net_profit = gross_profit - (cost_entry + cost_exit_tp)
        
        gross_loss = (entry_price - stop_loss) * amount
        cost_exit_sl = sl_notional * (fee_rate_exit + slippage_rate)
        net_risk = gross_loss + (cost_entry + cost_exit_sl)
        
    elif direction == "SHORT":
        if stop_loss <= entry_price or take_profit >= entry_price:
            return {"valid": False, "rr_ratio": 0.0, "reason": "Preços inválidos para SHORT (SL <= Entry ou TP >= Entry)"}
            
        gross_profit = (entry_price - take_profit) * amount
        cost_exit_tp = tp_notional * (fee_rate_exit + slippage_rate)
        net_profit = gross_profit - (cost_entry + cost_exit_tp)
        
        gross_loss = (stop_loss - entry_price) * amount
        cost_exit_sl = sl_notional * (fee_rate_exit + slippage_rate)
        net_risk = gross_loss + (cost_entry + cost_exit_sl)
    else:
        return {"valid": False, "rr_ratio": 0.0, "reason": "Direção desconhecida"}
        
    if net_risk <= 0:
        return {"valid": False, "rr_ratio": 0.0, "reason": "Risco líquido menor ou igual a zero"}
        
    rr_ratio = net_profit / net_risk
    
    return {
        "valid": bool(rr_ratio >= 1.5),
        "rr_ratio": round(rr_ratio, 3),
        "net_profit_usd": round(net_profit, 2),
        "net_risk_usd": round(net_risk, 2),
        "gross_profit_usd": round(gross_profit, 2),
        "gross_loss_usd": round(gross_loss, 2),
        "friction_costs_usd": round(cost_entry + max(cost_exit_tp, cost_exit_sl), 2),
        "meets_min_rr": bool(rr_ratio >= 1.5)
    }


def calculate_position_size(
    max_risk_usd: float,
    entry_price: float,
    stop_loss: float,
    fee_rate: float = 0.0005,
    slippage_rate: float = 0.0002
) -> float:
    """
    Dimensiona a posição com base no risco financeiro máximo permitido (USD).
    Fórmula analítica:
      Risco_Total = Quantidade * |entry_price - stop_loss| + Custos_Fricção
      Custos_Fricção ~ Quantidade * [entry * (fee + slip) + stop * (fee + slip)]
      Quantidade = max_risk_usd / ( |entry - stop| + (entry + stop) * (fee + slip) )
    """
    if max_risk_usd <= 0:
        raise ValueError("Risco financeiro máximo deve ser maior que zero.")
        
    dist_price = abs(entry_price - stop_loss)
    if dist_price <= 0:
        raise ValueError("A distância entre entrada e stop loss não pode ser zero.")
        
    friction_per_unit = (entry_price + stop_loss) * (fee_rate + slippage_rate)
    unit_risk = dist_price + friction_per_unit
    
    amount = max_risk_usd / unit_risk
    return round(amount, 6)


def recalculate_retest_addition(
    initial_position: Dict[str, Any],
    add_price: float,
    add_ratio: float,  # Percentual sobre a quantidade inicial (ex: 0.5 para +50%, 1.0 para +100%)
    max_risk_usd: float,
    take_profit: float,
    fee_rate: float = 0.0005,
    slippage_rate: float = 0.0002
) -> Dict[str, Any]:
    """
    Recalcula a posição ao executar aumento no reteste (Modalidade A):
    - Novo Preço Médio ponderado
    - Quantidade Total
    - Risco financeiro total resultante
    - Nova relação Risco/Retorno líquida
    - Bloqueio caso ultrapasse o risco máximo ou RR < 1.5
    """
    old_amount = float(initial_position["amount"])
    old_entry = float(initial_position["entry_price"])
    direction = initial_position["direction"]
    stop_loss = float(initial_position["stop_loss"])
    
    if add_ratio <= 0:
        return {"allowed": False, "reason": "Percentual de aumento deve ser maior que zero."}
        
    add_amount = round(old_amount * add_ratio, 6)
    new_total_amount = round(old_amount + add_amount, 6)
    
    # Preço Médio Ponderado: (P1*Q1 + P2*Q2) / (Q1 + Q2)
    new_avg_price = ((old_entry * old_amount) + (add_price * add_amount)) / new_total_amount
    
    # Avaliação do novo Risco/Retorno líquido da posição combinada
    rr_res = calculate_net_risk_reward(
        direction=direction,
        entry_price=new_avg_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        amount=new_total_amount,
        fee_rate_entry=fee_rate,
        fee_rate_exit=fee_rate,
        slippage_rate=slippage_rate
    )
    
    resulting_net_risk = rr_res["net_risk_usd"]
    
    # Bloqueios de segurança mandatórios:
    if resulting_net_risk > max_risk_usd:
        return {
            "allowed": False,
            "reason": f"Aumento bloqueado: risco resultante (${resulting_net_risk:,.2f}) excede o limite máximo permitido (${max_risk_usd:,.2f}).",
            "resulting_risk_usd": resulting_net_risk,
            "max_risk_usd": max_risk_usd
        }
        
    if not rr_res["meets_min_rr"]:
        return {
            "allowed": False,
            "reason": f"Aumento bloqueado: nova relação R:R líquida ({rr_res['rr_ratio']:.2f}) fica abaixo do mínimo exigido de 1:1,5.",
            "resulting_rr": rr_res["rr_ratio"]
        }
        
    return {
        "allowed": True,
        "new_avg_price": round(new_avg_price, 4),
        "add_amount": add_amount,
        "new_total_amount": new_total_amount,
        "resulting_risk_usd": resulting_net_risk,
        "new_rr_ratio": rr_res["rr_ratio"],
        "net_profit_usd": rr_res["net_profit_usd"]
    }


# ==============================================================================
# CLASSE INTEGRADA DE GESTÃO DE RISCO ESTRUTURAL
# ==============================================================================

class StructuralRiskManager:
    """
    Gerenciador de Risco Estrutural que integra:
    - Fórmulas de Stop Loss vinculadas ao candle do pivô estrutural confirmado (mínima do fundo / máxima do topo)
    - Take Profit no alvo estrutural
    - Filtro de Risco/Retorno >= 1.5
    - Dimensionamento por Risco Financeiro Máximo (USD)
    - Suporte a Aumento por Reteste com recálculo analítico
    - Preservação da lógica e interface com o bot_engine existente
    """
    def __init__(self, risk_config: Dict[str, Any]):
        self.config = risk_config
        # Risco financeiro configurável (pendente de valor aprovado pelo usuário, padrão dinâmico)
        self.max_risk_usd = float(risk_config.get("max_risk_usd", 20.0))
        self.retest_add_ratio = float(risk_config.get("retest_add_ratio", 0.5))  # Configurável (ex: 50%)
        self.min_rr_ratio = float(risk_config.get("min_rr_ratio", 1.5))
        self.current_position: Optional[Dict[str, Any]] = None

    def update_config(self, risk_config: Dict[str, Any]):
        self.config = risk_config
        self.max_risk_usd = float(risk_config.get("max_risk_usd", self.max_risk_usd))
        self.retest_add_ratio = float(risk_config.get("retest_add_ratio", self.retest_add_ratio))
        self.min_rr_ratio = float(risk_config.get("min_rr_ratio", self.min_rr_ratio))

    def has_position(self) -> bool:
        return self.current_position is not None

    def evaluate_entry_opportunity(
        self,
        direction: str,
        entry_price: float,
        pivot_price: float,
        swings: List[Dict[str, Any]],
        current_idx: int,
        fee_rate: float = 0.0005,
        slippage_rate: float = 0.0002
    ) -> Dict[str, Any]:
        """
        Avalia se a oportunidade técnica cumpre todos os requisitos de risco antes de disparar ordem:
        1. Calcula Stop Loss estrutural na mínima do fundo (LONG) ou máxima do topo (SHORT)
        2. Identifica Alvo Estrutural relevante confirmado
        3. Dimensiona a posição para o risco máximo configurado
        4. Calcula Relação Risco/Retorno líquida com fricção
        5. Rejeita se R:R < 1.5 ou se não houver alvo estrutural
        """
        # 1. Stop Loss Estrutural
        stop_loss = calculate_structural_stop(direction, pivot_price)
        
        # Validação geométrica elementar
        if direction == "LONG" and stop_loss >= entry_price:
            return {
                "approved": False,
                "reason": f"Stop Loss inválido para LONG: SL (${stop_loss:,.2f}) >= Entrada (${entry_price:,.2f})",
                "stop_loss": stop_loss
            }
        elif direction == "SHORT" and stop_loss <= entry_price:
            return {
                "approved": False,
                "reason": f"Stop Loss inválido para SHORT: SL (${stop_loss:,.2f}) <= Entrada (${entry_price:,.2f})",
                "stop_loss": stop_loss
            }
        
        # 2. Alvo Estrutural
        target_info = find_structural_target(direction, entry_price, swings, current_idx)
        if not target_info:
            return {
                "approved": False,
                "reason": f"Operação rejeitada: nenhum alvo estrutural ({'resistência' if direction == 'LONG' else 'suporte'}) confirmado disponível.",
                "stop_loss": stop_loss
            }
            
        take_profit = target_info["target_price"]
        
        # 3. Dimensionamento
        amount = calculate_position_size(
            max_risk_usd=self.max_risk_usd,
            entry_price=entry_price,
            stop_loss=stop_loss,
            fee_rate=fee_rate,
            slippage_rate=slippage_rate
        )
        
        # 4. Risco/Retorno Líquido
        rr_eval = calculate_net_risk_reward(
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            amount=amount,
            fee_rate_entry=fee_rate,
            fee_rate_exit=fee_rate,
            slippage_rate=slippage_rate
        )
        
        if not rr_eval.get("valid", False) or not rr_eval.get("meets_min_rr", rr_eval.get("valid", False)):
            return {
                "approved": False,
                "reason": f"Operação rejeitada: relação R:R líquida de 1:{rr_eval['rr_ratio']:.2f} é inferior ao mínimo obrigatório de 1:{self.min_rr_ratio:.2f}.",
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "amount": amount,
                "rr_eval": rr_eval
            }
            
        return {
            "approved": True,
            "direction": direction,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "amount": amount,
            "max_risk_usd": self.max_risk_usd,
            "rr_ratio": rr_eval["rr_ratio"],
            "net_profit_usd": rr_eval["net_profit_usd"],
            "net_risk_usd": rr_eval["net_risk_usd"],
            "friction_costs_usd": rr_eval["friction_costs_usd"],
            "target_pivot": target_info
        }

    def open_position(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        amount: float,
        timestamp: str = "",
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Abre a posição com controle bidirecional e stops estruturais."""
        now = timestamp or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.current_position = {
            "symbol": symbol,
            "direction": direction,
            "side": "BUY" if direction == "LONG" else "SELL",
            "entry_price": entry_price,
            "amount": amount,
            "cost_usd": entry_price * amount,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "opened_at": now,
            "highest_price": entry_price,
            "lowest_price": entry_price,
            "trailing_active": False,
            "trailing_stop_price": None,
            "trailing_enabled": bool(self.config.get("trailing_stop_enabled", True)),
            "trailing_act_pct": float(self.config.get("trailing_stop_activation_pct", 1.5)),
            "trailing_call_pct": float(self.config.get("trailing_stop_callback_pct", 0.7)),
            "retest_add_executed": False,
            "decision_timeline": [
                {
                    "time": now,
                    "action": "ENTRADA ESTRUTURAL",
                    "details": f"Entrada em {direction} a ${entry_price:,.2f} | SL: ${stop_loss:,.2f} | TP: ${take_profit:,.2f} | Qtd: {amount}"
                }
            ]
        }
        return self.current_position

    def apply_retest_addition(
        self,
        add_price: float,
        fee_rate: float = 0.0005,
        slippage_rate: float = 0.0002
    ) -> Dict[str, Any]:
        """Aplica aumento de posição se aprovado pelas regras de risco."""
        if not self.has_position():
            return {"success": False, "reason": "Nenhuma posição aberta"}
            
        pos = self.current_position
        if pos.get("retest_add_executed"):
            return {"success": False, "reason": "Aumento no reteste já executado para esta posição"}
            
        recalc = recalculate_retest_addition(
            initial_position=pos,
            add_price=add_price,
            add_ratio=self.retest_add_ratio,
            max_risk_usd=self.max_risk_usd,
            take_profit=pos["take_profit"],
            fee_rate=fee_rate,
            slippage_rate=slippage_rate
        )
        
        if not recalc["allowed"]:
            return {"success": False, "reason": recalc["reason"]}
            
        # Atualiza a posição em andamento
        pos["entry_price"] = recalc["new_avg_price"]
        pos["amount"] = recalc["new_total_amount"]
        pos["cost_usd"] = pos["entry_price"] * pos["amount"]
        pos["retest_add_executed"] = True
        
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        pos["decision_timeline"].append({
            "time": now_str,
            "action": "AUMENTO RETESTE",
            "details": f"Adicionado +{recalc['add_amount']} a ${add_price:,.2f}. Novo PM: ${recalc['new_avg_price']:,.2f} | Novo R:R: 1:{recalc['new_rr_ratio']:.2f}"
        })
        
        return {"success": True, "recalc": recalc}

    def check_exit_triggers(self, current_price: float) -> Optional[Dict[str, Any]]:
        """Verifica saídas por Stop Loss ou Take Profit estruturais (bidirecional)."""
        if not self.has_position():
            return None
            
        pos = self.current_position
        direction = pos["direction"]
        entry = pos["entry_price"]
        amount = pos["amount"]
        sl = pos["stop_loss"]
        tp = pos["take_profit"]
        
        # Monitoramento para LONG
        if direction == "LONG":
            pnl_usd = (current_price - entry) * amount
            pnl_pct = ((current_price - entry) / entry) * 100.0
            
            if current_price <= sl:
                return {
                    "trigger": "STOP_LOSS",
                    "exit_price": current_price,
                    "pnl_usd": round(pnl_usd, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"Stop Loss atingido: ${current_price:,.2f} <= SL ${sl:,.2f}"
                }
            if current_price >= tp:
                return {
                    "trigger": "TAKE_PROFIT",
                    "exit_price": current_price,
                    "pnl_usd": round(pnl_usd, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"Take Profit atingido: ${current_price:,.2f} >= TP ${tp:,.2f}"
                }
                
        # Monitoramento para SHORT
        elif direction == "SHORT":
            pnl_usd = (entry - current_price) * amount
            pnl_pct = ((entry - current_price) / entry) * 100.0
            
            if current_price >= sl:
                return {
                    "trigger": "STOP_LOSS",
                    "exit_price": current_price,
                    "pnl_usd": round(pnl_usd, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"Stop Loss atingido: ${current_price:,.2f} >= SL ${sl:,.2f}"
                }
            if current_price <= tp:
                return {
                    "trigger": "TAKE_PROFIT",
                    "exit_price": current_price,
                    "pnl_usd": round(pnl_usd, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": f"Take Profit atingido: ${current_price:,.2f} <= TP ${tp:,.2f}"
                }
                
        return None

    def close_position(self) -> Optional[Dict[str, Any]]:
        closed = self.current_position
        self.current_position = None
        return closed
