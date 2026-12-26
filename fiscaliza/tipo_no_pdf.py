"""Acha o tipo de contratação na abertura do PDF de um contrato, por expressões fixas.

A abertura diz de onde o contrato veio, como em "Edital n.º 1/2026, na modalidade PREGÃO, na forma
ELETRÔNICA". Se ela não diz, ou diz dois tipos que não combinam, o tipo fica sem resposta.
"""

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from fiscaliza.normalizar import mascarar_cpfs, nome_busca

PAGINAS = 3
TAMANHO_DO_TRECHO = 400
ABERTURA_MAXIMA = 3000
# Um PDF escaneado só tem o texto das assinaturas digitais.
TEXTO_MINIMO = 1000

INICIO = re.compile(r"\b(?:objeto|oriundo|decorrente)\s+d[oe]s?\s+(?:presente\s+)?Processo", re.IGNORECASE)
FIM = re.compile(r"CL[ÁA]USULA\s+PRIMEIRA|seguintes\s+cl[áa]usul|\b1\.1\.", re.IGNORECASE)
EDITAL = re.compile(r"Edital(?: de Chamamento P[úu]blico)?,? n[.º°o]*\s*(\d+)\s*/\s*(\d{4})", re.IGNORECASE)
ARTIGO = re.compile(r"\bart(?:igo|\.)\s*(7[459])\s*,\s*(?:inciso\s+)?([IVX]+)\b", re.IGNORECASE)

# Procurados sem espaços nem acentos, porque a extração do texto às vezes parte as palavras.
# A dispensa pode ter sido eletrônica, com disputa, sem o contrato dizer.
_ELETRONICA = r"(?:NAFORMA|DEFORMA)?ELETRONIC[AO]"
_PRESENCIAL = r"(?:NAFORMA|DEFORMA)?PRESENCIAL"
TIPOS = (
    ("pregao", rf"PREGAO{_ELETRONICA}", "Pregão eletrônico", True),
    ("pregao", rf"PREGAO{_PRESENCIAL}", "Pregão presencial", True),
    ("pregao", r"PREGAO", "Pregão", True),
    ("concorrencia", rf"CONCORRENCIA(?:PUBLICA)?{_ELETRONICA}", "Concorrência eletrônica", True),
    ("concorrencia", rf"CONCORRENCIA(?:PUBLICA)?{_PRESENCIAL}", "Concorrência presencial", True),
    ("concorrencia", r"MODALIDADECONCORRENCIA|CONCORRENCIAPUBLICA|CONCORRENCIAN\d", "Concorrência", True),
    ("tomada", r"TOMADADEPRECOS", "Tomada de preços", True),
    ("convite", r"(?:MODALIDADE|CARTA)CONVITE", "Convite", True),
    ("leilao", r"LEILAO", "Leilão", True),
    ("dispensa", rf"DISPENSA(?:DELICITACAO)?{_ELETRONICA}", "Dispensa eletrônica", True),
    ("dispensa", r"DISPENSADELICITACAO|PORDISPENSA", "Dispensa", None),
    ("inexigibilidade", r"INEXIGIBILIDADE", "Inexigibilidade", False),
    ("credenciamento", r"CREDENCIAMENTO", "Credenciamento", False),
    ("credenciamento", r"CHAMAMENTOPUBLICO", "Chamamento público", False),
)
POR_ARTIGO = {"74": ("Inexigibilidade", False), "75": ("Dispensa", None), "79": ("Credenciamento", False)}


@dataclass(frozen=True)
class Achado:
    modalidade: str | None = None
    competitiva: bool | None = None
    numero: str = ""
    amparo: str | None = None
    trecho: str = ""
    """O pedaço do contrato de onde saiu a resposta, ou por que não há uma."""


def ler(pdf: bytes) -> Achado:
    texto = extrair(pdf)
    if len(texto) < TEXTO_MINIMO:
        return Achado(trecho="O PDF é uma imagem, sem texto para ler.")
    return achar(texto)


def extrair(pdf: bytes) -> str:
    try:
        paginas = PdfReader(io.BytesIO(pdf)).pages[:PAGINAS]
        return re.sub(r"\s+", " ", " ".join(pagina.extract_text() or "" for pagina in paginas))
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError):
        # PDF corrompido ou fora do padrão. Um arquivo ruim não pode parar os outros.
        return ""


def achar(texto: str) -> Achado:
    # A palavra pode aparecer nas cláusulas com outro sentido, então só a abertura conta.
    fim = FIM.search(texto)
    abertura = texto[: fim.start() if fim else ABERTURA_MAXIMA]
    if inicio := INICIO.search(abertura):
        abertura = abertura[inicio.start() :]
        trecho = abertura[:TAMANHO_DO_TRECHO]
    else:
        trecho = abertura[-TAMANHO_DO_TRECHO:]
    junto = nome_busca(abertura).replace(" ", "")
    familias: dict[str, tuple[str, bool | None]] = {}
    for familia, padrao, nome, competitiva in TIPOS:
        if familia not in familias and re.search(padrao, junto):
            familias[familia] = (nome, competitiva)
    artigo = ARTIGO.search(abertura) if "14.133" in abertura else None
    if familias.keys() == {"credenciamento", "inexigibilidade"}:
        # O credenciamento é um caso de inexigibilidade. O art. 74 trata só das outras.
        del familias["credenciamento" if artigo and artigo[1] == "74" else "inexigibilidade"]
    if not familias and artigo:
        familias["artigo"] = POR_ARTIGO[artigo[1]]
    if len(familias) != 1:
        return Achado(trecho="O contrato não diz o tipo na abertura.")
    ((modalidade, competitiva),) = familias.values()
    edital = EDITAL.search(abertura)
    return Achado(
        modalidade,
        competitiva,
        f"{int(edital[1])}/{edital[2]}" if edital else "",
        f"Lei 14.133/2021, art. {artigo[1]}, {artigo[2].upper()}" if artigo else None,
        mascarar_cpfs(trecho.strip(" ,;")),
    )
