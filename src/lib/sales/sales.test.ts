import { describe, it, expect } from 'vitest';
import { 
  parseMoneyToCents, formatBRL, centsToInput, sumCents, MAX_CENTS,
  sanitizeMoneyInput, formatMoneyOnBlur, getBirdPredefinedPrice, formatPhoneDigits
} from './money';
import {
  registerMovement, reverseMovement, markReceived, reconcileLedger, mergeLedgers,
  isBirdActive, findActiveTerminal, isValidISODate, addDaysISO, sanitizeText, normalizePhone, isCounted,
} from './ledger';
import { summarize, monthlySeries, pendingReceivables, filterHistory, rangeForPeriod, csvCell, movementsToCSV, buildDynamicChartSeries } from './aggregate';
import { normalizeDateToISO } from '../dates';
import { parseBirdVitrine, formatBirdObservacoesWithVitrine } from '../AppContext';
import type { BirdLike, BirdMovement, LedgerContext, NewMovementInput } from './types';

const ctx: LedgerContext = { now: 1_700_000_000_000, deviceId: 'dev-A', today: '2026-10-26' };
const birds = (list: BirdLike[]) => new Map(list.map(b => [b.id, b]));
const bird = (over: Partial<BirdLike> = {}): BirdLike => ({ id: 'b1', anilha: 'A-001', nome: 'Pedro', raca: 'Índio Gigante', sexo: 'Macho', status: 'Adulto', ...over });
const sale = (over: Partial<NewMovementInput> = {}): NewMovementInput => ({
  id: 'm1', birdId: 'b1', tipo: 'venda', motivo: 'venda', data: '2026-10-20', valorCentavos: 15000, ...over,
});

describe('money', () => {
  it.each([
    ['1.234,56', 123456], ['1234,5', 123450], ['1234.56', 123456], ['R$ 50', 5000], ['50', 5000],
    ['0,99', 99], ['1.000', 100000], ['10,005', 1001], ['  7,1 ', 710], ['1.234.567,89', 123456789],
  ])('parse %s -> %i', (input, expected) => {
    expect(parseMoneyToCents(input)).toBe(expected);
  });

  it('rejeita lixo e negativos', () => {
    for (const bad of ['', 'abc', '-5', '1,2,3x', null, undefined, NaN, -1, Infinity]) {
      expect(parseMoneyToCents(bad as never)).toBeNull();
    }
  });

  it('soma sem erro de ponto flutuante', () => {
    expect(sumCents([parseMoneyToCents('0,10')!, parseMoneyToCents('0,20')!])).toBe(30);
  });

  it('formata e converte para campo', () => {
    expect(formatBRL(123456).replace(/\s/g, ' ')).toBe('R$ 1.234,56');
    expect(centsToInput(123456)).toBe('1234,56');
    expect(centsToInput(5)).toBe('0,05');
  });
});

describe('datas e texto', () => {
  it('valida calendário real', () => {
    expect(isValidISODate('2024-02-29')).toBe(true);
    expect(isValidISODate('2025-02-29')).toBe(false);
    expect(isValidISODate('2026-13-01')).toBe(false);
    expect(isValidISODate('26-01-01')).toBe(false);
    expect(addDaysISO('2026-12-31', 1)).toBe('2027-01-01');
  });
  it('sanitiza', () => {
    expect(sanitizeText('  a\u0000b \n c ', 10)).toBe('ab c');
    expect(sanitizeText('x'.repeat(50), 5)).toBe('xxxxx');
    expect(normalizePhone('(11) 91234-5678 ')).toBe('11912345678');
  });
  it('status ativo', () => {
    expect(isBirdActive('Adulto')).toBe(true);
    expect(isBirdActive('Vendido')).toBe(false);
    expect(isBirdActive('baixado')).toBe(false);
  });
});

describe('registerMovement — venda', () => {
  it('registra venda, fecha a ave e guarda snapshot', () => {
    const r = registerMovement([], birds([bird()]), sale({ comprador: { nome: ' Carlos ', contato: '(11) 9999-0000' } }), ctx);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.value.birdPatch).toEqual({ birdId: 'b1', status: 'Vendido' });
    expect(r.value.movement.snapshot.anilha).toBe('A-001');
    expect(r.value.movement.comprador).toEqual({ nome: 'Carlos', contato: '119999000' + '0' });
    expect(r.value.movement.statusPagamento).toBe('pago');
    expect(r.value.movement.dataRecebimento).toBe('2026-10-20');
    expect(r.value.movement.statusAnterior).toBe('Adulto');
  });

  it('IDEMPOTENTE: mesmo ID duas vezes não duplica', () => {
    const first = registerMovement([], birds([bird()]), sale(), ctx);
    if (!first.ok) throw new Error('x');
    const again = registerMovement(first.value.ledger, birds([bird({ status: 'Vendido' })]), sale(), ctx);
    expect(again.ok).toBe(true);
    if (again.ok) {
      expect(again.replay).toBe(true);
      expect(again.value.ledger).toHaveLength(1);
      expect(again.value.birdPatch).toBeNull();
    }
  });

  it('bloqueia 2ª venda da mesma ave com ID diferente (duplo toque / 2 abas)', () => {
    const first = registerMovement([], birds([bird()]), sale(), ctx);
    if (!first.ok) throw new Error('x');
    const second = registerMovement(first.value.ledger, birds([bird()]), sale({ id: 'm2' }), ctx);
    expect(second.ok).toBe(false);
    if (!second.ok) expect(second.code).toBe('ALREADY_CLOSED');
  });

  it('bloqueia ave inexistente, ave já fechada por status, valor zero e valor acima do teto', () => {
    const code = (r: ReturnType<typeof registerMovement>) => (r.ok ? 'OK' : r.code);
    expect(code(registerMovement([], birds([]), sale(), ctx))).toBe('BIRD_NOT_FOUND');
    expect(code(registerMovement([], birds([bird({ status: 'Vendido' })]), sale(), ctx))).toBe('ALREADY_CLOSED');
    expect(code(registerMovement([], birds([bird()]), sale({ valorCentavos: 0 }), ctx))).toBe('INVALID_VALUE');
    expect(code(registerMovement([], birds([bird()]), sale({ valorCentavos: MAX_CENTS + 1 }), ctx))).toBe('INVALID_VALUE');
    expect(code(registerMovement([], birds([bird()]), sale({ valorCentavos: 10.5 }), ctx))).toBe('INVALID_VALUE');
    expect(code(registerMovement([], birds([bird()]), sale({ valorCentavos: -1 }), ctx))).toBe('INVALID_VALUE');
  });

  it('permite valor zero apenas em troca', () => {
    expect(registerMovement([], birds([bird()]), sale({ valorCentavos: 0, pagamento: 'troca' }), ctx).ok).toBe(true);
  });

  it('valida datas e motivos', () => {
    const code = (r: ReturnType<typeof registerMovement>) => (r.ok ? 'OK' : r.code);
    expect(code(registerMovement([], birds([bird()]), sale({ data: '2026-10-28' }), ctx))).toBe('INVALID_DATE');
    expect(code(registerMovement([], birds([bird()]), sale({ data: '2026-10-27' }), ctx))).toBe('OK'); // tolerância de 1 dia
    expect(code(registerMovement([], birds([bird()]), sale({ data: '1999-01-01' }), ctx))).toBe('INVALID_DATE');
    expect(code(registerMovement([], birds([bird()]), sale({ data: '2026-02-30' }), ctx))).toBe('INVALID_DATE');
    expect(code(registerMovement([], birds([bird()]), sale({ motivo: 'morte' }), ctx))).toBe('INVALID_INPUT');
  });

  it('venda pendente não define data de recebimento', () => {
    const r = registerMovement([], birds([bird()]), sale({ statusPagamento: 'pendente' }), ctx);
    if (!r.ok) throw new Error('x');
    expect(r.value.movement.statusPagamento).toBe('pendente');
    expect(r.value.movement.dataRecebimento).toBeUndefined();
  });
});

