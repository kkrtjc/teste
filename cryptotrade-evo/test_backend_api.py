import unittest
from fastapi.testclient import TestClient
import auth
from app import app

client = TestClient(app)

class TestCryptoTradeEvoBackend(unittest.TestCase):

    def setUp(self):
        auth.init_db()

    def test_01_login_invalid(self):
        """Testa login com credenciais incorretas."""
        res = client.post("/api/auth/login", json={"username": "adm", "password": "wrongpassword"})
        self.assertEqual(res.status_code, 401)

    def test_02_login_initial_adm(self):
        """Testa login do adm com senha inicial 'mda' e checa flag must_change_password."""
        res = client.post("/api/auth/login", json={"username": "adm", "password": "mda"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("access_token", data)
        self.assertEqual(data["username"], "adm")
        self.assertTrue(data["must_change_password"])

    def test_03_protected_route_without_token(self):
        """Verifica que rotas protegidas retornam 401 sem token Bearer."""
        res = client.get("/api/binance/status")
        self.assertEqual(res.status_code, 401)

    def test_04_protected_route_with_token(self):
        """Verifica acesso autenticado à consulta de status da Binance."""
        login_res = client.post("/api/auth/login", json={"username": "adm", "password": "mda"})
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        
        res = client.get("/api/binance/status", headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["mode"], "PAPER_TRADING")
        self.assertEqual(data["market"], "Binance Futures USDT-M")

    def test_05_leverage_limit_enforced(self):
        """Verifica rejeição mandatória de alavancagem superior a 15x."""
        login_res = client.post("/api/auth/login", json={"username": "adm", "password": "mda"})
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        
        bad_config = {
            "percent_capital": 30.0,
            "leverage": 20, # Acima de 15x!
            "symbols": ["BTC/USDT"],
            "entry_timeframe": "5m"
        }
        res = client.post("/api/bot/start", json=bad_config, headers=headers)
        self.assertEqual(res.status_code, 400)
        self.assertIn("15x", res.json()["detail"])

    def test_06_timeframe_limit_enforced(self):
        """Verifica que apenas 3m ou 5m são permitidos para entrada (1m proibido)."""
        login_res = client.post("/api/auth/login", json={"username": "adm", "password": "mda"})
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        
        bad_config = {
            "percent_capital": 25.0,
            "leverage": 10,
            "symbols": ["BTC/USDT"],
            "entry_timeframe": "1m" # Proibido!
        }
        res = client.post("/api/bot/start", json=bad_config, headers=headers)
        self.assertEqual(res.status_code, 400)
        self.assertIn("3m ou 5m", res.json()["detail"])

if __name__ == "__main__":
    unittest.main()
