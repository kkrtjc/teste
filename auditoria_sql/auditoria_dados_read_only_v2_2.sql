-- ==============================================================================
-- MURA MANAGER - AUDITORIA 2: DADOS E ENVELOPES HISTÓRICOS (READ-ONLY)
-- Arquivo: auditoria_sql/auditoria_dados_read_only_v2_2.sql
-- Versão: 2.2 (100% SELECT / Sem DDL / Sem funções / Sem blocos procedurais)
-- ==============================================================================
-- Finalidade:
-- Diagnóstico léxico e estrutural de aves, envelopes [[VITRINE:...]] e movimentações
-- pré-existentes antes de qualquer decisão de migração ou execução de DDL.
--
-- AVISOS CRÍTICOS DE ESCOPO E LIMITAÇÕES TÉCNICAS:
-- 1. Este script é composto EXCLUSIVAMENTE por comandos SELECT (zero DDL, zero DO/PL/pgSQL).
-- 2. Parsing de JSON aninhado via SQL puro: Sem a extensão de funções imperativas ou
--    funções nativas do PG16+, expressões regulares NÃO substituem um parser sintático de JSON
--    (RFC 8259). Chaves aninhadas, aspas escapadas e vírgulas em strings geram limitações.
--    Portanto, os números extraídos de arrays são INDICADORES APROXIMADOS, enquanto
--    a contagem de envelopes e a inspeção de metadados são RESULTADOS CONFIÁVEIS.
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- SEÇÃO 1: PRÉ-REQUISITOS E COMPATIBILIDADE DE COLUNAS EM public.birds
-- ------------------------------------------------------------------------------
-- Objetivo: Garantir que as colunas 'id', 'user_id', 'observacoes' e 'status'
-- existem e possuem tipos textuais compatíveis com LIKE/regex antes de consultas pesadas.
-- RESULTADO: 100% CONFIÁVEL (Metadados do catálogo).
-- ------------------------------------------------------------------------------
select 
  column_name, 
  data_type, 
  udt_name,
  is_nullable,
  case 
    when data_type in ('text', 'character varying', 'character') then 'COMPATÍVEL'
    when column_name = 'user_id' and data_type = 'uuid' then 'COMPATÍVEL'
    else 'INCOMPATÍVEL OU REQUER ATENÇÃO'
  end as status_compatibilidade
from information_schema.columns
where table_schema = 'public' 
  and table_name = 'birds'
  and column_name in ('id', 'user_id', 'observacoes', 'status')
order by column_name;

-- ------------------------------------------------------------------------------
-- SEÇÃO 2: PRÉ-REQUISITOS, EXISTÊNCIA E TIPOS EM public.bird_movements
-- ------------------------------------------------------------------------------
-- Alternativa 100% baseada em SELECT (sem bloco DO, sem EXECUTE, sem RAISE NOTICE).
-- Inspeciona se a tabela existe e se as colunas 'user_id', 'estornado' e 'status_pagamento'
-- possuem tipos exatos para agregação contábil.
-- RESULTADO: 100% CONFIÁVEL (Metadados do catálogo).
-- ------------------------------------------------------------------------------
select
  coalesce(c.table_name, 'bird_movements (NÃO EXISTE)') as tabela,
  c.column_name,
  c.data_type,
  c.udt_name,
  case 
    when c.column_name = 'user_id' and c.data_type = 'uuid' then 'TIPO CORRETO (uuid)'
    when c.column_name = 'user_id' and c.data_type in ('text', 'character varying') then 'ALERTA (user_id textual, requer cast)'
    when c.column_name = 'estornado' and c.data_type = 'boolean' then 'TIPO CORRETO (boolean)'
    when c.column_name = 'estornado' and c.data_type in ('text', 'integer') then 'ALERTA (estornado não-booleano)'
    when c.column_name = 'status_pagamento' and c.data_type in ('text', 'character varying') then 'TIPO CORRETO (text)'
    else 'STATUS INDEFINIDO OU AUSENTE'
  end as avaliacao_tipo
from (select 'bird_movements' as req_table) t
left join information_schema.tables tbl 
  on tbl.table_schema = 'public' and tbl.table_name = t.req_table
