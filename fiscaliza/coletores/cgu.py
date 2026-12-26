"""Sanções a empresas e pessoas, publicadas pela CGU no Portal da Transparência federal.

CEIS: quem está suspenso, impedido de contratar ou declarado inidôneo, em qualquer esfera.
CNEP: punições da Lei Anticorrupção, como multas.
As duas listas trazem só o que está vigente na data do arquivo.
"""

import csv
import io
import re
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path

from fiscaliza.coletores.registro import LayoutInesperado, Registro
from fiscaliza.normalizar import data, documento, mascarar_cpfs, texto

LISTAS = ("CEIS", "CNEP")
URL_BASE = "https://portaldatransparencia.gov.br/"

DOCUMENTO = "CPF OU CNPJ DO SANCIONADO"
CAMPOS = {
    "codigo": "CÓDIGO DA SANÇÃO",
    "tipo": "CATEGORIA DA SANÇÃO",
    "abrangencia": "ABRAGÊNCIA DA SANÇÃO",  # escrito assim no arquivo
    "fundamento": "FUNDAMENTAÇÃO LEGAL",
    "orgao": "ÓRGÃO SANCIONADOR",
    "orgao_uf": "UF ÓRGÃO SANCIONADOR",
    "orgao_esfera": "ESFERA ÓRGÃO SANCIONADOR",
}
DATAS = {"inicio": "DATA INÍCIO SANÇÃO", "fim": "DATA FINAL SANÇÃO"}


def pagina(lista: str) -> str:
    return f"{URL_BASE}download-de-dados/{lista.lower()}"


def data_disponivel(lista: str) -> str:
    """Data do arquivo publicado, em AAAA-MM-DD. O portal mantém só o mais recente."""
    with urllib.request.urlopen(pagina(lista), timeout=60) as resposta:
        conteudo = resposta.read().decode("utf-8", "replace")
    achado = re.search(r'"ano"\s*:\s*"(\d{4})",\s*"mes"\s*:\s*"(\d\d)",\s*"dia"\s*:\s*"(\d\d)"', conteudo)
    if not achado:
        raise LayoutInesperado(f"A página de download do {lista} não informa a data do arquivo")
    return "-".join(achado.groups())


def baixar(lista: str, periodo: str, destino: Path) -> None:
    with urllib.request.urlopen(f"{pagina(lista)}/{periodo.replace('-', '')}", timeout=120) as resposta:
        destino.write_bytes(resposta.read())


def ler(lista: str, caminho: Path) -> Iterator[Registro]:
    with zipfile.ZipFile(caminho) as pacote:
        nomes = [nome for nome in pacote.namelist() if nome.upper().endswith(f"_{lista}.CSV")]
        if len(nomes) != 1:
            raise LayoutInesperado(f"O pacote do {lista} deveria ter um CSV e tem {len(nomes)}")
        with pacote.open(nomes[0]) as arquivo:
            linhas = csv.DictReader(io.TextIOWrapper(arquivo, "cp1252", newline=""), delimiter=";")
            esperadas = {DOCUMENTO, "NOME DO SANCIONADO", *CAMPOS.values(), *DATAS.values()}
            if faltam := esperadas - set(linhas.fieldnames or ()):
                raise LayoutInesperado(f"Colunas ausentes no {lista}: {', '.join(sorted(faltam))}")
            for numero, linha in enumerate(linhas, start=2):
                yield _registro(lista, numero, linha)


def _registro(lista: str, numero: int, linha: dict[str, str]) -> Registro:
    tipo, doc = documento(linha[DOCUMENTO])
    original = mascarar_cpfs(linha)
    if tipo == "PF":
        original[DOCUMENTO] = doc
    dados = {campo: texto(original[coluna]) for campo, coluna in CAMPOS.items()}
    dados |= {campo: data(original[coluna], "%d/%m/%Y") for campo, coluna in DATAS.items()}
    dados["lista"] = lista
    dados["pessoa"] = {"tipo": tipo, "documento": doc, "nome": texto(original["NOME DO SANCIONADO"])}
    if not dados["codigo"] or not dados["pessoa"]["nome"]:
        raise LayoutInesperado(f"{lista}, linha {numero}: sanção sem código ou sem nome")
    return Registro(
        linha=numero,
        original=original,
        dados=dados,
        url_fonte=f"{URL_BASE}sancoes/consulta/{dados['codigo']}",
        consulta=f"Cadastro: {lista}; Sanção: {dados['codigo']}; CPF/CNPJ: {doc or 'não informado'}",
    )
