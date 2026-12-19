import os
import json
import math
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from datetime import datetime

from strategy import SmartStrategy
from bidirectional_execution import MarketFilterValidator

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

class RobustBacktester:
    """
    Motor de Backtest Realista para Binance Futures USDT-M.
    Utiliza estritamente a classe SmartStrategy das Etapas 1-5 sem simplificação de regras.
    """
    def __init__(
        self,
        symbol: str = "BTC/USDT",
        initial_capital: float = 1000.0,
        risk_pct: float = 0.02, # 2% de risco máx por trade
        taker_fee_pct: float = 0.0005, # 0.05% taker fee
        maker_fee_pct: float = 0.0002, # 0.02% maker fee
        slippage_pct: float = 0.0002,  # 0.02% slippage de entrada/saída a mercado
        use_pyramiding: bool = True,   # Aumento de posição da Modalidade A
        strategy_settings: Optional[Dict[str, Any]] = None,
        filter_mode: Optional[str] = None # None (todas), "MOD_A", "MOD_B", "LONG_ONLY", "SHORT_ONLY"
    ):
        self.symbol = symbol
        self.initial_capital = initial_capital
        self.capital = initial_capital
        self.risk_pct = risk_pct
        self.taker_fee_pct = taker_fee_pct
        self.maker_fee_pct = maker_fee_pct
        self.slippage_pct = slippage_pct
        self.use_pyramiding = use_pyramiding
        self.filter_mode = filter_mode
        
        # Carrega filtros da Binance salvos
        filters_path = os.path.join(DATA_DIR, "market_filters.json")
        market_meta = {}
        if os.path.exists(filters_path):
            with open(filters_path, "r") as f:
                all_filters = json.load(f)
                market_meta = all_filters.get(symbol, {})
                
        self.validator = MarketFilterValidator(market_meta)
        
        # Configura a estratégia idêntica ao bot de produção
        base_settings = {
            "symbol": symbol,
            "timeframe": "5m",
            "atr_multiplier": 1.5,
            "left_bars": 5,
            "right_bars": 5,
            "min_rr": 1.5,
            "max_risk_pct": risk_pct,
            "taker_fee_pct": taker_fee_pct,
            "maker_fee_pct": maker_fee_pct,
            "slippage_pct": slippage_pct,
            "enable_pyramiding": use_pyramiding
        }
        if strategy_settings:
            base_settings.update(strategy_settings)
            
        self.strategy = SmartStrategy(base_settings)
        
        # Posição ativa
        self.position = None
        self.trades = []
        self.equity_curve = []
        
        # Dados carregados
        self.df_dict = {}
        self.df_funding = pd.DataFrame()
        
    def load_data(self):
        clean_sym = self.symbol.replace("/", "_")
        for tf in ["1d", "4h", "1h", "15m", "5m"]:
            path = os.path.join(DATA_DIR, f"{clean_sym}_{tf}.csv")
            if not os.path.exists(path):
                raise FileNotFoundError(f"Arquivo não encontrado: {path}")
            df = pd.read_csv(path)
            df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df.sort_values(by="timestamp", inplace=True)
            df.reset_index(drop=True, inplace=True)
            self.df_dict[tf] = df
            
        fund_path = os.path.join(DATA_DIR, f"{clean_sym}_funding.csv")
        if os.path.exists(fund_path):
            df_fund = pd.read_csv(fund_path)
            df_fund["datetime"] = pd.to_datetime(df_fund["timestamp"], unit="ms", utc=True)
            df_fund.sort_values(by="timestamp", inplace=True)
            df_fund.reset_index(drop=True, inplace=True)
            self.df_funding = df_fund

    def run(self, start_idx: int = 500, end_idx: Optional[int] = None):
        """
        Executa a simulação candle por candle (5m) garantindo estrita causalidade temporal.
        """
        df_5m = self.df_dict["5m"]
        df_15m = self.df_dict["15m"]
        df_1h = self.df_dict["1h"]
        df_4h = self.df_dict["4h"]
        df_1d = self.df_dict["1d"]
        
        total_len = len(df_5m) if end_idx is None else min(len(df_5m), end_idx)
        
        print(f"Iniciando simulação de {self.symbol} de {start_idx} até {total_len} candles...")
        
        # Pré-indexação de timestamps para pesquisa binária rápida sem lookahead
        ts_15m = df_15m["timestamp"].values
        ts_1h = df_1h["timestamp"].values
        ts_4h = df_4h["timestamp"].values
        ts_1d = df_1d["timestamp"].values
        
        fund_ts = self.df_funding["timestamp"].values if not self.df_funding.empty else np.array([])
        fund_rates = self.df_funding["fundingRate"].values if not self.df_funding.empty else np.array([])
        
        # Histórico de capital
        self.equity_curve = []
        
        for i in range(start_idx, total_len):
            current_5m = df_5m.iloc[i]
            prev_5m = df_5m.iloc[i-1]
            t_curr = current_5m["timestamp"]
            open_curr = current_5m["open"]
            high_curr = current_5m["high"]
            low_curr = current_5m["low"]
            close_curr = current_5m["close"]
            dt_curr = current_5m["datetime"]
            
            # --- 1. SE TIVER POSIÇÃO ABERTA, PROCESSA EXECUTANDO NO CANDLE ATUAL ---
            if self.position is not None:
                # Verifica cobrança de funding se cruzou janela de funding
                # Funding ocorre a cada 8h (00:00, 08:00, 16:00 UTC)
                if len(fund_ts) > 0:
                    fund_idx = np.searchsorted(fund_ts, t_curr)
                    if 0 <= fund_idx < len(fund_ts):
                        f_time = fund_ts[fund_idx]
                        if prev_5m["timestamp"] < f_time <= t_curr and f_time not in self.position["fundings_applied"]:
                            f_rate = fund_rates[fund_idx]
                            # Posição LONG paga funding se taxa for positiva; SHORT recebe
                            notional = self.position["amount"] * open_curr
                            funding_cost = notional * f_rate if self.position["side"] == "LONG" else -notional * f_rate
                            self.capital -= funding_cost
                            self.position["total_funding"] += funding_cost
                            self.position["fundings_applied"].add(f_time)
                
                # Checagem de Stop Loss e Take Profit estruturais
                side = self.position["side"]
                sl = self.position["stop_loss"]
                tp = self.position["take_profit"]
                
                stop_hit = False
                tp_hit = False
                
                if side == "LONG":
                    if low_curr <= sl:
                        stop_hit = True
                    if high_curr >= tp:
                        tp_hit = True
                else: # SHORT
                    if high_curr >= sl:
                        stop_hit = True
                    if low_curr <= tp:
                        tp_hit = True
                        
                # Tratamento conservador de ambiguidade (se ambos atingidos no mesmo candle)
                if stop_hit and tp_hit:
                    # Premissa conservadora institucional: Stop é acionado primeiro
                    stop_hit = True
                    tp_hit = False
                    
                if stop_hit:
                    # Executa Stop com slippage a mercado
                    if side == "LONG":
                        exec_price = min(open_curr, sl) * (1.0 - self.slippage_pct)
                        gross_pnl = self.position["amount"] * (exec_price - self.position["entry_price"])
                    else:
                        exec_price = max(open_curr, sl) * (1.0 + self.slippage_pct)
                        gross_pnl = self.position["amount"] * (self.position["entry_price"] - exec_price)
                        
                    fee = (self.position["amount"] * exec_price) * self.taker_fee_pct
                    slippage_cost = abs(exec_price - sl) * self.position["amount"]
                    net_pnl = gross_pnl - fee - self.position["entry_fee"] - self.position["total_funding"]
                    self.capital += self.position["margin_allocated"] + net_pnl
                    
                    self.trades.append({
                        "id": len(self.trades) + 1,
                        "symbol": self.symbol,
                        "side": side,
                        "mode": self.position["mode"],
                        "entry_time": self.position["entry_time"],
                        "exit_time": dt_curr,
                        "entry_price": self.position["entry_price"],
                        "exit_price": exec_price,
                        "amount": self.position["amount"],
                        "pnl_gross": gross_pnl,
                        "fees": self.position["entry_fee"] + fee,
                        "funding": self.position["total_funding"],
                        "slippage": slippage_cost + self.position["entry_slippage"],
                        "pnl_net": net_pnl,
                        "result": "LOSS_STOP",
                        "capital": self.capital
                    })
                    self.position = None
                    self.equity_curve.append({"datetime": dt_curr, "capital": self.capital})
                    continue
                    
                elif tp_hit:
                    # Executa Take Profit com taxa limit (maker) sem slippage adverso
                    exec_price = tp
                    if side == "LONG":
                        gross_pnl = self.position["amount"] * (exec_price - self.position["entry_price"])
                    else:
                        gross_pnl = self.position["amount"] * (self.position["entry_price"] - exec_price)
                        
                    fee = (self.position["amount"] * exec_price) * self.maker_fee_pct
                    net_pnl = gross_pnl - fee - self.position["entry_fee"] - self.position["total_funding"]
                    self.capital += self.position["margin_allocated"] + net_pnl
                    
                    self.trades.append({
                        "id": len(self.trades) + 1,
                        "symbol": self.symbol,
                        "side": side,
                        "mode": self.position["mode"],
                        "entry_time": self.position["entry_time"],
                        "exit_time": dt_curr,
                        "entry_price": self.position["entry_price"],
                        "exit_price": exec_price,
                        "amount": self.position["amount"],
                        "pnl_gross": gross_pnl,
                        "fees": self.position["entry_fee"] + fee,
                        "funding": self.position["total_funding"],
                        "slippage": self.position["entry_slippage"],
                        "pnl_net": net_pnl,
                        "result": "WIN_TP",
                        "capital": self.capital
                    })
                    self.position = None
                    self.equity_curve.append({"datetime": dt_curr, "capital": self.capital})
                    continue
                    
            # Marca equity a cada barra (mesmo sem fechar trade)
            unrealized_pnl = 0.0
            if self.position is not None:
                p_curr = close_curr
                if self.position["side"] == "LONG":
                    unrealized_pnl = self.position["amount"] * (p_curr - self.position["entry_price"])
                else:
                    unrealized_pnl = self.position["amount"] * (self.position["entry_price"] - p_curr)
            self.equity_curve.append({"datetime": dt_curr, "capital": self.capital + unrealized_pnl})
            
            # --- 2. GERAÇÃO DE SINAIS: EXECUTADO NO FECHAMENTO DO CANDLE ANTERIOR (i-1) ---
            # Para evitar estritamente qualquer lookahead bias:
            # O sinal é gerado usando os dados encerrados até i-1.
            # A execução acontece na ABERTURA do candle i (open_curr) com slippage realista.
            
            t_closed = prev_5m["timestamp"]
            
            # Recorta os timeframes até o momento t_closed (estritamente encerrados)
            # 5m: até o índice i (exclusive i, ou seja, iloc[:i])
            w_5m = df_5m.iloc[max(0, i - 300):i].copy()
            
            # 15m: busca quantos candles de 15m se encerraram até t_closed
            idx_15m = np.searchsorted(ts_15m, t_closed, side="right")
            w_15m = df_15m.iloc[max(0, idx_15m - 200):idx_15m].copy()
            
            # 1h:
            idx_1h = np.searchsorted(ts_1h, t_closed, side="right")
            w_1h = df_1h.iloc[max(0, idx_1h - 200):idx_1h].copy()
            
            # 4h:
            idx_4h = np.searchsorted(ts_4h, t_closed, side="right")
            w_4h = df_4h.iloc[max(0, idx_4h - 150):idx_4h].copy()
            
            # 1d:
            idx_1d = np.searchsorted(ts_1d, t_closed, side="right")
            w_1d = df_1d.iloc[max(0, idx_1d - 100):idx_1d].copy()
            
            mtf_window = {
                "5m": w_5m,
                "15m": w_15m,
                "1h": w_1h,
                "4h": w_4h,
                "1d": w_1d
            }
            
            # Se não há posição ativa no portfólio, as máquinas de estado devem estar aptas a capturar novos sinais
            if self.position is None:
                self.strategy.reset_state_machines()
                
            # Avalia na SmartStrategy
            signal, meta = self.strategy.evaluate(mtf_window)
            
            # Aplica filtros de teste (se requisitado isolar modalidades)
            if self.filter_mode:
                if self.filter_mode == "MOD_A" and meta.get("mode") != "MODALIDADE_A":
                    signal = "HOLD"
                elif self.filter_mode == "MOD_B" and meta.get("mode") != "MODALIDADE_B":
                    signal = "HOLD"
                elif self.filter_mode == "LONG_ONLY" and signal != "BUY":
                    signal = "HOLD"
                elif self.filter_mode == "SHORT_ONLY" and signal != "SELL":
                    signal = "HOLD"
            
            # --- 3. EXECUÇÃO DE NOVAS ORDENS / AUMENTO DE POSIÇÃO ---
            if signal in ["BUY", "SELL"] and self.position is None:
                side = "LONG" if signal == "BUY" else "SHORT"
                
                # Executa no open_curr com slippage
                if side == "LONG":
                    actual_entry = open_curr * (1.0 + self.slippage_pct)
                    entry_slip = (actual_entry - open_curr)
                else:
                    actual_entry = open_curr * (1.0 - self.slippage_pct)
                    entry_slip = (open_curr - actual_entry)
                    
                stop_loss = meta.get("stop_loss")
                take_profit = meta.get("take_profit")
                
                # Se a estratégia não definiu stop válido, descarta
                if not stop_loss or not take_profit:
                    continue
                    
                # Checa se o stop está do lado correto em relação ao actual_entry
                if side == "LONG" and stop_loss >= actual_entry:
                    continue
                if side == "SHORT" and stop_loss <= actual_entry:
                    continue
                    
                # Risco por unidade
                risk_per_unit = abs(actual_entry - stop_loss)
                if risk_per_unit <= 0:
                    continue
                    
                # Dimensionamento de posição: Risco financeiro máx = capital * risk_pct
                max_risk_usd = self.capital * self.risk_pct
                raw_amount = max_risk_usd / risk_per_unit
                
                # Validação de filtros da Binance (LOT_SIZE, MIN_NOTIONAL)
                is_valid, filt_reason, exec_amount, exec_price = self.validator.validate_order(raw_amount, actual_entry)
                if not is_valid:
                    continue
                    
                notional = exec_amount * exec_price
                
                # Limite prudencial: margem necessária com alavancagem 10x
                margin_req = notional / 10.0
                if margin_req > self.capital * 0.90:
                    continue
                    
                # Taxas de entrada
                entry_fee = notional * self.taker_fee_pct
                entry_slippage_cost = entry_slip * exec_amount
                
                self.capital -= margin_req
                
                self.position = {
                    "side": side,
                    "mode": meta.get("modalidade", meta.get("mode", "UNKNOWN")),
                    "entry_time": dt_curr,
                    "entry_price": actual_entry,
                    "amount": exec_amount,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "margin_allocated": margin_req,
                    "entry_fee": entry_fee,
                    "entry_slippage": entry_slippage_cost,
                    "total_funding": 0.0,
                    "fundings_applied": set(),
                    "pyramided": False
                }
                
            elif signal in ["BUY", "SELL"] and self.position is not None and self.use_pyramiding:
                # Opcional aumento de posição na Modalidade A (Reteste aprovado)
                p_side = self.position["side"]
                curr_signal_side = "LONG" if signal == "BUY" else "SHORT"
                
                if (
                    p_side == curr_signal_side and
                    not self.position["pyramided"] and
                    meta.get("mode") == "MODALIDADE_A" and
                    meta.get("retest_confirmed", False)
                ):
                    # Adiciona 50% da posição inicial respeitando os limites
                    add_amount_raw = self.position["amount"] * 0.5
                    if p_side == "LONG":
                        add_entry = open_curr * (1.0 + self.slippage_pct)
                    else:
                        add_entry = open_curr * (1.0 - self.slippage_pct)
                        
                    is_valid, filt_reason, add_amount, add_price = self.validator.validate_order(add_amount_raw, add_entry)
                    if is_valid:
                        add_notional = add_amount * add_price
                        add_margin = add_notional / 10.0
                        
                        if add_margin <= self.capital * 0.8:
                            self.capital -= add_margin
                            
                            # Recalcula preço médio ponderado
                            old_amt = self.position["amount"]
                            old_px = self.position["entry_price"]
                            new_amt = old_amt + add_amount
                            new_px = ((old_amt * old_px) + (add_amount * add_entry)) / new_amt
                            
                            add_fee = add_notional * self.taker_fee_pct
                            self.position["amount"] = new_amt
                            self.position["entry_price"] = new_px
                            self.position["margin_allocated"] += add_margin
                            self.position["entry_fee"] += add_fee
                            self.position["pyramided"] = True

        # Fecha trade em aberto no final da simulação a preço de mercado
        if self.position is not None:
            last_5m = df_5m.iloc[total_len - 1]
            close_final = last_5m["close"]
            dt_final = last_5m["datetime"]
            side = self.position["side"]
            
            if side == "LONG":
                exec_price = close_final * (1.0 - self.slippage_pct)
                gross_pnl = self.position["amount"] * (exec_price - self.position["entry_price"])
            else:
                exec_price = close_final * (1.0 + self.slippage_pct)
                gross_pnl = self.position["amount"] * (self.position["entry_price"] - exec_price)
                
            fee = (self.position["amount"] * exec_price) * self.taker_fee_pct
            net_pnl = gross_pnl - fee - self.position["entry_fee"] - self.position["total_funding"]
            self.capital += self.position["margin_allocated"] + net_pnl
            
            self.trades.append({
                "id": len(self.trades) + 1,
                "symbol": self.symbol,
                "side": side,
                "mode": self.position["mode"],
                "entry_time": self.position["entry_time"],
                "exit_time": dt_final,
                "entry_price": self.position["entry_price"],
                "exit_price": exec_price,
                "amount": self.position["amount"],
                "pnl_gross": gross_pnl,
                "fees": self.position["entry_fee"] + fee,
                "funding": self.position["total_funding"],
                "slippage": self.position["entry_slippage"],
                "pnl_net": net_pnl,
                "result": "CLOSE_END",
                "capital": self.capital
            })
            self.position = None
            
        return self.compute_metrics()

    def compute_metrics(self) -> Dict[str, Any]:
        """Calcula todas as 12 métricas obrigatórias da especificação."""
        df_trades = pd.DataFrame(self.trades)
        
        if df_trades.empty:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "net_profit": 0.0,
                "return_pct": 0.0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "sharpe_ratio": 0.0,
                "gross_profit": 0.0,
                "total_fees": 0.0,
                "total_funding": 0.0,
                "total_slippage": 0.0,
                "max_losing_streak": 0,
                "avg_win": 0.0,
                "avg_loss": 0.0,
                "df_trades": df_trades,
                "df_equity": pd.DataFrame(self.equity_curve)
            }
            
        wins = df_trades[df_trades["pnl_net"] > 0]
        losses = df_trades[df_trades["pnl_net"] <= 0]
        
        total_trades = len(df_trades)
        win_count = len(wins)
        loss_count = len(losses)
        
        win_rate = (win_count / total_trades) * 100.0 if total_trades > 0 else 0.0
        gross_profit = df_trades["pnl_gross"].sum()
        net_profit = df_trades["pnl_net"].sum()
        return_pct = (net_profit / self.initial_capital) * 100.0
        
        sum_wins = wins["pnl_net"].sum() if not wins.empty else 0.0
        sum_losses = abs(losses["pnl_net"].sum()) if not losses.empty else 0.0
        profit_factor = (sum_wins / sum_losses) if sum_losses > 0 else (999.0 if sum_wins > 0 else 0.0)
        
        expectancy = net_profit / total_trades if total_trades > 0 else 0.0
        avg_win = wins["pnl_net"].mean() if not wins.empty else 0.0
        avg_loss = losses["pnl_net"].mean() if not losses.empty else 0.0
        
        # Sequência máxima de derrotas
        max_streak = 0
        current_streak = 0
        for pnl in df_trades["pnl_net"]:
            if pnl <= 0:
                current_streak += 1
                if current_streak > max_streak:
                    max_streak = current_streak
            else:
                current_streak = 0
                
        # Drawdown a partir da curva de capital
        df_eq = pd.DataFrame(self.equity_curve)
        max_dd = 0.0
        sharpe = 0.0
        
        if not df_eq.empty:
            df_eq["peak"] = df_eq["capital"].cummax()
            df_eq["drawdown"] = (df_eq["capital"] - df_eq["peak"]) / df_eq["peak"]
            max_dd = abs(df_eq["drawdown"].min()) * 100.0
            
            # Sharpe diário anualizado
            df_eq["date"] = df_eq["datetime"].dt.date
            daily = df_eq.groupby("date")["capital"].last().pct_change().dropna()
            if len(daily) > 5 and daily.std() > 0:
                # Anualização de crypto: 365 dias
                sharpe = float((daily.mean() / daily.std()) * math.sqrt(365))
                
        total_fees = df_trades["fees"].sum()
        total_funding = df_trades["funding"].sum()
        total_slippage = df_trades["slippage"].sum()
        
        return {
            "total_trades": total_trades,
            "wins": win_count,
            "losses": loss_count,
            "win_rate": win_rate,
            "gross_profit": gross_profit,
            "net_profit": net_profit,
            "return_pct": return_pct,
            "profit_factor": profit_factor,
            "expectancy": expectancy,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "max_drawdown": max_dd,
            "sharpe_ratio": sharpe,
            "max_losing_streak": max_streak,
            "total_fees": total_fees,
            "total_funding": total_funding,
            "total_slippage": total_slippage,
            "df_trades": df_trades,
            "df_equity": df_eq
        }
