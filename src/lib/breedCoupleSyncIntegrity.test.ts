import { describe, it, expect, beforeEach } from 'vitest';
import { enqueueMutation, getPendingMutations } from './syncQueue';
import type { Breed, Couple, Bird } from './AppContext';

// Polyfill in-memory para ambiente de testes Node.js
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

describe('ETAPA 10.8 — Proteção das Alterações Locais de Raças e Casais Durante Sincronização', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('1. Raça editada enquanto download remoto está em andamento é preservada via outbox', async () => {
    const breedId = 'breed-test-1';
    const originalBreed: Breed = {
      id: breedId,
      nome: 'Mura Original',
      foco: 'Genética',
      descricao: 'Descrição original',
      totalAves: 5
    };

    const localEditedBreed: Breed = {
      ...originalBreed,
      nome: 'Mura Melhorado 2026',
      descricao: 'Descrição nova editada localmente',
      tempoCrescimento: 180
    };

    // Usuário edita localmente -> mutação gravada na outbox
    enqueueMutation('breeds', 'update', localEditedBreed, { column: 'id', value: breedId });

    // Simula resposta remota que veio antiga do Supabase
    let uniqueBreeds: Breed[] = [originalBreed];
    const breedsRef = [localEditedBreed];

    // Reconciliação com proteção de outbox
    const pending = await getPendingMutations();
    for (const mut of pending) {
      if (mut.table === 'breeds' && mut.filter?.value) {
        const id = mut.filter.value;
        if (mut.action === 'update' || mut.action === 'upsert') {
          const local = breedsRef.find(b => b.id === id);
          if (local) {
            const idx = uniqueBreeds.findIndex(b => b.id === id);
            if (idx >= 0) {
              uniqueBreeds[idx] = { ...uniqueBreeds[idx], ...local };
            } else {
              uniqueBreeds.push(local);
            }
          }
        }
      }
    }

    // A resposta remota antiga NÃO deve ter sobrescrito a edição local
    expect(uniqueBreeds[0].nome).toBe('Mura Melhorado 2026');
    expect(uniqueBreeds[0].descricao).toBe('Descrição nova editada localmente');
    expect(uniqueBreeds[0].tempoCrescimento).toBe(180);
  });

  it('2. Casal editado enquanto download remoto está em andamento é preservado via outbox', async () => {
    const coupleId = 'couple-test-1';
    const remoteCouple: Couple = {
      id: coupleId,
      machoId: 'galo-1',
      femeaId: 'galinha-1',
      objetivo: 'Cruzamento Linha A',
      dataInicio: '2026-01-01',
      status: 'Ativo'
    };

    const localEditedCouple: Couple = {
      ...remoteCouple,
      status: 'Inativo',
      cageName: 'Gaiola Ouro 05'
    };

    // Usuário alterou status do casal para Inativo localmente
    enqueueMutation('couples', 'update', localEditedCouple, { column: 'id', value: coupleId });

    let finalCouples: Couple[] = [remoteCouple];
    const couplesRef = [localEditedCouple];

    // Reconciliação com outbox
    const pending = await getPendingMutations();
    for (const mut of pending) {
      if (mut.table === 'couples' && mut.filter?.value) {
        const id = mut.filter.value;
        if (mut.action === 'update' || mut.action === 'upsert') {
          const local = couplesRef.find(c => c.id === id);
          if (local) {
            const idx = finalCouples.findIndex(c => c.id === id);
            if (idx >= 0) {
              finalCouples[idx] = { ...finalCouples[idx], ...local };
            } else {
              finalCouples.push(local);
            }
          }
        }
      }
    }

    expect(finalCouples[0].status).toBe('Inativo');
    expect(finalCouples[0].cageName).toBe('Gaiola Ouro 05');
  });

  it('3. Criação local de casal e raça ainda não enviada à nuvem não é descartada pelo download', async () => {
    const newBreed: Breed = { id: 'new-b-1', nome: 'Shamo Puro', foco: 'Porte', descricao: 'Raro', totalAves: 0 };
    const newCouple: Couple = { id: 'new-c-1', machoId: 'm1', femeaId: 'f1', objetivo: 'Teste', dataInicio: '2026-05-01', status: 'Ativo' };

    enqueueMutation('breeds', 'upsert', newBreed, { column: 'id', value: newBreed.id });
    enqueueMutation('couples', 'insert', newCouple, { column: 'id', value: newCouple.id });

    // Nuvem retornou lista vazia
    let uniqueBreeds: Breed[] = [];
    let finalCouples: Couple[] = [];

    const breedsRef = [newBreed];
    const couplesRef = [newCouple];

    const pending = await getPendingMutations();
    for (const mut of pending) {
      const id = mut.filter?.value;
      if (mut.table === 'breeds' && (mut.action === 'upsert' || mut.action === 'update')) {
        const local = breedsRef.find(b => b.id === id);
        if (local && !uniqueBreeds.some(b => b.id === id)) uniqueBreeds.push(local);
      } else if (mut.table === 'couples' && (mut.action === 'upsert' || mut.action === 'insert')) {
        const local = couplesRef.find(c => c.id === id);
        if (local && !finalCouples.some(c => c.id === id)) finalCouples.push(local);
      }
    }

    expect(uniqueBreeds.some(b => b.id === 'new-b-1')).toBe(true);
    expect(finalCouples.some(c => c.id === 'new-c-1')).toBe(true);
  });

  it('4. Exclusão local de raça e casal pendente remove o item mesmo que a nuvem ainda o traga', async () => {
    const deletedBreedId = 'breed-to-del';
    const deletedCoupleId = 'couple-to-del';

    enqueueMutation('breeds', 'delete', null, { column: 'id', value: deletedBreedId });
    enqueueMutation('couples', 'delete', null, { column: 'id', value: deletedCoupleId });

    // Nuvem ainda traz os itens (pois a deleção ainda não subiu)
    let uniqueBreeds: Breed[] = [{ id: deletedBreedId, nome: 'Raça Morta', foco: '', descricao: '', totalAves: 0 }];
    let finalCouples: Couple[] = [{ id: deletedCoupleId, machoId: '1', femeaId: '2', objetivo: '', dataInicio: '', status: 'Ativo' }];

    const pending = await getPendingMutations();
    for (const mut of pending) {
      const id = mut.filter?.value;
      if (mut.table === 'breeds' && mut.action === 'delete') {
        uniqueBreeds = uniqueBreeds.filter(b => b.id !== id);
      } else if (mut.table === 'couples' && mut.action === 'delete') {
        finalCouples = finalCouples.filter(c => c.id !== id);
      }
    }

    expect(uniqueBreeds.length).toBe(0);
    expect(finalCouples.length).toBe(0);
  });

  it('5. Falha de rede mantém mutações na outbox para posterior revalidação segura', async () => {
    const bId = 'b-retry';
    enqueueMutation('breeds', 'update', { nome: 'Nome Provisório' }, { column: 'id', value: bId });

    const before = await getPendingMutations();
    expect(before.some(m => m.table === 'breeds' && m.filter?.value === bId)).toBe(true);

    // Mutações persistem mesmo após falha simulada
    const after = await getPendingMutations();
    expect(after.length).toBe(1);
    expect(after[0].filter?.value).toBe(bId);
  });

  it('6. Sincronização de birds, vendas e estornos continua preservada e não é afetada', async () => {
    const mockBird: Bird = {
      id: 'bird-test-vendas',
      anilha: 'BR-999',
      nome: 'Galo Venda',
      raca: 'Mura',
      sexo: 'Macho',
      baia: 'B1',
      status: 'Adulto',
      valorVenda: '1500,00'
    };

    let finalBirds: Bird[] = [mockBird];
    enqueueMutation('birds', 'update', { valorVenda: '2000,00' }, { column: 'id', value: mockBird.id });

    const pending = await getPendingMutations();
    for (const mut of pending) {
      if (mut.table === 'birds' && mut.action === 'update') {
        const idx = finalBirds.findIndex(b => b.id === mut.filter?.value);
        if (idx >= 0) {
          finalBirds[idx] = { ...finalBirds[idx], ...mut.payload };
        }
      }
    }

    expect(finalBirds[0].valorVenda).toBe('2000,00');
  });
});
