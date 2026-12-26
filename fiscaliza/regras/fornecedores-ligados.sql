-- titulo: Fornecedores diferentes com o mesmo contato
-- fundamento: Lei 14.133/2021, art. 5º (competitividade e igualdade) e art. 14, V (empresas controladoras, controladas ou coligadas concorrendo entre si)
-- ressalva: Dividir endereço, telefone ou e-mail não é irregular, e empresas do mesmo dono podem vender para a mesma prefeitura. O que merece verificação é se elas disputaram a mesma licitação ou cotação como se fossem concorrentes, o que estes dados não mostram. Prédio comercial, coworking e escritório de contabilidade também explicam contatos iguais. O cadastro da Receita é o do mês da base e pode ser diferente do que valia na data dos contratos.
-- precisa: contratos, receita
-- gravidade: 15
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

-- Matriz e filiais têm a mesma raiz de CNPJ (os 8 primeiros caracteres) e contam como um fornecedor só.
WITH unidade AS (
  SELECT DISTINCT c.prefeitura_ibge, p.id AS pessoa_id, substr(p.documento, 1, 8) AS raiz
  FROM contrato c JOIN pessoa p ON p.id = c.fornecedor_id
  WHERE p.tipo = 'PJ' AND p.documento IS NOT NULL
),
fornecedor AS (
  SELECT u.prefeitura_ibge, u.raiz, min(u.pessoa_id) AS pessoa_id,
    (SELECT sum(c.valor_centavos) FROM contrato c JOIN unidade o ON o.pessoa_id = c.fornecedor_id
      AND o.prefeitura_ibge = c.prefeitura_ibge
      WHERE o.raiz = u.raiz AND o.prefeitura_ibge = u.prefeitura_ibge) AS valor_centavos
  FROM unidade u GROUP BY u.prefeitura_ibge, u.raiz
),
-- Um contato igual por linha. Se o par divide dois telefones, fica o usado por menos empresas.
comum AS (
  SELECT a.prefeitura_ibge, a.raiz AS raiz_a, b.raiz AS raiz_b, x.tipo, x.texto, min(x.empresas) AS empresas
  FROM unidade a
  JOIN contato x ON x.empresa_id = a.pessoa_id
  JOIN contato y ON y.tipo = x.tipo AND y.busca = x.busca
  JOIN unidade b ON b.pessoa_id = y.empresa_id AND b.prefeitura_ibge = a.prefeitura_ibge
  WHERE a.raiz < b.raiz
  GROUP BY a.prefeitura_ibge, a.raiz, b.raiz, x.tipo
),
-- O mesmo prédio em salas diferentes é comum demais: só reforça um par que já divide outro contato.
par AS (
  SELECT prefeitura_ibge, raiz_a, raiz_b FROM comum
  WHERE tipo <> 'predio' AND empresas <= 50
  GROUP BY prefeitura_ibge, raiz_a, raiz_b
),
descrito AS (
  SELECT k.*,
    CASE k.tipo WHEN 'email' THEN 'e-mail' WHEN 'telefone' THEN 'telefone' WHEN 'endereco' THEN 'endereço'
      ELSE 'prédio, em outra sala ou sem informar a sala:' END || ' ' || k.texto AS nome,
    CASE k.tipo WHEN 'email' THEN 1 WHEN 'telefone' THEN 2 ELSE 3 END AS ordem
  FROM comum k JOIN par USING (prefeitura_ibge, raiz_a, raiz_b)
  WHERE k.tipo <> 'predio' OR NOT EXISTS (
    SELECT 1 FROM comum e WHERE e.tipo = 'endereco' AND e.prefeitura_ibge = k.prefeitura_ibge
      AND e.raiz_a = k.raiz_a AND e.raiz_b = k.raiz_b)
),
fator AS (
  SELECT prefeitura_ibge, raiz_a, raiz_b, ordem,
    CASE WHEN empresas > 50 THEN 'muito_comum'
      ELSE tipo || CASE WHEN empresas <= 3 THEN '_exclusivo' WHEN empresas <= 10 THEN '_raro' ELSE '_comum' END
    END AS codigo,
    'mesmo ' || nome || '. Empresas ativas no país que o usam: ' || empresas AS motivo
  FROM descrito
  UNION ALL
  SELECT DISTINCT prefeitura_ibge, raiz_a, raiz_b, 4, 'contabilidade',
    'o e-mail parece ser de um escritório de contabilidade, que atende várias empresas'
  FROM descrito d
  WHERE tipo IN ('email', 'telefone') AND EXISTS (
    SELECT 1 FROM contato e JOIN unidade u ON u.pessoa_id = e.empresa_id
    WHERE e.tipo = 'email' AND u.prefeitura_ibge = d.prefeitura_ibge AND u.raiz IN (d.raiz_a, d.raiz_b)
      AND (e.busca LIKE '%contab%' OR e.busca LIKE '%contador%'
        OR e.busca LIKE '%escritorio%' OR e.busca LIKE '%assessoria%'))
)
SELECT
  p.prefeitura_ibge || '|' || p.raiz_a || '|' || p.raiz_b AS chave,
  p.prefeitura_ibge,
  min(a.pessoa_id, b.pessoa_id) AS pessoa_id,
  na.nome || ' e ' || nb.nome || ' são fornecedores da prefeitura e têm em comum, no cadastro da Receita de '
    || (SELECT max(substr(e.referencia, 6, 2) || '/' || substr(e.referencia, 1, 4)) FROM empresa e
        WHERE e.pessoa_id = a.pessoa_id) || ', '
    || (SELECT group_concat(nome, '; ') FROM (SELECT nome FROM descrito d WHERE d.prefeitura_ibge = p.prefeitura_ibge
        AND d.raiz_a = p.raiz_a AND d.raiz_b = p.raiz_b ORDER BY ordem)) || '.' AS resumo,
  coalesce(a.valor_centavos, 0) + coalesce(b.valor_centavos, 0) AS valor_centavos,
  (SELECT json_group_array(json_array(codigo, motivo)) FROM (SELECT * FROM fator f
    WHERE f.prefeitura_ibge = p.prefeitura_ibge AND f.raiz_a = p.raiz_a AND f.raiz_b = p.raiz_b
    ORDER BY ordem)) AS fatores,
  (SELECT json_group_array(registro_id) FROM (
    SELECT c.registro_id FROM contrato c JOIN unidade u ON u.pessoa_id = c.fornecedor_id
      AND u.prefeitura_ibge = c.prefeitura_ibge
    WHERE u.prefeitura_ibge = p.prefeitura_ibge AND u.raiz IN (p.raiz_a, p.raiz_b)
    UNION
    SELECT e.registro_id FROM empresa e JOIN unidade u USING (pessoa_id)
    WHERE u.prefeitura_ibge = p.prefeitura_ibge AND u.raiz IN (p.raiz_a, p.raiz_b)
  )) AS evidencias
FROM par p
JOIN fornecedor a ON a.prefeitura_ibge = p.prefeitura_ibge AND a.raiz = p.raiz_a
JOIN fornecedor b ON b.prefeitura_ibge = p.prefeitura_ibge AND b.raiz = p.raiz_b
JOIN pessoa na ON na.id = a.pessoa_id
JOIN pessoa nb ON nb.id = b.pessoa_id
UNION ALL
-- Sem cadastro na Receita não há o que comparar: base ainda não carregada, CNPJ fora dela ou pessoa física.
SELECT DISTINCT c.prefeitura_ibge || '|' || f.id, c.prefeitura_ibge, f.id,
  f.nome || ' não tem cadastro na base da Receita.', NULL, NULL, json_array()
FROM contrato c JOIN pessoa f ON f.id = c.fornecedor_id
LEFT JOIN empresa e ON e.pessoa_id = f.id
WHERE e.situacao IS NULL
