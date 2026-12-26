import pytest

from fiscaliza import punicoes
from fiscaliza.modelos import Sancao

SUSPENSAO = "LEI 8666 - ART. 87 - ART. 87. PELA INEXECUÇÃO: III - SUSPENSÃO; IV - DECLARAÇÃO DE INIDONEIDADE"
IMPEDIMENTO = "LEI 14133 - ART. 156, III - IMPEDIMENTO DE LICITAR E CONTRATAR"
PREGAO = "LEI 10520 - ART. 7º - QUEM, CONVOCADO"
INIDONEA = "Declaração de Inidoneidade com prazo determinado"


@pytest.mark.parametrize(
    ("fundamento", "tipo", "inicio", "fim", "limite"),
    [
        (SUSPENSAO, "Suspensão", "2024-11-22", "2029-11-22", (2, "2026-11-22")),
        (SUSPENSAO, "Suspensão", "2024-11-22", "2026-11-23", None),  # um dia a mais é o jeito de contar
        (SUSPENSAO, "Suspensão", "2024-02-29", None, (2, "2026-03-01")),
        (SUSPENSAO, INIDONEA, "2010-01-01", None, None),  # a lei não fixa máximo
        (IMPEDIMENTO, "Impedimento", "2024-01-01", "2028-01-01", (3, "2027-01-01")),
        (IMPEDIMENTO, INIDONEA, "2024-01-01", "2030-01-01", None),
        (IMPEDIMENTO, INIDONEA, "2024-01-01", "2031-01-01", (6, "2030-01-01")),
        (f"{SUSPENSAO};{PREGAO}", "Suspensão", "2024-01-01", "2029-01-01", None),  # vale o maior prazo
        (f"{SUSPENSAO};LEI 8429 - ART. 12 - X", "Suspensão", "2024-01-01", "2034-01-01", None),
        ("LEI 8666 (BA) - ART. 1 - X", "Suspensão", "2024-01-01", "2034-01-01", None),
        ("DECISÃO JUDICIAL - ART. 7", "Suspensão", "2024-01-01", "2034-01-01", None),
        (None, "Suspensão", "2024-01-01", "2034-01-01", None),
    ],
)
def test_prazo_acima_do_maximo_da_lei(fundamento, tipo, inicio, fim, limite):
    sancao = Sancao(fundamento=fundamento, tipo=tipo, inicio=inicio, fim=fim)
    assert punicoes.limite_do_prazo(sancao) == limite


def test_base_legal_mostra_so_lei_e_artigo():
    assert punicoes.base_legal(Sancao(fundamento=f"{IMPEDIMENTO};{SUSPENSAO}")) == (
        "Lei 14.133, art. 156, III; Lei 8.666, art. 87"
    )
    assert punicoes.base_legal(Sancao(fundamento="LEI 8429 - - IMPROBIDADE")) == "Lei 8.429"
    assert punicoes.base_legal(Sancao(fundamento="DECISÃO JUDICIAL")) == "DECISÃO JUDICIAL"
    assert punicoes.base_legal(Sancao()) == "não informada"


def test_onde_vale_traz_o_registro_e_a_explicacao():
    texto = punicoes.onde_vale(Sancao(abrangencia="No órgão sancionador"))
    assert texto == "“No órgão sancionador”: vale só para o órgão que puniu"
    assert punicoes.onde_vale(Sancao(abrangencia="Em outro órgão")) == "“Em outro órgão”"
    assert "não diz onde" in punicoes.onde_vale(Sancao())
