/**
 * Sanitiza valores antes de interpolar em filtros PostgREST (.or, .ilike, .eq).
 * Remove caracteres reservados da sintaxe PostgREST (vírgulas, parênteses, asteriscos, aspas e barras).
 */
export function sanitizePostgrestValue(raw: string | null | undefined): string {
  if (!raw || typeof raw !== 'string') return '';
  return raw
    .trim()
    .replace(/[,()*'"\\;\r\n\0]/g, '');
}

/**
 * Valida formato básico de e-mail sem caracteres de controle ou operadores PostgREST.
 */
export function isValidEmailForFilter(email: string | null | undefined): boolean {
  if (!email || typeof email !== 'string') return false;
  const normalized = email.trim().toLowerCase();
  if (normalized.length === 0 || normalized.length > 254) return false;
  return /^[^\s@,()*'"\\;]+@[^\s@,()*'"\\;]+\.[^\s@,()*'"\\;]+$/.test(normalized);
}

/**
 * Extrai apenas os 11 dígitos de um CPF válido para uso em filtros PostgREST.
 */
export function sanitizeCpfForFilter(cpf: string | null | undefined): string {
  if (!cpf || typeof cpf !== 'string') return '';
  const trimmed = cpf.trim();
  if (!/^[\d.\-\s]+$/.test(trimmed)) return '';
  const digits = trimmed.replace(/\D/g, '');
  return /^\d{11}$/.test(digits) ? digits : '';
}

/**
 * Constrói um filtro seguro para `.or(...)` combinando e-mail e CPF validados.
 * Nunca interpola caracteres especiais de sintaxe PostgREST.
 */
export function buildSafeEmailOrCpfFilter(
  email: string | null | undefined,
  cpf: string | null | undefined
): {
  orFilter: string | null;
  safeEmail: string;
  safeCpf: string;
} {
  const normalizedEmail = typeof email === 'string' ? email.trim().toLowerCase() : '';
  const safeEmail = isValidEmailForFilter(normalizedEmail)
    ? sanitizePostgrestValue(normalizedEmail)
    : '';
  const safeCpf = sanitizeCpfForFilter(cpf);

  if (safeEmail && safeCpf) {
    return {
      orFilter: `email.ilike.${safeEmail},cpf.eq.${safeCpf}`,
      safeEmail,
      safeCpf,
    };
  }

  return {
    orFilter: null,
    safeEmail,
    safeCpf,
  };
}
