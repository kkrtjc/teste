"""
SmartStrategy Integrada - ETAPA 5:
Orquestrador central que integra formalmente:
- structure.py (Swings confirmados, ATR dinâmico e relevância estrutural)
- trend_and_retest.py (LTA/LTB, Rompimentos de linha, Zonas de Reteste e Máquinas de Estados Mod. A e B)
- structural_risk.py (Stop Loss estrutural exato, Take Profit, R:R >= 1.5, dimensionamento por risco)
- bidirectional_execution.py (Validação de filtros Binance e adaptador Paper Trading)

Alinhamento Multi-Timeframe:
- 1D e 4H: Tendência Principal
- 1H e 15m: Confirmação Estrutural
- 5m: Gatilho Operacional e Execução

Regras de Conflito:
- Se 1D e 4H discordarem -> Conflito Macro -> NÃO OPERAR (HOLD)
- Se 1H e 15m discordarem -> Conflito de Confirmação -> NÃO OPERAR (HOLD)
- Sinais opostos simultâneos (LONG vs SHORT) -> Conflito Direcional -> NÃO OPERAR (HOLD)
- Dados ausentes, insuficientes ou vela não fechada -> NÃO OPERAR (HOLD)
- Toda operação é validada obrigatoriamente pela gestão de risco antes da autorização.
"""
import pandas as pd
from typing import Tuple, Dict, Any, List, Optional

import structure
import trend_and_retest
import structural_risk
from bidirectional_execution import MarketFilterValidator


