import { describe, it, expect, vi, beforeEach } from 'vitest';
import {
  getBirdImageKeys,
  clearBirdCachedImagesSafely,
  clearCachedImage
} from './birdImageCache';

// Mock localforage for imageDb
vi.mock('localforage', () => {
  const store = new Map<string, any>();
  return {
    default: {
      createInstance: () => ({
        getItem: vi.fn(async (key: string) => store.get(key) || null),
        setItem: vi.fn(async (key: string, value: any) => {
          store.set(key, value);
          return value;
        }),
        removeItem: vi.fn(async (key: string) => {
          store.delete(key);
        }),
        clear: vi.fn(async () => {
          store.clear();
        })
      })
    }
  };
});

describe('Image Lifecycle & Caching Integrity', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('1. Extracts all local and remote cache keys correctly', () => {
    const bird = {
      id: 'bird-123',
      imagem: 'https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird-123_0.webp',
      imagens: [
        'https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird-123_0.webp',
        'https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird-123_1.webp'
      ]
    };

    const keys = getBirdImageKeys(bird);
    expect(keys).toContain('bird_local:bird-123_0');
    expect(keys).toContain('bird_local:bird-123_1');
    expect(keys).toContain('bird_local:bird-123_2');
    expect(keys).toContain('https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird-123_0.webp');
    expect(keys).toContain('https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird-123_1.webp');
  });

  it('2. Safely clears local bird images without deleting photos shared with other birds', async () => {
    const sharedUrl = 'https://cdn.supabase.com/storage/v1/object/public/birds/u1/shared_father.webp';
    const privateUrl = 'https://cdn.supabase.com/storage/v1/object/public/birds/u1/bird_deleted_private.webp';

    const birdToDelete = {
      id: 'bird-del',
      imagem: privateUrl,
      imagens: [privateUrl, sharedUrl]
    };

    const remainingBirds = [
      {
        id: 'bird-remaining',
        imagem: sharedUrl,
        imagens: [sharedUrl]
      }
    ];

    const result = await clearBirdCachedImagesSafely(birdToDelete, remainingBirds);

    // Private keys and local device keys must be cleared
    expect(result.clearedKeys).toContain('bird_local:bird-del_0');
    expect(result.clearedKeys).toContain('bird_local:bird-del_1');
    expect(result.clearedKeys).toContain('bird_local:bird-del_2');
    expect(result.clearedKeys).toContain(privateUrl);

    // Shared photo MUST be preserved
    expect(result.sharedKeysPreserved).toContain(sharedUrl);
    expect(result.clearedKeys).not.toContain(sharedUrl);
  });

  it('3. Resilient against network failure or offline state during image cache cleanup', async () => {
    const bird = {
      id: 'bird-offline-1',
      imagem: 'data:image/webp;base64,UklGRmIAAABXRUJQVlA4...'
    };

    // Even completely offline without Supabase connectivity, local cache keys can be pruned cleanly
    await expect(clearBirdCachedImagesSafely(bird, [])).resolves.toBeDefined();
  });
});
