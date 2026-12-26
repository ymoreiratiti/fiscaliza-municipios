"""Canoas/RS: portal da Ábaco e licitações no TCE-RS."""

from fiscaliza.licitacoes import licitacoes_tce_rs
from fiscaliza.prefeituras import prefeitura_abaco

CIDADE = {"ibge": "4304606", "nome": "Canoas", "uf": "RS", "cnpj": "88577416000118"}

licitacoes = licitacoes_tce_rs(
    **CIDADE,
    orgao="44500",  # código da prefeitura no TCE-RS
    agenda="30 3 * * 1",  # segunda-feira, às 3h30 de Brasília
)
carga, inconsistencias = prefeitura_abaco(
    **CIDADE,
    url="https://sistemas.canoas.rs.gov.br/transparencia/servlet/",
    agenda="0 4 * * 1",  # segunda-feira, às 4h de Brasília
)
