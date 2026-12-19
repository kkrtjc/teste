-- ==============================================================================
-- MURA MANAGER - AUDITORIA 2: DADOS E ENVELOPES HISTÓRICOS (READ-ONLY)
-- Arquivo: auditoria_sql/auditoria_dados_read_only_v2_8.sql
-- Versão: 2.8 (Consultas exclusivamente SELECT / Sem DDL / Sem DML / Sem blocos procedurais)
-- ==============================================================================
-- Finalidade:
-- Diagnóstico léxico, volumétrico e estrutural estritamente declarativo (SELECT puro).
--
-- AVISOS CRÍTICOS E LIMITAÇÕES TÉCNICAS:
-- 1. Execução manual sequencial: O SQL Editor executa consultas de forma independente.
--    Um SELECT de metadados NÃO impede fisicamente a execução de um SELECT subsequente.
--    O operador DEVE conferir os resultados das Seções 1 e 2 antes de rodar as Seções 3 a 6.
-- 2. Parsing de JSON via regex: Expressões regulares NÃO constituem um parser sintático
--    (RFC 8259). Valores aninhados, chaves em textos e aspas escapadas limitam a extração.
--    Os números da Seção 6 são ESTIMATIVAS LÉXICAS APROXIMADAS, nunca contagens exatas.
-- 3. Quebras de linha em regex: No PostgreSQL, o metacaractere '.' não casa quebras de linha
--    por padrão. Para capturar envelopes multilinha, utiliza-se a flag 's' (ex: '\[\[VITRINE:(.*?)\]\]', 'gs')
--    ou a classe '[\s\S]*?'.
-- 4. Padrões de escape: Com standard_conforming_strings = on (padrão), literais '...'
--    tratam barras invertidas como caracteres normais (sem escape C-style).
-- 5. Visibilidade de Catálogo: information_schema e pg_catalog dependem das permissões
--    do papel (role) atualmente conectado. A ausência de linhas indica que o objeto/coluna
--    não foi encontrado ou não está visível para a sessão atual.
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- SEÇÃO 1: VERIFICAÇÃO DE OBJETO E COLUNAS ESPERADAS EM public.birds
-- ------------------------------------------------------------------------------
-- Utiliza pg_class e pg_namespace combinados com information_schema para distinguir:
-- BASE TABLE, PARTITIONED TABLE, VIEW, MATERIALIZED VIEW, FOREIGN TABLE ou NÃO ENCONTRADO/NÃO VISÍVEL.
-- Aceita 'id' tanto como text/varchar quanto como uuid.
-- GRAU DE PRECISÃO: Resultado baseado no catálogo PostgreSQL visível para a role atual.
-- ------------------------------------------------------------------------------
with colunas_esperadas as (
  select 'id' as col_name, 'text ou uuid' as tipo_esperado, 1 as ord union all
  select 'user_id', 'uuid', 2 union all
  select 'observacoes', 'text', 3 union all
  select 'status', 'text', 4
),
tipo_objeto as (
  select 
    c.relkind,
    case 
      when c.relkind = 'r' then 'BASE TABLE'
      when c.relkind = 'p' then 'PARTITIONED TABLE'
      when c.relkind = 'v' then 'VIEW'
      when c.relkind = 'm' then 'MATERIALIZED VIEW'
      when c.relkind = 'f' then 'FOREIGN TABLE'
      when c.relkind is not null then 'OUTRO TIPO DE RELAÇÃO (' || c.relkind::text || ')'
      else 'OBJETO NÃO ENCONTRADO OU NÃO VISÍVEL NO SCHEMA PUBLIC'
    end as status_objeto
  from (select 'birds' as tbl) r
  left join pg_namespace n on n.nspname = 'public'
  left join pg_class c on c.relnamespace = n.oid and c.relname = r.tbl
)
select 
  'birds' as objeto_alvo,
  coalesce(tob.status_objeto, 'OBJETO NÃO ENCONTRADO OU NÃO VISÍVEL NO SCHEMA PUBLIC') as tipo_objeto_encontrado,
  exp.col_name as coluna_esperada,
  exp.tipo_esperado,
  case when col.column_name is not null then 'SIM' else 'NÃO ENCONTRADA OU NÃO VISÍVEL' end as coluna_existe,
  coalesce(col.data_type, 'N/A') as tipo_encontrado,
  coalesce(col.udt_name, 'N/A') as udt_encontrado,
  case 
    when tob.relkind is null then 'BLOQUEANTE: Objeto birds não encontrado ou não visível no catálogo'
    when tob.relkind not in ('r', 'p') then 'ALERTA: Objeto existe mas não é tabela física (' || tob.status_objeto || ')'
    when col.column_name is null then 'BLOQUEANTE: Coluna não encontrada ou não visível para o papel atual (execução da Seção 3 falhará)'
    when exp.col_name = 'id' and col.data_type in ('text', 'character varying', 'uuid') then 'COMPATÍVEL (' || col.data_type || ')'
    when exp.col_name = 'user_id' and col.data_type = 'uuid' then 'COMPATÍVEL (uuid)'
    when exp.col_name = 'user_id' and col.data_type in ('text', 'character varying') then 'ATENÇÃO (user_id textual, requer cast para auth.uid)'
    when exp.col_name in ('observacoes', 'status') and col.data_type in ('text', 'character varying', 'character') then 'COMPATÍVEL (' || col.data_type || ')'
    else 'INCOMPATÍVEL (tipo incompatível com operações textuais/comparação)'
  end as avaliacao_compatibilidade