describe('perdas, saídas e entradas', () => {
  it('perda -> Faleceu; abate -> Abatido; doação -> Baixado', () => {
    const p = registerMovement([], birds([bird()]), { id: 'p', birdId: 'b1', tipo: 'perda', motivo: 'predador', data: '2026-10-25', valorCentavos: 0 }, ctx);
    const a = registerMovement([], birds([bird()]), { id: 'a', birdId: 'b1', tipo: 'saida', motivo: 'abate', data: '2026-10-25', valorCentavos: 0 }, ctx);
    const d = registerMovement([], birds([bird()]), { id: 'd', birdId: 'b1', tipo: 'saida', motivo: 'doacao', data: '2026-10-25', valorCentavos: 0 }, ctx);
    expect(p.ok && p.value.birdPatch?.status).toBe('Faleceu');
    expect(a.ok && a.value.birdPatch?.status).toBe('Abatido');
    expect(d.ok && d.value.birdPatch?.status).toBe('Baixado');
  });

  it('entrada não altera status e não pode duplicar', () => {
    const e1 = registerMovement([], birds([bird()]), { id: 'e1', birdId: 'b1', tipo: 'entrada', motivo: 'compra', data: '2026-09-01', valorCentavos: 8000 }, ctx);
    if (!e1.ok) throw new Error('x');
    expect(e1.value.birdPatch).toBeNull();
    const e2 = registerMovement(e1.value.ledger, birds([bird()]), { id: 'e2', birdId: 'b1', tipo: 'entrada', motivo: 'compra', data: '2026-09-02', valorCentavos: 100 }, ctx);
    expect(e2.ok).toBe(false);
  });
});

describe('estorno e recebimento', () => {
  const setup = () => {
    const r = registerMovement([], birds([bird()]), sale({ statusPagamento: 'pendente' }), ctx);
    if (!r.ok) throw new Error('x');
    return r.value.ledger;
  };

  it('estorna venda, restaura a ave e libera nova venda', () => {
    const ledger = setup();
    const rev = reverseMovement(ledger, { movementId: 'm1', motivo: 'Cliente desistiu' }, ctx);
    expect(rev.ok).toBe(true);
    if (!rev.ok) return;
    expect(rev.value.birdPatch).toEqual({ birdId: 'b1', status: 'Adulto' });
    expect(rev.value.movement.estornado).toBe(true);
    expect(findActiveTerminal(rev.value.ledger, 'b1')).toBeUndefined();
    const again = registerMovement(rev.value.ledger, birds([bird()]), sale({ id: 'm2' }), ctx);
    expect(again.ok).toBe(true);
  });

  it('estorno é idempotente e nunca apaga', () => {
    const ledger = setup();
    const r1 = reverseMovement(ledger, { movementId: 'm1' }, ctx);
    if (!r1.ok) throw new Error('x');
    const r2 = reverseMovement(r1.value.ledger, { movementId: 'm1' }, ctx);
    expect(r2.ok && r2.replay).toBe(true);
    expect(r2.ok && r2.value.ledger).toHaveLength(1);
    expect(reverseMovement(ledger, { movementId: 'zzz' }, ctx).ok).toBe(false);
  });

  it('não estorna entrada com venda ativa', () => {
    const e = registerMovement([], birds([bird()]), { id: 'e1', birdId: 'b1', tipo: 'entrada', motivo: 'compra', data: '2026-09-01', valorCentavos: 100 }, ctx);
    if (!e.ok) throw new Error('x');
    const s = registerMovement(e.value.ledger, birds([bird()]), sale(), ctx);
    if (!s.ok) throw new Error('x');
    const r = reverseMovement(s.value.ledger, { movementId: 'e1' }, ctx);
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.code).toBe('HAS_ACTIVE_EXIT');
  });

  it('marca como recebido (idempotente) e rejeita o que não é venda pendente', () => {
    const ledger = setup();
    const ok = markReceived(ledger, { movementId: 'm1', data: '2026-10-26' }, ctx);
    if (!ok.ok) throw new Error('x');
    expect(ok.value.movement.statusPagamento).toBe('pago');
    const again = markReceived(ok.value.ledger, { movementId: 'm1', data: '2026-10-26' }, ctx);
    expect(again.ok && again.replay).toBe(true);
    expect(markReceived(ledger, { movementId: 'nope', data: '2026-10-26' }, ctx).ok).toBe(false);
  });
});