left join information_schema.columns c 
  on c.table_schema = 'public' 
 and c.table_name = tbl.table_name 
 and c.column_name in ('user_id', 'estornado', 'status_pagamento')
order by c.column_name;

-- ------------------------------------------------------------------------------
-- SEÇÃO 3: VOLUMETRIA E RESUMO DE AVES POR USUÁRIO (SEM DADOS PESSOAIS)
-- ------------------------------------------------------------------------------
-- Executar somente após confirmar que a SEÇÃO 1 retornou 'COMPATÍVEL' em todas as colunas.
-- RESULTADO: 100% CONFIÁVEL para a base real de aves.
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
-- SEÇÃO 4: DIAGNÓSTICO LÉXICO E ESTRUTURAL DOS ENVELOPES [[VITRINE:...]]
-- ------------------------------------------------------------------------------
-- Não tenta interpretar nem parsear o JSON; realiza censo léxico rigoroso.
-- Analisa padrões literais, presença de delimitadores e envelopes truncados.
-- RESULTADO: 100% CONFIÁVEL para categorização de envelopes.
-- ------------------------------------------------------------------------------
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
  
  -- Integridade de delimitadores de objeto raiz
  count(*) filter (where payload_raw ~ '^\s*\{.*\}\s*$') as envelopes_com_chaves_fechadas,
  count(*) filter (where payload_raw !~ '^\s*\{.*\}\s*$') as envelopes_truncados_ou_sem_chaves,
  
  -- Detecção léxica de estruturas contábeis
  count(*) filter (where payload_raw ~ '"movements"\s*:\s*\[') as envelopes_com_array_movements,
  count(*) filter (where payload_raw ~ '"valorVenda"\s*:') as envelopes_formato_plano_venda,
  count(*) filter (where payload_raw ~ '"dataVenda"\s*:') as envelopes_com_data_venda,
  count(*) filter (where payload_raw ~ '"dataBaixa"\s*:') as envelopes_com_data_baixa,
  
  -- Detecção de complexidade (aninhamento profundo ou aspas escapadas)
  count(*) filter (where payload_raw ~ '\\"') as envelopes_contendo_aspas_escapadas,
  count(*) filter (where payload_raw ~ '\{[^{}]*\{') as envelopes_com_multiplos_niveis_chaves
from envelopes_raw;

