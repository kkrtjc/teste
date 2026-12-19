-- ==============================================================================
-- Mura Manager - Migration 001: Lockdown de Segurança em allowed_cpfs
-- 1. Remove coluna de senha em texto plano (caso exista).
-- 2. Ativa Row-Level Security (RLS).
-- 3. Revoga INSERT, UPDATE e DELETE de anon e authenticated.
-- 4. Permite apenas SELECT restrito ao próprio usuário autenticado.
-- ==============================================================================

-- 1. Erradicar coluna de senha em texto plano
ALTER TABLE public.allowed_cpfs
  DROP COLUMN IF EXISTS senha;

-- 2. Ativar RLS
ALTER TABLE public.allowed_cpfs
  ENABLE ROW LEVEL SECURITY;

-- 3. Revogar permissões de escrita direta pelo cliente (anon e authenticated)
REVOKE INSERT, UPDATE, DELETE ON public.allowed_cpfs FROM anon, authenticated;
GRANT SELECT ON public.allowed_cpfs TO authenticated;

-- 4. Remover políticas permissivas antigas e criar política estrita de SELECT
DROP POLICY IF EXISTS "Users can view their own allowed_cpfs" ON public.allowed_cpfs;
DROP POLICY IF EXISTS "Enable read access for all users" ON public.allowed_cpfs;
DROP POLICY IF EXISTS "Enable insert for all users" ON public.allowed_cpfs;
DROP POLICY IF EXISTS "Enable update for all users" ON public.allowed_cpfs;

CREATE POLICY "Users can view their own allowed_cpfs"
  ON public.allowed_cpfs
  FOR SELECT
  TO authenticated
  USING (
    lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
    OR (
      coalesce(auth.jwt() -> 'user_metadata' ->> 'cpf', '') <> ''
      AND cpf = (auth.jwt() -> 'user_metadata' ->> 'cpf')
    )
  );
