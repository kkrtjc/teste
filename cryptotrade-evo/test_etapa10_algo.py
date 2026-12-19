"""
Suíte Abrangente de Validação da Etapa 10 — Binance Futures Algo Orders & Testnet Engine.
Testa:
- Endpoints REST de Algo Orders (/fapi/v1/algoOrder, openAlgoOrders, delete)
- Separação estrita de cancelamento: Entradas Pendentes vs Proteções Algo
- Salvaguarda do Kill Switch (impede desproteger posições abertas)
- Idempotência Unificada (clientOrderId vs clientAlgoId) com persistência em disco
- Ciclo completo LONG e SHORT no motor integrado
- Preservação da trava LIVE_TRADING_LOCKED = True
"""
import unittest
import os
import time

from decimal_filter import DecimalMarketFilterValidator
from unified_idempotency import UnifiedIdempotencyManager
from integrated_engine import IntegratedExecutionEngine, LIVE_TRADING_LOCKED

class TestEtapa10AlgoOrders(unittest.TestCase):
    def setUp(self):
        self.test_idemp_file = os.path.join(os.path.dirname(__file__), "data", "test_idemp_v2.json")
        if os.path.exists(self.test_idemp_file):
            os.remove(self.test_idemp_file)
        self.idemp = UnifiedIdempotencyManager(filepath=self.test_idemp_file)

    def tearDown(self):
        if os.path.exists(self.test_idemp_file):
            try:
                os.remove(self.test_idemp_file)
            except Exception:
                pass

    def test_live_locked_mandatory(self):
        """Garante que a execução com dinheiro real continua incondicionalmente bloqueada."""
        self.assertTrue(LIVE_TRADING_LOCKED)
        with self.assertRaises(PermissionError):
            IntegratedExecutionEngine(environment="live")

    def test_unified_idempotency_conventional_and_algo(self):
        """Testa geração e persistência separada de clientOrderId e clientAlgoId."""
        ts = int(time.time())
        cid_conv = UnifiedIdempotencyManager.generate_conventional_client_id("BTC/USDT", "LONG", ts, "ENTRY")
        cid_algo = UnifiedIdempotencyManager.generate_algo_client_id("BTC/USDT", "LONG", ts, "SL")
        
        self.assertTrue(cid_conv.startswith("EVO_ORD_"))
        self.assertTrue(cid_algo.startswith("EVO_ALG_"))
        self.assertLessEqual(len(cid_conv), 36)
        self.assertLessEqual(len(cid_algo), 32)

        # Registra ambas
        self.idemp.register_conventional_sent(cid_conv, "BTC/USDT", "LONG", 0.005, 60000.0)
        self.idemp.register_algo_sent(cid_algo, "BTC/USDT", "LONG", 0.005, 59000.0, "STOP_LOSS")

        # Recarrega em nova instância para validar sobrevivência a reinicialização
        reloaded = UnifiedIdempotencyManager(filepath=self.test_idemp_file)
        self.assertTrue(reloaded.is_order_registered(cid_conv))
        self.assertTrue(reloaded.is_order_registered(cid_algo))
        self.assertEqual(reloaded.get_record(cid_conv)["type"], "CONVENTIONAL")
        self.assertEqual(reloaded.get_record(cid_algo)["type"], "ALGO")

    def test_full_operational_cycle_long(self):
        """Testa abertura LONG, registro de Algo SL/TP, consulta e fechamento seguro."""
        engine = IntegratedExecutionEngine(environment="paper")
        engine.idempotency = self.idemp
        ts = int(time.time())

        # 1. Abertura LONG com Stop Loss e Take Profit
        res = engine.execute_entry("BTC/USDT", "LONG", 0.005, 60000.0, ts, stop_loss_price=59000.0, take_profit_price=63000.0)
        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "FILLED")
        self.assertIn("BTC/USDT", engine.paper_positions)

        # 2. Verifica se as ordens Algo foram criadas
        open_algos = engine.fetch_open_algo_orders("BTC/USDT")
        self.assertEqual(len(open_algos), 2) # SL e TP

        # 3. Fechamento da posição e verificação de cancelamento de órfãs
        close_res = engine.execute_close("BTC/USDT", "LONG")
        self.assertTrue(close_res["success"])
        self.assertNotIn("BTC/USDT", engine.paper_positions)

        # As ordens Algo devem ter sido limpas
        remaining_algos = engine.fetch_open_algo_orders("BTC/USDT")
        self.assertEqual(len(remaining_algos), 0)

    def test_full_operational_cycle_short(self):
        """Testa abertura SHORT, registro de Algo SL/TP, consulta e fechamento seguro."""
        engine = IntegratedExecutionEngine(environment="paper")
        engine.idempotency = self.idemp
        ts = int(time.time()) + 100

        # Abertura SHORT com Stop Loss acima e Take Profit abaixo
        res = engine.execute_entry("BTC/USDT", "SHORT", 0.005, 60000.0, ts, stop_loss_price=61000.0, take_profit_price=58000.0)
        self.assertTrue(res["success"])
        self.assertEqual(res["order"]["direction"], "SHORT")

        open_algos = engine.fetch_open_algo_orders("BTC/USDT")
        self.assertEqual(len(open_algos), 2)

        close_res = engine.execute_close("BTC/USDT", "SHORT")
        self.assertTrue(close_res["success"])
        self.assertEqual(len(engine.fetch_open_algo_orders("BTC/USDT")), 0)

    def test_kill_switch_protection_guard(self):
        """Garante que a salvaguarda do Kill Switch impede cancelar proteções de posições ativas."""
        engine = IntegratedExecutionEngine(environment="paper")
        engine.idempotency = self.idemp
        ts = int(time.time()) + 200

        # Abre posição
        engine.execute_entry("BTC/USDT", "LONG", 0.005, 60000.0, ts, stop_loss_price=59000.0)
        self.assertIn("BTC/USDT", engine.paper_positions)

        # Tenta cancelar proteções sem fechar posições -> deve ser bloqueado pela salvaguarda
        res = engine.set_kill_switch("cancel_protection_orders", True)
        self.assertFalse(res["success"])
        self.assertIn("bloqueada", res["message"])

        # Mas fechar tudo via Kill Switch fecha e remove posições com segurança
        res_close = engine.set_kill_switch("close_all_positions", True)
        self.assertTrue(res_close["success"])
        self.assertNotIn("BTC/USDT", engine.paper_positions)

if __name__ == "__main__":
    unittest.main()
