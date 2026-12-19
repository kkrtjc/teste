import { useState, useEffect, useRef } from 'react';
import { 
  X, Check, Copy, CheckCircle2, AlertCircle, Loader2,
  CreditCard, QrCode, ShieldCheck, Star, ArrowRight, ArrowLeft, Zap, ShoppingBag
} from 'lucide-react';
import { useModalScrollLock } from '../hooks/useModalScrollLock';
import { supabase, isSupabaseConfigured } from '../lib/supabaseClient';
import localforage from 'localforage';
import { hashLocalPassword, type SubscriptionPlan } from '../lib/AuthContext';
import { buildSafeEmailOrCpfFilter } from '../lib/postgrestFilter';
import heroBg from '../assets/hero_bg.jpg';
import roosterImg from '../assets/rooster_sticker.png';
import muraLogo from '../assets/mura_logo.jpg';
import pixLogo from '../assets/payments/pix.png';
import visaLogo from '../assets/payments/visa.png';
import mastercardLogo from '../assets/payments/mastercard.png';
import mercadoPagoLogo from '../assets/payments/mercado-pago.png';

const WORKER_URL = (import.meta.env.VITE_WORKER_URL || 'https://mura-api.joaopaulojaguar.workers.dev').replace(/\/+$/, '');
const MP_PUBLIC_KEY = 'APP_USR-2502a3c7-5f59-45b0-8365-1cfcad7b0fa5';

// Validação de CPF real (dígitos verificadores)
function isValidCPF(cpf: string): boolean {
  const clean = cpf.replace(/\D/g, '');
  if (clean.length !== 11) return false;
  if (/^(\d)\1{10}$/.test(clean)) return false;

  let sum = 0;
  for (let i = 0; i < 9; i++) sum += parseInt(clean.charAt(i)) * (10 - i);
  let rev = 11 - (sum % 11);
  if (rev === 10 || rev === 11) rev = 0;
  if (rev !== parseInt(clean.charAt(9))) return false;

  sum = 0;
  for (let i = 0; i < 10; i++) sum += parseInt(clean.charAt(i)) * (11 - i);
  rev = 11 - (sum % 11);
  if (rev === 10 || rev === 11) rev = 0;
  if (rev !== parseInt(clean.charAt(10))) return false;

  return true;
}

// Validação de E-mail
function isValidEmail(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
}

// Validação de Validade de Cartão (MM/AA)
function isValidCardExpiry(exp: string): boolean {
  const [m, y] = exp.split('/');
  if (!m || !y || m.length !== 2 || y.length !== 2) return false;
  const month = parseInt(m, 10);
  if (month < 1 || month > 12) return false;
  const now = new Date();
  const currentYear = now.getFullYear() % 100;
  const currentMonth = now.getMonth() + 1;
  const year = parseInt(y, 10);
  if (year < currentYear) return false;
  if (year === currentYear && month < currentMonth) return false;
  return true;
}

// Detecção pura da bandeira do cartão (0 hooks, ultra veloz)
function getDetectedBrand(cleanCardDigits: string) {
  if (cleanCardDigits.startsWith('4')) return { name: 'Visa', color: 'text-sky-400 bg-sky-500/20 border-sky-500/40' };
  if (/^5[1-5]/.test(cleanCardDigits) || /^2[2-7]/.test(cleanCardDigits)) return { name: 'Mastercard', color: 'text-amber-400 bg-amber-500/20 border-amber-500/40' };
  if (/^(4011|4389|4514|4576|5041|5066|5067|509|6277|6362|6363|650|6516|6550)/.test(cleanCardDigits) || cleanCardDigits.startsWith('6')) return { name: 'Elo', color: 'text-yellow-400 bg-yellow-500/20 border-yellow-500/40' };
  if (/^3[47]/.test(cleanCardDigits)) return { name: 'Amex', color: 'text-emerald-400 bg-emerald-500/20 border-emerald-500/40' };
  return null;
}

export interface LandingCheckoutModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialPlan?: SubscriptionPlan;
  startStep?: 'plans' | 'form';
  signIn?: (identifier: string, pass: string) => Promise<{ error: any }>;
  currentUser?: {
    cpf?: string;
    nome?: string;
    email?: string;
    whatsapp?: string;
  };
  onSuccess?: (plan?: SubscriptionPlan) => void;
}

