"""
Scanner Operacional Completo Multi-Timeframe - Binance Futuros (BTC/USDT)
Avalia a SmartStrategy integrada em dados reais:
- 1D e 4H (Tendência Principal)
- 1H e 15m (Confirmação Estrutural)
- 5m (Gatilho Operacional e Risco)
"""
from exchange import ExchangeService
from strategy import SmartStrategy
from bidirectional_execution import MarketFilterValidator
from tabulate import tabulate

def run_real_mtf_scan():
    print("Conectando à Binance Futuros para coletar dados reais dos 5 timeframes...")
    exch = ExchangeService({"symbol": "BTC/USDT", "mode": "paper", "market_type": "future"})
    
    timeframes = ["1d", "4h", "1h", "15m", "5m"]
    mtf_dfs = {}
    
    for tf in timeframes:
        df = exch.fetch_ohlcv("BTC/USDT", timeframe=tf, limit=100)
        mtf_dfs[tf] = df
        print(f"[{tf.upper()}] {len(df)} candles carregados | Último fechamento: ${df.iloc[-1]['close']:,.2f}")
        
    settings = {
        "symbol": "BTC/USDT",
        "timeframe": "5m",
        "retest_add_enabled": True,
        "max_retest_bars": 15,
        "max_wait_bars_retest": 20,
        "retest_tol_atr": 0.5,
        "atr_multiplier": 1.5,
        "risk_management": {
            "max_risk_usd": 30.0,
            "min_rr_ratio": 1.5,
            "retest_add_ratio": 0.5
        }
    }
    
    validator = MarketFilterValidator({
        "symbol": "BTC/USDT",
        "limits": {"amount": {"min": 0.001, "max": 100.0}, "cost": {"min": 5.0}},
        "precision": {"amount": 3, "price": 2}
    })
    
    strategy = SmartStrategy(settings, validator)
    
    macro_tr, macro_desc = strategy.evaluate_macro_trend(mtf_dfs["1d"], mtf_dfs["4h"])
    conf_tr, conf_desc = strategy.evaluate_confirmation(mtf_dfs["1h"], mtf_dfs["15m"])
    
    print("\n" + "="*80)
    print("STATUS DO ALINHAMENTO MULTI-TIMEFRAME (BTC/USDT AO VIVO)")
    print("="*80)
    print(f"Tendência Principal (1D + 4H):    [{macro_tr}] -> {macro_desc}")
    print(f"Confirmação Estrutural (1H + 15m): [{conf_tr}] -> {conf_desc}")
    
    # Avaliação do candle atual de 5m
    signal, meta = strategy.evaluate(mtf_dfs)
    
    print("\n" + "="*80)
    print("AVALIAÇÃO DO GATILHO OPERACIONAL (5m) & GESTÃO DE RISCO")
    print("="*80)
    print(f"Decisão da Estratégia: [{signal}]")
    print(f"Justificativa / Motivo: {meta.get('reason')}")
    
    if signal in ("BUY", "SELL"):
        table = [
            ["Direção", meta["direction"]],
            ["Modalidade", meta["modalidade"]],
            ["Preço de Entrada", f"${meta['entry_price']:,.2f}"],
            ["Stop Loss Estrutural", f"${meta['stop_loss']:,.2f}"],
            ["Take Profit Estrutural", f"${meta['take_profit']:,.2f}"],
            ["Relação R:R Líquida", f"1:{meta['rr_ratio']:.2f}"],
            ["Quantidade Dimensionada", f"{meta['amount']} BTC"],
            ["Lucro Projetado Líquido", f"${meta['net_profit_usd']:,.2f}"],
            ["Risco Projetado Líquido", f"${meta['net_risk_usd']:,.2f}"],
        ]
        print("\nDETALHES DA OPERAÇÃO APROVADA:")
        print(tabulate(table, headers=["Parâmetro", "Valor"], tablefmt="grid"))

if __name__ == "__main__":
    run_real_mtf_scan()
