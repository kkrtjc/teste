import os
import json
import time
import asyncio
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, status, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

import auth
import exchange
from credentials_vault import SecureCredentialsVault
from binance_auditor import BinanceConnectivityAuditor
from binance_adapter import BinanceFuturesAdapter, LIVE_TRADING_LOCKED
from bot_engine import BotEngine
from robust_backtest import RobustBacktester

app = FastAPI(title="CryptoTrade EVO API", version="2.5.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Gerenciador global do bot engine e adaptador de execução
bot_engine: Optional[BotEngine] = None
execution_adapter: Optional[BinanceFuturesAdapter] = None
active_websockets: List[WebSocket] = []

class LoginRequest(BaseModel):
    username: str
    password: str

class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str

class CredentialsRequest(BaseModel):
    environment: str # "testnet" ou "live"
    api_key: str
    api_secret: str

class ConfigRequest(BaseModel):
    percent_capital: float
    leverage: int
    symbols: List[str]
    entry_timeframe: str # "3m" ou "5m"
    market_type: str = "future"
    environment: str = "paper" # "paper", "testnet" ou "live"

class BacktestRequest(BaseModel):
    days: int # 15, 30, 45, 60
    symbols: List[str]
    entry_timeframe: str
    percent_capital: float
    leverage: int

def get_current_user(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado.")
    token = authorization.split(" ")[1]
    user = auth.verify_token(token)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão inválida ou expirada.")
    return user

# --- AUTENTICAÇÃO ---
@app.post("/api/auth/login")
def login(req: LoginRequest):
    user = auth.authenticate_user(req.username, req.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário ou senha incorretos.")
    token = auth.create_access_token({"sub": user["username"], "role": user.get("role", "user")})
    return {
        "access_token": token,
        "token_type": "bearer",
        "username": user["username"],
        "role": user.get("role", "user"),
        "must_change_password": user.get("must_change_password", False)
    }

@app.post("/api/auth/change-password")
def change_password(req: ChangePasswordRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    success, msg = auth.change_password(current_user["username"], req.old_password, req.new_password)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}

@app.get("/api/auth/me")
def me(current_user: Dict[str, Any] = Depends(get_current_user)):
    return {
        "username": current_user["username"],
        "role": current_user.get("role", "user"),
        "must_change_password": current_user.get("must_change_password", False)
    }

# --- GERENCIAMENTO SEGURO DE CREDENCIAIS (DPAPI) ---
@app.get("/api/credentials/status")
def get_credentials_status(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Retorna o status das credenciais sem NUNCA expor o secret."""
    summary = SecureCredentialsVault.get_status_summary()
    summary["live_locked"] = LIVE_TRADING_LOCKED
    return summary

@app.post("/api/credentials/save")
def save_credentials(req: CredentialsRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    """Salva credenciais criptografadas via Windows DPAPI."""
    env = req.environment.lower().strip()
    if env not in ["testnet", "live"]:
        raise HTTPException(status_code=400, detail="Ambiente deve ser 'testnet' ou 'live'.")
    if not req.api_key.strip() or not req.api_secret.strip():
        raise HTTPException(status_code=400, detail="API Key e Secret Key não podem ser vazios.")
    
    # Audita conectividade e permissões antes de salvar
    audit = BinanceConnectivityAuditor.audit_api_permissions(env, req.api_key.strip(), req.api_secret.strip())
    if not audit.get("authenticated"):
        raise HTTPException(status_code=400, detail=f"Credenciais rejeitadas pela Binance: {audit.get('error')}")

    SecureCredentialsVault.save_credentials(env, req.api_key.strip(), req.api_secret.strip())
    return {
        "success": True,
        "message": f"Credenciais de {env.upper()} validadas e criptografadas via DPAPI com sucesso.",
        "audit": audit
    }

@app.post("/api/credentials/revoke")
def revoke_credentials(env: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    revoked = SecureCredentialsVault.revoke_credentials(env)
    return {"success": revoked, "message": f"Credenciais de {env} revogadas." if revoked else "Nenhuma credencial encontrada."}

@app.get("/api/binance/audit")
def audit_binance_connectivity(environment: str = "testnet", current_user: Dict[str, Any] = Depends(get_current_user)):
    """Audita a conectividade pública e permissões da Binance."""
    pub = BinanceConnectivityAuditor.test_public_connectivity(environment)
    creds = SecureCredentialsVault.get_credentials(environment)
    perm = None
    if creds:
        perm = BinanceConnectivityAuditor.audit_api_permissions(environment, creds["api_key"], creds["api_secret"])
    return {
        "public_connectivity": pub,
        "authenticated_audit": perm,
        "live_locked": LIVE_TRADING_LOCKED
    }

# --- ROTAS DE STATUS E MERCADO ---
@app.get("/api/binance/status")
def binance_status(current_user: Dict[str, Any] = Depends(get_current_user)):
    global execution_adapter
    env = execution_adapter.environment if execution_adapter else "paper"
    try:
        adapter = execution_adapter or BinanceFuturesAdapter(environment="paper")
        bal = adapter.get_account_balance()
        return {
            "status": "CONECTADO",
            "market": "Binance Futures USDT-M",
            "mode": "PAPER_TRADING",
            "environment": env.upper(),
            "live_locked": LIVE_TRADING_LOCKED,
            "wallet_balance_usdt": bal.get("wallet_balance_usdt", 1000.0),
            "available_balance_usdt": bal.get("available_balance_usdt", 1000.0),
            "used_margin_usdt": bal.get("used_margin_usdt", 0.0)
        }
    except Exception as e:
        return {
            "status": "ERRO_CONEXAO",
            "detail": str(e),
            "environment": env.upper(),
            "live_locked": LIVE_TRADING_LOCKED
        }

@app.get("/api/binance/pairs")
def binance_pairs(current_user: Dict[str, Any] = Depends(get_current_user)):
    recommended = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT", "ADA/USDT", "AVAX/USDT", "LINK/USDT", "NEAR/USDT"]
    ex = exchange.ExchangeService({"mode": "paper", "market_type": "future"})
    try:
        tickers = ex.exchange.fetch_tickers(recommended)
        pairs_info = []
        for sym in recommended:
            t = tickers.get(sym, {})
            pairs_info.append({
                "symbol": sym,
                "price": t.get("last", 0.0),
                "change24h": round(t.get("percentage", 0.0), 2),
                "volume24h": round(t.get("quoteVolume", 0.0), 2),
                "status": "TRADING"
            })
        return {"pairs": pairs_info}
    except Exception:
        return {
            "pairs": [
                {"symbol": "BTC/USDT", "price": 68500.0, "change24h": 1.25, "volume24h": 1500000000.0, "status": "TRADING"},
                {"symbol": "ETH/USDT", "price": 3450.0, "change24h": -0.85, "volume24h": 850000000.0, "status": "TRADING"},
                {"symbol": "BNB/USDT", "price": 620.0, "change24h": 0.45, "volume24h": 220000000.0, "status": "TRADING"},
                {"symbol": "SOL/USDT", "price": 175.0, "change24h": 3.10, "volume24h": 450000000.0, "status": "TRADING"}
            ]
        }

# --- ROTAS DE BACKTEST ---
@app.get("/api/backtest/last")
def get_last_backtest(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = auth.get_db()
    backtests = db.get("backtests", [])
    if not backtests:
        return {"has_previous": False, "backtest": None}
    return {"has_previous": True, "backtest": backtests[-1]}

@app.post("/api/backtest/run")
def run_backtest_endpoint(req: BacktestRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    if req.days not in [15, 30, 45, 60]:
        raise HTTPException(status_code=400, detail="Período de backtest deve ser 15, 30, 45 ou 60 dias.")
    if req.leverage > 15:
        raise HTTPException(status_code=400, detail="Alavancagem máxima permitida é 15x.")
    if req.entry_timeframe not in ["3m", "5m"]:
        raise HTTPException(status_code=400, detail="Timeframe de entrada deve ser 3m ou 5m.")
        
    candles_count = int(req.days * 24 * (60 / 5))
    all_trades = []
    pair_metrics = {}
    
    total_net_pnl = 0.0
    total_gross_pnl = 0.0
    total_fees = 0.0
    total_slippage = 0.0
    total_funding = 0.0
    total_trades_count = 0
    wins_count = 0
    
    for sym in req.symbols[:10]:
        try:
            bt = RobustBacktester(
                symbol=sym,
                initial_capital=1000.0 * (req.percent_capital / 100.0),
                risk_pct=0.02,
                taker_fee_pct=0.0005,
                maker_fee_pct=0.0002,
                slippage_pct=0.0002
            )
            bt.load_data()
            start_idx = max(500, len(bt.df_dict["5m"]) - candles_count)
            res = bt.run(start_idx=start_idx, end_idx=len(bt.df_dict["5m"]))
            
            pair_metrics[sym] = {
                "trades": res["total_trades"],
                "win_rate": res["win_rate"],
                "net_profit": res["net_profit"],
                "profit_factor": res["profit_factor"],
                "max_drawdown": res["max_drawdown"]
            }
            
            total_net_pnl += res["net_profit"]
            total_gross_pnl += res["gross_profit"]
            total_fees += res["total_fees"]
            total_slippage += res["total_slippage"]
            total_funding += res["total_funding"]
            total_trades_count += res["total_trades"]
            wins_count += res["wins"]
            
            if not res["df_trades"].empty:
                for t in res["df_trades"].to_dict(orient="records"):
                    t["symbol"] = sym
                    t["entry_time"] = str(t["entry_time"])
                    t["exit_time"] = str(t["exit_time"])
                    all_trades.append(t)
        except Exception as e:
            print(f"Erro no backtest de {sym}: {e}")
            
    win_rate = (wins_count / total_trades_count * 100.0) if total_trades_count > 0 else 0.0
    profit_factor = (sum([t["pnl_net"] for t in all_trades if t["pnl_net"] > 0]) / abs(sum([t["pnl_net"] for t in all_trades if t["pnl_net"] < 0]))) if any(t["pnl_net"] < 0 for t in all_trades) else 1.0
    
    snapshot = {
        "id": f"BT_{int(time.time())}",
        "timestamp": time.time(),
        "date_str": time.strftime("%Y-%m-%d %H:%M:%S"),
        "days": req.days,
        "symbols": req.symbols,
        "entry_timeframe": req.entry_timeframe,
        "percent_capital": req.percent_capital,
        "leverage": req.leverage,
        "total_trades": total_trades_count,
        "wins": wins_count,
        "losses": total_trades_count - wins_count,
        "win_rate": round(win_rate, 1),
        "gross_profit": round(total_gross_pnl, 2),
        "net_profit": round(total_net_pnl, 2),
        "profit_factor": round(profit_factor, 2),
        "total_fees": round(total_fees, 2),
        "total_slippage": round(total_slippage, 2),
        "total_funding": round(total_funding, 2),
        "pair_metrics": pair_metrics,
        "trades": all_trades[:100]
    }
    
    db = auth.get_db()
    db.setdefault("backtests", []).append(snapshot)
    auth.save_db(db)
    
    return snapshot

# --- CONTROLE OPERACIONAL E BOT ENGINE ---
@app.get("/api/bot/state")
def get_bot_state(current_user: Dict[str, Any] = Depends(get_current_user)):
    global bot_engine, execution_adapter
    adapter = execution_adapter or BinanceFuturesAdapter(environment="paper")
    bal = adapter.get_account_balance()
    positions = adapter.fetch_positions()
    
    if bot_engine is None:
        return {
            "status": "STOPPED",
            "is_running": False,
            "environment": adapter.environment.upper(),
            "live_locked": LIVE_TRADING_LOCKED,
            "emergency_stopped": adapter.is_emergency_stopped,
            "wallet_balance_usdt": bal.get("wallet_balance_usdt", 1000.0),
            "available_balance_usdt": bal.get("available_balance_usdt", 1000.0),
            "used_margin_usdt": bal.get("used_margin_usdt", 0.0),
            "positions": positions,
            "open_positions": positions,
            "recent_events": [],
            "current_price": 0.0,
            "pnl_realized_today": 0.0,
            "fees_paid_today": 0.0
        }
    
    st = bot_engine.state.copy()
    st["environment"] = adapter.environment.upper()
    st["live_locked"] = LIVE_TRADING_LOCKED
    st["emergency_stopped"] = adapter.is_emergency_stopped
    st["wallet_balance_usdt"] = bal.get("wallet_balance_usdt", 1000.0)
    st["available_balance_usdt"] = bal.get("available_balance_usdt", 1000.0)
    st["used_margin_usdt"] = bal.get("used_margin_usdt", 0.0)
    st["positions"] = positions
    return st

@app.post("/api/bot/start")
def start_bot(req: ConfigRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    global bot_engine, execution_adapter
    if req.leverage > 15:
        raise HTTPException(status_code=400, detail="Alavancagem máxima permitida é 15x.")
    if req.entry_timeframe not in ["3m", "5m"]:
        raise HTTPException(status_code=400, detail="Timeframe de entrada deve ser 3m ou 5m.")
    
    env = req.environment.lower().strip()
    if env == "live":
        if LIVE_TRADING_LOCKED:
            raise HTTPException(status_code=403, detail="EXECUÇÃO REAL BLOQUEADA: Trava mestre ativa no backend.")

    # Inicializa adaptador para o ambiente selecionado
    execution_adapter = BinanceFuturesAdapter(environment=env, symbol=req.symbols[0] if req.symbols else "BTC/USDT", leverage=req.leverage)
    
    config_dict = {
        "mode": env,
        "market_type": "future",
        "leverage": req.leverage,
        "percent_capital": req.percent_capital,
        "symbols": req.symbols[:10],
        "timeframe": req.entry_timeframe,
        "atr_multiplier": 1.5,
        "stop_loss_mode": "STRUCTURAL_PIVOT_EXACT",
        "min_rr": 1.5
    }
    
    if bot_engine is None:
        bot_engine = BotEngine()
    bot_engine.save_settings(config_dict)
    bot_engine.start()
    
    return {
        "success": True,
        "message": f"CryptoTrade EVO iniciado com sucesso no ambiente {env.upper()} ({req.leverage}x alavancagem)."
    }

@app.post("/api/bot/stop")
def stop_bot(current_user: Dict[str, Any] = Depends(get_current_user)):
    global bot_engine
    if bot_engine:
        bot_engine.stop()
        return {"success": True, "message": "CryptoTrade EVO pausado com segurança."}
    return {"success": False, "message": "Bot já estava parado."}

@app.post("/api/bot/emergency-stop")
def trigger_emergency_stop(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Botão de Emergência: bloqueia imediatamente todas as novas entradas."""
    global execution_adapter, bot_engine
    if execution_adapter:
        execution_adapter.emergency_stop("Acionado via API pelo usuário.")
    if bot_engine:
        bot_engine.stop()
    return {"success": True, "message": "PARADA DE EMERGÊNCIA ATIVADA: Novas ordens bloqueadas."}

@app.post("/api/bot/resume-emergency")
def resume_emergency_stop(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Desativa a parada de emergência após verificação."""
    global execution_adapter
    if execution_adapter:
        execution_adapter.resume_emergency_stop()
        return {"success": True, "message": "Parada de emergência desativada. Sistema pronto para operar."}
    return {"success": False, "message": "Adaptador não inicializado."}

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    active_websockets.append(ws)
    try:
        while True:
            state = get_bot_state(current_user={"username": "stream"})
            await ws.send_json(state)
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        if ws in active_websockets:
            active_websockets.remove(ws)
    except Exception:
        if ws in active_websockets:
            active_websockets.remove(ws)

auth.init_db()
