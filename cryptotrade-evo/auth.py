import os
import json
import time
import bcrypt
import jwt
from typing import Dict, Any, Optional, Tuple

USER_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.json")
SECRET_KEY = os.environ.get("CRYPTOTRADE_SECRET_KEY", "cryptotrade-evo-secret-jwt-key-9823482739")
ALGORITHM = "HS256"
SESSION_EXPIRE_SECONDS = 86400 # 24 horas

def init_db():
    if not os.path.exists(USER_DB_PATH):
        # Cria usuario inicial 'adm' com senha 'mda' criptografada em bcrypt
        salt = bcrypt.gensalt(rounds=12)
        pwd_hash = bcrypt.hashpw("mda".encode("utf-8"), salt).decode("utf-8")
        
        initial_data = {
            "users": {
                "adm": {
                    "username": "adm",
                    "password_hash": pwd_hash,
                    "role": "admin",
                    "must_change_password": True,
                    "created_at": time.time(),
                    "active": True
                }
            },
            "backtests": []
        }
        with open(USER_DB_PATH, "w") as f:
            json.dump(initial_data, f, indent=2)
        print("[AUTH] Banco de dados criado com usuario inicial 'adm'.")

def get_db() -> Dict[str, Any]:
    init_db()
    with open(USER_DB_PATH, "r") as f:
        return json.load(f)

def save_db(data: Dict[str, Any]):
    with open(USER_DB_PATH, "w") as f:
        json.dump(data, f, indent=2)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False

def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")

def authenticate_user(username: str, password: str) -> Optional[Dict[str, Any]]:
    db = get_db()
    user = db["users"].get(username)
    if not user or not user.get("active", True):
        return None
    if verify_password(password, user["password_hash"]):
        return user
    return None

def create_access_token(data: dict, expires_delta: int = SESSION_EXPIRE_SECONDS) -> str:
    to_encode = data.copy()
    expire = time.time() + expires_delta
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            return None
        db = get_db()
        user = db["users"].get(username)
        if not user or not user.get("active", True):
            return None
        return user
    except Exception:
        return None

def change_password(username: str, old_password: str, new_password: str) -> Tuple[bool, str]:
    db = get_db()
    user = db["users"].get(username)
    if not user:
        return False, "Usuário não encontrado."
    if not verify_password(old_password, user["password_hash"]):
        return False, "Senha atual incorreta."
    if len(new_password) < 6:
        return False, "A nova senha deve ter no mínimo 6 caracteres."
    if new_password == "mda":
        return False, "A nova senha não pode ser igual à senha inicial padrão."
        
    user["password_hash"] = hash_password(new_password)
    user["must_change_password"] = False
    save_db(db)
    return True, "Senha alterada com sucesso."

if __name__ == "__main__":
    init_db()
    u = authenticate_user("adm", "mda")
    print("Teste auth adm:", u["username"] if u else "Falhou")