-- ------------------------------------------------------------------------------
-- SEÇÃO 5: EXTRAÇÃO DE FORMATO PLANO LEGADO (VALORVENDA / DATAVENDA / DATABAIXA)
-- ------------------------------------------------------------------------------
-- Envelopes planos possuem 1 único nível de chave-valor (sem arrays).
-- A extração por regex para este modelo é precisa porque não há aninhamento de eventos.
-- RESULTADO: ALTA CONFIABILIDADE (para o formato plano).
-- ------------------------------------------------------------------------------
with envelopes_planos as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'g') as m
  where b.observacoes is not null 
    and m[1] ~ '"valorVenda"\s*:'
),
campos_planos as (
  select 
    ave_id,
    user_id,
    (regexp_match(payload_raw, '"valorVenda"\s*:\s*"?([^",}]+)"?'))[1] as valor_raw,
    coalesce(
      (regexp_match(payload_raw, '"dataVenda"\s*:\s*"([^"]+)"'))[1],
      (regexp_match(payload_raw, '"dataBaixa"\s*:\s*"([^"]+)"'))[1]
    ) as data_raw
  from envelopes_planos
),
validacao_planos as (
  select 
    p.*,
    -- Limitações numéricas estritas: máximo 12 dígitos inteiros, máximo 2 decimais, tamanho total <= 16
    case 
      when p.valor_raw is null or trim(p.valor_raw) = '' then 'AUSENTE'
      when p.valor_raw !~ '^-?[0-9]+(\.[0-9]+)?$' then 'NAO_NUMERICO'
      when length(p.valor_raw) > 16 then 'OVERFLOW_TAMANHO_TOTAL'
      when length(split_part(p.valor_raw, '.', 1)) > 12 then 'OVERFLOW_PARTE_INTEIRA'
      when p.valor_raw like '%.%' and length(split_part(p.valor_raw, '.', 2)) > 2 then 'DECIMAIS_EXCESSIVAS'
      when p.valor_raw::numeric < 0 then 'NEGATIVO'
      else 'VALIDO'
    end as status_valor,

    -- Validação de calendário sem cast para DATE
    case 
      when p.data_raw is null or trim(p.data_raw) = '' then 'AUSENTE'
      when p.data_raw !~ '^\d{4}-\d{2}-\d{2}$' then 'FORMATO_INVALIDO'
      else 'FORMATO_ISO_OK'
    end as status_formato_data,
    (regexp_match(p.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[1]::int as ano,
    (regexp_match(p.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[2]::int as mes,
    (regexp_match(p.data_raw, '^(\d{4})-(\d{2})-(\d{2})$'))[3]::int as dia
  from campos_planos p
)
select 
  count(*) as total_envelopes_planos_avaliados,
  
  -- Valores monetários
  count(*) filter (where status_valor = 'VALIDO') as valores_validos,
  count(*) filter (where status_valor = 'AUSENTE') as valores_ausentes,
  count(*) filter (where status_valor = 'NAO_NUMERICO') as valores_nao_numericos,
  count(*) filter (where status_valor in ('OVERFLOW_TAMANHO_TOTAL', 'OVERFLOW_PARTE_INTEIRA')) as valores_com_risco_overflow,
  count(*) filter (where status_valor = 'DECIMAIS_EXCESSIVAS') as valores_com_mais_de_duas_casas,
  count(*) filter (where status_valor = 'NEGATIVO') as valores_negativos,
  
  -- Datas
  count(*) filter (where status_formato_data = 'AUSENTE') as datas_ausentes,
  count(*) filter (where status_formato_data = 'FORMATO_INVALIDO') as datas_formato_invalido,
  count(*) filter (
    where status_formato_data = 'FORMATO_ISO_OK' and (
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
    where status_formato_data = 'FORMATO_ISO_OK' and not (
      ano < 1990 or ano > extract(year from clock_timestamp()) + 1 or
      mes < 1 or mes > 12 or
      dia < 1 or dia > 31 or
      (mes in (4, 6, 9, 11) and dia > 30) or
      (mes = 2 and (
        (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0) and dia > 29) or
        (not (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0)) and dia > 28)
      ))
    )
  ) as datas_validas_calendario_real
from validacao_planos;

-- ------------------------------------------------------------------------------
-- SEÇÃO 6: INDICADORES APROXIMADOS DO ARRAY 'movements' (HEURÍSTICA LÉXICA)
-- ------------------------------------------------------------------------------
-- LIMITAÇÃO TÉCNICA E ADVERTÊNCIA:
-- Regex não é capaz de parsear com segurança arrays JSON arbitrários contendo
-- vírgulas ou chaves embutidas em strings textuais (ex: observações com "{...}").
-- Os resultados abaixo servem APENAS COMO INDICADOR DE ORDEM DE GRANDEZA.
-- RESULTADO: INDICADOR APROXIMADO.
-- ------------------------------------------------------------------------------
with envelopes_array as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'g') as m
  where b.observacoes is not null 
    and m[1] ~ '"movements"\s*:\s*\['
),
ocorrencias_tipo as (
  select 
    ave_id,
    user_id,
    -- Contagem de ocorrências de chaves "tipo" como estimativa aproximada de eventos no array
    cardinality(regexp_matches(payload_raw, '"tipo"\s*:', 'g')) as estimativa_eventos_no_array,
    -- Detecção de estornos declarados
    cardinality(regexp_matches(payload_raw, '"estornado"\s*:\s*(true|1|"true")', 'g')) as estimativa_estornos_no_array
  from envelopes_array
)
select 
  count(*) as envelopes_com_array_analisados,
  coalesce(sum(estimativa_eventos_no_array), 0) as estimativa_total_eventos_nos_arrays,
  coalesce(sum(estimativa_estornos_no_array), 0) as estimativa_total_estornos_nos_arrays
from ocorrencias_tipo;
