"""Guarda o que mudou no cadastro das empresas de um mês para o outro.

A base da Receita traz só a situação do mês e é trocada inteira. Antes da troca, as duas são comparadas e
as diferenças vão para `historico.duckdb`, que só cresce. Empresa nova não conta como mudança.
"""

from datetime import UTC, datetime
from pathlib import Path

import duckdb

from fiscaliza.receita.carga import base_atual, mes_carregado
from fiscaliza.receita.config import Config

ARQUIVO = "historico.duckdb"
# O CNPJ pode ter letras, que vêm depois dos números na ordem alfabética.
_CORTES = ["", *(f"{n:02}" for n in range(1, 100)), None]

_TABELAS = """
CREATE TABLE IF NOT EXISTS comparacoes (de VARCHAR, para VARCHAR, feita_em TIMESTAMP);
CREATE TABLE IF NOT EXISTS mudancas (
  mes VARCHAR, cnpj VARCHAR, campo VARCHAR, antes VARCHAR, depois VARCHAR);
CREATE TABLE IF NOT EXISTS socios (
  mes VARCHAR, cnpj_basico VARCHAR, movimento VARCHAR, nome VARCHAR, documento VARCHAR, qualificacao VARCHAR);
"""

_EMPRESAS = {
    "nome": "razao_social",
    "natureza": "natureza_juridica",
    "capital": "capital_social::VARCHAR",
}
_ESTABELECIMENTOS = {
    "nome_fantasia": "nome_fantasia",
    "situacao": "situacao",
    "atividade": "cnae_principal",
    "atividades_secundarias": "cnaes_secundarios",
    "endereco": "concat_ws(', ', concat_ws(' ', tipo_logradouro, logradouro), numero, complemento, bairro,"
    " cep, municipio, uf)",
    "telefone": "concat_ws(' / ', nullif(concat_ws(' ', ddd1, telefone1), ''),"
    " nullif(concat_ws(' ', ddd2, telefone2), ''))",
    "email": "lower(email)",
}


def comparar(config: Config, mes: str, nova: str) -> dict[str, int] | None:
    """Compara a base nova com a que está em uso. Sem um mês anterior, não há o que comparar."""
    anterior = base_atual(config.pasta)
    de = mes_carregado(config.pasta)
    if anterior is None or de >= mes:
        return None
    with duckdb.connect(str(config.pasta / ARQUIVO)) as con:
        con.execute(f"SET memory_limit = '{config.memoria}'")
        con.execute(f"SET temp_directory = '{config.pasta / 'historico.trabalho'}'")
        _anexar(con, "a", anterior)
        _anexar(con, "n", config.pasta / nova)
        con.execute("BEGIN")
        con.execute(_TABELAS)
        # Uma repetição da tarefa refaz o mês em vez de duplicar.
        for tabela in ("mudancas", "socios"):
            con.execute(f"DELETE FROM {tabela} WHERE mes = ?", [mes])
        con.execute("DELETE FROM comparacoes WHERE para = ?", [mes])
        # As tabelas estão em ordem de CNPJ. Uma faixa por vez cabe na memória de um computador comum.
        for inicio, fim in zip(_CORTES, _CORTES[1:], strict=False):
            faixa = f"cnpj_basico >= '{inicio}'" + (f" AND cnpj_basico < '{fim}'" if fim else "")
            con.execute(_campos("empresas", "cnpj_basico", _EMPRESAS, faixa), [mes])
            chave = "cnpj_basico || cnpj_ordem || cnpj_dv"
            con.execute(_campos("estabelecimentos", chave, _ESTABELECIMENTOS, faixa), [mes])
            con.execute(_socios("saiu", "a", "n", faixa), [mes])
            con.execute(_socios("entrou", "n", "a", faixa), [mes])
        con.execute(
            "INSERT INTO comparacoes VALUES (?, ?, ?)", [de, mes, datetime.now(UTC).replace(tzinfo=None)]
        )
        contagem = "SELECT campo, count(*) FROM mudancas WHERE mes = $1 GROUP BY 1"
        socios = "SELECT 'sócio ' || movimento, count(*) FROM socios WHERE mes = $1 GROUP BY 1"
        totais = dict(con.execute(f"{contagem} UNION ALL {socios} ORDER BY 1", [mes]).fetchall())
        con.execute("COMMIT")
    return totais


def _anexar(con: duckdb.DuckDBPyConnection, nome: str, base: Path) -> None:
    con.execute(f"ATTACH '{str(base).replace(chr(39), chr(39) * 2)}' AS {nome} (READ_ONLY)")


def _campos(tabela: str, chave: str, campos: dict[str, str], faixa: str) -> str:
    """Uma linha por campo que mudou. Vazio e ausente são a mesma coisa."""
    colunas = ", ".join(f"nullif({expressao}, '') AS {campo}" for campo, expressao in campos.items())
    lados = [f"(SELECT {chave} AS cnpj, {colunas} FROM {b}.{tabela} WHERE {faixa}) {b}" for b in ("a", "n")]
    pares = ", ".join(f"{{campo: '{c}', antes: a.{c}, depois: n.{c}}}" for c in campos)
    mudou = " OR ".join(f"a.{c} IS DISTINCT FROM n.{c}" for c in campos)
    return f"""
        INSERT INTO mudancas
        SELECT ?, cnpj, par.campo, par.antes, par.depois FROM (
          SELECT a.cnpj, unnest([{pares}]) AS par FROM {lados[0]} JOIN {lados[1]} ON a.cnpj = n.cnpj
          WHERE {mudou}
        ) WHERE par.antes IS DISTINCT FROM par.depois"""


def _socios(movimento: str, tem: str, nao_tem: str, faixa: str) -> str:
    """Quem está numa base e não na outra, só em empresas que estão nas duas."""
    colunas = "cnpj_basico, nome, documento, qualificacao"
    return f"""
        INSERT INTO socios BY NAME
        SELECT ? AS mes, '{movimento}' AS movimento, * FROM (
          SELECT {colunas} FROM {tem}.socios WHERE {faixa}
          EXCEPT SELECT {colunas} FROM {nao_tem}.socios WHERE {faixa}
        ) WHERE cnpj_basico IN (SELECT cnpj_basico FROM {nao_tem}.empresas WHERE {faixa})"""
