import React, { useState, useEffect } from 'react';
import { getSyncCachedImage, getCachedBirdImage } from '../../lib/birdImageCache';

interface SmartBirdImageProps extends Omit<React.ImgHTMLAttributes<HTMLImageElement>, 'src'> {
  src?: string | null;
  alt?: string;
  gender?: 'Macho' | 'Fêmea' | string;
  className?: string;
  fallbackClassName?: string;
}

export const SmartBirdImage = React.memo(function SmartBirdImage({
  src,
  alt = 'Foto da ave',
  gender,
  className = 'w-full h-full object-cover',
  fallbackClassName,
  ...props
}: SmartBirdImageProps) {
  // 1. Tenta carregar síncrono da memória RAM do celular (0ms absoluto)
  const [resolvedSrc, setResolvedSrc] = useState<string | null>(() => {
    if (!src) return null;
    return getSyncCachedImage(src) || src;
  });
  const [hasError, setHasError] = useState(false);

  useEffect(() => {
    if (!src) {
      setResolvedSrc(null);
      return;
    }

    setHasError(false);

    // Se já é base64 local, usa imediatamente
    if (src.startsWith('data:')) {
      setResolvedSrc(src);
      return;
    }

    // Se já está no cache síncrono de RAM, usa imediatamente (0ms)
    const syncCached = getSyncCachedImage(src);
    if (syncCached) {
      setResolvedSrc(syncCached);
      return;
    }

    // Para URLs remotas quando online: usa a URL diretamente no <img> com cache HTTP/SW nativo,
    // evitando FileReader.readAsDataURL e dupla decodificação na thread JS em celulares antigos.
    const isRemoteUrl = src.startsWith('http://') || src.startsWith('https://');
    if (isRemoteUrl && (typeof navigator === 'undefined' || navigator.onLine !== false)) {
      setResolvedSrc(src);
      return;
    }

    let isMounted = true;
    // Offline ou chave local (bird_local:...): consulta o cache local (IndexedDB)
    getCachedBirdImage(src).then(cached => {
      if (isMounted && cached) {
        setResolvedSrc(cached);
      }
    }).catch(() => {
      if (isMounted) setResolvedSrc(src);
    });

    return () => {
      isMounted = false;
    };
  }, [src]);

  if (!resolvedSrc || hasError) {
    return (
      <span className={fallbackClassName || "text-5xl group-hover:scale-105 transition-transform duration-300 select-none opacity-40"}>
        {gender === 'Macho' ? '🐓' : '🐔'}
      </span>
    );
  }

  return (
    <img
      src={resolvedSrc}
      alt={alt}
      loading="lazy"
      decoding="async"
      onError={() => {
        // Se falhou ao carregar URL remota (ex: rede instável), tenta recuperar do cache IndexedDB antes do fallback
        if (src && (src.startsWith('http://') || src.startsWith('https://')) && resolvedSrc === src) {
          getCachedBirdImage(src)
            .then(cached => {
              if (cached && cached !== src) {
                setResolvedSrc(cached);
              } else {
                setHasError(true);
              }
            })
            .catch(() => setHasError(true));
          return;
        }
        setHasError(true);
      }}
      className={className}
      {...props}
    />
  );
});
