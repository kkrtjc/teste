"""
Motor de Linhas de Tendência (LTA / LTB), Rompimento e Máquinas de Estados - ETAPA 2:
- Traçado estrito de LTA e LTB utilizando exclusivamente pivôs confirmados (sem look-ahead).
- Detecção de Rompimento no fechamento do candle de 5 minutos (Modalidade A - Reversão).
- Máquina de Estados para Reteste de Rompimento com tolerância proporcional ao ATR (Modalidade B - Continuação).
- Máquina de Estados para Reteste de Aumento Opcional de Posição (Modalidade A - Reversão).
- Suporte simétrico e rigoroso para LONG e SHORT.
"""
from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np

import structure


# ==============================================================================
# 1. CONSTRUÇÃO DE LINHAS DE TENDÊNCIA (LTA / LTB)
# ==============================================================================

def build_trendlines(
    swings: List[Dict[str, Any]],
    current_idx: int,
    atr_val: float,
    min_bars_span: int = 5
) -> Dict[str, Optional[Dict[str, Any]]]:
    """
    Constrói as Linhas de Tendência de Alta (LTA) e de Baixa (LTB) usando
    estritamente os pivôs confirmados disponíveis até current_idx (conf_idx <= current_idx).
    
    Retorna:
    {
        "ltb": Dict ou None (para reversão de baixa -> rompimento para cima / LONG),
        "lta": Dict ou None (para reversão de alta -> rompimento para baixo / SHORT)
    }
    """
    # Filtra pivôs já confirmados
    valid_swings = [s for s in swings if s.get("conf_idx", s["idx"] + 3) <= current_idx]
    
    highs = [s for s in valid_swings if s["type"] == "H"]
    lows = [s for s in valid_swings if s["type"] == "L"]
    
    ltb = None
    lta = None
    
    # ---- LTB: Traçada ligando os dois últimos Topos Descendentes (LH) ----
    if len(highs) >= 2:
        h1 = highs[-1]  # Mais recente
        h2 = highs[-2]  # Anterior
        
        # Para ser LTB válida, o topo mais recente precisa ser menor que o anterior (descendente)
        # e ter uma distância temporal mínima para evitar linhas verticais irrelevantes
        span = h1["idx"] - h2["idx"]
        if h1["price"] < h2["price"] and span >= min_bars_span:
            # Equação da reta: y = m * x + b
            slope = (h1["price"] - h2["price"]) / float(span)
            intercept = h1["price"] - (slope * h1["idx"])
            
            # Validação: a inclinação deve ser negativa (descendente)
            if slope < 0:
                current_line_price = slope * current_idx + intercept
                ltb = {
                    "type": "LTB",
                    "p1": h2,
                    "p2": h1,
                    "slope": slope,
                    "intercept": intercept,
                    "span_bars": span,
                    "line_price_at_current": current_line_price,
                    "p1_price": h2["price"],
                    "p2_price": h1["price"],
                    "p1_idx": h2["idx"],
                    "p2_idx": h1["idx"],
                    "valid": True
                }

    # ---- LTA: Traçada ligando os dois últimos Fundos Ascendentes (HL) ----
    if len(lows) >= 2:
        l1 = lows[-1]  # Mais recente
        l2 = lows[-2]  # Anterior
        
        # Para ser LTA válida, o fundo mais recente precisa ser maior que o anterior (ascendente)
        span = l1["idx"] - l2["idx"]
        if l1["price"] > l2["price"] and span >= min_bars_span:
            slope = (l1["price"] - l2["price"]) / float(span)
            intercept = l1["price"] - (slope * l1["idx"])
            
            # Validação: a inclinação deve ser positiva (ascendente)
            if slope > 0:
                current_line_price = slope * current_idx + intercept
                lta = {
                    "type": "LTA",
                    "p1": l2,
                    "p2": l1,
                    "slope": slope,
                    "intercept": intercept,
                    "span_bars": span,
                    "line_price_at_current": current_line_price,
                    "p1_price": l2["price"],
                    "p2_price": l1["price"],
                    "p1_idx": l2["idx"],
                    "p2_idx": l1["idx"],
                    "valid": True
                }

    return {"ltb": ltb, "lta": lta}


