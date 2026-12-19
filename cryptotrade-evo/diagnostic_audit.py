import sys
from robust_backtest import RobustBacktester

def run_diagnostic():
    pairs = ['BTC/USDT', 'ETH/USDT', 'BNB/USDT', 'SOL/USDT']
    for sym in pairs:
        bt = RobustBacktester(symbol=sym)
        bt.load_data()
        total_candles = len(bt.df_dict['5m'])
        
        signals_count = {'BUY': 0, 'SELL': 0, 'HOLD': 0}
        tech_triggers = 0
        risk_rejects = 0
        macro_conflicts = 0
        mod_a_triggers = 0
        mod_b_triggers = 0
        
        for i in range(1000, total_candles, 5):
            w_5m = bt.df_dict['5m'].iloc[max(0, i-300):i]
            w_15m = bt.df_dict['15m'].iloc[max(0, i//3-200):i//3]
            w_1h = bt.df_dict['1h'].iloc[max(0, i//12-200):i//12]
            w_4h = bt.df_dict['4h'].iloc[max(0, i//48-100):i//48]
            w_1d = bt.df_dict['1d'].iloc[max(0, i//288-50):i//288]
            mtf = {'5m': w_5m, '15m': w_15m, '1h': w_1h, '4h': w_4h, '1d': w_1d}
            bt.strategy.reset_state_machines()
            sig, meta = bt.strategy.evaluate(mtf)
            
            signals_count[sig] = signals_count.get(sig, 0) + 1
            r = meta.get('reason', '')
            if 'Conflito Macro' in r or 'Conflito Estrutural' in r:
                macro_conflicts += 1
            if 'Sinal técnico detectado' in r:
                tech_triggers += 1
                if 'reprovado pela Gestão de Risco' in r:
                    risk_rejects += 1
                if 'rompeu a LT' in r:
                    mod_a_triggers += 1
                elif 'Modalidade B' in r:
                    mod_b_triggers += 1
                    
        total_evals = sum(signals_count.values())
        print(f"=== DIAGNÓSTICO: {sym} ===")
        print(f"Total de Avaliações: {total_evals}")
        print(f"Conflitos Multi-Timeframe (1D/4H/1H/15m): {macro_conflicts} ({macro_conflicts/total_evals*100:.1f}%)")
        print(f"Gatilhos Técnicos Disparados (5m): {tech_triggers}")
        print(f" - Mod. A (Rompimento LTA/LTB): {mod_a_triggers}")
        print(f" - Mod. B (Reteste Confirmado): {mod_b_triggers}")
        print(f"Rejeições pela Gestão de Risco (R:R < 1.5 ou Sem Alvo): {risk_rejects}")
        print(f"Ordens Autorizadas pela Estratégia: BUY={signals_count['BUY']}, SELL={signals_count['SELL']}\n")

if __name__ == '__main__':
    run_diagnostic()
