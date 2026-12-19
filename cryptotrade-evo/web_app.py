import os
import sys

# Garante suporte UTF-8 no Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
import pandas as pd

from bot_engine import BotEngine
from indicators import attach_technical_indicators
from structure import analyze_structure

app = FastAPI(title="Crypto Trading Bot Interface")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = BotEngine()

@app.on_event("startup")
def startup_event():
    import threading
    threading.Thread(target=engine.refresh_market_data, daemon=True).start()

@app.get("/api/state")
def get_state():
    """Retorna o estado completo do robô, cotação atual e histórico."""
    return {
        "state": engine.state,
        "is_running": engine.is_running,
        "settings": engine.settings,
        "logs": engine.logs[:30],
        "trade_history": engine.trade_history[:50]
    }

@app.get("/api/candles")
def get_candles(limit: int = 150):
    """
    Retorna candles históricos com séries calculadas de:
    - Velas (OHLCV)
    - As 5 Médias Móveis configuradas
    - Bandas de Bollinger (Upper, Middle, Lower)
    - Níveis de Fibonacci
    """
    try:
        df = engine.exchange.fetch_ohlcv(limit=limit)
        df = attach_technical_indicators(df, engine.settings)
        
        candles = []
        ma_series = {f"ma_{ma['id']}": [] for ma in engine.settings.get("moving_averages", []) if ma.get("enabled")}
        bb_upper = []
        bb_middle = []
        bb_lower = []

        for _, row in df.iterrows():
            t = int(row['timestamp'] / 1000)
            candles.append({
                "time": t,
                "open": float(row['open']),
                "high": float(row['high']),
                "low": float(row['low']),
                "close": float(row['close']),
                "volume": float(row['volume'])
            })

            # Médias Móveis
            for ma in engine.settings.get("moving_averages", []):
                if ma.get("enabled"):
                    col_name = f"ma_{ma['id']}_{ma['type'].lower()}_{ma['period']}"
                    val = row.get(col_name)
                    if pd.notna(val):
                        ma_series[f"ma_{ma['id']}"].append({
                            "time": t,
                            "value": round(float(val), 2)
                        })

            # Bandas de Bollinger
            if 'bb_upper' in row and pd.notna(row['bb_upper']):
                bb_upper.append({"time": t, "value": round(float(row['bb_upper']), 2)})
                bb_middle.append({"time": t, "value": round(float(row['bb_middle']), 2)})
                bb_lower.append({"time": t, "value": round(float(row['bb_lower']), 2)})

        struct = analyze_structure(df)
        return {
            "success": True,
            "candles": candles,
            "structure": struct,
            "indicators": {
                "mas": ma_series,
                "bb_upper": bb_upper,
                "bb_middle": bb_middle,
                "bb_lower": bb_lower,
                "fib_levels": engine.state.get("fib_levels", {})
            }
        }
    except Exception as e:
        return {"success": False, "candles": [], "error": str(e)}

@app.post("/api/start")
def start_bot():
    engine.start()
    return {"success": True, "status": engine.state["status"]}

@app.post("/api/stop")
def stop_bot():
    engine.stop()
    return {"success": True, "status": engine.state["status"]}

@app.post("/api/refresh")
def refresh_data():
    engine.refresh_market_data()
    return {"success": True, "state": engine.state}

@app.post("/api/close-position")
def close_position():
    res = engine.close_current_position_market()
    return res

class AdjustPositionRequest(BaseModel):
    stop_loss_pct: Optional[float] = None
    take_profit_pct: Optional[float] = None
    trailing_enabled: Optional[bool] = None
    trailing_act_pct: Optional[float] = None
    trailing_call_pct: Optional[float] = None

@app.post("/api/position/adjust")
def adjust_active_position(req: AdjustPositionRequest):
    """Regula stops, take profit e trailing stop diretamente na operação aberta."""
    try:
        updated_pos = engine.risk_manager.update_active_position_stops(
            sl_pct=req.stop_loss_pct,
            tp_pct=req.take_profit_pct,
            trailing_enabled=req.trailing_enabled,
            trailing_act=req.trailing_act_pct,
            trailing_call=req.trailing_call_pct
        )
        engine.log(f"Stops da operação aberta reconfigurados manualmente pelo usuário!", "SUCCESS")
        return {"success": True, "position": updated_pos}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/settings")
def save_settings(new_settings: Dict[str, Any]):
    try:
        engine.save_settings(new_settings)
        engine.refresh_market_data()
        return {"success": True, "settings": engine.settings}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/", response_class=HTMLResponse)
def index():
    html_path = os.path.join(os.path.dirname(__file__), "index.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>Interface HTML não encontrada.</h1>"

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