class SmartStrategy:
    """
    Coordenador operacional completo da estratégia institucional.
    Gerencia o ciclo de análise dos 5 timeframes, as máquinas de estados das
    Modalidades A e B, os filtros de conflito e a autorização de risco.
    """
    def __init__(self, settings: Dict[str, Any], validator: Optional[MarketFilterValidator] = None):
        self.settings = settings
        self.validator = validator or MarketFilterValidator()
        
        # Máquinas de estados independentes
        allow_add = bool(settings.get("retest_add_enabled", False))
        max_retest_bars = int(settings.get("max_retest_bars", 15))
        self.sm_a = trend_and_retest.StateMachineModalidadeA(
            allow_retest_add=allow_add,
            max_retest_bars=max_retest_bars
        )
        self.sm_b = trend_and_retest.StateMachineModalidadeB(
            max_wait_bars=int(settings.get("max_wait_bars_retest", 20)),
            retest_tol_atr=float(settings.get("retest_tol_atr", 0.5))
        )
        
        # Gerenciador de risco estrutural
        risk_cfg = settings.get("risk_management", {})
        self.risk_manager = structural_risk.StructuralRiskManager(risk_cfg)
        
        # Rastreamento de sinais processados para evitar repetições
        self.last_processed_signal_id: Optional[str] = None

    def reset_state_machines(self):
        """Reseta as máquinas de estado quando não houver posição ativa ou para novas análises."""
        self.sm_a.reset()
        self.sm_b.reset()

    def update_settings(self, settings: Dict[str, Any]):
        self.settings = settings
        allow_add = bool(settings.get("retest_add_enabled", False))
        self.sm_a.allow_retest_add = allow_add
        risk_cfg = settings.get("risk_management", {})
        self.risk_manager.update_config(risk_cfg)

    def evaluate_macro_trend(self, df_1d: Optional[pd.DataFrame], df_4h: Optional[pd.DataFrame]) -> Tuple[str, str]:
        """
        Avalia a Tendência Principal nos timeframes 1D e 4H.
        Critério de Resolução de Conflito:
        - 1D ALTA e 4H ALTA -> Tendência Principal: ALTA
        - 1D BAIXA e 4H BAIXA -> Tendência Principal: BAIXA
        - Qualquer discordância ou dados insuficientes -> CONFLITO (NÃO OPERAR)
        """
        if df_1d is None or df_4h is None or len(df_1d) < 30 or len(df_4h) < 30:
            return "INDEFINIDA", "Dados insuficientes em 1D ou 4H"
            
        st_1d = structure.analyze_structure(df_1d, atr_multiplier=1.5)
        st_4h = structure.analyze_structure(df_4h, atr_multiplier=1.5)
        
        tr_1d = st_1d["trend"]
        tr_4h = st_4h["trend"]
        
        if tr_1d == "ALTA" and tr_4h == "ALTA":
            return "ALTA", f"1D ALTA e 4H ALTA (alinhados)"
        elif tr_1d == "BAIXA" and tr_4h == "BAIXA":
            return "BAIXA", f"1D BAIXA e 4H BAIXA (alinhados)"
        else:
            return "CONFLITO", f"Conflito Macro: 1D {tr_1d} vs 4H {tr_4h}"

    def evaluate_confirmation(self, df_1h: Optional[pd.DataFrame], df_15m: Optional[pd.DataFrame]) -> Tuple[str, str]:
        """
        Avalia a Confirmação Estrutural nos timeframes 1H e 15m.
        Critério de Resolução de Conflito:
        - 1H e 15m devem confirmar a mesma direção ou pelo menos não discordar ativamente.
        """
        if df_1h is None or df_15m is None or len(df_1h) < 30 or len(df_15m) < 30:
            return "INDEFINIDA", "Dados insuficientes em 1H ou 15m"
            
        st_1h = structure.analyze_structure(df_1h, atr_multiplier=1.5)
        st_15m = structure.analyze_structure(df_15m, atr_multiplier=1.5)
        
        tr_1h = st_1h["trend"]
        tr_15m = st_15m["trend"]
        
        if tr_1h == "ALTA" and tr_15m == "ALTA":
            return "ALTA", f"1H e 15m em ALTA confirmada"
        elif tr_1h == "BAIXA" and tr_15m == "BAIXA":
            return "BAIXA", f"1H e 15m em BAIXA confirmada"
        elif tr_1h != "LATERAL" and tr_15m != "LATERAL" and tr_1h != tr_15m:
            return "CONFLITO", f"Conflito Estrutural: 1H {tr_1h} vs 15m {tr_15m}"
        else:
            # Um dos tempos está lateral ou em transição
            direction = tr_1h if tr_1h != "LATERAL" else tr_15m
            return direction, f"Estrutura moderada: 1H {tr_1h}, 15m {tr_15m}"

    def evaluate(
        self,
        mtf_dfs: Any,
        candle_idx_5m: Optional[int] = None
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Ciclo completo de avaliação multi-timeframe e disparo de sinal.
        Suporta:
        1. Dicionário de DataFrames: {'1d': df, '4h': df, '1h': df, '15m': df, '5m': df}
        2. DataFrame único de entrada direta (modo legado/compatibilidade)
        """
        # Suporte a DataFrame único direto (compatibilidade)
        if isinstance(mtf_dfs, pd.DataFrame):
            df_5m = mtf_dfs
            mtf_dict: Dict[str, pd.DataFrame] = {"5m": df_5m}
        elif isinstance(mtf_dfs, dict):
            mtf_dict = mtf_dfs
            df_5m = mtf_dict.get("5m")
            if df_5m is None:
                df_5m = mtf_dict.get(self.settings.get("timeframe", "5m"))
        else:
            return "HOLD", {"reason": "Formato de dados inválido", "checklist": []}

        if df_5m is None or len(df_5m) < 30:
            return "HOLD", {"reason": "Dados insuficientes no timeframe de gatilho (5m)", "checklist": []}
            
        target_idx = candle_idx_5m if candle_idx_5m is not None else (len(df_5m) - 1)
        if target_idx < 1 or target_idx >= len(df_5m):
            return "HOLD", {"reason": "Índice de candle 5m fora dos limites", "checklist": []}

        current_candle = df_5m.iloc[target_idx]
        current_price = float(current_candle["close"])
        
        # 1. Alinhamento Multi-Timeframe
        macro_trend, macro_desc = self.evaluate_macro_trend(mtf_dict.get("1d"), mtf_dict.get("4h"))
        conf_trend, conf_desc = self.evaluate_confirmation(mtf_dict.get("1h"), mtf_dict.get("15m"))
        
        # Checklist de transparência visual para interface
        checklist_items = [
            {"label": "Alinhamento Macro (1D/4H)", "met": macro_trend != "CONFLITO", "detail": macro_desc},
            {"label": "Confirmação Estrutural (1H/15m)", "met": conf_trend != "CONFLITO", "detail": conf_desc}
        ]
        
        # 2. Dados estruturais no timeframe de gatilho (5m)
        atr_series = structure.compute_historical_atr(df_5m, period=14)
        atr_val = float(atr_series.iloc[target_idx])
        swings_5m = structure.find_swings(
            df=df_5m,
            left=3,
            right=3,
            atr_multiplier=float(self.settings.get("atr_multiplier", 1.5)),
            as_of_idx=target_idx
        )
        
        # Constrói linhas de tendência confirmadas
        trendlines = trend_and_retest.build_trendlines(swings_5m, current_idx=target_idx, atr_val=atr_val)

        # 3. Processamento independente das duas máquinas de estados
        evt_a = self.sm_a.process_candle(df_5m, candle_idx=target_idx, trendlines=trendlines, atr_val=atr_val)
        evt_b = self.sm_b.process_candle(df_5m, candle_idx=target_idx, swings=swings_5m, atr_val=atr_val)

        # 4. Resolução de Conflitos entre Modalidades e Direções
        # Caso ambas disparem no mesmo candle:
        if evt_a["action"] == "ENTER_POSITION" and evt_b["action"] == "ENTER_POSITION":
            # Conflito de modalidades no mesmo candle -> Comportamento padrão seguro: não operar
            if evt_a["direction"] != evt_b["direction"]:
                return "HOLD", {
                    "reason": f"Conflito crítico: Modalidade A disparou {evt_a['direction']} e Modalidade B disparou {evt_b['direction']} no mesmo candle.",
                    "macro": macro_desc, "confirmation": conf_desc
                }
            # Se forem para o mesmo lado, prioriza a Modalidade A (rompimento de reversão fresco)
            chosen_evt = evt_a
        elif evt_a["action"] == "ENTER_POSITION":
            chosen_evt = evt_a
        elif evt_b["action"] == "ENTER_POSITION":
            chosen_evt = evt_b
        elif evt_a["action"] == "ADD_POSITION_RETEST":
            chosen_evt = evt_a
        else:
            # Nenhum sinal de entrada ou aumento
            return "HOLD", {
                "reason": f"Aguardando gatilho: Mod. A ({evt_a.get('status', 'IDLE')}) | Mod. B ({evt_b.get('status', 'IDLE')})",
                "macro": macro_desc,
                "confirmation": conf_desc,
                "price": current_price,
                "checklist": checklist_items
            }

        # 5. Tratamento de Aumento Opcional na Modalidade A
        if chosen_evt["action"] == "ADD_POSITION_RETEST":
            # Repassa para avaliação de risco
            return "ADD", {
                "modalidade": "A_REVERSAO",
                "action": "ADD_POSITION_RETEST",
                "direction": chosen_evt["direction"],
                "price": chosen_evt["price"],
                "level": chosen_evt.get("level"),
                "reason": chosen_evt["details"]
            }

        # 6. Validação de Filtros de Tendência MTF para Entradas Novas
        direction = chosen_evt["direction"]
        
        # Para Modalidade B (Continuação): a tendência principal e confirmação DEVEM estar alinhadas
        if chosen_evt["modalidade"] == "B_CONTINUACAO":
            if direction == "LONG" and (macro_trend != "ALTA" or conf_trend == "BAIXA"):
                return "HOLD", {
                    "reason": f"Entrada Mod. B (LONG) bloqueada: Macro={macro_desc} | Confirmação={conf_desc}",
                    "blocked_direction": direction
                }
            if direction == "SHORT" and (macro_trend != "BAIXA" or conf_trend == "ALTA"):
                return "HOLD", {
                    "reason": f"Entrada Mod. B (SHORT) bloqueada: Macro={macro_desc} | Confirmação={conf_desc}",
                    "blocked_direction": direction
                }

        # Para Modalidade A (Reversão): espera-se que o macro venha da tendência anterior que está sendo revertida
        # mas não pode haver conflito violento não resolvido
        if macro_trend == "CONFLITO":
            return "HOLD", {
                "reason": f"Entrada bloqueada por conflito nos timeframes principais: {macro_desc}",
                "blocked_direction": direction
            }

        # 7. Identificação do Pivô Estrutural de Referência para Stop Loss
        valid_swings = [s for s in swings_5m if s.get("conf_idx", s["idx"] + 3) <= target_idx]
        if direction == "LONG":
            lows = [s for s in valid_swings if s["type"] == "L" and s["price"] < current_price]
            if not lows:
                return "HOLD", {"reason": "Operação rejeitada: nenhum fundo estrutural disponível para ancorar o Stop Loss."}
            ref_pivot = lows[-1]["price"]
        else: # SHORT
            highs = [s for s in valid_swings if s["type"] == "H" and s["price"] > current_price]
            if not highs:
                return "HOLD", {"reason": "Operação rejeitada: nenhum topo estrutural disponível para ancorar o Stop Loss."}
            ref_pivot = highs[-1]["price"]

        # 8. Validação Obrigatória de Gestão de Risco e Relação R:R >= 1.5
        risk_eval = self.risk_manager.evaluate_entry_opportunity(
            direction=direction,
            entry_price=current_price,
            pivot_price=ref_pivot,
            swings=swings_5m,
            current_idx=target_idx
        )

        if not risk_eval["approved"]:
            return "HOLD", {
                "reason": f"Sinal técnico detectado ({chosen_evt['details']}), mas reprovado pela Gestão de Risco: {risk_eval['reason']}",
                "risk_eval": risk_eval,
                "direction": direction
            }

        # 9. Validação de Filtros da Binance (quantidade mínima e nocional)
        valid, filt_reason, valid_amount, valid_price = self.validator.validate_order(
            amount=risk_eval["amount"],
            price=current_price
        )
        if not valid:
            return "HOLD", {
                "reason": f"Operação rejeitada pelos filtros da Binance: {filt_reason}",
                "risk_eval": risk_eval
            }

        # Identificador determinístico do gatilho para proteção contra duplicidade
        trigger_id = f"{chosen_evt['modalidade']}_{direction}_{target_idx}_{int(current_price)}"
        if trigger_id == self.last_processed_signal_id:
            return "HOLD", {"reason": f"Sinal duplicado ignorado ({trigger_id})."}

        self.last_processed_signal_id = trigger_id
        signal_action = "BUY" if direction == "LONG" else "SELL"

        meta = {
            "signal": signal_action,
            "direction": direction,
            "modalidade": chosen_evt["modalidade"],
            "entry_price": valid_price,
            "amount": valid_amount,
            "stop_loss": risk_eval["stop_loss"],
            "take_profit": risk_eval["take_profit"],
            "rr_ratio": risk_eval["rr_ratio"],
            "net_profit_usd": risk_eval["net_profit_usd"],
            "net_risk_usd": risk_eval["net_risk_usd"],
            "trigger_id": trigger_id,
            "details": chosen_evt["details"],
            "macro": macro_desc,
            "confirmation": conf_desc,
            "ref_pivot_price": ref_pivot
        }

        return signal_action, meta
