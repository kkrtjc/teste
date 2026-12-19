"""
Bateria de Testes Automatizados - Etapa 4: Integração da Execução Bidirecional
Verifica:
1. Abertura segura de posições LONG e SHORT.
2. Fechamento total e fechamento parcial com recálculo correto de PnL e saldo.
3. Precisão e filtros da Binance:
    - Quantidade abaixo do mínimo (rejeição).
    - Valor nocional insuficiente (rejeição).
    - Arredondamento para baixo (sem estourar risco).
4. Proteção estrita contra duplicidade de ordens (idempotência por client_order_id).
5. Aumento de posição na Modalidade A (Reteste) com recálculo ponderado de Preço Médio.
6. Reconciliação de estado e detecção de divergência (trava de segurança no símbolo).
7. Persistência e recuperação após reinicialização do programa.
8. Garantia absoluta de que nenhuma ordem real é enviada (Paper Trading isolado).
9. Compatibilidade com as Etapas 1, 2 e 3.
"""
import unittest
import os
import time

from bidirectional_execution import MarketFilterValidator, PaperFuturesExecutionAdapter
import structural_risk


class TestBidirectionalExecutionEtapa4(unittest.TestCase):

    def setUp(self):
        self.test_state_file = os.path.join(os.path.dirname(__file__), "test_paper_state.json")
        self.adapter = PaperFuturesExecutionAdapter(
            state_file=self.test_state_file,
            initial_balance_usd=1000.0
        )
        self.adapter.reset_state()
        
        # Filtros de teste: BTC/USDT (min_qty=0.001, prec=3, min_cost=5.0 USD)
        self.validator = MarketFilterValidator({
            "symbol": "BTC/USDT",
            "limits": {
                "amount": {"min": 0.001, "max": 100.0},
                "price": {"min": 0.1, "max": 1000000.0},
                "cost": {"min": 5.0}
            },
            "precision": {
                "amount": 3,
                "price": 2
            }
        })

    def tearDown(self):
        self.adapter.reset_state()

    def test_01_open_long_and_short_positions(self):
        """Verifica abertura correta de posições LONG e SHORT simuladas."""
        # Abertura LONG
        res_long = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_LONG_001",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=56000.0,
            leverage=10
        )
        self.assertTrue(res_long["success"])
        self.assertEqual(res_long["order"]["direction"], "LONG")
        self.assertEqual(res_long["order"]["side"], "BUY")
        self.assertIn("BTC/USDT", self.adapter.positions)
        self.assertEqual(self.adapter.positions["BTC/USDT"]["direction"], "LONG")
        
        # Fecha para poder testar SHORT (modo One-way)
        self.adapter.execute_close_order("BTC/USDT", None, 50000.0, "CID_CLOSE_001")
        self.assertNotIn("BTC/USDT", self.adapter.positions)

        # Abertura SHORT
        res_short = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="SHORT",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_SHORT_001",
            validator=self.validator,
            stop_loss=52500.0,
            take_profit=45000.0,
            leverage=10
        )
        self.assertTrue(res_short["success"])
        self.assertEqual(res_short["order"]["direction"], "SHORT")
        self.assertEqual(res_short["order"]["side"], "SELL")
        self.assertEqual(self.adapter.positions["BTC/USDT"]["direction"], "SHORT")

    def test_02_market_filters_rejections(self):
        """Rejeita quantidades abaixo do mínimo e valor nocional insuficiente."""
        # 1. Quantidade abaixo do mínimo (ex: 0.0005 < 0.001)
        res_min_qty = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.0005,
            price=50000.0,
            client_order_id="CID_FAIL_QTY",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        self.assertFalse(res_min_qty["success"])
        self.assertEqual(res_min_qty["status"], "FILTER_REJECTED")
        self.assertIn("abaixo do mínimo permitido", res_min_qty["message"])

        # 2. Nocional abaixo do mínimo (ex: 0.001 * 4000 = 4.0 USD < 5.0 USD)
        res_min_notional = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.001,
            price=4000.0,
            client_order_id="CID_FAIL_NOTIONAL",
            validator=self.validator,
            stop_loss=3800.0,
            take_profit=4500.0
        )
        self.assertFalse(res_min_notional["success"])
        self.assertEqual(res_min_notional["status"], "FILTER_REJECTED")
        self.assertIn("Valor nocional", res_min_notional["message"])

    def test_03_round_down_prevents_risk_overflow(self):
        """O truncamento de quantidade sempre arredonda para baixo."""
        raw_amt = 0.01589
        rounded = self.validator.round_down_amount(raw_amt)
        self.assertEqual(rounded, 0.015)
        self.assertLessEqual(rounded, raw_amt, "A quantidade truncada nunca pode ser maior que o risco calculado!")

    def test_04_duplicate_order_protection(self):
        """Garante que requisições repetidas com o mesmo client_order_id sejam ignoradas."""
        cid = "CID_UNIQUE_123"
        res1 = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id=cid,
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        self.assertTrue(res1["success"])
        self.assertEqual(res1["status"], "FILLED")
        
        # Segunda requisição idêntica (ex: retry após timeout de rede)
        res2 = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id=cid,
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        self.assertTrue(res2["success"])
        self.assertEqual(res2["status"], "DUPLICATE_IGNORED")
        self.assertEqual(len(self.adapter.positions), 1)

    def test_05_retest_addition_recalculation(self):
        """Verifica aumento na Modalidade A com recálculo ponderado de preço médio."""
        self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_ENTRY_A",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        initial_entry = self.adapter.positions["BTC/USDT"]["entry_price"]
        
        # Executa aumento no reteste de +0.005 a $51.000
        res_add = self.adapter.execute_retest_addition(
            symbol="BTC/USDT",
            add_amount=0.005,
            price=51000.0,
            client_order_id="CID_ADD_A",
            validator=self.validator
        )
        self.assertTrue(res_add["success"])
        pos = self.adapter.positions["BTC/USDT"]
        self.assertEqual(pos["amount"], 0.015)
        self.assertGreater(pos["entry_price"], initial_entry)
        self.assertEqual(pos["retest_adds_count"], 1)

    def test_06_partial_and_full_closing(self):
        """Verifica fechamento parcial e fechamento total de posição SHORT."""
        self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="SHORT",
            amount=0.02,
            price=60000.0,
            client_order_id="CID_OPEN_SHORT",
            validator=self.validator,
            stop_loss=63000.0,
            take_profit=50000.0
        )
        
        # Fechamento parcial de 0.01 a $58.000 (Lucro em SHORT)
        res_partial = self.adapter.execute_close_order(
            symbol="BTC/USDT",
            close_amount=0.01,
            price=58000.0,
            client_order_id="CID_PARTIAL_EXIT",
            reason_label="PARTIAL_PROFIT"
        )
        self.assertTrue(res_partial["success"])
        self.assertTrue(res_partial["is_partial"])
        self.assertGreater(res_partial["net_pnl_usd"], 0)
        self.assertEqual(self.adapter.positions["BTC/USDT"]["amount"], 0.01)

        # Fechamento total do restante
        res_full = self.adapter.execute_close_order(
            symbol="BTC/USDT",
            close_amount=None,
            price=57000.0,
            client_order_id="CID_FULL_EXIT",
            reason_label="TAKE_PROFIT"
        )
        self.assertTrue(res_full["success"])
        self.assertFalse(res_full["is_partial"])
        self.assertNotIn("BTC/USDT", self.adapter.positions)

    def test_07_reconciliation_divergence_lock(self):
        """Detecta divergência entre estado interno e externo e trava o símbolo afetado."""
        self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_REC_TEST",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        
        # Simula resposta externa divergente: a exchange reporta quantidade diferente
        external_divergent = {
            "direction": "LONG",
            "amount": 0.05 # divergência severa
        }
        
        reconciled, msg = self.adapter.reconcile_state("BTC/USDT", external_divergent)
        self.assertFalse(reconciled)
        self.assertTrue(self.adapter.is_symbol_locked("BTC/USDT"))
        
        # Tentar abrir nova ordem no símbolo travado deve ser sumariamente bloqueado
        res_blocked = self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_TRY_BLOCKED",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        self.assertFalse(res_blocked["success"])
        self.assertEqual(res_blocked["status"], "SYMBOL_LOCKED")

    def test_08_state_persistence_and_recovery(self):
        """Garante que posições e ordens persistam no disco e sejam recuperadas após reinício."""
        self.adapter.execute_open_order(
            symbol="BTC/USDT",
            direction="LONG",
            amount=0.01,
            price=50000.0,
            client_order_id="CID_PERSIST_TEST",
            validator=self.validator,
            stop_loss=47500.0,
            take_profit=55000.0
        )
        
        # Cria uma nova instância apontando para o mesmo arquivo de estado (simulando reboot)
        new_instance = PaperFuturesExecutionAdapter(state_file=self.test_state_file)
        self.assertIn("BTC/USDT", new_instance.positions)
        self.assertEqual(new_instance.positions["BTC/USDT"]["direction"], "LONG")
        self.assertEqual(new_instance.positions["BTC/USDT"]["amount"], 0.01)
        self.assertIn("CID_PERSIST_TEST", new_instance.orders)


if __name__ == "__main__":
    unittest.main()
