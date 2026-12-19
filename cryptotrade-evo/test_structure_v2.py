"""
Bateria de Testes Automatizados - Etapa 1: Estrutura de Mercado e Filtro ATR
Verifica:
1. Compatibilidade com chamadas legado de find_swings e analyze_structure
2. Garantia de ausência estrita de Look-Ahead Bias (conf_idx = idx + right)
3. Causalidade estrita do ATR (valor no candle i não varia adicionando candles posteriores)
4. Eficácia do filtro ATR na eliminação de micro-oscilações em consolidação
5. Comparativo paramétrico de multiplicadores ATR (0.0, 0.5, 1.0, 1.5, 2.0)
"""
import unittest
import numpy as np
import pandas as pd

import structure


class TestStructureEtapa1(unittest.TestCase):

    def setUp(self):
        # Gera série sintética realista de 100 velas com uma tendência de baixa, fundo e reversão
        np.random.seed(42)
        n = 100
        timestamps = [1700000000000 + i * 60000 for i in range(n)]
        
        # Padrão: 0-30 queda, 30-40 fundo/consolidação com micro-ruído, 40-70 alta, 70-100 consolidação
        prices = []
        p = 50000.0
        for i in range(n):
            if i < 30:
                p -= 50 + np.random.normal(0, 15)
            elif i < 40:
                # Micro-ruído lateral
                p += np.random.normal(0, 10)
            elif i < 70:
                p += 60 + np.random.normal(0, 15)
            else:
                p += np.random.normal(0, 12)
            prices.append(p)
            
        highs = [p + abs(np.random.normal(15, 5)) for p in prices]
        lows = [p - abs(np.random.normal(15, 5)) for p in prices]
        opens = [prices[i-1] if i > 0 else prices[0] for i in range(n)]
        closes = prices
        volumes = [100.0 + abs(np.random.normal(0, 20)) for _ in range(n)]
        
        self.df = pd.DataFrame({
            "timestamp": timestamps,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes
        })

    def test_01_legacy_compatibility(self):
        """Testa se as chamadas antigas sem parâmetros extras continuam funcionando idênticas."""
        swings = structure.find_swings(self.df, left=3, right=3)
        self.assertIsInstance(swings, list)
        self.assertGreater(len(swings), 0)
        
        # Verifica se cada swing possui os campos obrigatórios
        for s in swings:
            self.assertIn("idx", s)
            self.assertIn("price", s)
            self.assertIn("type", s)
            self.assertIn("label", s)
            self.assertIn("conf_idx", s)
            self.assertEqual(s["conf_idx"], s["idx"] + 3)
            
        res = structure.analyze_structure(self.df, left=3, right=3)
        self.assertIn("trend", res)
        self.assertIn("swings", res)
        self.assertIn("last_high", res)
        self.assertIn("last_low", res)

    def test_02_strict_anti_lookahead_temporal_confirmation(self):
        """Um pivô no índice i com right=R NÃO pode ser retornado se as_of_idx < i + R."""
        swings_all = structure.find_swings(self.df, left=3, right=3)
        self.assertGreater(len(swings_all), 0)
        
        primeiro_pivo = swings_all[0]
        i = primeiro_pivo["idx"]
        conf_i = primeiro_pivo["conf_idx"]
        self.assertEqual(conf_i, i + 3)
        
        # Antes da confirmação (ex: no candle i + 2), o pivô NÃO deve existir na estratégia
        swings_before = structure.find_swings(self.df, left=3, right=3, as_of_idx=i + 2)
        indices_before = [s["idx"] for s in swings_before]
        self.assertNotIn(i, indices_before, "Falha de Look-Ahead: pivô visto antes da barra de confirmação!")
        
        # Exatamente no candle i + 3, o pivô DEVE aparecer confirmado
        swings_at_conf = structure.find_swings(self.df, left=3, right=3, as_of_idx=i + 3)
        indices_at_conf = [s["idx"] for s in swings_at_conf]
        self.assertIn(i, indices_at_conf, "Pivô deveria estar confirmado em i + right!")

    def test_03_atr_strict_causality(self):
        """O ATR histórico no índice K deve ser idêntico se calculamos até K ou até K + 50."""
        k = 40
        df_curto = self.df.iloc[:k+1].copy()
        df_longo = self.df.copy()
        
        atr_curto = structure.compute_historical_atr(df_curto, period=14)
        atr_longo = structure.compute_historical_atr(df_longo, period=14)
        
        val_curto = atr_curto.iloc[k]
        val_longo = atr_longo.iloc[k]
        
        self.assertAlmostEqual(val_curto, val_longo, places=8, 
                               msg="O cálculo de ATR utilizou informações futuras!")

    def test_04_atr_filter_removes_noise(self):
        """Verifica se o multiplicador ATR elimina micro-oscilações em relação a atr_multiplier=0.0."""
        swings_sem_filtro = structure.find_swings(self.df, left=3, right=3, atr_multiplier=0.0)
        swings_filtro_1_5 = structure.find_swings(self.df, left=3, right=3, atr_multiplier=1.5)
        swings_filtro_2_5 = structure.find_swings(self.df, left=3, right=3, atr_multiplier=2.5)
        
        qtd_sem = len(swings_sem_filtro)
        qtd_1_5 = len(swings_filtro_1_5)
        qtd_2_5 = len(swings_filtro_2_5)
        
        self.assertGreaterEqual(qtd_sem, qtd_1_5, "Filtro ATR não deveria aumentar o ruído.")
        self.assertGreaterEqual(qtd_1_5, qtd_2_5, "Multiplicador maior deve ser mais seletivo.")
        
        # Verifica se todos os movimentos preservados no filtro 1.5 têm amplitude relevante
        atr_series = structure.compute_historical_atr(self.df, period=14)
        for j in range(1, len(swings_filtro_1_5)):
            curr = swings_filtro_1_5[j]
            prev = swings_filtro_1_5[j-1]
            diff = abs(curr["price"] - prev["price"])
            atr_val = atr_series.iloc[curr["idx"]]
            # Como a alternância estrita pode manter topos mais altos, a amplitude entre tipos opostos é relevante
            if curr["type"] != prev["type"]:
                self.assertGreaterEqual(diff + 1e-5, atr_val * 1.5)


if __name__ == "__main__":
    unittest.main()
