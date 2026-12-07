import localforage from 'localforage';

/**
 * Dedicated IndexedDB instance for high-speed offline image storage.
 * Completely decoupled from app metadata storage to avoid quota collisions.
 */
const imageDb = localforage.createInstance({
  name: 'mura-manager',
  storeName: 'bird-images-cache'
});

// Fast bounded LRU in-memory cache to maintain high FPS and low RAM usage on older 2GB-RAM phones
const MAX_MEMORY_CACHE_ENTRIES = 30;
const memoryCache = new Map<string, string>();
const pendingFetches = new Map<string, Promise<string | null>>();
const activePreloadUrls = new Set<string>();

/**
 * Normalizes an image key/URL by trimming whitespace.
 */
function normalizeKey(key?: string | null): string {
  return (key || '').trim();
}

/**
 * Extracts all local and remote cache keys associated with a bird.
 */
export function getBirdImageKeys(bird: { id: string; imagem?: string | null; imagens?: (string | null | undefined)[] }): string[] {
  const keys = new Set<string>();
  if (bird.id) {
    for (let i = 0; i < 3; i++) {
      keys.add(`bird_local:${bird.id}_${i}`);
    }
  }
  const main = normalizeKey(bird.imagem);
  if (main) keys.add(main);

  if (Array.isArray(bird.imagens)) {
    for (const img of bird.imagens) {
      const norm = normalizeKey(img);
      if (norm) keys.add(norm);
    }
  }
  return Array.from(keys);
}

/**
 * Safely removes a bird's cached images from local storage (IndexedDB + memory)
 * without deleting images that are still in use by any other bird.
 */
export async function clearBirdCachedImagesSafely(
  deletedBird: { id: string; imagem?: string | null; imagens?: (string | null | undefined)[] },
  remainingBirds: Array<{ id: string; imagem?: string | null; imagens?: (string | null | undefined)[] }>
): Promise<{ clearedKeys: string[]; sharedKeysPreserved: string[] }> {
  const deletedKeys = getBirdImageKeys(deletedBird);
  const activeKeys = new Set<string>();

  for (const b of remainingBirds) {
    if (b.id === deletedBird.id) continue;
    const bKeys = getBirdImageKeys(b);
    for (const k of bKeys) {
      activeKeys.add(k);
    }
  }

  const clearedKeys: string[] = [];
  const sharedKeysPreserved: string[] = [];

  for (const key of deletedKeys) {
    // If key is a local scoped key (e.g. bird_local:birdId_0), it's strictly private to this bird.
    // If it's a URL or base64 shared by another bird, we preserve it.
    if (key.startsWith(`bird_local:${deletedBird.id}_`)) {
      await clearCachedImage(key);
      clearedKeys.push(key);
    } else if (activeKeys.has(key)) {
      sharedKeysPreserved.push(key);
    } else {
      await clearCachedImage(key);
      clearedKeys.push(key);
    }
  }

  return { clearedKeys, sharedKeysPreserved };
}

function putInMemoryCache(key: string, value: string): void {
  if (memoryCache.has(key)) {
    memoryCache.delete(key);
  } else if (memoryCache.size >= MAX_MEMORY_CACHE_ENTRIES) {
    const oldestKey = memoryCache.keys().next().value;
    if (oldestKey) memoryCache.delete(oldestKey);
  }
  memoryCache.set(key, value);
}

function getFromMemoryCache(key: string): string | null {
  const val = memoryCache.get(key);
  if (val) {
    memoryCache.delete(key);
    memoryCache.set(key, val);
    return val;
  }
  return null;
}

/**
 * Synchronous memory cache check (0ms).
 */
export function getSyncCachedImage(urlOrKey?: string | null): string | null {
  if (!urlOrKey) return null;
  if (urlOrKey.startsWith('data:')) return urlOrKey;
  return getFromMemoryCache(urlOrKey);
}

/**
 * Saves an image to the local device storage (IndexedDB) and in-memory cache.
 */
export async function cacheLocalBirdImage(keyOrUrl: string, dataUrl: string): Promise<void> {
  if (!keyOrUrl || !dataUrl) return;
  putInMemoryCache(keyOrUrl, dataUrl);
  try {
    await imageDb.setItem(keyOrUrl, dataUrl);
  } catch (err) {
    console.warn('[ImageCache] Falha ao persistir imagem no IndexedDB:', err);
  }
}

/**
 * Retrieves a cached image:
 * 1. Checks in-memory cache (0ms)
 * 2. Checks IndexedDB (instant local disk read)
 * 3. If remote URL and not yet cached: downloads in background and caches locally for next time.
 */
