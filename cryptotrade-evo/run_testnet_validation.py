"""
Script Modular de Validação Operacional na Binance Futures Testnet — ETAPA 12.
Possui execução controlada:
- run_pre_flight_check(): Validação e pré-voo de segurança (sem ordens)
- run_long_cycle(): Executa ciclo controlado LONG
- run_short_cycle(): Executa ciclo controlado SHORT
"""
import sys
import time
import json
import argparse
from decimal import Decimal

from credentials_vault import SecureCredentialsVault
from decimal_filter import DecimalMarketFilterValidator
from unified_idempotency import UnifiedIdempotencyManager
from integrated_engine import IntegratedExecutionEngine, LIVE_TRADING_LOCKED

def check_environment_and_security(engine: IntegratedExecutionEngine) -> bool:
    if not LIVE_TRADING_LOCKED:
        print("[ERRO FATAL] LIVE_TRADING_LOCKED está False! Abortando imediatamente.")
        return False

    if engine.environment != "testnet":
        print(f"[ERRO FATAL] Ambiente não é testnet (configurado: {engine.environment})! Abortando.")
        return False

    endpoint = engine.exchange.urls.get("api", {}).get("fapiPrivate", "")
    if "testnet.binancefuture.com" not in endpoint:
        print(f"[ERRO FATAL] Endpoint não pertence à Testnet ({endpoint})! Abortando.")
        return False

    return True

def run_pre_flight_check():
    print("=" * 80)
    print("CRYPTOTRADE EVO — PRÉ-VOO AUTENTICADO DE SEGURANÇA NA TESTNET")
    print("=" * 80)
    now_utc = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    print(f"Data e Horário da Consulta: {now_utc}")

    creds = SecureCredentialsVault.get_credentials("testnet")
    if not creds:
        print("\n[BLOQUEIO] Nenhuma credencial Testnet encontrada no cofre DPAPI.")
        print("Execute setup_testnet_credentials.py antes de executar o pré-voo.")
        return False

    engine = IntegratedExecutionEngine(environment="testnet", symbol="BTC/USDT", leverage=5)
    if not check_environment_and_security(engine):
        return False

    print("✔ Ambiente verificado: BINANCE FUTURES USDT-M TESTNET")
    print("✔ Endpoint auditado:", engine.exchange.urls["api"]["fapiPrivate"])
    print("✔ Trava mestre ativa: LIVE_TRADING_LOCKED = True")

    # 1. Conectividade e Permissões
    print("\n--- 1. CONECTIVIDADE E SALDO FICTÍCIO ---")
    bal = engine.exchange.fetch_balance()
    usdt_free = float(bal.get("USDT", {}).get("free", 0.0) or 0.0)
    usdt_total = float(bal.get("USDT", {}).get("total", 0.0) or 0.0)
    print(f"✔ Saldo Total em Carteira: ${usdt_total:,.2f} USDT")
    print(f"✔ Margem Livre Disponível: ${usdt_free:,.2f} USDT")

    # 2. Posições Abertas
    print("\n--- 2. POSIÇÕES ABERTAS ---")
    positions = engine.fetch_positions("BTC/USDT")
    active_pos = [p for p in positions if abs(p["amount"]) > 0]
    print(f"✔ Posições ativas em BTC/USDT: {len(active_pos)}")
    if active_pos:
        for p in active_pos:
            print(f"   -> Direção: {p['direction']} | Qtd: {p['amount']} | Preço Entrada: ${p['entry_price']:.2f}")
    else:
        print("   -> Nenhuma posição aberta na Testnet (estado limpo).")

    # 3. Ordens Convencionais e Algo Abertas
    print("\n--- 3. ORDENS ABERTAS ---")
    conv_orders = engine.fetch_open_conventional_orders("BTC/USDT")
    algo_orders = engine.fetch_open_algo_orders("BTC/USDT")
    print(f"✔ Ordens Convencionais abertas: {len(conv_orders)}")
    print(f"✔ Ordens Condicionais Algo abertas: {len(algo_orders)}")
    if not conv_orders and not algo_orders:
        print("   -> Nenhuma ordem pendente ou órfã na exchange (livro limpo).")

    # 4. Filtros Dinâmicos de BTC/USDT
    print("\n--- 4. FILTROS DINÂMICOS (BTC/USDT TESTNET) ---")
    ticker = engine.exchange.fetch_ticker("BTC/USDT")
    curr_price = float(ticker["last"])
    validator = engine.validator
    step_size = float(validator.step_size)
    tick_size = float(validator.tick_size)
    min_notional = float(validator.min_notional)
    min_qty = float(validator.min_qty)

    print(f"✔ Cotação Atual BTC/USDT: ${curr_price:,.2f}")
    print(f"✔ Step Size (LOT_SIZE): {step_size}")
    print(f"✔ Tick Size (PRICE_FILTER): {tick_size}")
    print(f"✔ Quantidade Mínima: {min_qty} BTC")
    print(f"✔ Nocional Mínimo (MIN_NOTIONAL): ${min_notional:.2f} USDT")

    # Quantidade mínima necessária calculada com Decimal para atender ao nocional
    req_qty = float(validator.quantize_amount(max(min_notional + 10.0, 60.0) / curr_price))
    est_notional = req_qty * curr_price
    print(f"✔ Quantidade segura calculada para teste: {req_qty} BTC (Nocional estimado: ${est_notional:.2f} USDT)")

    # 5. Confirmação de Segurança
    print("\n--- 5. SEGURANÇA E ZERO OPERAÇÕES DE ESCRITA ---")
    print("✔ Nenhuma ordem foi enviada à Binance.")
    print("✔ Nenhuma posição foi aberta ou modificada.")
    print("✔ Nenhuma ordem foi cancelada.")
    print("✔ LIVE_TRADING_LOCKED = True permanece inviolável.")
    print("\n✔ Pré-voo autenticado concluído com 100% de sucesso. Sistema pronto para autorização da FASE 3 (LONG).")
    return True

