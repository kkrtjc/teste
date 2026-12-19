import { useState, useMemo, useRef, useEffect, useDeferredValue } from 'react';
import { 
  Store, Lock, Plus, Copy, Check, Share2, 
  Search, CheckCircle2
} from 'lucide-react';
import { type Bird, useAppSlice } from '../lib/AppContext';
import { useAuth } from '../lib/AuthContext';
import { ShareBirdModal } from '../components/modals/ShareBirdModal';
import { publishShowcase } from '../lib/showcaseShare';
import { useHaptics } from '../hooks/useHaptics';
import { SmartBirdImage } from '../components/ui/SmartBirdImage';

export function Vitrine() {
  const { 
    birds, 
    vitrineBirds, 
    vitrineConfig,
    isVitrineUnlocked, 
    toggleBirdVitrine, 
    openAddBirdModal, 
    farmSettings,
    showToast 
  } = useAppSlice('birds', 'vitrineBirds', 'vitrineConfig', 'isVitrineUnlocked', 'toggleBirdVitrine', 'openAddBirdModal', 'farmSettings', 'showToast');
  const { user } = useAuth();
  const { triggerLight, triggerSuccess } = useHaptics();

  const [searchQuery, setSearchQuery] = useState('');
  const deferredSearchQuery = useDeferredValue(searchQuery);
  const [filterMode, setFilterMode] = useState<'all' | 'inVitrine' | 'outVitrine'>('all');
  const [selectedBirdToShare, setSelectedBirdToShare] = useState<Bird | null>(null);
  const [copiedVitrine, setCopiedVitrine] = useState(false);

  // Link geral da vitrine do criatório
  const vitrineUrl = `${window.location.origin}/p/vitrine/${user?.id || 'meu-criatorio'}`;

  // Filtro Inteligente: Aves vendidas, mortas ou baixadas NUNCA entram como opção na vitrine
  const availableBirds = useMemo(() => {
    return birds.filter(b => {
      if (!b) return false;
      const s = (b.status || '').toLowerCase().trim();
      return s !== 'vendido' && s !== 'faleceu' && s !== 'abatido' && s !== 'morto';
    });
  }, [birds]);

  const filteredBirds = useMemo(() => {
    const q = deferredSearchQuery.toLowerCase();
    return availableBirds.filter(b => {
      const matchSearch = 
        b.anilha.toLowerCase().includes(q) ||
        (b.nome && b.nome.toLowerCase().includes(q)) ||
        b.raca.toLowerCase().includes(q);

      if (!matchSearch) return false;

      const isInVitrine = Boolean(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine);
      if (filterMode === 'inVitrine') return isInVitrine;
      if (filterMode === 'outVitrine') return !isInVitrine;
      return true;
    });
  }, [availableBirds, vitrineConfig, deferredSearchQuery, filterMode]);

  const PAGE_SIZE = 20;
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);
  const [prevFilterKey, setPrevFilterKey] = useState('');
  const currentFilterKey = `${deferredSearchQuery}:${filterMode}`;
  if (prevFilterKey !== currentFilterKey) {
    setPrevFilterKey(currentFilterKey);
    setVisibleCount(PAGE_SIZE);
  }

  const visibleBirds = useMemo(() => {
    return filteredBirds.slice(0, visibleCount);
  }, [filteredBirds, visibleCount]);

  const loadMoreRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const target = loadMoreRef.current;
    if (!target) return;
    if (visibleCount >= filteredBirds.length) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) {
          setVisibleCount(prev => Math.min(prev + PAGE_SIZE, filteredBirds.length));
        }
      },
      { threshold: 0.1, rootMargin: '300px' }
    );

    observer.observe(target);
    return () => observer.disconnect();
  }, [visibleCount, filteredBirds.length]);

  const syncVitrineOnline = async () => {
    if (vitrineBirds.length === 0) return;
    try {
      const firstBird = vitrineBirds[0];
      const activePhone = farmSettings?.phone || farmSettings?.whatsapp || '';

      const fatherBird = firstBird.paiId ? birds.find(b => b.id === firstBird.paiId) : null;
      const motherBird = firstBird.maeId ? birds.find(b => b.id === firstBird.maeId) : null;
      const enrichedFirstBird = {
        ...firstBird,
        paiId: firstBird.paiId || '',
        maeId: firstBird.maeId || '',
        isPaiExterno: firstBird.isPaiExterno,
        isMaeExterno: firstBird.isMaeExterno,
        paiNome: firstBird.isPaiExterno ? firstBird.paiId : (fatherBird ? (fatherBird.nome ? `${fatherBird.anilha} (${fatherBird.nome})` : `Anilha ${fatherBird.anilha}`) : ''),
        maeNome: firstBird.isMaeExterno ? firstBird.maeId : (motherBird ? (motherBird.nome ? `${motherBird.anilha} (${motherBird.nome})` : `Anilha ${motherBird.anilha}`) : ''),
        paiAnilha: fatherBird?.anilha || '',
        maeAnilha: motherBird?.anilha || '',
      };

      await publishShowcase({
        id: user?.id || 'meu-criatorio',
        isVitrineOnly: true,
        bird: enrichedFirstBird,
        farmSettings: {
          name: farmSettings?.name,
          responsible: farmSettings?.responsible,
          phone: activePhone,
          city: farmSettings?.city,
          state: farmSettings?.state,
          logo: farmSettings?.logo,
          whatsapp: activePhone
        },
        mode: 'public',
        vitrineBirds: vitrineBirds.map(b => {
          const f = b.paiId ? birds.find(x => x.id === b.paiId) : null;
          const m = b.maeId ? birds.find(x => x.id === b.maeId) : null;
          return {
            ...b,
            id: b.id,
            anilha: b.anilha,
            nome: b.nome || '',
            raca: b.raca || '',
            sexo: b.sexo || '',
            status: b.status || 'Disponível',
            peso: b.peso || '',
            dataNascimento: b.dataNascimento || '',
            vacinas: b.vacinas || '',
            observacoes: b.observacoes || '',
            imagem: b.imagem || (b.imagens && b.imagens[0]) || '',
            imagens: b.imagens && b.imagens.length > 0 ? b.imagens : (b.imagem ? [b.imagem] : []),
            vitrinePrice: b.vitrinePrice || vitrineConfig[b.id]?.vitrinePrice || (b.valorEstimado ? `R$ ${b.valorEstimado}` : ''),
            vitrineStatus: b.vitrineStatus || vitrineConfig[b.id]?.vitrineStatus || 'Disponível',
            paiId: b.paiId || '',
            maeId: b.maeId || '',
            isPaiExterno: b.isPaiExterno,
            isMaeExterno: b.isMaeExterno,
            paiNome: b.isPaiExterno ? b.paiId : (f ? (f.nome ? `${f.anilha} (${f.nome})` : `Anilha ${f.anilha}`) : ''),
            maeNome: b.isMaeExterno ? b.maeId : (m ? (m.nome ? `${m.anilha} (${m.nome})` : `Anilha ${m.anilha}`) : ''),
            paiAnilha: f?.anilha || '',
            maeAnilha: m?.anilha || '',
          };
        }),
        createdAt: new Date().toISOString()
      });
    } catch (err) {
      console.warn('Erro ao sincronizar vitrine online:', err);
    }
  };

  const getVitrineShareText = () => {
    const criatorio = farmSettings?.name || 'Mura Manager';
    const totalAves = vitrineBirds.length;
    const countDesc = totalAves > 0 ? ` (${totalAves} ave${totalAves > 1 ? 's' : ''} disponível${totalAves > 1 ? 'is' : ''})` : '';
    const phone = farmSettings?.phone || farmSettings?.whatsapp;
    const contactText = phone ? `\n📞 *Contato:* ${phone}` : '';

    return `🏆 *Vitrine de Aves - ${criatorio}*${countDesc}\n\n` +
      `✨ Conheça nossa vitrine digital de aves e reprodutores disponíveis para negociação! Fotos, pedigree e procedência selecionada:\n` +
      contactText + `\n\n` +
      `👉 *Clique no link para acessar nossa vitrine digital:* \n${vitrineUrl}`;
  };

  const handleCopyVitrineLink = async () => {
    if (vitrineBirds.length === 0) {
      showToast('Ative pelo menos uma ave na vitrine antes de compartilhar.', 'warning');
      return;
    }
    syncVitrineOnline();
    try {
      const text = getVitrineShareText();
      await navigator.clipboard.writeText(text);
      setCopiedVitrine(true);
      triggerSuccess();
      showToast('Mensagem da vitrine copiada para colar no WhatsApp!', 'success');
      setTimeout(() => setCopiedVitrine(false), 2500);
    } catch {
      showToast('Erro ao copiar mensagem.', 'error');
    }
  };

  const handleShareVitrineWhatsApp = () => {
    if (vitrineBirds.length === 0) {
      showToast('Ative pelo menos uma ave na vitrine antes de compartilhar.', 'warning');
      return;
    }
    syncVitrineOnline();
    triggerLight();
    const text = getVitrineShareText();
    window.open(`https://api.whatsapp.com/send?text=${encodeURIComponent(text)}`, '_blank');
  };

  // ── ESTADO BLOQUEADO: Se tiver menos de 10 aves ──
  if (!isVitrineUnlocked) {
    const remaining = 10 - birds.length;
    const progressPercent = Math.min(100, Math.round((birds.length / 10) * 100));

    return (
      <div className="space-y-6 animate-fade-in max-w-2xl mx-auto py-6">
        {/* Header da Página */}
        <div className="text-center space-y-2">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-amber-500/10 border border-amber-500/25 text-amber-400 text-xs font-bold uppercase tracking-wider">
            <Lock size={13} />
            <span>Recurso Exclusivo de Elite</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-black text-white font-serif tracking-tight">
            Vitrine Digital de Aves
          </h1>
          <p className="text-xs sm:text-sm text-theme-text-muted max-w-md mx-auto leading-relaxed">
            Tenha a sua própria página de vendas pública para divulgar fotos em carrossel, preços e linhagens das suas aves no WhatsApp.
          </p>
        </div>

        {/* Card Gamificado de Bloqueio */}
        <div id="vitrine-locked-card" className="p-6 sm:p-8 rounded-3xl bg-theme-surface border border-theme-border shadow-2xl relative overflow-hidden text-center space-y-6">
          <div className="w-20 h-20 rounded-3xl bg-gradient-to-br from-amber-500/20 to-orange-600/10 border-2 border-amber-500/40 flex items-center justify-center mx-auto shadow-xl shadow-amber-500/10">
            <Lock size={36} className="text-amber-400 animate-pulse" />
          </div>

          <div className="space-y-2">
            <h2 className="text-lg sm:text-xl font-bold text-white font-serif">
              Desbloqueie ao cadastrar 10 aves
            </h2>
            <p className="text-xs text-zinc-400 max-w-sm mx-auto leading-relaxed">
              Para manter a vitrine com um nível profissional de criatório, ela é liberada automaticamente assim que você tiver pelo menos <b>10 aves</b> registradas no seu sistema.
            </p>
          </div>

          {/* Barra de Progresso */}
          <div className="max-w-md mx-auto space-y-2">
            <div className="flex justify-between items-center text-xs font-bold">
              <span className="text-zinc-400">Progresso do Plantel:</span>
              <span className="text-amber-400 font-mono">{birds.length} de 10 aves ({progressPercent}%)</span>
            </div>
            <div className="w-full h-3 bg-theme-base rounded-full overflow-hidden border border-theme-border p-0.5">
              <div 
                className="h-full bg-gradient-to-r from-amber-500 to-orange-500 rounded-full transition-all duration-500 shadow-md shadow-amber-500/20"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
            <p className="text-[11px] text-amber-300/90 font-medium pt-1">
              🚀 Faltam apenas <b>{remaining} {remaining === 1 ? 'ave' : 'aves'}</b> para você desbloquear sua vitrine completa!
            </p>
          </div>

          {/* CTA de Ação Rápida */}
          <div className="pt-2">
            <button
              onClick={() => openAddBirdModal()}
              className="px-6 py-3.5 rounded-xl bg-gradient-to-r from-theme-primary to-orange-500 hover:from-amber-400 hover:to-orange-400 text-black font-black text-xs uppercase tracking-wider flex items-center gap-2 mx-auto shadow-xl shadow-amber-500/20 active:scale-95 transition-all cursor-pointer"
            >
              <Plus size={16} />
              <span>Cadastrar Nova Ave Agora</span>
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ── ESTADO DESBLOQUEADO: Criador com 10 ou mais aves ──
  return (
    <div className="space-y-6 animate-fade-in max-w-5xl mx-auto pb-8">
      {/* Header & Vitrine Link Card */}
      <div id="vitrine-header-card" className="p-5 sm:p-6 rounded-3xl bg-gradient-to-br from-[#171722] to-theme-surface border border-amber-500/30 shadow-2xl relative overflow-hidden space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 text-[10px] font-black uppercase tracking-wider">
              <CheckCircle2 size={12} />
              <span>Vitrine Desbloqueada</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-black text-white font-serif tracking-tight">
              Vitrine Digital do Criatório
            </h1>
            <p className="text-xs text-zinc-400">
              Gerencie quais aves ficam visíveis para clientes quando você compartilha seu catálogo.
            </p>
          </div>

          {/* Stats Badges */}
          <div className="flex items-center gap-2 shrink-0">
            <div className="px-3 py-2 bg-theme-base/60 border border-theme-border rounded-xl text-center" title="Aves ativas no plantel (excluindo vendidas e baixadas)">
              <span className="text-[10px] text-zinc-400 block font-bold uppercase">Disponíveis</span>
              <span className="text-base font-mono font-black text-white">{availableBirds.length}</span>
            </div>
            <div 
              className={`px-3 py-2 border rounded-xl text-center ${vitrineBirds.length >= 30 ? 'bg-amber-500/20 border-amber-500/60' : 'bg-amber-500/10 border-amber-500/30'}`} 
              title="Aves ativas atualmente expostas na vitrine pública (Limite máximo de 30 aves ao todo)"
            >
              <span className="text-[10px] text-amber-400 block font-bold uppercase">Na Vitrine</span>
              <span className="text-base font-mono font-black text-amber-400">{vitrineBirds.length} / 30</span>
            </div>
          </div>
        </div>

        {/* Aviso de Capacidade Máxima (30 Aves) */}
        {vitrineBirds.length >= 30 && (
          <div className="p-3.5 bg-amber-500/15 border-2 border-amber-500/50 rounded-2xl flex items-start gap-3 shadow-lg shadow-amber-500/5 animate-fade-in">
            <span className="text-xl shrink-0">⚠️</span>
            <div className="text-xs space-y-0.5">
              <h4 className="font-black text-amber-400 uppercase tracking-wide">
                Capacidade Máxima da Vitrine (30 / 30 aves)
              </h4>
              <p className="text-amber-100/90 leading-relaxed">
                A vitrine suporta no máximo <strong>30 aves ao todo</strong>. Para expor uma nova ave, primeiro desmarque alguma das aves que já estão na vitrine.
              </p>
            </div>
          </div>
        )}

        {/* Share Vitrine Bar */}
        <div className="pt-2 border-t border-white/5 flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
          <div className="flex-1 bg-theme-base/80 border border-theme-border rounded-xl px-3 py-2 text-xs text-zinc-300 font-mono truncate select-all flex items-center gap-2">
            <Store size={14} className="text-amber-400 shrink-0" />
            <span className="truncate">{vitrineUrl}</span>
          </div>

          <div id="vitrine-share-buttons" className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCopyVitrineLink}
              className="flex-1 sm:flex-none px-4 py-2 rounded-xl bg-theme-primary hover:bg-orange-400 text-black font-black text-xs uppercase tracking-wider flex items-center justify-center gap-1.5 active:scale-95 transition-all cursor-pointer"
            >
              {copiedVitrine ? <Check size={14} /> : <Copy size={14} />}
              <span>{copiedVitrine ? 'Copiado' : 'Copiar Link'}</span>
            </button>

            <button
              type="button"
              onClick={handleShareVitrineWhatsApp}
              className="flex-1 sm:flex-none px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-black text-xs uppercase tracking-wider flex items-center justify-center gap-1.5 active:scale-95 transition-all cursor-pointer"
            >
              <Share2 size={14} />
              <span>WhatsApp</span>
            </button>
          </div>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 text-theme-text-muted" size={16} />
          <input
            type="text"
            value={searchQuery}
            onChange={e => setSearchQuery(e.target.value)}
            placeholder="Buscar por anilha, nome ou raça..."
            className="w-full bg-theme-surface border border-theme-border rounded-xl pl-10 pr-4 py-2.5 text-xs text-white placeholder:text-theme-text-muted focus:border-theme-primary outline-none transition-colors"
          />
        </div>

        {/* Filter Pills */}
        <div className="flex items-center gap-1.5 p-1 bg-theme-surface border border-theme-border rounded-xl shrink-0 overflow-x-auto">
          <button
            type="button"
            onClick={() => setFilterMode('all')}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer whitespace-nowrap ${
              filterMode === 'all'
                ? 'bg-white/10 text-white'
                : 'text-theme-text-muted hover:text-white'
            }`}
          >
            Disponíveis ({availableBirds.length})
          </button>
          <button
            type="button"
            onClick={() => setFilterMode('inVitrine')}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer whitespace-nowrap ${
              filterMode === 'inVitrine'
                ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                : 'text-theme-text-muted hover:text-white'
            }`}
          >
            Na Vitrine ({vitrineBirds.length})
          </button>
          <button
            type="button"
            onClick={() => setFilterMode('outVitrine')}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer whitespace-nowrap ${
              filterMode === 'outVitrine'
                ? 'bg-white/10 text-white'
                : 'text-theme-text-muted hover:text-white'
            }`}
          >
            Fora ({Math.max(0, availableBirds.length - vitrineBirds.length)})
          </button>
        </div>
      </div>

      {/* Birds Grid */}
      {filteredBirds.length === 0 ? (
        <div className="p-8 text-center bg-theme-surface border border-theme-border rounded-2xl space-y-2">
          <Store size={36} className="mx-auto text-amber-400/60" />
          <p className="text-sm font-bold text-white">
            {availableBirds.length === 0 
              ? 'Nenhuma ave ativa disponível para a vitrine' 
              : 'Nenhuma ave encontrada com os filtros atuais'}
          </p>
          <p className="text-xs text-theme-text-muted max-w-sm mx-auto leading-relaxed">
            {availableBirds.length === 0
              ? 'Aves vendidas, abatidas ou falecidas são protegidas e filtradas automaticamente do catálogo da vitrine.'
              : 'Tente alterar os termos da busca ou selecione outra categoria acima.'}
          </p>
        </div>
      ) : (
        <>
          <div id="vitrine-bird-list" className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {visibleBirds.map(b => (
            <div 
              key={b.id}
              className={`p-4 rounded-2xl border transition-all space-y-3 bg-theme-surface ${
                (b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine)
                  ? 'border-amber-500/50 shadow-lg shadow-amber-500/5' 
                  : 'border-theme-border opacity-85 hover:opacity-100'
              }`}
            >
              {/* Header with Photo & Anilha */}
              <div className="flex items-center gap-3">
                <div className="w-16 h-16 rounded-xl bg-black overflow-hidden border border-theme-border shrink-0 relative flex items-center justify-center">
                  <SmartBirdImage
                    src={b.imagem || (b.imagens && b.imagens[0])}
                    alt={b.anilha}
                    gender={b.sexo}
                    className="w-full h-full object-cover"
                    fallbackClassName="text-xl select-none opacity-40"
                  />
                  {Boolean(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine) && (
                    <div className="absolute top-1 right-1 w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
                  )}
                </div>

                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-mono text-xs font-black text-amber-400 truncate">{b.anilha}</span>
                    <span className="text-[9px] px-1.5 py-0.5 rounded bg-white/5 text-zinc-300 font-bold uppercase">
                      {b.sexo}
                    </span>
                  </div>
                  <h3 className="text-xs font-bold text-white truncate mt-0.5">{b.nome || 'Sem nome'}</h3>
                  <p className="text-[11px] text-theme-text-muted truncate">{b.raca}</p>
                </div>
              </div>

              {/* Vitrine Toggle & Settings */}
              <div className="pt-2 border-t border-theme-border space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-zinc-300 flex items-center gap-1.5">
                    <Store size={13} className={(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine) ? 'text-amber-400' : 'text-zinc-500'} />
                    <span>Exibir na Vitrine</span>
                  </span>
                  <label className="relative inline-flex items-center cursor-pointer">
                    <input 
                      type="checkbox"
                      checked={Boolean(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine)}
                      onChange={e => {
                        const isCurrentlyIn = Boolean(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine);
                        if (!isCurrentlyIn && e.target.checked && vitrineBirds.length >= 30) {
                          showToast('A vitrine atingiu a capacidade máxima de 30 aves ao todo. Desmarque alguma ave para adicionar esta.', 'warning');
                          return;
                        }
                        toggleBirdVitrine(b.id, e.target.checked);
                        triggerLight();
                      }}
                      className="sr-only peer"
                    />
                    <div className="w-9 h-5 bg-zinc-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-amber-500" />
                  </label>
                </div>

                {(b.inVitrine !== undefined ? b.inVitrine : vitrineConfig[b.id]?.inVitrine) && (
                  <div className="grid grid-cols-2 gap-2 pt-1 animate-scale-up">
                    <div className="space-y-1">
                      <label className="text-[9px] uppercase font-bold text-zinc-500 block">Preço (R$)</label>
                      <input 
                        type="text"
                        defaultValue={b.vitrinePrice || vitrineConfig[b.id]?.vitrinePrice || ''}
                        onBlur={e => toggleBirdVitrine(b.id, true, e.target.value, b.vitrineStatus || vitrineConfig[b.id]?.vitrineStatus)}
                        placeholder="Ex: R$ 1.500"
                        className="w-full bg-theme-base border border-theme-border rounded-lg px-2 py-1 text-xs text-white outline-none focus:border-amber-400 font-mono"
                      />
                    </div>

                    <div className="space-y-1">
                      <label className="text-[9px] uppercase font-bold text-zinc-500 block">Status</label>
                      <select 
                        defaultValue={b.vitrineStatus || vitrineConfig[b.id]?.vitrineStatus || 'Disponível'}
                        onChange={e => toggleBirdVitrine(b.id, true, b.vitrinePrice || vitrineConfig[b.id]?.vitrinePrice, e.target.value as any)}
                        className="w-full bg-theme-base border border-theme-border rounded-lg px-2 py-1 text-xs text-white outline-none focus:border-amber-400"
                      >
                        <option value="Disponível">Disponível</option>
                        <option value="Destaque">Destaque ⭐</option>
                        <option value="Reservado">Reservado</option>
                        <option value="Vendido">Vendido</option>
                      </select>
                    </div>
                  </div>
                )}
              </div>

              {/* Action Button: Compartilhar Ficha Individual */}
              <button
                type="button"
                onClick={() => setSelectedBirdToShare(b)}
                className="w-full py-2 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-xs font-bold text-zinc-300 flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              >
                <Share2 size={13} className="text-amber-400" />
                <span>Compartilhar Ficha desta Ave</span>
              </button>
            </div>
          ))}
        </div>

        {filteredBirds.length > visibleCount && (
          <div ref={loadMoreRef} className="flex flex-col items-center justify-center mt-6 gap-2 py-4">
            <button
              type="button"
              onClick={() => setVisibleCount(prev => prev + PAGE_SIZE)}
              className="px-6 py-2.5 rounded-xl bg-theme-surface hover:bg-theme-surface-hover border border-theme-border/60 hover:border-theme-primary/50 text-white font-bold text-xs uppercase tracking-wider transition-all active:scale-95 shadow-md flex items-center gap-2 cursor-pointer"
            >
              <Plus size={14} className="text-theme-primary" />
              <span>Carregar mais aves ({visibleBirds.length} de {filteredBirds.length})</span>
            </button>
            <span className="text-[10px] text-theme-text-muted">
              Mostrando {visibleBirds.length} de {filteredBirds.length} aves
            </span>
          </div>
        )}
        </>
      )}

      {/* Share Bird Modal Portal */}
      {selectedBirdToShare && (
        <ShareBirdModal
          bird={selectedBirdToShare}
          onClose={() => setSelectedBirdToShare(null)}
        />
      )}
    </div>
  );
}
