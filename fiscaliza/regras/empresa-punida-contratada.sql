-- titulo: Contrato iniciado enquanto o fornecedor estava punido
-- fundamento: Lei 14.133/2021, art. 14, III, e art. 156, §§ 4º e 5º; Lei 8.666/1993, art. 87, III e IV
-- ressalva: A data usada é o início da vigência do contrato, não a da licitação. A sanção pode ter sido suspensa ou revista, e o alcance dela depende da lei aplicada: a suspensão da Lei 8.666 dada por outro órgão vale em todo o país para o STJ (REsp 2.211.999), mas o TCU já a limitou ao órgão que puniu.
-- continua: 4b916a7bc1fb8a5613d5432c4120668c2ba94d4048d458cef742113cfe09b076
-- gravidade: 35
-- peso cnpj_igual: 60
-- peso mesma_empresa: 55
-- peso cpf_parcial: 30
-- peso alcance_certo: 35
-- peso alcance_discutido: 5
-- peso alcance_limitado: -25
-- peso sem_inicio: -60

-- Alcance de cada sanção que impede contratar. Multa e outras punições do CNEP não impedem.
--   nacional: inidoneidade, ou sanção registrada como válida em todas as esferas
--   discutido: suspensão da Lei 8.666 dada por outro órgão (para o STJ vale em todo o país, REsp 2.211.999;
--              o TCU já a limitou ao órgão que puniu), ou sanção sem alcance informado
--              Quando o próprio registro limita a suspensão a quem puniu, o indício continua, por causa do STJ,
--              mas a nota cai (alcance_limitado).
--   restrito: vale só para o ente ou órgão que puniu; só conta se for a própria prefeitura
WITH impeditiva AS (
  SELECT s.*,
    CASE
      WHEN s.abrangencia = 'Todas as Esferas em todos os Poderes' THEN 'nacional'
      WHEN s.tipo LIKE 'Declaração de Inidoneidade%' THEN
        CASE WHEN s.abrangencia = 'Sem Informação' THEN 'nacional' ELSE 'discutido' END
      WHEN s.fundamento LIKE '%LEI 8666 - ART. 87%' THEN 'discutido'
      WHEN coalesce(s.abrangencia, 'Sem Informação') = 'Sem Informação' THEN 'discutido'
      ELSE 'restrito'
    END AS alcance
  FROM sancao s
  WHERE s.tipo LIKE 'Impedimento/proibição de contratar%'
     OR s.tipo LIKE 'Declaração de Inidoneidade%'
     OR s.tipo = 'Suspensão'
),
-- A punição atinge a empresa inteira, então matriz e filiais (mesma raiz de CNPJ) contam juntas.
-- Pessoa física só combina com o mesmo CPF mascarado e o mesmo nome.
alvo AS MATERIALIZED (
  SELECT f.id AS fornecedor_id, p.id AS pessoa_id
  FROM pessoa f JOIN pessoa p ON p.tipo = 'PJ' AND p.documento IS NOT NULL  -- condições do índice pessoa_pj
    AND p.documento BETWEEN substr(f.documento, 1, 8) AND substr(f.documento, 1, 8) || '~'
  WHERE f.tipo = 'PJ' AND f.id IN (SELECT fornecedor_id FROM contrato)
  UNION ALL
  SELECT id, id FROM pessoa WHERE tipo = 'PF'
),
cruzado AS (
  SELECT c.*, s.id AS sancao_id, s.lista, s.codigo AS sancao_codigo, s.tipo AS sancao_tipo, s.alcance,
    s.inicio AS sancao_inicio, s.fim AS sancao_fim, s.orgao, s.registro_id AS sancao_registro_id,
    s.sumiu_em AS sancao_sumiu_em, coalesce(s.abrangencia, 'Sem Informação') AS abrangencia, f.tipo AS pessoa_tipo, f.nome AS fornecedor,
    a.pessoa_id = f.id AS mesmo_cadastro,
    coalesce(s.orgao_esfera = 'MUNICIPAL' AND s.orgao_uf = m.uf
      AND nome_busca(s.orgao) || ' ' LIKE '% DE ' || nome_busca(m.nome) || ' %', 0) AS da_prefeitura,
    coalesce(c.inicio, substr(c.numero, -4) || '-01-01') AS de,
    coalesce(c.inicio, substr(c.numero, -4) || '-12-31') AS ate
  FROM contrato c
  JOIN prefeitura m ON m.ibge = c.prefeitura_ibge
  JOIN pessoa f ON f.id = c.fornecedor_id
  JOIN alvo a ON a.fornecedor_id = f.id
  JOIN impeditiva s ON s.pessoa_id = a.pessoa_id
),
-- Sem data de início, o contrato só conta se a sanção cobria o ano inteiro do número dele.
avaliado AS (
  SELECT *,
    -- A inidoneidade vale em todo o país por lei, então um registro que a limita só deixa dúvida.
    abrangencia <> 'Sem Informação' AND sancao_tipo NOT LIKE 'Declaração de Inidoneidade%' AS limitada,
    sancao_inicio <= de AND coalesce(sancao_fim >= ate, 1)
      AND coalesce(substr(sancao_sumiu_em, 1, 10) >= ate, 1) AS durante,
    sancao_inicio <= ate AND coalesce(sancao_fim >= de, 1)
      AND coalesce(substr(sancao_sumiu_em, 1, 10) >= de, 1) AS talvez
  FROM cruzado WHERE alcance <> 'restrito' OR da_prefeitura
)
SELECT
  fonte_id || '|' || chave_fonte || '|' || lista || '|' || sancao_codigo AS chave,
  prefeitura_ibge,
  fornecedor_id AS pessoa_id,
  'O contrato ' || numero || ' com ' || fornecedor
    || CASE WHEN inicio IS NULL THEN ' não informa a data de início, mas é de um ano em que a empresa estava punida'
            ELSE ' começou em ' || strftime('%d/%m/%Y', inicio) || ', durante uma punição' END
    || ' por ' || coalesce(orgao, 'órgão não informado') || ' (' || lista || ', ' || sancao_tipo || ', de '
    || strftime('%d/%m/%Y', sancao_inicio) || coalesce(' a ' || strftime('%d/%m/%Y', sancao_fim), ', sem data final')
    || ').'
    || CASE WHEN alcance = 'discutido' AND NOT da_prefeitura
            THEN ' Verificar se essa punição vale fora do órgão que a aplicou.' ELSE '' END AS resumo,
  valor_centavos,
  CASE WHEN durante THEN (
    SELECT json_group_array(json_array(codigo, motivo)) FROM (
      SELECT CASE WHEN pessoa_tipo = 'PF' THEN 'cpf_parcial' WHEN mesmo_cadastro THEN 'cnpj_igual'
          ELSE 'mesma_empresa' END AS codigo,
        CASE WHEN pessoa_tipo = 'PF' THEN 'mesmo nome e mesma parte visível do CPF'
          WHEN mesmo_cadastro THEN 'o CNPJ do contrato é o mesmo da punição'
          ELSE 'a punição é de outra unidade da mesma empresa (matriz ou filial)' END AS motivo
      UNION ALL
      SELECT CASE WHEN alcance = 'nacional' OR da_prefeitura THEN 'alcance_certo'
          WHEN limitada THEN 'alcance_limitado' ELSE 'alcance_discutido' END,
        CASE WHEN da_prefeitura THEN 'a punição foi dada pela própria prefeitura'
          WHEN alcance = 'nacional' THEN 'a punição vale em todo o país'
          WHEN limitada THEN 'o próprio registro limita a punição: “' || abrangencia || '”'
          ELSE 'discute-se se a punição vale fora do órgão que a aplicou' END
      UNION ALL
      SELECT 'sem_inicio', 'o contrato não informa a data de início' WHERE inicio IS NULL
    )
  ) END AS fatores,
  json_array(registro_id, sancao_registro_id) AS evidencias
FROM avaliado WHERE durante OR (inicio IS NULL AND talvez)
UNION ALL
SELECT c.fonte_id || '|' || c.chave_fonte, c.prefeitura_ibge, c.fornecedor_id,
  'O contrato ' || c.numero || ' não informa CNPJ ou CPF.', c.valor_centavos, NULL, json_array(c.registro_id)
FROM contrato c LEFT JOIN pessoa f ON f.id = c.fornecedor_id WHERE f.documento IS NULL
