/**
 * SyncCoalescer - Mecanismo centralizado de deduplicação e single-flight para sincronizações.
 *
 * Garante:
 * 1. Single-Flight: Apenas 1 execução real ocorre por vez. Chamadas simultâneas compartilham a mesma Promise.
 * 2. Enfileiramento de Revalidação (Revalidation Dirty Flag): Se novos eventos ocorrerem durante a execução,
 *    uma única revalidação subsequente é executada ao final, garantindo que alterações recebidas
 *    durante a requisição não sejam perdidas.
 * 3. Proteção Concorrente: Chamadas com force=true aguardam ou reutilizam a execução ativa em vez de
 *    lançar consultas paralelas destrutivas.
 * 4. Stale-Response Protection: Geração de ID incremental por ciclo para evitar que respostas lentas
 *    sobrescrevam dados de execuções mais recentes.
 * 5. Tratamento de Erros: Falhas de rede liberam o mecanismo para permitir novas tentativas imediatas.
 */

export interface SyncCoalescerOptions {
  minIntervalMs?: number;
}

export class SyncCoalescer {
  private activePromise: Promise<void> | null = null;
  private hasPendingRevalidation = false;
  private lastSuccessTime = 0;
  private currentCycleId = 0;
  private readonly minIntervalMs: number;

  constructor(options: SyncCoalescerOptions = {}) {
    this.minIntervalMs = options.minIntervalMs ?? 1500;
  }

  /**
   * Solicita uma sincronização através da função de sincronização real fornecida.
   * @param syncFn Função executora assíncrona.
   * @param force Se verdadeiro, ignora o intervalo mínimo (mas NUNCA executa concorrentemente).
   */
  public async requestSync(syncFn: (cycleId: number) => Promise<void>, force = false): Promise<void> {
    const now = Date.now();

    // Se já existe uma sincronização ativa em voo:
    if (this.activePromise) {
      // Sinaliza necessidade de revalidação futura para não perder dados que chegaram no meio do caminho
      this.hasPendingRevalidation = true;
      return this.activePromise;
    }

    // Se não for forçado e o intervalo mínimo desde o último sucesso não foi atingido, ignora
    if (!force && now - this.lastSuccessTime < this.minIntervalMs) {
      return;
    }

    return this.executeRun(syncFn);
  }

  private async executeRun(syncFn: (cycleId: number) => Promise<void>): Promise<void> {
    const cycleId = ++this.currentCycleId;

    this.activePromise = (async () => {
      try {
        await syncFn(cycleId);
        this.lastSuccessTime = Date.now();
      } finally {
        this.activePromise = null;
      }

      // Se durante o voo desta sincronização houve uma nova solicitação:
      if (this.hasPendingRevalidation) {
        this.hasPendingRevalidation = false;
        // Executa UMA única rodada adicional para consolidar tudo
        return this.executeRun(syncFn);
      }
    })();

    return this.activePromise;
  }

  public isRunning(): boolean {
    return this.activePromise !== null;
  }

  public hasPending(): boolean {
    return this.hasPendingRevalidation;
  }

  public getCurrentCycleId(): number {
    return this.currentCycleId;
  }

  public reset(): void {
    this.activePromise = null;
    this.hasPendingRevalidation = false;
    this.lastSuccessTime = 0;
    this.currentCycleId = 0;
  }
}
