"""
Bateria de Testes Automatizados - Etapa 5: Integração Completa da Estratégia na SmartStrategy
Testa com dados e pivôs realisticamente oscilantes:
1. Resolução de conflito macro (1D vs 4H).
2. Confirmação de tendência (1H e 15m).
3. Fluxo integrado LONG por Reversão (Modalidade A).
4. Fluxo integrado LONG por Continuação (Modalidade B com reteste).
5. Aumento opcional de posição por reteste na Modalidade A.
6. Rejeição obrigatória quando R:R líquido < 1.5.
"""
import unittest
import pandas as pd
import numpy as np

from strategy import SmartStrategy
from bidirectional_execution import MarketFilterValidator


def generate_structured_series(pattern: str, base: float = 50000.0, length: int = 100) -> pd.DataFrame:
    """Gera séries com ondas oscilatórias nítidas para topos e fundos confirmados."""
    np.random.seed(42)
    timestamps = [1700000000000 + i * 300000 for i in range(length)]
    closes = []
    
    for i in range(length):
        drift = (i * 20.0) if pattern == "ALTA" else (-(i * 20.0) if pattern == "BAIXA" else 0.0)
        cycle = 400.0 * np.sin(i * 0.4)
        c = base + drift + cycle
        closes.append(c)
        
    highs = [c + 60.0 for c in closes]
    lows = [c - 60.0 for c in closes]
    opens = [closes[i-1] if i > 0 else closes[0] for i in range(length)]
    
    return pd.DataFrame({
        "timestamp": timestamps,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": [100.0] * length
    })


