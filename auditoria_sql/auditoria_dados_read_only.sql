-- ==============================================================================
-- MURA MANAGER - AUDITORIA 2: DADOS E ENVELOPES HISTÓRICOS (READ-ONLY)
-- Arquivo: auditoria_sql/auditoria_dados_read_only.sql
-- Versão: 2.1 (Totalmente idempotente, 100% livre de DDL/CREATE FUNCTION)
-- ==============================================================================
-- Finalidade:
-- Avaliação volumétrica e forense de dados e envelopes históricos sem:
-- 1. Criar tabelas, funções (nem mesmo em pg_temp) ou qualquer DDL.
-- 2. Interromper consultas diante de JSON inválido, overflow numérico ou datas espúrias.
-- 3. Quebrar por ausência de tabelas ou colunas específicas.
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- CONSULTA 1: VOLUMETRIA E RESUMO DE AVES POR USUÁRIO (100% READ-ONLY / SEM PII)
-- ------------------------------------------------------------------------------
select 
  b.user_id,
  count(*) as total_aves,
  count(*) filter (where b.observacoes like '%[[VITRINE:%') as aves_com_envelope_vitrine,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('vendido')) as aves_status_vendido,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('faleceu', 'morto')) as aves_status_morto,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('adulto', 'frango', 'pintor')) as aves_status_ativo
from public.birds b
group by b.user_id
order by total_aves desc;

-- ------------------------------------------------------------------------------
-- CONSULTA 2: INSPEÇÃO DINÂMICA DE TABELA E COLUNAS DE bird_movements
-- Verifica individualmente a existência de cada coluna antes de montar a consulta.
-- Se faltar qualquer coluna, emite diagnóstico preciso sem executar consulta incompatível.
-- ------------------------------------------------------------------------------
do $$
declare
  v_table_exists boolean;
  v_missing_cols text[] := array[]::text[];
  v_required_col text;
  v_required_cols text[] := array['user_id', 'estornado', 'status_pagamento'];
  v_rec record;
  v_sql text;
begin
  select exists (
    select 1 from information_schema.tables 
    where table_schema = 'public' and table_name = 'bird_movements'
  ) into v_table_exists;

  if not v_table_exists then
    raise notice '====================================================================';
    raise notice '[AUDITORIA bird_movements] Tabela public.bird_movements NÃO existe no banco.';
    raise notice 'Nenhuma consulta de dados de movimentações pode ser executada.';
    raise notice '====================================================================';
    return;
  end if;

  -- Inspeção individual de cada coluna necessária
  foreach v_required_col in array v_required_cols loop
    if not exists (
      select 1 from information_schema.columns 
      where table_schema = 'public' 
        and table_name = 'bird_movements' 
        and column_name = v_required_col
    ) then
      v_missing_cols := array_append(v_missing_cols, v_required_col);
    end if;
  end loop;

  if array_length(v_missing_cols, 1) > 0 then
    raise notice '====================================================================';
    raise notice '[AUDITORIA bird_movements] Tabela existe, porém COLUNAS ESTÃO AUSENTES:';
    raise notice 'Colunas ausentes identificadas: %', array_to_string(v_missing_cols, ', ');
    raise notice 'A consulta foi cancelada defensivamente para não gerar erro de coluna inexistente.';
    raise notice '====================================================================';
    return;
  end if;

  -- Todas as colunas existem: executa dinamicamente a contagem agregada
  v_sql := 'select 
              user_id,
              count(*) as total,
              count(*) filter (where estornado = true) as estornadas,
              count(*) filter (where status_pagamento = ''pago'') as pagas,
              count(*) filter (where status_pagamento = ''pendente'') as pendentes
            from public.bird_movements
            group by user_id';

  raise notice '====================================================================';
  raise notice '[AUDITORIA bird_movements] Estrutura compatível. Resultados apurados:';
  for v_rec in execute v_sql loop
    raise notice 'User: % | Total: % | Estornadas: % | Pagas: % | Pendentes: %',
      v_rec.user_id, v_rec.total, v_rec.estornadas, v_rec.pagas, v_rec.pendentes;
  end loop;
  raise notice '====================================================================';
end $$;

-- ------------------------------------------------------------------------------
-- CONSULTA 3: ANÁLISE FORENSE DE ENVELOPES [[VITRINE:...]] (100% SELECT / SEM DDL)
--
-- ESTRATÉGIA DE PARSE SEGURO DE JSON:
-- No PostgreSQL 16+, a função nativa `pg_input_is_valid(m[1], 'jsonb')` realiza
-- validação nativa de sintaxe JSON sem disparar exceção.
-- Em versões anteriores do PostgreSQL (12 a 15), como `::jsonb` dispararia exceção
-- diante de strings com erros de sintaxe e estamos impedidos de criar funções (CREATE FUNCTION),
-- utilizamos extração puramente léxica/declarativa via REGEXP/LIKE para auditar
-- chaves, formatos numéricos e datas, garantindo 100% de estabilidade na consulta SELECT.
-- ------------------------------------------------------------------------------

