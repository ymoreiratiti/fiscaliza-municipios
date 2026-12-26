"""O tipo de contratação na abertura do contrato. Os textos imitam os reais, com dados inventados."""

import pytest
from portais.pdf import contrato_em_pdf, pdf

from fiscaliza.tipo_no_pdf import Achado, achar, ler

LEI = "da Lei n.º 14.133, de 1º de abril de 2021"
INICIO = "celebram o presente Contrato, objeto do Processo Administrativo n.º 26.0.000000001-1, "


def tipo(origem):
    achado = achar(f"MUNICÍPIO DE TESTE {INICIO}{origem}. CLÁUSULA PRIMEIRA - DO OBJETO")
    return achado.modalidade, achado.competitiva, achado.numero, achado.amparo


@pytest.mark.parametrize(
    ("origem", "esperado"),
    [
        (
            "Edital n.º 044/2026, na modalidade PREGÃO, na forma ELETRÔNICA",
            ("Pregão eletrônico", True, "44/2026", None),
        ),
        (
            "Edital nº. 5/2024, Modalidade Concorrência Pública, com fundamento na Lei 14.133/2021",
            ("Concorrência", True, "5/2024", None),
        ),
        (
            "Edital de Chamamento Público n.º 010/2025",
            ("Chamamento público", False, "10/2025", None),
        ),
        (
            f"contratação direta por INEXIGIBILIDADE, com fundamento no art. 74, inciso III, {LEI}",
            ("Inexigibilidade", False, "", "Lei 14.133/2021, art. 74, III"),
        ),
        (
            f"contratação direta por DISPENSA de licitação, com fundamento no art. 75, II, {LEI}",
            ("Dispensa", None, "", "Lei 14.133/2021, art. 75, II"),
        ),
        # A extração às vezes parte as palavras.
        ("Edital n.º 1/2026, PRE GÃO, na forma ELETRÔ NICA", ("Pregão eletrônico", True, "1/2026", None)),
        # Só o artigo também diz o tipo.
        (f"com fundamento no art. 75, VIII, {LEI}", ("Dispensa", None, "", "Lei 14.133/2021, art. 75, VIII")),
        # O artigo de outra lei, não.
        ("com fundamento no art. 75, II, da Lei n.º 1.234", (None, None, "", None)),
        # Um chamamento seguido de contratação direta, como num aluguel.
        (
            f"Edital de Chamamento Público n.º 3/2025, INEXIGIBILIDADE, Artigo 74, inciso V, {LEI}",
            ("Inexigibilidade", False, "3/2025", "Lei 14.133/2021, art. 74, V"),
        ),
        (
            f"Credenciamento, por INEXIGIBILIDADE, com fundamento no art. 79, I, {LEI}",
            ("Credenciamento", False, "", "Lei 14.133/2021, art. 79, I"),
        ),
        # Dois tipos que não combinam.
        ("Pregão eletrônico n.º 1/2026 e DISPENSA DE LICITAÇÃO n.º 2/2026", (None, None, "", None)),
    ],
)  # fmt: skip
def test_acha_o_tipo_na_abertura(origem, esperado):
    assert tipo(origem) == esperado


def test_nao_usa_o_que_vem_nas_clausulas():
    achado = achar(f"{INICIO}CLÁUSULA PRIMEIRA. A multa segue o edital do pregão eletrônico n.º 1/2026.")
    assert achado == Achado(trecho="O contrato não diz o tipo na abertura.")


def test_trecho_comeca_na_origem_e_nao_traz_cpf_inteiro():
    achado = achar(f"CPF 123.456.789-09. {INICIO}pregão, fiscal de CPF 123.456.789-09. CLÁUSULA PRIMEIRA")
    assert achado.trecho.startswith("objeto do Processo") and "***.456.789-**" in achado.trecho
    assert "123.456" not in achado.trecho


def test_le_o_pdf():
    achado = ler(contrato_em_pdf(INICIO + "na modalidade PREGÃO, na forma ELETRÔNICA"))
    assert (achado.modalidade, achado.competitiva) == ("Pregão eletrônico", True)


@pytest.mark.parametrize(
    "conteudo", [pdf("Assinado por Fulano"), b"", b"%PDF-1.4 cortado", b"<html>erro</html>"]
)
def test_pdf_sem_texto_ou_estragado_fica_sem_resposta(conteudo):
    assert ler(conteudo) == Achado(trecho="O PDF é uma imagem, sem texto para ler.")