describe('reconcileLedger', () => {
  const legacySold = bird({ id: 'b9', anilha: 'L-9', status: 'Vendido', valorVenda: '1.250,00', dataVenda: '2026-08-10', compradorNome: 'Ana' });

  it('migra venda legada (valor e data da ave) de forma idempotente', () => {
    const r1 = reconcileLedger([], [legacySold], ctx);
    expect(r1.report.legacyCreated).toBe(1);
    const m = r1.ledger[0];
    expect(m).toMatchObject({ id: 'legacy-b9-venda', tipo: 'venda', valorCentavos: 125000, data: '2026-08-10' });
    expect(m.flags?.legado).toBe(true);
    const r2 = reconcileLedger(r1.ledger, [legacySold], ctx);
    expect(r2.report.legacyCreated).toBe(0);
    expect(r2.ledger).toHaveLength(1);
  });

  it('cria perda/saída legadas conforme o status', () => {
    const r = reconcileLedger([], [bird({ id: 'x', status: 'Faleceu' }), bird({ id: 'y', status: 'Abatido' })], ctx);
    expect(r.ledger.map(m => `${m.tipo}:${m.motivo}`).sort()).toEqual(['perda:morte', 'saida:abate']);
  });

  it('sinaliza duplicados: prefere real sobre legado, depois o mais antigo', () => {
    const legacy: BirdMovement = { id: 'legacy-b1-venda', birdId: 'b1', tipo: 'venda', motivo: 'venda', data: '2026-10-01', valorCentavos: 0, snapshot: { anilha: 'A', nome: '', raca: '', sexo: '' }, flags: { legado: true }, createdAt: 1, updatedAt: 1, deviceId: 'd' };
    const real: BirdMovement = { ...legacy, id: 'real', valorCentavos: 9900, flags: undefined, createdAt: 50, updatedAt: 50 };
    const r = reconcileLedger([legacy, real], [bird({ status: 'Vendido' })], ctx);
    expect(r.report.duplicatesFlagged).toBe(1);
    expect(r.ledger.find(m => m.id === 'legacy-b1-venda')?.flags?.duplicado).toBe(true);
    expect(summarize(r.ledger).receita).toBe(9900);
    expect(summarize(r.ledger).vendasCount).toBe(1);
  });

  it('corrige ave ainda ativa quando existe venda contada (sync de outro aparelho)', () => {
    const r1 = registerMovement([], birds([bird()]), sale(), ctx);
    if (!r1.ok) throw new Error('x');
    const r = reconcileLedger(r1.value.ledger, [bird({ status: 'Adulto' })], ctx);
    expect(r.patches).toEqual([{ birdId: 'b1', status: 'Vendido' }]);
  });

  it('cria entradas legadas só quando pedido', () => {
    expect(reconcileLedger([], [bird({ dataCadastro: '2026-01-05' })], ctx).ledger).toHaveLength(0);
    const r = reconcileLedger([], [bird({ dataCadastro: '2026-01-05' })], ctx, { createLegacyEntries: true });
    expect(r.ledger[0]).toMatchObject({ tipo: 'entrada', data: '2026-01-05', id: 'legacy-b1-entrada' });
  });
});

describe('mergeLedgers', () => {
  it('une por ID e o mais novo vence', () => {
    const base = (id: string, updatedAt: number, valor = 100): BirdMovement => ({ id, birdId: 'b', tipo: 'venda', motivo: 'venda', data: '2026-10-01', valorCentavos: valor, snapshot: { anilha: 'A', nome: '', raca: '', sexo: '' }, createdAt: 1, updatedAt, deviceId: 'd' });
    const merged = mergeLedgers([base('a', 1), base('b', 5, 500)], [base('a', 9, 900), base('b', 2, 200), base('c', 1)]);
    expect(merged).toHaveLength(3);
    expect(merged.find(m => m.id === 'a')?.valorCentavos).toBe(900);
    expect(merged.find(m => m.id === 'b')?.valorCentavos).toBe(500);
  });
});

