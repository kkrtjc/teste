import { createContext, useContext, useEffect, useState, useCallback } from 'react';
import type { ReactNode } from 'react';
import type { User, Session } from '@supabase/supabase-js';
import { supabase, isSupabaseConfigured } from './supabaseClient';
import localforage from 'localforage';
import { haltAndInvalidateSync } from './syncQueue';
import { buildSafeEmailOrCpfFilter } from './postgrestFilter';

function clearSensitiveAuthCaches(options?: { clearScopedFarmSettings?: boolean }) {
  try {
    localStorage.removeItem('@mura-manager:cached-user');
    localStorage.removeItem('@mura-manager:cached-session');
    localStorage.removeItem('@mura-manager:user-cpf');
    localStorage.removeItem('@mura-manager:user-plan');
    localStorage.removeItem('@mura-manager:cached-farm-settings');
    if (options?.clearScopedFarmSettings !== false) {
      const keysToRemove: string[] = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith('@mura-manager:cached-farm-settings:')) {
          keysToRemove.push(k);
        }
      }
      for (const k of keysToRemove) {
        localStorage.removeItem(k);
      }
    }
    sessionStorage.clear();
  } catch {}
}

// ── Admin identity loaded exclusively from environment variables (never hardcoded) ──
export const ADMIN_CPF = import.meta.env.VITE_ADMIN_CPF || '';
export const ADMIN_EMAIL = import.meta.env.VITE_ADMIN_EMAIL || '';
export const ADMIN_CANONICAL_ID = import.meta.env.VITE_ADMIN_CANONICAL_ID || '';
export const ADMIN_AUTH_EMAIL = import.meta.env.VITE_ADMIN_AUTH_EMAIL || (ADMIN_CPF ? `${ADMIN_CPF}@mura.com` : '');
export const ADMIN_EMAILS = [
  ADMIN_EMAIL,
  ADMIN_AUTH_EMAIL,
  ADMIN_CPF ? `${ADMIN_CPF}@worker` : '',
  ADMIN_CPF ? `${ADMIN_CPF}@worker.com` : '',
  ADMIN_CPF ? `${ADMIN_CPF}@workers.dev` : '',
  ADMIN_CPF ? `${ADMIN_CPF}@worker.app` : '',
].filter(Boolean);

/**
 * Hash criptográfico SHA-256 com salt para validação estritamente local (modo offline sem Supabase).
 * Nunca armazena ou compara senhas em texto plano.
 */
export async function hashLocalPassword(password: string, salt: string): Promise<string> {
  const input = `mura-local-v1:${salt.trim().toLowerCase()}:${password}`;
  if (typeof crypto !== 'undefined' && crypto.subtle) {
    const data = new TextEncoder().encode(input);
    const digest = await crypto.subtle.digest('SHA-256', data);
    return Array.from(new Uint8Array(digest))
      .map(b => b.toString(16).padStart(2, '0'))
      .join('');
  }
  // Fallback determinístico para ambientes sem SubtleCrypto (ex.: testes)
  let h1 = 0x811c9dc5;
  for (let i = 0; i < input.length; i++) {
    h1 = Math.imul(h1 ^ input.charCodeAt(i), 0x01000193);
  }
  return `fnv-${(h1 >>> 0).toString(16)}`;
}

export function isUserAdmin(emailOrCpfOrUser?: string | Record<string, any> | null): boolean {
  if (!emailOrCpfOrUser) return false;

  if (typeof emailOrCpfOrUser === 'object') {
    if (emailOrCpfOrUser.app_metadata?.role === 'admin') return true;
    return isUserAdmin(emailOrCpfOrUser.email) || isUserAdmin(emailOrCpfOrUser.id);
  }

  const clean = emailOrCpfOrUser.trim().toLowerCase();
  if (!clean) return false;

  if (ADMIN_CANONICAL_ID && clean === ADMIN_CANONICAL_ID.toLowerCase()) return true;
  if (ADMIN_CPF && clean === `admin-${ADMIN_CPF}`.toLowerCase()) return true;

  const cleanCpf = clean.split('@')[0].replace(/\D/g, '');
  if (ADMIN_CPF && cleanCpf === ADMIN_CPF) return true;

  return ADMIN_EMAILS.some(e => e.toLowerCase() === clean);
}

export function sanitizeAdminUser(u: any): any {
  if (!u) return u;
  const isAdm = isUserAdmin(u);
  if (!isAdm || !ADMIN_CANONICAL_ID) return u;
  return {
    ...u,
    id: ADMIN_CANONICAL_ID,
    email: ADMIN_EMAIL || u.email,
    user_metadata: {
      ...(u.user_metadata || {}),
      email: ADMIN_EMAIL || u.email,
      ...(ADMIN_CPF ? { cpf: ADMIN_CPF } : {}),
      full_name: u.user_metadata?.full_name || 'Administrador Principal'
    }
  };
}

export type SubscriptionPlan = 'monthly' | 'pro_monthly' | 'yearly';

export type TrialInfo = {
  isTrial: boolean;
  isPaid?: boolean;
  remainingDays: number;
  expiresAt: string | null;
  planType?: 'trial' | SubscriptionPlan;
};

