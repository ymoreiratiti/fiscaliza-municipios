import csv
import io
import sqlite3
import zipfile
from pathlib import Path

import pytest

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga, cruzar
from fiscaliza import normalizar as n
from fiscaliza.coletores import abaco, cgu
from fiscaliza.coletores.registro import Registro

PREFEITURA = cadastro.Prefeitura(
    "0000000", "São Teste", "RS", "00000000000000", "abaco", "https://exemplo.invalid/t/", {"contratos": "c"}
)
CNPJ = "12345678000195"
REGRA = next(r for r in cruzar.carregar() if r.codigo == "empresa-punida-contratada")


def sancao(codigo="1", **outros):
    linha = {
        cgu.DOCUMENTO: CNPJ,
        "NOME DO SANCIONADO": "Padaria São José LTDA",
        "CÓDIGO DA SANÇÃO": codigo,
        "CATEGORIA DA SANÇÃO": "Declaração de Inidoneidade com prazo determinado",
        "ABRAGÊNCIA DA SANÇÃO": "Todas as Esferas em todos os Poderes",
        "FUNDAMENTAÇÃO LEGAL": "LEI 14133 - ART. 156, IV",
        "ÓRGÃO SANCIONADOR": "Prefeitura Municipal de Outra Cidade - RS",
        "UF ÓRGÃO SANCIONADOR": "RS",
        "ESFERA ÓRGÃO SANCIONADOR": "MUNICIPAL",
        "DATA INÍCIO SANÇÃO": "01/01/2026",
        "DATA FINAL SANÇÃO": "31/12/2027",
        "OBSERVAÇÕES": "",
    }
    return linha | outros


def contrato(chave="1", inicio="2026-03-01", documento=CNPJ, numero="0001/2026"):
    tipo, doc = n.documento(documento)
    return Registro(
        linha=int(chave),
        original={"chave": chave, "inicio": inicio, "documento": doc},
        dados={
            "chave_fonte": chave, "numero": numero, "inicio": inicio, "fim": None, "valor_centavos": 1000,
            "fornecedor": {"tipo": tipo, "documento": doc, "nome": "PADARIA SAO JOSE LTDA"},
        },
        url_fonte=f"https://exemplo.invalid/contrato/{chave}",
    )  # fmt: skip


class Ambiente:
    def __init__(self, pasta: Path, monkeypatch):
        self.pasta, self.data, self.sancoes, self.contratos = pasta, "2026-12-01", [], []
        self.motor = bd.abrir(pasta / "t.db")
        self.sql = sqlite3.connect(pasta / "t.db")
        monkeypatch.setattr(cgu, "data_disponivel", lambda lista: self.data)
        monkeypatch.setattr(cgu, "baixar", self._baixar)
        monkeypatch.setattr(abaco, "baixar", lambda *a: a[3].write_text(""))
        monkeypatch.setattr(abaco, "ler", lambda *a: self.contratos)

    def _baixar(self, lista, periodo, destino):
        saida = io.StringIO()
        escritor = csv.DictWriter(saida, list(self.sancoes[0]), delimiter=";", quoting=csv.QUOTE_ALL)
        escritor.writeheader()
        escritor.writerows(self.sancoes)
        with zipfile.ZipFile(destino, "w") as pacote:
            pacote.writestr(f"20261201_{lista}.csv", saida.getvalue().encode("cp1252"))

    def coletar_sancoes(self, *sancoes, data="2026-12-01"):
        self.sancoes, self.data = list(sancoes), data
        if carga.sancoes_gravadas(self.motor, "CEIS", data):
            return None
        coleta_id = carga.baixar_sancoes(self.motor, "CEIS", data, self.pasta)
        return carga.gravar_sancoes(self.motor, coleta_id, self.pasta)

    def cruzar(self, *contratos):
        self.contratos = list(contratos)
        coleta_id = carga.baixar_conjunto(self.motor, PREFEITURA, "contratos", "2026", self.pasta)
        carga.gravar_conjunto(self.motor, PREFEITURA, coleta_id, self.pasta)
        return cruzar.cruzar(self.motor, REGRA)

    def confiancas(self):
        return [x[0] for x in self.sql.execute("SELECT confianca FROM indicio ORDER BY chave")]


@pytest.fixture
def cruzamento(tmp_path, monkeypatch):
    a = Ambiente(tmp_path, monkeypatch)
    yield a
    a.sql.close()
    a.motor.dispose()
