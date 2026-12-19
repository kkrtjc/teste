"""
Módulo de Gerenciamento de Idempotência Persistente.
Sobrevive a reinicializações, timeouts, quedas de conexão e respostas perdidas.
Armazena identificadores determinísticos de ordens baseados em:
- Par (symbol)
- Direção (LONG/SHORT)
- Timeframe
- Timestamp do candle fechado
- Tipo de evento (ENTRY / SL / TP / CLOSE)
"""
import os
import json
import time
from typing import Dict, Any, Optional

IDEMPOTENCY_FILE = os.path.join(os.path.dirname(__file__), "data", "idempotency_store.json")

class IdempotencyManager:
    def __init__(self, filepath: str = IDEMPOTENCY_FILE):
        self.filepath = filepath
        self.store: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"[IDEMPOTENCY] Erro ao carregar {self.filepath}: {e}")
        return {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump(self.store, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[IDEMPOTENCY] Erro ao salvar {self.filepath}: {e}")

    @staticmethod
    def generate_client_order_id(symbol: str, direction: str, candle_timestamp: int, event_type: str = "ENTRY") -> str:
        """
        Gera Client Order ID determinístico.
        Exemplo: "EVO_BTCUSDT_LONG_1710000000_ENTRY"
        Comprimento máximo na Binance: 36 caracteres.
        """
        clean_sym = symbol.replace("/", "").replace(":", "")[:10]
        cid = f"EVO_{clean_sym}_{direction[:1]}_{candle_timestamp}_{event_type[:2]}"
        return cid[:36]

    def is_order_processed(self, client_order_id: str) -> bool:
        """Verifica se o evento já foi processado ou está em andamento."""
        return client_order_id in self.store

    def get_order_record(self, client_order_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get(client_order_id)

    def register_order_sent(self, client_order_id: str, symbol: str, direction: str, amount: float, price: float):
        """Registra a intenção enviada antes ou durante o envio HTTP."""
        self.store[client_order_id] = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "direction": direction,
            "amount": amount,
            "price": price,
            "status": "SENT_PENDING_CONFIRMATION",
            "created_at": time.time(),
            "updated_at": time.time(),
            "exchange_order_id": None
        }
        self._save()

    def register_order_confirmed(self, client_order_id: str, exchange_order_id: str, filled_qty: float, avg_price: float, status: str = "FILLED"):
        """Atualiza com a confirmação definitiva da exchange."""
        if client_order_id in self.store:
            self.store[client_order_id].update({
                "exchange_order_id": exchange_order_id,
                "filled_qty": filled_qty,
                "avg_price": avg_price,
                "status": status,
                "updated_at": time.time()
            })
            self._save()

    def register_order_failed(self, client_order_id: str, error_message: str):
        """Registra falha definitiva (ex: saldo insuficiente)."""
        if client_order_id in self.store:
            self.store[client_order_id].update({
                "status": "FAILED",
                "error": error_message,
                "updated_at": time.time()
            })
            self._save()
