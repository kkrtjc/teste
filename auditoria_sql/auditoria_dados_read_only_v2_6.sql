-- ==============================================================================
-- MURA MANAGER - AUDITORIA 2: DADOS E ENVELOPES HISTÓRICOS (READ-ONLY)
-- Arquivo: auditoria_sql/auditoria_dados_read_only_v2_6.sql
-- Versão: 2.6 (100% SELECT / Sem DDL / Sem funções / Sem blocos procedurais)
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
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- SEÇÃO 1: VERIFICAÇÃO DE TABELA E COLUNAS ESPERADAS EM public.birds
-- ------------------------------------------------------------------------------
-- Apresenta todas as colunas esperadas, mesmo que o objeto ou a coluna NÃO existam.
-- Distingue explicitamente o table_type: BASE TABLE, VIEW, FOREIGN TABLE ou INEXISTENTE.
-- Aceita 'id' tanto como text/varchar quanto como uuid.
-- RESULTADO: 100% CONFIÁVEL (Catálogo information_schema).
-- ------------------------------------------------------------------------------
with colunas_esperadas as (
  select 'id' as col_name, 'text ou uuid' as tipo_esperado, 1 as ord union all
  select 'user_id', 'uuid', 2 union all
  select 'observacoes', 'text', 3 union all
  select 'status', 'text', 4
),
tipo_objeto as (
  select 
    t.table_type,
    case 
      when t.table_type = 'BASE TABLE' then 'TABELA FÍSICA (BASE TABLE)'
      when t.table_type = 'VIEW' then 'VIEW (NÃO É TABELA FÍSICA)'
      when t.table_type = 'FOREIGN TABLE' then 'FOREIGN TABLE'
      else coalesce(t.table_type, 'INEXISTENTE NO SCHEMA PUBLIC')
    end as status_objeto
  from (select 'birds' as tbl) r
  left join information_schema.tables t 
    on t.table_schema = 'public' and t.table_name = r.tbl
)
select 
  'birds' as objeto_alvo,
  coalesce(tob.status_objeto, 'INEXISTENTE NO SCHEMA PUBLIC') as tipo_objeto_encontrado,
  exp.col_name as coluna_esperada,
  exp.tipo_esperado,
  case when col.column_name is not null then 'SIM' else 'NÃO (AUSENTE)' end as coluna_existe,
  coalesce(col.data_type, 'N/A') as tipo_encontrado,
  coalesce(col.udt_name, 'N/A') as udt_encontrado,
  case 
    when tob.table_type is null then 'BLOQUEANTE: Objeto birds não existe'
    when tob.table_type <> 'BASE TABLE' then 'ALERTA: Objeto existe mas não é BASE TABLE (' || tob.table_type || ')'
    when col.column_name is null then 'BLOQUEANTE: Coluna ausente (execução da Seção 3 falhará)'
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
-- SEÇÃO 2: VERIFICAÇÃO DE TABELA E COLUNAS ESPERADAS EM public.bird_movements
-- ------------------------------------------------------------------------------
-- Consulta 100% SELECT que valida o table_type e separa claramente:
-- 1. Tipo do objeto (BASE TABLE, VIEW, FOREIGN TABLE ou INEXISTENTE);
-- 2. Quantidade de colunas presentes (de 3 esperadas);
-- 3. Quantidade de colunas com tipo compatível;
-- 4. Resultado geral da estrutura;
-- 5. Detalhamento linha a linha das colunas esperadas.
-- RESULTADO: 100% CONFIÁVEL (Catálogo information_schema).
-- ------------------------------------------------------------------------------
with colunas_esperadas as (
  select 'user_id' as col_name, 'uuid' as tipo_esperado, 1 as ord union all
  select 'estornado', 'boolean', 2 union all
  select 'status_pagamento', 'text', 3
),
tipo_objeto as (
  select 
    t.table_type,
    case 
      when t.table_type = 'BASE TABLE' then 'TABELA FÍSICA (BASE TABLE)'
      when t.table_type = 'VIEW' then 'VIEW (NÃO É TABELA FÍSICA)'
      when t.table_type = 'FOREIGN TABLE' then 'FOREIGN TABLE'
      else 'OBJETO INEXISTENTE'
    end as status_objeto
  from (select 'bird_movements' as tbl) r
  left join information_schema.tables t 
    on t.table_schema = 'public' and t.table_name = r.tbl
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
      when col.column_name is null then 'AUSENTE'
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
  tob.status_objeto as tipo_objeto_encontrado,
  rg.total_colunas_presentes || ' DE 3 COLUNAS PRESENTES' as existencia_colunas,
  rg.total_colunas_compativeis || ' DE 3 TIPOS COMPATÍVEIS' as compatibilidade_tipos,
  case 
    when tob.table_type is null then 'ESTRUTURA INEXISTENTE (Requer DDL completa)'
    when tob.table_type <> 'BASE TABLE' then 'OBJETO NÃO É BASE TABLE (' || tob.table_type || ')'
    when rg.total_colunas_presentes < 3 then 'ESTRUTURA INCOMPLETA (Faltam colunas requeridas)'
    when rg.total_colunas_compativeis < 3 then 'ESTRUTURA COM TIPOS DIVERGENTES (Requer migração de tipos)'
    else 'ESTRUTURA 100% COMPATÍVEL COM O LEDGER'
  end as resultado_geral_estrutura,
  ce.col_name as coluna_esperada,
  ce.tipo_esperado,
  case when ce.column_name is not null then 'SIM' else 'NÃO (AUSENTE)' end as coluna_existe,
  coalesce(ce.data_type, 'N/A') as tipo_encontrado,
  case 
    when tob.table_type is null then 'TABELA AUSENTE'
    when ce.column_name is null then 'COLUNA AUSENTE'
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
-- SEÇÃO 3: VOLUMETRIA E RESUMO DE AVES POR USUÁRIO (SEM DADOS PESSOAIS)
-- ------------------------------------------------------------------------------
-- PRÉ-REQUISITO OBRIGATÓRIO:
-- Esta consulta NÃO PODE ser executada se a Seção 1 apontou que a tabela birds
-- não existe, não é BASE TABLE ou que alguma coluna (user_id, observacoes, status) está ausente.
-- RESULTADO: 100% CONFIÁVEL para a base real de aves.
-- ------------------------------------------------------------------------------
select 
  b.user_id,
  count(*) as total_aves,
  count(*) filter (where b.observacoes like '%[[VITRINE:%') as aves_com_marcador_vitrine,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('vendido')) as aves_status_vendido,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('faleceu', 'morto')) as aves_status_morto,
  count(*) filter (where lower(trim(coalesce(b.status, ''))) in ('adulto', 'frango', 'pintor')) as aves_status_ativo
