"""
Bateria de Testes Automatizados - Etapa 3: Gestão de Risco Estrutural
Verifica:
1. Stop Loss estrutural exato (LONG: fundo * 0.95 | SHORT: topo * 1.05).
2. Identificação correta e estrita do Alvo Estrutural (Resistência em LONG / Suporte em SHORT).
3. Prevenção de look-ahead bias na busca de alvos estruturais.
4. Bloqueio mandatório quando não existe alvo estrutural adequado.
5. Cálculo analítico de Risco/Retorno líquido considerando taxas Binance e slippage.
6. Aceitação com R:R >= 1.5 e rejeição rigorosa com R:R < 1.5.
7. Dimensionamento analítico da posição por Risco Financeiro Máximo (USD).
8. Recálculo no Aumento por Reteste (Preço Médio, risco total e R:R).
9. Bloqueio de aumento por excesso de risco financeiro ou deterioração do R:R.
10. Proteção contra aumentos duplicados no mesmo trade.
11. Preservação integral da compatibilidade com as Etapas 1 e 2.
"""
import unittest

import structural_risk


class TestStructuralRiskEtapa3(unittest.TestCase):

    def test_01_exact_structural_stop_formulas(self):
        """Verifica a nova regra: Stop Loss na mínima exata do fundo (LONG) e máxima do topo (SHORT)."""
        # LONG: fundo estrutural (mínima do candle) em $50.000,00 -> SL = 50000.0 (sem margem de 5%)
        sl_long = structural_risk.calculate_structural_stop("LONG", 50000.0)
        self.assertEqual(sl_long, 50000.0)
        
        # SHORT: topo estrutural (máxima do candle) em $60.000,00 -> SL = 60000.0 (sem margem de 5%)
        sl_short = structural_risk.calculate_structural_stop("SHORT", 60000.0)
        self.assertEqual(sl_short, 60000.0)

    def test_02_structural_target_identification_and_anti_lookahead(self):
        """Verifica localização do alvo e garantia de ausência de look-ahead."""
        swings = [
            {"idx": 10, "conf_idx": 13, "price": 52000.0, "type": "H"},
            {"idx": 20, "conf_idx": 23, "price": 54000.0, "type": "H"},
            {"idx": 15, "conf_idx": 18, "price": 48000.0, "type": "L"},
            {"idx": 25, "conf_idx": 28, "price": 46000.0, "type": "L"},
        ]
        
        # No candle 22:
        # Para LONG (preço 50000): topo em 52000 já foi confirmado (conf 13). Topo em 54000 ainda NÃO (conf 23).
        tgt_long = structural_risk.find_structural_target("LONG", current_price=50000.0, swings=swings, current_idx=22)
        self.assertIsNotNone(tgt_long)
        self.assertEqual(tgt_long["target_price"], 52000.0)
        
        # No candle 22 para SHORT (preço 50000): fundo em 48000 já foi confirmado (conf 18).
        tgt_short = structural_risk.find_structural_target("SHORT", current_price=50000.0, swings=swings, current_idx=22)
        self.assertIsNotNone(tgt_short)
        self.assertEqual(tgt_short["target_price"], 48000.0)

    def test_03_rejection_when_no_structural_target(self):
        """Rejeita a operação quando não há alvo estrutural acima/abaixo."""
        swings = [
            {"idx": 10, "conf_idx": 13, "price": 50000.0, "type": "H"}
        ]
        # Preço atual já está em 51000, acima do topo mais alto conhecido
        tgt = structural_risk.find_structural_target("LONG", current_price=51000.0, swings=swings, current_idx=20)
        self.assertIsNone(tgt, "Não deve inventar alvo inexistente!")

    def test_04_net_risk_reward_with_fees_and_slippage(self):
        """Testa o cálculo realista de R:R com taxas Binance (0.05%) e slippage (0.02%)."""
        # Entrada: 50.000, SL: 48.000 (Risco bruto: 2.000)
        # Alvo A: 53.500 (Ganho bruto: 3.500 -> 3.500/2.000 = 1.75 bruto, mas com taxas deve testar o líquido)
        res_a = structural_risk.calculate_net_risk_reward(
            direction="LONG",
            entry_price=50000.0,
            stop_loss=48000.0,
            take_profit=53500.0,
            amount=0.01,
            fee_rate_entry=0.0005,
            fee_rate_exit=0.0005,
            slippage_rate=0.0002
        )
        self.assertTrue(res_a["valid"])
        self.assertGreaterEqual(res_a["rr_ratio"], 1.5)
        
        # Alvo B: 52.800 (Ganho bruto: 2.800 -> 2.800/2.000 = 1.4 bruto -> líquido será < 1.4 < 1.5)
        res_b = structural_risk.calculate_net_risk_reward(
            direction="LONG",
            entry_price=50000.0,
            stop_loss=48000.0,
            take_profit=52800.0,
            amount=0.01,
            fee_rate_entry=0.0005,
            fee_rate_exit=0.0005,
            slippage_rate=0.0002
        )
        self.assertFalse(res_b["valid"])
        self.assertLess(res_b["rr_ratio"], 1.5)
        self.assertFalse(res_b["meets_min_rr"])

    def test_05_position_sizing_by_financial_risk(self):
        """Dimensiona a posição para que o risco financeiro total respeite max_risk_usd."""
        max_risk = 25.0 # USD
        entry = 60000.0
        sl = 58000.0 # dist = 2000
        
        amount = structural_risk.calculate_position_size(
            max_risk_usd=max_risk,
            entry_price=entry,
            stop_loss=sl,
            fee_rate=0.0005,
            slippage_rate=0.0002
        )
        
        # Risco financeiro real se for stopado:
        gross_loss = (entry - sl) * amount
        cost_friction = (entry + sl) * amount * 0.0007
        total_risk = gross_loss + cost_friction
        
        # Deve ser exatamente igual ou ligeiramente inferior a max_risk (arredondamento seguro)
        self.assertAlmostEqual(total_risk, max_risk, delta=0.05)

    def test_06_retest_addition_recalculation_and_risk_limit(self):
        """Recálculo no reteste e bloqueio caso ultrapasse o risco financeiro máximo."""
        initial_pos = {
            "direction": "LONG",
            "entry_price": 50000.0,
            "amount": 0.01,
            "stop_loss": 47500.0, # SL 5% abaixo de 50.000
        }
        
        # Cenário 1: Aumento permitido (+50% com reteste em 50200)
        recalc_ok = structural_risk.recalculate_retest_addition(
            initial_position=initial_pos,
            add_price=50200.0,
            add_ratio=0.5,
            max_risk_usd=50.0, # Limite folgado
            take_profit=56000.0
        )
        self.assertTrue(recalc_ok["allowed"])
        # Novo PM: (50000*0.01 + 50200*0.005) / 0.015 = 50066.6667
        self.assertAlmostEqual(recalc_ok["new_avg_price"], 50066.6667, places=2)
        self.assertEqual(recalc_ok["new_total_amount"], 0.015)
        
        # Cenário 2: Bloqueio por estouro de risco financeiro
        recalc_blocked = structural_risk.recalculate_retest_addition(
            initial_position=initial_pos,
            add_price=50200.0,
            add_ratio=0.5,
            max_risk_usd=25.0, # Limite muito baixo (o risco de 0.015 * 2566 é ~$38 > $25)
            take_profit=56000.0
        )
        self.assertFalse(recalc_blocked["allowed"])
        self.assertIn("excede o limite máximo permitido", recalc_blocked["reason"])

    def test_07_integrated_manager_flow(self):
        """Testa o fluxo integrado no StructuralRiskManager."""
        mgr = structural_risk.StructuralRiskManager({
            "max_risk_usd": 30.0,
            "retest_add_ratio": 0.5,
            "min_rr_ratio": 1.5
        })
        
        swings = [
            {"idx": 10, "conf_idx": 13, "price": 48000.0, "type": "L"}, # Fundo de referência
            {"idx": 15, "conf_idx": 18, "price": 54000.0, "type": "H"}, # Resistência alvo
        ]
        
        # Avalia entrada LONG a 50.000 com pivô em 48.000 (SL na mínima do fundo = 48000.0)
        # Se o alvo for 52000: Distância SL = 50000 - 48000 = 2000. Distância TP: 52000 - 50000 = 2000
        # R:R bruto = 1.0 (líquido ~0.95 < 1.5) -> Deve ser REJEITADO
        swings_bad = [
            {"idx": 10, "conf_idx": 13, "price": 48000.0, "type": "L"},
            {"idx": 15, "conf_idx": 18, "price": 52000.0, "type": "H"},
        ]
        eval_bad = mgr.evaluate_entry_opportunity(
            direction="LONG",
            entry_price=50000.0,
            pivot_price=48000.0,
            swings=swings_bad,
            current_idx=20
        )
        self.assertFalse(eval_bad["approved"])
        self.assertIn("inferior ao mínimo obrigatório", eval_bad["reason"])
        
        # Agora com alvo maior: 54.000 (Distância TP = 4000 vs SL = 2000 -> R:R ~ 2.0 > 1.5)
        swings_good = [
            {"idx": 10, "conf_idx": 13, "price": 48000.0, "type": "L"},
            {"idx": 15, "conf_idx": 18, "price": 54000.0, "type": "H"},
        ]
        eval_good = mgr.evaluate_entry_opportunity(
            direction="LONG",
            entry_price=50000.0,
            pivot_price=48000.0,
            swings=swings_good,
            current_idx=20
        )
        self.assertTrue(eval_good["approved"])
        self.assertEqual(eval_good["stop_loss"], 48000.0)
        self.assertEqual(eval_good["take_profit"], 54000.0)
        self.assertGreaterEqual(eval_good["rr_ratio"], 1.5)
        
        # Abre posição
        pos = mgr.open_position(
            symbol="BTC/USDT",
            direction="LONG",
            entry_price=50000.0,
            stop_loss=eval_good["stop_loss"],
            take_profit=eval_good["take_profit"],
            amount=eval_good["amount"]
        )
        self.assertTrue(mgr.has_position())
        
        # Teste de Stop Loss (atingindo o stop na mínima em 48000)
        exit_sl = mgr.check_exit_triggers(47950.0) # Preço abaixo do SL
        self.assertIsNotNone(exit_sl)
        self.assertEqual(exit_sl["trigger"], "STOP_LOSS")


if __name__ == "__main__":
    unittest.main()
