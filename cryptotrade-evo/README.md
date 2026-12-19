# 🤖 Crypto Trading Bot Pro (Binance • Fibonacci 3 Pontos • 5 Médias Móveis • Trailing Stop)

Robô de negociação automatizado para criptomoedas com suporte à **Binance**, interface gráfica web moderna, inteligência para **Fibonacci (3 pontos principais)**, **até 5 médias móveis**, **Bandas de Bollinger**, **Trailing Stop dinâmico** e **detecção de rompimento de níveis**.

---

## ✨ Principais Funcionalidades

1. **Interface Web Intuitiva e Limpa (`http://127.0.0.1:8000`):**
   - Painel escuro moderno em Tailwind CSS com atualização em tempo real sem recarregar a página.
   - Botões para **Ligar/Pausar Robô**, **Atualizar Cotação** e **Fechar Posição a Mercado**.
   - Console de logs ao vivo e histórico de operações com lucros e prejuízos calculados.

2. **Até 5 Médias Móveis Configuráveis:**
   - Ativação/desativação individual de cada uma das 5 médias.
   - Suporte a **EMA (Exponencial)** e **SMA (Simples)**.
   - Identificação automática da tendência do mercado no tempo gráfico principal (`FORTE ALTA`, `ALTA`, `LATERAL`, `BAIXA`, `FORTE BAIXA`).

3. **Inteligência de Fibonacci com 3 Pontos Principais:**
   - Detecta topo (High) e fundo (Low) recentes no período configurado.
   - Calcula os 3 níveis solicitados (ex: `0.382`, `0.500`, `0.618` ou valores customizados).
   - Informa a zona exata onde o preço está transitando.
   - Detecta **rompimentos de alta e perda de suportes**.

4. **Bandas de Bollinger & Detecção de Rompimentos:**
   - Período e desvio padrão configuráveis.
   - Gatilhos inteligentes de rompimento (Breakout de Fibonacci, Breakout de Bollinger) com filtro opcional de tendência.

5. **Gestão de Risco Completa com Trailing Stop:**
   - **Stop-Loss:** Configurado como porcentagem do preço de entrada (ex: `1.5%`).
   - **Take-Profit (Gain):** Configurado como porcentagem do preço de entrada (ex: `3.0%`).
   - **Trailing Stop Dinâmico:** Armado após atingir uma porcentagem mínima de lucro (ex: `1.5%`), acompanhando a máxima e encerrando a operação se o preço recuar a porcentagem tolerada de callback (ex: `0.7%`), protegendo o lucro acumulado!

6. **Binance & Qualquer Par Cripto:**
   - Opera qualquer par disponível na Binance (`BTC/USDT`, `ETH/USDT`, `SOL/USDT`, `BNB/USDT`, etc.).
   - Modo **Simulação (Paper Trading)** seguro de fábrica com US$ 1.000,00 fictícios.
   - Modo **Conta Real** com campos protegidos para inserção de API Key e Secret da Binance.

---

## 🚀 Como Iniciar a Interface

### Opção 1: Via Linha de Comando (PowerShell / Terminal)
```powershell
cd "C:\Users\JOAO PAULO\.gemini\antigravity\scratch\crypto-trading-bot"
.\venv\Scripts\python web_app.py
```
Em seguida, abra o navegador em: **`http://127.0.0.1:8000`**

### Opção 2: Pelo arquivo executável
Basta dar duplo-clique no arquivo:
👉 `start_interface.bat`
*(Ele já abre seu navegador automaticamente no painel de controle do bot).*

---

## 📁 Estrutura de Arquivos

```text
crypto-trading-bot/
├── web_app.py           # Servidor FastAPI com endpoints REST e polling em tempo real
├── index.html           # Interface web limpa, moderna e responsiva
├── bot_engine.py        # Motor de execução em background e controle de estado
├── settings.json        # Arquivo de persistência de todas as configurações
├── indicators.py        # Funções técnicas: 5 Médias, Fibonacci 3 Pontos, Bollinger, Tendência
├── strategy.py          # Estratégia inteligente de detecção de rompimento e alinhamento
├── risk_manager.py      # Gestor de risco: Stop Loss, Take Profit e Trailing Stop dinâmico
├── exchange.py          # Conector Binance (CCXT) com suporte a Paper Trading e Modo Real
├── backtest.py          # Motor de simulação histórica
└── start_interface.bat  # Inicializador fácil com 1 clique
```
