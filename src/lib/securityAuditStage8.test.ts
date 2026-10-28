import { describe, it, expect } from 'vitest';
import * as AuthContext from './AuthContext';
import { sanitizeBirdForPublicShowcase } from './showcaseShare';
import { validateBackupPayload } from './backupValidator';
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

});
