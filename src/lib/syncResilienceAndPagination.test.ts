import { describe, it, expect, vi, beforeEach } from 'vitest';

if (typeof globalThis.localStorage === 'undefined') {
  const store = new Map<string, string>();
  globalThis.localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, val: string) => { store.set(key, String(val)); },
    removeItem: (key: string) => { store.delete(key); },
    clear: () => { store.clear(); },
    key: (i: number) => Array.from(store.keys())[i] ?? null,
    length: 0,
  } as any;
}
if (typeof globalThis.window === 'undefined') {
  const listeners = new Map<string, Set<Function>>();
  globalThis.window = {
    addEventListener: (ev: string, fn: Function) => {
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev)!.add(fn);
    },
    removeEventListener: (ev: string, fn: Function) => {
      listeners.get(ev)?.delete(fn);
    },
    dispatchEvent: (ev: any) => {
      const set = listeners.get(ev.type);
      if (set) set.forEach(fn => fn(ev));
      return true;
    },
  } as any;
}
if (typeof globalThis.CustomEvent === 'undefined') {
  globalThis.CustomEvent = class CustomEvent {
    type: string;
    detail: any;
    constructor(type: string, opts?: any) {
      this.type = type;
      this.detail = opts?.detail;
    }
  } as any;
}

vi.mock('./supabaseClient', () => ({
  isSupabaseConfigured: true,
  supabase: {
    from: vi.fn(),
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: null } }),
    },
  },
}));

import { fetchAllPaginated, shouldSkipBackgroundSync } from './syncPagination';
import {
  classifySyncError,
  computeBackoffWithJitterMs,
  enqueueMutation,
  processSyncQueue,
  getPendingMutations,
  getDeadLetterQueue,
  clearSyncQueue,
  type QueueOwner,
} from './syncQueue';
import { supabase } from './supabaseClient';

