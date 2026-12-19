-- ==============================================================================
-- MURA MANAGER - AUDITORIA 1: ESTRUTURA E METADADOS (READ-ONLY)
-- Arquivo: auditoria_sql/auditoria_estrutura_read_only.sql
-- Finalidade: Inspeção rigorosa de tabelas, colunas, tipos, constraints compostas,
--             índices, triggers, funções, políticas RLS e privilégios (tabela e coluna).
-- Impacto: Extremamente baixo (apenas consultas em information_schema e pg_catalog).
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- 1. EXISTÊNCIA DAS TABELAS NO SCHEMA PUBLIC
-- ------------------------------------------------------------------------------
select 
  table_schema, 
  table_name, 
  table_type
from information_schema.tables
where table_schema = 'public' 
  and table_name in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by table_name;

-- ------------------------------------------------------------------------------
-- 2. COLUNAS, TIPOS DE DADOS, NULABILIDADE E DEFAULTS
-- ------------------------------------------------------------------------------
select 
  table_name, 
  ordinal_position,
  column_name, 
  data_type, 
  udt_name,
  is_nullable, 
  column_default
from information_schema.columns
where table_schema = 'public' 
  and table_name in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by table_name, ordinal_position;

-- ------------------------------------------------------------------------------
-- 3. CHAVES PRIMÁRIAS, CHAVES ÚNICAS E CHAVES ESTRANGEIRAS (COM POSIÇÃO EXATA DE COLUNAS COMPOSTAS)
-- ------------------------------------------------------------------------------
select
  tc.table_name,
  tc.constraint_name,
  tc.constraint_type,
  kcu.position_in_unique_constraint,
  kcu.column_name as local_column,
  ccu.foreign_table_name,
  ccu.foreign_column_name,
  rc.delete_rule,
  rc.update_rule
from information_schema.table_constraints tc
join information_schema.key_column_usage kcu
  on tc.constraint_name = kcu.constraint_name
  and tc.table_schema = kcu.table_schema
left join information_schema.referential_constraints rc
  on tc.constraint_name = rc.constraint_name
  and tc.table_schema = rc.constraint_schema
left join (
  select 
    r_kcu.constraint_name,
    r_kcu.table_schema,
    r_kcu.table_name as foreign_table_name,
    r_kcu.column_name as foreign_column_name,
    r_kcu.ordinal_position
  from information_schema.key_column_usage r_kcu
) ccu
  on rc.unique_constraint_name = ccu.constraint_name
  and rc.unique_constraint_schema = ccu.table_schema
  and kcu.position_in_unique_constraint = ccu.ordinal_position
where tc.table_schema = 'public'
  and tc.table_name in ('birds', 'bird_movements')
order by tc.table_name, tc.constraint_type, tc.constraint_name, kcu.ordinal_position;

-- ------------------------------------------------------------------------------
-- 4. CHECK CONSTRAINTS E RESTRIÇÕES DE VALIDAÇÃO
-- ------------------------------------------------------------------------------
select
  tc.table_name,
  tc.constraint_name,
  cc.check_clause
from information_schema.table_constraints tc
join information_schema.check_constraints cc
  on tc.constraint_name = cc.constraint_name
  and tc.table_schema = cc.constraint_schema
where tc.table_schema = 'public'
  and tc.table_name in ('birds', 'bird_movements')
order by tc.table_name, tc.constraint_name;

-- ------------------------------------------------------------------------------
-- 5. ÍNDICES EXISTENTES (INCLUINDO PARCIAIS E ÚNICOS)
-- ------------------------------------------------------------------------------
select
  schemaname,
  tablename,
  indexname,
  indexdef
from pg_indexes
where schemaname = 'public'
  and tablename in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by tablename, indexname;

-- ------------------------------------------------------------------------------
-- 6. TRIGGERS EXISTENTES NAS TABELAS
-- ------------------------------------------------------------------------------
select 
  event_object_table as table_name,
  trigger_name,
  event_manipulation as event,
  action_timing as timing,
  action_statement as statement
from information_schema.triggers
where trigger_schema = 'public'
  and event_object_table in ('birds', 'bird_movements')
order by event_object_table, trigger_name;

-- ------------------------------------------------------------------------------
-- 7. FUNÇÕES RELACIONADAS A MOVIMENTAÇÕES, ESTORNO E VALIDAÇÃO DE DATAS
-- ------------------------------------------------------------------------------
select 
  p.proname as function_name,
  pg_get_function_identity_arguments(p.oid) as arguments,
  l.lanname as language,
  case when p.provolatile = 'i' then 'IMMUTABLE'
       when p.provolatile = 's' then 'STABLE'
       else 'VOLATILE' end as volatility
from pg_proc p
join pg_namespace n on p.pronamespace = n.oid
join pg_language l on p.prolang = l.oid
where n.nspname = 'public'
  and (p.proname ilike '%bird%' or p.proname ilike '%movement%' or p.proname ilike '%iso_date%')
order by p.proname;

-- ------------------------------------------------------------------------------
-- 8. ESTADO GERAL DE ROW LEVEL SECURITY (RLS)
-- ------------------------------------------------------------------------------
select 
  schemaname,
  tablename,
  rowsecurity as rls_enabled
from pg_tables
where schemaname = 'public'
  and tablename in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by tablename;

-- ------------------------------------------------------------------------------
-- 9. DETALHAMENTO DAS POLÍTICAS DE RLS EXISTENTES
-- ------------------------------------------------------------------------------
select 
  schemaname,
  tablename,
  policyname,
  permissive,
  roles,
  cmd,
  qual as using_expression,
  with_check as with_check_expression
from pg_policies
where schemaname = 'public'
  and tablename in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by tablename, policyname;

-- ------------------------------------------------------------------------------
-- 10. PRIVILÉGIOS DE TABELA E PRIVILÉGIOS ESPECÍFICOS DE COLUNA
-- ------------------------------------------------------------------------------
-- 10.1 Privilégios ao nível de tabela
select 
  grantee,
  table_name,
  privilege_type,
  is_grantable
from information_schema.role_table_grants
where table_schema = 'public'
  and table_name in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by table_name, grantee, privilege_type;

-- 10.2 Privilégios ao nível de coluna
select 
  grantee,
  table_name,
  column_name,
  privilege_type,
  is_grantable
from information_schema.column_privileges
where table_schema = 'public'
  and table_name in ('birds', 'bird_movements', 'bird_movements_unmigrated_log')
order by table_name, column_name, grantee, privilege_type;