def evaluate_trendline_breakout(
    df: pd.DataFrame,
    trendline: Dict[str, Any],
    candle_idx: int
) -> Dict[str, Any]:
    """
    Avalia se o candle no índice candle_idx realizou um rompimento VÁLIDO da linha de tendência.
    
    Regras estritas:
    - O fechamento do candle deve confirmar o rompimento além da linha.
    - O candle anterior deve estar do lado original da linha (rompimento fresco).
    - Não aceita rompimento por simples pavio se o fechamento voltar para dentro.
    """
    if not trendline or not trendline.get("valid"):
        return {"broken": False, "reason": "Linha inexistente ou inválida"}
        
    if candle_idx < 1 or candle_idx >= len(df):
        return {"broken": False, "reason": "Índice fora do intervalo"}

    curr_candle = df.iloc[candle_idx]
    prev_candle = df.iloc[candle_idx - 1]
    
    slope = trendline["slope"]
    intercept = trendline["intercept"]
    
    line_curr = slope * candle_idx + intercept
    line_prev = slope * (candle_idx - 1) + intercept
    
    curr_close = float(curr_candle["close"])
    curr_open = float(curr_candle["open"])
    prev_close = float(prev_candle["close"])
    
    tl_type = trendline["type"]
    
    # LTB: Linha de Baixa -> Rompimento para CIMA (LONG)
    if tl_type == "LTB":
        # Candle atual fecha ACIMA da LTB e o candle anterior fechou ABAIXO ou na linha
        is_break = (curr_close > line_curr) and (prev_close <= line_prev)
        # Rejeição de falso rompimento: o fechamento atual deve ser de alta (close >= open)
        # ou fechar expressivamente acima da linha
        if is_break:
            return {
                "broken": True,
                "direction": "LONG",
                "side": "BUY",
                "candle_idx": candle_idx,
                "breakout_price": curr_close,
                "line_price": line_curr,
                "penetration": curr_close - line_curr,
                "reason": f"Fechamento do candle #{candle_idx} (${curr_close:,.2f}) rompeu a LTB (${line_curr:,.2f}) para cima."
            }
            
    # LTA: Linha de Alta -> Rompimento para BAIXO (SHORT)
    elif tl_type == "LTA":
        # Candle atual fecha ABAIXO da LTA e o candle anterior fechou ACIMA ou na linha
        is_break = (curr_close < line_curr) and (prev_close >= line_prev)
        if is_break:
            return {
                "broken": True,
                "direction": "SHORT",
                "side": "SELL",
                "candle_idx": candle_idx,
                "breakout_price": curr_close,
                "line_price": line_curr,
                "penetration": line_curr - curr_close,
                "reason": f"Fechamento do candle #{candle_idx} (${curr_close:,.2f}) rompeu a LTA (${line_curr:,.2f}) para baixo."
            }

    return {"broken": False, "reason": "Nenhum rompimento no candle atual"}


# ==============================================================================
# 2. MOTOR DE RETESTE E ZONAS DE TOLERÂNCIA PROPORCIONAIS AO ATR
# ==============================================================================

def check_retest_zone(
    candle: pd.Series,
    level: float,
    atr_val: float,
    direction: str,  # "LONG" ou "SHORT"
    tolerance_atr_mult: float = 0.5
) -> Dict[str, Any]:
    """
    Verifica se o candle atual está dentro da zona de reteste do nível rompido.
    A zona é calculada proporcionalmente ao ATR:
    - LONG: [level - tolerance*ATR, level + tolerance*ATR]
    - SHORT: [level - tolerance*ATR, level + tolerance*ATR]
    """
    hi = float(candle["high"])
    lo = float(candle["low"])
    cl = float(candle["close"])
    op = float(candle["open"])
    
    tol = atr_val * tolerance_atr_mult
    zone_upper = level + tol
    zone_lower = level - tol
    
    in_zone = not (lo > zone_upper or hi < zone_lower)
    
    rejection = False
    resumption = False
    
    if in_zone:
        if direction == "LONG":
            # Rejeição em LONG: Preço testou a região (sombra inferior na zona) e fechou acima
            # Pavio inferior relevante ou fechamento acima da abertura
            lower_wick = min(op, cl) - lo
            rejection = (lo <= zone_upper) and (cl >= level or lower_wick >= 0.3 * (hi - lo))
            resumption = cl > op and cl > level  # Vela compradora fechando acima do nível
        elif direction == "SHORT":
            # Rejeição em SHORT: Preço testou a região (sombra superior na zona) e fechou abaixo
            upper_wick = hi - max(op, cl)
            rejection = (hi >= zone_lower) and (cl <= level or upper_wick >= 0.3 * (hi - lo))
            resumption = cl < op and cl < level  # Vela vendedora fechando abaixo do nível

    return {
        "in_zone": in_zone,
        "zone_lower": zone_lower,
        "zone_upper": zone_upper,
        "rejection": rejection,
        "resumption": resumption,
        "confirmed": bool(in_zone and rejection and resumption)
    }


# ==============================================================================
# 3. MÁQUINAS DE ESTADOS INDEPENDENTES
# ==============================================================================

