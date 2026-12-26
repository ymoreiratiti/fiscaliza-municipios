"""Canoas/RS, portal da Ábaco."""

from fiscaliza.prefeituras import prefeitura_abaco

carga, inconsistencias = prefeitura_abaco(
    ibge="4304606",
    nome="Canoas",
    uf="RS",
    cnpj="88577416000118",
    url="https://sistemas.canoas.rs.gov.br/transparencia/servlet/",
    agenda="0 4 * * 1",  # segunda-feira, às 4h de Brasília
)
