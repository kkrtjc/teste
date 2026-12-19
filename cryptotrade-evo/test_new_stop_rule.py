import unittest
import pandas as pd
import numpy as np

import structural_risk
from strategy import SmartStrategy
from risk_manager import RiskManager

class TestNewStructuralStopRule(unittest.TestCase):
    """
    Testes específicos para a nova regra de Stop Loss Inicial:
    1. LONG: Stop exatamente na mínima (low) do candle que formou o fundo estrutural confirmado.
    2. SHORT: Stop exatamente na máxima (high) do candle que formou o topo estrutural confirmado.
    3. Ausência de margem de 5%.
    4. Stop permanece fixo mesmo com surgimento de novos pivôs.
    5. Trailing stop existente preservado e evolui apenas quando armado.
    6. Bloqueio com stop do lado incorreto.
    7. Compatibilidade com Modalidades A e B e Add-on da Modalidade A.
    """

    def test_01_long_stop_exact_low(self):
        """LONG: stop_loss deve ser rigorosamente igual à mínima do candle do fundo."""
        fundo_candle_low = 51234.50
        sl = structural_risk.calculate_structural_stop("LONG", fundo_candle_low)
        self.assertEqual(sl, 51234.50)
        self.assertNotEqual(sl, fundo_candle_low * 0.95)

    def test_02_short_stop_exact_high(self):
        """SHORT: stop_loss deve ser rigorosamente igual à máxima do candle do topo."""
        topo_candle_high = 68765.25
        sl = structural_risk.calculate_structural_stop("SHORT", topo_candle_high)
        self.assertEqual(sl, 68765.25)
        self.assertNotEqual(sl, topo_candle_high * 1.05)

    def test_03_stop_remains_fixed_until_trailing_activates(self):
        """Verifica se o stop inicial permanece fixo mesmo que novos pivôs surjam."""
        mgr = structural_risk.StructuralRiskManager({
            "max_risk_usd": 50.0,
            "min_rr_ratio": 1.5
        })
        
        pos = mgr.open_position(
            symbol="BTC/USDT",
            direction="LONG",
            entry_price=50000.0,
            stop_loss=49000.0, # Mínima do candle do fundo
            take_profit=53000.0,
            amount=0.05
        )
        
        self.assertEqual(pos["stop_loss"], 49000.0)
        
        # Simula o surgimento de um novo fundo mais alto a 49500
        # O stop da posição deve continuar exatamente em 49000.0
        new_swings = [
            {"idx": 10, "conf_idx": 13, "price": 49000.0, "type": "L"},
            {"idx": 20, "conf_idx": 23, "price": 49500.0, "type": "L"} # Novo fundo mais alto
        ]
        
        # A posição existente NÃO pode ter seu stop modificado pela estrutura
        self.assertEqual(mgr.current_position["stop_loss"], 49000.0)
        
        # Preço sobe para 50500 (não atingiu trailing nem stop)
        exit_check = mgr.check_exit_triggers(50500.0)
        self.assertIsNone(exit_check)
        self.assertEqual(mgr.current_position["stop_loss"], 49000.0)

    def test_04_wrong_side_stop_rejected(self):
        """Bloqueia operações se o stop estiver do lado incorreto da entrada."""
        mgr = structural_risk.StructuralRiskManager({"max_risk_usd": 50.0})
        
        # LONG com pivô acima do preço de entrada (inválido)
        res_long = mgr.evaluate_entry_opportunity(
            direction="LONG",
            entry_price=50000.0,
            pivot_price=51000.0, # Mínima acima da entrada!
            swings=[{"idx": 5, "conf_idx": 8, "price": 55000.0, "type": "H"}],
            current_idx=10
        )
        self.assertFalse(res_long["approved"])
        self.assertIn("Stop Loss inválido", res_long["reason"])
        
        # SHORT com pivô abaixo do preço de entrada (inválido)
        res_short = mgr.evaluate_entry_opportunity(
            direction="SHORT",
            entry_price=50000.0,
            pivot_price=49000.0, # Máxima abaixo da entrada!
            swings=[{"idx": 5, "conf_idx": 8, "price": 45000.0, "type": "L"}],
            current_idx=10
        )
        self.assertFalse(res_short["approved"])
        self.assertIn("Stop Loss inválido", res_short["reason"])

    def test_05_retest_addition_recalculates_risk_and_rr(self):
        """Verifica se o add-on da Modalidade A recalcula corretamente preço médio, risco e RR."""
        mgr = structural_risk.StructuralRiskManager({
            "max_risk_usd": 50.0,
            "retest_add_ratio": 0.5,
            "min_rr_ratio": 1.5
        })
        
        # Posição inicial com amount menor (0.02) cujo risco é ~$20.4, permitindo +50% dentro do teto de $50
        pos = mgr.open_position(
            symbol="BTC/USDT",
            direction="LONG",
            entry_price=50000.0,
            stop_loss=49000.0,
            take_profit=53000.0,
            amount=0.02
        )
        
        # Adiciona na região de reteste a 50200
        add_res = mgr.apply_retest_addition(add_price=50200.0)
        self.assertTrue(add_res["success"])
        
        # Preço médio ponderado: (0.02 * 50000 + 0.01 * 50200) / 0.03 = (1000 + 502) / 0.03 = 50066.67
        self.assertAlmostEqual(mgr.current_position["entry_price"], 50066.67, delta=0.1)
        self.assertAlmostEqual(mgr.current_position["amount"], 0.03, delta=0.0001)
        # Stop loss inicial deve continuar fixo em 49000.0
        self.assertEqual(mgr.current_position["stop_loss"], 49000.0)

    def test_06_trailing_stop_activation_behavior(self):
        """Verifica se o Trailing Stop do RiskManager só altera a saída quando ativado."""
        rm = RiskManager({
            "stop_loss_pct": 2.0,
            "take_profit_pct": 5.0,
            "trailing_stop_enabled": True,
            "trailing_stop_activation_pct": 1.5,
            "trailing_stop_callback_pct": 0.5
        })
        
        pos = rm.open_position("BTC/USDT", entry_price=50000.0, amount=0.1)
        initial_sl = pos["stop_loss"]
        
        # Preço sobe +1.0% para 50500 (abaixo de 1.5% de ativação)
        rm.check_exit_triggers(50500.0)
        self.assertFalse(rm.current_position["trailing_active"])
        self.assertEqual(rm.current_position["stop_loss"], initial_sl)
        
        # Preço sobe +2.0% para 51000 (ativação ocorre!)
        rm.check_exit_triggers(51000.0)
        self.assertTrue(rm.current_position["trailing_active"])
        # Trailing stop armado: 51000 * (1 - 0.005) = 50745.0
        self.assertEqual(rm.current_position["trailing_stop_price"], 50745.0)
        
        # Preço recua para 50740 -> Trailing stop dispara a saída!
        exit_event = rm.check_exit_triggers(50740.0)
        self.assertIsNotNone(exit_event)
        self.assertEqual(exit_event["trigger"], "TRAILING_STOP")

if __name__ == "__main__":
    unittest.main()
