const SENSITIVE_KEY_PATTERN = /^(cpf|email|e-mail|senha|password|token|authorization|access_token|refresh_token|apikey|secret|mp_access_token|service_role)$/i;

/**
 * Mascara CPFs, e-mails e tokens JWT/Bearer em textos livres antes de logging ou envio ao Sentry.
 */
export function maskPiiText(input: string): string {
  if (!input || typeof input !== 'string') return '';
  return input
    .replace(/Bearer\s+[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+/gi, 'Bearer [REDACTED]')
    .replace(/\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b/g, '***.***.***-**')
    .replace(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/g, '***@***.***');
}

/**
 * Remove ou mascara campos sensíveis de objetos de contexto/telemetria (LGPD).
 */
export function sanitizeTelemetryRecord(
  record: Record<string, unknown> | undefined | null
): Record<string, unknown> {
  if (!record || typeof record !== 'object') return {};
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(record)) {
    if (SENSITIVE_KEY_PATTERN.test(key)) {
      out[key] = '[REDACTED]';
    } else if (typeof value === 'string') {
      out[key] = maskPiiText(value);
    } else if (value && typeof value === 'object' && !Array.isArray(value)) {
      out[key] = sanitizeTelemetryRecord(value as Record<string, unknown>);
    } else {
      out[key] = value;
    }
  }
  return out;
}

/**
 * Logger estruturado seguro para falhas críticas de sincronização ou pagamento sem vazamento de PII.
 */
export function logStructuredError(
  scope: string,
  message: string,
  context?: Record<string, unknown>
): void {
  const safeMessage = maskPiiText(message);
  const safeContext = context ? sanitizeTelemetryRecord(context) : undefined;
  console.error(`[${scope}] ${safeMessage}`, safeContext ?? '');
}
