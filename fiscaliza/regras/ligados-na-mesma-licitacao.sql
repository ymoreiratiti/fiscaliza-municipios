-- titulo: Empresas com o mesmo contato na mesma licitação
-- fundamento: Lei 14.133/2021, art. 5º (competitividade e igualdade) e art. 14, V (empresas controladoras, controladas ou coligadas concorrendo entre si)
-- ressalva: Dividir endereço, telefone ou e-mail não prova que as empresas têm o mesmo dono nem que combinaram propostas. Prédio comercial, coworking e escritório de contabilidade também explicam contatos iguais. Confira na página da licitação se as duas disputaram o mesmo lote, os lances e quem assinou as propostas. O cadastro da Receita é o do mês da base e pode ser diferente do que valia na data da licitação.
-- precisa: licitacoes, receita
-- gravidade: 30
-- peso email_exclusivo: 40
-- peso email_raro: 25
-- peso email_comum: 10
-- peso telefone_exclusivo: 30
-- peso telefone_raro: 15
-- peso telefone_comum: 5
-- peso endereco_exclusivo: 30
-- peso endereco_raro: 15
-- peso endereco_comum: 5
-- peso predio_exclusivo: 10
-- peso predio_raro: 5
-- peso predio_comum: 0
-- peso muito_comum: 0
-- peso contabilidade: -25
-- peso mesmo_objeto: 20
-- peso objeto_desconhecido: 0
-- peso objetos_diferentes: -10