def run_long_cycle():
    print("=" * 80)
    print("CRYPTOTRADE EVO — CICLO CONTROLADO: LONG NA TESTNET")
    print("=" * 80)

    engine = IntegratedExecutionEngine(environment="testnet", symbol="BTC/USDT", leverage=5)
    if not check_environment_and_security(engine):
        return False

    ticker = engine.exchange.fetch_ticker("BTC/USDT")
    curr_price = float(ticker["last"])
    validator = engine.validator
    min_notional = float(validator.min_notional)
    target_notional = max(min_notional + 10.0, 60.0)
    q_amount = float(validator.quantize_amount(target_notional / curr_price))

    valid, reason, valid_amt, valid_px = validator.validate_order(q_amount, curr_price)
    if not valid:
        print(f"[ERRO DE FILTRO] {reason}")
        return False

    ts = int(time.time())
    stop_loss = round(curr_price * 0.98, 1)
    take_profit = round(curr_price * 1.03, 1)

    print(f"Enviando ordem LONG: {valid_amt} BTC @ ~${curr_price:.2f} (SL: ${stop_loss} | TP: ${take_profit})")
    res = engine.execute_entry("BTC/USDT", "LONG", valid_amt, curr_price, ts, stop_loss_price=stop_loss, take_profit_price=take_profit)
    print("Resposta Abertura LONG:", json.dumps(res, indent=2))

    if not res.get("success"):
        print("[ERRO] Falha na abertura LONG:", res.get("message"))
        return False

    time.sleep(2)
    pos = engine.fetch_positions("BTC/USDT")
    print("Posição Confirmada na Binance:", json.dumps(pos, indent=2))

    algos = engine.fetch_open_algo_orders("BTC/USDT")
    print(f"Ordens Algo Confirmadas ({len(algos)}):", json.dumps(algos, indent=2))

    print("\nExecutando Fechamento Controlado a Mercado...")
    close_res = engine.execute_close("BTC/USDT", "LONG")
    print("Resposta Fechamento:", json.dumps(close_res, indent=2))
    time.sleep(2)

    pos_after = engine.fetch_positions("BTC/USDT")
    algos_after = engine.fetch_open_algo_orders("BTC/USDT")
    print(f"Posição final: {len(pos_after)} | Proteções restantes: {len(algos_after)}")
    return True

def run_short_cycle():
    print("=" * 80)
    print("CRYPTOTRADE EVO — CICLO CONTROLADO: SHORT NA TESTNET")
    print("=" * 80)

    engine = IntegratedExecutionEngine(environment="testnet", symbol="BTC/USDT", leverage=5)
    if not check_environment_and_security(engine):
        return False

    ticker = engine.exchange.fetch_ticker("BTC/USDT")
    curr_price = float(ticker["last"])
    validator = engine.validator
    min_notional = float(validator.min_notional)
    target_notional = max(min_notional + 10.0, 60.0)
    q_amount = float(validator.quantize_amount(target_notional / curr_price))

    valid, reason, valid_amt, valid_px = validator.validate_order(q_amount, curr_price)
    if not valid:
        print(f"[ERRO DE FILTRO] {reason}")
        return False

    ts = int(time.time())
    stop_loss = round(curr_price * 1.02, 1)
    take_profit = round(curr_price * 0.97, 1)

    print(f"Enviando ordem SHORT: {valid_amt} BTC @ ~${curr_price:.2f} (SL: ${stop_loss} | TP: ${take_profit})")
    res = engine.execute_entry("BTC/USDT", "SHORT", valid_amt, curr_price, ts, stop_loss_price=stop_loss, take_profit_price=take_profit)
    print("Resposta Abertura SHORT:", json.dumps(res, indent=2))

    if not res.get("success"):
        print("[ERRO] Falha na abertura SHORT:", res.get("message"))
        return False

    time.sleep(2)
    pos = engine.fetch_positions("BTC/USDT")
    print("Posição SHORT Confirmada na Binance:", json.dumps(pos, indent=2))

    algos = engine.fetch_open_algo_orders("BTC/USDT")
    print(f"Ordens Algo Confirmadas ({len(algos)}):", json.dumps(algos, indent=2))

    print("\nExecutando Fechamento Controlado a Mercado...")
    close_res = engine.execute_close("BTC/USDT", "SHORT")
    print("Resposta Fechamento SHORT:", json.dumps(close_res, indent=2))
    time.sleep(2)

    pos_after = engine.fetch_positions("BTC/USDT")
    algos_after = engine.fetch_open_algo_orders("BTC/USDT")
    print(f"Posição final: {len(pos_after)} | Proteções restantes: {len(algos_after)}")
    return True

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validação Controlada Testnet CryptoTrade EVO")
    parser.add_argument("--mode", choices=["check", "long", "short"], default="check", help="Ação a executar: check (default), long ou short")
    args = parser.parse_args()

    if args.mode == "check":
        run_pre_flight_check()
    elif args.mode == "long":
        run_long_cycle()
    elif args.mode == "short":
        run_short_cycle()
