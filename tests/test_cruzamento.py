from dataclasses import replace

import pytest
from conftest import PREFEITURA, REGRA, REGRAS, contrato, sancao
from sqlalchemy.orm import Session

from fiscaliza import carga, cruzar
from fiscaliza.coletores import cgu
from fiscaliza.coletores.registro import LayoutInesperado
from fiscaliza.notas import GRAVIDADE_MAXIMA
from painel import casos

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
    versoes = cruzamento.sql.execute("""
        SELECT s.codigo, r.dados_json ->> '$."DATA FINAL SANÇÃO"' FROM sancao_versao v
        JOIN sancao s ON s.id = v.sancao_id JOIN registro_bruto r ON r.id = v.registro_id
        WHERE s.codigo IN ('1', '2') ORDER BY v.registro_id
    """).fetchall()
    assert versoes == [("1", "31/12/2027"), ("2", "31/12/2027"), ("2", "")]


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
        ({}, [95]),
        ({cgu.DOCUMENTO: "12345678000276"}, [90]),  # outra filial da mesma empresa
        ({cgu.DOCUMENTO: "99999999000191"}, []),
        ({"DATA FINAL SANÇÃO": ""}, [95]),
        ({"DATA INÍCIO SANÇÃO": "02/03/2026"}, []),  # punida só depois do contrato
        ({"DATA FINAL SANÇÃO": "28/02/2026"}, []),
        ({"CATEGORIA DA SANÇÃO": "Multa"}, []),
        (RESTRITA, []),
        (RESTRITA | {"ÓRGÃO SANCIONADOR": "Prefeitura Municipal de São Teste (RS)"}, [95]),
        (RESTRITA | {"ÓRGÃO SANCIONADOR": "Prefeitura de São Teste do Sul"}, [95]),
        (RESTRITA | {"ABRAGÊNCIA DA SANÇÃO": "Sem Informação"}, [65]),
        (RESTRITA | {"FUNDAMENTAÇÃO LEGAL": "LEI 8666 - ART. 87, III"}, [35]),
    ],
)
def test_alcance_e_datas_da_punicao(cruzamento, alteracoes, confianca):
    cruzamento.coletar_sancoes(sancao(**alteracoes))
    cruzamento.cruzar(contrato())
    assert cruzamento.confiancas() == confianca


