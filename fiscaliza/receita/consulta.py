"""Procura fornecedores na base da Receita e conta quantas empresas do país usam os mesmos contatos.

A contagem separa um contato próprio da empresa do de um prédio comercial, coworking ou escritório de
contabilidade, que muitas empresas dividem sem nada de errado.
"""

from collections.abc import Iterable
from pathlib import Path

import duckdb

SITUACOES = {"01": "Nula", "02": "Ativa", "03": "Suspensa", "04": "Inapta", "08": "Baixada"}
ATIVA = "02"

# Formas de escrever o mesmo complemento.
_ABREVIACOES = {
    "SALA": "SL|SLA|SALAS",
    "CONJ": "CJ|CONJUNTO",
    "APTO": "AP|APT|APARTAMENTO",
    "LOJA": "LJ",
    "BLOCO": "BL",
    "ANDAR": "AND",
}


def _complemento() -> str:
    expressao = "limpo(complemento)"
    for certo, outros in _ABREVIACOES.items():
        expressao = rf"regexp_replace({expressao}, '\b({outros})\b', '{certo}', 'g')"
    # "SALA 05" e "SALA5" são o mesmo lugar que "SALA 5".
    expressao = rf"regexp_replace({expressao}, '([A-Z])([0-9])', '\1 \2', 'g')"
    return rf"regexp_replace({expressao}, '\b0+([0-9])', '\1', 'g')"


_FUNCOES = f"""
CREATE TEMP MACRO limpo(x) AS
  trim(regexp_replace(upper(strip_accents(coalesce(x, ''))), '[^A-Z0-9]+', ' ', 'g'));
CREATE TEMP MACRO digitos(x) AS regexp_replace(coalesce(x, ''), '[^0-9]', '', 'g');
-- Celulares antigos não têm o 9 na frente, então valem os 8 últimos números. Um número só com um algarismo
-- repetido é preenchimento, não telefone.
CREATE TEMP MACRO telefone_busca(ddd, tel) AS CASE
  WHEN length(digitos(tel)) IN (8, 9) AND ltrim(digitos(ddd), '0') <> ''
    AND replace(right(digitos(tel), 8), right(digitos(tel), 1), '') <> ''
  THEN ltrim(digitos(ddd), '0') || right(digitos(tel), 8) END;
CREATE TEMP MACRO email_busca(x) AS CASE WHEN x LIKE '%_@_%' THEN lower(trim(x)) END;
CREATE TEMP MACRO numero_busca(x) AS ltrim(digitos(x), '0');
CREATE TEMP MACRO predio_busca(cep, rua, numero) AS CASE
  WHEN ltrim(digitos(cep), '0') <> '' AND numero_busca(numero) <> ''
  THEN digitos(cep) || '|' || limpo(rua) || '|' || numero_busca(numero) END;
-- Sem número, o endereço só serve se o complemento localizar, como em "KM 5" ou "QUADRA 3 LOTE 2".
CREATE TEMP MACRO endereco_busca(cep, rua, numero, complemento) AS CASE
  WHEN ltrim(digitos(cep), '0') <> ''
    AND (numero_busca(numero) <> '' OR regexp_matches(complemento, '[0-9]'))
  THEN digitos(cep) || '|' || limpo(rua) || '|' || numero_busca(numero) || '|' || {_complemento()} END;
"""

_ALVO = """
CREATE TEMP TABLE alvo AS
SELECT e.*, e.cnpj_basico || e.cnpj_ordem || e.cnpj_dv AS cnpj
FROM estabelecimentos e
WHERE e.cnpj_basico IN (SELECT substr(cnpj, 1, 8) FROM pedidos)
  AND e.cnpj_basico || e.cnpj_ordem || e.cnpj_dv IN (SELECT cnpj FROM pedidos)
"""

_CONTATOS = """
CREATE TEMP TABLE contatos AS
SELECT cnpj, 'email' AS tipo, email_busca(email) AS busca, lower(trim(email)) AS texto FROM alvo
UNION
SELECT cnpj, 'telefone', telefone_busca(ddd, tel), '(' || ltrim(digitos(ddd), '0') || ') '
  || left(digitos(tel), -4) || '-' || right(digitos(tel), 4)
FROM (SELECT cnpj, ddd1 AS ddd, telefone1 AS tel FROM alvo UNION ALL SELECT cnpj, ddd2, telefone2 FROM alvo)
UNION
SELECT cnpj, 'predio', predio_busca(cep, logradouro, numero),
  concat_ws(', ', concat_ws(' ', tipo_logradouro, logradouro), numero, 'CEP ' || cep) FROM alvo
UNION
SELECT cnpj, 'endereco', endereco_busca(cep, logradouro, numero, complemento),
  concat_ws(', ', concat_ws(' ', tipo_logradouro, logradouro), numero, complemento, 'CEP ' || cep) FROM alvo
"""