from colunas_esperadas exp
cross join tipo_objeto tob
left join information_schema.columns col 
  on col.table_schema = 'public' 
 and col.table_name = 'birds' 
 and col.column_name = exp.col_name
order by exp.ord;

-- ------------------------------------------------------------------------------
-- SEÇÃO 2: VERIFICAÇÃO DE OBJETO E COLUNAS ESPERADAS EM public.bird_movements
-- ------------------------------------------------------------------------------
-- Valida no catálogo nativo a natureza do objeto e apura se as 3 colunas-alvo
-- estão presentes e com tipos compatíveis.
-- NOTA IMPORTANTE: A compatibilidade apontada nesta seção é LIMITADA EXCLUSIVAMENTE
-- às 3 colunas verificadas. Não valida integridade do livro-razão (ledger), nem
-- constatações de constraints, PKs, FKs, triggers, índices, grants ou políticas RLS.
-- GRAU DE PRECISÃO: Resultado baseado no catálogo PostgreSQL visível para a role atual.
-- ------------------------------------------------------------------------------
with colunas_esperadas as (
  select 'user_id' as col_name, 'uuid' as tipo_esperado, 1 as ord union all
  select 'estornado', 'boolean', 2 union all
  select 'status_pagamento', 'text', 3
),
tipo_objeto as (
  select 
    c.relkind,
    case 
      when c.relkind = 'r' then 'BASE TABLE'
      when c.relkind = 'p' then 'PARTITIONED TABLE'
      when c.relkind = 'v' then 'VIEW'
      when c.relkind = 'm' then 'MATERIALIZED VIEW'
      when c.relkind = 'f' then 'FOREIGN TABLE'
      when c.relkind is not null then 'OUTRO TIPO DE RELAÇÃO (' || c.relkind::text || ')'
      else 'OBJETO NÃO ENCONTRADO OU NÃO VISÍVEL NO SCHEMA PUBLIC'
    end as status_objeto
  from (select 'bird_movements' as tbl) r
  left join pg_namespace n on n.nspname = 'public'
  left join pg_class c on c.relnamespace = n.oid and c.relname = r.tbl
),
colunas_encontradas as (
  select 
    exp.col_name,
    exp.tipo_esperado,
    exp.ord,
    col.column_name,
    col.data_type,
    col.udt_name,
    case 
      when col.column_name is null then 'NÃO ENCONTRADA OU NÃO VISÍVEL'
      when exp.col_name = 'user_id' and col.data_type = 'uuid' then 'COMPATÍVEL'
      when exp.col_name = 'estornado' and col.data_type = 'boolean' then 'COMPATÍVEL'
      when exp.col_name = 'status_pagamento' and col.data_type in ('text', 'character varying') then 'COMPATÍVEL'
      else 'INCOMPATÍVEL'
    end as status_tipo_individual
  from colunas_esperadas exp
  left join information_schema.columns col 
    on col.table_schema = 'public' 
   and col.table_name = 'bird_movements' 
   and col.column_name = exp.col_name
),
resumo_global as (
  select 
    count(column_name) as total_colunas_presentes,
    count(*) filter (where status_tipo_individual = 'COMPATÍVEL') as total_colunas_compativeis
  from colunas_encontradas
)
select 
  'bird_movements' as objeto_alvo,
  coalesce(tob.status_objeto, 'OBJETO NÃO ENCONTRADO OU NÃO VISÍVEL NO SCHEMA PUBLIC') as tipo_objeto_encontrado,
  rg.total_colunas_presentes || ' DE 3 COLUNAS-ALVO VISÍVEIS' as presenca_colunas_alvo,
  rg.total_colunas_compativeis || ' DE 3 TIPOS COMPATÍVEIS' as compatibilidade_tipos_alvo,
  case 
    when tob.relkind is null then 'OBJETO NÃO ENCONTRADO OU NÃO VISÍVEL NO SCHEMA PUBLIC (INVESTIGAR ANTES DE QUALQUER ALTERAÇÃO)'
    when tob.relkind not in ('r', 'p') then 'OBJETO NÃO É TABELA FÍSICA (' || tob.status_objeto || ')'
    when rg.total_colunas_presentes < 3 then 'COLUNA(S) AUSENTE(S) OU NÃO VISÍVEIS ENTRE AS 3 ANALISADAS'
    when rg.total_colunas_compativeis < 3 then 'TIPO(S) DIVERGENTE(S) ENTRE AS 3 ANALISADAS'
    else '3 COLUNAS-ALVO PRESENTES E COM TIPOS COMPATÍVEIS'
  end as avaliacao_geral_colunas_alvo,
  ce.col_name as coluna_esperada,
  ce.tipo_esperado,
  case when ce.column_name is not null then 'SIM' else 'NÃO ENCONTRADA OU NÃO VISÍVEL' end as coluna_existe,
  coalesce(ce.data_type, 'N/A') as tipo_encontrado,
  case 
    when tob.relkind is null then 'TABELA AUSENTE OU NÃO VISÍVEL'
    when ce.column_name is null then 'COLUNA NÃO ENCONTRADA OU NÃO VISÍVEL PARA O PAPEL ATUAL'
    when ce.status_tipo_individual = 'COMPATÍVEL' then 'COMPATÍVEL (' || ce.data_type || ')'
    when ce.col_name = 'user_id' then 'INCOMPATÍVEL (tipo ' || ce.data_type || ', esperado uuid)'
    when ce.col_name = 'estornado' then 'INCOMPATÍVEL (tipo ' || ce.data_type || ', esperado boolean)'
    else 'INCOMPATÍVEL (tipo ' || ce.data_type || ', esperado text)'
  end as avaliacao_coluna_individual
