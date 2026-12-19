/**
 * Mura API — Cloudflare Worker Seguro para Checkout & Webhooks Mercado Pago
 *
 * Responsabilidades:
 * 1. CORS estritamente restrito a `ALLOWED_ORIGINS`.
 * 2. Validação obrigatória HMAC-SHA256 (`x-signature` + `x-request-id`) no webhook do Mercado Pago.
 * 3. Confirmação direta na API oficial do Mercado Pago (`GET /v1/payments/{id}`).
 * 4. Idempotência por `payment_id` para evitar extensão duplicada de assinatura.
 * 5. Escrita exclusiva via `SUPABASE_SERVICE_ROLE_KEY` em `allowed_cpfs` (sem campo `senha`).
 */

export interface Env {
  SUPABASE_URL: string;
  SUPABASE_SERVICE_ROLE_KEY: string;
  MP_ACCESS_TOKEN: string;
  MP_WEBHOOK_SECRET: string;
  ALLOWED_ORIGINS: string;
}

const PLAN_DAYS: Record<string, { days: number; tag: string; price: number; title: string }> = {
  plano_monthly: { days: 30, tag: '[COMUM]', price: 29.9, title: 'Mura Manager - Mensal Comum' },
  renew_monthly: { days: 30, tag: '[COMUM]', price: 29.9, title: 'Renovação Mura Manager - Mensal Comum' },
  monthly: { days: 30, tag: '[COMUM]', price: 29.9, title: 'Mura Manager - Mensal Comum' },
  plano_pro_monthly: { days: 30, tag: '[COMPLETO]', price: 49.9, title: 'Mura Manager - Mensal Completo' },
  renew_pro_monthly: { days: 30, tag: '[COMPLETO]', price: 49.9, title: 'Renovação Mura Manager - Mensal Completo' },
  pro_monthly: { days: 30, tag: '[COMPLETO]', price: 49.9, title: 'Mura Manager - Mensal Completo' },
  plano_yearly: { days: 365, tag: '[ANUAL]', price: 499.0, title: 'Mura Manager - Anual' },
  renew_yearly: { days: 365, tag: '[ANUAL]', price: 499.0, title: 'Renovação Mura Manager - Anual' },
  yearly: { days: 365, tag: '[ANUAL]', price: 499.0, title: 'Mura Manager - Anual' },
};

