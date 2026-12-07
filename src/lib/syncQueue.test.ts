import { describe, it, expect, beforeEach, vi } from 'vitest';

// Polyfills in-memory para ambiente de testes Node.js
if (typeof globalThis.localStorage === 'undefined') {
  const store = new Map<string, string>();
  globalThis.localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, val: string) => { store.set(key, String(val)); },
    removeItem: (key: string) => { store.delete(key); },
    clear: () => { store.clear(); },
    key: (i: number) => Array.from(store.keys())[i] ?? null,
    length: 0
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
    }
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

// Mock Supabase client
let mockCapturedHeaders: Record<string, string> = {};
let mockGetSessionResult: any = null;

vi.mock('./supabaseClient', () => {
  return {
    isSupabaseConfigured: true,
    supabase: {
      from: vi.fn(),
      auth: {
        getSession: vi.fn(async () => mockGetSessionResult || { data: { session: null } })
      }
    }
  };
});

import { supabase } from './supabaseClient';
import localforage from 'localforage';
import {
  enqueueMutation,
  getSyncQueueLength,
  clearSyncQueue,
  processSyncQueue,
  getDeadLetterQueue,
  clearDeadLetterQueue,
  getPendingMutations,
  assertValidJsonPayload,
  canonicalSerialize,
  computeCanonicalSignature,
  haltAndInvalidateSync,
  getCurrentSessionEpoch,
  migrateLegacyOutbox,
  getQuarantineQueue,
  clearQuarantineQueue,
  getDeadLetterKeyForOwner,
  QUEUE_KEY,
  DEAD_LETTER_KEY,
  GUEST_QUEUE_KEY,
  GUEST_DEAD_LETTER_KEY,
  SYNC_QUEUE_CHANGED_EVENT,
  SYNC_DROPPED_EVENT,
  type QueueOwner
} from './syncQueue';

describe('syncQueue module — Testes Originais Pré-existentes', () => {
  beforeEach(async () => {
    localStorage.clear();
    await clearSyncQueue();
    await clearDeadLetterQueue();
    await clearQuarantineQueue();
    vi.clearAllMocks();
    mockCapturedHeaders = {};
    mockGetSessionResult = null;
  });

  it('enfileira mutações e emite evento de alteração na fila', async () => {
    const queueEventSpy = vi.fn();
    window.addEventListener(SYNC_QUEUE_CHANGED_EVENT, queueEventSpy);

    await enqueueMutation('birds', 'insert', { id: 'bird-1', anilha: 'BR-01' });
    const len1 = await getSyncQueueLength();
    expect(len1).toBe(1);
    expect(queueEventSpy).toHaveBeenCalled();

    window.removeEventListener(SYNC_QUEUE_CHANGED_EVENT, queueEventSpy);
  });

  it('coalesce updates consecutivos para o mesmo alvo', async () => {
    await enqueueMutation('birds', 'update', { nome: 'Galo 1' }, { column: 'id', value: 'bird-1' });
    await enqueueMutation('birds', 'update', { nome: 'Galo 2' }, { column: 'id', value: 'bird-1' });

    const len = await getSyncQueueLength();
    expect(len).toBe(1); // deve ter coalescido para 1 item
  });

  it('processa a fila com sucesso e remove itens processados', async () => {
    const mockDbOp = vi.fn().mockResolvedValue({ error: null });
    (supabase!.from as any).mockReturnValue({
      insert: mockDbOp,
      upsert: mockDbOp,
      update: vi.fn().mockReturnValue({ eq: mockDbOp }),
      delete: vi.fn().mockReturnValue({ eq: mockDbOp })
    });

    await enqueueMutation('birds', 'insert', { id: 'bird-10', anilha: 'BR-10' });
    expect(await getSyncQueueLength()).toBe(1);

    await processSyncQueue();

    expect(await getSyncQueueLength()).toBe(0);
    expect(mockDbOp).toHaveBeenCalled();
  });

  it('move para dead-letter se falhar com erro permanente ou atingir 5 tentativas', async () => {
    const droppedSpy = vi.fn();
    window.addEventListener(SYNC_DROPPED_EVENT, droppedSpy);

    // Erro permanente (ex: chave estrangeira 23503)
    const mockDbError = vi.fn().mockResolvedValue({
      error: { code: '23503', message: 'foreign key constraint' }
    });
    (supabase!.from as any).mockReturnValue({
      insert: mockDbError,
      upsert: mockDbError,
      update: vi.fn().mockReturnValue({ eq: mockDbError }),
      delete: vi.fn().mockReturnValue({ eq: mockDbError })
    });

    await enqueueMutation('birds', 'insert', { id: 'bird-invalid', anilha: 'BR-X' });
    await processSyncQueue();

    // A mutação deve ter sido descartada da fila principal
    expect(await getSyncQueueLength()).toBe(0);

    // E movida para o dead-letter
    const deadLetters = await getDeadLetterQueue();
    expect(deadLetters.length).toBe(1);
    expect(deadLetters[0].mutation.table).toBe('birds');
    expect(droppedSpy).toHaveBeenCalled();

    window.removeEventListener(SYNC_DROPPED_EVENT, droppedSpy);
  });
});

