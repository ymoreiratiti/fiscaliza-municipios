-- titulo: Fornecedores ligados por sócio ou contato em comum
-- fundamento: Lei 14.133/2021, art. 5º (competitividade e igualdade) e art. 14, V (empresas controladoras, controladas ou coligadas concorrendo entre si)
-- ressalva: Ter o mesmo sócio, endereço, telefone ou e-mail não é irregular, e empresas do mesmo dono podem vender para a mesma prefeitura. O que merece verificação é se elas disputaram a mesma licitação ou cotação como se fossem concorrentes, o que estes dados não mostram. Prédio comercial, coworking e escritório de contabilidade também explicam contatos iguais. A Receita publica só parte do CPF dos sócios, então a identidade precisa ser confirmada. O cadastro da Receita é o do mês da base e pode ser diferente do que valia na data dos contratos.
-- precisa: contratos, receita
-- continua: 4258d75c1304827c361a32f47b773e9f2c8865f140c338da6d741e7e61abe244
-- gravidade: 15
-- peso socia_da_outra: 70
-- peso socio_comum: 60
-- peso dirigente_comum: 40
-- peso socio_de_muitas: 25
-- peso sobrenome_raro: 10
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
-- Um sócio por linha, mesmo com várias unidades. CPF publicado só com zeros não identifica
-- ninguém. Um consórcio existe para somar empresas, então fazer parte dele não é um vínculo a verificar.
quadro AS (
  SELECT u.prefeitura_ibge, u.raiz, s.busca, s.tipo, s.nome, s.documento, s.empresas, s.sobrenome,
    s.sobrenome_socios, coalesce(s.qualificacao, 'qualificação não informada') AS qualificacao,
    coalesce(s.qualificacao LIKE 'Sócio%' OR s.qualificacao LIKE 'Titular%', 0) AS dono
  FROM unidade u JOIN socio s ON s.empresa_id = u.pessoa_id
  WHERE s.documento IS NOT NULL AND s.documento <> '***000000**'
    AND s.qualificacao IS NOT 'Sociedade Consorciada'
  GROUP BY u.prefeitura_ibge, u.raiz, s.busca
),
sociedade AS (
  SELECT a.prefeitura_ibge, a.raiz AS raiz_a, b.raiz AS raiz_b,
    CASE WHEN a.empresas > 50 THEN 'socio_de_muitas'
      WHEN a.dono AND b.dono THEN 'socio_comum' ELSE 'dirigente_comum' END AS codigo,
    a.nome || ' (' || CASE a.tipo WHEN 'PF' THEN 'CPF ' || a.documento
      ELSE 'CNPJ ' || substr(a.documento, 1, 2) || '.' || substr(a.documento, 3, 3) || '.' || substr(a.documento, 6)
      END || '), ' || CASE WHEN a.qualificacao = b.qualificacao THEN a.qualificacao || ' nas duas'
      ELSE a.qualificacao || ' em ' || na.nome || ' e ' || b.qualificacao || ' em ' || nb.nome END AS texto,
    a.empresas
  FROM quadro a
  JOIN quadro b ON b.busca = a.busca AND b.prefeitura_ibge = a.prefeitura_ibge AND a.raiz < b.raiz
  JOIN fornecedor fa ON fa.prefeitura_ibge = a.prefeitura_ibge AND fa.raiz = a.raiz JOIN pessoa na ON na.id = fa.pessoa_id
  JOIN fornecedor fb ON fb.prefeitura_ibge = b.prefeitura_ibge AND fb.raiz = b.raiz JOIN pessoa nb ON nb.id = fb.pessoa_id
  UNION ALL
  -- Uma empresa é sócia da outra. A busca de uma empresa sócia é a raiz do CNPJ dela.
  SELECT q.prefeitura_ibge, min(q.raiz, q.busca), max(q.raiz, q.busca),
    'socia_da_outra', ns.nome || ' faz parte de ' || ne.nome || ', como ' || q.qualificacao, NULL
  FROM quadro q
  JOIN fornecedor s ON s.prefeitura_ibge = q.prefeitura_ibge AND s.raiz = q.busca JOIN pessoa ns ON ns.id = s.pessoa_id
  JOIN fornecedor e ON e.prefeitura_ibge = q.prefeitura_ibge AND e.raiz = q.raiz JOIN pessoa ne ON ne.id = e.pessoa_id
),
-- O mesmo prédio em salas diferentes é comum demais: só reforça um par que já divide outro contato.
par AS (
  SELECT prefeitura_ibge, raiz_a, raiz_b FROM comum WHERE tipo <> 'predio' AND empresas <= 50
  UNION
  SELECT prefeitura_ibge, raiz_a, raiz_b FROM sociedade
),
descrito AS (
  SELECT k.*,
    CASE k.tipo WHEN 'email' THEN 'e-mail' WHEN 'telefone' THEN 'telefone' WHEN 'endereco' THEN 'endereço'
      ELSE 'prédio, em outra sala ou sem informar a sala:' END || ' ' || k.texto AS nome,
    CASE k.tipo WHEN 'email' THEN 3 WHEN 'telefone' THEN 4 ELSE 5 END AS ordem
  FROM comum k JOIN par USING (prefeitura_ibge, raiz_a, raiz_b)
  WHERE k.tipo <> 'predio' OR NOT EXISTS (
    SELECT 1 FROM comum e WHERE e.tipo = 'endereco' AND e.prefeitura_ibge = k.prefeitura_ibge
      AND e.raiz_a = k.raiz_a AND e.raiz_b = k.raiz_b)
),
-- Cada par ganha os pontos do vínculo societário mais forte. O resumo cita todos.
vinculo AS (
  SELECT s.prefeitura_ibge, s.raiz_a, s.raiz_b, p.ordem, s.codigo,
    CASE s.codigo WHEN 'socia_da_outra' THEN '' WHEN 'dirigente_comum' THEN 'mesma pessoa, '
      ELSE 'mesmo sócio, ' END || s.texto AS nome,
    CASE WHEN s.codigo = 'socio_de_muitas' THEN '. Empresas ativas no país de que participa: ' || s.empresas
      ELSE '' END AS detalhe
  FROM sociedade s JOIN (
    SELECT 'socia_da_outra' AS codigo, 1.0 AS ordem UNION ALL SELECT 'socio_comum', 1.1
    UNION ALL SELECT 'dirigente_comum', 1.2 UNION ALL SELECT 'socio_de_muitas', 1.3) p USING (codigo)
),
ligacao AS (
  SELECT prefeitura_ibge, raiz_a, raiz_b, ordem, nome FROM vinculo
  UNION ALL
  SELECT prefeitura_ibge, raiz_a, raiz_b, ordem, 'mesmo ' || nome FROM descrito
),
fator AS (
  SELECT prefeitura_ibge, raiz_a, raiz_b, min(ordem) AS ordem, codigo, group_concat(nome || detalhe, '; ') AS motivo
  FROM (SELECT * FROM vinculo ORDER BY ordem, nome) v
  WHERE ordem = (SELECT min(o.ordem) FROM vinculo o WHERE o.prefeitura_ibge = v.prefeitura_ibge
    AND o.raiz_a = v.raiz_a AND o.raiz_b = v.raiz_b)
  GROUP BY prefeitura_ibge, raiz_a, raiz_b
  UNION ALL
  -- Sobrenome igual não liga ninguém: só reforça um par já ligado, e só se for pouco comum.
  SELECT p.prefeitura_ibge, p.raiz_a, p.raiz_b, 2, 'sobrenome_raro',
    'sócios diferentes com o sobrenome ' || group_concat(DISTINCT a.sobrenome)
      || ', pouco comum no país. Podem ser parentes, mas isso não prova'
  FROM par p
  JOIN quadro a ON a.prefeitura_ibge = p.prefeitura_ibge AND a.raiz = p.raiz_a
  JOIN quadro b ON b.prefeitura_ibge = p.prefeitura_ibge AND b.raiz = p.raiz_b
    AND b.sobrenome = a.sobrenome AND b.busca <> a.busca
  WHERE a.sobrenome_socios <= 10000 AND NOT EXISTS (SELECT 1 FROM sociedade s
    WHERE s.prefeitura_ibge = p.prefeitura_ibge AND s.raiz_a = p.raiz_a AND s.raiz_b = p.raiz_b)
  GROUP BY p.prefeitura_ibge, p.raiz_a, p.raiz_b
  UNION ALL
  SELECT prefeitura_ibge, raiz_a, raiz_b, ordem,
    CASE WHEN empresas > 50 THEN 'muito_comum'
      ELSE tipo || CASE WHEN empresas <= 3 THEN '_exclusivo' WHEN empresas <= 10 THEN '_raro' ELSE '_comum' END
    END AS codigo,
    'mesmo ' || nome || '. Empresas ativas no país que o usam: ' || empresas AS motivo
  FROM descrito
  UNION ALL
  SELECT DISTINCT prefeitura_ibge, raiz_a, raiz_b, 6, 'contabilidade',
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
  na.nome || ' e ' || nb.nome || ' são fornecedores da prefeitura. No cadastro da Receita de '
    || (SELECT max(substr(e.referencia, 6, 2) || '/' || substr(e.referencia, 1, 4)) FROM empresa e
        WHERE e.pessoa_id = a.pessoa_id) || ': '
    || (SELECT group_concat(nome, '; ') FROM (SELECT nome FROM ligacao d WHERE d.prefeitura_ibge = p.prefeitura_ibge
        AND d.raiz_a = p.raiz_a AND d.raiz_b = p.raiz_b ORDER BY ordem, nome)) || '.' AS resumo,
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