-- 3.1 Censo Léxico de Envelopes e Classificação Estrutural
with envelopes_raw as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'g') as m
  where b.observacoes is not null
)
select 
  count(*) as total_envelopes_encontrados,
  count(*) filter (where payload_raw ~ '^\s*\{.*\}\s*$') as envelopes_com_delimitadores_objeto,
  count(*) filter (where payload_raw !~ '^\s*\{.*\}\s*$') as envelopes_sem_delimitadores_objeto,
  count(*) filter (where payload_raw ~ '"movements"\s*:\s*\[') as envelopes_com_chave_movements_array,
  count(*) filter (where payload_raw ~ '"valorVenda"\s*:') as envelopes_com_chave_valor_venda,
  count(*) filter (where payload_raw ~ '"dataVenda"\s*:') as envelopes_com_chave_data_venda,
  count(*) filter (where payload_raw ~ '"dataBaixa"\s*:') as envelopes_com_chave_data_baixa
from envelopes_raw;

-- 3.2 Auditoria de Integridade de Valores Numéricos e Datas sem Dependência de Cast Frágil
-- Extrai campos via regex declarativo e avalia overflow e consistência de calendário
with envelopes_raw as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'g') as m
  where b.observacoes is not null
),
campos_extraidos as (
  -- Extração de campos planos legados
  select 
    ave_id,
    user_id,
    'legado_plano' as origem,
    (regexp_match(payload_raw, '"valorVenda"\s*:\s*"?([^",}]+)"?'))[1] as valor_raw,
    coalesce(
      (regexp_match(payload_raw, '"dataVenda"\s*:\s*"([^"]+)"'))[1],
      (regexp_match(payload_raw, '"dataBaixa"\s*:\s*"([^"]+)"'))[1]
    ) as data_raw,
    null as estornado_raw
  from envelopes_raw
  where payload_raw ~ '"valorVenda"\s*:'

  union all

  -- Extração de eventos de dentro do array movements
  select
    ave_id,
    user_id,
    'array_movements' as origem,
    (regexp_match(elem, '"valorCentavos"\s*:\s*"?([^",}]+)"?'))[1] as valor_raw,
    (regexp_match(elem, '"data"\s*:\s*"([^"]+)"'))[1] as data_raw,
    (regexp_match(elem, '"estornado"\s*:\s*"?([^",}]+)"?'))[1] as estornado_raw
  from envelopes_raw,
  lateral regexp_split_to_table(payload_raw, '\{[^{}]*\}') as elem
  where payload_raw ~ '"movements"\s*:\s*\[' and elem ~ '"(tipo|valorCentavos|data)"'
),
analise_datas as (
  select 
    c.*,
    -- Validação do formato exato YYYY-MM-DD
    case when c.data_raw ~ '^\d{4}-\d{2}-\d{2}$' then true else false end as formato_iso_ok,
    (regexp_match(c.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[1]::int as ano,
    (regexp_match(c.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[2]::int as mes,
    (regexp_match(c.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[3]::int as dia
  from campos_extraidos c
)
select 
  count(*) as total_registros_analisados,

  -- A. AUDITORIA DE VALORES NUMÉRICOS (PROTEÇÃO CONTRA OVERFLOW E FORMATOS INVÁLIDOS)
  count(*) filter (where valor_raw is null or trim(valor_raw) = '') as valores_ausentes,
  count(*) filter (where valor_raw is not null and valor_raw !~ '^-?[0-9]+(\.[0-9]+)?$') as valores_nao_numericos,
  count(*) filter (where valor_raw ~ '^-?[0-9]+(\.[0-9]+)?$' and length(split_part(valor_raw, '.', 1)) > 15) as valores_risco_overflow,
  count(*) filter (where valor_raw ~ '^-?[0-9]+(\.[0-9]+)?$' and length(split_part(valor_raw, '.', 1)) <= 15 and valor_raw::numeric < 0) as valores_negativos,
  count(*) filter (where valor_raw ~ '^-?[0-9]+(\.[0-9]+)?$' and length(split_part(valor_raw, '.', 1)) <= 15 and valor_raw::numeric >= 0) as valores_validos_seguros,

  -- B. AUDITORIA RIGOROSA DE DATAS (CALENDÁRIO REAL SEM CAST QUEBRÁVEL)
  count(*) filter (where data_raw is null or trim(data_raw) = '') as datas_ausentes,
  count(*) filter (where data_raw is not null and not formato_iso_ok) as datas_formato_invalido,
  count(*) filter (
    where formato_iso_ok and (
      ano < 1990 or ano > extract(year from clock_timestamp()) + 1 or
      mes < 1 or mes > 12 or
      dia < 1 or dia > 31 or
      (mes in (4, 6, 9, 11) and dia > 30) or
      (mes = 2 and (
        (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0) and dia > 29) or
        (not (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0)) and dia > 28)
      ))
    )
  ) as datas_impossiveis_calendario,
  count(*) filter (
    where formato_iso_ok and not (
      ano < 1990 or ano > extract(year from clock_timestamp()) + 1 or
      mes < 1 or mes > 12 or
      dia < 1 or dia > 31 or
      (mes in (4, 6, 9, 11) and dia > 30) or
      (mes = 2 and (
        (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0) and dia > 29) or
        (not (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0)) and dia > 28)
      ))
    )
  ) as datas_validas_calendario_real,

  -- C. AUDITORIA DE BOOLEANO DE ESTORNO
  count(*) filter (where estornado_raw is not null and lower(trim(estornado_raw)) in ('true', 't', '1', 'yes')) as estornos_confirmados,
  count(*) filter (where estornado_raw is not null and lower(trim(estornado_raw)) in ('false', 'f', '0', 'no', '')) as estornos_falsos_ou_vazios,
  count(*) filter (where estornado_raw is not null and lower(trim(estornado_raw)) not in ('true', 'false', 't', 'f', '1', '0', 'yes', 'no', '')) as estornos_com_valor_invalido

from analise_datas;