def test_contrato_com_dados_faltando(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    r = cruzamento.cruzar(contrato("1", inicio=None), contrato("2", documento=None))
    assert (cruzamento.confiancas(), r.nao_avaliados) == ([35], 1)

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
    mudada = cruzar.ArquivoDeRegra(**{**REGRA.__dict__, "sql": REGRA.sql + "\n-- mudou\n"})
    cruzar.cruzar(cruzamento.motor, mudada, "0000000")
    assert cruzamento.sql.execute("SELECT versao, ativa FROM regra").fetchall() == [(1, 0), (2, 1)]


@pytest.mark.parametrize(
    ("abrangencia", "tipo", "confianca"),
    [
        ("Na Esfera e no Poder do órgão sancionador", "Suspensão", 35),
        ("No órgão sancionador", "Suspensão", 35),
        ("Sem Informação", "Suspensão", 65),
        ("No órgão sancionador", "Declaração de Inidoneidade com prazo determinado", 65),
    ],
)
def test_suspensao_que_o_registro_limita_fica_na_fila_com_nota_baixa(
    cruzamento, abrangencia, tipo, confianca
):
    suspensao = {"CATEGORIA DA SANÇÃO": tipo, "FUNDAMENTAÇÃO LEGAL": "LEI 8666 - ART. 87 - ART. 87. PELA..."}
    cruzamento.coletar_sancoes(sancao(**suspensao | {"ABRAGÊNCIA DA SANÇÃO": abrangencia}))
    cruzamento.cruzar(contrato())
    assert cruzamento.confiancas() == [confianca]


def test_mudanca_que_acha_os_mesmos_indicios_mantem_a_versao(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    campos = REGRA.__dict__ | {"sql": REGRA.sql + "\n-- mudou\n", "ressalva": "Outra ressalva"}
    continuacao = cruzar.ArquivoDeRegra(**campos | {"continua": frozenset({REGRA.sha256})})
    assert cruzar.cruzar(cruzamento.motor, continuacao, "0000000").novos == 0
    assert cruzamento.sql.execute("SELECT versao, ativa, ressalva, sql_sha256 FROM regra").fetchall() == [
        (1, 1, "Outra ressalva", continuacao.sha256)
    ]


def test_ajustar_pesos_refaz_as_notas_e_mantem_a_revisao(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    sql = REGRA.sql.replace("-- gravidade: 35", "-- gravidade: 20").replace(
        "cnpj_igual: 60", "cnpj_igual: 50"
    )
    ajustada = cruzar.ArquivoDeRegra(
        **{**REGRA.__dict__, "sql": sql, "gravidade": 20, "pesos": REGRA.pesos | {"cnpj_igual": 50}}
    )
    assert cruzar.cruzar(cruzamento.motor, ajustada, "0000000").novos == 0
    assert cruzamento.confiancas() == [85]
    assert cruzamento.sql.execute("SELECT versao, ativa, gravidade FROM regra").fetchall() == [(1, 1, 20)]


@pytest.mark.parametrize("codigo", REGRAS)
def test_toda_regra_explica_cada_ponto(codigo):
    """Um fator sem peso faria a tarefa falhar só quando ele aparecesse."""
    regra = REGRAS[codigo]
    assert 0 < regra.gravidade <= GRAVIDADE_MAXIMA
    assert len(regra.fundamento) > 20 and len(regra.ressalva) > 20
    for fator in regra.pesos:
        assert regra.confianca(f'[["{fator}", "motivo"]]').parcelas[0] == (regra.pesos[fator], "motivo")


def test_regra_sem_gravidade_ou_peso_e_recusada(tmp_path):
    texto = "-- titulo: x\n-- fundamento: x\n-- ressalva: x\n"
    for falta in ("-- gravidade: 10\n", "-- peso a: 1\n", "-- gravidade: 99\n-- peso a: 1\n"):
        (tmp_path / "r.sql").write_text(texto + falta)
        with pytest.raises(ValueError, match="gravidade"):
            cruzar.carregar(tmp_path)


def test_regra_espera_os_dados_da_propria_cidade(cruzamento):
    def faltam(ibge, regra=REGRA):
        return cruzar.dados_que_faltam(cruzamento.motor, regra, ibge)

    assert faltam("0000000") == ["CEIS", "CNEP", "contratos"]
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    assert faltam("0000000") == ["CNEP"]
    assert faltam("1111111") == ["CNEP", "contratos"]


def test_regra_pode_dizer_de_que_dados_precisa(cruzamento, tmp_path, monkeypatch):
    texto = "-- titulo: t\n-- fundamento: f\n-- ressalva: r\n-- gravidade: 1\n-- peso a: 1\n"
    (tmp_path / "nova.sql").write_text(texto + "-- precisa: contratos, receita\n")
    (regra,) = cruzar.carregar(tmp_path)
    monkeypatch.setattr(cruzar, "RECEITA", tmp_path)
    assert cruzar.dados_que_faltam(cruzamento.motor, regra, "0000000") == ["contratos", "receita"]
    (tmp_path / "cnpj-2026-12-1.duckdb").touch()
    (tmp_path / "atual.txt").write_text("cnpj-2026-12-1.duckdb")
    assert cruzar.dados_que_faltam(cruzamento.motor, regra, "0000000") == ["contratos"]


def test_executar_uma_cidade_nao_mexe_nos_casos_de_outra(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    cruzamento.cruzar(contrato())
    outra = replace(PREFEITURA, ibge="1111111", nome="Outra")
    coleta_id = carga.baixar_conjunto(cruzamento.motor, outra, "contratos", "2026", cruzamento.pasta)
    carga.gravar_conjunto(cruzamento.motor, outra, coleta_id, cruzamento.pasta)
    r = cruzar.cruzar(cruzamento.motor, REGRA, outra.ibge)
    assert (r.achados, r.novos) == (1, 1)
    with Session(cruzamento.motor) as sessao:
        assert {caso.prefeitura.ibge for caso in casos.listar(sessao)} == {"0000000", "1111111"}


def test_relato_da_regra_traz_o_link_de_cada_fonte(cruzamento):
    cruzamento.coletar_sancoes(sancao())
    texto = "\n".join(cruzar.relatar(cruzamento.motor, cruzamento.cruzar(contrato())))
    assert "1 indícios a verificar, 1 novos" in texto
    assert "https://exemplo.invalid/contrato/1" in texto