describe('mergeLedgers — estados protegidos', () => {
  const mk = (over: Partial<BirdMovement> = {}): BirdMovement => ({
    id: 'm1', birdId: 'b1', tipo: 'venda', motivo: 'venda', data: '2026-10-01', valorCentavos: 10000,
    comprador: { nome: 'Ana', contato: '119' }, pagamento: 'pix', statusPagamento: 'pendente',
    snapshot: { anilha: 'A-1', nome: 'Pedro', raca: 'Mura', sexo: 'Macho' },
    createdAt: 1, updatedAt: 100, deviceId: 'd1', ...over,
  });
  const one = (list: BirdMovement[]) => list.find(m => m.id === 'm1')!;

  it('estorno permanece mesmo contra versão antiga e MAIS NOVA sem estorno', () => {
    const rev = mk({ estornado: true, estornoMotivo: 'Desistiu', estornadoEm: '2026-10-05', updatedAt: 100 });
    const stale = mk({ updatedAt: 999 });
    for (const merged of [mergeLedgers([rev], [stale]), mergeLedgers([stale], [rev])]) {
      const m = one(merged);
      expect(m.estornado).toBe(true);
      expect(m.estornoMotivo).toBe('Desistiu');
      expect(m.estornadoEm).toBe('2026-10-05');
      expect(m.flags?.conflito).toBeUndefined();
    }
  });

  it('pagamento confirmado não regride para pendente', () => {
    const paid = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-03', updatedAt: 100 });
    const stale = mk({ statusPagamento: 'pendente', updatedAt: 500 });
    for (const merged of [mergeLedgers([paid], [stale]), mergeLedgers([stale], [paid])]) {
      expect(one(merged).statusPagamento).toBe('pago');
      expect(one(merged).dataRecebimento).toBe('2026-10-03');
    }
  });

  it('venda paga e estornada preserva ambos e sai dos totais', () => {
    const paid = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-03', updatedAt: 100 });
    const rev = mk({ estornado: true, estornoMotivo: 'Erro', estornadoEm: '2026-10-06', statusPagamento: 'pendente', updatedAt: 200 });
    const m = one(mergeLedgers([paid], [rev]));
    expect(m.estornado).toBe(true);
    expect(m.statusPagamento).toBe('pago');
    expect(m.dataRecebimento).toBe('2026-10-03');
    expect(isCounted(m)).toBe(false);
    expect(summarize([m]).receita).toBe(0);
  });

  it('motivo/data de estorno e data de recebimento existentes não são apagados por versão mais nova sem eles', () => {
    const rich = mk({ estornado: true, estornoMotivo: 'X', estornadoEm: '2026-10-05', statusPagamento: 'pago', dataRecebimento: '2026-10-02', updatedAt: 100 });
    const bare = mk({ estornado: true, statusPagamento: 'pago', updatedAt: 300 });
    const m = one(mergeLedgers([rich], [bare]));
    expect(m.estornoMotivo).toBe('X');
    expect(m.estornadoEm).toBe('2026-10-05');
    expect(m.dataRecebimento).toBe('2026-10-02');
  });

  it('preserva comprador, snapshot e demais campos', () => {
    const old = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-02', observacao: 'obs', updatedAt: 100 });
    const newer = mk({ comprador: undefined, estornado: true, updatedAt: 200 });
    const m = one(mergeLedgers([old], [newer]));
    expect(m.comprador).toEqual({ nome: 'Ana', contato: '119' });
    expect(m.snapshot.anilha).toBe('A-1');
    expect(m.birdId).toBe('b1');
    expect(m.valorCentavos).toBe(10000);
    expect(m.pagamento).toBe('pix');
  });

  it('valores divergentes sem critério (mesmo updatedAt) sinalizam conflito e não ordenam por serverRevision', () => {
    const a = mk({ valorCentavos: 10000, updatedAt: 100, serverRevision: 9 });
    const b = mk({ valorCentavos: 20000, updatedAt: 100, serverRevision: 1 });
    const m = one(mergeLedgers([a], [b]));
    expect(m.flags?.conflito).toBe(true);
    expect(m.serverRevision).toBe(9); // não foi usada para desempatar: vence a versão já presente
    expect(isCounted(m)).toBe(false);
  });

  it('diferença de updatedAt mantém o comportamento anterior (mais novo vence, sem conflito)', () => {
    const m = one(mergeLedgers([mk({ valorCentavos: 100, updatedAt: 1 })], [mk({ valorCentavos: 900, updatedAt: 9 })]));
    expect(m.valorCentavos).toBe(900);
    expect(m.flags?.conflito).toBeUndefined();
  });

  it('repetir o merge não desfaz estados protegidos', () => {
    const rev = mk({ estornado: true, estornoMotivo: 'Z', estornadoEm: '2026-10-05', statusPagamento: 'pago', dataRecebimento: '2026-10-02', updatedAt: 100 });
    const stale = mk({ updatedAt: 800 });
    let acc = mergeLedgers([rev], [stale]);
    for (let i = 0; i < 3; i++) acc = mergeLedgers(acc, [stale]);
    acc = mergeLedgers([stale], acc);
    const m = one(acc);
    expect(m.estornado).toBe(true);
    expect(m.estornoMotivo).toBe('Z');
    expect(m.estornadoEm).toBe('2026-10-05');
    expect(m.statusPagamento).toBe('pago');
    expect(m.dataRecebimento).toBe('2026-10-02');
    expect(acc).toHaveLength(1);
  });

  it('preserva duplicado e legado mesmo quando aparecem em versoes diferentes e em ambas as ordens', () => {
    const a = mk({ flags: { legado: true }, updatedAt: 100 });
    const b = mk({ flags: { duplicado: true }, updatedAt: 200 });

    const m1 = one(mergeLedgers([a], [b]));
    expect(m1.flags?.legado).toBe(true);
    expect(m1.flags?.duplicado).toBe(true);

    const m2 = one(mergeLedgers([b], [a]));
    expect(m2.flags?.legado).toBe(true);
    expect(m2.flags?.duplicado).toBe(true);
  });

  it('duas versoes pagas com datas de recebimento diferentes sinalizam divergencia sem retirar receita', () => {
    const p1 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-05', updatedAt: 100 });
    const p2 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-08', updatedAt: 200 });

    for (const merged of [mergeLedgers([p1], [p2]), mergeLedgers([p2], [p1])]) {
      const m = one(merged);
      expect(m.statusPagamento).toBe('pago');
      expect(m.dataRecebimento).toBe('2026-10-08');
      expect(m.dataRecebimentoAlt).toEqual(['2026-10-05']);
      expect(m.flags?.divergenciaDataRecebimento).toBe(true);
      expect(m.flags?.conflito).toBeUndefined(); // NAO marca conflito fatal
      expect(isCounted(m)).toBe(true); // NAO provoca perda de receita
      expect(summarize([m]).receita).toBe(10000); // Faturamento preservado
    }
  });

  it('merge com horarios iguais em ambas as ordens preserva campos existentes', () => {
    const a = mk({ comprador: { nome: 'Joao', contato: '11' }, observacao: 'nota A', updatedAt: 100 });
    const b = mk({ comprador: undefined, observacao: undefined, statusAnterior: 'Adulto', updatedAt: 100 });

    const m1 = one(mergeLedgers([a], [b]));
    expect(m1.comprador).toEqual({ nome: 'Joao', contato: '11' });
    expect(m1.observacao).toBe('nota A');
    expect(m1.statusAnterior).toBe('Adulto');

    const m2 = one(mergeLedgers([b], [a]));
    expect(m2.comprador).toEqual({ nome: 'Joao', contato: '11' });
    expect(m2.observacao).toBe('nota A');
    expect(m2.statusAnterior).toBe('Adulto');
  });

  it('preserva cumulativamente tres motivos de estorno distintos em estornoMotivosAlt', () => {
    const v1 = mk({ estornado: true, estornoMotivo: 'Motivo A', updatedAt: 100 });
    const v2 = mk({ estornado: true, estornoMotivo: 'Motivo B', updatedAt: 200 });
    const v3 = mk({ estornado: true, estornoMotivo: 'Motivo C', updatedAt: 300 });

    const m = one(mergeLedgers(mergeLedgers([v1], [v2]), [v3]));
    expect(m.estornado).toBe(true);
    expect(m.estornoMotivo).toBe('Motivo C'); // Vence a mais recente
    expect(m.estornoMotivosAlt).toEqual(['Motivo A', 'Motivo B']);
    expect(m.flags?.conflito).toBe(true);
  });

  it('preserva cumulativamente tres datas de estorno distintas em estornadoEmAlt', () => {
    const v1 = mk({ estornado: true, estornadoEm: '2026-10-01', updatedAt: 100 });
    const v2 = mk({ estornado: true, estornadoEm: '2026-10-02', updatedAt: 200 });
    const v3 = mk({ estornado: true, estornadoEm: '2026-10-03', updatedAt: 300 });

    const m = one(mergeLedgers(mergeLedgers([v1], [v2]), [v3]));
    expect(m.estornado).toBe(true);
    expect(m.estornadoEm).toBe('2026-10-03');
    expect(m.estornadoEmAlt).toEqual(['2026-10-01', '2026-10-02']);
    expect(m.flags?.conflito).toBe(true);
  });

  it('faz a uniao acumulativa de alternativas ja existentes em ambos os lados', () => {
    const a = mk({
      estornado: true,
      estornoMotivo: 'M1',
      estornoMotivosAlt: ['M2'],
      estornadoEm: '2026-10-01',
      estornadoEmAlt: ['2026-10-02'],
      snapshotAlt: { nome: ['Nome Antigo'] },
      updatedAt: 100,
    });
    const b = mk({
      estornado: true,
      estornoMotivo: 'M3',
      estornoMotivosAlt: ['M2', 'M4'],
      estornadoEm: '2026-10-03',
      estornadoEmAlt: ['2026-10-01'],
      snapshot: { anilha: 'A-1', nome: 'Nome B', raca: 'Mura', sexo: 'Macho' },
      snapshotAlt: { nome: ['Nome Mais Antigo'] },
      updatedAt: 200,
    });

    const m = one(mergeLedgers([a], [b]));
    expect(m.estornoMotivo).toBe('M3');
    expect(m.estornoMotivosAlt).toEqual(['M1', 'M2', 'M4']);
    expect(m.estornadoEm).toBe('2026-10-03');
    expect(m.estornadoEmAlt).toEqual(['2026-10-01', '2026-10-02']);
    expect(m.snapshot.nome).toBe('Nome B');
    expect(m.snapshotAlt?.nome).toEqual(['Nome Antigo', 'Nome Mais Antigo', 'Pedro']);
  });

  it('preserva os textos originais exatamente sem aplicar trim nos dados gravados', () => {
    const a = mk({ estornado: true, estornoMotivo: '  Motivo com espacos  ', updatedAt: 100 });
    const b = mk({ estornado: true, estornoMotivo: 'Outro Motivo', updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.estornoMotivo).toBe('Outro Motivo');
    expect(m.estornoMotivosAlt).toEqual(['  Motivo com espacos  ']);
  });

  it('preserva tres ou mais variantes de snapshot em snapshotAlt', () => {
    const v1 = mk({ snapshot: { anilha: 'BR-1', nome: 'Galo Alpha', raca: 'Mura', sexo: 'Macho' }, updatedAt: 100 });
    const v2 = mk({ snapshot: { anilha: 'BR-2', nome: 'Galo Beta', raca: 'Shamo', sexo: 'Macho' }, updatedAt: 200 });
    const v3 = mk({ snapshot: { anilha: 'BR-3', nome: 'Galo Gamma', raca: 'Combatente', sexo: 'Macho' }, updatedAt: 300 });

    const m = one(mergeLedgers(mergeLedgers([v1], [v2]), [v3]));
    expect(m.snapshot.anilha).toBe('BR-3');
    expect(m.snapshot.nome).toBe('Galo Gamma');
    expect(m.snapshot.raca).toBe('Combatente');
    expect(m.snapshotAlt?.anilha).toEqual(['BR-1', 'BR-2']);
    expect(m.snapshotAlt?.nome).toEqual(['Galo Alpha', 'Galo Beta']);
    expect(m.snapshotAlt?.raca).toEqual(['Mura', 'Shamo']);
    expect(m.snapshotAlt?.sexo).toBeUndefined(); // Sexo era igual ('Macho'), sem divergencia
    expect(m.flags?.divergenciaSnapshot).toBe(true);
    expect(isCounted(m)).toBe(true);
  });

  it('realiza heranca seletiva campo a campo quando campos estao vazios', () => {
    const winner = mk({
      snapshot: { anilha: 'A-10', nome: '', raca: '', sexo: '' },
      updatedAt: 200,
    });
    const loser = mk({
      snapshot: { anilha: 'A-10', nome: 'Galo Herdeiro', raca: 'Mura', sexo: 'Femea' },
      updatedAt: 100,
    });

    const m = one(mergeLedgers([winner], [loser]));
    expect(m.snapshot.anilha).toBe('A-10');
    expect(m.snapshot.nome).toBe('Galo Herdeiro');
    expect(m.snapshot.raca).toBe('Mura');
    expect(m.snapshot.sexo).toBe('Femea');
    expect(m.snapshotAlt).toBeUndefined();
    expect(m.flags?.divergenciaSnapshot).toBeFalsy();
  });

  it('permutaçoes de tres versoes convergem os conjuntos de alternativas', () => {
    const v1 = mk({ estornado: true, estornoMotivo: 'Razao 1', updatedAt: 100 });
    const v2 = mk({ estornado: true, estornoMotivo: 'Razao 2', updatedAt: 200 });
    const v3 = mk({ estornado: true, estornoMotivo: 'Razao 3', updatedAt: 300 });

    const m12_3 = one(mergeLedgers(mergeLedgers([v1], [v2]), [v3]));
    const m31_2 = one(mergeLedgers(mergeLedgers([v3], [v1]), [v2]));
    const m23_1 = one(mergeLedgers(mergeLedgers([v2], [v3]), [v1]));

    for (const m of [m12_3, m31_2, m23_1]) {
      expect(m.estornoMotivo).toBe('Razao 3');
      expect(m.estornoMotivosAlt).toEqual(['Razao 1', 'Razao 2']);
      expect(m.flags?.conflito).toBe(true);
    }
  });

  it('idempotencia: repetiçoes sucessivas de merge nao multiplicam alternativas', () => {
    const a = mk({ estornado: true, estornoMotivo: 'M1', updatedAt: 100 });
    const b = mk({ estornado: true, estornoMotivo: 'M2', updatedAt: 200 });

    let acc = mergeLedgers([a], [b]);
    for (let i = 0; i < 5; i++) {
      acc = mergeLedgers(acc, [a]);
      acc = mergeLedgers(acc, [b]);
    }
    const m = one(acc);
    expect(m.estornoMotivo).toBe('M2');
    expect(m.estornoMotivosAlt).toEqual(['M1']);
    expect(acc).toHaveLength(1);
  });

  it('preserva faturamento e isCounted mesmo com multiplas divergencias de snapshot', () => {
    const a = mk({ snapshot: { anilha: 'A1', nome: 'Galo A', raca: 'Mura', sexo: 'Macho' }, updatedAt: 100 });
    const b = mk({ snapshot: { anilha: 'A2', nome: 'Galo B', raca: 'Shamo', sexo: 'Femea' }, updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.flags?.divergenciaSnapshot).toBe(true);
    expect(m.flags?.conflito).toBeUndefined();
    expect(isCounted(m)).toBe(true);
    expect(summarize([m]).receita).toBe(10000);
  });

  it('movimentos nao estornados nao alteram nem preenchem indevidamente campos de estorno', () => {
    const a = mk({ estornado: false, updatedAt: 100 });
    const b = mk({ estornado: undefined, updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.estornado).toBeFalsy();
    expect(m.estornoMotivo).toBeUndefined();
    expect(m.estornoMotivosAlt).toBeUndefined();
    expect(m.estornadoEm).toBeUndefined();
    expect(m.estornadoEmAlt).toBeUndefined();
  });

  it('coleçoes com apenas um valor ou motivos iguais nao geram conflito nem alternativas', () => {
    const a = mk({ estornado: true, estornoMotivo: 'Mesmo Motivo', estornadoEm: '2026-10-10', updatedAt: 100 });
    const b = mk({ estornado: true, estornoMotivo: 'Mesmo Motivo', estornadoEm: '2026-10-10', updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.estornado).toBe(true);
    expect(m.estornoMotivo).toBe('Mesmo Motivo');
    expect(m.estornoMotivosAlt).toBeUndefined();
    expect(m.estornadoEm).toBe('2026-10-10');
    expect(m.estornadoEmAlt).toBeUndefined();
    expect(m.flags?.conflito).toBeUndefined();
  });

  it('preserva campos complementares do snapshot (imagem, valorVenda, valorEstimado, vitrinePrice)', () => {
    const winner = mk({
      snapshot: { anilha: 'A-1', nome: 'N', raca: 'R', sexo: 'S', valorVenda: 5000 },
      updatedAt: 200,
    });
    const loser = mk({
      snapshot: {
        anilha: 'A-1',
        nome: 'N',
        raca: 'R',
        sexo: 'S',
        imagem: 'foto.jpg',
        valorEstimado: 3000,
        vitrinePrice: '4000',
      },
      updatedAt: 100,
    });

    const m = one(mergeLedgers([winner], [loser]));
    expect(m.snapshot.imagem).toBe('foto.jpg');
    expect(m.snapshot.valorVenda).toBe(5000);
    expect(m.snapshot.valorEstimado).toBe(3000);
    expect(m.snapshot.vitrinePrice).toBe('4000');
  });

  it('preserva uniao acumulativa de todas as flags booleanas via OR', () => {
    const a = mk({ flags: { legado: true, divergenciaDataRecebimento: true }, updatedAt: 100 });
    const b = mk({ flags: { duplicado: true }, updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.flags?.legado).toBe(true);
    expect(m.flags?.duplicado).toBe(true);
    expect(m.flags?.divergenciaDataRecebimento).toBe(true);
  });

  it('preserva cumulativamente tres ou mais datas de recebimento distintas em dataRecebimentoAlt', () => {
    const v1 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-01', updatedAt: 100 });
    const v2 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-02', updatedAt: 200 });
    const v3 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-03', updatedAt: 300 });

    const m = one(mergeLedgers(mergeLedgers([v1], [v2]), [v3]));
    expect(m.statusPagamento).toBe('pago');
    expect(m.dataRecebimento).toBe('2026-10-03');
    expect(m.dataRecebimentoAlt).toEqual(['2026-10-01', '2026-10-02']);
    expect(m.flags?.divergenciaDataRecebimento).toBe(true);
  });

  it('faz a uniao acumulativa de dataRecebimentoAlt preexistente em ambos os lados', () => {
    const a = mk({
      statusPagamento: 'pago',
      dataRecebimento: '2026-10-01',
      dataRecebimentoAlt: ['2026-10-02'],
      updatedAt: 100,
    });
    const b = mk({
      statusPagamento: 'pago',
      dataRecebimento: '2026-10-04',
      dataRecebimentoAlt: ['2026-10-02', '2026-10-03'],
      updatedAt: 200,
    });

    const m = one(mergeLedgers([a], [b]));
    expect(m.dataRecebimento).toBe('2026-10-04');
    expect(m.dataRecebimentoAlt).toEqual(['2026-10-01', '2026-10-02', '2026-10-03']);
    expect(m.flags?.divergenciaDataRecebimento).toBe(true);
  });

  it('versao vencedora pendente nao anula nem substitui a data de versao perdedora paga', () => {
    const pendingWinner = mk({
      statusPagamento: 'pendente',
      dataRecebimento: '2026-10-99', // data espuria em versao pendente
      dataRecebimentoAlt: ['2026-10-88'],
      updatedAt: 200,
    });
    const paidLoser = mk({
      statusPagamento: 'pago',
      dataRecebimento: '2026-10-05',
      updatedAt: 100,
    });

    const m = one(mergeLedgers([pendingWinner], [paidLoser]));
    expect(m.statusPagamento).toBe('pago'); // Absorve pagamento
    expect(m.dataRecebimento).toBe('2026-10-05'); // Data da versao PAGA e eleita principal
    expect(m.dataRecebimentoAlt).toBeUndefined(); // Dados de versao pendente sao ignorados
    expect(m.flags?.divergenciaDataRecebimento).toBeFalsy();
  });

  it('versao pendente com data preenchida mas sem confirmacao de pagamento e ignorada', () => {
    const a = mk({ statusPagamento: 'pendente', dataRecebimento: '2026-10-01', updatedAt: 100 });
    const b = mk({ statusPagamento: 'pendente', dataRecebimento: '2026-10-02', updatedAt: 200 });

    const m = one(mergeLedgers([a], [b]));
    expect(m.statusPagamento).toBe('pendente');
    expect(m.dataRecebimento).toBeUndefined();
    expect(m.dataRecebimentoAlt).toBeUndefined();
    expect(m.flags?.divergenciaDataRecebimento).toBeFalsy();
  });

  it('duas versoes pagas com a mesma data nao geram divergencia nem preenchem dataRecebimentoAlt', () => {
    const p1 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-05', updatedAt: 100 });
    const p2 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-05', updatedAt: 200 });

    const m = one(mergeLedgers([p1], [p2]));
    expect(m.dataRecebimento).toBe('2026-10-05');
    expect(m.dataRecebimentoAlt).toBeUndefined();
    expect(m.flags?.divergenciaDataRecebimento).toBeFalsy();
  });

  it('merge repetido com divergencia de data de recebimento e estritamente idempotente', () => {
    const p1 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-05', updatedAt: 100 });
    const p2 = mk({ statusPagamento: 'pago', dataRecebimento: '2026-10-08', updatedAt: 200 });

    let acc = mergeLedgers([p1], [p2]);
    for (let i = 0; i < 5; i++) {
      acc = mergeLedgers(acc, [p1]);
      acc = mergeLedgers(acc, [p2]);
    }
    const m = one(acc);
    expect(m.dataRecebimento).toBe('2026-10-08');
    expect(m.dataRecebimentoAlt).toEqual(['2026-10-05']);
    expect(acc).toHaveLength(1);
  });
});

describe('aggregate', () => {
  const build = () => {
    let ledger: BirdMovement[] = [];
    const list = [bird({ id: 'b1' }), bird({ id: 'b2', anilha: 'A-002' }), bird({ id: 'b3', anilha: 'A-003' }), bird({ id: 'b4', anilha: 'A-004' })];
    const apply = (input: NewMovementInput) => {
      const r = registerMovement(ledger, birds(list), input, ctx);
      if (!r.ok) throw new Error(r.error);
      ledger = r.value.ledger;
    };
    apply({ id: 'e1', birdId: 'b1', tipo: 'entrada', motivo: 'compra', data: '2026-09-01', valorCentavos: 4000 });
    apply({ id: 's1', birdId: 'b1', tipo: 'venda', motivo: 'venda', data: '2026-10-10', valorCentavos: 15000 });
    apply({ id: 's2', birdId: 'b2', tipo: 'venda', motivo: 'venda', data: '2026-10-12', valorCentavos: 10000, statusPagamento: 'pendente' });
    apply({ id: 'p1', birdId: 'b3', tipo: 'perda', motivo: 'doenca', data: '2026-10-05', valorCentavos: 2500 });
    apply({ id: 's3', birdId: 'b4', tipo: 'venda', motivo: 'venda', data: '2026-07-01', valorCentavos: 7000 });
    return ledger;
  };

  it('resume receita, recebido, a receber, lucro e perdas', () => {
    const s = summarize(build(), rangeForPeriod('mes', '2026-10-26'));
    expect(s).toMatchObject({ receita: 25000, recebido: 15000, aReceber: 10000, vendasCount: 2, ticketMedio: 12500, perdasCount: 1, perdasValor: 2500 });
    expect(s.custoVendidas).toBe(4000);
    expect(s.lucro).toBe(21000);
    expect(s.vendasSemCusto).toBe(1);
  });

  it('estorno remove do total', () => {
    const ledger = build();
    const rev = reverseMovement(ledger, { movementId: 's1' }, ctx);
    if (!rev.ok) throw new Error('x');
    expect(summarize(rev.value.ledger, rangeForPeriod('mes', '2026-10-26')).receita).toBe(10000);
  });

  it('série mensal e período', () => {
    const series = monthlySeries(build(), '2026-10-26', 4);
    expect(series.map(p => p.key)).toEqual(['2026-07', '2026-08', '2026-09', '2026-10']);
    expect(series[0].receita).toBe(7000);
    expect(series[3].receita).toBe(25000);
    expect(rangeForPeriod('30d', '2026-10-26')).toEqual({ from: '2026-09-27', to: '2026-10-26' });
    expect(rangeForPeriod('ano', '2026-10-26').from).toBe('2026-01-01');
    expect(rangeForPeriod('hoje', '2026-10-26')).toEqual({ from: '2026-10-26', to: '2026-10-26' });
    expect(rangeForPeriod('7d', '2026-10-26')).toEqual({ from: '2026-10-20', to: '2026-10-26' });
    expect(rangeForPeriod('custom', '2026-10-26', { from: '2026-10-01', to: '2026-10-05' })).toEqual({ from: '2026-10-01', to: '2026-10-05' });
  });

  it('a receber e filtros', () => {
    const ledger = build();
    expect(pendingReceivables(ledger).map(m => m.id)).toEqual(['s2']);
    expect(filterHistory(ledger, { tipos: ['perda'] }).map(m => m.id)).toEqual(['p1']);
    expect(filterHistory(ledger, { query: 'a-002' }).map(m => m.id)).toEqual(['s2']);
    expect(filterHistory(ledger)[0].id).toBe('s2'); // mais recente primeiro
  });
});

describe('ajudantes inteligentes de venda e entrada', () => {
  it('sanitizeMoneyInput normaliza vírgulas e bloqueia lixo', () => {
    expect(sanitizeMoneyInput('150.50')).toBe('150,50');
    expect(sanitizeMoneyInput('150,50,90')).toBe('150,50');
    expect(sanitizeMoneyInput('abc150,99xyz')).toBe('150,99');
    expect(sanitizeMoneyInput('150,999')).toBe('150,99');
  });

  it('formatMoneyOnBlur completa centavos', () => {
    expect(formatMoneyOnBlur('150')).toBe('150,00');
    expect(formatMoneyOnBlur('150,5')).toBe('150,50');
    expect(formatMoneyOnBlur('0,5')).toBe('0,50');
    expect(formatMoneyOnBlur('')).toBe('');
  });

  it('getBirdPredefinedPrice extrai preço cadastrado', () => {
    expect(getBirdPredefinedPrice({ valorEstimado: 250 })).toBe('250,00');
    expect(getBirdPredefinedPrice({ valorEstimado: '180.5' })).toBe('180,50');
    expect(getBirdPredefinedPrice({ vitrinePrice: 'R$ 300,00' })).toBe('300,00');
    expect(getBirdPredefinedPrice({})).toBe('');
  });

  it('formatPhoneDigits aceita somente números e formata telefone', () => {
    expect(formatPhoneDigits('11987654321')).toBe('(11) 98765-4321');
    expect(formatPhoneDigits('abc11xyz987654321')).toBe('(11) 98765-4321');
    expect(formatPhoneDigits('1133334444')).toBe('(11) 3333-4444');
    expect(formatPhoneDigits('11')).toBe('(11');
    expect(formatPhoneDigits('')).toBe('');
  });
});

describe('CSV seguro', () => {
  it('neutraliza fórmulas e escapa separador/aspas', () => {
    expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    expect(csvCell('+5511')).toBe("'+5511");
    expect(csvCell('a;b')).toBe('"a;b"');
    expect(csvCell('normal')).toBe('normal');
    expect(csvCell(null)).toBe('');
  });
  it('gera cabeçalho e linhas com vírgula decimal', () => {
    const r = registerMovement([], birds([bird()]), sale({ valorCentavos: 123456, comprador: { nome: '=cmd' } }), ctx);
    if (!r.ok) throw new Error('x');
    const csv = movementsToCSV(r.value.ledger);
    const [head, line] = csv.split('\r\n');
    expect(head.startsWith('Data;Tipo;Motivo')).toBe(true);
    expect(line).toContain('1234,56');
    expect(line).toContain("'=cmd");
    expect(line.startsWith('20/10/2026;Venda;Venda;A-001')).toBe(true);
  });
});

describe('sincronização, ontem e visibilidade do gráfico', () => {
  it('destaca Ontem e Hoje no gráfico dinâmico em 7d e hoje', () => {
    const today = '2026-10-27';
    const yesterday = '2026-10-26';
    const testLedger: BirdMovement[] = [
      {
        id: 'sale-yesterday',
        birdId: 'b1',
        tipo: 'venda',
        motivo: 'venda',
        data: yesterday,
        valorCentavos: 15000,
        snapshot: { anilha: 'BR-01', nome: 'Galo 1', raca: 'Mura', sexo: 'Macho' },
        createdAt: 1000,
        updatedAt: 1000,
        deviceId: 'test'
      },
      {
        id: 'sale-today',
        birdId: 'b2',
        tipo: 'venda',
        motivo: 'venda',
        data: today,
        valorCentavos: 25000,
        snapshot: { anilha: 'BR-02', nome: 'Galo 2', raca: 'Mura', sexo: 'Macho' },
        createdAt: 2000,
        updatedAt: 2000,
        deviceId: 'test'
      }
    ];

    const chart7d = buildDynamicChartSeries(testLedger, '7d', today);
    const barOntem = chart7d.bars.find(b => b.key === yesterday);
    const barHoje = chart7d.bars.find(b => b.key === today);

    expect(barOntem).toBeDefined();
    expect(barOntem?.label).toBe('Ontem');
    expect(barOntem?.receita).toBe(15000);

    expect(barHoje).toBeDefined();
    expect(barHoje?.label).toBe('Hoje');
    expect(barHoje?.receita).toBe(25000);
    expect(barHoje?.isHighlight).toBe(true);

    // Em 'tudo', se histórico for recente, deve exibir barras diárias para ver ontem e hoje
    const chartTudo = buildDynamicChartSeries(testLedger, 'tudo', today);
    expect(chartTudo.bars.some(b => b.key === yesterday && b.receita === 15000)).toBe(true);
    expect(chartTudo.totalReceita).toBe(40000);
  });

  it('reconcileLedger preserva venda com valor real sobre entrada zerada', () => {
    const today = '2026-10-27';
    const testBirds: BirdLike[] = [
      { id: 'b1', anilha: 'BR-01', status: 'Vendido', valorVenda: 150 }
    ];
    // Simula duplicidade: um registro legado gerado sem preço (0) e uma venda real registrada com R$ 150
    const conflictingLedger: BirdMovement[] = [
      {
        id: 'legacy-b1-venda',
        birdId: 'b1',
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-26',
        valorCentavos: 0,
        snapshot: { anilha: 'BR-01', nome: '', raca: '', sexo: '' },
        flags: { legado: true },
        createdAt: 100,
        updatedAt: 100,
        deviceId: 'test'
      },
      {
        id: 'real-sale-b1',
        birdId: 'b1',
        tipo: 'venda',
        motivo: 'venda',
        data: '2026-10-26',
        valorCentavos: 15000,
        snapshot: { anilha: 'BR-01', nome: '', raca: '', sexo: '' },
        createdAt: 200,
        updatedAt: 200,
        deviceId: 'test'
      }
    ];

    const res = reconcileLedger(conflictingLedger, testBirds, { today, now: Date.now(), deviceId: 'test' });
    const realSale = res.ledger.find(m => m.id === 'real-sale-b1');
    const legacySale = res.ledger.find(m => m.id === 'legacy-b1-venda');

    // A venda real COM VALOR deve permanecer ativa (NÃO duplicada)
    expect(realSale?.flags?.duplicado).toBeFalsy();
    // A venda zerada é a que deve ser descartada como duplicado
    expect(legacySale?.flags?.duplicado).toBe(true);

    const s = summarize(res.ledger, rangeForPeriod('tudo', today));
    expect(s.receita).toBe(15000);
  });

  it('normalizeDateToISO aceita padrão brasileiro DD/MM/YYYY e ISO timestamp', () => {
    expect(normalizeDateToISO('26/10/2026')).toBe('2026-10-26');
    expect(normalizeDateToISO('05-08-2026')).toBe('2026-08-05');
    expect(normalizeDateToISO('2026-10-27T14:30:00.000Z')).toBe('2026-10-27');
    expect(normalizeDateToISO('2026-10-27')).toBe('2026-10-27');
  });

  it('persiste e restaura valorEstimado, valorVenda e comprador na nuvem mesmo fora da vitrine', () => {
    const serialized = formatBirdObservacoesWithVitrine(
      'Ave campeã de genética',
      false,
      '',
      'Disponível',
      {
        valorEstimado: 1500,
        valorVenda: 1800,
        dataVenda: '2026-10-27',
        compradorNome: 'Carlos Silva',
        compradorContato: '(11) 99999-8888'
      }
    );
    expect(serialized).toContain('[[VITRINE:');
    const parsed = parseBirdVitrine(serialized);
    expect(parsed.cleanObservacoes).toBe('Ave campeã de genética');
    expect(parsed.inVitrine).toBe(false);
    expect(parsed.valorEstimado).toBe(1500);
    expect(parsed.valorVenda).toBe(1800);
    expect(parsed.dataVenda).toBe('2026-10-27');
    expect(parsed.compradorNome).toBe('Carlos Silva');
    expect(parsed.compradorContato).toBe('(11) 99999-8888');
  });

  it('não adiciona tag VITRINE quando fora da vitrine e sem metadados financeiros', () => {
    const plain = formatBirdObservacoesWithVitrine('Apenas observação simples', false);
    expect(plain).toBe('Apenas observação simples');
  });
});