# Uma leitura da tabela inteira para cada tipo, só com as colunas dele. Conta empresas, e não filiais.
_USO = f"""
CREATE TEMP TABLE vizinhos AS
SELECT cnpj_basico, cep, logradouro, numero, complemento FROM estabelecimentos
WHERE situacao = '{ATIVA}' AND cep IN (SELECT cep FROM alvo);
CREATE TEMP TABLE uso AS
SELECT 'email' AS tipo, lower(trim(email)) AS busca, count(DISTINCT cnpj_basico) AS empresas
FROM estabelecimentos
WHERE situacao = '{ATIVA}' AND lower(trim(email)) IN (SELECT busca FROM contatos WHERE tipo = 'email')
GROUP BY ALL
UNION ALL
SELECT 'telefone', busca, count(DISTINCT cnpj_basico)
FROM (
  SELECT cnpj_basico, unnest([telefone_busca(ddd1, telefone1), telefone_busca(ddd2, telefone2)]) AS busca
  FROM estabelecimentos
  WHERE situacao = '{ATIVA}'
    AND (right(telefone1, 8) IN (SELECT right(busca, 8) FROM contatos WHERE tipo = 'telefone')
      OR right(telefone2, 8) IN (SELECT right(busca, 8) FROM contatos WHERE tipo = 'telefone'))
)
WHERE busca IN (SELECT busca FROM contatos WHERE tipo = 'telefone')
GROUP BY ALL
UNION ALL
SELECT 'predio', predio_busca(cep, logradouro, numero) AS busca, count(DISTINCT cnpj_basico)
FROM vizinhos WHERE busca IS NOT NULL GROUP BY ALL
UNION ALL
SELECT 'endereco', endereco_busca(cep, logradouro, numero, complemento) AS busca, count(DISTINCT cnpj_basico)
FROM vizinhos WHERE busca IS NOT NULL GROUP BY ALL
"""

# Num endereço sem complemento vale a contagem do prédio inteiro, porque muitas empresas não informam a sala.
_RESULTADO = """
SELECT c.cnpj, c.tipo, c.busca, min(c.texto) AS texto, greatest(1, coalesce(max(u.empresas), 0)) AS empresas
FROM contatos c
LEFT JOIN uso u ON u.tipo = CASE WHEN c.tipo = 'endereco' AND c.busca LIKE '%|' THEN 'predio' ELSE c.tipo END
  AND u.busca = CASE WHEN c.tipo = 'endereco' THEN regexp_replace(c.busca, '\\|$', '') ELSE c.busca END
WHERE c.busca IS NOT NULL
GROUP BY ALL ORDER BY ALL
"""


def cadastros(base: Path, cnpjs: Iterable[str], memoria: str = "2GB") -> list[dict]:
    """Um item por CNPJ pedido. Quem não está na base vem com `situacao` nula e sem contatos."""
    pedidos = sorted(set(cnpjs))
    if not pedidos:
        return []
    with duckdb.connect() as con:
        con.execute(f"SET memory_limit = '{memoria}'")
        # A base fica só para leitura: as tabelas provisórias ficam na memória.
        con.execute(f"ATTACH '{str(base).replace(chr(39), chr(39) * 2)}' AS receita (READ_ONLY)")
        con.execute("SET search_path = 'memory,receita'")
        con.execute("CREATE TEMP TABLE pedidos AS SELECT unnest(?::VARCHAR[]) AS cnpj", [pedidos])
        for comando in (_FUNCOES, _ALVO, _CONTATOS, _USO):
            con.execute(comando)
        empresas = con.execute("""
            SELECT a.cnpj, any_value(e.razao_social), any_value(a.situacao),
              any_value(a.data_inicio)::VARCHAR,
              any_value(a.cnae_principal), any_value(c.descricao)
            FROM alvo a LEFT JOIN empresas e USING (cnpj_basico)
            LEFT JOIN cnaes c ON c.codigo = a.cnae_principal
            GROUP BY a.cnpj""").fetchall()
        contatos = con.execute(_RESULTADO).fetchall()
        (referencia,) = con.execute("SELECT referencia FROM carga").fetchone()
    itens = {
        cnpj: dict.fromkeys(("nome", "situacao", "abertura", "cnae", "atividade"))
        | {"cnpj": cnpj, "referencia": referencia, "contatos": []}
        for cnpj in pedidos
    }
    for cnpj, nome, situacao, abertura, cnae, atividade in empresas:
        itens[cnpj] |= {
            "nome": nome,
            "situacao": SITUACOES.get(situacao, situacao or "Não informada"),
            "abertura": abertura,
            "cnae": cnae,
            "atividade": atividade,
        }
    for cnpj, tipo, busca, texto, quantas in contatos:
        itens[cnpj]["contatos"].append({"tipo": tipo, "busca": busca, "texto": texto, "empresas": quantas})
    return list(itens.values())
