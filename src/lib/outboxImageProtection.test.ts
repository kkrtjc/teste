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
vi.mock('./supabaseClient', () => {
  return {
    isSupabaseConfigured: true,
    supabase: {
      from: vi.fn(() => ({
        upsert: vi.fn(async () => ({ error: null, status: 200 })),
        insert: vi.fn(async () => ({ error: null, status: 200 })),
        update: vi.fn(async () => ({
          eq: vi.fn(async () => ({ error: null, status: 200 }))
        })),
        delete: vi.fn(async () => ({
          eq: vi.fn(async () => ({ error: null, status: 200 }))
        }))
      }))
    }
  };
});

import { enqueueMutation, getPendingMutations, clearSyncQueue } from './syncQueue';

describe('Outbox Image Overwrite Protection (Stage 11.2)', () => {
  beforeEach(async () => {
    globalThis.localStorage.clear();
    await clearSyncQueue();
  });

  it('1. Coalesces mutations and prevents obsolete Base64 from overwriting a CDN URL', async () => {
    const birdId = 'bird-protection-1';

    // Step 1: User registers bird offline with Base64
    const base64Photo = 'data:image/webp;base64,UklGRmIAAABXRUJQVlA4...';
    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-001',
      nome: 'Galo Teste',
      imagem: base64Photo,
      imagens: [base64Photo],
      peso: '3.2'
    }, { column: 'id', value: birdId });

    // Step 2: Upload finishes in background, updating record with confirmed Storage URL
    const cdnUrl = 'https://supabase.co/storage/v1/object/public/birds/u1/bird-protection-1_0.webp';
    await enqueueMutation('birds', 'update', {
      imagem: cdnUrl,
      imagens: [cdnUrl]
    }, { column: 'id', value: birdId });

    // Step 3: An outdated payload or delayed edit tries to send Base64 again
    await enqueueMutation('birds', 'update', {
      imagem: base64Photo,
      peso: '3.5' // user also updated weight
    }, { column: 'id', value: birdId });

    const queue = await getPendingMutations();
    const birdMut = queue.find(q => q.filter?.value === birdId || q.payload?.id === birdId);

    expect(birdMut).toBeDefined();
    // CDN URL must be preserved
    expect(birdMut?.payload?.imagem).toBe(cdnUrl);
    expect(birdMut?.payload?.imagens).toEqual([cdnUrl]);
    // Other valid fields like weight must be updated normally
    expect(birdMut?.payload?.peso).toBe('3.5');
  });

  it('2. Allows a new valid CDN URL to replace an older CDN URL', async () => {
    const birdId = 'bird-protection-2';
    const oldCdnUrl = 'https://supabase.co/storage/v1/object/public/birds/u1/old.webp';
    const newCdnUrl = 'https://supabase.co/storage/v1/object/public/birds/u1/new.webp';

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-002',
      imagem: oldCdnUrl
    }, { column: 'id', value: birdId });

    await enqueueMutation('birds', 'update', {
      imagem: newCdnUrl
    }, { column: 'id', value: birdId });

    const queue = await getPendingMutations();
    const birdMut = queue.find(q => q.filter?.value === birdId || q.payload?.id === birdId);

    expect(birdMut?.payload?.imagem).toBe(newCdnUrl);
  });

  it('3. Preserves multi-photo array integrity during coalescing', async () => {
    const birdId = 'bird-protection-3';
    const cdnUrls = [
      'https://supabase.co/storage/v1/object/public/birds/u1/p1.webp',
      'https://supabase.co/storage/v1/object/public/birds/u1/p2.webp'
    ];
    const base64Fallback = ['data:image/webp;base64,123', 'data:image/webp;base64,456'];

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-003',
      imagem: cdnUrls[0],
      imagens: cdnUrls
    }, { column: 'id', value: birdId });

    // Stale edit with Base64
    await enqueueMutation('birds', 'update', {
      imagens: base64Fallback,
      baia: 'B-10'
    }, { column: 'id', value: birdId });

    const queue = await getPendingMutations();
    const birdMut = queue.find(q => q.filter?.value === birdId);

    expect(birdMut?.payload?.imagens).toEqual(cdnUrls);
    expect(birdMut?.payload?.baia).toBe('B-10');
  });

  it('4. Allows intentional photo removal (null / empty array)', async () => {
    const birdId = 'bird-protection-4';
    const cdnUrl = 'https://supabase.co/storage/v1/object/public/birds/u1/p1.webp';

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-004',
      imagem: cdnUrl,
      imagens: [cdnUrl]
    }, { column: 'id', value: birdId });

    // Intentional removal
    await enqueueMutation('birds', 'update', {
      imagem: null,
      imagens: []
    }, { column: 'id', value: birdId });

    const queue = await getPendingMutations();
    const birdMut = queue.find(q => q.filter?.value === birdId);

    expect(birdMut?.payload?.imagem).toBeNull();
    expect(birdMut?.payload?.imagens).toEqual([]);
  });

  it('5. Allows intentional replacement of a photo with mixed URLs and new files', async () => {
    const birdId = 'bird-protection-5';
    const initialUrls = [
      'https://supabase.co/storage/v1/object/public/birds/u1/p1.webp',
      'https://supabase.co/storage/v1/object/public/birds/u1/p2.webp'
    ];
    const newMixed = [
      'https://supabase.co/storage/v1/object/public/birds/u1/p1.webp',
      'https://supabase.co/storage/v1/object/public/birds/u1/p3_new.webp'
    ];

    await enqueueMutation('birds', 'upsert', {
      id: birdId,
      anilha: 'BR-005',
      imagens: initialUrls
    }, { column: 'id', value: birdId });

    await enqueueMutation('birds', 'update', {
      imagens: newMixed
    }, { column: 'id', value: birdId });

    const queue = await getPendingMutations();
    const birdMut = queue.find(q => q.filter?.value === birdId);

    expect(birdMut?.payload?.imagens).toEqual(newMixed);
  });
});
