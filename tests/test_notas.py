import pytest

from fiscaliza.notas import Nota, relevancia


@pytest.mark.parametrize(
    ("pontos", "valor", "faixa"),
    [([95], 95, "alta"), ([70], 70, "alta"), ([69], 69, "média"), ([39], 39, "baixa"),
     ([60, 60], 100, "alta"),
     ([5, -60], 0, "baixa"), ([], 0, "baixa")],
)  # fmt: skip
def test_a_conta_sempre_fecha_entre_0_e_100(pontos, valor, faixa):
    nota = Nota.somar((p, "motivo") for p in pontos)
    assert (nota.valor, nota.faixa) == (valor, faixa)
    assert sum(p for p, _ in nota.parcelas) == valor


@pytest.mark.parametrize(
    ("reais", "gravidade", "outras", "valor"),
    [(None, 35, 0, 35), (0, 35, 0, 35), (1_000, 35, 0, 45), (65_000, 35, 0, 55),
     (499_999, 35, 0, 55),
     (500_000, 35, 0, 70), (5_000_000, 35, 0, 85), (500_000, 35, 1, 85),
     (1_000, 15, 2, 55), (1_000, 15, 9, 55)],
)  # fmt: skip
def test_relevancia_soma_valor_gravidade_e_outras_regras(reais, gravidade, outras, valor):
    assert relevancia(reais and reais * 100, gravidade, outras).valor == valor


@pytest.mark.parametrize(("reais", "valor"), [(500_000, 20), (1_000, 0)])
def test_sem_disputa_baixa_a_relevancia_e_a_conta_fecha(reais, valor):
    nota = relevancia(reais * 100, 15, 0, sem_disputa=True)
    assert nota.valor == valor
    assert -30 in [pontos for pontos, _ in nota.parcelas]
