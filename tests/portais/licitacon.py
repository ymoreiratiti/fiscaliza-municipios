"""Dados abertos do LicitaCon simulados, com empresas e licitações inventadas."""

import csv
import io
import zipfile
from dataclasses import dataclass, field

from fiscaliza.coletores.licitacon import COLUNAS
from portais.servidor import Portal

CPF = "12345678909"
A, B, C = "11111111000101", "22222222000102", "33333333000103"
LINK = "https://exemplo.invalid/licitacao?id="


@dataclass
class Dados:
    linhas: dict[str, list[dict]] = field(default_factory=lambda: {tabela: [] for tabela in COLUNAS})

    def pessoa(self, documento, nome=None):
        tipo = "J" if len(documento) == 14 else "F"
        if not any(p["NR_DOCUMENTO"] == documento for p in self.linhas["pessoas"]):
            nome = nome or f"EMPRESA {documento[0]}"
            self.linhas["pessoas"].append(
                {"TP_DOCUMENTO": tipo, "NR_DOCUMENTO": documento, "NM_PESSOA": nome}
            )
        return {"TP_DOCUMENTO": tipo, "NR_DOCUMENTO": documento}

    def licitacao(self, numero, *participantes, ano="2026", modalidade="PCE", nivel="G", **campos):
        chave = {"NR_LICITACAO": numero, "ANO_LICITACAO": ano, "CD_TIPO_MODALIDADE": modalidade}
        self.linhas["licitacao"].append(
            chave
            | {
                "TP_NIVEL_JULGAMENTO": nivel,
                "DS_OBJETO": "Compra de cadeiras, com entrega\nimediata",
                "DT_ABERTURA": f"{ano}-03-10",
                "LINK_LICITACON_CIDADAO": f"{LINK}{numero}",
            }
            | campos
        )
        self.linhas["licitante"] += [chave | self.pessoa(p) for p in participantes]
        return chave

    def proposta(self, chave, documento, lote, valor):
        self.linhas["lote_prop"].append(
            chave | self.pessoa(documento) | {"NR_LOTE": lote, "VL_TOTAL_LOTE": valor}
        )

    def vencedor(self, chave, documento, lote, valor):
        self.linhas["lote"].append(
            chave
            | self.pessoa(documento)
            | {"NR_LOTE": lote, "TP_RESULTADO_LOTE": "A", "VL_HOMOLOGADO": valor}
        )

    def contrato(self, chave, documento, numero, ano="2026", instrumento="C", **campos):
        self.linhas["contrato"].append(
            chave
            | self.pessoa(documento)
            | {
                "NR_CONTRATO": numero,
                "ANO_CONTRATO": ano,
                "TP_INSTRUMENTO": instrumento,
                "LINK_LICITACON_CIDADAO": f"{LINK}contrato-{numero}",
            }
            | campos
        )

    def zipar(self, *tabelas) -> bytes:
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w") as pacote:
            for tabela in tabelas:
                texto = io.StringIO()
                # Como na fonte, a segunda coluna de documento repete o nome da primeira.
                colunas = COLUNAS[tabela]
                csv.writer(texto).writerow([coluna.removesuffix("_2") for coluna in colunas])
                csv.writer(texto).writerows(
                    [linha.get(coluna, "") for coluna in colunas] for linha in self.linhas[tabela]
                )
                pacote.writestr(f"{tabela}.csv", texto.getvalue().encode())
        return saida.getvalue()

    def pacotes(self) -> dict[str, bytes]:
        return {
            "licitacao": self.zipar(*(tabela for tabela in COLUNAS if tabela != "contrato")),
            "contrato": self.zipar("contrato"),
        }


class SiteDoTce(Portal):
    cabecalhos = {"Last-Modified": "Mon, 21 Dec 2026 02:01:31 GMT"}

    def __init__(self):
        self.dados = Dados()

    def responder(self, caminho, corpo):
        partes = caminho.split("/")
        if partes[:2] == ["dados", "licitacon"] and partes[3:] == ["orgao", "99999.csv.zip"]:
            return 200, "application/zip", self.dados.pacotes()[partes[2]]
        return 404, "text/plain", b""
