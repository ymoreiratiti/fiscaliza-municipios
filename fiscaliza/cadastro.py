"""Cadastro das prefeituras e do provedor do portal de cada uma."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

PROVEDORES = {"abaco": "Ábaco"}


@dataclass(frozen=True)
class Prefeitura:
    codigo: str
    ibge: str
    nome: str
    uf: str
    cnpj: str
    provedor: str
    url_base: str
    paginas: dict[str, str]


def carregar(caminho: Path) -> dict[str, Prefeitura]:
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    prefeituras = {codigo: Prefeitura(codigo=codigo, **campos) for codigo, campos in dados.items()}
    for prefeitura in prefeituras.values():
        if prefeitura.provedor not in PROVEDORES:
            raise ValueError(f"{prefeitura.codigo}: provedor desconhecido: {prefeitura.provedor}")
    return prefeituras