-- Matriz e filiais têm a mesma raiz de CNPJ (os 8 primeiros caracteres) e contam como uma empresa só.
WITH unidade AS MATERIALIZED (
  SELECT l.id AS licitacao_id, p.id AS pessoa_id, substr(p.documento, 1, 8) AS raiz, p.nome, t.venceu
  FROM licitacao l
  JOIN participante t ON t.licitacao_id = l.id
  JOIN pessoa p ON p.id = t.pessoa_id
  WHERE l.competitiva = 1 AND l.sumiu_em IS NULL AND p.tipo = 'PJ' AND p.documento IS NOT NULL
),
empresa_na_licitacao AS MATERIALIZED (
  SELECT licitacao_id, raiz, min(pessoa_id) AS pessoa_id, min(nome) AS nome, max(venceu) AS venceu
  FROM unidade GROUP BY licitacao_id, raiz
),
-- Um contato igual por linha. Se o par divide dois telefones, fica o usado por menos empresas.
comum AS MATERIALIZED (
  SELECT a.licitacao_id, a.raiz AS raiz_a, b.raiz AS raiz_b, x.tipo, x.texto, min(x.empresas) AS empresas
  FROM unidade a
  JOIN unidade b ON b.licitacao_id = a.licitacao_id AND b.raiz > a.raiz
  JOIN contato x ON x.empresa_id = a.pessoa_id
  JOIN contato y ON y.empresa_id = b.pessoa_id AND y.tipo = x.tipo AND y.busca = x.busca
  GROUP BY a.licitacao_id, a.raiz, b.raiz, x.tipo
),
-- O mesmo prédio em salas diferentes é comum demais: só reforça um par que já divide outro contato.
par AS MATERIALIZED (
  SELECT licitacao_id, raiz_a, raiz_b FROM comum
  WHERE tipo <> 'predio' AND empresas <= 50
  GROUP BY licitacao_id, raiz_a, raiz_b
),
descrito AS MATERIALIZED (
  SELECT k.*,
    CASE k.tipo WHEN 'email' THEN 'e-mail' WHEN 'telefone' THEN 'telefone' WHEN 'endereco' THEN 'endereço'
      ELSE 'prédio, em outra sala ou sem informar a sala:' END || ' ' || k.texto AS nome,
    CASE k.tipo WHEN 'email' THEN 1 WHEN 'telefone' THEN 2 ELSE 3 END AS ordem
  FROM comum k JOIN par USING (licitacao_id, raiz_a, raiz_b)
  WHERE k.tipo <> 'predio' OR NOT EXISTS (
    SELECT 1 FROM comum e WHERE e.tipo = 'endereco' AND e.licitacao_id = k.licitacao_id
      AND e.raiz_a = k.raiz_a AND e.raiz_b = k.raiz_b)
),
oferta AS MATERIALIZED (
  SELECT DISTINCT o.licitacao_id, u.raiz, o.lote
  FROM proposta o JOIN unidade u ON u.licitacao_id = o.licitacao_id AND u.pessoa_id = o.pessoa_id
),
-- O que as duas disputaram ao mesmo tempo. "global" é a licitação julgada inteira, sem lotes.
objeto AS MATERIALIZED (
  SELECT p.*,
    (SELECT group_concat(lote, ', ') FROM (SELECT a.lote FROM oferta a JOIN oferta b USING (licitacao_id, lote)
      WHERE a.licitacao_id = p.licitacao_id AND a.raiz = p.raiz_a AND b.raiz = p.raiz_b ORDER BY a.lote)) AS lotes,
    (SELECT count(DISTINCT o.raiz) FROM oferta o
      WHERE o.licitacao_id = p.licitacao_id AND o.raiz IN (p.raiz_a, p.raiz_b)) AS com_proposta
  FROM par p
),
fator AS (
  SELECT licitacao_id, raiz_a, raiz_b, ordem,
    CASE WHEN empresas > 50 THEN 'muito_comum'
      ELSE tipo || CASE WHEN empresas <= 3 THEN '_exclusivo' WHEN empresas <= 10 THEN '_raro' ELSE '_comum' END
    END AS codigo,
    'mesmo ' || nome || '. Empresas ativas no país que o usam: ' || empresas AS motivo
  FROM descrito
  UNION ALL
  SELECT DISTINCT licitacao_id, raiz_a, raiz_b, 4, 'contabilidade',
    'o e-mail parece ser de um escritório de contabilidade, que atende várias empresas'
  FROM descrito d
  WHERE tipo IN ('email', 'telefone') AND EXISTS (
    SELECT 1 FROM contato e JOIN unidade u ON u.pessoa_id = e.empresa_id
    WHERE e.tipo = 'email' AND u.licitacao_id = d.licitacao_id AND u.raiz IN (d.raiz_a, d.raiz_b)
      AND (e.busca LIKE '%contab%' OR e.busca LIKE '%contador%'
        OR e.busca LIKE '%escritorio%' OR e.busca LIKE '%assessoria%'))
  UNION ALL
  SELECT licitacao_id, raiz_a, raiz_b, 5,
    CASE WHEN lotes IS NOT NULL THEN 'mesmo_objeto' WHEN com_proposta = 2 THEN 'objetos_diferentes'
      ELSE 'objeto_desconhecido' END,
    CASE WHEN lotes = 'global' THEN 'as duas disputaram a licitação inteira, que não é dividida em lotes'
      WHEN lotes IS NOT NULL THEN 'as duas têm proposta registrada para ' || lotes
      WHEN com_proposta = 2 THEN 'as propostas registradas das duas são para lotes diferentes, mas em pregão o TCE-RS só exige as vencedoras'
      ELSE 'participaram da mesma licitação, mas a fonte não traz as propostas das duas' END
  FROM objeto
)
SELECT
  l.prefeitura_ibge || '|' || o.raiz_a || '|' || o.raiz_b || '|' || l.chave_fonte AS chave,
  l.prefeitura_ibge,
  min(a.pessoa_id, b.pessoa_id) AS pessoa_id,
  a.nome || ' e ' || b.nome || ' participaram da mesma licitação (' || l.modalidade || ' ' || l.numero
    || ') e têm em comum, no cadastro da Receita de '
    || (SELECT max(substr(e.referencia, 6, 2) || '/' || substr(e.referencia, 1, 4)) FROM empresa e
        WHERE e.pessoa_id = a.pessoa_id) || ', '
    || (SELECT group_concat(nome, '; ') FROM (SELECT nome FROM descrito d WHERE d.licitacao_id = o.licitacao_id
        AND d.raiz_a = o.raiz_a AND d.raiz_b = o.raiz_b ORDER BY ordem)) || '. '
    || CASE WHEN a.venceu AND b.venceu THEN 'As duas venceram alguma parte.'
        WHEN a.venceu THEN a.nome || ' venceu.' WHEN b.venceu THEN b.nome || ' venceu.'
        ELSE 'Nenhuma aparece como vencedora.' END AS resumo,
  (SELECT sum(v.valor_centavos) FROM proposta v
    JOIN unidade u ON u.licitacao_id = v.licitacao_id AND u.pessoa_id = v.pessoa_id
    WHERE v.licitacao_id = o.licitacao_id AND v.venceu = 1 AND u.raiz IN (o.raiz_a, o.raiz_b)) AS valor_centavos,
  (SELECT json_group_array(json_array(codigo, motivo)) FROM (SELECT * FROM fator f
    WHERE f.licitacao_id = o.licitacao_id AND f.raiz_a = o.raiz_a AND f.raiz_b = o.raiz_b
    ORDER BY ordem)) AS fatores,
  (SELECT json_group_array(registro_id) FROM (
    SELECT l.registro_id
    UNION
    SELECT c.registro_id FROM contrato c JOIN pessoa p ON p.id = c.fornecedor_id
    WHERE c.licitacao_id = l.id AND p.tipo = 'PJ' AND substr(p.documento, 1, 8) IN (o.raiz_a, o.raiz_b)
    UNION
    SELECT e.registro_id FROM empresa e JOIN unidade u USING (pessoa_id)
    WHERE u.licitacao_id = l.id AND u.raiz IN (o.raiz_a, o.raiz_b)
  )) AS evidencias
FROM objeto o
JOIN licitacao l ON l.id = o.licitacao_id
JOIN empresa_na_licitacao a ON a.licitacao_id = o.licitacao_id AND a.raiz = o.raiz_a
JOIN empresa_na_licitacao b ON b.licitacao_id = o.licitacao_id AND b.raiz = o.raiz_b
UNION ALL
-- Sem cadastro na Receita não há o que comparar: CNPJ fora da base, pessoa física ou estrangeira.
SELECT DISTINCT l.prefeitura_ibge || '|' || p.id, l.prefeitura_ibge, p.id,
  p.nome || ' não tem cadastro na base da Receita.', NULL, NULL, json_array()
FROM licitacao l
JOIN participante t ON t.licitacao_id = l.id
JOIN pessoa p ON p.id = t.pessoa_id
LEFT JOIN empresa e ON e.pessoa_id = p.id
WHERE l.competitiva = 1 AND l.sumiu_em IS NULL AND e.situacao IS NULL