export function LandingCheckoutModal({
  isOpen,
  onClose,
  initialPlan = 'pro_monthly',
  startStep = 'plans',
  signIn,
  currentUser,
  onSuccess,
}: LandingCheckoutModalProps) {
  useModalScrollLock(isOpen);

  const [selectedPlan, setSelectedPlan] = useState<SubscriptionPlan>(initialPlan || 'pro_monthly');
  const [paymentMethod, setPaymentMethod] = useState<'pix' | 'card'>('pix');

  // Dados da Conta
  const [nome, setNome] = useState('');
  const [email, setEmail] = useState('');
  const [whatsapp, setWhatsapp] = useState('');
  const [cpf, setCpf] = useState('');
  const [senha, setSenha] = useState('');

  // Dados do Cartão
  const [cardNumber, setCardNumber] = useState('');
  const [cardName, setCardName] = useState('');
  const [cardExpiry, setCardExpiry] = useState('');
  const [cardCvv, setCardCvv] = useState('');
  const [cardCpf, setCardCpf] = useState('');
  const [sameAsAccountCpf, setSameAsAccountCpf] = useState(true);
  const [installments, setInstallments] = useState(1);

  // Estados de toque (para feedback inteligente nos inputs)
  const [touched, setTouched] = useState<Record<string, boolean>>({});

  // Estados de Operação
  const [loading, setLoading] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState('');
  const [step, setStep] = useState<'plans' | 'form' | 'pix' | 'success'>(startStep || 'plans');
  const [pixData, setPixData] = useState<any>(null);
  const [generatedPixDetails, setGeneratedPixDetails] = useState<{
    plan: string;
    title: string;
    price: number;
    priceFormatted: string;
  } | null>(null);
  const [copied, setCopied] = useState(false);
  const [syncingStatusMsg, setSyncingStatusMsg] = useState('');
  const [cpfConflict, setCpfConflict] = useState(false);
  const [showRecoveryBox, setShowRecoveryBox] = useState(false);
  const [recoveryEmail, setRecoveryEmail] = useState('');
  const [recoveryStatus, setRecoveryStatus] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle');
  const [recoveryMsg, setRecoveryMsg] = useState('');

  const pollingRef = useRef<any>(null);

  // Limpa estado quando modal abre/fecha ou troca de plano inicial
  useEffect(() => {
    setSelectedPlan(initialPlan || 'pro_monthly');
    setStep(startStep || 'plans');
    setError('');
    setPixData(null);
    setGeneratedPixDetails(null);
    setTouched({});
    setInstallments(1);
    if (pollingRef.current) clearInterval(pollingRef.current);

    if (currentUser) {
      if (currentUser.nome) setNome(currentUser.nome);
      if (currentUser.email) setEmail(currentUser.email);
      if (currentUser.whatsapp) setWhatsapp(currentUser.whatsapp);
      if (currentUser.cpf) setCpf(currentUser.cpf);
    }
  }, [initialPlan, isOpen, currentUser, startStep]);

  // Se o cliente já gerou um PIX e mudar de plano dentro do checkout, invalida o PIX anterior para forçar a geração de um novo com o valor correto
  useEffect(() => {
    if (pixData) {
      setPixData(null);
      setGeneratedPixDetails(null);
      if (pollingRef.current) clearInterval(pollingRef.current);
      setStep('form');
    }
  }, [selectedPlan]);

  useEffect(() => {
    return () => {
      if (pollingRef.current) clearInterval(pollingRef.current);
    };
  }, []);

  // Se o usuário marcar "mesmo CPF da conta", sincroniza
  useEffect(() => {
    if (sameAsAccountCpf && cpf) {
      setCardCpf(cpf);
    }
  }, [cpf, sameAsAccountCpf]);

  if (!isOpen) return null;

  // Todos os planos oficiais com descrições e benefícios detalhados
  const allPlans: Record<SubscriptionPlan, {
    id: SubscriptionPlan;
    title: string;
    originalPrice: string;
    price: number;
    priceFormatted: string;
    discountBadge: string;
    period: string;
    periodLabel: string;
    days: number;
    tag: string;
    highlightBadge?: string;
    isPopular?: boolean;
    isBestValue?: boolean;
    description: string;
    benefits: string[];
  }> = {
    monthly: {
      id: 'monthly',
      title: 'Mensal Comum',
      originalPrice: 'R$ 59,90',
      price: 39.90,
      priceFormatted: 'R$ 39,90',
      discountBadge: '33% OFF',
      period: 'mês',
      periodLabel: '/mês',
      days: 30,
      tag: '[COMUM]',
      description: 'Cadastro completo de aves com anilha, genealogia, ficha compartilhável e vitrine.',
      benefits: [
        'Cadastro ilimitado de aves com anilha, linhagens e baias',
        'Genealogia e ficha completa da ave compartilhável',
        'Vitrine Digital de exposição para compartilhar no WhatsApp',
        'Sincronização em tempo real entre celular e computador'
      ]
    },
    pro_monthly: {
      id: 'pro_monthly',
      title: 'Mensal Completo',
      originalPrice: 'R$ 89,90',
      price: 59.80,
      priceFormatted: 'R$ 59,80',
      discountBadge: '33% OFF',
      period: 'mês',
      periodLabel: '/mês',
      days: 30,
      tag: '[COMPLETO]',
      highlightBadge: 'MAIS ESCOLHIDO',
      isPopular: true,
      description: 'Gestão completa do plantel: Aves + Vitrine + Gestão Financeira de Vendas.',
      benefits: [
        'Tudo do Plano Comum (Aves, Genealogia e Vitrine)',
        'Gestão financeira completa de vendas das aves',
        'Controle de faturamento, recebimentos e recibos em PDF',
        'Alertas automáticos de vacinação e manejo de plantel'
      ]
    },
    yearly: {
      id: 'yearly',
      title: 'Anual Completo',
      originalPrice: 'R$ 717,60',
      price: 567.90,
      priceFormatted: 'R$ 567,90',
      discountBadge: '21% OFF • ECONOMIZE R$ 149,70',
      period: 'ano',
      periodLabel: '/ano (12x R$ 47,32)',
      days: 365,
      tag: '[ANUAL]',
      highlightBadge: 'MELHOR CUSTO-BENEFÍCIO',
      isBestValue: true,
      description: '365 dias de acesso irrestrito com máxima economia e suporte VIP.',
      benefits: [
        'Acesso 100% irrestrito a todos os recursos por 1 ano',
        'Aves, Vitrine + Gestão Financeira de Vendas inclusa',
        'Equivale a apenas R$ 47,32/mês (Até 12x no cartão)',
        'Suporte prioritário VIP direto com o desenvolvedor'
      ]
    }
  };

  const planInfo = allPlans[selectedPlan];

  // Opções de parcelas inteligentes (até 12x no anual, até 4x no mensal)
  const maxInstallments = selectedPlan === 'yearly' ? 12 : 4;
  const installmentOptions = Array.from({ length: maxInstallments }, (_, i) => {
    const num = i + 1;
    const val = (planInfo.price / num).toFixed(2).replace('.', ',');
    return {
      value: num,
      label: num === 1 
        ? `1x de ${planInfo.priceFormatted} (À vista)` 
        : `${num}x de R$ ${val} (Sem acréscimo)`
    };
  });

  // Validações em tempo real para cada campo
  const isNomeValid = nome.trim().split(/\s+/).length >= 2 && nome.trim().length >= 5;
  const isEmailValid = isValidEmail(email);
  const isWhatsappValid = whatsapp.replace(/\D/g, '').length >= 10;
  const isCpfValid = isValidCPF(cpf);
  const isSenhaValid = Boolean(currentUser) || senha.length >= 6;

  // Validações do Cartão
  const cleanCardDigits = cardNumber.replace(/\s/g, '');
  const isCardNumberValid = cleanCardDigits.length >= 15 && cleanCardDigits.length <= 16;
  const isCardNameValid = cardName.trim().split(/\s+/).length >= 2;
  const isCardExpiryValid = isValidCardExpiry(cardExpiry);
  const isCardCvvValid = cardCvv.length >= 3 && cardCvv.length <= 4;
  const isCardCpfValid = isValidCPF(cardCpf);

  // Detecção automática de bandeira (0 hooks, instantâneo)
  const detectedBrand = getDetectedBrand(cleanCardDigits);

  const markTouched = (field: string) => {
    setTouched(prev => ({ ...prev, [field]: true }));
  };

  // Helper pós-aprovação no Mercado Pago:
  // O cliente NUNCA grava em allowed_cpfs nem envia senha para tabelas públicas.
  // A liberação é feita exclusivamente pelo backend (Webhook Mercado Pago -> service_role).
  const handleLiberarConta = async (cleanCpf: string, cleanEmail: string, userSenha: string) => {
    try {
      setSyncingStatusMsg('Pagamento confirmado! Sincronizando sua liberação...');

      if (isSupabaseConfigured) {
        if (!currentUser && userSenha && userSenha.length >= 6) {
          await supabase!.auth.signUp({
            email: cleanEmail,
            password: userSenha,
            options: {
              data: {
                full_name: nome.trim(),
                cpf: cleanCpf,
                plan: selectedPlan
              }
            }
          }).catch(() => {});
        }

        // Retentativa de leitura (SELECT) aguardando o processamento assíncrono do webhook no servidor
        const { orFilter, safeEmail, safeCpf } = buildSafeEmailOrCpfFilter(cleanEmail, cleanCpf);
        if (orFilter || safeEmail || safeCpf) {
          for (let attempt = 0; attempt < 5; attempt++) {
            let statusQuery = supabase!
              .from('allowed_cpfs')
              .select('expires_at');
            if (orFilter) {
              statusQuery = statusQuery.or(orFilter);
            } else if (safeEmail) {
              statusQuery = statusQuery.ilike('email', safeEmail);
            } else if (safeCpf) {
              statusQuery = statusQuery.eq('cpf', safeCpf);
            }
            const { data } = await statusQuery.maybeSingle();

            const expMs = data?.expires_at ? new Date(data.expires_at).getTime() : 0;
            if (expMs > Date.now()) {
              break;
            }
            await new Promise(resolve => setTimeout(resolve, 1500));
          }
        }
      } else {
        const expiresAt = new Date(Date.now() + planInfo.days * 86400000).toISOString();
        const taggedNome = `${nome.trim()} ${planInfo.tag}`.trim();
        const localList = (await localforage.getItem<any[]>('@mura-manager:local-allowed-cpfs')) || [];
        const idx = localList.findIndex(item => item.email === cleanEmail || item.cpf === cleanCpf);
        const existingEntry = idx >= 0 ? localList[idx] : {};
        const entry: any = {
          ...existingEntry,
          cpf: cleanCpf,
          nome: taggedNome,
          email: cleanEmail,
          whatsapp: whatsapp.replace(/\D/g, ''),
          expires_at: expiresAt
        };
        delete entry.senha;
        if (userSenha && userSenha.length >= 6) {
          entry.passwordHash = await hashLocalPassword(userSenha, cleanCpf || cleanEmail);
        }
        if (idx >= 0) localList[idx] = entry;
        else localList.push(entry);
        await localforage.setItem('@mura-manager:local-allowed-cpfs', localList);
      }

      try {
        localStorage.setItem('@mura-manager:user-cpf', cleanCpf);
        localStorage.setItem('@mura-manager:user-plan', selectedPlan);
      } catch {}

      setStep('success');

      setTimeout(async () => {
        if (onSuccess) {
          await onSuccess(selectedPlan);
        } else if (signIn && userSenha) {
          await signIn(cleanEmail, userSenha);
        }
        onClose();
      }, 1800);
    } catch (e) {
      console.error('Erro ao sincronizar conta pós-pagamento:', e);
    } finally {
      setSyncingStatusMsg('');
    }
  };

  const startPolling = (paymentId: string, cleanCpf: string, cleanEmail: string, userSenha: string) => {
    if (pollingRef.current) clearInterval(pollingRef.current);
    let attempts = 0;

    pollingRef.current = setInterval(async () => {
      attempts++;
      if (attempts > 100) {
        if (pollingRef.current) clearInterval(pollingRef.current);
        return;
      }
      try {
        const res = await fetch(`${WORKER_URL}/api/checkout/payment/${paymentId}`);
        const data = await res.json();
        if (data.status === 'approved') {
          if (pollingRef.current) clearInterval(pollingRef.current);
          await handleLiberarConta(cleanCpf, cleanEmail, userSenha);
        }
      } catch (err) {
        console.error('Erro no polling de pagamento:', err);
      }
    }, 3000);
  };

  const handleVerificarManual = async () => {
    if (!pixData?.id) return;
    setVerifying(true);
    setError('');
    const cleanCpf = cpf.replace(/\D/g, '');
    const cleanEmail = email.trim().toLowerCase();

    try {
      const res = await fetch(`${WORKER_URL}/api/checkout/payment/${pixData.id}`);
      const data = await res.json();
      if (data.status === 'approved') {
        if (pollingRef.current) clearInterval(pollingRef.current);
        await handleLiberarConta(cleanCpf, cleanEmail, senha);
      } else {
        setError('O pagamento ainda não foi identificado pelo banco. Aguarde alguns instantes e clique novamente.');
      }
    } catch {
      setError('Erro de conexão ao verificar pagamento. Tente novamente.');
    } finally {
      setVerifying(false);
    }
  };

  const validateCustomer = () => {
    if (!isNomeValid) { setError('Informe seu nome completo (nome e sobrenome).'); return false; }
    if (!isEmailValid) { setError('Informe um e-mail válido (ex: seu@email.com).'); return false; }
    if (!isWhatsappValid) { setError('Informe um número de WhatsApp válido com DDD.'); return false; }
    if (!isCpfValid) { setError('Informe um CPF válido para ativação da sua conta.'); return false; }
    if (!isSenhaValid) { setError('Crie uma senha de acesso com no mínimo 6 caracteres.'); return false; }
    return true;
  };

  const checkCpfExistsBeforeCheckout = async (cleanCpf: string): Promise<boolean> => {
    try {
      const res = await fetch(`${WORKER_URL}/api/checkout/check-cpf?cpf=${encodeURIComponent(cleanCpf)}`);
      if (!res.ok) return false;
      const data = await res.json();
      return Boolean(data?.exists);
    } catch {
      return false;
    }
  };

  const handleSendPasswordRecovery = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanRecEmail = recoveryEmail.trim().toLowerCase();
    if (!cleanRecEmail || !cleanRecEmail.includes('@')) {
      setRecoveryStatus('error');
      setRecoveryMsg('Informe um e-mail válido.');
      return;
    }
    setRecoveryStatus('sending');
    setRecoveryMsg('');
    try {
      if (!isSupabaseConfigured || !supabase) {
        setRecoveryStatus('error');
        setRecoveryMsg('Recuperação indisponível no modo offline.');
        return;
      }
      const { error: recErr } = await supabase.auth.resetPasswordForEmail(cleanRecEmail, {
        redirectTo: typeof window !== 'undefined' ? window.location.origin : undefined,
      });
      if (recErr) {
        setRecoveryStatus('error');
        setRecoveryMsg(recErr.message || 'Erro ao enviar e-mail de recuperação.');
      } else {
        setRecoveryStatus('sent');
        setRecoveryMsg('Enviamos um link de recuperação de senha para o seu e-mail!');
      }
    } catch {
      setRecoveryStatus('error');
      setRecoveryMsg('Erro de conexão ao enviar e-mail de recuperação.');
    }
  };

  const handleGerarPix = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateCustomer()) return;

    setError('');
    setCpfConflict(false);
    setLoading(true);

    const cleanCpf = cpf.replace(/\D/g, '');
    const cleanEmail = email.trim().toLowerCase();

    const cpfAlreadyExists = await checkCpfExistsBeforeCheckout(cleanCpf);
    if (cpfAlreadyExists) {
      setCpfConflict(true);
      setRecoveryEmail(cleanEmail);
      setError('Este CPF já possui uma conta vinculada. Faça login para renovar sua assinatura.');
      setLoading(false);
      return;
    }
    // Chave única dinâmica por tentativa e por valor exato: impede cache de 30min no gateway caso mude de plano
    const idempotencyKey = `pix-${cleanCpf}-${planInfo.price.toFixed(2)}-${Date.now()}`;

    try {
      const res = await fetch(`${WORKER_URL}/api/checkout/pix`, {
        method: 'POST',
        headers: { 
          'Content-Type': 'application/json',
          'X-Idempotency-Key': idempotencyKey
        },
        body: JSON.stringify({
          items: [{
            id: `plano_${selectedPlan}`,
            title: `Mura Manager - ${planInfo.title}`,
            price: planInfo.price
          }],
          customer: {
            name: nome.trim(),
            email: cleanEmail,
            cpf: cleanCpf,
            phone: whatsapp.replace(/\D/g, '') || ''
          },
          site: 'mura_app',
          idempotencyKey
        })
      });

      const data = await res.json();
      if (!res.ok || !data.qr_code) {
        setError(data.error || 'Erro ao gerar o código PIX. Verifique os dados informados.');
        setLoading(false);
        return;
      }

      setPixData(data);
      setGeneratedPixDetails({
        plan: selectedPlan,
        title: planInfo.title,
        price: planInfo.price,
        priceFormatted: planInfo.priceFormatted,
      });
      setStep('pix');
      startPolling(data.id, cleanCpf, cleanEmail, senha);
    } catch {
      setError('Falha de conexão com o gateway de pagamento. Tente novamente.');
    } finally {
      setLoading(false);
    }
  };

  const handlePagarCartao = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateCustomer()) return;

    if (!isCardNumberValid) { setError('Número de cartão de crédito incompleto ou inválido.'); return; }
    if (!isCardNameValid) { setError('Informe o nome completo impresso no cartão de crédito.'); return; }
    if (!isCardExpiryValid) { setError('Validade do cartão expirada ou inválida (MM/AA).'); return; }
    if (!isCardCvvValid) { setError('Código de segurança (CVV) inválido.'); return; }
    if (!isCardCpfValid) { setError('Informe um CPF válido do titular do cartão de crédito.'); return; }

    setError('');
    setLoading(true);

    const cleanAccountCpf = cpf.replace(/\D/g, '');
    const cleanCardholderCpf = cardCpf.replace(/\D/g, '');
    const cleanEmail = email.trim().toLowerCase();
    const cardDigits = cardNumber.replace(/\s/g, '');
    const [expMonth, expYearShort] = cardExpiry.split('/');
    const expYear = expYearShort?.length === 2 ? `20${expYearShort}` : expYearShort;

    try {
      // 1. Tokenização via API oficial do Mercado Pago com o CPF do Titular do Cartão
      const tokenRes = await fetch(
        `https://api.mercadopago.com/v1/card_tokens?public_key=${MP_PUBLIC_KEY}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            card_number: cardDigits,
            cardholder: {
              name: cardName.toUpperCase(),
              identification: { type: 'CPF', number: cleanCardholderCpf },
            },
            security_code: cardCvv,
            expiration_month: Number(expMonth),
            expiration_year: Number(expYear),
          }),
        }
      );

      const tokenData = await tokenRes.json();
      if (!tokenData.id) {
        const errMsg = tokenData.cause?.[0]?.description || tokenData.message || 'Dados do cartão recusados. Verifique número, validade e CVV.';
        setError(errMsg);
        setLoading(false);
        return;
      }

      // 2. Detecta bandeira
      const firstDigit = cardDigits[0];
      const paymentMethodId = firstDigit === '4' ? 'visa'
        : firstDigit === '5' ? 'master'
        : firstDigit === '3' ? 'amex'
        : firstDigit === '6' ? 'elo'
        : 'visa';

      // 3. Processa no Worker
      // Se for plano mensal (comum ou completo), cria Assinatura Recorrente Automática via Preapproval
      const isSubscription = selectedPlan === 'monthly' || selectedPlan === 'pro_monthly';
      const endpoint = isSubscription 
        ? `${WORKER_URL}/api/checkout/subscription` 
        : `${WORKER_URL}/api/checkout/card`;

      const payload = isSubscription ? {
        items: [{
          id: `plano_${selectedPlan}`,
          title: `Mura Manager - ${planInfo.title}`,
          price: planInfo.price
        }],
        customer: {
          name: nome.trim(),
          email: cleanEmail,
          cpf: cleanAccountCpf,
          phone: whatsapp.replace(/\D/g, '') || ''
        },
        token: tokenData.id,
        plan: selectedPlan,
        site: 'mura_app',
      } : {
        items: [{
          id: `plano_${selectedPlan}`,
          title: `Mura Manager - ${planInfo.title}`,
          price: planInfo.price
        }],
        customer: {
          name: nome.trim(),
          email: cleanEmail,
          cpf: cleanAccountCpf,
          phone: whatsapp.replace(/\D/g, '') || ''
        },
        token: tokenData.id,
        installments: Number(installments),
        payment_method_id: paymentMethodId,
        site: 'mura_app',
      };

      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json();

      if (data.status === 'approved' || data.status === 'authorized') {
        await handleLiberarConta(cleanAccountCpf, cleanEmail, senha);
      } else if (data.status === 'in_process' || data.status === 'pending') {
        startPolling(data.id, cleanAccountCpf, cleanEmail, senha);
        setError('O pagamento está sendo processado pela operadora do seu cartão. Aguarde um instante...');
      } else {
        setError(data.status_detail || data.error || 'Pagamento recusado pela operadora. Verifique o limite ou tente outro cartão.');
      }
    } catch (err: any) {
      setError(err.message || 'Erro ao processar cobrança do cartão. Tente novamente.');
    } finally {
      setLoading(false);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  const handleCloseModal = () => {
    if (pollingRef.current) clearInterval(pollingRef.current);
    setPixData(null);
    setGeneratedPixDetails(null);
    setStep(startStep || 'plans');
    setError('');
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 pt-[max(env(safe-area-inset-top),16px)] pb-[max(env(safe-area-inset-bottom),16px)] pl-[max(env(safe-area-inset-left),12px)] pr-[max(env(safe-area-inset-right),12px)] bg-black/85 overflow-hidden touch-none select-none"
      onTouchMove={e => {
        if (e.target === e.currentTarget && e.cancelable) e.preventDefault();
      }}
    >
      <div
        className="w-full max-w-lg sm:max-w-xl md:max-w-2xl rounded-3xl overflow-hidden shadow-2xl bg-[#111116] border border-white/20 my-auto relative transform-gpu flex flex-col max-h-[calc(100dvh-max(env(safe-area-inset-top),16px)-max(env(safe-area-inset-bottom),16px)-24px)] overscroll-contain"
        onClick={e => e.stopPropagation()}
        onTouchMove={e => e.stopPropagation()}
      >
        
        {/* ══════════════════════════════════════════════════════ */}
        {/* FOTO FIXA DE FUNDO: O GALO DA PÁGINA INICIAL          */}
        {/* ══════════════════════════════════════════════════════ */}
        <div 
          aria-hidden="true" 
          className="absolute inset-0 z-0 pointer-events-none overflow-hidden select-none flex items-center justify-end"
        >
          {/* Fundo escuro texturizado heroBg */}
          <img
            src={heroBg}
            alt=""
            fetchPriority="high"
            decoding="async"
            className="absolute inset-0 w-full h-full object-cover opacity-20 scale-105 pointer-events-none"
          />
          {/* O Galo Oficial da Página Inicial (rooster_sticker.png) */}
          <img
            src={roosterImg}
            alt=""
            fetchPriority="high"
            decoding="async"
            className="relative h-[85%] max-h-[520px] w-auto object-contain opacity-50 pointer-events-none select-none translate-x-8 translate-y-4"
          />
          {/* Gradiente sutil para harmonizar com os textos e inputs */}
          <div className="absolute inset-0 bg-gradient-to-r from-[#111116]/95 via-[#111116]/60 to-transparent pointer-events-none" />
          <div className="absolute inset-0 bg-gradient-to-b from-[#111116]/65 via-transparent to-[#111116]/85 pointer-events-none" />
        </div>

        {/* Header do Checkout */}
        <div className="px-5 sm:px-6 py-4 border-b border-white/[0.1] flex justify-between items-center bg-[#15151c]/95 relative z-10">
          <div className="flex items-center gap-3">
            <img 
              src={muraLogo} 
              alt="Mura Manager" 
              className="w-9 h-9 rounded-xl object-cover border border-amber-500/30 shadow-md shadow-amber-500/10" 
            />
            <div>
              <h3 className="font-black text-sm text-white flex items-center gap-1.5">
                <span>Sistema de Gestão Mura</span>
                <span className="text-[9px] px-2 py-0.5 bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 rounded-full font-mono uppercase font-bold">
                  100% Seguro
                </span>
              </h3>
              <p className="text-[10px] text-white/50">Checkout Oficial • Criptografia Bancária SSL</p>
            </div>
          </div>
          <button 
            onClick={handleCloseModal} 
            className="p-1.5 text-white/40 hover:text-white rounded-xl hover:bg-white/5 transition-colors cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        <div className="p-5 sm:p-6 space-y-4 flex-1 overflow-y-auto relative z-10 overscroll-contain modal-scrollable-content">
          
          {/* ══════════════════════════════════════════════════════ */}
          {/* ETAPA 0: ESCOLHA ENTRE OS 3 PLANOS OFICIAIS           */}
          {/* ══════════════════════════════════════════════════════ */}
          {step === 'plans' && (
            <div className="space-y-4 animate-fade-in">
              <div className="text-center space-y-1">
                <span className="text-[10px] font-black uppercase tracking-wider text-amber-400 bg-amber-500/10 px-3 py-0.5 rounded-full border border-amber-500/20 inline-block font-mono">
                  Escolha Seu Acesso
                </span>
                <h3 className="text-base sm:text-xl font-black text-white">
                  Escolha o Plano Ideal para seu Criatório
                </h3>
                <p className="text-[11px] sm:text-xs text-white/60 max-w-md mx-auto leading-relaxed">
                  Compare as 3 opções abaixo e selecione a que melhor combina com a sua criação:
                </p>
              </div>

              {/* Lista dos 3 Planos em cards interativos */}
              <div className="space-y-3">
                {(Object.values(allPlans) as typeof allPlans[SubscriptionPlan][]).map((p) => {
                  const isSelected = selectedPlan === p.id;
                  const isYearly = p.id === 'yearly';

                  return (
                    <div
                      key={p.id}
                      onClick={() => setSelectedPlan(p.id)}
                      className={`p-3.5 sm:p-4 rounded-2xl border transition-all cursor-pointer relative overflow-hidden ${
                        isSelected
                          ? isYearly
                            ? 'bg-gradient-to-r from-emerald-500/15 via-emerald-500/5 to-black/90 border-emerald-400 ring-2 ring-emerald-400/30 shadow-lg shadow-emerald-500/15'
                            : 'bg-gradient-to-r from-amber-500/15 via-amber-500/5 to-black/90 border-amber-400 ring-2 ring-amber-400/30 shadow-lg shadow-amber-500/15'
                          : 'bg-black/50 border-white/10 hover:border-white/20 hover:bg-black/70'
                      }`}
                    >
                      {/* Top badges + radio indicator */}
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {p.highlightBadge && (
                            <span className={`text-[8.5px] font-black uppercase px-2 py-0.5 rounded-full ${
                              isYearly 
                                ? 'bg-emerald-500 text-black shadow-sm'
                                : 'bg-gradient-to-r from-amber-400 to-amber-500 text-black shadow-sm'
                            }`}>
                              {p.highlightBadge}
                            </span>
                          )}
                          <span className="text-[8.5px] font-bold uppercase text-white/50 bg-white/5 px-2 py-0.5 rounded-full border border-white/10">
                            {p.tag}
                          </span>
                          <span className="text-[8.5px] font-mono font-bold text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded-full border border-emerald-500/20">
                            {p.discountBadge}
                          </span>
                        </div>

                        {/* Radio indicador de seleção */}
                        <div className={`w-5 h-5 rounded-full border flex items-center justify-center shrink-0 transition-all ${
                          isSelected
                            ? isYearly
                              ? 'border-emerald-400 bg-emerald-400 text-black'
                              : 'border-amber-400 bg-amber-400 text-black'
                            : 'border-white/30 bg-white/5'
                        }`}>
                          {isSelected && <Check size={12} className="stroke-[3]" />}
                        </div>
                      </div>

                      {/* Título e Preço */}
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <h4 className="text-sm sm:text-base font-black text-white">{p.title}</h4>
                          <p className="text-[11px] text-white/60 mt-0.5">{p.description}</p>
                        </div>

                        <div className="text-right shrink-0">
                          <span className="text-[11px] line-through text-white/40 block">
                            {p.originalPrice}
                          </span>
                          <div className="flex items-baseline justify-end gap-1">
                            <span className={`text-xl sm:text-2xl font-black tracking-tight ${
                              isSelected ? (isYearly ? 'text-emerald-400' : 'text-amber-400') : 'text-white'
                            }`}>
                              {p.priceFormatted}
                            </span>
                            <span className="text-[10px] text-white/50 font-bold">/{p.period}</span>
                          </div>
                          {isYearly && (
                            <span className="text-[9.5px] text-emerald-400 font-bold block mt-0.5">
                              12x de R$ 47,32
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Benefícios */}
                      <div className="mt-2.5 pt-2 border-t border-white/[0.08] grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                        {p.benefits.map((b, idx) => (
                          <div key={idx} className="flex items-center gap-1.5 text-[11px] text-white/80">
                            <Check size={11} className={`shrink-0 ${isSelected ? (isYearly ? 'text-emerald-400' : 'text-amber-400') : 'text-white/40'}`} />
                            <span className="truncate">{b}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Botão de prosseguir para o formulário */}
              <div className="pt-2">
                <button
                  type="button"
                  onClick={() => setStep('form')}
                  className={`w-full py-3.5 px-4 rounded-2xl font-black text-xs sm:text-sm uppercase tracking-wide flex items-center justify-center gap-2 active:scale-95 transition-all shadow-xl cursor-pointer ${
                    selectedPlan === 'yearly'
                      ? 'bg-gradient-to-r from-emerald-500 to-emerald-400 hover:from-emerald-400 hover:to-emerald-300 text-black shadow-emerald-500/20'
                      : 'bg-gradient-to-r from-amber-500 to-amber-400 hover:from-amber-400 hover:to-amber-300 text-black shadow-amber-500/20'
                  }`}
                >
                  <span>Continuar com {allPlans[selectedPlan].title} ({allPlans[selectedPlan].priceFormatted})</span>
                  <ArrowRight size={16} />
                </button>

                <p className="text-[10px] text-center text-white/40 mt-2 flex items-center justify-center gap-1">
                  <ShieldCheck size={12} className="text-emerald-400" />
                  <span>Liberação imediata via Pix ou Cartão em até 12x • Criptografia Bancária SSL</span>
                </p>
              </div>
            </div>
          )}

          {/* ══════════════════════════════════════════════════════ */}
          {/* ETAPA 1: FORMULÁRIO DE DADOS E PAGAMENTO              */}
          {/* ══════════════════════════════════════════════════════ */}
          {step === 'form' && (
            <div className="space-y-4 animate-fade-in">
              {/* Barra superior de retorno / troca rápida de plano */}
              <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 pb-1 border-b border-white/10">
                <button
                  type="button"
                  onClick={() => setStep('plans')}
                  className="flex items-center gap-1.5 text-xs font-bold text-amber-400 hover:text-amber-300 transition-colors cursor-pointer w-fit py-1"
                >
                  <ArrowLeft size={14} />
                  <span>← Ver todos os 3 planos</span>
                </button>

                {/* Mini-pills de seleção rápida de plano */}
                <div className="flex items-center gap-1 bg-black/40 p-1 rounded-xl border border-white/10 self-start sm:self-auto overflow-x-auto max-w-full">
                  {(['monthly', 'pro_monthly', 'yearly'] as SubscriptionPlan[]).map(pId => (
                    <button
                      key={pId}
                      type="button"
                      onClick={() => setSelectedPlan(pId)}
                      className={`px-2 py-1 rounded-lg text-[10px] font-bold transition-all cursor-pointer whitespace-nowrap ${
                        selectedPlan === pId
                          ? pId === 'yearly'
                            ? 'bg-emerald-500 text-black shadow-sm font-black'
                            : 'bg-amber-500 text-black shadow-sm font-black'
                          : 'text-white/60 hover:text-white'
                      }`}
                    >
                      {pId === 'monthly' ? 'Comum R$ 39,90' : pId === 'pro_monthly' ? 'Completo R$ 59,80' : 'Anual R$ 567,90'}
                    </button>
                  ))}
                </div>
              </div>

              {/* CARD DE PLANO SELECIONADO (RESUMO + BENEFÍCIOS) */}
              <div className="p-3.5 sm:p-4 rounded-2xl bg-black/60 border border-amber-500/40 shadow-lg space-y-2.5">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-[9px] font-black uppercase tracking-wider text-amber-400 bg-amber-500/15 px-2 py-0.5 rounded-full border border-amber-500/30">
                        Plano Selecionado
                      </span>
                      <span className="text-[9px] font-black uppercase tracking-wider text-emerald-400 bg-emerald-500/15 px-2 py-0.5 rounded-full border border-emerald-500/30 font-mono">
                        {planInfo.discountBadge}
                      </span>
                    </div>
                    <h4 className="text-base sm:text-lg font-black text-white mt-1">{planInfo.title}</h4>
                  </div>

                  {/* Preço com ancoragem / corte */}
                  <div className="text-right">
                    <span className="text-xs line-through text-white/40 font-bold block">
                      {planInfo.originalPrice}
                    </span>
                    <div className="flex items-baseline justify-end gap-1">
                      <span className="text-xl sm:text-2xl font-black text-amber-400 tracking-tight">
                        {planInfo.priceFormatted}
                      </span>
                      <span className="text-[10px] text-white/50 font-bold">/{planInfo.period}</span>
                    </div>
                  </div>
                </div>

                {/* Lista resumida de benefícios */}
                <div className="pt-2 border-t border-white/[0.1] space-y-1">
                  {planInfo.benefits.map((b, idx) => (
                    <div key={idx} className="flex items-center gap-2 text-[11px] text-white/90">
                      <div className="w-3.5 h-3.5 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center shrink-0">
                        <Check size={8} className="text-emerald-400" />
                      </div>
                      <span>{b}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* MENSAGEM DE ERRO */}
              {error && (
                <div className="p-3 rounded-xl text-xs font-bold flex flex-col gap-2 bg-red-500/15 border border-red-500/30 text-red-400">
                  <div className="flex items-center gap-2">
                    <AlertCircle size={15} className="shrink-0" />
                    <span>{error}</span>
                  </div>
                  {cpfConflict && (
                    <button
                      type="button"
                      onClick={() => {
                        setShowRecoveryBox(prev => !prev);
                        setRecoveryStatus('idle');
                        setRecoveryMsg('');
                      }}
                      className="text-left text-[11px] underline text-amber-400 hover:text-amber-300 font-bold cursor-pointer"
                    >
                      ou clique aqui para recuperar sua senha.
                    </button>
                  )}
                </div>
              )}

              {cpfConflict && showRecoveryBox && (
                <form
                  onSubmit={handleSendPasswordRecovery}
                  className="p-3 rounded-xl bg-white/[0.04] border border-amber-500/30 space-y-2"
                >
                  <p className="text-[11px] font-bold text-amber-400">Recuperar senha da sua conta</p>
                  <p className="text-[10px] text-white/60">
                    Informe o e-mail cadastrado para enviarmos as instruções de redefinição de senha.
                  </p>
                  <div className="flex gap-2">
                    <input
                      type="email"
                      required
                      placeholder="seu@email.com"
                      value={recoveryEmail}
                      onChange={e => setRecoveryEmail(e.target.value)}
                      className="flex-1 bg-black/60 border border-white/15 rounded-lg px-2.5 py-2 text-xs text-white outline-none focus:border-amber-500"
                    />
                    <button
                      type="submit"
                      disabled={recoveryStatus === 'sending'}
                      className="px-3 py-2 rounded-lg text-[11px] font-black uppercase bg-amber-500 hover:bg-amber-400 text-black disabled:opacity-50 cursor-pointer"
                    >
                      {recoveryStatus === 'sending' ? 'Enviando...' : 'Enviar'}
                    </button>
                  </div>
                  {recoveryMsg && (
                    <p className={`text-[10px] font-bold ${recoveryStatus === 'sent' ? 'text-emerald-400' : 'text-red-400'}`}>
                      {recoveryMsg}
                    </p>
                  )}
                </form>
              )}
              {/* Formulário Principal */}
              <form onSubmit={paymentMethod === 'pix' ? handleGerarPix : handlePagarCartao} className="space-y-3">
                
                {/* Nome Completo */}
                <div className="space-y-1">
                  <div className="flex justify-between items-center">
                    <label className="text-[10px] font-bold text-white/50 uppercase">Nome Completo</label>
                    {touched.nome && (
                      <span className={`text-[9px] font-bold ${isNomeValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                        {isNomeValid ? '✓ Válido' : 'Nome e sobrenome'}
                      </span>
                    )}
                  </div>
                  <div className="relative">
                    <input
                      type="text"
                      required
                      placeholder="Seu nome completo"
                      value={nome}
                      onBlur={() => markTouched('nome')}
                      onChange={e => setNome(e.target.value)}
                      className={`w-full bg-black/60 border rounded-xl p-2.5 text-xs text-white outline-none transition-colors ${
                        touched.nome 
                          ? isNomeValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                          : 'border-white/[0.15] focus:border-amber-500'
                      }`}
                    />
                    {isNomeValid && (
                      <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                    )}
                  </div>
                </div>

                {/* E-mail e WhatsApp */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <div className="flex justify-between items-center">
                      <label className="text-[10px] font-bold text-white/50 uppercase">E-mail</label>
                      {touched.email && (
                        <span className={`text-[9px] font-bold ${isEmailValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                          {isEmailValid ? '✓ Válido' : 'E-mail incorreto'}
                        </span>
                      )}
                    </div>
                    <div className="relative">
                      <input
                        type="email"
                        required
                        placeholder="seu@email.com"
                        value={email}
                        onBlur={() => markTouched('email')}
                        onChange={e => setEmail(e.target.value)}
                        className={`w-full bg-black/60 border rounded-xl p-2.5 text-xs text-white outline-none transition-colors ${
                          touched.email 
                            ? isEmailValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                            : 'border-white/[0.15] focus:border-amber-500'
                        }`}
                      />
                      {isEmailValid && (
                        <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                      )}
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between items-center">
                      <label className="text-[10px] font-bold text-white/50 uppercase">WhatsApp</label>
                      {touched.whatsapp && (
                        <span className={`text-[9px] font-bold ${isWhatsappValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                          {isWhatsappValid ? '✓ Válido' : 'Com DDD'}
                        </span>
                      )}
                    </div>
                    <div className="relative">
                      <input
                        type="text"
                        placeholder="(00) 00000-0000"
                        value={whatsapp}
                        onBlur={() => markTouched('whatsapp')}
                        onChange={e => {
                          const clean = e.target.value.replace(/\D/g, '').slice(0, 11);
                          if (clean.length <= 2) setWhatsapp(clean);
                          else if (clean.length <= 7) setWhatsapp(`(${clean.slice(0, 2)}) ${clean.slice(2)}`);
                          else setWhatsapp(`(${clean.slice(0, 2)}) ${clean.slice(2, 7)}-${clean.slice(7)}`);
                        }}
                        className={`w-full bg-black/60 border rounded-xl p-2.5 text-xs text-white outline-none transition-colors ${
                          touched.whatsapp 
                            ? isWhatsappValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                            : 'border-white/[0.15] focus:border-amber-500'
                        }`}
                      />
                      {isWhatsappValid && (
                        <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                      )}
                    </div>
                  </div>
                </div>

                {/* CPF da Conta e Senha */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <div className="flex justify-between items-center">
                      <label className="text-[10px] font-bold text-white/50 uppercase">CPF da Conta (Criador)</label>
                      {touched.cpf && (
                        <span className={`text-[9px] font-bold ${isCpfValid ? 'text-emerald-400' : 'text-red-400'}`}>
                          {isCpfValid ? '✓ CPF Válido' : 'CPF Inválido'}
                        </span>
                      )}
                    </div>
                    <div className="relative">
                      <input
                        type="text"
                        required
                        placeholder="000.000.000-00"
                        value={cpf}
                        onBlur={() => markTouched('cpf')}
                        onChange={e => {
                          const clean = e.target.value.replace(/\D/g, '').slice(0, 11);
                          if (clean.length <= 3) setCpf(clean);
                          else if (clean.length <= 6) setCpf(`${clean.slice(0, 3)}.${clean.slice(3)}`);
                          else if (clean.length <= 9) setCpf(`${clean.slice(0, 3)}.${clean.slice(3, 6)}.${clean.slice(6)}`);
                          else setCpf(`${clean.slice(0, 3)}.${clean.slice(3, 6)}.${clean.slice(6, 9)}-${clean.slice(9)}`);
                        }}
                        className={`w-full bg-black/60 border rounded-xl p-2.5 text-xs text-white outline-none font-mono text-center font-bold tracking-wider transition-colors ${
                          touched.cpf 
                            ? isCpfValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-red-500/50 focus:border-red-500'
                            : 'border-white/[0.15] focus:border-amber-500'
                        }`}
                      />
                      {isCpfValid && (
                        <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                      )}
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between items-center">
                      <label className="text-[10px] font-bold text-white/50 uppercase">
                        {currentUser ? 'Senha de Acesso (Opcional)' : 'Criar Senha de Acesso'}
                      </label>
                      {touched.senha && (
                        <span className={`text-[9px] font-bold ${isSenhaValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                          {isSenhaValid ? '✓ Válida' : 'Mín. 6 dígitos'}
                        </span>
                      )}
                    </div>
                    <div className="relative">
                      <input
                        type="password"
                        required={!currentUser}
                        placeholder={currentUser ? 'Deixe em branco para manter a atual' : 'Mínimo 6 caracteres'}
                        value={senha}
                        onBlur={() => markTouched('senha')}
                        onChange={e => setSenha(e.target.value)}
                        className={`w-full bg-black/60 border rounded-xl p-2.5 text-xs text-white outline-none transition-colors ${
                          touched.senha 
                            ? isSenhaValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                            : 'border-white/[0.15] focus:border-amber-500'
                        }`}
                      />
                      {isSenhaValid && (
                        <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                      )}
                    </div>
                  </div>
                </div>

                {/* ══════════════════════════════════════════════════════ */}
                {/* ESCOLHA DA FORMA DE PAGAMENTO (APÓS PREENCHER DADOS) */}
                {/* ══════════════════════════════════════════════════════ */}
                <div className="pt-2 border-t border-white/[0.1] space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-bold text-white/60 uppercase tracking-wider block">
                      Como deseja pagar?
                    </span>
                    <span className="text-[9px] font-mono text-amber-400 font-bold">
                      {paymentMethod === 'pix' ? 'Aprovação Instantânea' : 'Parcelamento no Cartão'}
                    </span>
                  </div>
                  <div className="flex rounded-xl bg-black/50 p-1 border border-white/[0.15] gap-1">
                    <button
                      type="button"
                      onClick={() => { setPaymentMethod('pix'); setError(''); }}
                      className={`flex-1 py-2.5 rounded-lg text-xs font-bold transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
                        paymentMethod === 'pix'
                          ? 'bg-amber-500 text-black shadow-md font-black'
                          : 'text-white/60 hover:text-white'
                      }`}
                    >
                      <QrCode size={14} />
                      <span>PIX Instantâneo</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => { setPaymentMethod('card'); setError(''); }}
                      className={`flex-1 py-2.5 rounded-lg text-xs font-bold transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
                        paymentMethod === 'card'
                          ? 'bg-amber-500 text-black shadow-md font-black'
                          : 'text-white/60 hover:text-white'
                      }`}
                    >
                      <CreditCard size={14} />
                      <span>Cartão de Crédito</span>
                    </button>
                  </div>
                </div>

                {/* ══════════════════════════════════════════════════════ */}
                {/* CAMPOS ESPECÍFICOS DO CARTÃO + CPF DO TITULAR         */}
                {/* ══════════════════════════════════════════════════════ */}
                {paymentMethod === 'card' && (
                  <div className="pt-3 border-t border-white/[0.1] space-y-3 bg-black/60 p-3.5 rounded-2xl border border-white/15">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black text-amber-400 uppercase tracking-wider flex items-center gap-1.5">
                        <CreditCard size={12} /> Dados do Cartão de Crédito
                      </span>
                      {detectedBrand && (
                        <span className={`text-[9px] font-black uppercase px-2 py-0.5 rounded-full border ${detectedBrand.color}`}>
                          {detectedBrand.name} Detectado
                        </span>
                      )}
                    </div>

                    {/* Número do Cartão */}
                    <div className="space-y-1">
                      <div className="flex justify-between items-center">
                        <label className="text-[10px] font-bold text-white/50 uppercase">Número do Cartão</label>
                        {touched.cardNumber && (
                          <span className={`text-[9px] font-bold ${isCardNumberValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                            {isCardNumberValid ? '✓ Válido' : '16 dígitos'}
                          </span>
                        )}
                      </div>
                      <div className="relative">
                        <input
                          type="text"
                          required
                          placeholder="0000 0000 0000 0000"
                          value={cardNumber}
                          onBlur={() => markTouched('cardNumber')}
                          onChange={e => {
                            const clean = e.target.value.replace(/\D/g, '').slice(0, 16);
                            const parts = clean.match(/.{1,4}/g);
                            setCardNumber(parts ? parts.join(' ') : clean);
                          }}
                          className={`w-full bg-black/75 border rounded-xl p-2.5 text-xs text-white outline-none font-mono text-center tracking-wider transition-colors ${
                            touched.cardNumber 
                              ? isCardNumberValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                              : 'border-white/[0.15] focus:border-amber-500'
                          }`}
                        />
                        {isCardNumberValid && (
                          <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                        )}
                      </div>
                    </div>

                    {/* Nome Impresso no Cartão */}
                    <div className="space-y-1">
                      <div className="flex justify-between items-center">
                        <label className="text-[10px] font-bold text-white/50 uppercase">Nome Impresso no Cartão</label>
                        {touched.cardName && (
                          <span className={`text-[9px] font-bold ${isCardNameValid ? 'text-emerald-400' : 'text-amber-400'}`}>
                            {isCardNameValid ? '✓ Válido' : 'Como está no cartão'}
                          </span>
                        )}
                      </div>
                      <input
                        type="text"
                        required
                        placeholder="COMO IMPRESSO NO CARTÃO"
                        value={cardName}
                        onBlur={() => markTouched('cardName')}
                        onChange={e => setCardName(e.target.value)}
                        className={`w-full bg-black/75 border rounded-xl p-2.5 text-xs text-white outline-none uppercase transition-colors ${
                          touched.cardName 
                            ? isCardNameValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                            : 'border-white/[0.15] focus:border-amber-500'
                        }`}
                      />
                    </div>

                    {/* Validade, CVV e Parcelamento Inteligente */}
                    <div className="grid grid-cols-3 gap-2">
                      <div className="space-y-1">
                        <label className="text-[10px] font-bold text-white/50 uppercase">Validade</label>
                        <input
                          type="text"
                          required
                          placeholder="MM/AA"
                          value={cardExpiry}
                          onBlur={() => markTouched('cardExpiry')}
                          onChange={e => {
                            const clean = e.target.value.replace(/\D/g, '').slice(0, 4);
                            if (clean.length <= 2) setCardExpiry(clean);
                            else setCardExpiry(`${clean.slice(0, 2)}/${clean.slice(2)}`);
                          }}
                          className={`w-full bg-black/75 border rounded-xl p-2.5 text-xs text-white outline-none text-center font-mono transition-colors ${
                            touched.cardExpiry 
                              ? isCardExpiryValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                              : 'border-white/[0.15] focus:border-amber-500'
                          }`}
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[10px] font-bold text-white/50 uppercase">CVV</label>
                        <input
                          type="password"
                          required
                          maxLength={4}
                          placeholder="123"
                          value={cardCvv}
                          onBlur={() => markTouched('cardCvv')}
                          onChange={e => setCardCvv(e.target.value.replace(/\D/g, '').slice(0, 4))}
                          className={`w-full bg-black/75 border rounded-xl p-2.5 text-xs text-white outline-none text-center font-mono transition-colors ${
                            touched.cardCvv 
                              ? isCardCvvValid ? 'border-emerald-500/50 focus:border-emerald-500' : 'border-amber-500/50 focus:border-amber-500'
                              : 'border-white/[0.15] focus:border-amber-500'
                          }`}
                        />
                      </div>
                      <div className="space-y-1">
                        {selectedPlan === 'yearly' ? (
                          <>
                            <label className="text-[10px] font-bold text-white/50 uppercase">Parcelas</label>
                            <select
                              value={installments}
                              onChange={e => setInstallments(Number(e.target.value))}
                              className="w-full bg-[#181822] border border-white/[0.2] rounded-xl p-2 text-xs text-white focus:border-amber-500 outline-none"
                            >
                              {installmentOptions.map(opt => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          </>
                        ) : (
                          <>
                            <label className="text-[10px] font-bold text-amber-400 uppercase">Recorrência</label>
                            <div className="w-full bg-amber-500/10 border border-amber-500/30 rounded-xl p-2 text-[11px] text-amber-300 font-bold text-center truncate">
                              Cobrança Mensal
                            </div>
                          </>
                        )}
                      </div>
                    </div>

                    {/* CPF DO TITULAR DO CARTÃO */}
                    <div className="space-y-1.5 pt-1">
                      <div className="flex items-center justify-between">
                        <label className="text-[10px] font-bold text-white/50 uppercase">CPF do Titular do Cartão</label>
                        <label className="flex items-center gap-1.5 cursor-pointer text-[10px] text-amber-400 font-bold select-none">
                          <input
                            type="checkbox"
                            checked={sameAsAccountCpf}
                            onChange={e => {
                              const checked = e.target.checked;
                              setSameAsAccountCpf(checked);
                              if (checked && cpf) setCardCpf(cpf);
                            }}
                            className="rounded border-white/20 bg-white/10 text-amber-500 focus:ring-0 cursor-pointer"
                          />
                          <span>Mesmo CPF da conta</span>
                        </label>
                      </div>
                      <div className="relative">
                        <input
                          type="text"
                          required
                          disabled={sameAsAccountCpf}
                          placeholder="000.000.000-00"
                          value={sameAsAccountCpf ? cpf : cardCpf}
                          onBlur={() => markTouched('cardCpf')}
                          onChange={e => {
                            const clean = e.target.value.replace(/\D/g, '').slice(0, 11);
                            if (clean.length <= 3) setCardCpf(clean);
                            else if (clean.length <= 6) setCardCpf(`${clean.slice(0, 3)}.${clean.slice(3)}`);
                            else if (clean.length <= 9) setCardCpf(`${clean.slice(0, 3)}.${clean.slice(3, 6)}.${clean.slice(6)}`);
                            else setCardCpf(`${clean.slice(0, 3)}.${clean.slice(3, 6)}.${clean.slice(6, 9)}-${clean.slice(9)}`);
                          }}
                          className={`w-full bg-black/75 border rounded-xl p-2.5 text-xs text-white outline-none font-mono text-center font-bold tracking-wider transition-colors ${
                            sameAsAccountCpf ? 'opacity-60 cursor-not-allowed border-white/[0.08]' : 'border-white/[0.15] focus:border-amber-500'
                          }`}
                        />
                        {(sameAsAccountCpf ? isCpfValid : isCardCpfValid) && (
                          <CheckCircle2 size={13} className="absolute right-3 top-3 text-emerald-400" />
                        )}
                      </div>
                    </div>

                    {/* Aviso de Assinatura Automática para Planos Mensais */}
                    {(selectedPlan === 'monthly' || selectedPlan === 'pro_monthly') && (
                      <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/25 flex items-start gap-2 text-[11px] text-amber-300/90 leading-snug">
                        <Zap size={14} className="text-amber-400 shrink-0 mt-0.5 fill-amber-400" />
                        <span>
                          <strong>Assinatura Recorrente:</strong> O valor de {planInfo.priceFormatted} será debitado automaticamente todo mês no seu cartão. Você pode cancelar quando quiser sem fidelidade nem multas.
                        </span>
                      </div>
                    )}
                  </div>
                )}

                {/* ══════════════════════════════════════════════════════ */}
                {/* UPSELL / ORDER BUMP: CAIXA DE MARCAÇÃO COMPACTA      */}
                {/* ══════════════════════════════════════════════════════ */}
                {initialPlan === 'monthly' && (
                  <label 
                    className={`block rounded-2xl p-3 sm:p-3.5 border transition-all cursor-pointer select-none ${
                      selectedPlan === 'pro_monthly'
                        ? 'bg-amber-500/10 border-amber-500/80 shadow-lg shadow-amber-500/10 ring-1 ring-amber-500/40'
                        : 'bg-black/50 border-white/15 hover:border-white/30'
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      {/* Caixa de marcação (Checkbox acessível e estilizado) */}
                      <input 
                        type="checkbox"
                        checked={selectedPlan === 'pro_monthly'}
                        onChange={(e) => {
                          setSelectedPlan(e.target.checked ? 'pro_monthly' : 'monthly');
                        }}
                        className="sr-only"
                      />
                      <div className={`w-5 h-5 rounded-lg flex items-center justify-center shrink-0 mt-0.5 border transition-all ${
                        selectedPlan === 'pro_monthly'
                          ? 'bg-amber-500 border-amber-400 text-black shadow-md shadow-amber-500/30'
                          : 'bg-white/5 border-white/30 text-transparent'
                      }`}>
                        <Check size={13} strokeWidth={3} />
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between gap-1 flex-wrap">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-[8px] font-black uppercase px-1.5 py-0.5 bg-amber-500/20 text-amber-400 border border-amber-500/30 rounded font-mono shrink-0">
                              UPGRADE RECOMENDADO
                            </span>
                            <span className="text-xs font-black text-white">
                              Adicionar Módulo Financeiro & Vendas
                            </span>
                          </div>
                          <span className="text-xs font-black text-amber-400 shrink-0">
                            + R$ 19,90<span className="text-[9px] text-white/50 font-normal">/mês</span>
                          </span>
                        </div>

                        {/* Descrição em lista compacta */}
                        <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-x-2 gap-y-1 pt-2 border-t border-white/[0.08]">
                          <div className="flex items-center gap-1.5 text-[10.5px] text-white/80">
                            <span className="text-amber-400 font-bold">•</span>
                            <span className="truncate">Controle de vendas e faturamento</span>
                          </div>
                          <div className="flex items-center gap-1.5 text-[10.5px] text-white/80">
                            <span className="text-amber-400 font-bold">•</span>
                            <span className="truncate">Recibos e fichas de negociação</span>
                          </div>
                          <div className="flex items-center gap-1.5 text-[10.5px] text-white/80">
                            <span className="text-amber-400 font-bold">•</span>
                            <span className="truncate">Gestão de chocadeira e casais</span>
                          </div>
                          <div className="flex items-center gap-1.5 text-[10.5px] text-white/80">
                            <span className="text-amber-400 font-bold">•</span>
                            <span className="truncate">Alertas de manejo e vacinação</span>
                          </div>
                        </div>

                        {selectedPlan === 'pro_monthly' && (
                          <p className="text-[10px] text-amber-300/90 font-medium mt-1.5 flex items-center gap-1">
                            <Check size={10} className="text-emerald-400 shrink-0" />
                            <span>Módulo adicionado! Valor atualizado para R$ 59,80/mês</span>
                          </p>
                        )}
                      </div>
                    </div>
                  </label>
                )}

                {/* ══════════════════════════════════════════════════════ */}
                {/* RESUMO DO PEDIDO: O QUE ESTÁ LEVANDO E VALOR A PAGAR  */}
                {/* ══════════════════════════════════════════════════════ */}
                <div className="rounded-2xl p-3 sm:p-3.5 bg-black/60 border border-amber-500/30 space-y-2.5 shadow-md">
                  <div className="flex items-center justify-between border-b border-white/[0.08] pb-2">
                    <span className="text-[10px] font-black uppercase tracking-wider text-amber-400 flex items-center gap-1.5">
                      <ShoppingBag size={13} className="text-amber-400" />
                      <span>Resumo do Pedido</span>
                    </span>
                    <span className="text-[9px] font-bold text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded-full border border-emerald-500/20 font-mono uppercase">
                      Ativação Imediata
                    </span>
                  </div>

                  {/* Itens que o cliente está levando */}
                  <div className="space-y-2">
                    {initialPlan === 'monthly' && selectedPlan === 'pro_monthly' ? (
                      // CASO 1: Plano Mensal Comum + Upsell do Módulo Financeiro & Vendas
                      <>
                        <div className="flex items-start justify-between gap-2 text-xs">
                          <div>
                            <div className="flex items-center gap-1.5 font-bold text-white">
                              <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                              <span>Plano Mensal (Base)</span>
                            </div>
                            <p className="text-[11px] text-white/60 pl-3 leading-tight mt-0.5">
                              Cadastro de Aves, Baias, Genealogia, Fotos em HD e Vitrine Digital
                            </p>
                          </div>
                          <span className="font-mono text-white/80 shrink-0 font-bold">R$ 39,90/mês</span>
                        </div>

                        <div className="flex items-start justify-between gap-2 text-xs bg-amber-500/10 p-2.5 rounded-xl border border-amber-500/30">
                          <div>
                            <div className="flex items-center gap-1.5 font-bold text-amber-300">
                              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 shrink-0" />
                              <span>+ Módulo Financeiro & Vendas (Upgrade)</span>
                            </div>
                            <p className="text-[11px] text-white/75 pl-3 leading-tight mt-0.5">
                              Gestão financeira de vendas, faturamento bruto e recibos
                            </p>
                          </div>
                          <span className="font-mono text-amber-400 shrink-0 font-black">+ R$ 19,90/mês</span>
                        </div>
                      </>
                    ) : selectedPlan === 'monthly' ? (
                      // CASO 2: Apenas o Plano Mensal Comum
                      <div className="flex items-start justify-between gap-2 text-xs">
                        <div>
                          <div className="flex items-center gap-1.5 font-bold text-white">
                            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                            <span>Plano Mensal Comum</span>
                          </div>
                          <p className="text-[11px] text-white/60 pl-3 leading-tight mt-0.5">
                            Cadastro de Aves, Baias, Genealogia, Fotos em HD e Vitrine Digital
                          </p>
                        </div>
                        <span className="font-mono text-white/80 shrink-0 font-bold">R$ 39,90/mês</span>
                      </div>
                    ) : selectedPlan === 'pro_monthly' ? (
                      // CASO 3: Entrou direto pelo card Mensal Completo
                      <div className="flex items-start justify-between gap-2 text-xs">
                        <div>
                          <div className="flex items-center gap-1.5 font-bold text-white">
                            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                            <span>Plano Mensal Completo</span>
                          </div>
                          <p className="text-[11px] text-white/60 pl-3 leading-tight mt-0.5">
                            Aves, Vitrine + Módulo Completo de Lotes, Ovos, Chocadeira e Pesagem
                          </p>
                        </div>
                        <span className="font-mono text-white/80 shrink-0 font-bold">R$ 59,80/mês</span>
                      </div>
                    ) : (
                      // CASO 4: Plano Anual Completo
                      <div className="flex items-start justify-between gap-2 text-xs">
                        <div>
                          <div className="flex items-center gap-1.5 font-bold text-white">
                            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" />
                            <span>Plano Anual Completo (12 Meses)</span>
                          </div>
                          <p className="text-[11px] text-white/60 pl-3 leading-tight mt-0.5">
                            Acesso 100% irrestrito a todos os recursos liberados com 21% OFF
                          </p>
                        </div>
                        <span className="font-mono text-white/80 shrink-0 font-bold">R$ 567,90/ano</span>
                      </div>
                    )}
                  </div>

                  {/* Valor exato que está pagando */}
                  <div className="pt-2 border-t border-white/[0.08] flex items-end justify-between">
                    <div>
                      <span className="text-[10px] font-bold uppercase text-white/50 block">
                        {paymentMethod === 'card' && (selectedPlan === 'monthly' || selectedPlan === 'pro_monthly') 
                          ? 'Valor da Mensalidade:' 
                          : 'Total a pagar hoje:'}
                      </span>
                      <span className="text-[10.5px] text-white/70 font-medium">
                        {paymentMethod === 'pix' ? (
                          'À vista no PIX Instantâneo'
                        ) : (selectedPlan === 'monthly' || selectedPlan === 'pro_monthly') ? (
                          'Assinatura Mensal no Cartão'
                        ) : installments > 1 ? (
                          `${installments}x de R$ ${(planInfo.price / installments).toFixed(2).replace('.', ',')} no Cartão`
                        ) : (
                          'À vista no Cartão de Crédito'
                        )}
                      </span>
                    </div>

                    <div className="text-right">
                      <div className="text-lg font-black text-amber-400 tracking-tight leading-none">
                        {paymentMethod === 'card' && installments > 1 && selectedPlan === 'yearly' ? (
                          <span>
                            {installments}x de R$ {(planInfo.price / installments).toFixed(2).replace('.', ',')}
                          </span>
                        ) : (
                          <span>{planInfo.priceFormatted}</span>
                        )}
                      </div>
                      {paymentMethod === 'card' && (selectedPlan === 'monthly' || selectedPlan === 'pro_monthly') ? (
                        <span className="text-[9px] text-amber-400/90 block mt-0.5 font-bold">
                          Cobrança automática todo mês
                        </span>
                      ) : paymentMethod === 'card' && installments > 1 && selectedPlan === 'yearly' ? (
                        <span className="text-[9px] text-white/40 block mt-0.5 font-mono">
                          Total: {planInfo.priceFormatted}
                        </span>
                      ) : null}
                    </div>
                  </div>
                </div>

                {/* ══════════════════════════════════════════════════════ */}
                {/* BOTÃO PRINCIPAL: LIBERAR MEU ACESSO                   */}
                {/* ══════════════════════════════════════════════════════ */}
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full py-4 rounded-2xl bg-gradient-to-r from-amber-500 via-amber-400 to-orange-500 hover:from-amber-400 hover:to-orange-400 text-black font-black text-sm uppercase tracking-wider active:scale-95 transition-all shadow-xl shadow-amber-500/25 flex items-center justify-center gap-2 cursor-pointer mt-3 disabled:opacity-50"
                >
                  {loading ? (
                    <Loader2 size={18} className="animate-spin text-black" />
                  ) : (
                    <>
                      <Zap size={16} className="fill-black" />
                      <span>
                        {paymentMethod === 'pix' 
                          ? 'Gerar PIX e Liberar Acesso' 
                          : (selectedPlan === 'monthly' || selectedPlan === 'pro_monthly')
                            ? `Ativar Assinatura (${planInfo.priceFormatted}/mês)`
                            : 'Pagar no Cartão e Liberar Acesso'}
                      </span>
                      <ArrowRight size={16} />
                    </>
                  )}
                </button>
              </form>

              {/* ══════════════════════════════════════════════════════ */}
              {/* BANDEIRAS OFICIAIS (PIX, VISA, MASTERCARD, MP)        */}
              {/* ══════════════════════════════════════════════════════ */}
              <div className="pt-2 flex flex-col items-center gap-3">
                <div className="flex items-center justify-center gap-5 sm:gap-6 py-1 opacity-90">
                  {/* PIX Oficial */}
                  <img 
                    src={pixLogo} 
                    alt="PIX" 
                    style={{ maxHeight: '18px', maxWidth: '38px', objectFit: 'contain' }}
                    className="block w-auto h-auto select-none pointer-events-none drop-shadow" 
                    title="PIX Instantâneo"
                  />
                  {/* Visa Oficial */}
                  <img 
                    src={visaLogo} 
                    alt="Visa" 
                    style={{ maxHeight: '14px', maxWidth: '42px', objectFit: 'contain' }}
                    className="block w-auto h-auto select-none pointer-events-none drop-shadow" 
                    title="Visa"
                  />
                  {/* Mastercard Oficial */}
                  <img 
                    src={mastercardLogo} 
                    alt="Mastercard" 
                    style={{ maxHeight: '20px', maxWidth: '32px', objectFit: 'contain' }}
                    className="block w-auto h-auto select-none pointer-events-none drop-shadow" 
                    title="Mastercard"
                  />
                  {/* Mercado Pago Oficial */}
                  <img 
                    src={mercadoPagoLogo} 
                    alt="Mercado Pago" 
                    style={{ maxHeight: '16px', maxWidth: '50px', objectFit: 'contain' }}
                    className="block w-auto h-auto select-none pointer-events-none drop-shadow" 
                    title="Mercado Pago Gateway Oficial"
                  />
                </div>

                {/* ══════════════════════════════════════════════════════ */}
                {/* PROVA SOCIAL: DEPOIMENTO E AVATARES DE USUÁRIOS        */}
                {/* ══════════════════════════════════════════════════════ */}
                <div className="w-full pt-3 border-t border-white/[0.08] flex flex-col sm:flex-row items-center justify-between gap-3 bg-black/60 p-3 rounded-2xl border border-white/15">
                  {/* Avatares sobrepostos */}
                  <div className="flex items-center">
                    <div className="flex -space-x-2 overflow-hidden shrink-0">
                      <img
                        className="inline-block h-6 w-6 rounded-full ring-2 ring-[#121216] object-cover"
                        src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=64&h=64&fit=crop&crop=face"
                        alt="Criador"
                      />
                      <img
                        className="inline-block h-6 w-6 rounded-full ring-2 ring-[#121216] object-cover"
                        src="https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=64&h=64&fit=crop&crop=face"
                        alt="Criador"
                      />
                      <img
                        className="inline-block h-6 w-6 rounded-full ring-2 ring-[#121216] object-cover"
                        src="https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=64&h=64&fit=crop&crop=face"
                        alt="Criador"
                      />
                      <img
                        className="inline-block h-6 w-6 rounded-full ring-2 ring-[#121216] object-cover"
                        src="https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=64&h=64&fit=crop&crop=face"
                        alt="Criador"
                      />
                      <img
                        className="inline-block h-6 w-6 rounded-full ring-2 ring-[#121216] object-cover"
                        src="https://images.unsplash.com/photo-1522075469751-3a6694fb2f61?w=64&h=64&fit=crop&crop=face"
                        alt="Criador"
                      />
                    </div>
                    <div className="flex items-center gap-0.5 ml-2">
                      {[...Array(5)].map((_, i) => (
                        <Star key={i} size={10} className="text-amber-400 fill-amber-400" />
                      ))}
                    </div>
                  </div>

                  {/* Texto de Depoimento / Métricas */}
                  <div className="text-center sm:text-right">
                    <p className="text-[11px] font-extrabold text-white">
                      Mais de 500 contas cadastradas
                    </p>
                    <p className="text-[9px] font-bold text-amber-400/90">
                      +50.000 aves registradas no sistema
                    </p>
                  </div>
                </div>

                {/* Selo de Garantia Incondicional */}
                <div className="w-full flex items-center justify-center gap-2 text-[10px] text-emerald-400/90 font-bold bg-emerald-500/10 border border-emerald-500/20 py-2 px-3 rounded-xl">
                  <ShieldCheck size={13} className="shrink-0 text-emerald-400" />
                  <span>Garantia incondicional de 7 dias • Cancele quando quiser</span>
                </div>
              </div>
            </div>
          )}

          {/* ══════════════════════════════════════════════════════ */}
          {/* ETAPA 2: TELA DO PIX (QR CODE + COPIA E COLA)         */}
          {/* ══════════════════════════════════════════════════════ */}
          {step === 'pix' && pixData && (
            <div className="space-y-4 text-center">
              {/* Barra superior de retorno para reescolher o plano ou dados */}
              <div className="flex items-center justify-between pb-1 border-b border-white/10 text-left">
                <button
                  type="button"
                  onClick={() => {
                    if (pollingRef.current) clearInterval(pollingRef.current);
                    setStep('form');
                  }}
                  className="flex items-center gap-1.5 text-xs font-bold text-amber-400 hover:text-amber-300 transition-colors cursor-pointer py-1"
                >
                  <ArrowLeft size={14} />
                  <span>← Alterar dados ou forma de pagamento</span>
                </button>
              </div>

              {/* Card de Detalhes do Pedido PIX */}
              <div className="p-3.5 bg-[#161620] border border-amber-500/30 rounded-2xl text-left space-y-2 shadow-lg">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                    <span className="text-xs font-black text-white">PIX Gerado com Sucesso</span>
                  </div>
                  <span className="text-[10px] font-mono font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/25 px-2 py-0.5 rounded-full">
                    Expira em 30 min
                  </span>
                </div>
                
                <div className="pt-2 border-t border-white/[0.08] flex items-center justify-between">
                  <div>
                    <span className="text-[10px] text-white/50 uppercase font-bold block">Plano Selecionado:</span>
                    <span className="text-xs font-black text-amber-400">
                      {generatedPixDetails?.title || planInfo.title}
                    </span>
                  </div>
                  <div className="text-right">
                    <span className="text-[10px] text-white/50 uppercase font-bold block">Valor a Pagar:</span>
                    <span className="text-base font-black text-white">
                      {generatedPixDetails?.priceFormatted || planInfo.priceFormatted}
                    </span>
                  </div>
                </div>
              </div>

              {/* QR Code Imagem */}
              {pixData.qr_code_base64 && (
                <div className="p-3.5 bg-white rounded-2xl max-w-[200px] mx-auto shadow-2xl">
                  <img
                    src={`data:image/png;base64,${pixData.qr_code_base64}`}
                    alt="QR Code PIX"
                    className="w-full h-auto block rounded-lg"
                  />
                  <p className="text-[10px] text-gray-500 font-bold mt-1.5">Aponte a câmera do seu app bancário</p>
                </div>
              )}

              {/* Copia e Cola */}
              <div className="space-y-1.5 text-left">
                <label className="text-[10px] font-bold text-white/50 uppercase">Código PIX Copia e Cola</label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    readOnly
                    value={pixData.qr_code}
                    className="w-full bg-black/60 border border-white/[0.15] rounded-xl p-2.5 text-xs text-white/90 font-mono select-all"
                  />
                  <button
                    type="button"
                    onClick={() => copyToClipboard(pixData.qr_code)}
                    className="px-4 rounded-xl bg-amber-500 hover:bg-amber-400 text-black font-black text-xs flex items-center gap-1.5 active:scale-95 transition-all shrink-0 cursor-pointer"
                  >
                    {copied ? <Check size={14} /> : <Copy size={14} />}
                    <span>{copied ? 'Copiado!' : 'Copiar'}</span>
                  </button>
                </div>
              </div>

              {/* Status ao vivo */}
              <div className="flex items-center justify-center gap-2 text-xs text-amber-400 py-1 font-bold">
                <Loader2 size={15} className="animate-spin" />
                <span>Aguardando confirmação bancária em tempo real...</span>
              </div>

              <div className="space-y-2 pt-2">
                <button
                  type="button"
                  disabled={verifying}
                  onClick={handleVerificarManual}
                  className="w-full py-3.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-black text-xs uppercase tracking-wider flex items-center justify-center gap-2 active:scale-95 transition-all shadow-lg shadow-emerald-500/10 cursor-pointer disabled:opacity-50"
                >
                  {verifying ? <Loader2 size={15} className="animate-spin text-black" /> : <Check size={15} />}
                  <span>Já fiz o pagamento</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    if (pollingRef.current) clearInterval(pollingRef.current);
                    setPixData(null);
                    setGeneratedPixDetails(null);
                    setStep('form');
                  }}
                  className="text-xs text-white/50 hover:text-white transition-colors cursor-pointer py-1.5 block w-full text-center"
                >
                  ← Alterar plano ou dados (Gera novo PIX)
                </button>
              </div>
            </div>
          )}

          {/* ══════════════════════════════════════════════════════ */}
          {/* ETAPA 3: SUCESSO E LIBERAÇÃO IMEDIATA                  */}
          {/* ══════════════════════════════════════════════════════ */}
          {step === 'success' && (
            <div className="py-8 text-center space-y-3">
              <div className="w-16 h-16 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/40 flex items-center justify-center mx-auto shadow-lg shadow-emerald-500/20">
                <CheckCircle2 size={36} />
              </div>
              <h4 className="text-xl font-black text-white">Pagamento Confirmado!</h4>
              <p className="text-xs text-white/75 max-w-sm mx-auto leading-relaxed">
                {syncingStatusMsg || (
                  <>
                    Sua conta com o plano <strong className="text-amber-400">{planInfo.title}</strong> foi ativada com sucesso. Entrando na plataforma...
                  </>
                )}
              </p>
              <div className="pt-2 flex justify-center">
                <Loader2 size={24} className="animate-spin text-amber-400" />
              </div>
            </div>
          )}

        </div>
      </div>
    </div>
  );
}