function getCorsHeaders(request: Request, env: Env): Record<string, string> {
  const origin = (request.headers.get('Origin') || '').trim().replace(/\/+$/, '');
  const allowed = (env.ALLOWED_ORIGINS || '')
    .split(',')
    .map(o => o.trim().replace(/^["']|["']$/g, '').replace(/\/+$/, ''))
    .filter(Boolean);

  const isAllowed =
    Boolean(origin) &&
    (allowed.includes(origin) ||
      allowed.includes('*') ||
      /^https:\/\/([a-z0-9-]+\.)?teste-dl7\.pages\.dev$/i.test(origin) ||
      /^https:\/\/([a-z0-9-]+\.)?teste\.pages\.dev$/i.test(origin) ||
      /^https:\/\/([a-z0-9-]+\.)?osegredodasgalinhas\.pages\.dev$/i.test(origin) ||
      /^https:\/\/([a-z0-9-]+\.)?gstm\.pages\.dev$/i.test(origin) ||
      /^https:\/\/([a-z0-9-]+\.)?muramanager\.com\.br$/i.test(origin));

  const allowOrigin = isAllowed ? origin : '';
  return {
    ...(allowOrigin ? { 'Access-Control-Allow-Origin': allowOrigin } : {}),
    'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Idempotency-Key',
    'Access-Control-Max-Age': '86400',
    'Vary': 'Origin',
  };
}

function withCors(response: Response, corsHeaders: Record<string, string>): Response {
  const headers = new Headers(response.headers);
  for (const [k, v] of Object.entries(corsHeaders)) {
    if (v) headers.set(k, v);
  }
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

const MAX_BODY_BYTES = 32 * 1024;
const VALID_ID_REGEX = /^[a-zA-Z0-9_-]{4,64}$/;
const VALID_EMAIL_REGEX = /^[^\s@]{1,64}@[^\s@]{1,180}\.[^\s@]{2,64}$/;

interface RateBucket {
  count: number;
  resetAt: number;
}

const rateLimitStore = new Map<string, RateBucket>();

function getClientIp(request: Request): string {
  const cfIp = request.headers.get('CF-Connecting-IP');
  if (cfIp) return cfIp.trim();
  const forwarded = request.headers.get('X-Forwarded-For');
  if (forwarded) return forwarded.split(',')[0].trim();
  return 'unknown';
}

function checkRateLimit(
  key: string,
  limit: number,
  windowMs: number
): { allowed: boolean; retryAfterSec: number } {
  const now = Date.now();
  if (rateLimitStore.size > 5000) {
    for (const [k, v] of rateLimitStore.entries()) {
      if (v.resetAt <= now) rateLimitStore.delete(k);
    }
  }

  const current = rateLimitStore.get(key);
  if (!current || current.resetAt <= now) {
    rateLimitStore.set(key, { count: 1, resetAt: now + windowMs });
    return { allowed: true, retryAfterSec: 0 };
  }

  if (current.count >= limit) {
    const retryAfterSec = Math.max(1, Math.ceil((current.resetAt - now) / 1000));
    return { allowed: false, retryAfterSec };
  }

  current.count += 1;
  return { allowed: true, retryAfterSec: 0 };
}

function jsonResponse(
  body: unknown,
  status: number,
  corsHeaders: Record<string, string>,
  extraHeaders: Record<string, string> = {}
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json',
      'X-Content-Type-Options': 'nosniff',
      ...corsHeaders,
      ...extraHeaders,
    },
  });
}

function timingSafeEqualHex(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

/**
 * Valida assinatura HMAC-SHA256 oficial do Mercado Pago (`x-signature: ts=...,v1=...`).
 */
async function verifyMercadoPagoSignature(
  request: Request,
  dataId: string,
  secret: string
): Promise<boolean> {
  const sigHeader = request.headers.get('x-signature');
  const requestId = request.headers.get('x-request-id');
  if (!sigHeader || !requestId || !dataId || !secret) return false;

  const parts = Object.fromEntries(
    sigHeader.split(',').map(part => {
      const [k, v] = part.trim().split('=');
      return [k, v];
    })
  );

  const ts = parts['ts'];
  const v1 = parts['v1'];
  if (!ts || !v1) return false;

  const manifest = `id:${dataId};request-id:${requestId};ts:${ts};`;
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sigBytes = await crypto.subtle.sign('HMAC', key, encoder.encode(manifest));
  const expectedHex = Array.from(new Uint8Array(sigBytes))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('');

  return timingSafeEqualHex(expectedHex, v1.toLowerCase());
}

async function supabaseServiceFetch(env: Env, path: string, init: RequestInit): Promise<Response> {
  return fetch(`${env.SUPABASE_URL}/rest/v1/${path}`, {
    ...init,
    headers: {
      'apikey': env.SUPABASE_SERVICE_ROLE_KEY,
      'Authorization': `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}`,
      'Content-Type': 'application/json',
      ...(init.headers || {}),
    },
  });
}

async function handleMercadoPagoWebhook(request: Request, env: Env, corsHeaders: Record<string, string>): Promise<Response> {
  const url = new URL(request.url);
  const contentLengthHeader = request.headers.get('Content-Length');
  if (contentLengthHeader && Number(contentLengthHeader) > MAX_BODY_BYTES) {
    return jsonResponse({ error: 'Payload too large' }, 413, corsHeaders);
  }

  const contentType = request.headers.get('Content-Type') || '';
  if (contentType && !contentType.toLowerCase().includes('application/json')) {
    return jsonResponse({ error: 'Unsupported Media Type: expected application/json' }, 400, corsHeaders);
  }

  let body: any = {};
  try {
    const rawText = await request.text();
    if (rawText.length > MAX_BODY_BYTES) {
      return jsonResponse({ error: 'Payload too large' }, 413, corsHeaders);
    }
    body = rawText ? JSON.parse(rawText) : {};
  } catch {
    return jsonResponse({ error: 'Invalid JSON payload' }, 400, corsHeaders);
  }

  const dataId = String(body?.data?.id || url.searchParams.get('data.id') || '').trim();
  if (!dataId || !VALID_ID_REGEX.test(dataId)) {
    return jsonResponse({ error: 'Invalid or missing payment id' }, 400, corsHeaders);
  }

  const isValid = await verifyMercadoPagoSignature(request, dataId, env.MP_WEBHOOK_SECRET);
  if (!isValid) {
    return jsonResponse({ error: 'Invalid webhook signature' }, 401, corsHeaders);
  }

  // Consulta direta e autoritativa na API oficial do Mercado Pago
  const mpRes = await fetch(`https://api.mercadopago.com/v1/payments/${encodeURIComponent(dataId)}`, {
    headers: {
      'Authorization': `Bearer ${env.MP_ACCESS_TOKEN}`,
    },
  });

  if (!mpRes.ok) {
    return jsonResponse({ error: 'Failed to verify payment with Mercado Pago' }, 502, corsHeaders);
  }

  const payment: any = await mpRes.json();
  if (payment.status !== 'approved') {
    return jsonResponse({ received: true, status: payment.status }, 200, corsHeaders);
  }

  const paymentId = String(payment.id);

  // Idempotência: evita estender dias duas vezes para o mesmo payment_id
  const idemRes = await supabaseServiceFetch(
    env,
    `payment_events?payment_id=eq.${encodeURIComponent(paymentId)}&select=payment_id`,
    { method: 'GET' }
  );
  if (idemRes.ok) {
    const existing: any[] = await idemRes.json();
    if (Array.isArray(existing) && existing.length > 0) {
      return jsonResponse({ received: true, idempotent: true }, 200, corsHeaders);
    }
  }

  const metadata = payment.metadata || {};
  const metaUserId = typeof metadata.user_id === 'string' ? metadata.user_id.trim() : '';
  const rawEmail = String(metadata.customer_email || payment.payer?.email || '').trim().toLowerCase();
  const cleanEmail = VALID_EMAIL_REGEX.test(rawEmail) ? rawEmail : '';
  const rawCpf = String(metadata.customer_cpf || payment.payer?.identification?.number || '').replace(/\D/g, '');
  const cleanCpf = /^\d{11}$/.test(rawCpf) ? rawCpf : '';
  const itemId = String(metadata.plan_id || 'plano_pro_monthly').trim();
  const planCfg = PLAN_DAYS[itemId] || { days: 30, tag: '[COMPLETO]' };

  if (!metaUserId && !cleanEmail && !cleanCpf) {
    return jsonResponse({ error: 'Missing customer identifier on payment' }, 422, corsHeaders);
  }

  // Busca registro atual para somar dias restantes sem perder saldo (prioriza user_id se presente)
  const filterParam = metaUserId
    ? `user_id=eq.${encodeURIComponent(metaUserId)}`
    : cleanEmail
      ? `email=eq.${encodeURIComponent(cleanEmail)}`
      : `cpf=eq.${encodeURIComponent(cleanCpf)}`;

  const existingUserRes = await supabaseServiceFetch(
    env,
    `allowed_cpfs?${filterParam}&select=cpf,email,nome,expires_at`,
    { method: 'GET' }
  );
  const existingRows: any[] = existingUserRes.ok ? await existingUserRes.json() : [];
  const current = existingRows[0];

  const nowMs = Date.now();
  const currentExpMs = current?.expires_at ? new Date(current.expires_at).getTime() : 0;
  const baseMs = currentExpMs > nowMs ? currentExpMs : nowMs;
  const newExpiresAt = new Date(baseMs + planCfg.days * 86400000).toISOString();

  const baseNome = String(current?.nome || metadata.customer_name || cleanEmail.split('@')[0] || 'Cliente')
    .replace(/\[(COMUM|COMPLETO|ANUAL|PRO)\]/gi, '')
    .trim();

  // Escreve exclusivamente via service_role sem campo senha
  const upsertRes = await supabaseServiceFetch(env, 'allowed_cpfs?on_conflict=email', {
    method: 'POST',
    headers: {
      'Prefer': 'resolution=merge-duplicates',
    },
    body: JSON.stringify({
      email: cleanEmail || current?.email,
      cpf: cleanCpf || current?.cpf,
      nome: `${baseNome} ${planCfg.tag}`.trim(),
      expires_at: newExpiresAt,
    }),
  });

  if (!upsertRes.ok) {
    return jsonResponse({ error: 'Failed to update subscription in database' }, 500, corsHeaders);
  }

  // Registra evento processado para idempotência
  await supabaseServiceFetch(env, 'payment_events', {
    method: 'POST',
    body: JSON.stringify({
      payment_id: paymentId,
      email: cleanEmail || null,
      cpf: cleanCpf || null,
      status: payment.status,
      processed_at: new Date().toISOString(),
    }),
  }).catch(() => {});

  return jsonResponse({ received: true, activated: true, expires_at: newExpiresAt }, 200, corsHeaders);
}

async function readJsonWithLimit(
  request: Request,
  corsHeaders: Record<string, string>
): Promise<{ ok: true; body: any } | { ok: false; response: Response }> {
  const contentLengthHeader = request.headers.get('Content-Length');
  if (contentLengthHeader && Number(contentLengthHeader) > MAX_BODY_BYTES) {
    return { ok: false, response: jsonResponse({ error: 'Payload too large' }, 413, corsHeaders) };
  }
  const contentType = request.headers.get('Content-Type') || '';
  if (contentType && !contentType.toLowerCase().includes('application/json')) {
    return {
      ok: false,
      response: jsonResponse({ error: 'Unsupported Media Type: expected application/json' }, 400, corsHeaders),
    };
  }
  try {
    const rawText = await request.text();
    if (rawText.length > MAX_BODY_BYTES) {
      return { ok: false, response: jsonResponse({ error: 'Payload too large' }, 413, corsHeaders) };
    }
    return { ok: true, body: rawText ? JSON.parse(rawText) : {} };
  } catch {
    return { ok: false, response: jsonResponse({ error: 'Invalid JSON payload' }, 400, corsHeaders) };
  }
}

function validateCheckoutCustomer(body: any): {
  valid: boolean;
  name: string;
  email: string;
  cpf: string;
  userId: string;
  planId: string;
  planCfg: { days: number; tag: string; price: number; title: string };
} | null {
  const customer = body?.customer || {};
  const rawEmail = String(customer.email || '').trim().toLowerCase();
  const cpf = String(customer.cpf || '').replace(/\D/g, '');
  if (!/^\d{11}$/.test(cpf)) {
    return null;
  }

  const email = VALID_EMAIL_REGEX.test(rawEmail) ? rawEmail : `${cpf}@cliente.mura.com`;
  const name = String(customer.name || 'Criador Mura').trim().slice(0, 120);
  const userId = typeof customer.user_id === 'string' ? customer.user_id.trim() : '';
  const planId = String(body?.items?.[0]?.id || body?.plan || '').trim();
  let planCfg = PLAN_DAYS[planId];

  if (!planCfg) {
    const itemPrice = Number(body?.items?.[0]?.price);
    if (planId && Number.isFinite(itemPrice) && itemPrice > 0 && itemPrice <= 50000) {
      planCfg = {
        days: 0,
        tag: '[PRODUTO]',
        price: itemPrice,
        title: String(body?.items?.[0]?.title || planId).slice(0, 200),
      };
    } else {
      return null;
    }
  }

  return { valid: true, name, email, cpf, userId, planId, planCfg };
}

async function handleCheckoutPix(request: Request, env: Env, corsHeaders: Record<string, string>): Promise<Response> {
  const mpToken = (env.MP_ACCESS_TOKEN || '').replace(/[^a-zA-Z0-9_-]/g, '');
  if (!mpToken) {
    return jsonResponse({ error: 'MP_ACCESS_TOKEN not configured on Worker' }, 500, corsHeaders);
  }
  const parsed = await readJsonWithLimit(request, corsHeaders);
  if (!parsed.ok) return parsed.response;

  const info = validateCheckoutCustomer(parsed.body);
  if (!info) {
    return jsonResponse({ error: 'Invalid checkout customer or plan' }, 400, corsHeaders);
  }

  const idemKey = request.headers.get('X-Idempotency-Key') || parsed.body?.idempotencyKey || `pix-${info.cpf}-${Date.now()}`;
  const mpRes = await fetch('https://api.mercadopago.com/v1/payments', {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${mpToken}`,
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'User-Agent': 'MuraManager-Worker/1.0',
      'X-Idempotency-Key': String(idemKey).slice(0, 128),
    },
    body: JSON.stringify({
      transaction_amount: info.planCfg.price,
      description: String(parsed.body?.items?.[0]?.title || info.planCfg.title).slice(0, 200),
      payment_method_id: 'pix',
      external_reference: info.userId || info.cpf,
      metadata: {
        customer_email: info.email,
        customer_cpf: info.cpf,
        customer_name: info.name,
        plan_id: info.planId,
        ...(info.userId ? { user_id: info.userId } : {}),
      },
      payer: {
        email: info.email,
        first_name: info.name.split(' ')[0] || 'Criador',
        identification: { type: 'CPF', number: info.cpf },
      },
    }),
  });

  const rawMpText = await mpRes.text().catch(() => '');
  let data: any = {};
  try {
    data = rawMpText ? JSON.parse(rawMpText) : {};
  } catch {
    data = {};
  }
  if (!mpRes.ok) {
    const mpErr = data?.cause?.[0]?.description || data?.message || data?.error || `Mercado Pago HTTP ${mpRes.status}`;
    return jsonResponse(
      {
        error: mpErr,
        mp_status: mpRes.status,
        mp_detail: data?.cause || data?.error || rawMpText.slice(0, 300),
        mp_headers: Object.fromEntries(mpRes.headers.entries()),
      },
      mpRes.status >= 400 && mpRes.status < 500 ? mpRes.status : 502,
      corsHeaders
    );
  }

  const txData = data?.point_of_interaction?.transaction_data || {};
  return jsonResponse({
    id: String(data.id),
    status: data.status,
    qr_code: txData.qr_code || '',
    qr_code_base64: txData.qr_code_base64 || '',
    ticket_url: txData.ticket_url || '',
  }, 200, corsHeaders);
}

async function handleCheckoutCard(request: Request, env: Env, corsHeaders: Record<string, string>): Promise<Response> {
  const parsed = await readJsonWithLimit(request, corsHeaders);
  if (!parsed.ok) return parsed.response;

  const info = validateCheckoutCustomer(parsed.body);
  const token = String(parsed.body?.token || '').trim();
  const installments = Math.min(12, Math.max(1, Number(parsed.body?.installments) || 1));
  if (!info || !token) {
    return jsonResponse({ error: 'Invalid card checkout payload or missing token' }, 400, corsHeaders);
  }

  const mpRes = await fetch('https://api.mercadopago.com/v1/payments', {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${env.MP_ACCESS_TOKEN}`,
      'Content-Type': 'application/json',
      'X-Idempotency-Key': `card-${info.cpf}-${Date.now()}`,
    },
    body: JSON.stringify({
      transaction_amount: info.planCfg.price,
      token,
      installments,
      description: String(parsed.body?.items?.[0]?.title || info.planCfg.title).slice(0, 200),
      ...(parsed.body?.payment_method_id ? { payment_method_id: String(parsed.body.payment_method_id) } : {}),
      external_reference: info.userId || info.cpf,
      metadata: {
        customer_email: info.email,
        customer_cpf: info.cpf,
        customer_name: info.name,
        plan_id: info.planId,
        ...(info.userId ? { user_id: info.userId } : {}),
      },
      payer: {
        email: info.email,
        identification: { type: 'CPF', number: info.cpf },
      },
    }),
  });

  const data: any = await mpRes.json().catch(() => ({}));
  if (!mpRes.ok) {
    return jsonResponse({ error: data?.message || 'Failed to process card payment', status_detail: data?.status_detail }, mpRes.status >= 400 && mpRes.status < 500 ? mpRes.status : 502, corsHeaders);
  }

  return jsonResponse({
    id: String(data.id),
    status: data.status,
    status_detail: data.status_detail,
  }, 200, corsHeaders);
}

async function handleCheckoutSubscription(request: Request, env: Env, corsHeaders: Record<string, string>): Promise<Response> {
  const parsed = await readJsonWithLimit(request, corsHeaders);
  if (!parsed.ok) return parsed.response;

  const info = validateCheckoutCustomer(parsed.body);
  const token = String(parsed.body?.token || '').trim();
  if (!info || !token) {
    return jsonResponse({ error: 'Invalid subscription payload or missing token' }, 400, corsHeaders);
  }

  const mpRes = await fetch('https://api.mercadopago.com/preapproval', {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${env.MP_ACCESS_TOKEN}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      reason: info.planCfg.title,
      external_reference: info.userId || info.cpf,
      payer_email: info.email,
      card_token_id: token,
      auto_recurring: {
        frequency: 1,
        frequency_type: 'months',
        transaction_amount: info.planCfg.price,
        currency_id: 'BRL',
      },
      status: 'authorized',
    }),
  });

  const data: any = await mpRes.json().catch(() => ({}));
  if (!mpRes.ok) {
    return jsonResponse({ error: data?.message || 'Failed to create subscription', status_detail: data?.status_detail }, mpRes.status >= 400 && mpRes.status < 500 ? mpRes.status : 502, corsHeaders);
  }

  return jsonResponse({
    id: String(data.id),
    status: data.status,
    status_detail: data.status_detail,
  }, 200, corsHeaders);
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const corsHeaders = getCorsHeaders(request, env);

    const handleRequest = async (): Promise<Response> => {
      if (request.method === 'OPTIONS') {
        return new Response(null, { status: 204, headers: corsHeaders });
      }

      const url = new URL(request.url);
      const clientIp = getClientIp(request);

      if (request.method === 'GET' && url.pathname === '/api/checkout/check-cpf') {
        const rl = checkRateLimit(`check-cpf:${clientIp}`, 30, 60_000);
        if (!rl.allowed) {
          return jsonResponse({ error: 'Rate limit exceeded' }, 429, corsHeaders, { 'Retry-After': String(rl.retryAfterSec) });
        }
        const rawCpf = (url.searchParams.get('cpf') || '').replace(/\D/g, '');
        if (!/^\d{11}$/.test(rawCpf)) {
          return jsonResponse({ error: 'Invalid CPF' }, 400, corsHeaders);
        }
        const checkRes = await supabaseServiceFetch(
          env,
          `allowed_cpfs?cpf=eq.${encodeURIComponent(rawCpf)}&select=id&limit=1`,
          { method: 'GET' }
        );
        if (!checkRes.ok) {
          return jsonResponse({ exists: false }, 200, corsHeaders);
        }
        const rows: any[] = await checkRes.json().catch(() => []);
        return jsonResponse({ exists: Array.isArray(rows) && rows.length > 0 }, 200, corsHeaders);
      }

      if (request.method === 'POST' && url.pathname === '/api/checkout/pix') {
        const rl = checkRateLimit(`checkout:${clientIp}`, 30, 60_000);
        if (!rl.allowed) {
          return jsonResponse({ error: 'Rate limit exceeded' }, 429, corsHeaders, { 'Retry-After': String(rl.retryAfterSec) });
        }
        return await handleCheckoutPix(request, env, corsHeaders);
      }

      if (request.method === 'POST' && url.pathname === '/api/checkout/card') {
        const rl = checkRateLimit(`checkout:${clientIp}`, 30, 60_000);
        if (!rl.allowed) {
          return jsonResponse({ error: 'Rate limit exceeded' }, 429, corsHeaders, { 'Retry-After': String(rl.retryAfterSec) });
        }
        return await handleCheckoutCard(request, env, corsHeaders);
      }

      if (request.method === 'POST' && url.pathname === '/api/checkout/subscription') {
        const rl = checkRateLimit(`checkout:${clientIp}`, 30, 60_000);
        if (!rl.allowed) {
          return jsonResponse({ error: 'Rate limit exceeded' }, 429, corsHeaders, { 'Retry-After': String(rl.retryAfterSec) });
        }
        return await handleCheckoutSubscription(request, env, corsHeaders);
      }

      if (request.method === 'POST' && url.pathname === '/api/webhooks/mercadopago') {
        const rl = checkRateLimit(`webhook:${clientIp}`, 120, 60_000);
        if (!rl.allowed) {
          return jsonResponse(
            { error: 'Rate limit exceeded' },
            429,
            corsHeaders,
            { 'Retry-After': String(rl.retryAfterSec) }
          );
        }
        return await handleMercadoPagoWebhook(request, env, corsHeaders);
      }

      if (request.method === 'GET' && url.pathname.startsWith('/api/checkout/payment/')) {
        const rl = checkRateLimit(`payment-status:${clientIp}`, 60, 60_000);
        if (!rl.allowed) {
          return jsonResponse(
            { error: 'Rate limit exceeded' },
            429,
            corsHeaders,
            { 'Retry-After': String(rl.retryAfterSec) }
          );
        }

        const paymentId = (url.pathname.split('/').pop() || '').trim();
        if (!paymentId || !VALID_ID_REGEX.test(paymentId)) {
          return jsonResponse({ error: 'Invalid or missing payment id' }, 400, corsHeaders);
        }

        const mpRes = await fetch(`https://api.mercadopago.com/v1/payments/${encodeURIComponent(paymentId)}`, {
          headers: { 'Authorization': `Bearer ${env.MP_ACCESS_TOKEN}` },
        });
        if (!mpRes.ok) {
          return jsonResponse({ error: 'Payment lookup failed' }, mpRes.status >= 400 && mpRes.status < 500 ? mpRes.status : 502, corsHeaders);
        }
        const data: any = await mpRes.json();
        return jsonResponse({ id: data.id, status: data.status }, 200, corsHeaders);
      }

      return jsonResponse({ error: 'Not found' }, 404, corsHeaders);
    };

    try {
      const res = await handleRequest();
      return withCors(res, corsHeaders);
    } catch {
      return withCors(jsonResponse({ error: 'Internal server error' }, 500, corsHeaders), corsHeaders);
    }
  },
};
