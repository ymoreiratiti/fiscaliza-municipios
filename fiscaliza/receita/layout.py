"""Layout dos arquivos da Receita e como cada um vira tabela.

A ordem das colunas segue o dicionário oficial:
https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf
"""

from dataclasses import dataclass


def _data(coluna: str) -> str:
    # Data vazia vem como "", "0" ou "00000000"; try_strptime devolve NULL para as três.
    return f"try_strptime({coluna}, '%Y%m%d')::DATE AS {coluna}"


def _texto(coluna: str) -> str:
    return f"nullif(trim({coluna}), '') AS {coluna}"


def _sem_cpf(coluna: str) -> str:
    # Muitos nomes trazem o CPF inteiro da pessoa, quase sempre os de empresário individual.
    # Guardamos na mesma máscara que a Receita usa para os sócios. Telefones com 11 dígitos
    # escritos no nome fantasia também acabam mascarados.
    return (
        f"nullif(trim(regexp_replace({coluna}, '(^|[^0-9])[0-9]{{3}}([0-9]{{6}})[0-9]{{2}}($|[^0-9])',"
        rf" '\1***\2**\3', 'g')), '') AS {coluna}"
    )


def _pais(coluna: str) -> str:
    # Os arquivos trazem "23" e a tabela de países traz "023".
    return f"lpad(nullif(trim({coluna}), ''), 3, '0') AS {coluna}"


def nome_para_busca(expressao: str) -> str:
    """Expressão SQL que deixa nomes comparáveis: sem acento, em maiúsculas e com espaços simples."""
    return f"upper(strip_accents(trim(regexp_replace({expressao}, '\\s+', ' ', 'g'))))"


@dataclass(frozen=True)
class Tabela:
    nome: str
    arquivo: str  # prefixo do zip: "Empresas" casa com Empresas0.zip a Empresas9.zip
    partes: int
    colunas: tuple[str, ...]
    expressoes: dict[str, str]  # colunas que não são texto simples
    ordem: str

    @property
    def zips(self) -> list[str]:
        if self.partes == 1:
            return [f"{self.arquivo}.zip"]
        return [f"{self.arquivo}{n}.zip" for n in range(self.partes)]

    @property
    def select(self) -> str:
        return ", ".join(self.expressoes.get(c) or _texto(c) for c in self.colunas)


EMPRESAS = Tabela(
    "empresas",
    "Empresas",
    10,
    (
        "cnpj_basico",
        "razao_social",
        "natureza_juridica",
        "qualificacao_responsavel",
        "capital_social",
        "porte",
        "ente_federativo",
    ),
    {
        "razao_social": _sem_cpf("razao_social"),
        "capital_social": "try_cast(replace(capital_social, ',', '.') AS DECIMAL(18, 2)) AS capital_social",
    },
    "cnpj_basico",
)

ESTABELECIMENTOS = Tabela(
    "estabelecimentos",
    "Estabelecimentos",
    10,
    (
        "cnpj_basico",
        "cnpj_ordem",
        "cnpj_dv",
        "matriz_filial",
        "nome_fantasia",
        "situacao",
        "data_situacao",
        "motivo_situacao",
        "cidade_exterior",
        "pais",
        "data_inicio",
        "cnae_principal",
        "cnaes_secundarios",
        "tipo_logradouro",
        "logradouro",
        "numero",
        "complemento",
        "bairro",
        "cep",
        "uf",
        "municipio",
        "ddd1",
        "telefone1",
        "ddd2",
        "telefone2",
        "ddd_fax",
        "fax",
        "email",
        "situacao_especial",
        "data_situacao_especial",
    ),
    {
        **{c: _data(c) for c in ("data_situacao", "data_inicio", "data_situacao_especial")},
        "nome_fantasia": _sem_cpf("nome_fantasia"),
        "pais": _pais("pais"),
    },
    "cnpj_basico, cnpj_ordem",
)

SOCIOS = Tabela(
    "socios",
    "Socios",
    10,
    (
        "cnpj_basico",
        "tipo",
        "nome",
        "documento",
        "qualificacao",
        "data_entrada",
        "pais",
        "representante_cpf",
        "representante_nome",
        "representante_qualificacao",
        "faixa_etaria",
    ),
    # `documento` traz o CPF mascarado ou, se o sócio for empresa, só a raiz do CNPJ dela.
    {"data_entrada": _data("data_entrada"), "nome": _sem_cpf("nome"), "pais": _pais("pais")},
    "cnpj_basico",
)

SIMPLES = Tabela(
    "simples",
    "Simples",
    1,
    (
        "cnpj_basico",
        "opcao_simples",
        "data_opcao_simples",
        "data_exclusao_simples",
        "opcao_mei",
        "data_opcao_mei",
        "data_exclusao_mei",
    ),
    {
        c: _data(c)
        for c in ("data_opcao_simples", "data_exclusao_simples", "data_opcao_mei", "data_exclusao_mei")
    },
    "cnpj_basico",
)

DOMINIOS = tuple(
    Tabela(arquivo.lower(), arquivo, 1, ("codigo", "descricao"), {}, "codigo")
    for arquivo in ("Cnaes", "Motivos", "Municipios", "Naturezas", "Paises", "Qualificacoes")
)

TABELAS = (*DOMINIOS, EMPRESAS, SOCIOS, SIMPLES, ESTABELECIMENTOS)
ZIPS = tuple(z for t in TABELAS for z in t.zips)
