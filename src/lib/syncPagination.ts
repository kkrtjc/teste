export interface PaginatedResult<T> {
  data: T[];
  error: any;
  pagesFetched: number;
}

/**
 * Busca todos os registros de uma consulta Supabase em páginas limitadas (.range),
 * evitando o limite padrão de 1.000 linhas do PostgREST e mantendo payloads sob controle.
 */
export async function fetchAllPaginated<T>(
  fetchPage: (from: number, to: number) => PromiseLike<{ data: T[] | null; error: any }>,
  options?: { pageSize?: number; maxPages?: number }
): Promise<PaginatedResult<T>> {
  const pageSize = Math.max(1, options?.pageSize ?? 500);
  const maxPages = Math.max(1, options?.maxPages ?? 40);

  const accumulated: T[] = [];
  let pagesFetched = 0;

  for (let page = 0; page < maxPages; page++) {
    const from = page * pageSize;
    const to = from + pageSize - 1;
    const { data, error } = await fetchPage(from, to);
    pagesFetched += 1;

    if (error) {
      return { data: accumulated, error, pagesFetched };
    }

    const rows = Array.isArray(data) ? data : [];
    if (rows.length > 0) {
      accumulated.push(...rows);
    }

    if (rows.length < pageSize) {
      break;
    }
  }

  return { data: accumulated, error: null, pagesFetched };
}

/**
 * Evita disparos redundantes de sincronização em segundo plano quando a aba está oculta
 * ou quando uma sincronização acabou de ocorrer dentro da janela mínima.
 */
export function shouldSkipBackgroundSync(
  lastSyncMs: number,
  nowMs: number,
  options?: { force?: boolean; minIntervalMs?: number; isHidden?: boolean }
): boolean {
  if (options?.isHidden && !options?.force) {
    return true;
  }
  if (!options?.force) {
    const minInterval = options?.minIntervalMs ?? 4000;
    if (lastSyncMs > 0 && nowMs - lastSyncMs < minInterval) {
      return true;
    }
  }
  return false;
}
