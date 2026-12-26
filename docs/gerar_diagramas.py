"""Atualiza os diagramas de docs/dados.md a partir do código: python docs/gerar_diagramas.py"""

from pathlib import Path

import duckdb
from sqlalchemy import Table

from fiscaliza.modelos import Base
from fiscaliza.receita.carga import _criar_tabelas

DOCUMENTO = Path(__file__).with_name("dados.md")
FIM = "<!-- fim -->"

GRUPOS = {
    "origem": ["provedor", "prefeitura", "fonte", "coleta", "arquivo_origem", "registro_bruto"],
    "dados": [
        "pessoa", "sancao", "sancao_versao", "contrato", "contrato_versao", "servidor_mes",
        "empresa", "contato", "socio",
    ],
    "licitacoes": ["licitacao", "licitacao_versao", "participante", "proposta"],
    "previstas": ["aditivo", "despesa", "identificacao", "parametro"],
    "indicios": ["regra", "execucao", "indicio", "evidencia", "revisao", "dossie", "dossie_indicio", "envio"],
}  # fmt: skip

# O DuckDB não declara chaves estrangeiras; estas são as ligações que as consultas usam.
LIGACOES_DA_RECEITA = [
    'empresas ||--|{ estabelecimentos : "cnpj_basico"',
    'empresas ||--o{ socios : "cnpj_basico"',
    'empresas ||--o| simples : "cnpj_basico"',
    'empresas ||--o{ socios_por_nome : "cnpj_basico"',
    'naturezas ||--o{ empresas : "natureza_juridica"',
    'qualificacoes ||--o{ empresas : "qualificacao_responsavel"',
    'qualificacoes ||--o{ socios : "qualificacao"',
    'cnaes ||--o{ estabelecimentos : "cnae_principal"',
    'motivos |o--o{ estabelecimentos : "motivo_situacao"',
    'municipios |o--o{ estabelecimentos : "municipio"',
    'paises |o--o{ estabelecimentos : "pais"',
    'paises |o--o{ socios : "pais"',
    'arquivos ||--o{ linhas_rejeitadas : "arquivo"',
]


def _bloco(linhas: list[str]) -> str:
    return "\n".join(["```mermaid", "erDiagram", *(f"    {linha}" for linha in linhas), "```"])


def _entidade(nome: str, colunas: list[tuple[str, str, str]]) -> list[str]:
    return [f"{nome} {{", *(f"    {' '.join(c).rstrip()}" for c in colunas), "}"]


def _colunas(tabela: Table) -> list[tuple[str, str, str]]:
    def chaves(coluna) -> str:
        return ", ".join(["PK"] * coluna.primary_key + ["FK"] * bool(coluna.foreign_keys))

    return [(c.type.compile().lower(), c.name, chaves(c)) for c in tabela.columns]


def _ligacoes(tabela: Table) -> list[str]:
    linhas = []
    for coluna in tabela.columns:
        for chave in coluna.foreign_keys:
            sozinha = coluna.primary_key and len(tabela.primary_key) == 1
            pai, filho = "|o" if coluna.nullable else "||", "o|" if sozinha else "o{"
            linhas.append(f'{chave.column.table.name} {pai}--{filho} {tabela.name} : "{coluna.name}"')
    return linhas


def diagramas() -> dict[str, str]:
    saida = {}
    for grupo, nomes in GRUPOS.items():
        tabelas = [Base.metadata.tables[nome] for nome in nomes]
        saida[grupo] = _bloco(
            [linha for t in tabelas for linha in _entidade(t.name, _colunas(t))]
            + [linha for t in tabelas for linha in _ligacoes(t)]
        )
    with duckdb.connect() as con:
        _criar_tabelas(con)
        con.execute("""
            CREATE TABLE socios_por_nome (nome_busca VARCHAR, documento VARCHAR, cnpj_basico VARCHAR,
                                          qualificacao VARCHAR, data_entrada DATE);
            CREATE TABLE carga (referencia VARCHAR, fonte VARCHAR, gerada_em TIMESTAMP)""")
        receita: dict[str, list[tuple[str, str, str]]] = {}
        for tabela, coluna, tipo in con.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns"
            " ORDER BY table_name, ordinal_position"
        ).fetchall():
            receita.setdefault(tabela, []).append((tipo.split("(")[0].lower(), coluna, ""))
    saida["receita"] = _bloco(
        [linha for nome, colunas in receita.items() for linha in _entidade(nome, colunas)]
        + LIGACOES_DA_RECEITA
    )
    return saida


def atualizar(texto: str) -> str:
    for nome, diagrama in diagramas().items():
        inicio = f"<!-- diagrama {nome} -->"
        antes, marca, resto = texto.partition(inicio)
        _, fim, depois = resto.partition(FIM)
        if not (marca and fim):
            raise ValueError(f"{DOCUMENTO.name} precisa ter {inicio} e {FIM}")
        texto = f"{antes}{inicio}\n\n{diagrama}\n\n{FIM}{depois}"
    return texto


if __name__ == "__main__":
    DOCUMENTO.write_text(atualizar(DOCUMENTO.read_text()))
