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

// Configuração flexível de Mock do Supabase
let mockBirdRemoteData: any = null;
let mockBirdRemoteError: any = null;
let mockBirdUpsertCalls: any[] = [];
let mockBirdUpdateCalls: any[] = [];
let mockBirdRemoteThrows: Error | null = null;

vi.mock('./supabaseClient', () => {
  return {
    isSupabaseConfigured: true,
    supabase: {
      from: vi.fn((table: string) => {
        if (table === 'birds') {
          return {
            select: vi.fn(() => ({
              eq: vi.fn(() => ({
                maybeSingle: vi.fn(async () => {
                  if (mockBirdRemoteThrows) throw mockBirdRemoteThrows;
                  return { data: mockBirdRemoteData, error: mockBirdRemoteError, status: mockBirdRemoteError ? (mockBirdRemoteError.status || 500) : 200 };
                })
              }))
            })),
            upsert: vi.fn(async (payload: any) => {
              mockBirdUpsertCalls.push(payload);
              return { data: payload, error: null, status: 200 };
            }),
            update: vi.fn((payload: any) => ({
              eq: vi.fn(async () => {
                mockBirdUpdateCalls.push(payload);
                return { data: payload, error: null, status: 200 };
              })
            })),
            insert: vi.fn(async (payload: any) => {
              mockBirdUpsertCalls.push(payload);
              return { data: payload, error: null, status: 200 };
            }),
            delete: vi.fn(() => ({
              eq: vi.fn(async () => ({ error: null, status: 200 }))
            }))
          };
        }
        return {
          select: vi.fn(() => ({ eq: vi.fn(() => ({ maybeSingle: vi.fn(async () => ({ data: null, error: null })) })) })),
          upsert: vi.fn(async () => ({ error: null, status: 200 })),
          update: vi.fn(() => ({ eq: vi.fn(async () => ({ error: null, status: 200 })) })),
          insert: vi.fn(async () => ({ error: null, status: 200 })),
          delete: vi.fn(() => ({ eq: vi.fn(async () => ({ error: null, status: 200 })) }))
        };
      })
    }
  };
});

import { enqueueMutation, processSyncQueue, getPendingMutations, clearSyncQueue } from './syncQueue';

describe('Stage 11.4 — Safe Validation of Pre-Flight Outbox Queries', () => {
  beforeEach(async () => {
    globalThis.localStorage.clear();
    await clearSyncQueue();
    mockBirdRemoteData = null;
    mockBirdRemoteError = null;
    mockBirdRemoteThrows = null;
    mockBirdUpsertCalls = [];
    mockBirdUpdateCalls = [];
  });

  it('1. Pre-flight query returns valid CDN URL: preserves remote URL and overrides old Base64 in upsert', async () => {
    const birdId = 'b-valid-url';
    const cdnUrl = 'https://supabase.co/storage/v1/object/public/birds/u1/confirmed.webp';
    mockBirdRemoteData = { imagem: cdnUrl, imagens: [cdnUrl] };

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-101',
      imagem: 'data:image/webp;base64,OLD_BASE64',
      peso: '3.0'
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    expect(result.processed).toBe(1);
    expect(mockBirdUpsertCalls.length).toBe(1);
    // Verified that the outgoing payload was safely patched with the CDN URL
    expect(mockBirdUpsertCalls[0].imagem).toBe(cdnUrl);
    expect(mockBirdUpsertCalls[0].peso).toBe('3.0');
  });

  it('2. Pre-flight query returns non-existent record: safely proceeds with fresh Base64 insert', async () => {
    const birdId = 'b-new-record';
    mockBirdRemoteData = null; // No record exists yet on remote
    mockBirdRemoteError = null;

    const base64Photo = 'data:image/webp;base64,NEW_PHOTO';
    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-102',
      imagem: base64Photo
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    expect(result.processed).toBe(1);
    expect(mockBirdUpsertCalls.length).toBe(1);
    expect(mockBirdUpsertCalls[0].imagem).toBe(base64Photo);
  });

  it('3 & 5. Pre-flight query returns HTTP 500 / error: pauses sync safely, preserving item in outbox without data loss', async () => {
    const birdId = 'b-server-err';
    mockBirdRemoteData = null;
    mockBirdRemoteError = { message: 'Internal Server Error', status: 500 };

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-103',
      imagem: 'data:image/webp;base64,PENDING_PHOTO'
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    // Sync must be paused on this item
    expect(result.processed).toBe(0);
    // Upsert must NOT have been called with unsafe unverified payload
    expect(mockBirdUpsertCalls.length).toBe(0);

    const pending = await getPendingMutations();
    expect(pending.length).toBe(1);
    expect(pending[0].filter?.value).toBe(birdId);
  });

  it('4. Pre-flight query throws network exception: treats as transient error, retaining mutation', async () => {
    const birdId = 'b-net-err';
    mockBirdRemoteThrows = new Error('Failed to fetch (offline drop)');

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-104',
      imagem: 'data:image/webp;base64,OFFLINE_PHOTO'
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    expect(result.processed).toBe(0);
    expect(mockBirdUpsertCalls.length).toBe(0);

    const pending = await getPendingMutations();
    expect(pending.length).toBe(1);
  });

  it('7. Remote record has Base64, outbox has new legitimate CDN URL: updates smoothly with new URL', async () => {
    const birdId = 'b-upgrade-url';
    const newCdn = 'https://supabase.co/storage/v1/object/public/birds/u1/new_photo.webp';

    await enqueueMutation('birds', 'update', {
      imagem: newCdn,
      imagens: [newCdn]
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    expect(result.processed).toBe(1);
    expect(mockBirdUpdateCalls.length).toBe(1);
    expect(mockBirdUpdateCalls[0].imagem).toBe(newCdn);
  });

  it('8. Patch of weight/cage without image: bypasses pre-flight image check and executes immediately', async () => {
    const birdId = 'b-patch-weight';
    // Even if remote throws or has errors, a pure non-image patch does not trigger pre-flight check
    mockBirdRemoteThrows = new Error('Database connection failed');

    await enqueueMutation('birds', 'update', {
      peso: '3.8',
      baia: 'B-20'
    }, { column: 'id', value: birdId });

    const result = await processSyncQueue();
    expect(result.processed).toBe(1);
    expect(mockBirdUpdateCalls.length).toBe(1);
    expect(mockBirdUpdateCalls[0].peso).toBe('3.8');
    expect(mockBirdUpdateCalls[0].baia).toBe('B-20');
  });
});