describe('PASSO 4 — Paginação, Throttle, Backoff com Jitter e Classificação de Erros', () => {
  describe('fetchAllPaginated', () => {
    it('busca múltiplas páginas até receber menos itens que pageSize', async () => {
      const totalItems = Array.from({ length: 12 }, (_, i) => ({ id: `row-${i}` }));
      const calls: Array<{ from: number; to: number }> = [];

      const res = await fetchAllPaginated(
        async (from, to) => {
          calls.push({ from, to });
          return { data: totalItems.slice(from, to + 1), error: null };
        },
        { pageSize: 5 }
      );

      expect(res.error).toBeNull();
      expect(res.pagesFetched).toBe(3);
      expect(res.data).toHaveLength(12);
      expect(calls).toEqual([
        { from: 0, to: 4 },
        { from: 5, to: 9 },
        { from: 10, to: 14 },
      ]);
    });

    it('interrompe em erro de página preservando linhas já obtidas', async () => {
      const res = await fetchAllPaginated(
        async (from, to) => {
          if (from === 0) {
            return { data: [{ id: '1' }, { id: '2' }], error: null };
          }
          return { data: null, error: { message: 'timeout', status: 504 } };
        },
        { pageSize: 2 }
      );

      expect(res.error).toEqual({ message: 'timeout', status: 504 });
      expect(res.data).toHaveLength(2);
      expect(res.pagesFetched).toBe(2);
    });
  });

  describe('shouldSkipBackgroundSync', () => {
    it('pula sincronização quando aba está oculta ou dentro do intervalo mínimo, exceto se force=true', () => {
      expect(shouldSkipBackgroundSync(1000, 2000, { isHidden: true, force: false })).toBe(true);
      expect(shouldSkipBackgroundSync(1000, 2000, { isHidden: true, force: true })).toBe(false);
      expect(shouldSkipBackgroundSync(10000, 12000, { minIntervalMs: 4000, force: false })).toBe(true);
      expect(shouldSkipBackgroundSync(10000, 15000, { minIntervalMs: 4000, force: false })).toBe(false);
    });
  });

  describe('classifySyncError', () => {
    it('classifica corretamente erros transitórios, de autenticação e permanentes', () => {
      expect(classifySyncError({ message: 'Failed to fetch', status: 0 })).toBe('transient');
      expect(classifySyncError({ status: 429, message: 'Too Many Requests' })).toBe('transient');
      expect(classifySyncError({ status: 503, message: 'Service Unavailable' })).toBe('transient');

      expect(classifySyncError({ status: 401, message: 'JWT expired' })).toBe('auth');
      expect(classifySyncError({ status: 403, message: 'Forbidden' })).toBe('auth');
      expect(classifySyncError({ code: '42501', message: 'row-level security' })).toBe('auth');

      expect(classifySyncError({ status: 400, message: 'Bad Request' })).toBe('permanent');
      expect(classifySyncError({ status: 422, message: 'Unprocessable' })).toBe('permanent');
      expect(classifySyncError({ code: '23505', message: 'duplicate key' })).toBe('permanent');
      expect(classifySyncError({ code: 'PGRST204', message: 'column not found' })).toBe('permanent');
    });
  });

  describe('computeBackoffWithJitterMs', () => {
    it('cresce exponencialmente respeitando o teto e aplicando jitter', () => {
      const min1 = computeBackoffWithJitterMs(1, 1000, 60_000, () => 0);
      const max1 = computeBackoffWithJitterMs(1, 1000, 60_000, () => 1);
      expect(min1).toBe(500);
      expect(max1).toBe(1000);

      const min3 = computeBackoffWithJitterMs(3, 1000, 60_000, () => 0);
      const max3 = computeBackoffWithJitterMs(3, 1000, 60_000, () => 1);
      expect(min3).toBe(2000);
      expect(max3).toBe(4000);

      const capped = computeBackoffWithJitterMs(10, 1000, 30_000, () => 1);
      expect(capped).toBe(30_000);
    });
  });

  describe('Resiliência da fila Outbox com Backoff e Auth 401', () => {
    const owner: QueueOwner = { kind: 'authenticated', authUid: 'resilience-user-1' };

    beforeEach(async () => {
      await clearSyncQueue(owner);
      vi.restoreAllMocks();
    });

    it('aplica nextRetryAt após erro 429/503 e evita disparo imediato na janela de backoff', async () => {
      let calls = 0;
      vi.spyOn(supabase!, 'from').mockImplementation((() => {
        calls++;
        return {
          upsert: () => ({
            setHeader: () => ({
              abortSignal: () => Promise.resolve({ error: { message: 'Rate limited', status: 429 }, status: 429 }),
            }),
          }),
        };
      }) as any);

      await enqueueMutation('birds', 'upsert', { id: 'bird-rl-1', anilha: 'RL-1' }, { column: 'id', value: 'bird-rl-1' }, owner);

      await processSyncQueue(owner);
      expect(calls).toBe(1);

      const pendingAfterFirst = await getPendingMutations(owner);
      expect(pendingAfterFirst).toHaveLength(1);
      expect(pendingAfterFirst[0].transientFailures).toBe(1);
      expect(pendingAfterFirst[0].nextRetryAt).toBeGreaterThan(Date.now() - 100);
      expect(pendingAfterFirst[0].attempts).toBe(0);

      // Chamada imediata dentro do backoff não deve disparar novo HTTP
      await processSyncQueue(owner);
      expect(calls).toBe(1);
    });

    it('erro 401 interrompe fila sem descartar mutação para dead-letter nem queimar attempts', async () => {
      vi.spyOn(supabase!, 'from').mockImplementation((() => ({
        upsert: () => ({
          setHeader: () => ({
            abortSignal: () => Promise.resolve({ error: { message: 'JWT expired', status: 401 }, status: 401 }),
          }),
        }),
      })) as any);

      await enqueueMutation('birds', 'upsert', { id: 'bird-401', anilha: 'A-401' }, { column: 'id', value: 'bird-401' }, owner);
      const res = await processSyncQueue(owner);

      expect(res.processed).toBe(0);
      expect(res.remaining).toBe(1);
      const pending = await getPendingMutations(owner);
      expect(pending).toHaveLength(1);
      expect(pending[0].attempts).toBe(0);

      const dl = await getDeadLetterQueue(owner);
      expect(dl).toHaveLength(0);
    });
  });
});
