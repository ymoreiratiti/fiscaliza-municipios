"""Dados de uma prefeitura e do portal dela. Cada uma é declarada no próprio arquivo, em dags/prefeituras/."""

import re
from dataclasses import dataclass

PROVEDORES = {"abaco": "Ábaco"}


@dataclass(frozen=True)
class Cidade:
    ibge: str
    nome: str
    uf: str
    cnpj: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"\d{7}", self.ibge):
            raise ValueError(f"{self.ibge}: use o código do IBGE, com 7 dígitos")
        if not re.fullmatch(r"\d{14}", self.cnpj):
            raise ValueError(f"{self.ibge}: use o CNPJ da prefeitura só com números")


@dataclass(frozen=True)
class Prefeitura(Cidade):
    provedor: str
    url_base: str
    paginas: dict[str, str]

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.provedor not in PROVEDORES:
            raise ValueError(f"{self.ibge}: provedor desconhecido: {self.provedor}")
        if not self.url_base.endswith("/"):
            raise ValueError(f"{self.ibge}: o endereço do portal precisa terminar com /")