from colunas_encontradas ce
cross join tipo_objeto tob
cross join resumo_global rg
order by ce.ord;

-- ------------------------------------------------------------------------------
-- SEÇÃO 3: VOLUMETRIA E RESUMO DE AVES (SEM IDENTIFICADORES DE USUÁRIO)
-- ------------------------------------------------------------------------------
-- PRÉ-REQUISITO OBRIGATÓRIO:
-- Esta consulta NÃO PODE ser executada se a Seção 1 apontou que a tabela birds
-- não existe, não é tabela física ou que alguma coluna (id, user_id, observacoes, status) está ausente/não visível.
--
-- Preservação de Privacidade: Pseudonimização determinística via hash truncado
-- de 12 caracteres ('user_' || substr(md5(b.user_id::text), 1, 12)).
-- Nota: Trata-se de ofuscação determinística para apresentação e agrupamento no relatório,
-- e não de anonimização criptográfica irreversível.
--
-- Partição Exaustiva de Status (Categorias Mutuamente Exclusivas):
-- A soma de:
--   status_vendido + status_baixa_morte + status_rotulados_como_plantel_ativo +
--   outros_status_preenchidos + status_nulos_ou_vazios
-- é exatamente igual a total_aves para cada usuário.
-- Não presume que a lista de status ativos seja completa no domínio real.
-- GRAU DE PRECISÃO: Contagem baseada nos registros físicos acessíveis em public.birds.
-- ------------------------------------------------------------------------------
with sumario_usuarios as (
  select 
    -- Pseudonimização determinística de 12 caracteres
    'user_' || substr(md5(b.user_id::text), 1, 12) as usuario_pseudonimizado,
    count(*) as total_aves,
    count(*) filter (where b.observacoes like '%[[VITRINE:%') as aves_com_marcador_vitrine,
    
    -- Categorias mutuamente exclusivas:
    -- 1. Vendidos
    count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('vendido')) as status_vendido,
    
    -- 2. Baixas / Mortes
    count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('faleceu', 'morto')) as status_baixa_morte,
    
    -- 3. Rótulos habituais de plantel ativo observados no código
    count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('adulto', 'frango', 'pintor')) as status_rotulados_como_plantel_ativo,
    
    -- 4. Outros status preenchidos (diferentes dos anteriores, mas com texto válido)
    count(*) filter (
      where b.status is not null 
        and b.status !~ '^[[:space:]]*$' 
        and lower(trim(b.status)) not in ('vendido', 'faleceu', 'morto', 'adulto', 'frango', 'pintor')
    ) as outros_status_preenchidos,
    
    -- 5. Status nulos, vazios ou contendo apenas espaços
    count(*) filter (where b.status is null or b.status ~ '^[[:space:]]*$') as status_nulos_ou_vazios

  from public.birds b
  group by b.user_id
)
select 
  usuario_pseudonimizado,
  total_aves,
  aves_com_marcador_vitrine,
  status_vendido,
  status_baixa_morte,
  status_rotulados_como_plantel_ativo,
  outros_status_preenchidos,
  status_nulos_ou_vazios,
  -- Conferência de fechamento aritmético exato (deve resultar em 0 para todos)
  (total_aves - (status_vendido + status_baixa_morte + status_rotulados_como_plantel_ativo + outros_status_preenchidos + status_nulos_ou_vazios)) as delta_conferencia_categorias