class TestSmartStrategyEtapa5(unittest.TestCase):

    def setUp(self):
        self.settings = {
            "symbol": "BTC/USDT",
            "timeframe": "5m",
            "retest_add_enabled": True,
            "max_retest_bars": 15,
            "max_wait_bars_retest": 20,
            "retest_tol_atr": 0.5,
            "atr_multiplier": 1.0,
            "risk_management": {
                "max_risk_usd": 30.0,
                "min_rr_ratio": 1.5,
                "retest_add_ratio": 0.5
            }
        }
        self.validator = MarketFilterValidator({
            "symbol": "BTC/USDT",
            "limits": {
                "amount": {"min": 0.001, "max": 100.0},
                "price": {"min": 0.1, "max": 1000000.0},
                "cost": {"min": 5.0}
            },
            "precision": {"amount": 3, "price": 2}
        })
        self.strategy = SmartStrategy(self.settings, self.validator)

    def test_01_macro_conflict_resolution(self):
        """Conflito entre 1D (ALTA) e 4H (BAIXA) suspende operações (retorna CONFLITO)."""
        df_1d = generate_structured_series("ALTA", 50000.0, 100)
        df_4h = generate_structured_series("BAIXA", 50000.0, 100)
        
        macro_tr, desc = self.strategy.evaluate_macro_trend(df_1d, df_4h)
        self.assertEqual(macro_tr, "CONFLITO")
        self.assertIn("Conflito Macro", desc)

    def test_02_confirmation_alignment(self):
        """1H e 15m alinhados em alta retornam ALTA confirmada."""
        df_1h = generate_structured_series("ALTA", 50000.0, 100)
        df_15m = generate_structured_series("ALTA", 50000.0, 100)
        
        conf_tr, desc = self.strategy.evaluate_confirmation(df_1h, df_15m)
        self.assertEqual(conf_tr, "ALTA")
        self.assertIn("confirmada", desc.lower())

    def test_03_integrated_long_reversal_flow_modalidade_a(self):
        """Fluxo integrado: Rompimento de LTB com 5m gerando sinal BUY (Modalidade A)."""
        mtf_dfs = {
            "1d": generate_structured_series("BAIXA", 55000.0, 100),
            "4h": generate_structured_series("BAIXA", 54000.0, 100),
            "1h": generate_structured_series("BAIXA", 52000.0, 100),
            "15m": generate_structured_series("BAIXA", 51000.0, 100),
        }
        
        df_5m = generate_structured_series("BAIXA", base=55000.0, length=80)
        # Cria topo estrutural alto em 65.500 no candle 4 (confirmado em 7) -> Alvo Take Profit!
        for offset, h in [(-3, 62000), (-2, 63500), (-1, 64500), (0, 65500), (1, 64500), (2, 63500), (3, 62000)]:
            df_5m.loc[4 + offset, ["open", "high", "low", "close"]] = [h - 100, h, h - 200, h - 50]

        # Candle 64: fecha abaixo da LTB (54100 < 54163)
        df_5m.loc[64, ["open", "high", "low", "close"]] = [54000.0, 54150.0, 53950.0, 54100.0]
        # Candle 65: rompe acima da LTB e acima do topo 19 fechando em 55200
        # Entrada: 55200, SL: fundo 59 (53360 * 0.95 = 50692 -> dist SL = 4508)
        # Alvo TP: 65500 (dist TP = 10300) -> RR = 10300 / 4508 = 2.28 >= 1.5!
        df_5m.loc[65, ["open", "high", "low", "close"]] = [54100.0, 55250.0, 54050.0, 55200.0]
        
        mtf_dfs["5m"] = df_5m
        
        signal, meta = self.strategy.evaluate(mtf_dfs, candle_idx_5m=65)
        
        self.assertEqual(signal, "BUY")
        self.assertEqual(meta["direction"], "LONG")
        self.assertEqual(meta["modalidade"], "A_REVERSAO")
        self.assertAlmostEqual(meta["stop_loss"], 53360.3, delta=1.0)
        self.assertEqual(meta["take_profit"], 65500.0)
        self.assertGreaterEqual(meta["rr_ratio"], 1.5)
        self.assertGreater(meta["amount"], 0)

    def test_04_mandatory_retest_continuation_flow_modalidade_b(self):
        """Fluxo integrado: Modalidade B rejeita entrada no rompimento e autoriza no reteste."""
        mtf_dfs = {
            "1d": generate_structured_series("ALTA", 50000.0, 100),
            "4h": generate_structured_series("ALTA", 51000.0, 100),
            "1h": generate_structured_series("ALTA", 52000.0, 100),
            "15m": generate_structured_series("ALTA", 52500.0, 100),
        }
        
        n = 80
        timestamps = [1700000000000 + i * 300000 for i in range(n)]
        df_5m = pd.DataFrame({
            "timestamp": timestamps,
            "open": [52000.0] * n,
            "high": [52100.0] * n,
            "low": [51900.0] * n,
            "close": [52000.0] * n,
            "volume": [100.0] * n
        })
        
        # Alvo estrutural alto em 62.000 no candle 5 (confirmado em 8)
        df_5m.loc[5, ["open", "high", "low", "close"]] = [61800.0, 62000.0, 61700.0, 61900.0]
        # Fundo em 51000 no candle 15 (confirmado em 18) -> SL = 51000 * 0.95 = 48450
        df_5m.loc[15, ["open", "high", "low", "close"]] = [51200.0, 51300.0, 51000.0, 51100.0]
        # Topo estrutural prévio em 53000 no candle 25 (confirmado em 28)
        df_5m.loc[25, ["open", "high", "low", "close"]] = [52800.0, 53000.0, 52700.0, 52900.0]
        
        # Candle 40: rompe o topo de 53000 fechando em 53200
        df_5m.loc[39, ["open", "high", "low", "close"]] = [52800.0, 52950.0, 52750.0, 52900.0]
        df_5m.loc[40, ["open", "high", "low", "close"]] = [52900.0, 53300.0, 52850.0, 53200.0]
        
        mtf_dfs["5m"] = df_5m
        
        # 1. No candle 40 (rompimento), a estratégia DEVE RETORNAR HOLD (esperando reteste)
        signal_break, meta_break = self.strategy.evaluate(mtf_dfs, candle_idx_5m=40)
        self.assertEqual(signal_break, "HOLD")
        self.assertIn("Aguardando", meta_break["reason"])
        
        # 2. Candle 42: Retorna em 53000 com rejeição e fecha verde em 53100
        # Entrada: 53100, SL: 48450 (dist SL = 4650), Alvo TP: 62000 (dist TP = 8900)
        # RR = 8900 / 4650 = 1.91 >= 1.5!
        df_5m.loc[42, ["open", "high", "low", "close"]] = [53050.0, 53150.0, 52980.0, 53100.0]
        signal_entry, meta_entry = self.strategy.evaluate(mtf_dfs, candle_idx_5m=42)
        
        self.assertEqual(signal_entry, "BUY")
        self.assertEqual(meta_entry["direction"], "LONG")
        self.assertEqual(meta_entry["modalidade"], "B_CONTINUACAO")
        self.assertEqual(meta_entry["stop_loss"], 51000.0)
        self.assertEqual(meta_entry["take_profit"], 62000.0)
        self.assertGreaterEqual(meta_entry["rr_ratio"], 1.5)

    def test_05_retest_addition_signal_modalidade_a(self):
        """Verifica se após a entrada da Modalidade A, o reteste gera sinal 'ADD'."""
        mtf_dfs = {
            "1d": generate_structured_series("BAIXA", 55000.0, 100),
            "4h": generate_structured_series("BAIXA", 54000.0, 100),
            "1h": generate_structured_series("BAIXA", 52000.0, 100),
            "15m": generate_structured_series("BAIXA", 51000.0, 100),
        }
        
        self.strategy.sm_a.state = "WAITING_RETEST_ADD"
        self.strategy.sm_a.active_trade = {"direction": "LONG", "side": "BUY", "entry_idx": 40}
        self.strategy.sm_a.breakout_line = {"slope": 0.0, "intercept": 50000.0}
        self.strategy.sm_a.breakout_candle_idx = 40
        
        n = 50
        timestamps = [1700000000000 + i * 300000 for i in range(n)]
        df_5m = pd.DataFrame({
            "timestamp": timestamps,
            "open": [50050.0] * n,
            "high": [50150.0] * n,
            "low": [49980.0] * n,
            "close": [50080.0] * n,
            "volume": [100.0] * n
        })
        mtf_dfs["5m"] = df_5m
        
        signal, meta = self.strategy.evaluate(mtf_dfs, candle_idx_5m=44)
        self.assertEqual(signal, "ADD")
        self.assertEqual(meta["action"], "ADD_POSITION_RETEST")
        self.assertEqual(meta["direction"], "LONG")

    def test_06_insufficient_risk_reward_rejection(self):
        """Se o alvo estrutural oferecer R:R líquido < 1.5, a estratégia bloqueia a entrada."""
        mtf_dfs = {
            "1d": generate_structured_series("BAIXA", 55000.0, 100),
            "4h": generate_structured_series("BAIXA", 54000.0, 100),
            "1h": generate_structured_series("BAIXA", 52000.0, 100),
            "15m": generate_structured_series("BAIXA", 51000.0, 100),
        }
        
        # Série natural onde o alvo acima de 54800 é o candle 19 (55067.2 -> ganho de apenas 267 USD)
        # enquanto o SL está a ~4100 USD (RR líquido ~ 0.06 < 1.5)
        df_5m = generate_structured_series("BAIXA", base=55000.0, length=80)
        df_5m.loc[64, ["open", "high", "low", "close"]] = [54000.0, 54150.0, 53950.0, 54100.0]
        df_5m.loc[65, ["open", "high", "low", "close"]] = [54100.0, 54850.0, 54050.0, 54800.0]
        
        mtf_dfs["5m"] = df_5m
        
        signal, meta = self.strategy.evaluate(mtf_dfs, candle_idx_5m=65)
        self.assertEqual(signal, "HOLD")
        self.assertIn("reprovado pela Gestão de Risco", meta["reason"])


if __name__ == "__main__":
    unittest.main()
