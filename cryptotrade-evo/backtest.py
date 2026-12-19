import sys
import io

# Garante suporte UTF-8 no terminal Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

import pandas as pd
from tabulate import tabulate
from colorama import init, Fore, Style

from config import Config
from exchange import ExchangeService
from indicators import attach_all_indicators
from strategy import TechnicalStrategy

init(autoreset=True)

def run_backtest(symbol: str = "BTC/USDT", timeframe: str = "1h", candle_limit: int = 500):
    print(Fore.CYAN + f"\n=======================================================")
    print(Fore.CYAN + f"   INICIANDO BACKTEST: {symbol} [{timeframe}] - {candle_limit} candles")
    print(Fore.CYAN + f"=======================================================\n")

    exchange = ExchangeService(Config)
    print("Baixando dados históricos da Binance...")
    df = exchange.fetch_ohlcv(symbol=symbol, timeframe=timeframe, limit=candle_limit)
    df = attach_all_indicators(df, Config)

    strategy = TechnicalStrategy(Config)

    initial_capital = 1000.0
    capital = initial_capital
    position = None
    trades = []

    stop_loss_pct = Config.STOP_LOSS_PCT
    take_profit_pct = Config.TAKE_PROFIT_PCT

    # Percorre os candles simulando a passagem do tempo
    for i in range(Config.EMA_SLOW + 5, len(df)):
        window = df.iloc[:i+1]
        candle = window.iloc[-1]
        curr_price = candle['close']
        timestamp = candle['datetime']

        # 1. Se estiver posicionado, verifica stop loss / take profit primeiro
        if position is not None:
            entry_price = position['entry_price']
            pnl_pct = (curr_price - entry_price) / entry_price

            # Checa Stop-Loss
            if pnl_pct <= -stop_loss_pct:
                exit_price = entry_price * (1.0 - stop_loss_pct)
                pnl_usd = position['amount'] * (exit_price - entry_price)
                capital += position['cost_usd'] + pnl_usd
                trades.append({
                    "type": "SELL (Stop Loss)",
                    "entry_time": position['time'],
                    "exit_time": timestamp,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pnl_pct": -stop_loss_pct * 100.0,
                    "pnl_usd": pnl_usd,
                    "capital": capital
                })
                position = None
                continue

            # Checa Take-Profit
            if pnl_pct >= take_profit_pct:
                exit_price = entry_price * (1.0 + take_profit_pct)
                pnl_usd = position['amount'] * (exit_price - entry_price)
                capital += position['cost_usd'] + pnl_usd
                trades.append({
                    "type": "SELL (Take Profit)",
                    "entry_time": position['time'],
                    "exit_time": timestamp,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pnl_pct": take_profit_pct * 100.0,
                    "pnl_usd": pnl_usd,
                    "capital": capital
                })
                position = None
                continue

        # 2. Avalia sinais da estratégia
        signal, meta = strategy.evaluate(window)

        if signal == "BUY" and position is None:
            # Aloca US$ 100 por trade (ou até o saldo restante)
            trade_size = min(Config.POSITION_SIZE_USD, capital)
            if trade_size > 10:
                amount = trade_size / curr_price
                capital -= trade_size
                position = {
                    "time": timestamp,
                    "entry_price": curr_price,
                    "amount": amount,
                    "cost_usd": trade_size
                }

        elif signal == "SELL" and position is not None:
            # Saída por sinal técnico
            entry_price = position['entry_price']
            pnl_usd = position['amount'] * (curr_price - entry_price)
            pnl_pct = ((curr_price - entry_price) / entry_price) * 100.0
            capital += position['cost_usd'] + pnl_usd
            trades.append({
                "type": "SELL (Sinal Técnico)",
                "entry_time": position['time'],
                "exit_time": timestamp,
                "entry_price": entry_price,
                "exit_price": curr_price,
                "pnl_pct": pnl_pct,
                "pnl_usd": pnl_usd,
                "capital": capital
            })
            position = None

    # Se ainda estiver em posição no final do backtest, fecha a mercado
    if position is not None:
        curr_price = df.iloc[-1]['close']
        entry_price = position['entry_price']
        pnl_usd = position['amount'] * (curr_price - entry_price)
        pnl_pct = ((curr_price - entry_price) / entry_price) * 100.0
        capital += position['cost_usd'] + pnl_usd
        trades.append({
            "type": "FECHAMENTO FINAL",
            "entry_time": position['time'],
            "exit_time": df.iloc[-1]['datetime'],
            "entry_price": entry_price,
            "exit_price": curr_price,
            "pnl_pct": pnl_pct,
            "pnl_usd": pnl_usd,
            "capital": capital
        })

    # Métricas de Desempenho
    total_trades = len(trades)
    winning_trades = [t for t in trades if t['pnl_usd'] > 0]
    losing_trades = [t for t in trades if t['pnl_usd'] <= 0]
    win_rate = (len(winning_trades) / total_trades * 100.0) if total_trades > 0 else 0.0
    total_profit = capital - initial_capital
    profit_pct = (total_profit / initial_capital) * 100.0

    gross_gain = sum(t['pnl_usd'] for t in winning_trades)
    gross_loss = abs(sum(t['pnl_usd'] for t in losing_trades))
    profit_factor = (gross_gain / gross_loss) if gross_loss > 0 else float('inf')

    # Exibe Resumo
    print("\n" + Style.BRIGHT + "================ RESULTADOS DO BACKTEST ================")
    summary = [
        ["Capital Inicial", f"${initial_capital:.2f}"],
        ["Capital Final", f"${capital:.2f}"],
        ["Lucro / Prejuízo Total", f"${total_profit:+.2f} ({profit_pct:+.2f}%)"],
        ["Total de Operações", total_trades],
        ["Operações Lucrativas", len(winning_trades)],
        ["Operações com Prejuízo", len(losing_trades)],
        ["Taxa de Acerto (Win Rate)", f"{win_rate:.1f}%"],
        ["Fator de Lucro (Profit Factor)", f"{profit_factor:.2f}"]
    ]
    print(tabulate(summary, tablefmt="grid"))

    if trades:
        print("\nÚltimos Trades Executados:")
        table_data = []
        for t in trades[-8:]:
            color = Fore.GREEN if t['pnl_usd'] >= 0 else Fore.RED
            table_data.append([
                t['type'],
                str(t['entry_time'])[:16],
                str(t['exit_time'])[:16],
                f"${t['entry_price']:.2f}",
                f"${t['exit_price']:.2f}",
                f"{color}{t['pnl_pct']:+.2f}%{Style.RESET_ALL}",
                f"{color}${t['pnl_usd']:+.2f}{Style.RESET_ALL}"
            ])
        print(tabulate(table_data, headers=["Tipo", "Entrada", "Saída", "Preço Ent.", "Preço Saí.", "% PnL", "$ PnL"], tablefmt="simple"))

if __name__ == "__main__":
    symbol = sys.argv[1] if len(sys.argv) > 1 else Config.SYMBOL
    timeframe = sys.argv[2] if len(sys.argv) > 2 else Config.TIMEFRAME
    run_backtest(symbol=symbol, timeframe=timeframe)
