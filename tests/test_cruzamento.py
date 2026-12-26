import pytest
from conftest import REGRA, contrato, sancao

from fiscaliza import cruzar
from fiscaliza.coletores import cgu
from fiscaliza.coletores.registro import LayoutInesperado

RESTRITA = {
    "CATEGORIA DA SANÇÃO": "Impedimento/proibição de contratar com prazo determinado",
    "ABRAGÊNCIA DA SANÇÃO": "Em todos os Poderes da Esfera do órgão sancionador",
    "FUNDAMENTAÇÃO LEGAL": "LEI 14133 - ART. 156, III",
}


def test_lista_nacional_traz_so_o_que_mudou(cruzamento):
    r = cruzamento.coletar_sancoes(sancao("1"), sancao("2"), sancao("3"))
    assert (r.total, r.novos) == (3, 3)
    assert cruzamento.coletar_sancoes(sancao("1")) is None  # mesma data: nem baixa
    r = cruzamento.coletar_sancoes(
        sancao("1"), sancao("2", **{"DATA FINAL SANÇÃO": ""}), sancao("4"), data="2026-12-08"
    )
    assert (r.novos, r.alterados, r.sumidos) == (1, 1, 1)
    assert cruzamento.sql.execute("SELECT codigo FROM sancao WHERE sumiu_em IS NOT NULL").fetchall() == [
        ("3",)
    ]
    assert cruzamento.sql.execute("SELECT count(*) FROM pessoa").fetchone() == (1,)


def test_cpf_da_lista_nacional_e_mascarado_ate_em_texto_livre(cruzamento):
    cruzamento.coletar_sancoes(
        sancao(**{cgu.DOCUMENTO: "12345678909", "OBSERVAÇÕES": "CPF 123.456.789-09, processo 12345678900"}),
        sancao("2", **{"NOME DO SANCIONADO": "FULANO DE TAL 12345678909"}),
    )
    tudo = "\n".join(cruzamento.sql.iterdump())
    assert "12345678909" not in tudo and "123.456.789-09" not in tudo
    assert "12345678900" in tudo  # não é um CPF válido, então fica como veio


def test_coluna_ausente_interrompe_a_coleta(cruzamento):
    ruim = sancao()
    del ruim["ABRAGÊNCIA DA SANÇÃO"]
    with pytest.raises(LayoutInesperado, match="ABRAGÊNCIA"):
        cruzamento.coletar_sancoes(ruim)


@pytest.mark.parametrize(
    ("alteracoes", "confianca"),
    [
        ({}, ["alta"]),
        ({cgu.DOCUMENTO: "12345678000276"}, ["alta"]),  # outra filial da mesma empresa
        ({cgu.DOCUMENTO: "99999999000191"}, []),
        ({"DATA FINAL SANÇÃO": ""}, ["alta"]),
        ({"DATA INÍCIO SANÇÃO": "02/03/2026"}, []),  # punida só depois do contrato
        ({"DATA FINAL SANÇÃO": "28/02/2026"}, []),
        ({"CATEGORIA DA SANÇÃO": "Multa"}, []),
        (RESTRITA, []),
        (RESTRITA | {"ÓRGÃO SANCIONADOR": "Prefeitura Municipal de São Teste (RS)"}, ["alta"]),
        (RESTRITA | {"ÓRGÃO SANCIONADOR": "Prefeitura de São Teste do Sul"}, ["alta"]),
        (RESTRITA | {"ABRAGÊNCIA DA SANÇÃO": "Sem Informação"}, ["media"]),
        (RESTRITA | {"FUNDAMENTAÇÃO LEGAL": "LEI 8666 - ART. 87, III"}, ["media"]),
    ],
)
def test_alcance_e_datas_da_punicao(cruzamento, alteracoes, confianca):
    cruzamento.coletar_sancoes(sancao(**alteracoes))
    cruzamento.cruzar(contrato())
    assert cruzamento.confiancas() == confianca


def test_contrato_com_dados_faltando(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    r = cruzamento.cruzar(contrato("1", inicio=None), contrato("2", documento=None))
    assert (cruzamento.confiancas(), r.nao_avaliados) == (["baixa"], 1)

    cruzamento.coletar_sancoes(sancao(**{"DATA INÍCIO SANÇÃO": "01/06/2026"}), data="2026-12-08")
    r = cruzamento.cruzar(contrato("1", inicio=None))
    assert (r.achados, r.nao_avaliados) == (0, 2)


def test_indicio_guarda_as_duas_fontes_e_nao_se_repete(cruzamento):
    cruzamento.coletar_sancoes(sancao("77"))
    assert cruzamento.cruzar(contrato()).novos == 1
    r = cruzamento.cruzar(contrato())
    assert (r.achados, r.novos) == (1, 0)
    fontes = cruzamento.sql.execute("SELECT url_fonte FROM indicio_fonte ORDER BY url_fonte").fetchall()
    assert [f[0] for f in fontes] == [
        "https://exemplo.invalid/contrato/1",
        "https://portaldatransparencia.gov.br/sancoes/consulta/77",
    ]


def test_mudar_a_regra_cria_outra_versao(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    mudada = cruzar.ArquivoDeRegra(**{**REGRA.__dict__, "sql": REGRA.sql + "\n-- mudou"})
    cruzar.cruzar(cruzamento.motor, mudada)
    assert cruzamento.sql.execute("SELECT versao, ativa FROM regra").fetchall() == [(1, 0), (2, 1)]


def test_nao_cruza_sem_todas_as_fontes(cruzamento):
    with pytest.raises(RuntimeError, match="Falta coletar: CEIS, CNEP, contratos"):
        cruzar.conferir_dados(cruzamento.motor, "0000000")


def test_contratos_de_uma_cidade_nao_liberam_o_cruzamento_de_outra(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    with pytest.raises(RuntimeError, match="Falta coletar: CNEP$"):
        cruzar.conferir_dados(cruzamento.motor, "0000000")
    with pytest.raises(RuntimeError, match="Falta coletar: CNEP, contratos$"):
        cruzar.conferir_dados(cruzamento.motor, "1111111")


def test_relato_da_regra_traz_o_link_de_cada_fonte(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    texto = "\n".join(cruzar.relatar(cruzamento.motor, cruzamento.cruzar(contrato())))
    assert "1 indícios a verificar, 1 novos" in texto
    assert "https://exemplo.invalid/contrato/1" in texto
