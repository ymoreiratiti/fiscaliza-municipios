"""Cadastro das prefeituras e do provedor do portal de cada uma."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PROVEDORES = {"abaco": "Ábaco"}


@dataclass(frozen=True)
class Prefeitura:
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
    prefeituras = {ibge: Prefeitura(ibge=ibge, **campos) for ibge, campos in dados.items()}
    for prefeitura in prefeituras.values():
        if not re.fullmatch(r"\d{7}", prefeitura.ibge):
            raise ValueError(f"{prefeitura.ibge}: use o código do IBGE, com 7 dígitos")
        if prefeitura.provedor not in PROVEDORES:
            raise ValueError(f"{prefeitura.ibge}: provedor desconhecido: {prefeitura.provedor}")
    return prefeituras