from public.birds b
group by b.user_id
order by total_aves desc;

-- ------------------------------------------------------------------------------
-- SEÇÃO 4: DIAGNÓSTICO LÉXICO DE MARCADORES E ENVELOPES [[VITRINE:...]]
-- ------------------------------------------------------------------------------
-- Universo de Análise: A contagem de fechamentos ']]' é restrita EXCLUSIVAMENTE
-- às observações que contêm pelo menos uma abertura '[[VITRINE:'.
-- Essa métrica NÃO reflete o total de ']]' existentes em todo o banco de dados.
-- A assimetria resultante é um INDICADOR AUXILIAR de discrepância textual,
-- e NUNCA uma prova definitiva de corrupção ou truncamento de envelopes.
-- RESULTADO: 100% CONFIÁVEL nas contagens; INDICADOR AUXILIAR na assimetria.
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
-- Normalização e Validação: Aplica trim() imediatamente ao extrair valor_raw.
-- Medição de comprimento, regex, avaliação de inteiros/decimais e cast
-- são realizados sobre o valor normalizado.
-- Trava de segurança: comprimento total <= 16, parte inteira <= 12 dígitos,
-- decimais <= 2 casas. Valores com decimais excessivas NÃO são arredondados.
-- RESULTADO: ALTA CONFIABILIDADE (para envelopes estritamente planos).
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
    -- Validação astronômica do calendário gregoriano independente de janela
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
-- RESULTADO: ESTIMATIVA APROXIMADA.
-- ------------------------------------------------------------------------------
with envelopes_array as (
  select 
    b.id as ave_id,
    b.user_id,
    m[1] as payload_raw
  from public.birds b,
  lateral regexp_matches(b.observacoes, '\[\[VITRINE:(.*?)\]\]', 'gs') as m
  where b.observacoes is not null 
    and m[1] ~ '"movements"\s*:\s*\['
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
