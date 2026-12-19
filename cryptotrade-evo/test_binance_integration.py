import unittest
import os
import time

from credentials_vault import SecureCredentialsVault
from binance_auditor import BinanceConnectivityAuditor
from binance_adapter import BinanceFuturesAdapter, LIVE_TRADING_LOCKED

class TestBinanceFuturesIntegration(unittest.TestCase):
    def setUp(self):
        # Garante limpeza
        pass

    def test_dpapi_vault_encryption(self):
        """Testa se o cofre DPAPI armazena e recupera chaves sem expor no disco."""
        test_key = "test_binance_api_key_xyz12345"
        test_sec = "test_binance_secret_67890abcdef"
        
        saved = SecureCredentialsVault.save_credentials("testnet", test_key, test_sec)
        self.assertTrue(saved)
        
        status = SecureCredentialsVault.get_status_summary()
        self.assertTrue(status["testnet"]["is_configured"])
        self.assertTrue(status["testnet"]["has_secret"])
        self.assertNotIn(test_sec, str(status)) # Secret NUNCA deve estar no status
        
        creds = SecureCredentialsVault.get_credentials("testnet")
        self.assertEqual(creds["api_key"], test_key)
        self.assertEqual(creds["api_secret"], test_sec)
        
        SecureCredentialsVault.revoke_credentials("testnet")
        status_after = SecureCredentialsVault.get_status_summary()
        self.assertFalse(status_after["testnet"]["is_configured"])

    def test_live_lock_absolute(self):
        """Garante que a execução Live está estritamente bloqueada no backend."""
        self.assertTrue(LIVE_TRADING_LOCKED, "LIVE_TRADING_LOCKED deve ser True por padrão")
        with self.assertRaises(PermissionError):
            BinanceFuturesAdapter(environment="live")

    def test_environment_separation(self):
        """Testa a separação rigorosa entre Paper Trading e Testnet."""
        paper = BinanceFuturesAdapter(environment="paper")
        self.assertEqual(paper.environment, "paper")
        bal_paper = paper.get_account_balance()
        self.assertEqual(bal_paper["environment"], "PAPER_TRADING")
        self.assertGreaterEqual(bal_paper["wallet_balance_usdt"], 1000.0)

        testnet = BinanceFuturesAdapter(environment="testnet")
        self.assertEqual(testnet.environment, "testnet")

    def test_market_filters_and_risk(self):
        """Testa validação de filtros Binance (LOT_SIZE e alavancagem <= 15x)."""
        adapter = BinanceFuturesAdapter(environment="paper", leverage=25)
        # Trava de alavancagem deve limitar a 15x
        self.assertEqual(adapter.leverage, 15)

        # Arredondamento para baixo (sem estourar risco)
        val = adapter.validator
        rounded = val.round_down_amount(0.12389)
        self.assertLessEqual(rounded, 0.12389)

    def test_emergency_kill_switch(self):
        """Testa botão de emergência bloqueando novas entradas."""
        adapter = BinanceFuturesAdapter(environment="paper")
        adapter.emergency_stop("Teste Kill Switch")
        res = adapter.execute_entry_order("BTC/USDT", "LONG", 0.002, 60000.0, "CID_KILL_TEST")
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "LOCKED")

        adapter.resume_emergency_stop()
        res_ok = adapter.execute_entry_order("BTC/USDT", "LONG", 0.002, 60000.0, "CID_RESUME_TEST")
        self.assertTrue(res_ok["success"])

    def test_public_testnet_connectivity(self):
        """Testa ping e sincronização de relógio com a Binance Futures Testnet real."""
        res = BinanceConnectivityAuditor.test_public_connectivity("testnet")
        self.assertTrue(res["success"])
        self.assertEqual(res["environment"], "testnet")
        self.assertEqual(res["status"], "ONLINE")
        self.assertLess(res["time_drift_ms"], 5000)

if __name__ == "__main__":
    unittest.main()
