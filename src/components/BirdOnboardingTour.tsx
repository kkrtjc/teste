import { useEffect, useState, useRef, useCallback } from 'react';
import { useAppSlice } from '../lib/AppContext';

export function getBirdTourStorageKey(userId: string): string {
  return `@mura-manager:bird-tour-done:${userId}`;
}

export function hasCompletedBirdTour(userId?: string | null): boolean {
  if (!userId) return true;
  try {
    return localStorage.getItem(getBirdTourStorageKey(userId)) === '1';
  } catch {
    return false;
  }
}

export function markBirdTourDone(userId?: string | null): void {
  if (!userId) return;
  try {
    localStorage.setItem(getBirdTourStorageKey(userId), '1');
  } catch {}
}

type TourPhase = 'welcome' | 'fill-name' | 'fill-and-save' | 'congrats' | 'done';

interface RectBox {
  top: number;
  left: number;
  width: number;
  height: number;
}

export function BirdOnboardingTour({ userId }: { userId: string }) {
  const { birds, openAddBirdModal, isAddBirdModalOpen } = useAppSlice(
    'birds',
    'openAddBirdModal',
    'isAddBirdModalOpen'
  );

  const [phase, setPhase] = useState<TourPhase>(() =>
    hasCompletedBirdTour(userId) || birds.length > 0 ? 'done' : 'welcome'
  );
  const [targetRect, setTargetRect] = useState<RectBox | null>(null);
  const initialCountRef = useRef<number>(birds.length);
  const rafRef = useRef<number | null>(null);

  const finishTour = useCallback(() => {
    markBirdTourDone(userId);
    setPhase('done');
  }, [userId]);

  // Detecta quando a primeira ave foi salva
  useEffect(() => {
    if ((phase === 'fill-name' || phase === 'fill-and-save') && birds.length > initialCountRef.current) {
      setPhase('congrats');
    }
  }, [birds.length, phase]);

  // Bloqueia atalhos de saída (Escape) durante o tour ativo
  useEffect(() => {
    if (phase === 'done') return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [phase]);

  // Avança de fill-name para fill-and-save quando o usuário digita no nome
  useEffect(() => {
    if (phase !== 'fill-name') return;
    const input = document.querySelector('[data-tour="bird-name-input"]') as HTMLInputElement | null;
    if (!input) return;
    const onInput = () => {
      if (input.value.trim().length >= 2) {
        setPhase('fill-and-save');
      }
    };
    input.addEventListener('input', onInput);
    return () => input.removeEventListener('input', onInput);
  }, [phase, isAddBirdModalOpen]);

  // Recalcula o recorte do spotlight via ResizeObserver + requestAnimationFrame
  useEffect(() => {
    if (phase !== 'fill-name' && phase !== 'fill-and-save') {
      setTargetRect(null);
      return;
    }

    const selector =
      phase === 'fill-name' ? '[data-tour="bird-name-input"]' : '[data-tour="bird-save-btn"]';

    const updateRect = () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      rafRef.current = requestAnimationFrame(() => {
        const el = document.querySelector(selector) as HTMLElement | null;
        if (!el) {
          setTargetRect(null);
          return;
        }
        const r = el.getBoundingClientRect();
        const pad = 6;
        setTargetRect({
          top: Math.max(0, r.top - pad),
          left: Math.max(0, r.left - pad),
          width: r.width + pad * 2,
          height: r.height + pad * 2,
        });
      });
    };

    updateRect();
    const ro = new ResizeObserver(updateRect);
    ro.observe(document.body);
    window.addEventListener('resize', updateRect);
    window.addEventListener('scroll', updateRect, true);

    return () => {
      ro.disconnect();
      window.removeEventListener('resize', updateRect);
      window.removeEventListener('scroll', updateRect, true);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, [phase, isAddBirdModalOpen]);

  if (phase === 'done') return null;

  if (phase === 'welcome') {
    return (
      <div
        className="fixed inset-0 z-[9999] bg-black flex items-center justify-center p-6"
        style={{ touchAction: 'manipulation' }}
      >
        <div className="w-full max-w-sm rounded-2xl bg-zinc-950 border border-white/15 p-6 text-center space-y-5">
          <h2 className="text-lg font-black text-white leading-snug">
            Bem-vindo. Vamos cadastrar a sua primeira ave?
          </h2>
          <div className="flex gap-3">
            <button
              type="button"
              onClick={finishTour}
              className="flex-1 py-3 rounded-xl text-xs font-black uppercase bg-white/10 text-white active:scale-95 cursor-pointer"
              style={{ touchAction: 'manipulation' }}
            >
              Não
            </button>
            <button
              type="button"
              onClick={() => {
                initialCountRef.current = birds.length;
                openAddBirdModal();
                setPhase('fill-name');
              }}
              className="flex-1 py-3 rounded-xl text-xs font-black uppercase bg-amber-500 text-black active:scale-95 cursor-pointer"
              style={{ touchAction: 'manipulation' }}
            >
              Sim
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (phase === 'congrats') {
    return (
      <div
        className="fixed inset-0 z-[9999] bg-black flex items-center justify-center p-6"
        style={{ touchAction: 'manipulation' }}
      >
        <div className="w-full max-w-sm rounded-2xl bg-zinc-950 border border-emerald-500/40 p-6 text-center space-y-5">
          <h2 className="text-lg font-black text-emerald-400 leading-snug">
            Parabéns, você conseguiu cadastrar a sua ave
          </h2>
          <div className="flex flex-col gap-2.5">
            <button
              type="button"
              onClick={finishTour}
              className="w-full py-3 rounded-xl text-xs font-black uppercase bg-emerald-500 text-black active:scale-95 cursor-pointer"
              style={{ touchAction: 'manipulation' }}
            >
              Explorar o aplicativo sozinho
            </button>
            <button
              type="button"
              onClick={finishTour}
              className="w-full py-3 rounded-xl text-xs font-black uppercase bg-white/10 text-white active:scale-95 cursor-pointer"
              style={{ touchAction: 'manipulation' }}
            >
              Continuar com o tutorial
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!targetRect) return null;

  const vw = typeof window !== 'undefined' ? window.innerWidth : 0;
  const vh = typeof window !== 'undefined' ? window.innerHeight : 0;

  return (
    <div className="fixed inset-0 z-[9998] pointer-events-none" style={{ touchAction: 'manipulation' }}>
      {/* 4 painéis bloqueadores sem blur */}
      <div
        className="fixed left-0 top-0 right-0 bg-black/80 pointer-events-auto"
        style={{ height: targetRect.top }}
      />
      <div
        className="fixed left-0 bg-black/80 pointer-events-auto"
        style={{ top: targetRect.top, width: targetRect.left, height: targetRect.height }}
      />
      <div
        className="fixed right-0 bg-black/80 pointer-events-auto"
        style={{
          top: targetRect.top,
          left: targetRect.left + targetRect.width,
          width: Math.max(0, vw - (targetRect.left + targetRect.width)),
          height: targetRect.height,
        }}
      />
      <div
        className="fixed left-0 right-0 bottom-0 bg-black/80 pointer-events-auto"
        style={{ top: targetRect.top + targetRect.height, height: Math.max(0, vh - (targetRect.top + targetRect.height)) }}
      />

      {/* Destaque ao redor do alvo */}
      <div
        className="fixed rounded-xl border-2 border-amber-400 pointer-events-none"
        style={{
          top: targetRect.top,
          left: targetRect.left,
          width: targetRect.width,
          height: targetRect.height,
        }}
      />

      {/* Dica da etapa */}
      <div
        className="fixed left-4 right-4 max-w-sm mx-auto rounded-xl bg-zinc-950 border border-amber-400/50 p-3 text-center pointer-events-auto"
        style={{
          top: targetRect.top > vh / 2 ? Math.max(12, targetRect.top - 72) : Math.min(vh - 80, targetRect.top + targetRect.height + 12),
        }}
      >
        <p className="text-xs font-bold text-white">
          {phase === 'fill-name'
            ? 'Digite o nome da sua primeira ave para continuar.'
            : 'Preencha os dados obrigatórios (anilha e raça) e toque em Salvar Ave.'}
        </p>
      </div>
    </div>
  );
}