export async function getCachedBirdImage(urlOrKey?: string | null): Promise<string | null> {
  if (!urlOrKey) return null;

  // Base64 already local
  if (urlOrKey.startsWith('data:')) {
    putInMemoryCache(urlOrKey, urlOrKey);
    return urlOrKey;
  }

  // 1. In-memory check
  const inMem = getFromMemoryCache(urlOrKey);
  if (inMem) return inMem;

  // 2. IndexedDB local storage check
  try {
    const fromDb = await imageDb.getItem<string>(urlOrKey);
    if (fromDb) {
      putInMemoryCache(urlOrKey, fromDb);
      return fromDb;
    }
  } catch (err) {
    console.warn('[ImageCache] Erro ao ler IndexedDB:', err);
  }

  // 3. If remote URL (Supabase CDN), fetch in background and persist locally
  if (urlOrKey.startsWith('http://') || urlOrKey.startsWith('https://')) {
    // Avoid duplicate parallel fetches for the same image
    if (pendingFetches.has(urlOrKey)) {
      return pendingFetches.get(urlOrKey)!;
    }

    const fetchPromise = (async () => {
      try {
        const response = await fetch(urlOrKey, { mode: 'cors', cache: 'force-cache' });
        if (!response.ok) return urlOrKey;

        const blob = await response.blob();
        const base64 = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onloadend = () => resolve(reader.result as string);
          reader.onerror = reject;
          reader.readAsDataURL(blob);
        });

        if (base64) {
          putInMemoryCache(urlOrKey, base64);
          await imageDb.setItem(urlOrKey, base64);
          return base64;
        }
      } catch (e) {
        // If offline or network error, fallback to original URL (browser or service worker cache)
        return urlOrKey;
      } finally {
        pendingFetches.delete(urlOrKey);
      }
      return urlOrKey;
    })();

    pendingFetches.set(urlOrKey, fetchPromise);
    return fetchPromise;
  }

  return urlOrKey;
}

/**
 * Pre-caches images for a list of birds silently in the background when app is idle.
 * Deduplicates in-flight preloads and avoids re-queueing URLs already cached or being processed.
 */
export function preloadBirdImagesInBackground(birds: Array<{ id: string; imagem?: string; imagens?: string[] }>): void {
  if (typeof window === 'undefined' || !navigator.onLine) return;
  const conn = (navigator as any).connection;
  if (conn?.saveData || conn?.effectiveType === '2g' || conn?.effectiveType === 'slow-2g') return;

  const runPreload = () => {
    const urlsToCache: string[] = [];
    birds.forEach(b => {
      if (b.imagem && (b.imagem.startsWith('http://') || b.imagem.startsWith('https://'))) {
        if (!memoryCache.has(b.imagem) && !pendingFetches.has(b.imagem) && !activePreloadUrls.has(b.imagem)) {
          urlsToCache.push(b.imagem);
        }
      }
      if (Array.isArray(b.imagens)) {
        b.imagens.forEach(img => {
          if (img && (img.startsWith('http://') || img.startsWith('https://'))) {
            if (!memoryCache.has(img) && !pendingFetches.has(img) && !activePreloadUrls.has(img)) {
              urlsToCache.push(img);
            }
          }
        });
      }
    });

    const uniqueUrls = Array.from(new Set(urlsToCache)).slice(0, 6); // Máximo 6 fotos por lote para não competir com a UI em aparelhos antigos
    if (uniqueUrls.length === 0) return;

    uniqueUrls.forEach(url => activePreloadUrls.add(url));
    let index = 0;

    const processNext = () => {
      if (index >= uniqueUrls.length) return;
      const url = uniqueUrls[index++];
      getCachedBirdImage(url)
        .catch(() => {})
        .finally(() => {
          activePreloadUrls.delete(url);
        });
      setTimeout(processNext, 350); // Intervalo espaçado para preservar CPU e I/O em celulares antigos
    };

    setTimeout(processNext, 2000); // Wait for initial render and animations to settle
  };

  if ('requestIdleCallback' in window) {
    (window as any).requestIdleCallback(runPreload, { timeout: 4000 });
  } else {
    setTimeout(runPreload, 2000);
  }
}

/**
 * Clears cache for a specific URL or all images when requested.
 */
export async function clearCachedImage(urlOrKey: string): Promise<void> {
  memoryCache.delete(urlOrKey);
  try {
    await imageDb.removeItem(urlOrKey);
  } catch {}
}
