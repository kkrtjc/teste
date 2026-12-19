"""
Bateria de Testes Automatizados - Etapa 2: Linhas de Tendência (LTA/LTB), Rompimentos e Máquinas de Estados
Verifica:
1. Construção matemática correta de LTA (slope > 0) e LTB (slope < 0) com pivôs confirmados.
2. Ausência estrita de Look-Ahead Bias (pivôs futuros ou não confirmados não entram no cálculo).
3. Rompimentos válidos confirmados pelo fechamento do candle vs falsos rompimentos de pavio.
4. Modalidade A (Reversão): entrada imediata no rompimento de LTB/LTA para LONG e SHORT.
5. Modalidade A (Reteste Opcional): acionamento de aumento de posição apenas com retorno, rejeição e retomada.
6. Modalidade B (Continuação): proibição estrita de entrada no rompimento e autorização apenas após reteste válido.
7. Separação e independência absoluta entre as duas máquinas de estados.
"""
import unittest
import pandas as pd
import numpy as np

import structure
import trend_and_retest


class TestTrendAndRetestEtapa2(unittest.TestCase):

    def setUp(self):
        # Cria uma série sintética controlada de 100 velas
        np.random.seed(10)
        n = 100
        timestamps = [1700000000000 + i * 300000 for i in range(n)] # velas de 5m
        
        # Cria velas base com volatilidade controlada
        self.df_base = pd.DataFrame({
            "timestamp": timestamps,
            "open": [50000.0] * n,
            "high": [50100.0] * n,
            "low": [49900.0] * n,
            "close": [50000.0] * n,
            "volume": [100.0] * n
        })

    def test_01_trendline_construction_strict_causality(self):
        """Verifica construção de LTB e LTA e ausência de look-ahead bias."""
        # Simula histórico de pivôs confirmados:
        # H1 no candle #10 (preço 52000, conf em #13)
        # H2 no candle #30 (preço 51000, conf em #33) -> Topos descendentes (LTB)
        # L1 no candle #15 (preço 49000, conf em #18)
        # L2 no candle #35 (preço 49500, conf em #38) -> Fundos ascendentes (LTA)
        swings = [
            {"idx": 10, "conf_idx": 13, "price": 52000.0, "type": "H", "label": "H"},
            {"idx": 15, "conf_idx": 18, "price": 49000.0, "type": "L", "label": "L"},
            {"idx": 30, "conf_idx": 33, "price": 51000.0, "type": "H", "label": "LH"},
            {"idx": 35, "conf_idx": 38, "price": 49500.0, "type": "L", "label": "HL"},
        ]
        
        # Teste 1: No candle #32, H2 ainda NÃO foi confirmado (conf_idx=33). LTB não pode existir!
        tls_before = trend_and_retest.build_trendlines(swings, current_idx=32, atr_val=200.0)
        self.assertIsNone(tls_before["ltb"], "Falha: LTB traçada antes da confirmação temporal de H2!")
        
        # Teste 2: No candle #33, H2 foi confirmado. LTB DEVE ser traçada!
        tls_at_conf = trend_and_retest.build_trendlines(swings, current_idx=33, atr_val=200.0)
        self.assertIsNotNone(tls_at_conf["ltb"])
        ltb = tls_at_conf["ltb"]
        self.assertLess(ltb["slope"], 0, "A inclinação da LTB deve ser estritamente negativa")
        
        # Verifica cálculo de preço da linha no candle #30: deve ser exatamente $51.000,00
        preco_na_linha_30 = ltb["slope"] * 30 + ltb["intercept"]
        self.assertAlmostEqual(preco_na_linha_30, 51000.0, places=4)
        
        # Teste 3: No candle #38, L2 foi confirmado. LTA DEVE ser traçada com inclinação positiva!
        tls_lta = trend_and_retest.build_trendlines(swings, current_idx=38, atr_val=200.0)
        self.assertIsNotNone(tls_lta["lta"])
        lta = tls_lta["lta"]
        self.assertGreater(lta["slope"], 0, "A inclinação da LTA deve ser estritamente positiva")

    def test_02_breakout_candle_close_confirmation(self):
        """O rompimento exige fechamento além da linha; falso rompimento de pavio é rejeitado."""
        df = self.df_base.copy()
        # Define LTB com valor no candle #50 = 50050.0 e no candle #49 = 50100.0
        ltb = {
            "type": "LTB",
            "slope": -50.0,
            "intercept": 52550.0, # no idx 49: 50100; no idx 50: 50050
            "valid": True
        }
        
        # Cenário A: Pavio fura a linha, mas o fechamento volta abaixo dela (Falso rompimento)
        df.loc[49, ["open", "high", "low", "close"]] = [49950.0, 50080.0, 49900.0, 50000.0]
        df.loc[50, ["open", "high", "low", "close"]] = [50000.0, 50200.0, 49950.0, 50020.0] # High 50200 > 50050, mas Close 50020 < 50050
        
        res_false = trend_and_retest.evaluate_trendline_breakout(df, ltb, candle_idx=50)
        self.assertFalse(res_false["broken"], "Pavio sem fechamento além da linha NÃO pode ser rompimento!")
        
        # Cenário B: Fechamento real e consolidado acima da linha (Rompimento Válido)
        df.loc[50, ["open", "high", "low", "close"]] = [50000.0, 50250.0, 49980.0, 50150.0] # Close 50150 > 50050
        res_valid = trend_and_retest.evaluate_trendline_breakout(df, ltb, candle_idx=50)
        self.assertTrue(res_valid["broken"])
        self.assertEqual(res_valid["direction"], "LONG")
        self.assertEqual(res_valid["side"], "BUY")

    def test_03_modalidade_a_immediate_entry_and_optional_retest(self):
        """Modalidade A entra no rompimento da linha e permite aumento posterior no reteste."""
        df = self.df_base.copy()
        
        ltb = {
            "type": "LTB",
            "slope": -20.0,
            "intercept": 51000.0,
            "valid": True
        }
        trendlines = {"ltb": ltb, "lta": None}
        
        sm_a = trend_and_retest.StateMachineModalidadeA(allow_retest_add=True)
        
        # Candle 40: Abaixo da linha (51000 - 800 = 50200)
        df.loc[40, ["open", "high", "low", "close"]] = [50000.0, 50150.0, 49950.0, 50100.0]
        # Candle 41: Rompe e fecha acima (linha em 51000 - 820 = 50180; close = 50250)
        df.loc[41, ["open", "high", "low", "close"]] = [50100.0, 50300.0, 50080.0, 50250.0]
        
        evt1 = sm_a.process_candle(df, candle_idx=41, trendlines=trendlines, atr_val=150.0)
        self.assertEqual(evt1["action"], "ENTER_POSITION")
        self.assertEqual(evt1["modalidade"], "A_REVERSAO")
        self.assertEqual(evt1["direction"], "LONG")
        self.assertEqual(sm_a.state, "WAITING_RETEST_ADD")
        
        # Candles 42 a 44: Preço retorna à linha (linha em ~50120), deixa pavio inferior e fecha verde
        # Linha no candle 44 = 51000 - 880 = 50120. ATR=150 -> Zona tolerância [50045 a 50195]
        df.loc[44, ["open", "high", "low", "close"]] = [50110.0, 50200.0, 50080.0, 50180.0]
        
        evt2 = sm_a.process_candle(df, candle_idx=44, trendlines=trendlines, atr_val=150.0)
        self.assertEqual(evt2["action"], "ADD_POSITION_RETEST")
        self.assertEqual(evt2["direction"], "LONG")
        self.assertTrue(sm_a.retest_add_executed)
        
        # Teste de proteção contra re-entradas duplicadas:
        evt3 = sm_a.process_candle(df, candle_idx=45, trendlines=trendlines, atr_val=150.0)
        self.assertEqual(evt3["action"], "NONE", "Não pode adicionar posição duas vezes no mesmo evento!")

    def test_04_modalidade_b_mandatory_retest_and_no_immediate_entry(self):
        """Modalidade B NUNCA entra no rompimento inicial e exige reteste obrigatório."""
        df = self.df_base.copy()
        
        # Suponha topo estrutural em 50500 no candle #20 (confirmado em #23)
        swings = [
            {"idx": 20, "conf_idx": 23, "price": 50500.0, "type": "H", "label": "HH"}
        ]
        
        sm_b = trend_and_retest.StateMachineModalidadeB(max_wait_bars=15, retest_tol_atr=0.5)
        
        # Candle 30: rompe o topo de 50500 fechando em 50600
        df.loc[29, ["open", "high", "low", "close"]] = [50400.0, 50480.0, 50350.0, 50450.0]
        df.loc[30, ["open", "high", "low", "close"]] = [50450.0, 50650.0, 50420.0, 50600.0]
        
        evt1 = sm_b.process_candle(df, candle_idx=30, swings=swings, atr_val=100.0)
        
        # REGRA CRÍTICA: NÃO pode entrar no rompimento!
        self.assertEqual(evt1["action"], "BREAKOUT_DETECTED")
        self.assertNotEqual(evt1["action"], "ENTER_POSITION")
        self.assertEqual(sm_b.state, "PENDING_RETEST")
        
        # Candle 31: Subindo mais sem reteste -> NENHUMA entrada autorizada
        df.loc[31, ["open", "high", "low", "close"]] = [50600.0, 50750.0, 50580.0, 50700.0]
        evt2 = sm_b.process_candle(df, candle_idx=31, swings=swings, atr_val=100.0)
        self.assertEqual(evt2["action"], "NONE")
        
        # Candle 32: Retorna na região de 50500 (zona: 50500 +- 50), testa 50480 com pavio e fecha verde em 50540
        df.loc[32, ["open", "high", "low", "close"]] = [50510.0, 50560.0, 50480.0, 50540.0]
        evt3 = sm_b.process_candle(df, candle_idx=32, swings=swings, atr_val=100.0)
        
        # Agora sim a entrada deve ser autorizada com confirmação de retomada!
        self.assertEqual(evt3["action"], "ENTER_POSITION")
        self.assertEqual(evt3["modalidade"], "B_CONTINUACAO")
        self.assertEqual(evt3["direction"], "LONG")
        self.assertEqual(evt3["side"], "BUY")

    def test_05_modalidade_short_symmetry(self):
        """Verifica a simetria perfeita para operações de VENDA (SHORT)."""
        df = self.df_base.copy()
        
        # Fundo estrutural em 49500 rompido para baixo
        swings = [
            {"idx": 20, "conf_idx": 23, "price": 49500.0, "type": "L", "label": "LL"}
        ]
        
        sm_b_short = trend_and_retest.StateMachineModalidadeB()
        
        # Rompe 49500 para baixo fechando em 49400
        df.loc[29, ["open", "high", "low", "close"]] = [49600.0, 49650.0, 49520.0, 49550.0]
        df.loc[30, ["open", "high", "low", "close"]] = [49550.0, 49560.0, 49380.0, 49400.0]
        
        evt_break = sm_b_short.process_candle(df, candle_idx=30, swings=swings, atr_val=100.0)
        self.assertEqual(evt_break["action"], "BREAKOUT_DETECTED")
        self.assertEqual(evt_break["direction"], "SHORT")
        
        # Reteste da resistência rompida (testa 49520 com pavio superior e fecha vermelha em 49460)
        df.loc[31, ["open", "high", "low", "close"]] = [49480.0, 49520.0, 49440.0, 49460.0]
        evt_entry = sm_b_short.process_candle(df, candle_idx=31, swings=swings, atr_val=100.0)
        
        self.assertEqual(evt_entry["action"], "ENTER_POSITION")
        self.assertEqual(evt_entry["modalidade"], "B_CONTINUACAO")
        self.assertEqual(evt_entry["direction"], "SHORT")
        self.assertEqual(evt_entry["side"], "SELL")


if __name__ == "__main__":
    unittest.main()
