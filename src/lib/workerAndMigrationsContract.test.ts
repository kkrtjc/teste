import { describe, it, expect, vi, beforeEach } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import worker, { type Env } from '../../workers/mura-api/src/index';
import { maskPiiText, sanitizeTelemetryRecord } from './telemetry';

const mockEnv: Env = {
  SUPABASE_URL: 'https://example.supabase.co',
  SUPABASE_SERVICE_ROLE_KEY: 'test-service-role-key',
  MP_ACCESS_TOKEN: 'test-mp-token',
  MP_WEBHOOK_SECRET: 'test-webhook-secret',
  ALLOWED_ORIGINS: 'https://muramanager.com.br,https://app.muramanager.com.br',
};

describe('PASSO 5 — Contratos do Worker, Migrations SQL e Telemetria LGPD', () => {
  describe('Cloudflare Worker (workers/mura-api/src/index.ts)', () => {
    beforeEach(() => {
      vi.restoreAllMocks();
    });

    it('não ecoa origem não autorizada no CORS', async () => {
      const req = new Request('https://mura-api.test/api/checkout/payment/123456', {
        method: 'OPTIONS',
        headers: { Origin: 'https://evil-site.example.com' },
      });
      const res = await worker.fetch(req, mockEnv);
      expect(res.status).toBe(204);
      expect(res.headers.get('Access-Control-Allow-Origin')).not.toBe('https://evil-site.example.com');
    });

    it('rejeita POST /api/webhooks/mercadopago sem assinatura x-signature válida (401)', async () => {
      const req = new Request('https://mura-api.test/api/webhooks/mercadopago', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'CF-Connecting-IP': '203.0.113.10',
        },
        body: JSON.stringify({ data: { id: '99887766' } }),
      });
      const res = await worker.fetch(req, mockEnv);
      expect(res.status).toBe(401);
    });

    it('rejeita IDs malformados (400) e payloads acima de 32 KB (413)', async () => {
      const badIdReq = new Request('https://mura-api.test/api/checkout/payment/bad$id!', {
        method: 'GET',
        headers: { 'CF-Connecting-IP': '203.0.113.11' },
      });
      const badIdRes = await worker.fetch(badIdReq, mockEnv);
      expect(badIdRes.status).toBe(400);

      const bigBody = JSON.stringify({ data: { id: '12345' }, padding: 'x'.repeat(33 * 1024) });
      const bigReq = new Request('https://mura-api.test/api/webhooks/mercadopago', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'CF-Connecting-IP': '203.0.113.12',
        },
        body: bigBody,
      });
      const bigRes = await worker.fetch(bigReq, mockEnv);
      expect(bigRes.status).toBe(413);
    });

    it('aplica rate limit retornando 429 e Retry-After ao exceder 60 req/min por IP', async () => {
      vi.spyOn(globalThis, 'fetch').mockResolvedValue(
        new Response(JSON.stringify({ id: '123456', status: 'pending' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );

      const ip = '203.0.113.99';
      let lastRes: Response | null = null;
      for (let i = 0; i < 61; i++) {
        const req = new Request('https://mura-api.test/api/checkout/payment/123456', {
          method: 'GET',
          headers: { 'CF-Connecting-IP': ip },
        });
        lastRes = await worker.fetch(req, mockEnv);
      }

      expect(lastRes).not.toBeNull();
      expect(lastRes!.status).toBe(429);
      expect(Number(lastRes!.headers.get('Retry-After'))).toBeGreaterThanOrEqual(1);
    });

    it('POST /api/checkout/pix cria cobrança PIX válida e rejeita payload inválido (400)', async () => {
      const badReq = new Request('https://mura-api.test/api/checkout/pix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.20' },
        body: JSON.stringify({ items: [{ id: 'plano_monthly' }], customer: { email: 'invalid', cpf: '123' } }),
      });
      const badRes = await worker.fetch(badReq, mockEnv);
      expect(badRes.status).toBe(400);

      vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: 987654321,
            status: 'pending',
            point_of_interaction: {
              transaction_data: {
                qr_code: '000201010212...',
                qr_code_base64: 'base64img',
                ticket_url: 'https://mp.test/ticket',
              },
            },
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        )
      );

      const goodReq = new Request('https://mura-api.test/api/checkout/pix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.21' },
        body: JSON.stringify({
          items: [{ id: 'plano_pro_monthly', title: 'Mura Pro', price: 49.9 }],
          customer: { name: 'João Silva', email: 'joao@mura.com', cpf: '12345678901', user_id: 'uid-123' },
        }),
      });
      const goodRes = await worker.fetch(goodReq, mockEnv);
      expect(goodRes.status).toBe(200);
      const data: any = await goodRes.json();
      expect(data.id).toBe('987654321');
      expect(data.qr_code).toBe('000201010212...');
    });

    it('POST /api/checkout/card e /api/checkout/subscription validam token e integram com Mercado Pago', async () => {
      const missingTokenReq = new Request('https://mura-api.test/api/checkout/card', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.22' },
        body: JSON.stringify({
          items: [{ id: 'plano_yearly' }],
          customer: { name: 'João', email: 'joao@mura.com', cpf: '12345678901' },
        }),
      });
      expect((await worker.fetch(missingTokenReq, mockEnv)).status).toBe(400);

      vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
        new Response(JSON.stringify({ id: 112233, status: 'approved', status_detail: 'accredited' }), {
          status: 201,
          headers: { 'Content-Type': 'application/json' },
        })
      );
      const cardReq = new Request('https://mura-api.test/api/checkout/card', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.23' },
        body: JSON.stringify({
          items: [{ id: 'plano_yearly' }],
          customer: { name: 'João', email: 'joao@mura.com', cpf: '12345678901' },
          token: 'card_tok_123',
          installments: 3,
        }),
      });
      const cardRes = await worker.fetch(cardReq, mockEnv);
      expect(cardRes.status).toBe(200);
      expect((await cardRes.json() as any).status).toBe('approved');

      vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
        new Response(JSON.stringify({ id: 'pre_4455', status: 'authorized' }), {
          status: 201,
          headers: { 'Content-Type': 'application/json' },
        })
      );
      const subReq = new Request('https://mura-api.test/api/checkout/subscription', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.24' },
        body: JSON.stringify({
          plan: 'plano_monthly',
          customer: { name: 'João', email: 'joao@mura.com', cpf: '12345678901', user_id: 'uid-123' },
          token: 'card_tok_456',
        }),
      });
      const subRes = await worker.fetch(subReq, mockEnv);
      expect(subRes.status).toBe(200);
      expect((await subRes.json() as any).status).toBe('authorized');
    });
  });

  describe('Auditoria Estática das Migrations SQL (supabase/migrations/)', () => {
    const migrationsDir = path.resolve(process.cwd(), 'supabase/migrations');
    const migrationFiles = ['001_lockdown_allowed_cpfs.sql', '002_core_schema_and_rls.sql', '003_atomic_rpcs_and_indexes.sql'];
    const sqlContents = migrationFiles.map((f) => ({
      file: f,
      sql: fs.readFileSync(path.join(migrationsDir, f), 'utf-8'),
    }));
    const combinedSql = sqlContents.map((m) => m.sql).join('\n');

    it('todas as tabelas criadas possuem ENABLE ROW LEVEL SECURITY', () => {
      const createdTables = [...combinedSql.matchAll(/CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:public\.)?([a-zA-Z0-9_]+)/gi)]
        .map((m) => m[1].toLowerCase());

      expect(createdTables.length).toBeGreaterThan(0);
      for (const table of createdTables) {
        const rlsRegex = new RegExp(`ALTER\\s+TABLE\\s+(?:public\\.)?${table}\\s+ENABLE\\s+ROW\\s+LEVEL\\s+SECURITY`, 'i');
        expect(combinedSql).toMatch(rlsRegex);
      }
    });

    it('todas as funções SECURITY DEFINER definem SET search_path = public', () => {
      const fnBlocks = combinedSql.split(/CREATE\s+OR\s+REPLACE\s+FUNCTION/i).slice(1);
      expect(fnBlocks.length).toBeGreaterThan(0);
      for (const block of fnBlocks) {
        if (/SECURITY\s+DEFINER/i.test(block)) {
          expect(block).toMatch(/SET\s+search_path\s*=\s*public/i);
        }
      }
    });

    it('nenhuma migration cria coluna senha em allowed_cpfs', () => {
      for (const { sql } of sqlContents) {
        expect(sql).not.toMatch(/ADD\s+COLUMN\s+.*senha/i);
      }
      expect(sqlContents[0].sql).toMatch(/DROP\s+COLUMN\s+IF\s+EXISTS\s+senha/i);
    });
  });

  describe('Telemetria e Sanitização LGPD (src/lib/telemetry.ts)', () => {
    it('mascara CPF, e-mail e tokens JWT em mensagens e objetos', () => {
      const masked = maskPiiText(
        'Erro ao autenticar criador@mura.com CPF 123.456.789-01 com Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig'
      );
      expect(masked).not.toContain('criador@mura.com');
      expect(masked).not.toContain('123.456.789-01');
      expect(masked).not.toContain('eyJhbGciOiJIUzI1NiJ9');
      expect(masked).toContain('***@***.***');
      expect(masked).toContain('***.***.***-**');
      expect(masked).toContain('Bearer [REDACTED]');

      const sanitized = sanitizeTelemetryRecord({
        cpf: '12345678901',
        email: 'a@b.com',
        token: 'secret',
        note: 'Falha para 123.456.789-01',
      });
      expect(sanitized.cpf).toBe('[REDACTED]');
      expect(sanitized.email).toBe('[REDACTED]');
      expect(sanitized.token).toBe('[REDACTED]');
      expect(sanitized.note).toBe('Falha para ***.***.***-**');
    });
  });
});