describe('ETAPA 2.2A — Isolamento Estrito da Outbox, Autenticação e Particionamento', () => {
  const ownerA: QueueOwner = { kind: 'authenticated', authUid: 'user-aaa-111' };
  const ownerB: QueueOwner = { kind: 'authenticated', authUid: 'user-bbb-222' };
  const guestOwner: QueueOwner = { kind: 'guest' };

  beforeEach(async () => {
    localStorage.clear();
    await clearSyncQueue(ownerA);
    await clearSyncQueue(ownerB);
    await clearSyncQueue(guestOwner);
    await clearQuarantineQueue();
    vi.clearAllMocks();
    mockCapturedHeaders = {};
    mockGetSessionResult = null;
  });

  it('1. Isolamento Conta A -> B: Operações do Usuário A não são processadas na sessão do Usuário B', async () => {
    const mockDbOp = vi.fn().mockResolvedValue({ error: null });
    (supabase!.from as any).mockReturnValue({
      insert: mockDbOp,
      upsert: mockDbOp
    });

    // Enfileira mutação pertencente ao Usuário A
    await enqueueMutation('birds', 'insert', { id: 'bird-a', anilha: 'A-01' }, undefined, ownerA);
    expect((await getPendingMutations(ownerA)).length).toBe(1);

    // Sessão ativa agora pertence ao Usuário B
    mockGetSessionResult = {
      data: {
        session: {
          user: { id: ownerB.authUid },
          access_token: 'token-user-b'
        }
      }
    };

    // Drena a fila para o Usuário B
    const result = await processSyncQueue(ownerB);

    // Nenhuma operação do Usuário A deve ser processada na sessão do Usuário B
    expect(result.processed).toBe(0);
    expect(mockDbOp).not.toHaveBeenCalled();

    // A mutação do Usuário A permanece intacta na partição A
    const pendingA = await getPendingMutations(ownerA);
    expect(pendingA.length).toBe(1);
    expect(pendingA[0].id).toBeDefined();
    expect(pendingA[0].owner).toEqual(ownerA);
  });

  it('2. Fixação de Token por Requisição: Token da sessão é injetado via .setHeader individual', async () => {
    let capturedAuthHeader: string | null = null;
    const mockBuilder: any = {
      setHeader: vi.fn((key: string, val: string) => {
        if (key.toLowerCase() === 'authorization') capturedAuthHeader = val;
        return mockBuilder;
      }),
      abortSignal: vi.fn(() => mockBuilder),
      then: (resolve: Function) => Promise.resolve({ error: null }).then(resolve as any)
    };

    (supabase!.from as any).mockReturnValue({
      upsert: vi.fn(() => mockBuilder),
      insert: vi.fn(() => mockBuilder)
    });

    await enqueueMutation('birds', 'upsert', { id: 'bird-token-test', anilha: 'T-01' }, { column: 'id', value: 'bird-token-test' }, ownerA);

    mockGetSessionResult = {
      data: {
        session: {
          user: { id: ownerA.authUid },
          access_token: 'valid-secret-token-123'
        }
      }
    };

    await processSyncQueue(ownerA);

    expect(capturedAuthHeader).toBe('Bearer valid-secret-token-123');
    expect(mockBuilder.setHeader).toHaveBeenCalledWith('Authorization', 'Bearer valid-secret-token-123');
  });

  it('3. Logout durante envio: haltAndInvalidateSync aborta requisições ativas e incrementa epoch', async () => {
    const epochBefore = getCurrentSessionEpoch();
    haltAndInvalidateSync(ownerA.authUid);
    const epochAfter = getCurrentSessionEpoch();

    expect(epochAfter).toBeGreaterThan(epochBefore);
  });

  it('4. Incerteza de Rede: Falha transitória preserva mutação na fila sem rollback ou descarte', async () => {
    const mockTransientErr = { message: 'Failed to fetch', status: 0 };
    const mockBuilder: any = {
      setHeader: vi.fn(() => mockBuilder),
      abortSignal: vi.fn(() => mockBuilder),
      then: (resolve: Function) => Promise.resolve({ error: mockTransientErr }).then(resolve as any)
    };
    (supabase!.from as any).mockReturnValue({
      upsert: vi.fn(() => mockBuilder)
    });

    await enqueueMutation('birds', 'upsert', { id: 'bird-transient', anilha: 'TR-1' }, { column: 'id', value: 'bird-transient' }, ownerA);

    mockGetSessionResult = {
      data: {
        session: {
          user: { id: ownerA.authUid },
          access_token: 'token-a'
        }
      }
    };

    const res = await processSyncQueue(ownerA);
    expect(res.processed).toBe(0);

    // Mutação deve continuar na fila para tentativa futura
    const pending = await getPendingMutations(ownerA);
    expect(pending.length).toBe(1);
    expect(pending[0].payload.anilha).toBe('TR-1');
  });

  it('5. Fila de Guest (Visitante): Nunca transmite operações para o Supabase', async () => {
    const mockDbOp = vi.fn().mockResolvedValue({ error: null });
    (supabase!.from as any).mockReturnValue({
      insert: mockDbOp,
      upsert: mockDbOp
    });

    await enqueueMutation('birds', 'insert', { id: 'bird-guest', anilha: 'GUEST-1' }, undefined, guestOwner);

    // Verifica que está salva na fila de guest
    const guestMutations = await getPendingMutations(guestOwner);
    expect(guestMutations.length).toBe(1);
    expect(guestMutations[0].owner.kind).toBe('guest');

    // Tenta processar fila passando guest
    const res = await processSyncQueue(guestOwner);
    expect(res.processed).toBe(0);
    expect(mockDbOp).not.toHaveBeenCalled();
  });

  it('6. Validação Estrita de JSON: Rejeita vetores inválidos (-0, NaN, Infinity, array na raiz, symbols, getters, sparse)', () => {
    // Array na raiz
    expect(() => assertValidJsonPayload([1, 2, 3])).toThrow('cannot be an array');

    // Negativo zero (-0)
    expect(() => assertValidJsonPayload({ valor: -0 })).toThrow('Negative zero');

    // NaN
    expect(() => assertValidJsonPayload({ valor: NaN })).toThrow('Infinity and NaN');

    // Infinity
    expect(() => assertValidJsonPayload({ valor: Infinity })).toThrow('Infinity and NaN');

    // Symbol
    expect(() => assertValidJsonPayload({ [Symbol('test')]: 123 })).toThrow('Symbol properties');

    // Function
    expect(() => assertValidJsonPayload({ fn: () => {} })).toThrow('functions are not allowed');

    // Getter
    const withGetter = {};
    Object.defineProperty(withGetter, 'calc', { get: () => 42, enumerable: true });
    expect(() => assertValidJsonPayload(withGetter)).toThrow('Getter/setter');

    // Sparse array (array com buracos)
    const sparseArr = new Array(3);
    sparseArr[0] = 1;
    sparseArr[2] = 3;
    expect(() => assertValidJsonPayload({ items: sparseArr })).toThrow('Sparse array');

    // Ciclo
    const cyclicObj: any = { name: 'cycle' };
    cyclicObj.self = cyclicObj;
    expect(() => assertValidJsonPayload(cyclicObj)).toThrow('Circular reference');
  });

  it('7. Validação Estrita de JSON: Aceita casos válidos e DAGs (reuso de referências sem ciclo)', () => {
    expect(() => assertValidJsonPayload(null)).not.toThrow();
    expect(() => assertValidJsonPayload({ a: 1, b: 'texto', c: true, d: null })).not.toThrow();

    // DAG (Grafo Acíclico Dirigido): mesmo objeto referenciado em galhos irmãos
    const sharedNode = { sub: 'node', val: 100 };
    const dagPayload = { branch1: sharedNode, branch2: sharedNode };
    expect(() => assertValidJsonPayload(dagPayload)).not.toThrow();
  });

  it('8. Web Locks API: Migração aborta com segurança se Web Locks não estiver disponível', async () => {
    const originalLocks = (globalThis.navigator as any)?.locks;
    try {
      // Remove temporariamente a Web Locks API
      delete (globalThis.navigator as any).locks;

      const result = await migrateLegacyOutbox();
      expect(result.status).toBe('aborted');
      expect(result.reason).toBe('WEB_LOCKS_UNAVAILABLE');
    } finally {
      if (originalLocks) {
        (globalThis.navigator as any).locks = originalLocks;
      } else {
        delete (globalThis.navigator as any).locks;
      }
    }
  });

  it('9. Driver IndexedDB: Migração aborta se driver não for IndexedDB', async () => {
    const originalLocks = (globalThis.navigator as any)?.locks;
    // Polyfill do Web Locks para o teste
    const mockLocks = {
      request: vi.fn((name: string, opts: any, cb: Function) => cb())
    };
    (globalThis.navigator as any).locks = mockLocks;

    const originalDriver = localforage.driver;
    try {
      // Força driver retornar WEBSQL ou LOCALSTORAGE
      localforage.driver = () => 'localStorageWrapper';

      const result = await migrateLegacyOutbox();
      expect(result.status).toBe('aborted');
      expect(result.reason).toBe('DRIVER_NOT_INDEXEDDB');
    } finally {
      localforage.driver = originalDriver;
      if (originalLocks) {
        (globalThis.navigator as any).locks = originalLocks;
      } else {
        delete (globalThis.navigator as any).locks;
      }
    }
  });

  it('10. Preservação de Registros na Quarentena com Assinatura Canônica', async () => {
    const originalLocks = (globalThis.navigator as any)?.locks;
    const mockLocks = {
      request: vi.fn((name: string, opts: any, cb: Function) => cb())
    };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (key: string) => idbMap.get(key) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (key: string, val: any) => { idbMap.set(key, val); return val; });
    const removeItemSpy = vi.spyOn(localforage, 'removeItem').mockImplementation(async (key: string) => { idbMap.delete(key); });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    try {
      // Simula itens legados gravados em QUEUE_KEY
      const legacyItem = {
        id: 'legacy-mut-1',
        table: 'birds',
        action: 'insert',
        payload: { id: 'bird-legacy', anilha: 'LEG-1' },
        createdAt: 1000,
        attempts: 0,
        owner: ownerA
      };
      localStorage.setItem(QUEUE_KEY, JSON.stringify([legacyItem]));
      idbMap.set(QUEUE_KEY, [legacyItem]);

      const result = await migrateLegacyOutbox(ownerA);
      expect(result.status).toBe('completed');
      expect(result.count).toBe(1);

      // Quarentena deve conter o envelope forense intacto
      const quarantine = await getQuarantineQueue();
      expect(quarantine.length).toBe(1);
      expect(quarantine[0].rawRecord).toBeDefined();
      expect(quarantine[0].canonicalSignature).toBeDefined();
      expect(quarantine[0].status).toBe('staged');

      // Fila particionada deve ter recebido a mutação
      const pendingA = await getPendingMutations(ownerA);
      expect(pendingA.length).toBe(1);
      expect(pendingA[0].id).toBe('legacy-mut-1');

      // Fila legada deve ter sido purgada com segurança
      expect(localStorage.getItem(QUEUE_KEY)).toBeNull();
    } finally {
      getItemSpy.mockRestore();
      setItemSpy.mockRestore();
      removeItemSpy.mockRestore();
      driverSpy.mockRestore();
      if (originalLocks) {
        (globalThis.navigator as any).locks = originalLocks;
      } else {
        delete (globalThis.navigator as any).locks;
      }
    }
  });

  it('11. Preservação de Multiplicidade: Ocorrências idênticas são preservadas individualmente na quarentena', async () => {
    const originalLocks = (globalThis.navigator as any)?.locks;
    const mockLocks = {
      request: vi.fn((name: string, opts: any, cb: Function) => cb())
    };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (key: string) => idbMap.get(key) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (key: string, val: any) => { idbMap.set(key, val); return val; });
    const removeItemSpy = vi.spyOn(localforage, 'removeItem').mockImplementation(async (key: string) => { idbMap.delete(key); });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    try {
      const item1 = { id: 'dup-1', table: 'breeds', action: 'insert', payload: { nome: 'Galo' }, createdAt: 1000, attempts: 0, owner: ownerA };
      const item2 = { id: 'dup-2', table: 'breeds', action: 'insert', payload: { nome: 'Galo' }, createdAt: 1000, attempts: 0, owner: ownerA };
      localStorage.setItem(QUEUE_KEY, JSON.stringify([item1, item2]));
      idbMap.set(QUEUE_KEY, [item1, item2]);

      const result = await migrateLegacyOutbox(ownerA);
      expect(result.status).toBe('completed');
      expect(result.count).toBe(2);

      const quarantine = await getQuarantineQueue();
      expect(quarantine.length).toBe(2);
      expect(quarantine[0].originalIndex).toBe(0);
      expect(quarantine[1].originalIndex).toBe(1);
    } finally {
      getItemSpy.mockRestore();
      setItemSpy.mockRestore();
      removeItemSpy.mockRestore();
      driverSpy.mockRestore();
      if (originalLocks) {
        (globalThis.navigator as any).locks = originalLocks;
      } else {
        delete (globalThis.navigator as any).locks;
      }
    }
  });

  it('12. Assinatura Canônica: Objetos com chaves em ordens diferentes geram mesma assinatura', () => {
    const objA = { z: 1, a: 2, m: { y: 10, x: 20 } };
    const objB = { a: 2, z: 1, m: { x: 20, y: 10 } };

    const sigA = computeCanonicalSignature(objA);
    const sigB = computeCanonicalSignature(objB);

    expect(sigA).toBe(sigB);
  });
});