from sumario_usuarios
order by total_aves desc;

-- ------------------------------------------------------------------------------
-- SEÇÃO 4: DIAGNÓSTICO LÉXICO DE MARCADORES E ENVELOPES [[VITRINE:...]]
-- ------------------------------------------------------------------------------
-- Universo de Análise: A contagem de fechamentos ']]' é restrita EXCLUSIVAMENTE
-- às observações que contêm pelo menos uma abertura '[[VITRINE:'.
-- Essa métrica NÃO reflete o total de ']]' existentes em todo o banco de dados.
-- A assimetria resultante é um INDICADOR AUXILIAR de discrepância textual,
-- e NUNCA uma prova definitiva de corrupção ou truncamento de envelopes.
-- GRAU DE PRECISÃO: Contagem lexical exata no universo filtrado; indicador auxiliar de assimetria.
-- ------------------------------------------------------------------------------
with contagem_marcadores_por_ave as (
  select 
    (select count(*) from regexp_matches(b.observacoes, '\[\[VITRINE:', 'g')) as qtd_aberturas,
    (select count(*) from regexp_matches(b.observacoes, '\]\]', 'g')) as qtd_fechamentos
  from public.birds b
  where b.observacoes is not null and b.observacoes like '%[[VITRINE:%'
),
totais_marcadores as (
  select 
    coalesce(sum(qtd_aberturas), 0) as total_aberturas_vitrine,
    coalesce(sum(qtd_fechamentos), 0) as total_fechamentos_em_observacoes_com_abertura
  from contagem_marcadores_por_ave
),
envelopes_extraidos as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  -- Flag 'gs': 'g' = global, 's' = ponto casa quebras de linha (\n, \r)
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'gs') as m
  where b.observacoes is not null
)
select 
  -- 1. Métricas de marcadores no universo delimitado
  tm.total_aberturas_vitrine as total_marcadores_abertura_encontrados,
  tm.total_fechamentos_em_observacoes_com_abertura as total_fechamentos_observados_onde_ha_abertura,
  count(ee.payload_raw) as total_envelopes_fechados_completos_extraidos,
  (tm.total_aberturas_vitrine - count(ee.payload_raw)) as indicador_auxiliar_assimetria_aberturas_vs_extraidos,
  
  -- 2. Integridade dos delimitadores de objeto raiz
  count(*) filter (where ee.payload_raw ~ '^\s*\{[\s\S]*\}\s*$') as envelopes_com_chaves_externas,
  count(*) filter (where ee.payload_raw !~ '^\s*\{[\s\S]*\}\s*$') as envelopes_sem_chaves_externas_ou_corrompidos,
  
  -- 3. Detecção de estruturas esperadas
  count(*) filter (where ee.payload_raw ~ '"movements"\s*:\s*\[') as envelopes_com_chave_movements_array,
  count(*) filter (where ee.payload_raw ~ '"valorVenda"\s*:') as envelopes_formato_plano_venda,
  count(*) filter (where ee.payload_raw ~ '"dataVenda"\s*:') as envelopes_com_data_venda,
  count(*) filter (where ee.payload_raw ~ '"dataBaixa"\s*:') as envelopes_com_data_baixa,
  
  -- 4. Detecção de complexidade léxica
  count(*) filter (where ee.payload_raw ~ '\\"') as envelopes_contendo_aspas_escapadas,
  count(*) filter (where ee.payload_raw ~ '\{[^{}]*\{') as envelopes_com_multiplos_niveis_chaves
