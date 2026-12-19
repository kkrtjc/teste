import time
import sys
import io

# Garante suporte UTF-8 no terminal Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

from datetime import datetime
from colorama import init, Fore, Style

from config import Config
from exchange import ExchangeService
from indicators import attach_all_indicators
from strategy import TechnicalStrategy
from risk_manager import RiskManager

init(autoreset=True)

def print_banner():
    mode_text = Fore.GREEN + "[MODO SIMULADO / PAPER TRADING]" if Config.PAPER_TRADING else Fore.RED + "[MODO REAL COM DINHEIRO REAL]"
    print(Fore.CYAN + "=" * 65)
    print(Fore.CYAN + "           🤖 CRYPTO TRADING BOT v1.0 - PYTHON")
    print(Fore.CYAN + "=" * 65)
    print(f" Status:        {mode_text}")
    print(f" Par:           {Fore.YELLOW}{Config.SYMBOL}{Style.RESET_ALL}")
    print(f" Timeframe:     {Fore.YELLOW}{Config.TIMEFRAME}{Style.RESET_ALL}")
    print(f" Tamanho Ordem: ${Config.POSITION_SIZE_USD:.2f}")
    print(f" Stop-Loss:     {Config.STOP_LOSS_PCT * 100:.1f}%")
    print(f" Take-Profit:   {Config.TAKE_PROFIT_PCT * 100:.1f}%")
    print(f" Intervalo:     {Config.POLL_INTERVAL_SECONDS}s")
    print(Fore.CYAN + "=" * 65 + "\n")

def run_bot():
    print_banner()

    exchange = ExchangeService(Config)
    strategy = TechnicalStrategy(Config)
    risk_manager = RiskManager(Config)

    print(Fore.GREEN + "✓ Conexão com Exchange estabelecida com sucesso.")
    if Config.PAPER_TRADING:
        bal = exchange.get_balance()
        print(f"Saldo Simulado Inicial: ${bal['USD']:.2f} USD\n")

    print("Iniciando monitoramento do mercado... (Pressione Ctrl+C para encerrar)\n")

    iteration = 0
    try:
        while True:
            iteration += 1
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            try:
                # 1. Busca dados de mercado
                df = exchange.fetch_ohlcv(limit=100)
                df = attach_all_indicators(df, Config)
                ticker = exchange.fetch_ticker()
                current_price = ticker['last'] or df.iloc[-1]['close']

                # 2. Verifica se já estamos comprados e se acionou Stop Loss / Take Profit
                if risk_manager.has_position():
                    exit_trigger = risk_manager.check_exit_triggers(current_price)
                    if exit_trigger:
                        pos = risk_manager.close_position()
                        sell_order = exchange.execute_sell(Config.SYMBOL, pos['amount'], current_price)
                        color = Fore.GREEN if exit_trigger['pnl_usd'] >= 0 else Fore.RED
                        print(f"\n{color}[{now_str}] ⚡ {exit_trigger['reason']} | Preço: ${current_price:.2f} | PnL: {exit_trigger['pnl_usd']:+.2f} USD ({exit_trigger['pnl_pct']:+.2f}%)")
                        if Config.PAPER_TRADING:
                            print(f"Novo Saldo Simulado: ${exchange.paper_balance['USD']:.2f} USD\n")
                        time.sleep(Config.POLL_INTERVAL_SECONDS)
                        continue

                # 3. Avalia sinais da estratégia
                signal, meta = strategy.evaluate(df)

                # Status de cada iteração
                pos_info = "POSICIONADO" if risk_manager.has_position() else "AGUARDANDO"
                pos_color = Fore.MAGENTA if risk_manager.has_position() else Fore.WHITE
                print(f"[{now_str}] #{iteration:03d} | Preço: ${current_price:.2f} | RSI: {meta.get('rsi', 0):.1f} | EMA(9/21): {meta.get('ema_fast', 0):.1f}/{meta.get('ema_slow', 0):.1f} | Tendência: {meta.get('trend', '-')} | Status: {pos_color}{pos_info}{Style.RESET_ALL} | Sinal: {signal}")

                # 4. Executa ordens baseadas no sinal
                if signal == "BUY" and not risk_manager.has_position():
                    print(Fore.GREEN + f"\n[{now_str}] 🚀 SINAL DE COMPRA CONFIRMADO! Motivo: {meta.get('reason')}")
                    order = exchange.execute_buy(Config.SYMBOL, Config.POSITION_SIZE_USD, current_price)
                    risk_manager.open_position(Config.SYMBOL, current_price, order['amount'], now_str)
                    print(Fore.GREEN + f"✓ Compra executada: {order['amount']:.6f} {Config.SYMBOL.split('/')[0]} a ${current_price:.2f}")
                    if Config.PAPER_TRADING:
                        print(f"Saldo restante em USD: ${exchange.paper_balance['USD']:.2f}\n")

                elif signal == "SELL" and risk_manager.has_position():
                    pos = risk_manager.close_position()
                    order = exchange.execute_sell(Config.SYMBOL, pos['amount'], current_price)
                    pnl_usd = (current_price - pos['entry_price']) * pos['amount']
                    pnl_pct = ((current_price - pos['entry_price']) / pos['entry_price']) * 100.0
                    color = Fore.GREEN if pnl_usd >= 0 else Fore.RED
                    print(f"\n{color}[{now_str}] 🔻 SINAL DE VENDA TÉCNICO! Motivo: {meta.get('reason')}")
                    print(f"{color}✓ Venda executada: Lucro/Prejuízo: ${pnl_usd:+.2f} ({pnl_pct:+.2f}%)")
                    if Config.PAPER_TRADING:
                        print(f"Saldo total em USD: ${exchange.paper_balance['USD']:.2f}\n")

            except Exception as e:
                print(Fore.YELLOW + f"[{now_str}] ⚠️ Erro na iteração: {str(e)}")

            time.sleep(Config.POLL_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        print(Fore.CYAN + "\n\nRobô interrompido pelo usuário. Encerrando com segurança...")
        if Config.PAPER_TRADING:
            print(f"Saldo Simulado Final: ${exchange.paper_balance['USD']:.2f} USD")
        sys.exit(0)

if __name__ == "__main__":
    run_bot()
