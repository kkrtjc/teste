-- ==============================================================================
-- Mura Manager - Migration 003: Índices Compostos e Funções RPC Atômicas
-- ==============================================================================
-- Garante:
-- 1. Índices compostos em (user_id, created_at DESC) e chaves de consulta frequente.
-- 2. RPC atômica `rpc_register_bird_movement` (bird_movements + birds em 1 transação).
-- 3. RPC atômica `rpc_ensure_user_profile` (provisionamento idempotente de perfil).
-- ==============================================================================

-- ── 1. ÍNDICES COMPOSTOS PARA ESCALA E PERFORMANCE ────────────────────────────
CREATE INDEX IF NOT EXISTS idx_birds_user_created
  ON public.birds (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_birds_user_anilha
  ON public.birds (user_id, anilha);

CREATE INDEX IF NOT EXISTS idx_breeds_user_nome
  ON public.breeds (user_id, nome);

CREATE INDEX IF NOT EXISTS idx_couples_user_created
  ON public.couples (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_bird_movements_user_created
  ON public.bird_movements (user_id, created_at DESC);

-- ── 2. RPC ATÔMICA: MOVIMENTAÇÃO DE AVE (LEDGER + STATUS DA AVE) ─────────────
CREATE OR REPLACE FUNCTION public.rpc_register_bird_movement(
  p_movement_id text,
  p_ave_id text,
  p_tipo text,
  p_data text,
  p_ave_snapshot jsonb DEFAULT '{}'::jsonb,
  p_valor_centavos bigint DEFAULT 0,
  p_custo_aquisicao_centavos bigint DEFAULT NULL,
  p_comprador_nome text DEFAULT NULL,
  p_comprador_contato text DEFAULT NULL,
  p_forma_pagamento text DEFAULT NULL,
  p_status_pagamento text DEFAULT NULL,
  p_data_pagamento text DEFAULT NULL,
  p_motivo_perda text DEFAULT NULL,
  p_observacoes text DEFAULT NULL,
  p_origem text DEFAULT NULL,
  p_idempotency_key text DEFAULT NULL,
  p_bird_new_status text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_uid uuid;
  v_bird_owner uuid;
  v_existing_id text;
BEGIN
  -- Validação estrita de autenticação
  v_uid := auth.uid();
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'Authentication required' USING ERRCODE = '42501';
  END IF;

  -- Verifica posse da ave (previne IDOR / escrita em ave de outro tenant)
  SELECT user_id INTO v_bird_owner
  FROM public.birds
  WHERE id = p_ave_id
  FOR UPDATE;

  IF v_bird_owner IS NOT NULL AND v_bird_owner <> v_uid THEN
    RAISE EXCEPTION 'Forbidden: bird belongs to another user' USING ERRCODE = '42501';
  END IF;

  -- Idempotência por chave de idempotência do mesmo usuário
  IF p_idempotency_key IS NOT NULL AND p_idempotency_key <> '' THEN
    SELECT id INTO v_existing_id
    FROM public.bird_movements
    WHERE user_id = v_uid
      AND idempotency_key = p_idempotency_key
    LIMIT 1;

    IF v_existing_id IS NOT NULL THEN
      RETURN jsonb_build_object(
        'ok', true,
        'idempotent', true,
        'movement_id', v_existing_id,
        'bird_id', p_ave_id
      );
    END IF;
  END IF;

  -- 1) Grava a movimentação no livro-razão (somente para auth.uid())
  INSERT INTO public.bird_movements (
    id, user_id, tipo, data, ave_id, ave_snapshot,
    valor_centavos, custo_aquisicao_centavos, comprador_nome, comprador_contato,
    forma_pagamento, status_pagamento, data_pagamento, motivo_perda,
    observacoes, origem, idempotency_key, estornado, created_at, updated_at
  )
  VALUES (
    p_movement_id, v_uid, p_tipo, p_data, p_ave_id, COALESCE(p_ave_snapshot, '{}'::jsonb),
    COALESCE(p_valor_centavos, 0), p_custo_aquisicao_centavos, p_comprador_nome, p_comprador_contato,
    p_forma_pagamento, p_status_pagamento, p_data_pagamento, p_motivo_perda,
    p_observacoes, p_origem, p_idempotency_key, false, now(), now()
  )
  ON CONFLICT (id) DO UPDATE SET
    valor_centavos = EXCLUDED.valor_centavos,
    comprador_nome = EXCLUDED.comprador_nome,
    comprador_contato = EXCLUDED.comprador_contato,
    forma_pagamento = EXCLUDED.forma_pagamento,
    status_pagamento = EXCLUDED.status_pagamento,
    data_pagamento = EXCLUDED.data_pagamento,
    observacoes = EXCLUDED.observacoes,
    updated_at = now()
  WHERE public.bird_movements.user_id = v_uid;

  -- 2) Atualiza atomicamente o status da ave na mesma transação
  IF p_bird_new_status IS NOT NULL AND p_bird_new_status <> '' AND v_bird_owner = v_uid THEN
    UPDATE public.birds
    SET status = p_bird_new_status,
        updated_at = now()
    WHERE id = p_ave_id
      AND user_id = v_uid;
  END IF;

  RETURN jsonb_build_object(
    'ok', true,
    'idempotent', false,
    'movement_id', p_movement_id,
    'bird_id', p_ave_id,
    'status', COALESCE(p_bird_new_status, '')
  );
END;
$$;

REVOKE ALL ON FUNCTION public.rpc_register_bird_movement(
  text, text, text, text, jsonb, bigint, bigint, text, text, text, text, text, text, text, text, text, text
) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.rpc_register_bird_movement(
  text, text, text, text, jsonb, bigint, bigint, text, text, text, text, text, text, text, text, text, text
) TO authenticated;

-- ── 3. RPC ATÔMICA: PROVISIONAMENTO IDEMPOTENTE DE PERFIL ─────────────────────
CREATE OR REPLACE FUNCTION public.rpc_ensure_user_profile(
  p_name text DEFAULT NULL,
  p_email text DEFAULT NULL,
  p_phone text DEFAULT NULL,
  p_photo text DEFAULT NULL
)
RETURNS public.profiles
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_uid uuid;
  v_email text;
  v_row public.profiles;
BEGIN
  v_uid := auth.uid();
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'Authentication required' USING ERRCODE = '42501';
  END IF;

  v_email := COALESCE(NULLIF(trim(p_email), ''), NULLIF(auth.jwt() ->> 'email', ''));

  INSERT INTO public.profiles (id, name, email, phone, photo, created_at, updated_at)
  VALUES (
    v_uid,
    NULLIF(trim(COALESCE(p_name, '')), ''),
    v_email,
    NULLIF(trim(COALESCE(p_phone, '')), ''),
    NULLIF(trim(COALESCE(p_photo, '')), ''),
    now(),
    now()
  )
  ON CONFLICT (id) DO UPDATE SET
    name = COALESCE(NULLIF(trim(EXCLUDED.name), ''), public.profiles.name),
    email = COALESCE(NULLIF(trim(EXCLUDED.email), ''), public.profiles.email),
    phone = COALESCE(NULLIF(trim(EXCLUDED.phone), ''), public.profiles.phone),
    photo = COALESCE(NULLIF(trim(EXCLUDED.photo), ''), public.profiles.photo),
    updated_at = now()
  RETURNING * INTO v_row;

  RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.rpc_ensure_user_profile(text, text, text, text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.rpc_ensure_user_profile(text, text, text, text) TO authenticated;
