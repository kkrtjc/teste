import { describe, it, expect, beforeEach } from 'vitest';
import {
  registerMovement,
  reverseMovement,
  markReceived,
  reconcileLedger,
  mergeLedgers,
  isBirdActive,
} from './sales/ledger';
import {
  parseMoneyToCents,
  formatBRL,
  centsToInput,
  sumCents,
  sanitizeMoneyInput,
  formatMoneyOnBlur,
  MAX_CENTS,
} from './sales/money';
import { summarize, rangeForPeriod } from './sales/aggregate';
import type { BirdLike, BirdMovement, NewMovementInput } from './sales/types';

describe('ETAPA 2 — Auditoria Dinâmica de Integridade: Livro-Razão Financeiro e Estornos', () => {
  const ctx = {
    now: 1730109600000,
    today: '2026-10-28',
    deviceId: 'device-qa-audit',
  };

  const mockBird: BirdLike = {
    id: 'bird-qa-001',
    anilha: 'BR-QA-100',
    nome: 'Galo Auditado',
    sexo: 'Macho',
    raca: 'Mura',
    status: 'Reprodutor',
    origem: 'Criatório',
  };

  const birdsMap = new Map<string, BirdLike>([[mockBird.id, mockBird]]);

  describe('FASE D — Teste 1 & 2: Registro de Venda e Precisão Monetária', () => {
    it('Registra venda válida com conversão exata para centavos inteiros (sem float drift)', () => {
      const cents = parseMoneyToCents('1.250,50');
      expect(cents).toBe(125050);

      const input: NewMovementInput = {
        id: 'mov-venda-001',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: cents!,
        formaPagamento: 'pix',
        statusPagamento: 'pago',
        compradorNome: 'Carlos Comprador',
        compradorContato: '11999998888',
      };

      const res = registerMovement([], birdsMap, input, ctx);
      expect(res.ok).toBe(true);
      if (!res.ok) return;

      expect(res.value.movement.valorCentavos).toBe(125050);
      expect(res.value.movement.snapshot.anilha).toBe('BR-QA-100');
      expect(res.value.birdPatch).toEqual({
        birdId: mockBird.id,
        status: 'Vendido',
      });
      expect(isBirdActive('Vendido')).toBe(false);
    });

    it('Valida precisão de centavos em casos extremos e limites financeiros', () => {
      expect(parseMoneyToCents('0,01')).toBe(1);
      expect(parseMoneyToCents('0,10')).toBe(10);
      expect(parseMoneyToCents('10,99')).toBe(1099);
      expect(parseMoneyToCents('99,90')).toBe(9990);
      expect(parseMoneyToCents('R$ 5.000,00')).toBe(500000);
      expect(parseMoneyToCents('-50')).toBeNull(); // Rejeita negativo
      expect(parseMoneyToCents('abc')).toBeNull(); // Rejeita inválido
      expect(parseMoneyToCents('')).toBeNull();

      // Formatação reversa fiel
      expect(centsToInput(125050)).toBe('1250,50');
      expect(formatBRL(125050)).toBe('R$\u00a01.250,50');
    });

    it('Teste 3 — Duplicação de vendas: reenvio com mesmo ID é idempotente (replay: true)', () => {
      const input: NewMovementInput = {
        id: 'mov-idempotent-001',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 50000,
        formaPagamento: 'pix',
        statusPagamento: 'pago',
      };

      const first = registerMovement([], birdsMap, input, ctx);
      expect(first.ok).toBe(true);
      if (!first.ok) return;

      // Reenvio imediato com o mesmo ID
      const second = registerMovement(first.value.ledger, birdsMap, input, ctx);
      expect(second.ok).toBe(true);
      if (!second.ok) return;

      expect(second.replay).toBe(true);
      expect(second.value.ledger).toHaveLength(1); // Não duplicou
      expect(second.value.birdPatch).toBeNull();
    });

    it('Rejeita segundo movimento terminal ativo se a ave já foi vendida sem estorno prévio', () => {
      const inputVenda1: NewMovementInput = {
        id: 'venda-1',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 40000,
        formaPagamento: 'dinheiro',
        statusPagamento: 'pago',
      };

      const res1 = registerMovement([], birdsMap, inputVenda1, ctx);
      expect(res1.ok).toBe(true);
      if (!res1.ok) return;

      // Tentativa de vender a mesma ave novamente com outro ID
      const inputVenda2: NewMovementInput = {
        id: 'venda-2',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 45000,
        formaPagamento: 'pix',
        statusPagamento: 'pago',
      };

      const res2 = registerMovement(res1.value.ledger, birdsMap, inputVenda2, ctx);
      expect(res2.ok).toBe(false);
      if (res2.ok) return;
      expect(res2.code).toBe('ALREADY_CLOSED');
    });
  });

  describe('FASE D — Teste 4: Estorno Contábil e Restauração de Status', () => {
    it('Estorna venda, preserva registro no histórico append-only e restaura ave ao status anterior', () => {
      const inputVenda: NewMovementInput = {
        id: 'venda-estorno-test',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 70000,
        formaPagamento: 'pix',
        statusPagamento: 'pago',
      };

      const resVenda = registerMovement([], birdsMap, inputVenda, ctx);
      expect(resVenda.ok).toBe(true);
      if (!resVenda.ok) return;

      const revRes = reverseMovement(
        resVenda.value.ledger,
        { movementId: 'venda-estorno-test', motivo: 'Cancelamento pelo comprador' },
        ctx
      );

      expect(revRes.ok).toBe(true);
      if (!revRes.ok) return;

      expect(revRes.value.movement.estornado).toBe(true);
      expect(revRes.value.movement.estornoMotivo).toBe('Cancelamento pelo comprador');
      expect(revRes.value.movement.estornadoEm).toBe('2026-10-28');

      // O movimento NÃO foi deletado do ledger (append-only)
      expect(revRes.value.ledger).toHaveLength(1);
      expect(revRes.value.ledger[0].id).toBe('venda-estorno-test');

      // Ave restaurada com sucesso
      expect(revRes.value.birdPatch).toEqual({
        birdId: mockBird.id,
        status: 'Reprodutor',
      });

      // Relatório financeiro não conta movimento estornado
      const range = rangeForPeriod('mes', '2026-10-28');
      const summary = summarize(revRes.value.ledger, range, [mockBird]);
      expect(summary.vendasCount).toBe(0);
      expect(summary.receita).toBe(0);
    });

    it('Segundo estorno do mesmo movimento é idempotente', () => {
      const inputVenda: NewMovementInput = {
        id: 'venda-dup-rev',
        birdId: mockBird.id,
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 30000,
        formaPagamento: 'pix',
        statusPagamento: 'pago',
      };

      const resVenda = registerMovement([], birdsMap, inputVenda, ctx);
      if (!resVenda.ok) return;

      const rev1 = reverseMovement(resVenda.value.ledger, { movementId: 'venda-dup-rev' }, ctx);
      expect(rev1.ok).toBe(true);
      if (!rev1.ok) return;

      const rev2 = reverseMovement(rev1.value.ledger, { movementId: 'venda-dup-rev' }, ctx);
      expect(rev2.ok).toBe(true);
      if (!rev2.ok) return;
      expect(rev2.replay).toBe(true);
    });
  });

  describe('FASE E & F: Reconciliação do Livro-Razão e Dual-Channel Sync', () => {
    it('mergeLedgers unifica registros da nuvem e do aparelho sem perder ou duplicar transações', () => {
      const movA: BirdMovement = {
        id: 'mov-a',
        birdId: 'b1',
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-27',
        valorCentavos: 10000,
        snapshot: { anilha: 'A1', nome: 'G1', raca: 'Mura', sexo: 'Macho' },
        createdAt: 1000,
        updatedAt: 1000,
        deviceId: 'phone',
      };

      const movB: BirdMovement = {
        id: 'mov-b',
        birdId: 'b2',
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-28',
        valorCentavos: 20000,
        snapshot: { anilha: 'A2', nome: 'G2', raca: 'Mura', sexo: 'Fêmea' },
        createdAt: 2000,
        updatedAt: 2000,
        deviceId: 'pc',
      };

      // Simula conflito de versão em movA (atualizado no PC)
      const movAUpdated: BirdMovement = {
        ...movA,
        valorCentavos: 15000,
        updatedAt: 3000,
      };

      const merged = mergeLedgers([movA], [movAUpdated, movB]);
      expect(merged).toHaveLength(2);

      const findA = merged.find(m => m.id === 'mov-a');
      expect(findA?.valorCentavos).toBe(15000); // preservou o mais recente
      expect(merged.some(m => m.id === 'mov-b')).toBe(true);
    });
  });
});
