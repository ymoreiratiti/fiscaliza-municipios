"""Explica uma punição do CEIS ou do CNEP: onde vale, com base em quê e se o prazo cabe na lei."""

import re
from datetime import date, timedelta

from fiscaliza.modelos import Sancao

# O que a CGU quer dizer com cada abrangência. O que não está aqui aparece como veio.
_ABRANGENCIAS = {
    "Todas as Esferas em todos os Poderes": "vale para qualquer órgão público do país",
    "Em todos os Poderes da Esfera do órgão sancionador": "vale só para o ente que puniu (o município, o"
    " estado ou a União), em todos os seus Poderes",
    "Na Esfera e no Poder do órgão sancionador": "vale só para o ente que puniu, e só no mesmo Poder, como a"
    " administração municipal de uma prefeitura",
    "No órgão sancionador": "vale só para o órgão que puniu",
    "Sem Informação": "o registro não diz onde a punição vale",
}
NACIONAL = "Todas as Esferas em todos os Poderes"

# Prazo máximo em anos: (suspensão ou impedimento, declaração de inidoneidade). None quando a lei não fixa.
#   8.666, art. 87, III e IV; 10.520, art. 7º; 13.303, art. 83, III; 14.133, art. 156, §§ 4º e 5º
_PRAZOS = {"8666": (2, None), "10520": (5, None), "13303": (2, None), "14133": (3, 6)}
_LEI = re.compile(r"\bLEI (?:COMPLEMENTAR )?(\d+)((?: \(\w+\))?) - (?:(ART\. [^;-]{1,30}?) - )?")
# Um ou dois dias a mais são só o jeito de contar o prazo.
_FOLGA = timedelta(days=5)


def onde_vale(sancao: Sancao) -> str:
    registrada = sancao.abrangencia or "Sem Informação"
    explicacao = _ABRANGENCIAS.get(registrada)
    return f"“{registrada}”: {explicacao}" if explicacao else f"“{registrada}”"


def limitada(sancao: Sancao) -> bool:
    return (sancao.abrangencia or "Sem Informação") not in (NACIONAL, "Sem Informação")


def suspensao_da_8666(sancao: Sancao) -> bool:
    return not _inidoneidade(sancao) and "8666" in _leis(sancao)


def base_legal(sancao: Sancao) -> str:
    """Só a lei e o artigo. O campo da CGU traz o texto inteiro deles."""
    citadas = []
    for numero, estado, artigo in _LEI.findall(sancao.fundamento or ""):
        citada = f"Lei {int(numero):,}".replace(",", ".") + estado
        citada += f", {artigo.replace('ART.', 'art.').strip()}" if artigo else ""
        if citada not in citadas:
            citadas.append(citada)
    return "; ".join(citadas) or (sancao.fundamento or "não informada")[:200]


def limite_do_prazo(sancao: Sancao) -> tuple[int, str] | None:
    """Máximo em anos e a data em que ele acabaria, se a punição registrada passa do que a lei permite.

    Só responde quando conhece o prazo de todas as leis citadas. Com mais de uma, vale o maior.
    """
    leis = _leis(sancao)
    if not (sancao.inicio and leis) or not leis <= _PRAZOS.keys():
        return None
    maximos = [_PRAZOS[lei][_inidoneidade(sancao)] for lei in leis]
    if None in maximos:
        return None
    anos = max(maximos)
    inicio = date.fromisoformat(sancao.inicio)
    try:
        limite = inicio.replace(year=inicio.year + anos)
    except ValueError:  # 29 de fevereiro
        limite = date(inicio.year + anos, 3, 1)
    if sancao.fim and date.fromisoformat(sancao.fim) <= limite + _FOLGA:
        return None
    return anos, limite.isoformat()


def _leis(sancao: Sancao) -> set[str]:
    # Lei estadual ou municipal com o mesmo número de uma federal não é a mesma lei.
    return {numero + estado for numero, estado, _ in _LEI.findall(sancao.fundamento or "")}


def _inidoneidade(sancao: Sancao) -> bool:
    return (sancao.tipo or "").startswith("Declaração de Inidoneidade")