from totais_marcadores tm
left join envelopes_extraidos ee on true
group by tm.total_aberturas_vitrine, tm.total_fechamentos_em_observacoes_com_abertura;

-- ------------------------------------------------------------------------------
-- SEÇÃO 5: EXTRAÇÃO E VALIDAÇÃO DE FORMATO PLANO LEGADO (SEM ARRAY)
-- ------------------------------------------------------------------------------
-- Normalização e Validação: Aplica trim() imediatamente ao extrair valor_norm.
-- Medição de comprimento, regex, avaliação de inteiros/decimais e cast
-- são realizados sobre o valor normalizado.
-- Trava de segurança: comprimento total <= 16, parte inteira <= 12 dígitos,
-- decimais <= 2 casas. Valores com decimais excessivas NÃO são arredondados.
-- GRAU DE PRECISÃO: Compatibilidade e classificação condicionadas ao formato plano legado.
-- ------------------------------------------------------------------------------
with envelopes_planos as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'gs') as m
  where b.observacoes is not null 
    and m[1] ~ '"valorVenda"\s*:'
),
campos_extraidos as (
  select 
    ave_id,
    user_id,
    -- Normalização obrigatória via trim() antes de qualquer medição ou teste
    trim((regexp_match(payload_raw, '"valorVenda"\s*:\s*"?([^",}]+)"?'))[1]) as valor_norm,
    trim(coalesce(
      (regexp_match(payload_raw, '"dataVenda"\s*:\s*"([^"]+)"'))[1],
      (regexp_match(payload_raw, '"dataBaixa"\s*:\s*"([^"]+)"'))[1]
    )) as data_norm
  from envelopes_planos
),
analise_completa as (
  select 
    c.*,
    
    -- Diagnóstico do valor numérico normalizado
    case 
      when c.valor_norm is null or c.valor_norm = '' then 'AUSENTE'
      when c.valor_norm !~ '^-?[0-9]+(\.[0-9]+)?$' then 'NAO_NUMERICO'
      when length(c.valor_norm) > 16 then 'OVERFLOW_TAMANHO_TOTAL'
      when length(split_part(c.valor_norm, '.', 1)) > 12 then 'OVERFLOW_PARTE_INTEIRA'
      when c.valor_norm like '%.%' and length(split_part(c.valor_norm, '.', 2)) > 2 then 'DECIMAIS_EXCESSIVAS'
      else 'NUMERICAMENTE_SEGURO'
    end as avaliacao_formato_valor,
    
    -- Cast numérico condicionalmente seguro (apenas quando avaliacao_formato_valor = 'NUMERICAMENTE_SEGURO')
    case 
      when c.valor_norm ~ '^-?[0-9]+(\.[0-9]+)?$' 
       and length(c.valor_norm) <= 16 
       and length(split_part(c.valor_norm, '.', 1)) <= 12 
       and (c.valor_norm not like '%.%' or length(split_part(c.valor_norm, '.', 2)) <= 2)
      then 
        case when c.valor_norm::numeric < 0 then 'NEGATIVO' else 'VALIDO_POSITIVO' end
      else 'INAPLICAVEL'
    end as status_sinal_valor,

    -- Diagnóstico da data normalizada
    case 
      when c.data_norm is null or c.data_norm = '' then 'DATA_AUSENTE'
      when c.data_norm !~ '^\d{4}-\d{2}-\d{2}$' then 'FORMATO_INVALIDO'
      else 'FORMATO_ISO_OK'
    end as status_formato_data,
    
    -- Partes calendárias extraídas via regex (apenas quando o formato é YYYY-MM-DD)
    case when c.data_norm ~ '^\d{4}-\d{2}-\d{2}$' then (regexp_match(c.data_norm, '^(\d{4})-(\d{2})-(\d{2})$'))[1]::int else null end as ano,
    case when c.data_norm ~ '^\d{4}-\d{2}-\d{2}$' then (regexp_match(c.data_norm, '^(\d{4})-(\d{2})-(\d{2})$'))[2]::int else null end as mes,
    case when c.data_norm ~ '^\d{4}-\d{2}-\d{2}$' then (regexp_match(c.data_norm, '^(\d{4})-(\d{2})-(\d{2})$'))[3]::int else null end as dia
  from campos_extraidos c
),
classificacao_datas as (
  select 
    ac.*,
    -- Validação do calendário gregoriano independente da janela temporal
    case 
      when status_formato_data <> 'FORMATO_ISO_OK' then false
      when mes < 1 or mes > 12 or dia < 1 or dia > 31 then false
      when mes in (4, 6, 9, 11) and dia > 30 then false
      when mes = 2 and (
        (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0) and dia > 29) or
        (not (ano % 4 = 0 and (ano % 100 <> 0 or ano % 400 = 0)) and dia > 28)
      ) then false
      else true
    end as calendario_real_valido,
    
    -- Enquadramento na janela temporal de negócio (1990 até o próximo ano)
    case 
      when status_formato_data = 'FORMATO_ISO_OK' and ano >= 1990 and ano <= (extract(year from clock_timestamp()) + 1)
      then true 
      else false 
    end as dentro_janela_temporal
  from analise_completa ac
)
select 
  count(*) as total_envelopes_planos_avaliados,
  
  -- Classificação dos Valores
  count(*) filter (where avaliacao_formato_valor = 'NUMERICAMENTE_SEGURO' and status_sinal_valor = 'VALIDO_POSITIVO') as valores_validos_positivos,
  count(*) filter (where avaliacao_formato_valor = 'NUMERICAMENTE_SEGURO' and status_sinal_valor = 'NEGATIVO') as valores_validos_mas_negativos,
  count(*) filter (where avaliacao_formato_valor = 'AUSENTE') as valores_ausentes,
  count(*) filter (where avaliacao_formato_valor = 'NAO_NUMERICO') as valores_nao_numericos,
  count(*) filter (where avaliacao_formato_valor in ('OVERFLOW_TAMANHO_TOTAL', 'OVERFLOW_PARTE_INTEIRA')) as valores_com_risco_overflow,
  count(*) filter (where avaliacao_formato_valor = 'DECIMAIS_EXCESSIVAS') as valores_com_decimais_excessivas,
  
  -- Classificação das Datas
  count(*) filter (where status_formato_data = 'DATA_AUSENTE') as datas_ausentes,
  count(*) filter (where status_formato_data = 'FORMATO_INVALIDO') as datas_formato_invalido,
  count(*) filter (where status_formato_data = 'FORMATO_ISO_OK' and not calendario_real_valido) as datas_impossiveis_calendario,
  count(*) filter (where status_formato_data = 'FORMATO_ISO_OK' and calendario_real_valido and not dentro_janela_temporal) as datas_validas_fora_da_janela_temporal,
  count(*) filter (where status_formato_data = 'FORMATO_ISO_OK' and calendario_real_valido and dentro_janela_temporal) as datas_validas_dentro_da_janela
