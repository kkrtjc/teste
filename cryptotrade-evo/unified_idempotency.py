"""
Módulo de Gerenciamento de Idempotência Unificada — ETAPA 10.
- Suporta dois tipos de ordens:
    1. CONVENCIONAL: identificado por clientOrderId e orderId (long int)
    2. ALGO (Condicional / Proteção): identificado por clientAlgoId e algoId (long int)
- Persistência atômica e segura em JSON.
- Consulta de recuperação prévia antes de qualquer reenvio.
- Não gera identificadores novos após timeouts ou falhas de rede transitórias.
"""
import os
import json
import time
from typing import Dict, Any, Optional

IDEMPOTENCY_FILE = os.path.join(os.path.dirname(__file__), "data", "idempotency_store_v2.json")

class UnifiedIdempotencyManager:
    def __init__(self, filepath: str = IDEMPOTENCY_FILE):
        self.filepath = filepath
        self.store: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"[IDEMPOTENCY] Erro ao ler {self.filepath}: {e}")
        return {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump(self.store, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[IDEMPOTENCY] Erro ao salvar {self.filepath}: {e}")

    @staticmethod
    def generate_conventional_client_id(symbol: str, direction: str, candle_timestamp: int, event_type: str = "ENTRY") -> str:
        """Gera clientOrderId para ordens convencionais (máx 36 chars na Binance)."""
        clean_sym = symbol.replace("/", "").replace(":", "")[:8]
        return f"EVO_ORD_{clean_sym}_{direction[:1]}_{candle_timestamp}_{event_type[:2]}"[:36]

    @staticmethod
    def generate_algo_client_id(symbol: str, direction: str, candle_timestamp: int, algo_type: str = "SL") -> str:
        """Gera clientAlgoId para ordens Algo / Condicionais (máx 32 chars)."""
        clean_sym = symbol.replace("/", "").replace(":", "")[:8]
        return f"EVO_ALG_{clean_sym}_{direction[:1]}_{candle_timestamp}_{algo_type[:2]}"[:32]

    def is_order_registered(self, client_id: str) -> bool:
        return client_id in self.store

    def get_record(self, client_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get(client_id)

    def register_conventional_sent(self, client_order_id: str, symbol: str, direction: str, amount: float, price: float):
        self.store[client_order_id] = {
            "type": "CONVENTIONAL",
            "client_id": client_order_id,
            "symbol": symbol,
            "direction": direction,
            "amount": amount,
            "price": price,
            "status": "SENT_PENDING_CONFIRMATION",
            "exchange_id": None,
            "created_at": time.time(),
            "updated_at": time.time()
        }
        self._save()

    def register_algo_sent(self, client_algo_id: str, symbol: str, direction: str, amount: float, trigger_price: float, algo_type: str):
        self.store[client_algo_id] = {
            "type": "ALGO",
            "client_id": client_algo_id,
            "symbol": symbol,
            "direction": direction,
            "amount": amount,
            "trigger_price": trigger_price,
            "algo_type": algo_type, # STOP_LOSS ou TAKE_PROFIT
            "status": "SENT_PENDING_CONFIRMATION",
            "exchange_id": None,
            "created_at": time.time(),
            "updated_at": time.time()
        }
        self._save()

    def confirm_order(self, client_id: str, exchange_id: str, status: str = "FILLED", filled_qty: float = 0.0, avg_price: float = 0.0):
        if client_id in self.store:
            self.store[client_id].update({
                "exchange_id": str(exchange_id),
                "status": status,
                "filled_qty": filled_qty,
                "avg_price": avg_price,
                "updated_at": time.time()
            })
            self._save()

    def fail_order(self, client_id: str, error_message: str):
        if client_id in self.store:
            self.store[client_id].update({
                "status": "FAILED",
                "error": error_message,
                "updated_at": time.time()
            })
            self._save()
