-- ==============================================================================
-- Mura Manager - Migration 002: Schema Principal Idempotente e RLS Total
-- ==============================================================================
-- NOTA DE PROVENIÊNCIA:
-- - `bird_movements`: schema já versionado em `supabase/bird_movements.sql`.
-- - `allowed_cpfs`: lockdown já versionado em `001_lockdown_allowed_cpfs.sql`.
-- - `profiles`, `birds`, `breeds`, `couples`, `payment_events`: colunas inferidas
--   a partir do código-fonte em `src/` e `workers/mura-api/src/index.ts`.
-- Todas as instruções são idempotentes (IF NOT EXISTS / DROP POLICY IF EXISTS).
-- ==============================================================================

-- 1. PROFILES (inferido de AppContext.tsx e AuthContext.tsx)
CREATE TABLE IF NOT EXISTS public.profiles (
  id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  name text,
  photo text,
  email text,
  phone text,
  role text DEFAULT 'user',
  is_admin boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS role text DEFAULT 'user';
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view their own profile" ON public.profiles;
CREATE POLICY "Users can view their own profile"
  ON public.profiles FOR SELECT TO authenticated
  USING (auth.uid() = id);

DROP POLICY IF EXISTS "Users can insert their own profile" ON public.profiles;
CREATE POLICY "Users can insert their own profile"
  ON public.profiles FOR INSERT TO authenticated
  WITH CHECK (auth.uid() = id);

DROP POLICY IF EXISTS "Users can update their own profile" ON public.profiles;
CREATE POLICY "Users can update their own profile"
  ON public.profiles FOR UPDATE TO authenticated
  USING (auth.uid() = id)
  WITH CHECK (auth.uid() = id);

DROP POLICY IF EXISTS "Users can delete their own profile" ON public.profiles;
CREATE POLICY "Users can delete their own profile"
  ON public.profiles FOR DELETE TO authenticated
  USING (auth.uid() = id);

-- 2. ALLOWED_CPFS (inferido de AuthContext.tsx + workers/mura-api; reforça RLS)
CREATE TABLE IF NOT EXISTS public.allowed_cpfs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  cpf text UNIQUE,
  email text UNIQUE,
  nome text,
  whatsapp text,
  expires_at timestamptz,
  role text DEFAULT 'user',
  is_admin boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.allowed_cpfs DROP COLUMN IF EXISTS senha;
ALTER TABLE public.allowed_cpfs ADD COLUMN IF NOT EXISTS role text DEFAULT 'user';
ALTER TABLE public.allowed_cpfs ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;
ALTER TABLE public.allowed_cpfs ENABLE ROW LEVEL SECURITY;
REVOKE INSERT, UPDATE, DELETE ON public.allowed_cpfs FROM anon, authenticated;
GRANT SELECT ON public.allowed_cpfs TO authenticated;

-- 3. PAYMENT_EVENTS (inferido de workers/mura-api/src/index.ts — somente service_role)
CREATE TABLE IF NOT EXISTS public.payment_events (
  payment_id text PRIMARY KEY,
  email text,
  cpf text,
  status text NOT NULL,
  processed_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.payment_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.payment_events FROM anon, authenticated;
DROP POLICY IF EXISTS "Deny all client access to payment_events" ON public.payment_events;

-- 4. BREEDS (inferido de AppContext.tsx)
CREATE TABLE IF NOT EXISTS public.breeds (
  id text PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  nome text NOT NULL,
  foco text DEFAULT '',
  descricao text DEFAULT '',
  imagem text,
  tempo_crescimento integer DEFAULT 0,
  peso_medio text DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.breeds ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view their own breeds" ON public.breeds;
CREATE POLICY "Users can view their own breeds"
  ON public.breeds FOR SELECT TO authenticated
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert their own breeds" ON public.breeds;
CREATE POLICY "Users can insert their own breeds"
  ON public.breeds FOR INSERT TO authenticated
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update their own breeds" ON public.breeds;
CREATE POLICY "Users can update their own breeds"
  ON public.breeds FOR UPDATE TO authenticated
  USING (auth.uid() = user_id)
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete their own breeds" ON public.breeds;
CREATE POLICY "Users can delete their own breeds"
  ON public.breeds FOR DELETE TO authenticated
  USING (auth.uid() = user_id);

-- 5. BIRDS (inferido de AppContext.tsx e auditoria_sql/)
CREATE TABLE IF NOT EXISTS public.birds (
  id text PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  anilha text NOT NULL DEFAULT '',
  nome text,
  sexo text,
  raca text,
  baia text DEFAULT 'ND',
  status text DEFAULT 'Adulto',
  vacinas jsonb DEFAULT '[]'::jsonb,
  origem text,
  casal_id text,
  pai_id text,
  mae_id text,
  is_pai_externo boolean DEFAULT false,
  is_mae_externo boolean DEFAULT false,
  data_nascimento text,
  peso text,
  observacoes text,
  imagem text,
  imagens jsonb DEFAULT '[]'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.birds ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view their own birds" ON public.birds;
CREATE POLICY "Users can view their own birds"
  ON public.birds FOR SELECT TO authenticated
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert their own birds" ON public.birds;
CREATE POLICY "Users can insert their own birds"
  ON public.birds FOR INSERT TO authenticated
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update their own birds" ON public.birds;
CREATE POLICY "Users can update their own birds"
  ON public.birds FOR UPDATE TO authenticated
  USING (auth.uid() = user_id)
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete their own birds" ON public.birds;
CREATE POLICY "Users can delete their own birds"
  ON public.birds FOR DELETE TO authenticated
  USING (auth.uid() = user_id);

-- 6. COUPLES (inferido de AppContext.tsx)
CREATE TABLE IF NOT EXISTS public.couples (
  id text PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  macho_id text,
  femea_id text,
  objetivo text,
  data_inicio text,
  status text DEFAULT 'Ativo',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.couples ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can view their own couples" ON public.couples;
CREATE POLICY "Users can view their own couples"
  ON public.couples FOR SELECT TO authenticated
  USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can insert their own couples" ON public.couples;
CREATE POLICY "Users can insert their own couples"
  ON public.couples FOR INSERT TO authenticated
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can update their own couples" ON public.couples;
CREATE POLICY "Users can update their own couples"
  ON public.couples FOR UPDATE TO authenticated
  USING (auth.uid() = user_id)
  WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users can delete their own couples" ON public.couples;
CREATE POLICY "Users can delete their own couples"
  ON public.couples FOR DELETE TO authenticated
  USING (auth.uid() = user_id);

-- 7. BIRD_MOVEMENTS (reforça RLS caso ainda não tenha sido rodado bird_movements.sql)
ALTER TABLE IF EXISTS public.bird_movements ENABLE ROW LEVEL SECURITY;
