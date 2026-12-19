import { describe, it, expect, vi, beforeEach } from 'vitest';
import { SyncCoalescer } from './syncCoalescer';

describe('ETAPA 10.6 — Deduplicação Centralizada da Sincronização (SyncCoalescer)', () => {
  let coalescer: SyncCoalescer;

  beforeEach(() => {
    coalescer = new SyncCoalescer({ minIntervalMs: 1500 });
  });

  it('1. Várias chamadas simultâneas resultam em apenas UMA sincronização ativa compartilhada', async () => {
    let executionCount = 0;
    const mockSyncFn = vi.fn(async () => {
      executionCount++;
      await new Promise(res => setTimeout(res, 50));
    });

    // 5 chamadas simultâneas
    const promises = [
      coalescer.requestSync(mockSyncFn),
      coalescer.requestSync(mockSyncFn),
      coalescer.requestSync(mockSyncFn),
      coalescer.requestSync(mockSyncFn),
      coalescer.requestSync(mockSyncFn)
    ];

    await Promise.all(promises);

    // Como todas ocorreram no mesmo instante, foram compartilhadas.
    // Durante a primeira, as chamadas 2..5 registraram revalidação, gerando no máximo 2 execuções (inicial + revalidação consolidada)
    expect(mockSyncFn).toHaveBeenCalledTimes(2);
    expect(executionCount).toBe(2);
  });

  it('2. Dez eventos próximos (foco, visibilidade, etc.) são agrupados e não geram 10 downloads', async () => {
    let runCount = 0;
    const mockSyncFn = vi.fn(async () => {
      runCount++;
      await new Promise(res => setTimeout(res, 30));
    });

    // Dispara 10 eventos em rajada curta
    for (let i = 0; i < 10; i++) {
      coalescer.requestSync(mockSyncFn);
    }

    // Aguarda o término
    await new Promise(res => setTimeout(res, 120));

    // 10 eventos em sequência rápida devem ter resultado em exatamente 2 execuções (1 ativa + 1 revalidação consolidada)
    expect(runCount).toBe(2);
    expect(mockSyncFn).toHaveBeenCalledTimes(2);
  });

  it('3. Evento recebido durante a execução NÃO é perdido (Revalidação Automática)', async () => {
    const executedCycles: number[] = [];
    let resolveFirstRun: () => void;
    const firstRunPromise = new Promise<void>(res => { resolveFirstRun = res; });

    const mockSyncFn = vi.fn(async (cycleId: number) => {
      executedCycles.push(cycleId);
      if (cycleId === 1) {
        await firstRunPromise;
      }
    });

    // Inicia a primeira sincronização
    const firstCall = coalescer.requestSync(mockSyncFn);
    expect(coalescer.isRunning()).toBe(true);

    // Enquanto a 1ª está rodando, chega uma alteração do Realtime (segundo aparelho salvou uma ave)
    const realtimeCall = coalescer.requestSync(mockSyncFn, true);
    expect(coalescer.hasPending()).toBe(true);

    // Libera a primeira execução
    resolveFirstRun!();
    await firstCall;
    await realtimeCall;

    // Comprova que o segundo ciclo rodou para absorver a alteração recebida durante a 1ª
    expect(executedCycles).toEqual([1, 2]);
    expect(coalescer.isRunning()).toBe(false);
  });

  it('4. Erro de rede libera o mecanismo para permitir nova tentativa imediata', async () => {
    let callCount = 0;
    const failingSyncFn = vi.fn(async () => {
      callCount++;
      if (callCount === 1) {
        throw new Error('Falha temporária de rede / timeout Supabase');
      }
    });

    // 1ª tentativa falha
    await expect(coalescer.requestSync(failingSyncFn, true)).rejects.toThrow('Falha temporária de rede');
    expect(coalescer.isRunning()).toBe(false);

    // Nova tentativa após recuperação deve ser aceita e passar
    await expect(coalescer.requestSync(failingSyncFn, true)).resolves.toBeUndefined();
    expect(callCount).toBe(2);
  });

  it('5. Evento online recupera e sincroniza após desconexão', async () => {
    let synced = false;
    const onlineSyncFn = vi.fn(async () => {
      synced = true;
    });

    // Simula disparo do evento online
    await coalescer.requestSync(onlineSyncFn, true);
    expect(synced).toBe(true);
    expect(onlineSyncFn).toHaveBeenCalledTimes(1);
  });

  it('6. Nenhuma sincronização completa concorrente acontece, mesmo com force=true', async () => {
    let concurrentMax = 0;
    let currentConcurrent = 0;

    const slowSyncFn = vi.fn(async () => {
      currentConcurrent++;
      concurrentMax = Math.max(concurrentMax, currentConcurrent);
      await new Promise(res => setTimeout(res, 40));
      currentConcurrent--;
    });

    // 4 chamadas com force=true disparadas no mesmo momento
    await Promise.all([
      coalescer.requestSync(slowSyncFn, true),
      coalescer.requestSync(slowSyncFn, true),
      coalescer.requestSync(slowSyncFn, true),
      coalescer.requestSync(slowSyncFn, true)
    ]);

    // O pico de concorrência DEVE SER estritamente 1 (nunca 2 ou mais)
    expect(concurrentMax).toBe(1);
    expect(currentConcurrent).toBe(0);
  });
});
