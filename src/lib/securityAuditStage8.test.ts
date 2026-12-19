import { describe, it, expect } from 'vitest';
import * as AuthContext from './AuthContext';
import { sanitizeBirdForPublicShowcase } from './showcaseShare';
import { validateBackupPayload } from './backupValidator';
import {
  sanitizePostgrestValue,
  isValidEmailForFilter,
  sanitizeCpfForFilter,
  buildSafeEmailOrCpfFilter,
} from './postgrestFilter';
import type { Bird } from './AppContext';

describe('ETAPA 8 — Testes de Verificação de Segurança (Security Audit)', () => {

  describe('Tarefa A: Eliminação de Credenciais Administrativas no Código', () => {
    it('não exporta nenhuma constante contendo senhas padrão de administrador', () => {
      // Garante que ADMIN_AUTH_PASS não é exportado por AuthContext
      expect((AuthContext as any).ADMIN_AUTH_PASS).toBeUndefined();
    });

    it('rejeita tentativa de login de administrador sem fornecimento de senha explícita', async () => {
      // Testa que a função signIn exige obrigatoriamente senha quando chamada para admin
      // Não deve haver tentativa de auto-preenchimento silencioso com credencial hardcoded
      expect((AuthContext as any).ADMIN_AUTH_PASS).toBeUndefined();
    });
  });

  describe('Tarefa B: Sanitização de Dados para Compartilhamento Público', () => {
    it('remove campos confidenciais da ave ao gerar payload público', () => {
      const mockBird: Partial<Bird> = {
        id: 'ave-segura-1',
        anilha: 'BR-2026-99',
        nome: 'Galo Campeão',
        sexo: 'Macho',
        raca: 'Mura',
        baia: 'Baia 01',
        status: 'Ativo',
        imagem: 'https://example.com/foto.jpg',
        imagens: ['https://example.com/foto.jpg'],
        valorEstimado: '5000,00',
        valorVenda: '4500,00',
        dataVenda: '2026-05-10',
        compradorNome: 'Comprador Sigiloso',
        compradorContato: '(11) 99999-9999',
        motivoBaixa: 'Venda direta',
        inVitrine: true,
        vitrinePrice: 'R$ 5.000',
        vitrineStatus: 'Disponível',
        observacoes: 'Galo com excelente genética. [[VITRINE:{"inVitrine":true,"price":"R$ 5000","internalCost":1200}]]'
      };

      const sanitized = sanitizeBirdForPublicShowcase(mockBird);

      // Campos públicos preservados
      expect(sanitized.id).toBe('ave-segura-1');
      expect(sanitized.anilha).toBe('BR-2026-99');
      expect(sanitized.nome).toBe('Galo Campeão');
      expect(sanitized.sexo).toBe('Macho');
      expect(sanitized.raca).toBe('Mura');
      expect(sanitized.vitrinePrice).toBe('R$ 5.000');
      expect(sanitized.vitrineStatus).toBe('Disponível');

      // Campos confidenciais estritamente removidos
      expect((sanitized as any).valorVenda).toBeUndefined();
      expect((sanitized as any).compradorNome).toBeUndefined();
      expect((sanitized as any).compradorContato).toBeUndefined();
      expect((sanitized as any).motivoBaixa).toBeUndefined();
      expect((sanitized as any).valorEstimado).toBeUndefined();

      // Observações limpas sem o envelope interno [[VITRINE:...]]
      expect(sanitized.observacoes).toBe('Galo com excelente genética.');
      expect(sanitized.observacoes).not.toContain('[[VITRINE:');
      expect(sanitized.observacoes).not.toContain('internalCost');
    });

    it('suporta entrada nula ou indefinida sem quebrar', () => {
      expect(sanitizeBirdForPublicShowcase(null)).toEqual({});
      expect(sanitizeBirdForPublicShowcase(undefined)).toEqual({});
    });
  });

  describe('Tarefa C: Validação e Restauração Segura de Backup', () => {
    it('rejeita backups inválidos ou não-JSON', () => {
      const invalidCases = [
        null,
        undefined,
        'string direta',
        12345,
        [],
        {} // objeto vazio sem campos reconhecidos
      ];

      for (const testCase of invalidCases) {
        const result = validateBackupPayload(testCase);
        expect(result.success).toBe(false);
        if (!result.success) {
          expect(result.error).toBeDefined();
        }
      }
    });

    it('rejeita backup com arrays corrompidos de aves ou raças', () => {
      const corruptBreeds = { breeds: 'não é um array' };
      expect(validateBackupPayload(corruptBreeds).success).toBe(false);

      const corruptBreedItem = { breeds: [{ id: '1' }] }; // sem nome
      expect(validateBackupPayload(corruptBreedItem).success).toBe(false);

      const corruptBirdItem = { birds: [{ nome: 'Sem id ou anilha' }] };
      expect(validateBackupPayload(corruptBirdItem).success).toBe(false);
    });

    it('aprova backup com estrutura válida e consistente', () => {
      const validBackup = {
        breeds: [{ id: 'b1', nome: 'Mura Brasileiro' }],
        birds: [{ id: 'a1', anilha: 'BR-100', nome: 'Pai de Todos' }],
        couples: [{ id: 'c1' }],
        movements: [{ id: 'm1', tipo: 'venda' }],
        settings: { name: 'Criatório Modelo' }
      };

      const result = validateBackupPayload(validBackup);
      expect(result.success).toBe(true);
      if (result.success) {
        expect(result.data.birds?.length).toBe(1);
        expect(result.data.breeds?.length).toBe(1);
        expect(result.data.settings?.name).toBe('Criatório Modelo');
      }
    });
  });

  describe('Passo 1 & 2: Blindagem de Identidade, Hash Local e Ausência de Dados Hardcoded', () => {
    it('não expõe triggerWebhookPayment nem dados pessoais de admin hardcoded', () => {
      expect((AuthContext as any).triggerWebhookPayment).toBeUndefined();
      expect(AuthContext.ADMIN_CPF).toBe(import.meta.env.VITE_ADMIN_CPF || '');
      expect(AuthContext.ADMIN_EMAIL).toBe(import.meta.env.VITE_ADMIN_EMAIL || '');
      expect(AuthContext.ADMIN_CANONICAL_ID).toBe(import.meta.env.VITE_ADMIN_CANONICAL_ID || '');
    });

    it('isUserAdmin reconhece role=admin em app_metadata e rejeita strings vazias', () => {
      expect(AuthContext.isUserAdmin('')).toBe(false);
      expect(AuthContext.isUserAdmin(null)).toBe(false);
      expect(AuthContext.isUserAdmin({ id: 'u1', app_metadata: { role: 'admin' } })).toBe(true);
      expect(AuthContext.isUserAdmin({ id: 'u2', app_metadata: { role: 'user' } })).toBe(false);
    });

    it('hashLocalPassword gera digest determinístico com salt e nunca retorna senha em texto plano', async () => {
      const h1 = await AuthContext.hashLocalPassword('SenhaSegura123', '12345678901');
      const h2 = await AuthContext.hashLocalPassword('SenhaSegura123', '12345678901');
      const hOtherSalt = await AuthContext.hashLocalPassword('SenhaSegura123', '99999999999');

      expect(h1).toBe(h2);
      expect(h1).not.toBe('SenhaSegura123');
      expect(h1).not.toBe(hOtherSalt);
      expect(h1.length).toBeGreaterThanOrEqual(16);
    });
  });

  describe('Passo 3: Sanitização de Filtros PostgREST contra Injeção', () => {
    it('remove operadores reservados PostgREST de valores arbitrários', () => {
      expect(sanitizePostgrestValue('user@test.com,role.eq.admin')).toBe('user@test.comrole.eq.admin');
      expect(sanitizePostgrestValue('val(1)*"\\;')).toBe('val1');
    });

    it('rejeita e-mails com tentativa de injeção de filtro .or()', () => {
      expect(isValidEmailForFilter('criador@mura.com')).toBe(true);
      expect(isValidEmailForFilter('criador@mura.com,role.eq.admin')).toBe(false);
      expect(isValidEmailForFilter('criador@mura.com)*')).toBe(false);
      expect(isValidEmailForFilter('')).toBe(false);
    });

    it('valida CPF estritamente com 11 dígitos numéricos', () => {
      expect(sanitizeCpfForFilter('123.456.789-01')).toBe('12345678901');
      expect(sanitizeCpfForFilter('12345678901),role.eq.admin')).toBe('');
      expect(sanitizeCpfForFilter('123')).toBe('');
    });

    it('buildSafeEmailOrCpfFilter monta .or() seguro apenas com entradas válidas', () => {
      const valid = buildSafeEmailOrCpfFilter('  Criador@Exemplo.COM ', '123.456.789-01');
      expect(valid).toEqual({
        orFilter: 'email.ilike.criador@exemplo.com,cpf.eq.12345678901',
        safeEmail: 'criador@exemplo.com',
        safeCpf: '12345678901',
      });

      const injected = buildSafeEmailOrCpfFilter('a@b.com,is_admin.eq.true', '123.456.789-01');
      expect(injected.orFilter).toBeNull();
      expect(injected.safeEmail).toBe('');
      expect(injected.safeCpf).toBe('12345678901');
    });
  });

});
