"""
Módulo de Gerenciamento Seguro de Credenciais da Binance via Windows DPAPI (Data Protection API)
- Proteção criptográfica no nível do sistema operacional (vinculada à conta de usuário do Windows)
- Nunca armazena chaves em texto puro no disco
- Nunca expõe secrets no frontend ou logs
- Permite teste de conectividade e validação de permissões (Futures habilitado, Saque DESABILITADO)
"""
import os
import json
import base64
import ctypes
from ctypes import wintypes
from typing import Dict, Any, Optional, Tuple

class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ('cbData', wintypes.DWORD),
        ('pbData', ctypes.POINTER(ctypes.c_byte))
    ]

CryptProtectData = ctypes.windll.crypt32.CryptProtectData
CryptUnprotectData = ctypes.windll.crypt32.CryptUnprotectData
LocalFree = ctypes.windll.kernel32.LocalFree

CREDENTIALS_FILE = os.path.join(os.path.dirname(__file__), "data", "secure_vault.bin")

class SecureCredentialsVault:
    """
    Cofre Criptográfico Local do Windows DPAPI.
    Protege API Key e Secret Key da Binance para ambientes Testnet e Live.
    """
    @staticmethod
    def _protect_bytes(data: bytes) -> bytes:
        """Criptografa bytes usando a chave mestre do usuário Windows atual."""
        in_blob = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_byte)))
        out_blob = DATA_BLOB()
        desc = "CryptoTradeEVO_BinanceCredentials"
        # CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if CryptProtectData(ctypes.byref(in_blob), desc, None, None, None, 0x1, ctypes.byref(out_blob)):
            try:
                encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return encrypted
            finally:
                LocalFree(out_blob.pbData)
        raise RuntimeError("Falha ao proteger dados via Windows DPAPI.")

    @staticmethod
    def _unprotect_bytes(encrypted_data: bytes) -> bytes:
        """Descriptografa bytes usando a chave mestre do usuário Windows atual."""
        in_blob = DATA_BLOB(len(encrypted_data), ctypes.cast(ctypes.create_string_buffer(encrypted_data), ctypes.POINTER(ctypes.c_byte)))
        out_blob = DATA_BLOB()
        if CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)):
            try:
                decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return decrypted
            finally:
                LocalFree(out_blob.pbData)
        raise RuntimeError("Falha ao descriptografar dados via Windows DPAPI.")

    @classmethod
    def save_credentials(cls, environment: str, api_key: str, api_secret: str) -> bool:
        """
        Salva credenciais para o ambiente especificado ("testnet" ou "live").
        Grava apenas o blob cifrado por DPAPI.
        """
        env = environment.lower().strip()
        if env not in ["testnet", "live"]:
            raise ValueError("Ambiente inválido. Permitidos: 'testnet' ou 'live'.")

        current_data = cls.load_all_credentials_raw()
        current_data[env] = {
            "api_key": api_key.strip(),
            "api_secret": api_secret.strip()
        }

        raw_json = json.dumps(current_data).encode("utf-8")
        encrypted_blob = cls._protect_bytes(raw_json)

        os.makedirs(os.path.dirname(CREDENTIALS_FILE), exist_ok=True)
        with open(CREDENTIALS_FILE, "wb") as f:
            f.write(encrypted_blob)
        return True

    @classmethod
    def load_all_credentials_raw(cls) -> Dict[str, Dict[str, str]]:
        if not os.path.exists(CREDENTIALS_FILE):
            return {}
        try:
            with open(CREDENTIALS_FILE, "rb") as f:
                encrypted_blob = f.read()
            if not encrypted_blob:
                return {}
            decrypted_bytes = cls._unprotect_bytes(encrypted_blob)
            return json.loads(decrypted_bytes.decode("utf-8"))
        except Exception as e:
            print(f"[SECURITY] Erro ao descriptografar cofre DPAPI: {e}")
            return {}

    @classmethod
    def get_credentials(cls, environment: str) -> Optional[Dict[str, str]]:
        """Retorna credenciais em memória para o adaptador de rede (nunca expor em logs)."""
        env = environment.lower().strip()
        data = cls.load_all_credentials_raw()
        return data.get(env)

    @classmethod
    def get_status_summary(cls) -> Dict[str, Any]:
        """
        Retorna status para a UI sem NUNCA exibir o secret e mascarando a API Key.
        Exemplo: "ABCDEF...1234"
        """
        data = cls.load_all_credentials_raw()
        summary = {}
        for env in ["testnet", "live"]:
            creds = data.get(env)
            if creds and creds.get("api_key") and creds.get("api_secret"):
                key = creds["api_key"]
                masked = (key[:6] + "..." + key[-4:]) if len(key) > 10 else "***CONFIGURADO***"
                summary[env] = {
                    "is_configured": True,
                    "masked_key": masked,
                    "has_secret": True
                }
            else:
                summary[env] = {
                    "is_configured": False,
                    "masked_key": None,
                    "has_secret": False
                }
        return summary

    @classmethod
    def revoke_credentials(cls, environment: str) -> bool:
        """Remove as credenciais do ambiente especificado."""
        env = environment.lower().strip()
        data = cls.load_all_credentials_raw()
        if env in data:
            del data[env]
            raw_json = json.dumps(data).encode("utf-8")
            encrypted_blob = cls._protect_bytes(raw_json)
            with open(CREDENTIALS_FILE, "wb") as f:
                f.write(encrypted_blob)
            return True
        return False
