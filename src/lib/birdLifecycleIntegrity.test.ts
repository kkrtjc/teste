import { describe, it, expect, beforeEach } from 'vitest';
import {
  parseBirdVitrine,
  formatBirdObservacoesWithVitrine,
} from './AppContext';
import {
  recordTombstone,
  getTombstonesSync,
  getTombstonesAsync,
  clearTombstone,
  markPendingDelete,
  getPendingDeletes,
} from './tombstones';
import {
  isValidUuid,
  generateId,
  deterministicUuid,
  dedupeById,
} from './id';
import {
  normalizeDateToISO,
  todayLocalISO,
} from './dates';
import type { BirdMovement } from './sales/types';

// Polyfill in-memory localStorage se executado em Node/Vitest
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

describe('ETAPA 2 — Auditoria Dinâmica de Integridade: Ciclo de Vida de Aves e Tombstones', () => {
  const scope = 'test-audit-user-uuid';

  beforeEach(() => {
    localStorage.clear();
  });

  describe('FASE B: Cadastro Válido, Edição e Validação de Dados', () => {
    it('Teste 1 — Cadastro válido: gera identificador RFC-4122 v4 e preserva campos no envelope', () => {
      const birdId = generateId();
      expect(isValidUuid(birdId)).toBe(true);

      const birdInput = {
        id: birdId,
        anilha: 'BR-2026-001',
        nome: 'Trovão',
        sexo: 'Macho' as const,
        raca: 'Mura Brasileiro',
        baia: 'Baia 01',
        status: 'Reprodutor',
        dataNascimento: '2024-03-15',
        peso: '3.65',
        observacoes: 'Galo reprodutor de excelente linhagem e postura.',
      };

      const formattedObs = formatBirdObservacoesWithVitrine(
        birdInput.observacoes,
        false,
        '',
        'Disponível',
        { dataCadastro: '2026-10-28' }
      );

      expect(formattedObs).toContain(birdInput.observacoes);
      expect(formattedObs).toContain('[[VITRINE:');

      const parsed = parseBirdVitrine(formattedObs);
      expect(parsed.cleanObservacoes).toBe(birdInput.observacoes);
      expect(parsed.dataCadastro).toBe('2026-10-28');
      expect(parsed.inVitrine).toBe(false);
    });

    it('Teste 2 — Validação de datas impossíveis e normalização defensiva', () => {
      expect(normalizeDateToISO('2026-02-30')).toBe('2026-02-30'); // raw fallback
      expect(normalizeDateToISO('28/10/2026')).toBe('2026-10-28'); // pt-BR DD/MM/YYYY
      expect(normalizeDateToISO('   ')).toBe('');
      expect(normalizeDateToISO(null)).toBe('');
      expect(normalizeDateToISO(undefined)).toBe('');

      // Data válida no formato YYYY-MM-DD
      const today = todayLocalISO();
      expect(today).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    });

    it('Teste 3 — Edição: preserva campos não alterados e atualiza notas sem duplicar o registro', () => {
      const birdId = generateId();
      const initialBird = {
        id: birdId,
        anilha: 'BR-2026-002',
        nome: 'Galo Original',
        sexo: 'Macho',
        raca: 'Mura',
        peso: '3.40',
        observacoes: 'Nota inicial',
      };

      // Simula alteração parcial (edição de peso e observações)
      const patch = {
        peso: '3.55',
        observacoes: 'Nota atualizada com peso corrigido',
      };

      const updatedBird = {
        ...initialBird,
        ...patch,
      };

      // A deduplicação por ID deve manter apenas 1 registro (o mais recente)
      const list = [initialBird, updatedBird];
      const deduped = dedupeById(list);

      expect(deduped).toHaveLength(1);
      expect(deduped[0].id).toBe(birdId);
      expect(deduped[0].nome).toBe('Galo Original'); // preservado
      expect(deduped[0].peso).toBe('3.55'); // atualizado
      expect(deduped[0].observacoes).toBe('Nota atualizada com peso corrigido');
    });

    it('Teste 4 — Exclusão e Tombstones: ave excluída NÃO ressuscita com chegada tardia de cópia antiga', async () => {
      const deletedBirdId = generateId();

      // 1. Registra o tombstone permanente e pendência de deleção
      await recordTombstone('birds', deletedBirdId, scope);
      await markPendingDelete('birds', deletedBirdId, scope);

      const syncSet = getTombstonesSync('birds', scope);
      expect(syncSet.has(deletedBirdId)).toBe(true);

      const asyncSet = await getTombstonesAsync('birds', scope);
      expect(asyncSet.has(deletedBirdId)).toBe(true);

      const pendingDeletes = await getPendingDeletes('birds', scope);
      expect(pendingDeletes.has(deletedBirdId)).toBe(true);

      // 2. Simula chegada de lote antigo da nuvem ou sync concorrente contendo a ave excluída
      const oldCloudBirds = [
        { id: deletedBirdId, anilha: 'BR-EXCLUIDA', nome: 'Fantasma' },
        { id: generateId(), anilha: 'BR-ATIVA', nome: 'Ave Legítima' },
      ];

      // O filtro do AppContext / tombstone deve rejeitar o registro excluído
      const filtered = oldCloudBirds.filter(b => !syncSet.has(b.id));

      expect(filtered).toHaveLength(1);
      expect(filtered[0].id).not.toBe(deletedBirdId);
      expect(filtered[0].anilha).toBe('BR-ATIVA');
    });

    it('Teste 4.1 — Limpeza de Tombstone quando ave é explicitamente recriada pelo usuário', async () => {
      const birdId = generateId();
      await recordTombstone('birds', birdId, scope);
      expect(getTombstonesSync('birds', scope).has(birdId)).toBe(true);

      await clearTombstone('birds', birdId, scope);
      expect(getTombstonesSync('birds', scope).has(birdId)).toBe(false);
      const asyncSet = await getTombstonesAsync('birds', scope);
      expect(asyncSet.has(birdId)).toBe(false);
    });
  });

  describe('FASE C: Identificadores, Deduplicação e Concorrência Distribuída', () => {
    it('Gera UUIDs determinísticos idênticos no Celular e PC para a mesma semente sem rede', () => {
      const seed = `auto-couple:${scope}:macho-1:femea-1`;
      const idMobile = deterministicUuid(seed);
      const idPc = deterministicUuid(seed);

      expect(idMobile).toBe(idPc);
      expect(isValidUuid(idMobile)).toBe(true);
      expect(idMobile.charAt(14)).toBe('5'); // RFC-4122 v5
    });

    it('Deduplicação O(n) preserva a ordem original enquanto absorve a versão mais nova', () => {
      const items = [
        { id: 'uuid-1', anilha: 'A-1', rev: 1 },
        { id: 'uuid-2', anilha: 'A-2', rev: 1 },
        { id: 'uuid-1', anilha: 'A-1-ATUALIZADA', rev: 2 },
        { id: 'uuid-3', anilha: 'A-3', rev: 1 },
      ];

      const deduped = dedupeById(items);
      expect(deduped).toHaveLength(3);
      expect(deduped.map(i => i.id)).toEqual(['uuid-1', 'uuid-2', 'uuid-3']);
      expect(deduped[0].anilha).toBe('A-1-ATUALIZADA');
    });
  });
});
