from typing import Optional, Dict, Any

class RiskManager:
    """
    Controlador de risco avançado com suporte a:
    - Stop-Loss percentual
    - Take-Profit (Gain) percentual
    - Trailing Stop dinâmico (ativação após X% de lucro e recuo de Y%)
    - Cálculo de PnL e histórico da operação
    """
    def __init__(self, risk_config: Dict[str, Any]):
        self.config = risk_config
        self.current_position: Optional[Dict[str, Any]] = None

    def update_config(self, risk_config: Dict[str, Any]):
        self.config = risk_config

    def has_position(self) -> bool:
        return self.current_position is not None

    def open_position(self, symbol: str, entry_price: float, amount: float, timestamp: str = "", metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        sl_pct = float(self.config.get("stop_loss_pct", 1.5)) / 100.0
        tp_pct = float(self.config.get("take_profit_pct", 3.0)) / 100.0

        sl_price = entry_price * (1.0 - sl_pct)
        tp_price = entry_price * (1.0 + tp_pct)

        now = timestamp or ""
        self.current_position = {
            "symbol": symbol,
            "entry_price": entry_price,
            "amount": amount,
            "cost_usd": entry_price * amount,
            "stop_loss": sl_price,
            "stop_loss_pct": round(sl_pct * 100, 2),
            "take_profit": tp_price,
            "take_profit_pct": round(tp_pct * 100, 2),
            "opened_at": now,
            "highest_price": entry_price,
            "trailing_active": False,
            "trailing_stop_price": None,
            "trailing_enabled": bool(self.config.get("trailing_stop_enabled", True)),
            "trailing_act_pct": float(self.config.get("trailing_stop_activation_pct", 1.5)),
            "trailing_call_pct": float(self.config.get("trailing_stop_callback_pct", 0.7)),
            "entry_reason": metadata.get("reason", "Rompimento técnico") if metadata else "Rompimento técnico",
            "entry_triggers": metadata.get("breakout_event", "Gatilho de Rompimento") if metadata else "Gatilho de Rompimento",
            "entry_trend": metadata.get("trend", "ALTA") if metadata else "ALTA",
            "decision_timeline": [
                {
                    "time": now,
                    "action": "ENTRADA",
                    "details": f"Entrada em LONG a ${entry_price:.2f} com base em: {metadata.get('breakout_event', 'Sinal') if metadata else 'Sinal de Alta'}"
                }
            ]
        }
        return self.current_position

    def update_active_position_stops(self, sl_pct: Optional[float] = None, tp_pct: Optional[float] = None, trailing_enabled: Optional[bool] = None, trailing_act: Optional[float] = None, trailing_call: Optional[float] = None) -> Dict[str, Any]:
        """Permite regular os stops e trailing diretamente na posição que já está aberta."""
        if not self.has_position():
            raise ValueError("Nenhuma posição aberta no momento.")

        pos = self.current_position
        entry = pos["entry_price"]

        if sl_pct is not None:
            pos["stop_loss_pct"] = float(sl_pct)
            pos["stop_loss"] = entry * (1.0 - (float(sl_pct) / 100.0))

        if tp_pct is not None:
            pos["take_profit_pct"] = float(tp_pct)
            pos["take_profit"] = entry * (1.0 + (float(tp_pct) / 100.0))

        if trailing_enabled is not None:
            pos["trailing_enabled"] = bool(trailing_enabled)

        if trailing_act is not None:
            pos["trailing_act_pct"] = float(trailing_act)

        if trailing_call is not None:
            pos["trailing_call_pct"] = float(trailing_call)
            # Recalcula se o trailing já estiver ativo
            if pos.get("trailing_active") and pos.get("highest_price"):
                pos["trailing_stop_price"] = pos["highest_price"] * (1.0 - (float(trailing_call) / 100.0))

        # Registra a decisão na linha do tempo
        now_str = ""
        import datetime
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        pos.setdefault("decision_timeline", []).append({
            "time": now_str,
            "action": "AJUSTE MANUAL",
            "details": f"Stops ajustados: SL: {pos.get('stop_loss_pct')}% (${pos.get('stop_loss'):.2f}), TP: {pos.get('take_profit_pct')}% (${pos.get('take_profit'):.2f})"
        })

        return pos

    def add_decision_log(self, action: str, details: str):
        if self.has_position():
            import datetime
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.current_position.setdefault("decision_timeline", []).append({
                "time": now_str,
                "action": action,
                "details": details
            })
            if len(self.current_position["decision_timeline"]) > 30:
                self.current_position["decision_timeline"].pop(0)

    def check_exit_triggers(self, current_price: float) -> Optional[Dict[str, Any]]:
        """
        Verifica se o preço atual atingiu Stop-Loss, Take-Profit ou Trailing Stop.
        """
        if not self.has_position():
            return None

        pos = self.current_position
        entry = pos["entry_price"]
        amount = pos["amount"]

        # Atualiza máxima histórica da posição
        if current_price > pos["highest_price"]:
            pos["highest_price"] = current_price

        # Variação do preço atual em relação à entrada
        pnl_pct = ((current_price - entry) / entry) * 100.0
        pnl_usd = (current_price - entry) * amount

        # 1. VERIFICAÇÃO DO TRAILING STOP
        trailing_on = pos.get("trailing_enabled", self.config.get("trailing_stop_enabled", True))
        if trailing_on:
            act_pct = float(pos.get("trailing_act_pct", self.config.get("trailing_stop_activation_pct", 1.5)))
            call_pct = float(pos.get("trailing_call_pct", self.config.get("trailing_stop_callback_pct", 0.7))) / 100.0

            # Verifica se atingiu a porcentagem mínima de lucro para armar o Trailing Stop
            gain_from_entry = ((pos["highest_price"] - entry) / entry) * 100.0
            if gain_from_entry >= act_pct:
                if not pos.get("trailing_active"):
                    pos["trailing_active"] = True
                    self.add_decision_log("TRAILING STOP ARMADO", f"Posição atingiu +{gain_from_entry:.2f}% de ganho. Trailing stop ativado acompanhando a máxima!")

                # O trailing stop é recalculado acompanhando a máxima
                new_trailing_price = pos["highest_price"] * (1.0 - call_pct)
                if pos["trailing_stop_price"] is None or new_trailing_price > pos["trailing_stop_price"]:
                    pos["trailing_stop_price"] = new_trailing_price
                    pos["trailing_stop_price"] = new_trailing_price

            # Se o trailing stop estiver ativo e o preço recuar até ele
            if pos["trailing_active"] and pos["trailing_stop_price"] is not None:
                if current_price <= pos["trailing_stop_price"]:
                    return {
                        "trigger": "TRAILING_STOP",
                        "exit_price": current_price,
                        "entry_price": entry,
                        "amount": amount,
                        "pnl_pct": pnl_pct,
                        "pnl_usd": pnl_usd,
                        "reason": f"Trailing Stop acionado! Máxima: ${pos['highest_price']:.2f} -> Saída: ${current_price:.2f} (Lucro: {pnl_pct:+.2f}%)"
                    }

        # 2. VERIFICAÇÃO DO STOP-LOSS CONVENCIONAL
        if current_price <= pos["stop_loss"]:
            return {
                "trigger": "STOP_LOSS",
                "exit_price": current_price,
                "entry_price": entry,
                "amount": amount,
                "pnl_pct": pnl_pct,
                "pnl_usd": pnl_usd,
                "reason": f"Stop Loss atingido: ${current_price:.2f} <= ${pos['stop_loss']:.2f} ({pnl_pct:.2f}%)"
            }

        # 3. VERIFICAÇÃO DO TAKE-PROFIT (GAIN)
        if current_price >= pos["take_profit"]:
            return {
                "trigger": "TAKE_PROFIT",
                "exit_price": current_price,
                "entry_price": entry,
                "amount": amount,
                "pnl_pct": pnl_pct,
                "pnl_usd": pnl_usd,
                "reason": f"Take Profit atingido: ${current_price:.2f} >= ${pos['take_profit']:.2f} (+{pnl_pct:.2f}%)"
            }

        return None

    def close_position(self) -> Optional[Dict[str, Any]]:
        closed = self.current_position
        self.current_position = None
        return closed
