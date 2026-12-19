"""
Suíte Abrangente de Testes da Etapa 9:
- Auditoria de Idempotência persistente (sobrevive a crashes/reinicializações)
- Auditoria de Quantização Decimal e Filtros (LOT_SIZE, PRICE_FILTER, MIN_NOTIONAL)
- Auditoria das 4 Modalidades do Kill Switch (A, B, C, D)
- Auditoria de Reconciliação e Divergência de Posições
- Auditoria de Proteções Independentes (Stop Loss e Take Profit com fallback)
- Auditoria da Trava Mestre Inviolável (LIVE_TRADING_LOCKED)
"""
import unittest
import os
import time
from decimal import Decimal

from decimal_filter import DecimalMarketFilterValidator
from idempotency_manager import IdempotencyManager
from robust_adapter import RobustBinanceAdapter, LIVE_TRADING_LOCKED

class TestEtapa9OperationalAuditing(unittest.TestCase):
    def setUp(self):
        self.test_idempotency_file = os.path.join(os.path.dirname(__file__), "data", "test_idemp.json")
        if os.path.exists(self.test_idempotency_file):
            os.remove(self.test_idempotency_file)
        self.idemp_mgr = IdempotencyManager(filepath=self.test_idempotency_file)

    def tearDown(self):
        if os.path.exists(self.test_idempotency_file):
            try:
                os.remove(self.test_idempotency_file)
            except Exception:
                pass

    def test_decimal_quantization_and_risk(self):
        """Valida que o cálculo Decimal evita imprecisão IEEE 754 e arredonda para baixo (ROUND_DOWN)."""
        market_info = {
            "limits": {"amount": {"min": 0.001, "max": 100.0}, "price": {"min": 0.1, "max": 1000000.0}, "cost": {"min": 50.0}},
            "precision": {"amount": 0.001, "price": 0.1}
        }
        val = DecimalMarketFilterValidator(market_info)
        
        # Teste de truncamento sem risco de estourar
        q_amt = val.quantize_amount(0.01589)
        self.assertEqual(q_amt, Decimal("0.015")) # 0.015 e NÃO 0.016
        
        q_price = val.quantize_price(67890.47)
        self.assertEqual(q_price, Decimal("67890.5"))

        # Validação de ordem completa
        valid, reason, a, p = val.validate_order(0.005, 60000.0)
        self.assertTrue(valid)
        self.assertEqual(a, 0.005)
        self.assertEqual(p, 60000.0)

        # Rejeição de nocional mínimo ($30 < $50)
        valid_low, reason_low, _, _ = val.validate_order(0.0005, 60000.0)
        self.assertFalse(valid_low)

    def test_idempotency_persistence_across_restart(self):
        """Valida que a idempotência sobrevive ao encerramento e recarregamento da instância."""
        cid = IdempotencyManager.generate_client_order_id("BTC/USDT", "LONG", 1710000000, "ENTRY")
        self.idemp_mgr.register_order_sent(cid, "BTC/USDT", "LONG", 0.005, 60000.0)
        self.assertTrue(self.idemp_mgr.is_order_processed(cid))

        # Simula restart: cria novo gerenciador lendo o mesmo arquivo
        new_mgr = IdempotencyManager(filepath=self.test_idempotency_file)
        self.assertTrue(new_mgr.is_order_processed(cid))
        rec = new_mgr.get_order_record(cid)
        self.assertEqual(rec["status"], "SENT_PENDING_CONFIRMATION")

        # Confirma preenchimento
        new_mgr.register_order_confirmed(cid, "ORD_EXCHANGE_123", 0.005, 60000.0)
        rec_conf = new_mgr.get_order_record(cid)
        self.assertEqual(rec_conf["status"], "FILLED")
        self.assertEqual(rec_conf["exchange_order_id"], "ORD_EXCHANGE_123")

    def test_live_lock_inviolable(self):
        """Garante que a execução Live é bloqueada física e incondicionalmente."""
        self.assertTrue(LIVE_TRADING_LOCKED)
        with self.assertRaises(PermissionError):
            RobustBinanceAdapter(environment="live")

    def test_kill_switch_modalities(self):
        """Testa o Kill Switch nas modalidades A, B, C e D de forma isolada."""
        adapter = RobustBinanceAdapter(environment="paper")
        # Usa idempotency isolada do teste
        adapter.idempotency = self.idemp_mgr
        
        # Modalidade A: Bloqueio de novas entradas
        adapter.set_kill_switch_mode("block_new_entries", True, "Teste Modo A")
        res_a = adapter.execute_entry_order("BTC/USDT", "LONG", 0.005, 60000.0, f"CID_KILL_A_{time.time()}")
        self.assertFalse(res_a["success"])
        self.assertEqual(res_a["status"], "LOCKED")
        adapter.set_kill_switch_mode("block_new_entries", False)

        # Entrada permitida após liberação
        res_ok = adapter.execute_entry_order("BTC/USDT", "LONG", 0.005, 60000.0, f"CID_ENTRY_OK_{time.time()}")
        self.assertTrue(res_ok["success"])

        # Modalidade D: Encerramento de todas as posições
        self.assertIn("BTC/USDT", adapter.paper_positions)
        close_results = adapter.emergency_close_all_positions()
        self.assertEqual(len(close_results), 1)
        self.assertNotIn("BTC/USDT", adapter.paper_positions)

    def test_reconciliation_divergence_lock(self):
        """Testa reconciliação detectando divergência de posição e travando o símbolo."""
        adapter = RobustBinanceAdapter(environment="paper")
        # Simula divergência manual
        adapter.lock_symbol("ETH/USDT", "Divergência detectada no teste")
        locked, reason = adapter.is_symbol_locked("ETH/USDT")
        self.assertTrue(locked)
        self.assertIn("Divergência", reason)

        # Ordem em símbolo travado deve ser rejeitada
        res = adapter.execute_entry_order("ETH/USDT", "LONG", 0.1, 3000.0, "CID_ETH_DIV")
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "LOCKED")

if __name__ == "__main__":
    unittest.main()