type AuthContextType = {
  user: User | { id: string; email: string } | null;
  cpf: string;
  session: Session | { access_token: string } | null;
  loading: boolean;
  isLocalMode: boolean;
  isExpired: boolean;
  isAdmin: boolean;
  trialInfo: TrialInfo;
  hasModuleAccess: (module: 'birds' | 'lots' | 'eggs' | 'vitrine' | 'sales') => boolean;
  isPasswordRecovery: boolean;
  setIsPasswordRecovery: (value: boolean) => void;
  signIn: (identifier: string, password?: string) => Promise<{ error: any }>;
  sendPasswordReset: (identifier: string) => Promise<{ error: any; email?: string }>;
  updatePassword: (newPassword: string) => Promise<{ error: any }>;
  linkCpfToUser: (cpfInput: string) => Promise<{ error: any }>;
  refreshSubscriptionStatus: () => Promise<{ active: boolean; expiresAt: string | null }>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextType | undefined>(undefined);

function parseIsoDate(dateStr: any): Date | null {
  if (!dateStr || typeof dateStr !== 'string') return null;
  const normalized = dateStr.includes('T') ? dateStr : dateStr.replace(' ', 'T') + 'Z';
  const d = new Date(normalized);
  return isNaN(d.getTime()) ? null : d;
}

export function extractPlanFromName(nome?: string | null, daysLeft?: number, storedPlan?: string | null): SubscriptionPlan {
  if (storedPlan === 'monthly' || storedPlan === 'pro_monthly' || storedPlan === 'yearly') {
    return storedPlan;
  }
  const clean = (nome || '').toUpperCase();
  if (clean.includes('[COMUM]') || clean.includes('(COMUM)') || clean.includes('MENSAL COMUM')) {
    return 'monthly';
  }
  if (clean.includes('[COMPLETO]') || clean.includes('(COMPLETO)') || clean.includes('MENSAL COMPLETO') || clean.includes('[PRO]')) {
    return 'pro_monthly';
  }
  if (clean.includes('[ANUAL]') || clean.includes('(ANUAL)') || clean.includes('ANUAL COMPLETO') || clean.includes('ANUAL')) {
    return 'yearly';
  }
  return daysLeft && daysLeft > 60 ? 'yearly' : 'monthly';
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<any>(() => {
    try {
      const cached = localStorage.getItem('@mura-manager:cached-user');
      if (cached) {
        const parsed = JSON.parse(cached);
        return sanitizeAdminUser(parsed);
      }
      return null;
    } catch {
      return null;
    }
  });
  const [session, setSession] = useState<any>(() => {
    try {
      const cached = localStorage.getItem('@mura-manager:cached-session');
      return cached ? JSON.parse(cached) : null;
    } catch {
      return null;
    }
  });
  const [isExpired, setIsExpired] = useState(false);
  const [dbIsAdmin, setDbIsAdmin] = useState(false);
  const [trialInfo, setTrialInfo] = useState<TrialInfo>({
    isTrial: false,
    remainingDays: 0,
    expiresAt: null
  });
  const [linkedCpf, setLinkedCpf] = useState<string>(() => {
    try { return localStorage.getItem('@mura-manager:user-cpf') || ''; } catch { return ''; }
  });
  const [isPasswordRecovery, setIsPasswordRecovery] = useState(false);
  const [loading, setLoading] = useState(() => {
    try {
      return !localStorage.getItem('@mura-manager:cached-user');
    } catch {
      return true;
    }
  });

  async function validateUserAccess(targetUser: any) {
    if (!targetUser) return;
    const userEmail = targetUser.email;
    const cleanCpf = userEmail ? userEmail.split('@')[0] : '';
    if (!cleanCpf && !userEmail) return;

    if (isUserAdmin(targetUser)) {
      setDbIsAdmin(true);
      setIsExpired(false);
      setTrialInfo({ isTrial: false, remainingDays: 9999, expiresAt: null });
      if (ADMIN_CPF) {
        setLinkedCpf(ADMIN_CPF);
        try { localStorage.setItem('@mura-manager:user-cpf', ADMIN_CPF); } catch {}
      }
      if (ADMIN_EMAIL && targetUser.email !== ADMIN_EMAIL) {
        const fixed = sanitizeAdminUser(targetUser);
        setUser(fixed);
        try { localStorage.setItem('@mura-manager:cached-user', JSON.stringify(fixed)); } catch {}
      }
      return;
    }

    try {
      let rawExpiresAt: string | null = null;
      let clientNome: string | null = null;
      const userKey = targetUser.id || targetUser.email || cleanCpf;
      const storedExpiresAt: string | null = await localforage.getItem(`@mura-manager:locked-trial-expires:${userKey}`);

      if (!isSupabaseConfigured) {
        const localAllowedList = await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs') || [];
        let localData = localAllowedList.find(item => item.cpf === cleanCpf || item.email === userEmail);
        
        if (!localData && userEmail) {
          const initialExpires = storedExpiresAt || new Date(Date.now() + 7 * 86400000).toISOString();
          const tempCpf = Math.floor(10000000000 + Math.random() * 90000000000).toString();
          localData = {
            cpf: tempCpf,
            nome: targetUser.user_metadata?.full_name || userEmail.split('@')[0] || 'Novo Usuário',
            email: userEmail,
            expires_at: initialExpires
          };
          localAllowedList.push(localData);
          await localforage.setItem('@mura-manager:local-allowed-cpfs', localAllowedList);
          await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, initialExpires);
        }
        clientNome = localData?.nome ?? null;
        rawExpiresAt = localData?.expires_at ?? storedExpiresAt;
      } else {
        const { orFilter, safeEmail, safeCpf } = buildSafeEmailOrCpfFilter(userEmail, cleanCpf);
        // Consulta papel administrativo no banco (profiles) e status em allowed_cpfs (somente SELECT)
        const [{ data: profileData }, queryRes] = await Promise.all([
          targetUser.id
            ? supabase!.from('profiles').select('role, is_admin').eq('id', targetUser.id).maybeSingle()
            : Promise.resolve({ data: null }),
          (async () => {
            if (!orFilter && !safeEmail && !safeCpf) {
              return { data: null, error: null };
            }
            let query = supabase!.from('allowed_cpfs').select('cpf, expires_at, email, nome, role, is_admin');
            if (orFilter) {
              query = query.or(orFilter);
            } else if (safeEmail) {
              query = query.ilike('email', safeEmail);
            } else if (safeCpf) {
              query = query.eq('cpf', safeCpf);
            }
            return query.maybeSingle();
          })()
        ]);

        const { data, error } = queryRes;

        const hasBackendAdminRole = Boolean(
          targetUser?.app_metadata?.role === 'admin' ||
          (profileData as any)?.role === 'admin' ||
          (profileData as any)?.is_admin === true ||
          (data as any)?.role === 'admin' ||
          (data as any)?.is_admin === true
        );
        if (hasBackendAdminRole) {
          setDbIsAdmin(true);
          setIsExpired(false);
          setTrialInfo({ isTrial: false, remainingDays: 9999, expiresAt: null });
          return;
        }

        if (error) {
          console.error('Erro ao validar acesso do usuário ativo:', error);
          return;
        }

        if (!data && userEmail) {
          // Modo somente leitura: calcula janela de trial localmente a partir de created_at sem escrever em allowed_cpfs
          const initialExpires = storedExpiresAt || (targetUser?.created_at
            ? new Date(new Date(targetUser.created_at).getTime() + 7 * 86400000).toISOString()
            : new Date(Date.now() + 7 * 86400000).toISOString());
          await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, initialExpires);
          rawExpiresAt = initialExpires;
        } else {
          rawExpiresAt = data?.expires_at ?? storedExpiresAt;
          clientNome = data?.nome ?? null;
          if (data?.cpf) {
            const raw = data.cpf.replace(/\D/g, '');
            if (raw.length === 11) {
              setLinkedCpf(raw);
              try { localStorage.setItem('@mura-manager:user-cpf', raw); } catch {}
            }
          }
        }
      }

      let expDateObj = parseIsoDate(rawExpiresAt);

      if (!expDateObj && targetUser?.created_at) {
        const createdAt = parseIsoDate(targetUser.created_at);
        if (createdAt) {
          expDateObj = new Date(createdAt.getTime() + 7 * 24 * 60 * 60 * 1000);
        }
      }

      if (!expDateObj) {
        if (storedExpiresAt) {
          expDateObj = parseIsoDate(storedExpiresAt);
        } else {
          const firstInitExp = new Date(Date.now() + 7 * 86400000).toISOString();
          await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, firstInitExp);
          expDateObj = parseIsoDate(firstInitExp);
        }
      }

      if (expDateObj) {
        const nowMs = Date.now();
        const expMs = expDateObj.getTime();
        const diffMs = expMs - nowMs;
        const expired = diffMs <= 0;

        if (rawExpiresAt) {
          await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, expDateObj.toISOString());
        }

        const isPaidStored = (await localforage.getItem(`@mura-manager:user-is-paid:${userKey}`)) === 'true';
        const isUserPaid = isPaidStored || diffMs > 7.5 * 86400000;
        if (isUserPaid && !isPaidStored) {
          await localforage.setItem(`@mura-manager:user-is-paid:${userKey}`, 'true');
        }

        const daysLeft = expired ? 0 : Math.max(1, Math.ceil(diffMs / (1000 * 60 * 60 * 24)));
        const storedPlan = (await localforage.getItem<string>(`@mura-manager:user-plan:${userKey}`)) || null;
        const detectedPlan = extractPlanFromName(clientNome, daysLeft, storedPlan);

        setIsExpired(expired);
        setTrialInfo(prev => {
          const nextIsTrial = !expired && !isUserPaid;
          const nextIsPaid = isUserPaid && !expired;
          const nextExpiresAt = expDateObj.toISOString();
          const nextPlanType = isUserPaid ? detectedPlan : 'trial';

          if (
            prev.isTrial === nextIsTrial &&
            prev.isPaid === nextIsPaid &&
            prev.remainingDays === daysLeft &&
            prev.expiresAt === nextExpiresAt &&
            prev.planType === nextPlanType
          ) {
            return prev;
          }

          return {
            isTrial: nextIsTrial,
            isPaid: nextIsPaid,
            remainingDays: daysLeft,
            expiresAt: nextExpiresAt,
            planType: nextPlanType
          };
        });
      }
    } catch (err) {
      console.error('Erro de conexão ao validar usuário:', err);
    }
  }

  useEffect(() => {
    if (!isSupabaseConfigured) {
      // Modo Local/Offline Fallback: recupera sessão local mockada se houver
      async function checkLocalSession() {
        try {
          const localSession: any = await localforage.getItem('@mura-manager:local-session');
          if (localSession?.user) {
            const u = sanitizeAdminUser(localSession.user);
            setUser(u);
            setSession(localSession.session);
            await validateUserAccess(u);
          }
        } catch (err) {
          console.error('Erro ao ler sessão local:', err);
        } finally {
          setLoading(false);
        }
      }
      checkLocalSession();
      return;
    }

    // Modo Online com Supabase
    const safetyTimeout = setTimeout(() => {
      setLoading(false);
    }, 1500);

    // 1. Pega a sessão salva e libera o app instantaneamente
    supabase!.auth.getSession().then(async ({ data: { session } }) => {
      const activeSession = session;
      const activeUser = session?.user;

      if (activeSession && activeUser) {
        const u = sanitizeAdminUser(activeUser);
        setSession(activeSession);
        setUser(u);
        if (isUserAdmin(u.email) || isUserAdmin(u.id)) {
          setLinkedCpf(ADMIN_CPF);
          try {
            localStorage.setItem('@mura-manager:user-cpf', ADMIN_CPF);
          } catch {}
        }
        try {
          localStorage.setItem('@mura-manager:cached-user', JSON.stringify(u));
          if (activeSession.access_token) {
            localStorage.setItem('@mura-manager:cached-session', JSON.stringify(activeSession));
          }
        } catch {}
        // Validação em segundo plano sem travar o carregamento da tela
        validateUserAccess(u);
      } else {
        // Se não há sessão remota ativa, limpa qualquer resíduo anterior
        setUser(null);
        setSession(null);
        setLinkedCpf('');
        clearSensitiveAuthCaches();
      }
      setLoading(false);
      clearTimeout(safetyTimeout);
    }).catch(err => {
      console.error('Erro ao buscar sessão do Supabase:', err);
      setLoading(false);
      clearTimeout(safetyTimeout);
    });

    // 2. Escuta mudanças de estado (login, token refresh, logout, recuperação de senha)
    const { data: { subscription } } = supabase!.auth.onAuthStateChange((_event, session) => {
      if (_event === 'PASSWORD_RECOVERY') {
        setIsPasswordRecovery(true);
      }
      if (_event === 'SIGNED_OUT' || !session) {
        setUser(null);
        setSession(null);
        setLinkedCpf('');
        setDbIsAdmin(false);
        clearSensitiveAuthCaches();
        localforage.removeItem('@mura-manager:local-session').catch(() => {});
        if (typeof window !== 'undefined' && _event === 'SIGNED_OUT') {
          window.dispatchEvent(new CustomEvent('mura-user-signed-out'));
        }
        setLoading(false);
        return;
      }
      setSession(session);
      if (session?.user) {
        const u = sanitizeAdminUser(session.user);
        setUser((prevUser: any) => {
          if (prevUser && prevUser.id === u.id && prevUser.email === u.email) {
            return prevUser;
          }
          if (prevUser && prevUser.id && prevUser.id !== u.id) {
            haltAndInvalidateSync(prevUser.id);
            clearSensitiveAuthCaches();
          }
          return u;
        });
        try {
          localStorage.setItem('@mura-manager:cached-user', JSON.stringify(u));
          if (session.access_token) {
            localStorage.setItem('@mura-manager:cached-session', JSON.stringify(session));
          }
          if (isUserAdmin(u.email) || isUserAdmin(u.id)) {
            localStorage.setItem('@mura-manager:user-cpf', ADMIN_CPF);
            setLinkedCpf(ADMIN_CPF);
          } else {
            const currentCpf = localStorage.getItem('@mura-manager:user-cpf');
            if (currentCpf === ADMIN_CPF) {
              localStorage.removeItem('@mura-manager:user-cpf');
              setLinkedCpf('');
            }
          }
        } catch {}
        validateUserAccess(u);
      }
      setLoading(false);
    });

    return () => {
      subscription.unsubscribe();
      clearTimeout(safetyTimeout);
    };
  }, []);

  const signIn = async (identifier: string, passwordInput?: string) => {
    const isEmail = identifier.includes('@');
    const cleanId = isEmail ? identifier.trim() : identifier.replace(/\D/g, '');

    if (!isEmail && cleanId.length !== 11) {
      return { error: { message: 'Por favor, insira um CPF válido com 11 dígitos ou um e-mail válido.' } };
    }

    const isAdminSignIn = Boolean(
      isUserAdmin(identifier) ||
      isUserAdmin(cleanId) ||
      (ADMIN_CPF && cleanId === ADMIN_CPF) ||
      (ADMIN_EMAIL && cleanId.toLowerCase() === ADMIN_EMAIL.toLowerCase())
    );

    if (isAdminSignIn) {
      if (!passwordInput || !passwordInput.trim()) {
        return { error: { message: 'A senha de acesso é obrigatória para autenticar o administrador.' } };
      }

      if (isSupabaseConfigured) {
        const candidateEmails = [
          ADMIN_EMAIL,
          ADMIN_AUTH_EMAIL,
          ADMIN_CPF ? `${ADMIN_CPF}@mura.com` : ''
        ].filter(Boolean);

        let loggedData: any = null;
        let lastAuthError: any = null;
        for (const email of candidateEmails) {
          try {
            const { data, error } = await supabase!.auth.signInWithPassword({
              email,
              password: passwordInput
            });
            if (!error && data?.session) {
              loggedData = data;
              break;
            } else if (error) {
              lastAuthError = error;
            }
          } catch (err) {
            lastAuthError = err;
          }
        }

        if (loggedData?.session) {
          const sanitizedUser = sanitizeAdminUser(loggedData.user);
          setSession(loggedData.session);
          setUser(sanitizedUser);
          setLinkedCpf(ADMIN_CPF);
          try {
            localStorage.setItem('@mura-manager:cached-user', JSON.stringify(sanitizedUser));
            localStorage.setItem('@mura-manager:cached-session', JSON.stringify(loggedData.session));
            localStorage.setItem('@mura-manager:user-cpf', ADMIN_CPF);
          } catch {}
          await validateUserAccess(sanitizedUser);
          return { error: null };
        }

        if (lastAuthError) {
          return { error: { message: lastAuthError.message || 'Credenciais de administrador inválidas.' } };
        }
      }

      // Se offline ou não configurado
      return { error: { message: 'Erro ao autenticar administrador no servidor Supabase. Verifique sua conexão e tente novamente.' } };
    }

    // ══════════════════════════════════════════════════════
    // SEGURANÇA: EXIGÊNCIA ESTRITA DE SENHA PARA USUÁRIOS
    // ══════════════════════════════════════════════════════
    if (!passwordInput || !passwordInput.trim()) {
      return { error: { message: 'A senha de acesso é obrigatória para realizar o login.' } };
    }

    // ══════════════════════════════════════════════════════
    // MODO LOCAL (sem Supabase)
    // ══════════════════════════════════════════════════════
    if (!isSupabaseConfigured) {
      const localAllowedList =
        (await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs')) || [];
      const localData = localAllowedList.find(
        (item) => item.cpf === cleanId || item.email?.toLowerCase() === cleanId.toLowerCase()
      );

      if (!localData) {
        return { error: { message: 'Este usuário não está cadastrado no sistema local.' } };
      }
      if (localData.expires_at && new Date(localData.expires_at) < new Date()) {
        return { error: { message: 'Seu acesso expirou. Entre em contato com o administrador para renovar.' } };
      }
      if (localData.passwordHash) {
        const computedHash = await hashLocalPassword(passwordInput, localData.cpf || localData.email || '');
        if (localData.passwordHash !== computedHash) {
          return { error: { message: 'Senha incorreta.' } };
        }
      }

      const mockSession = {
        session: { access_token: 'mock-token' },
        user:    { id: `local-${localData.cpf || localData.email}`, email: localData.email || `${localData.cpf}@mura.com` },
      };
      await localforage.setItem('@mura-manager:local-session', mockSession);
      setUser(mockSession.user);
      setSession(mockSession.session);
      return { error: null };
    }

    // ══════════════════════════════════════════════════════
    // MODO ONLINE — Usuário Regular
    // ══════════════════════════════════════════════════════
    let resolvedEmail = '';

    if (isEmail) {
      resolvedEmail = cleanId.toLowerCase();
    } else {
      // Login com CPF: descobre o e-mail cadastrado
      const { data: allowedData, error: allowedError } = await supabase!
        .from('allowed_cpfs')
        .select('cpf, expires_at, email')
        .eq('cpf', cleanId)
        .maybeSingle();

      if (allowedError) {
        return { error: { message: 'Erro ao verificar CPF no servidor. Tente novamente.' } };
      }

      if (!allowedData || !allowedData.email) {
        return { 
          error: { 
            message: 'Nenhuma conta vinculada a este CPF foi encontrada. Se você ainda está no período gratuito de 7 dias, entre com seu e-mail cadastrado.' 
          } 
        };
      }

      resolvedEmail = allowedData.email.toLowerCase();
    }

    try {
      const { data, error } = await supabase!.auth.signInWithPassword({ 
        email: resolvedEmail, 
        password: passwordInput 
      });

      if (!error && data.session) {
        const isAdm = isUserAdmin(data.user.email) || isUserAdmin(data.user.id);
        if (!isAdm) {
          try {
            const currentCpf = localStorage.getItem('@mura-manager:user-cpf');
            if (currentCpf === ADMIN_CPF) {
              localStorage.removeItem('@mura-manager:user-cpf');
              setLinkedCpf('');
            }
          } catch {}
        }
        setSession(data.session);
        setUser(data.user);
        try {
          localStorage.setItem('@mura-manager:cached-user', JSON.stringify(data.user));
          if (data.session.access_token) {
            localStorage.setItem('@mura-manager:cached-session', JSON.stringify(data.session));
          }
        } catch {}
        validateUserAccess(data.user);
        return { error: null };
      }

      return { error: error || { message: 'E-mail, CPF ou senha incorretos.' } };
    } catch (err: any) {
      return { error: err };
    }
  };

  // ══════════════════════════════════════════════════════
  // RECUPERAÇÃO DE SENHA POR EMAIL OU CPF
  // ══════════════════════════════════════════════════════
  const sendPasswordReset = async (identifier: string): Promise<{ error: any; email?: string }> => {
    if (!isSupabaseConfigured) {
      return { error: { message: 'Recuperação de senha não disponível no modo offline.' } };
    }

    const clean = identifier.trim().toLowerCase();
    const isEmail = clean.includes('@');
    let targetEmail = clean;

    if (!isEmail) {
      const cleanCpf = clean.replace(/\D/g, '');
      if (cleanCpf === ADMIN_CPF) {
        targetEmail = ADMIN_EMAIL;
      } else {
        const { data, error } = await supabase!
          .from('allowed_cpfs')
          .select('email')
          .eq('cpf', cleanCpf)
          .maybeSingle();

        if (error || !data?.email) {
          return { 
            error: { 
              message: 'Nenhum e-mail vinculado a este CPF foi encontrado. Se você ainda não cadastrou o CPF, informe seu e-mail de cadastro.' 
            } 
          };
        }
        targetEmail = data.email.toLowerCase();
      }
    }

    try {
      const { error } = await supabase!.auth.resetPasswordForEmail(targetEmail, {
        redirectTo: `${window.location.origin}/`
      });

      if (error) {
        return { error };
      }

      // Mascara o e-mail para exibição segura (ex: g***l@gmail.com)
      const parts = targetEmail.split('@');
      const userPart = parts[0];
      const domain = parts[1] || 'email.com';
      const maskedUser = userPart.length > 2 
        ? `${userPart[0]}***${userPart[userPart.length - 1]}` 
        : `${userPart[0]}***`;
      const maskedEmail = `${maskedUser}@${domain}`;

      return { error: null, email: maskedEmail };
    } catch (err: any) {
      return { error: err };
    }
  };

  // ══════════════════════════════════════════════════════
  // DEFINIR NOVA SENHA (APÓS CLICAR NO LINK DO EMAIL)
  // ══════════════════════════════════════════════════════
  const updatePassword = async (newPassword: string) => {
    if (!isSupabaseConfigured) {
      return { error: { message: 'Operação não suportada no modo offline.' } };
    }

    try {
      const { error } = await supabase!.auth.updateUser({ password: newPassword });
      if (!error) {
        setIsPasswordRecovery(false);
      }
      return { error };
    } catch (err: any) {
      return { error: err };
    }
  };

  // ══════════════════════════════════════════════════════
  // VINCULAR CPF AO USUÁRIO NO MOMENTO DO PAGAMENTO
  // ══════════════════════════════════════════════════════
  const linkCpfToUser = async (cpfInput: string) => {
    const cleanCpf = cpfInput.replace(/\D/g, '');
    if (cleanCpf.length !== 11) {
      return { error: { message: 'CPF inválido. Digite os 11 dígitos do CPF.' } };
    }

    const emailToUse = user?.email?.toLowerCase().trim();
    if (!emailToUse) {
      return { error: { message: 'Nenhum usuário logado para vincular o CPF.' } };
    }

    if (ADMIN_CPF && cleanCpf === ADMIN_CPF && ADMIN_EMAIL && emailToUse !== ADMIN_EMAIL.toLowerCase()) {
      return { error: { message: 'Este CPF é de uso exclusivo da administração.' } };
    }

    try {
      if (isSupabaseConfigured) {
        // Somente leitura em allowed_cpfs: verifica se o CPF já pertence a outro usuário
        const { data: existing } = await supabase!
          .from('allowed_cpfs')
          .select('email')
          .eq('cpf', cleanCpf)
          .neq('email', emailToUse)
          .maybeSingle();

        if (existing) {
          return { error: { message: 'Este CPF já está associado a outra conta do Mura Manager.' } };
        }

        // Vincula o CPF aos metadados do próprio usuário autenticado no Supabase Auth
        await supabase!.auth.updateUser({
          data: { cpf: cleanCpf }
        }).catch(() => {});
      } else {
        const localList = await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs') || [];
        const existingLocal = localList.find(item => item.cpf === cleanCpf && item.email?.toLowerCase() !== emailToUse);
        if (existingLocal) {
          return { error: { message: 'Este CPF já está associado a outra conta.' } };
        }
        const idx = localList.findIndex(item => item.email?.toLowerCase() === emailToUse);
        if (idx >= 0) {
          localList[idx].cpf = cleanCpf;
        } else {
          localList.push({ email: emailToUse, cpf: cleanCpf });
        }
        await localforage.setItem('@mura-manager:local-allowed-cpfs', localList);
      }

      setLinkedCpf(cleanCpf);
      try { localStorage.setItem('@mura-manager:user-cpf', cleanCpf); } catch {}
      return { error: null };
    } catch (err: any) {
      return { error: err };
    }
  };

  const signOut = async () => {
    // Stage 2.2A: Invalida imediatamente requisições e época de sync para isolamento total da conta.
    // Passa o UID real da sessão (session.user.id) em vez do ID sanitizado do user object,
    // para garantir que a mensagem de invalidação identifique a sessão real que está sendo encerrada.
    const realSessionUid = (session as any)?.user?.id || user?.id;
    haltAndInvalidateSync(realSessionUid);

    // 1. Resposta instantânea (0ms): desconecta da UI imediatamente
    setUser(null);
    setSession(null);
    setLinkedCpf('');
    setDbIsAdmin(false);

    // 2. Limpa cache local estrito de sessão e metadados do criador
    clearSensitiveAuthCaches();
    try {
      await localforage.removeItem('@mura-manager:local-session');
    } catch (err) {
      console.error('Erro ao limpar cache local de sessão:', err);
    }

    // 3. Notifica a aplicação para resetar o estado em memória e prevenir contaminação entre contas
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('mura-user-signed-out'));
    }

    // 4. Notifica o Supabase em segundo plano sem travar a navegação
    if (supabase) {
      supabase.auth.signOut().catch(err => {
        console.error('Erro ao deslogar do Supabase:', err);
      });
    }
  };

  const getCpf = () => {
    if (linkedCpf) return linkedCpf;
    if (user?.email && user.email.includes('@mura.com')) {
      return user.email.split('@')[0].replace(/\D/g, '');
    }
    try {
      const stored = localStorage.getItem('@mura-manager:user-cpf');
      if (stored) {
        // Se há um usuário logado que NÃO é admin, um CPF de admin no storage é resíduo e deve ser purgado
        if (user && !isUserAdmin(user.email) && !isUserAdmin(user.id) && stored === ADMIN_CPF) {
          localStorage.removeItem('@mura-manager:user-cpf');
          return '';
        }
        return stored;
      }
    } catch {}
    return '';
  };

  /**
   * Consulta somente leitura (SELECT) do status da assinatura no servidor.
   * A liberação/extensão de dias é responsabilidade exclusiva do backend (Webhook Mercado Pago -> service_role).
   */
  const refreshSubscriptionStatus = useCallback(async (): Promise<{ active: boolean; expiresAt: string | null }> => {
    if (!user) return { active: false, expiresAt: null };
    await validateUserAccess(user);

    const userEmail = user.email?.toLowerCase().trim() || '';
    const cleanCpf = getCpf();
    if (!isSupabaseConfigured) {
      const localList = (await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs')) || [];
      const found = localList.find(
        (item) => (userEmail && item.email?.toLowerCase() === userEmail) || (cleanCpf && item.cpf === cleanCpf)
      );
      const exp = parseIsoDate(found?.expires_at);
      return { active: Boolean(exp && exp.getTime() > Date.now()), expiresAt: found?.expires_at || null };
    }

    const { orFilter, safeEmail, safeCpf } = buildSafeEmailOrCpfFilter(userEmail, cleanCpf);
    let query = supabase!.from('allowed_cpfs').select('expires_at, nome');
    if (orFilter) {
      query = query.or(orFilter);
    } else if (safeEmail) {
      query = query.ilike('email', safeEmail);
    } else if (safeCpf) {
      query = query.eq('cpf', safeCpf);
    } else {
      return { active: false, expiresAt: null };
    }

    const { data } = await query.maybeSingle();
    const exp = parseIsoDate(data?.expires_at);
    const active = Boolean(exp && exp.getTime() > Date.now());
    return { active, expiresAt: data?.expires_at || null };
  }, [user, linkedCpf]);

  // Verificação periódica de acesso (a cada 10 minutos) para capturar aprovações de Webhook do gateway
  useEffect(() => {
    if (!user) return;

    const cleanCpf = getCpf();
    const userEmail = user.email;
    if (!cleanCpf && !userEmail) return;

    if (ADMIN_CPF && cleanCpf === ADMIN_CPF) {
      setDbIsAdmin(true);
      setIsExpired(false);
      setTrialInfo({ isTrial: false, remainingDays: 999, expiresAt: null });
      return;
    }

    async function checkCurrentCpfAccess() {
      try {
        let rawExpiresAt: string | null = null;
        let clientNome: string | null = null;
        const userKey = user.id || user.email || cleanCpf;
        const storedExpiresAt: string | null = await localforage.getItem(`@mura-manager:locked-trial-expires:${userKey}`);

        if (!isSupabaseConfigured) {
          const localAllowedList = await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs') || [];
          let localData = localAllowedList.find(item => item.cpf === cleanCpf || item.email === userEmail);
          
          if (!localData && userEmail) {
            const initialExpires = storedExpiresAt || new Date(Date.now() + 7 * 86400000).toISOString();
            const tempCpf = Math.floor(10000000000 + Math.random() * 90000000000).toString();
            localData = {
              cpf: tempCpf,
              nome: user.user_metadata?.full_name || userEmail.split('@')[0] || 'Novo Usuário',
              email: userEmail,
              expires_at: initialExpires
            };
            localAllowedList.push(localData);
            await localforage.setItem('@mura-manager:local-allowed-cpfs', localAllowedList);
            await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, initialExpires);
          }
          clientNome = localData?.nome ?? null;
          rawExpiresAt = localData?.expires_at ?? storedExpiresAt;
        } else {
          // Validação online no Supabase (somente leitura)
          const { orFilter, safeEmail, safeCpf } = buildSafeEmailOrCpfFilter(userEmail, cleanCpf);
          let data: any = null;
          let error: any = null;

          if (orFilter || safeEmail || safeCpf) {
            let query = supabase!.from('allowed_cpfs').select('cpf, expires_at, email, nome, role, is_admin');

            if (orFilter) {
              query = query.or(orFilter);
            } else if (safeEmail) {
              query = query.ilike('email', safeEmail);
            } else if (safeCpf) {
              query = query.eq('cpf', safeCpf);
            }

            const res = await query.maybeSingle();
            data = res.data;
            error = res.error;
          }

          if (error) {
            console.error('Erro ao validar acesso do usuário ativo:', error);
            return;
          }

          if (user?.app_metadata?.role === 'admin' || (data as any)?.role === 'admin' || (data as any)?.is_admin === true) {
            setDbIsAdmin(true);
            setIsExpired(false);
            setTrialInfo({ isTrial: false, remainingDays: 999, expiresAt: null });
            return;
          }

          if (!data && userEmail) {
            const initialExpires = storedExpiresAt || (user?.created_at 
              ? new Date(new Date(user.created_at).getTime() + 7 * 86400000).toISOString()
              : new Date(Date.now() + 7 * 86400000).toISOString());
            await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, initialExpires);
            rawExpiresAt = initialExpires;
          } else {
            rawExpiresAt = data?.expires_at ?? storedExpiresAt;
            clientNome = data?.nome ?? null;
          }
        }

        // ── Cálculo Rigoroso Travado de Expiração ──
        let expDateObj = parseIsoDate(rawExpiresAt);

        // Se o registro no DB não contiver expiração explícita, calcula a partir do user.created_at (Data de Cadastro)
        if (!expDateObj && user?.created_at) {
          const createdAt = parseIsoDate(user.created_at);
          if (createdAt) {
            expDateObj = new Date(createdAt.getTime() + 7 * 24 * 60 * 60 * 1000);
          }
        }

        // Se ainda não houver expiração, usa o horário gravado na 1ª inicialização da conta
        if (!expDateObj) {
          if (storedExpiresAt) {
            expDateObj = parseIsoDate(storedExpiresAt);
          } else {
            const firstInitExp = new Date(Date.now() + 7 * 86400000).toISOString();
            await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, firstInitExp);
            expDateObj = parseIsoDate(firstInitExp);
          }
        }

        if (expDateObj) {
          const nowMs = Date.now();
          const expMs = expDateObj.getTime();
          const diffMs = expMs - nowMs;
          const expired = diffMs <= 0;

          // Salva no cache local para garantir trava contra desincronizações
          if (rawExpiresAt) {
            await localforage.setItem(`@mura-manager:locked-trial-expires:${userKey}`, expDateObj.toISOString());
          }

          const isPaidStored = (await localforage.getItem(`@mura-manager:user-is-paid:${userKey}`)) === 'true';
          const isUserPaid = isPaidStored || diffMs > 7.5 * 86400000;
          if (isUserPaid && !isPaidStored) {
            await localforage.setItem(`@mura-manager:user-is-paid:${userKey}`, 'true');
          }

          const daysLeft = expired ? 0 : Math.max(1, Math.ceil(diffMs / (1000 * 60 * 60 * 24)));
          const storedPlan = (await localforage.getItem<string>(`@mura-manager:user-plan:${userKey}`)) || null;
          const detectedPlan = extractPlanFromName(clientNome, daysLeft, storedPlan);

          setIsExpired(expired);
          setTrialInfo(prev => {
            const nextIsTrial = !expired && !isUserPaid;
            const nextIsPaid = isUserPaid && !expired;
            const nextExpiresAt = expDateObj.toISOString();
            const nextPlanType = isUserPaid ? detectedPlan : 'trial';

            if (
              prev.isTrial === nextIsTrial &&
              prev.isPaid === nextIsPaid &&
              prev.remainingDays === daysLeft &&
              prev.expiresAt === nextExpiresAt &&
              prev.planType === nextPlanType
            ) {
              return prev;
            }

            return {
              isTrial: nextIsTrial,
              isPaid: nextIsPaid,
              remainingDays: daysLeft,
              expiresAt: nextExpiresAt,
              planType: nextPlanType
            };
          });
        }
      } catch (err) {
        console.error('Erro de conexão ao validar usuário:', err);
      }
    }

    checkCurrentCpfAccess();
    // Verificação periódica a cada 5 minutos
    const interval = setInterval(checkCurrentCpfAccess, 5 * 60 * 1000);

    return () => {
      clearInterval(interval);
    };
  }, [user]);

  const computedIsAdmin = Boolean(
    dbIsAdmin ||
    (user ? isUserAdmin(user) : isUserAdmin(getCpf()))
  );

  const hasModuleAccess = useCallback((module: 'birds' | 'lots' | 'eggs' | 'vitrine' | 'sales'): boolean => {
    // 1. Admin sempre tem acesso completo e irrestrito
    if (computedIsAdmin) {
      return true;
    }
    // 2. Os 7 dias de teste gratuito liberam TUDO
    if (trialInfo?.isTrial && !isExpired) {
      return true;
    }
    // 3. Se expirou, o paywall principal bloqueará
    if (isExpired) {
      return false;
    }
    // 4. Módulo de Aves, Vitrine e Vendas liberados em todos os planos pagos
    if (module === 'birds' || module === 'vitrine' || module === 'sales') {
      return true;
    }
    // 5. Módulo de Lotes e Ovos: liberados no Anual Completo e Mensal Completo
    const currentPlan = trialInfo?.planType;
    if (currentPlan === 'yearly' || currentPlan === 'pro_monthly') {
      return true;
    }
    if (currentPlan === 'monthly') {
      return false;
    }
    // Fallback permissivo caso usuário antigo não tenha tag explícita
    return true;
  }, [user, linkedCpf, trialInfo, isExpired]);

  return (
    <AuthContext.Provider value={{
      user,
      cpf: getCpf(),
      session,
      loading,
      isLocalMode: !isSupabaseConfigured,
      isExpired: computedIsAdmin ? false : isExpired,
      isAdmin: computedIsAdmin,
      trialInfo,
      hasModuleAccess,
      isPasswordRecovery,
      setIsPasswordRecovery,
      signIn,
      sendPasswordReset,
      updatePassword,
      linkCpfToUser,
      refreshSubscriptionStatus,
      signOut
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
