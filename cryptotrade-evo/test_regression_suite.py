"""
Bateria de Testes de Regressão Geral do Sistema
Garante que todos os módulos existentes continuam 100% funcionais após a Etapa 1:
- indicators.py
- analysis.py
- strategy.py
- risk_manager.py
- exchange.py (modo Paper Trading)
"""
import unittest
import pandas as pd
import numpy as np

import indicators
import structure
import analysis
from strategy import SmartStrategy
from risk_manager import RiskManager
from exchange import ExchangeService


class TestSystemRegression(unittest.TestCase):

    def setUp(self):
        np.random.seed(123)
        n = 150
        timestamps = [1700000000000 + i * 60000 for i in range(n)]
        p = 60000.0
        prices = []
        for _ in range(n):
            p += np.random.normal(5, 40)
            prices.append(p)
            
        self.df = pd.DataFrame({
            "timestamp": timestamps,
            "open": [prices[i-1] if i > 0 else prices[0] for i in range(n)],
            "high": [p + abs(np.random.normal(25, 10)) for p in prices],
            "low": [p - abs(np.random.normal(25, 10)) for p in prices],
            "close": prices,
            "volume": [500.0 + abs(np.random.normal(0, 100)) for _ in range(n)]
        })
        
        self.mock_settings = {
            "symbol": "BTC/USDT",
            "timeframe": "15m",
            "mode": "paper",
            "market_type": "future",
            "leverage": 10,
            "moving_averages": [
                {"id": 1, "type": "EMA", "period": 9, "enabled": True},
                {"id": 2, "type": "EMA", "period": 21, "enabled": True},
                {"id": 3, "type": "SMA", "period": 50, "enabled": True}
            ],
            "risk_management": {
                "position_size_usd": 100.0,
                "stop_loss_pct": 1.5,
                "take_profit_pct": 3.0,
                "trailing_stop_enabled": True,
                "trailing_stop_activation_pct": 1.0,
                "trailing_stop_callback_pct": 0.5
            }
        }

    def test_01_indicators_attachment(self):
        df_ind = indicators.attach_technical_indicators(self.df, self.mock_settings)
        self.assertIn("ma_1_ema_9", df_ind.columns)
        self.assertIn("ma_2_ema_21", df_ind.columns)
        self.assertIn("bb_upper", df_ind.columns)
        self.assertIn("bb_middle", df_ind.columns)
        self.assertIn("bb_lower", df_ind.columns)

    def test_02_analysis_module(self):
        df_ind = indicators.attach_technical_indicators(self.df, self.mock_settings)
        res = analysis.analyze_timeframe("15m", df_ind, self.mock_settings)
        self.assertIn("bias", res)
        self.assertIn("strength", res)
        self.assertIn("structure", res)
        self.assertIn("volume", res)

    def test_03_strategy_evaluation(self):
        df_ind = indicators.attach_technical_indicators(self.df, self.mock_settings)
        strategy = SmartStrategy(self.mock_settings)
        signal, meta = strategy.evaluate(df_ind)
        self.assertIn(signal, ["BUY", "SELL", "HOLD"])
        self.assertIn("checklist", meta)

    def test_04_risk_manager_paper(self):
        rm = RiskManager(self.mock_settings["risk_management"])
        self.assertFalse(rm.has_position())
        
        pos = rm.open_position("BTC/USDT", entry_price=60000.0, amount=0.01)
        self.assertTrue(rm.has_position())
        self.assertAlmostEqual(pos["stop_loss"], 60000.0 * 0.985)
        self.assertAlmostEqual(pos["take_profit"], 60000.0 * 1.03)

    def test_05_exchange_service_paper(self):
        exch = ExchangeService(self.mock_settings)
        self.assertTrue(exch.is_paper)
        order = exch.execute_buy("BTC/USDT", margin_usd=100.0, current_price=60000.0)
        self.assertEqual(order["side"], "buy")
        self.assertTrue(order["paper"])


if __name__ == "__main__":
    unittest.main()