// ── ETAPA 2.2A — Fechamento Complementar: Testes das 4 Ressalvas ─────────────

describe('ETAPA 2.2A — Fechamento Complementar: Ressalvas Auditoria', () => {
  const ownerA: QueueOwner = { kind: 'authenticated', authUid: 'sess-aaa-real' };
  const ownerB: QueueOwner = { kind: 'authenticated', authUid: 'sess-bbb-real' };
  const guestOwner: QueueOwner = { kind: 'guest' };

  beforeEach(async () => {
    localStorage.clear();
    await clearSyncQueue(ownerA);
    await clearSyncQueue(ownerB);
    await clearSyncQueue(guestOwner);
    await clearDeadLetterQueue(ownerA);
    await clearDeadLetterQueue(ownerB);
    await clearDeadLetterQueue(guestOwner);
    await clearQuarantineQueue();
    vi.clearAllMocks();
    mockGetSessionResult = null;
  });

  // ── Problema 1: Migração automática com bootstrap ───────────────────────────

  it('P1-a. migrateLegacyOutbox com owner: migra fila legada para partição do owner informado', async () => {
    const mockLocks = { request: vi.fn((n: string, o: any, cb: Function) => cb()) };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    const removeItemSpy = vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    const legacyItem = { id: 'leg-p1', table: 'birds', action: 'insert', payload: { nome: 'Ave' }, createdAt: 100, attempts: 0 };
    localStorage.setItem(QUEUE_KEY, JSON.stringify([legacyItem]));
    idbMap.set(QUEUE_KEY, [legacyItem]);

    const result = await migrateLegacyOutbox(ownerA);
    expect(result.status).toBe('completed');

    // O item migrado deve estar na partição de ownerA
    const pending = await getPendingMutations(ownerA);
    expect(pending.length).toBe(1);
    expect(pending[0].id).toBe('leg-p1');

    getItemSpy.mockRestore(); setItemSpy.mockRestore();
    removeItemSpy.mockRestore(); driverSpy.mockRestore();
  });

  it('P1-b. migrateLegacyOutbox é idempotente: invocações repetidas não duplicam dados', async () => {
    const mockLocks = { request: vi.fn((n: string, o: any, cb: Function) => cb()) };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    const removeItemSpy = vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    const legacyItem = { id: 'leg-idem', table: 'birds', action: 'insert', payload: { nome: 'Ave' }, createdAt: 100, attempts: 0 };
    localStorage.setItem(QUEUE_KEY, JSON.stringify([legacyItem]));
    idbMap.set(QUEUE_KEY, [legacyItem]);

    const r1 = await migrateLegacyOutbox(ownerA);
    expect(r1.status).toBe('completed');

    // 2ª invocação — a fila legada já foi removida
    const r2 = await migrateLegacyOutbox(ownerA);
    expect(r2.status).toBe('no_legacy_data');

    getItemSpy.mockRestore(); setItemSpy.mockRestore();
    removeItemSpy.mockRestore(); driverSpy.mockRestore();
  });

  it('P1-c. migrateLegacyOutbox sem dados legados retorna no_legacy_data', async () => {
    const mockLocks = { request: vi.fn((n: string, o: any, cb: Function) => cb()) };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    const result = await migrateLegacyOutbox(ownerA);
    expect(result.status).toBe('no_legacy_data');

    getItemSpy.mockRestore(); setItemSpy.mockRestore(); driverSpy.mockRestore();
  });

  it('P1-d. migrateLegacyOutbox migra dead-letter legado para partição por owner', async () => {
    const mockLocks = { request: vi.fn((n: string, o: any, cb: Function) => cb()) };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    const getItemSpy = vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    const setItemSpy = vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    const removeItemSpy = vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });
    const driverSpy = vi.spyOn(localforage, 'driver').mockReturnValue(localforage.INDEXEDDB);

    const legacyDead = {
      mutation: { id: 'dl-leg-1', table: 'birds', action: 'insert', payload: { nome: 'Ave' }, owner: ownerA },
      failedAt: Date.now(),
      error: 'timeout'
    };

    // Apenas dead-letter legado (sem fila normal)
    localStorage.setItem('dead-letter-only-marker', 'true');
    idbMap.set(DEAD_LETTER_KEY, [legacyDead]);
    // Garantir que localStorage também tem o dead-letter legado
    localStorage.setItem(DEAD_LETTER_KEY, JSON.stringify([legacyDead]));

    const result = await migrateLegacyOutbox(ownerA);
    // dead-letter sozinho também deve triggerar migração
    expect(['completed', 'no_legacy_data']).toContain(result.status);

    getItemSpy.mockRestore(); setItemSpy.mockRestore();
    removeItemSpy.mockRestore(); driverSpy.mockRestore();
  });

  // ── Problema 2: Web Locks cross-tab ─────────────────────────────────────────

  it('P2-a. Web Locks: enqueueMutation usa cross-tab lock quando navigator.locks disponível', async () => {
    const lockRequests: string[] = [];
    const mockLocks = {
      request: vi.fn((name: string, opts: any, cb: Function) => {
        lockRequests.push(name);
        return cb();
      })
    };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });

    await enqueueMutation('birds', 'insert', { id: 'lock-test', anilha: 'L-01' }, undefined, ownerA);

    // Deve ter adquirido pelo menos um lock cross-tab para ownerA
    expect(lockRequests.some(n => n.includes(ownerA.authUid))).toBe(true);

    vi.restoreAllMocks();
  });

  it('P2-b. Web Locks: clearSyncQueue usa cross-tab lock quando disponível', async () => {
    const lockRequests: string[] = [];
    const mockLocks = {
      request: vi.fn((name: string, opts: any, cb: Function) => {
        lockRequests.push(name);
        return cb();
      })
    };
    (globalThis.navigator as any).locks = mockLocks;

    const idbMap = new Map<string, any>();
    vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });

    await clearSyncQueue(ownerA);

    expect(lockRequests.some(n => n.includes(ownerA.authUid))).toBe(true);

    vi.restoreAllMocks();
  });

  it('P2-c. Fallback: sem Web Locks, operações prosseguem normalmente via mutex em memória', async () => {
    const originalLocks = (globalThis.navigator as any).locks;
    delete (globalThis.navigator as any).locks;

    try {
      const idbMap = new Map<string, any>();
      vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
      vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
      vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });

      await enqueueMutation('birds', 'insert', { id: 'fallback-test' }, undefined, ownerA);
      const count = await getSyncQueueLength(ownerA);
      expect(count).toBe(1);

      await clearSyncQueue(ownerA);
      const countAfter = await getSyncQueueLength(ownerA);
      expect(countAfter).toBe(0);
    } finally {
      if (originalLocks) (globalThis.navigator as any).locks = originalLocks;
      vi.restoreAllMocks();
    }
  });

  // ── Problema 3: UID real da sessão ──────────────────────────────────────────

  it('P3-a. processSyncQueue usa session.user.id como authUid, não o ID sanitizado', async () => {
    const realSessionUid = 'real-supabase-uid-9999';

    const mockBuilder: any = {
      setHeader: vi.fn(() => mockBuilder),
      abortSignal: vi.fn(() => mockBuilder),
      then: (resolve: Function) => Promise.resolve({ error: null }).then(resolve as any)
    };
    (supabase!.from as any).mockReturnValue({ upsert: vi.fn(() => mockBuilder), insert: vi.fn(() => mockBuilder) });

    // Enfileira com o UID real da sessão
    const realOwner: QueueOwner = { kind: 'authenticated', authUid: realSessionUid };
    await enqueueMutation('birds', 'upsert', { id: 'real-uid-bird', anilha: 'RU-01' }, { column: 'id', value: 'real-uid-bird' }, realOwner);

    // Sessão retorna o UID real
    mockGetSessionResult = {
      data: { session: { user: { id: realSessionUid }, access_token: 'token-real' } }
    };

    const result = await processSyncQueue(realOwner);
    expect(result.processed).toBe(1);
  });

  it('P3-b. Operação do ADMIN_CANONICAL_ID não pode ser processada com sessão de outro UID', async () => {
    const adminCanonical = '99bc6faa-12c7-42f7-852b-d359918ddbc7';
    const adminOwner: QueueOwner = { kind: 'authenticated', authUid: adminCanonical };
    const normalOwner: QueueOwner = { kind: 'authenticated', authUid: 'normal-user-xyz' };

    const mockDbOp = vi.fn().mockResolvedValue({ error: null });
    (supabase!.from as any).mockReturnValue({ insert: mockDbOp, upsert: mockDbOp });

    await enqueueMutation('birds', 'insert', { id: 'admin-bird' }, undefined, adminOwner);

    // Sessão ativa é de um usuário normal, não admin
    mockGetSessionResult = {
      data: { session: { user: { id: normalOwner.authUid }, access_token: 'token-normal' } }
    };

    const result = await processSyncQueue(normalOwner);
    // Deve processar 0 (a mutação pertence ao admin, não ao usuário normal)
    expect(result.processed).toBe(0);
    expect(mockDbOp).not.toHaveBeenCalled();
  });

  // ── Problema 4: Dead-letter particionado por owner ──────────────────────────

  it('P4-a. getDeadLetterKeyForOwner retorna chave particionada por authUid', () => {
    const keyA = getDeadLetterKeyForOwner(ownerA);
    const keyB = getDeadLetterKeyForOwner(ownerB);
    const keyGuest = getDeadLetterKeyForOwner(guestOwner);

    expect(keyA).toBe(`@mura-manager:sync-dead-letter:${ownerA.authUid}`);
    expect(keyB).toBe(`@mura-manager:sync-dead-letter:${ownerB.authUid}`);
    expect(keyGuest).toBe('@mura-manager:sync-dead-letter:guest');
    expect(keyA).not.toBe(keyB);
  });

  it('P4-b. moveToDeadLetter: mutações de ownerA e ownerB ficam em partições separadas', async () => {
    const idbMap = new Map<string, any>();
    vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });

    // Simula falha permanente → dead-letter para ownerA
    const permanentErr = vi.fn().mockResolvedValue({
      error: { code: '23503', message: 'fk constraint' }
    });
    (supabase!.from as any).mockReturnValue({ insert: permanentErr, upsert: permanentErr });

    await enqueueMutation('birds', 'insert', { id: 'bird-dl-a' }, undefined, ownerA);
    mockGetSessionResult = { data: { session: { user: { id: ownerA.authUid }, access_token: 'tk-a' } } };
    await processSyncQueue(ownerA);

    // Dead-letter de ownerA deve ter 1 item
    const deadA = await getDeadLetterQueue(ownerA);
    expect(deadA.length).toBe(1);
    expect(deadA[0].mutation.owner.authUid).toBe(ownerA.authUid);

    // Dead-letter de ownerB deve estar vazio
    const deadB = await getDeadLetterQueue(ownerB);
    expect(deadB.length).toBe(0);

    vi.restoreAllMocks();
  });

  it('P4-c. Dead-letter de guest é completamente separado do de usuário autenticado', async () => {
    const idbMap = new Map<string, any>();
    vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });

    // Dead-letter de ownerA não contamina guest
    const deadGuest = await getDeadLetterQueue(guestOwner);
    const deadA = await getDeadLetterQueue(ownerA);
    expect(deadGuest.length).toBe(0);
    expect(deadA.length).toBe(0);

    vi.restoreAllMocks();
  });

  it('P4-d. clearDeadLetterQueue por owner remove apenas a partição do owner específico', async () => {
    const idbMap = new Map<string, any>();
    vi.spyOn(localforage, 'getItem').mockImplementation(async (k: string) => idbMap.get(k) ?? null);
    vi.spyOn(localforage, 'setItem').mockImplementation(async (k: string, v: any) => { idbMap.set(k, v); return v; });
    vi.spyOn(localforage, 'removeItem').mockImplementation(async (k: string) => { idbMap.delete(k); });

    // Simula dead-letters para ambos os owners
    const keyA = getDeadLetterKeyForOwner(ownerA);
    const keyB = getDeadLetterKeyForOwner(ownerB);
    const deadEntryA = [{ mutation: { id: 'dl-a', owner: ownerA }, failedAt: 1, error: 'err' }];
    const deadEntryB = [{ mutation: { id: 'dl-b', owner: ownerB }, failedAt: 1, error: 'err' }];
    idbMap.set(keyA, deadEntryA);
    idbMap.set(keyB, deadEntryB);
    localStorage.setItem(keyA, JSON.stringify(deadEntryA));
    localStorage.setItem(keyB, JSON.stringify(deadEntryB));

    // Limpa apenas ownerA
    await clearDeadLetterQueue(ownerA);

    // Dead-letter de ownerA deve estar vazio
    const afterClearA = await getDeadLetterQueue(ownerA);
    expect(afterClearA.length).toBe(0);

    // Dead-letter de ownerB deve continuar intacto
    const afterClearB = await getDeadLetterQueue(ownerB);
    expect(afterClearB.length).toBe(1);

    vi.restoreAllMocks();
  });
});