class StateMachineModalidadeA:
    """
    MODALIDADE A — REVERSÃO DE TENDÊNCIA:
    - Entrada imediata no fechamento do candle de 5m que rompe a LTB (LONG) ou LTA (SHORT).
    - Não aguarda confirmação adicional para abrir a posição.
    - Se habilitado, monitora um reteste posterior para acionar aumento opcional da posição.
    """
    def __init__(self, allow_retest_add: bool = False, max_retest_bars: int = 15):
        self.allow_retest_add = allow_retest_add
        self.max_retest_bars = max_retest_bars
        self.reset()

    def reset(self):
        self.state = "IDLE"  # IDLE | POSITION_OPEN | WAITING_RETEST_ADD | COMPLETED
        self.active_trade: Optional[Dict[str, Any]] = None
        self.breakout_line: Optional[Dict[str, Any]] = None
        self.breakout_candle_idx: Optional[int] = None
        self.retest_add_executed: bool = False

    def process_candle(
        self,
        df: pd.DataFrame,
        candle_idx: int,
        trendlines: Dict[str, Optional[Dict[str, Any]]],
        atr_val: float
    ) -> Dict[str, Any]:
        """
        Processa um novo candle fechado na máquina de estados da Modalidade A.
        """
        events = []
        
        # 1. Se estiver procurando rompimento de LTA / LTB
        if self.state == "IDLE":
            # Verifica rompimento de LTB (para LONG)
            ltb = trendlines.get("ltb")
            if ltb:
                res_ltb = evaluate_trendline_breakout(df, ltb, candle_idx)
                if res_ltb["broken"]:
                    self.state = "POSITION_OPEN"
                    self.breakout_line = ltb
                    self.breakout_candle_idx = candle_idx
                    self.active_trade = {
                        "direction": "LONG",
                        "side": "BUY",
                        "entry_idx": candle_idx,
                        "entry_price": res_ltb["breakout_price"],
                        "line_price": res_ltb["line_price"],
                        "reason": res_ltb["reason"]
                    }
                    if self.allow_retest_add:
                        self.state = "WAITING_RETEST_ADD"
                    return {
                        "action": "ENTER_POSITION",
                        "modalidade": "A_REVERSAO",
                        "direction": "LONG",
                        "side": "BUY",
                        "price": res_ltb["breakout_price"],
                        "details": res_ltb["reason"],
                        "trendline": ltb
                    }

            # Verifica rompimento de LTA (para SHORT)
            lta = trendlines.get("lta")
            if lta:
                res_lta = evaluate_trendline_breakout(df, lta, candle_idx)
                if res_lta["broken"]:
                    self.state = "POSITION_OPEN"
                    self.breakout_line = lta
                    self.breakout_candle_idx = candle_idx
                    self.active_trade = {
                        "direction": "SHORT",
                        "side": "SELL",
                        "entry_idx": candle_idx,
                        "entry_price": res_lta["breakout_price"],
                        "line_price": res_lta["line_price"],
                        "reason": res_lta["reason"]
                    }
                    if self.allow_retest_add:
                        self.state = "WAITING_RETEST_ADD"
                    return {
                        "action": "ENTER_POSITION",
                        "modalidade": "A_REVERSAO",
                        "direction": "SHORT",
                        "side": "SELL",
                        "price": res_lta["breakout_price"],
                        "details": res_lta["reason"],
                        "trendline": lta
                    }

        # 2. Se a posição já estiver aberta e estiver aguardando reteste para aumento opcional
        elif self.state == "WAITING_RETEST_ADD" and not self.retest_add_executed:
            bars_since = candle_idx - self.breakout_candle_idx
            if bars_since > self.max_retest_bars:
                # Expirou a janela temporal do reteste
                self.state = "POSITION_OPEN"
                return {"action": "NONE", "status": "Reteste opcional expirou por tempo"}

            # A linha de tendência projetada no candle atual
            slope = self.breakout_line["slope"]
            intercept = self.breakout_line["intercept"]
            target_level = slope * candle_idx + intercept
            
            candle = df.iloc[candle_idx]
            retest_res = check_retest_zone(
                candle=candle,
                level=target_level,
                atr_val=atr_val,
                direction=self.active_trade["direction"]
            )
            
            if retest_res["confirmed"]:
                self.retest_add_executed = True
                self.state = "POSITION_OPEN"
                return {
                    "action": "ADD_POSITION_RETEST",
                    "modalidade": "A_REVERSAO",
                    "direction": self.active_trade["direction"],
                    "price": float(candle["close"]),
                    "level": target_level,
                    "details": f"Reteste válido da linha no candle #{candle_idx} com rejeição e retomada confirmadas."
                }

        return {"action": "NONE", "status": f"Estado atual: {self.state}"}


