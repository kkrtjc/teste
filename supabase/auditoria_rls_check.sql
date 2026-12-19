-- ==============================================================================
-- Mura Manager - Auditoria de Segurança e RLS (Somente Leitura)
-- Executar no SQL Editor do Supabase após aplicar as migrations 001, 002 e 003.
-- ==============================================================================

-- 1. Status de RLS (rowsecurity) em todas as tabelas do schema public
SELECT
  n.nspname AS schema_name,
  c.relname AS table_name,
  c.relrowsecurity AS rls_enabled,
  c.relforcerowsecurity AS rls_forced,
  (
    SELECT count(*)
    FROM pg_policies p
    WHERE p.schemaname = n.nspname
      AND p.tablename = c.relname
  ) AS policy_count
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind = 'r'
ORDER BY c.relrowsecurity ASC, policy_count ASC, c.relname ASC;

-- 2. Alerta explícito: tabelas sem RLS ou sem nenhuma política ativa
SELECT
  c.relname AS vulnerable_table,
  c.relrowsecurity AS rls_enabled,
  count(p.policyname) AS active_policies
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_policies p ON p.schemaname = n.nspname AND p.tablename = c.relname
WHERE n.nspname = 'public'
  AND c.relkind = 'r'
GROUP BY c.relname, c.relrowsecurity
HAVING c.relrowsecurity = false OR count(p.policyname) = 0
ORDER BY c.relname;

-- 3. Listagem detalhada de todas as políticas RLS ativas no schema public
SELECT
  schemaname,
  tablename,
  policyname,
  permissive,
  roles,
  cmd,
  qual AS using_expression,
  with_check AS with_check_expression
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, cmd, policyname;