from classificacao_datas;

-- ------------------------------------------------------------------------------
-- SEÇÃO 6: ESTIMATIVAS LÉXICAS DO ARRAY 'movements' (HEURÍSTICA DE OCORRÊNCIAS)
-- ------------------------------------------------------------------------------
-- Padrões com limites lexicais estritos ([,\s\}\]]|$) para evitar capturar '10' ou '1.5'
-- no lugar do número '1'.
-- LIMITAÇÃO TÉCNICA REITERADA:
-- Não interpreta JSON. Não resolve objetos aninhados. As contagens abaixo
-- são ESTIMATIVAS LÉXICAS APROXIMADAS de ocorrências de padrões no texto.
-- GRAU DE PRECISÃO: Estimativa aproximada por correspondência de padrões lexicais.
-- ------------------------------------------------------------------------------
with envelopes_extraidos as (
  select 
    b.id as ave_id,
    b.user_id,
    substring(
      b.observacoes 
      FROM E'\\[\\[VITRINE:(.*)\\]\\]$'
    ) as payload_raw
  from public.birds b
  where b.observacoes is not null
),
envelopes_array as (
  select *
  from envelopes_extraidos
  where payload_raw ~ '"movements"\s*:\s*\['
),
contagem_linhas as (
  select 
    ave_id,
    user_id,
    -- Contagem de ocorrências do padrão '"tipo":'
    (select count(*) from regexp_matches(ea.payload_raw, '"tipo"\s*:', 'g')) as ocorrencias_tipo,
    -- Contagem de variantes de estorno verdadeiro com limites lexicais seguros
    (select count(*) from regexp_matches(ea.payload_raw, '"estornado"\s*:\s*true([,\s\}\]]|$)', 'gi')) as estorno_true,
    (select count(*) from regexp_matches(ea.payload_raw, '"estornado"\s*:\s*1([,\s\}\]]|$)', 'g')) as estorno_1,
    (select count(*) from regexp_matches(ea.payload_raw, '"estornado"\s*:\s*"true"([,\s\}\]]|$)', 'gi')) as estorno_str_true
  from envelopes_array ea
)
select 
  count(*) as total_envelopes_com_array_analisados,
  coalesce(sum(ocorrencias_tipo), 0) as estimativa_ocorrencias_tipo,
  coalesce(sum(estorno_true), 0) as estimativa_estorno_booleano_true,
  coalesce(sum(estorno_1), 0) as estimativa_estorno_numerico_1,
  coalesce(sum(estorno_str_true), 0) as estimativa_estorno_string_true,
  coalesce(sum(estorno_true + estorno_1 + estorno_str_true), 0) as estimativa_total_estornos_positivos
from contagem_linhas;