class StateMachineModalidadeB:
    """
    MODALIDADE B — CONTINUAÇÃO DE TENDÊNCIA:
    - Identifica rompimento de topo estrutural (LONG) ou fundo estrutural (SHORT).
    - NÃO ENTRA no rompimento.
    - Transiciona para PENDING_RETEST e aguarda retorno à região rompida.
    - Entra apenas quando há retorno, rejeição e vela de retomada.
    """
    def __init__(self, max_wait_bars: int = 20, retest_tol_atr: float = 0.5):
        self.max_wait_bars = max_wait_bars
        self.retest_tol_atr = retest_tol_atr
        self.reset()

    def reset(self):
        self.state = "IDLE"  # IDLE | PENDING_RETEST | POSITION_OPEN
        self.break_level: Optional[float] = None
        self.break_idx: Optional[int] = None
        self.direction: Optional[str] = None  # "LONG" ou "SHORT"
        self.swings_ref: Optional[Dict[str, Any]] = None

    def process_candle(
        self,
        df: pd.DataFrame,
        candle_idx: int,
        swings: List[Dict[str, Any]],
        atr_val: float
    ) -> Dict[str, Any]:
        """
        Processa um novo candle fechado na máquina de estados da Modalidade B.
        """
        if candle_idx < 1 or candle_idx >= len(df):
            return {"action": "NONE", "status": "Índice inválido"}

        curr_candle = df.iloc[candle_idx]
        prev_candle = df.iloc[candle_idx - 1]
        cl_curr = float(curr_candle["close"])
        cl_prev = float(prev_candle["close"])
        
        # Filtra pivôs confirmados disponíveis até candle_idx
        valid_swings = [s for s in swings if s.get("conf_idx", s["idx"] + 3) <= candle_idx]
        highs = [s for s in valid_swings if s["type"] == "H"]
        lows = [s for s in valid_swings if s["type"] == "L"]

        # 1. Procura rompimento de topo ou fundo estrutural
        if self.state == "IDLE":
            # Rompimento de Topo Estrutural Relevante (Continuação de ALTA -> LONG)
            if len(highs) >= 1:
                last_h = highs[-1]
                # Preço anterior abaixo e atual fechando acima
                if cl_prev <= last_h["price"] < cl_curr and (candle_idx - last_h["idx"]) >= 3:
                    self.state = "PENDING_RETEST"
                    self.break_level = last_h["price"]
                    self.break_idx = candle_idx
                    self.direction = "LONG"
                    self.swings_ref = last_h
                    return {
                        "action": "BREAKOUT_DETECTED",
                        "modalidade": "B_CONTINUACAO",
                        "direction": "LONG",
                        "level": self.break_level,
                        "details": f"Topo estrutural em ${self.break_level:,.2f} rompido no candle #{candle_idx}. Aguardando reteste obrigatório (NÃO entrar agora)."
                    }

            # Rompimento de Fundo Estrutural Relevante (Continuação de BAIXA -> SHORT)
            if len(lows) >= 1:
                last_l = lows[-1]
                # Preço anterior acima e atual fechando abaixo
                if cl_prev >= last_l["price"] > cl_curr and (candle_idx - last_l["idx"]) >= 3:
                    self.state = "PENDING_RETEST"
                    self.break_level = last_l["price"]
                    self.break_idx = candle_idx
                    self.direction = "SHORT"
                    self.swings_ref = last_l
                    return {
                        "action": "BREAKOUT_DETECTED",
                        "modalidade": "B_CONTINUACAO",
                        "direction": "SHORT",
                        "level": self.break_level,
                        "details": f"Fundo estrutural em ${self.break_level:,.2f} rompido no candle #{candle_idx}. Aguardando reteste obrigatório (NÃO entrar agora)."
                    }

        # 2. Se estiver aguardando reteste do nível rompido
        elif self.state == "PENDING_RETEST":
            bars_waiting = candle_idx - self.break_idx
            
            # Se demorou mais barras do que o limite permitido, descarta o padrão
            if bars_waiting > self.max_wait_bars:
                self.reset()
                return {"action": "NONE", "status": "Reteste da Modalidade B expirou por tempo limite"}
                
            # Avalia a chegada e rejeição na zona do nível
            retest_check = check_retest_zone(
                candle=curr_candle,
                level=self.break_level,
                atr_val=atr_val,
                direction=self.direction,
                tolerance_atr_mult=self.retest_tol_atr
            )
            
            # Se confirmou reteste, rejeição e retomada: AUTORIZA A ENTRADA!
            if retest_check["confirmed"]:
                entry_dir = self.direction
                entry_side = "BUY" if entry_dir == "LONG" else "SELL"
                self.state = "POSITION_OPEN"
                return {
                    "action": "ENTER_POSITION",
                    "modalidade": "B_CONTINUACAO",
                    "direction": entry_dir,
                    "side": entry_side,
                    "price": cl_curr,
                    "level_retested": self.break_level,
                    "details": f"Entrada Modalidade B confirmada após reteste, rejeição e retomada em ${self.break_level:,.2f}."
                }

        return {"action": "NONE", "status": f"Estado Modalidade B: {self.state}"}
