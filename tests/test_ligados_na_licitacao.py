"""Regra que procura empresas ligadas na mesma licitação. Todos os dados são inventados."""

import json
import re
import zipfile

import pytest
from conftest import PREFEITURA, REGRAS, contrato, estabelecimento, socio
from portais.licitacon import CPF, LINK, A, B, C, Dados
from sqlalchemy.orm import Session
from test_fornecedores_ligados import EMAIL, FONE
from test_painel import Navegador, enviar, revisar

from fiscaliza import carga, cruzar
from fiscaliza.coletores import licitacon
from painel import app, casos, dossie

REGRA = REGRAS["ligados-na-mesma-licitacao"]


@pytest.fixture
def disputa(cruzamento, monkeypatch):
    """Grava as licitações de `dados`, consulta a Receita e executa a regra."""
    dados = Dados()

    def baixar(orgao, destino):
        with zipfile.ZipFile(destino, "w") as juntos:
            for nome, pacote in licitacon.PACOTES.items():
                juntos.writestr(nome, dados.pacotes()[pacote])

    monkeypatch.setattr(licitacon, "baixar", baixar)

    def executar():
        coleta_id = carga.baixar_licitacoes(
            cruzamento.motor, PREFEITURA, "99999", "2025", "2026-12-21", cruzamento.pasta
        )
        carga.gravar_licitacoes(cruzamento.motor, coleta_id, cruzamento.pasta)
        cruzamento.consultar_receita()
        return cruzar.cruzar(cruzamento.motor, REGRA, PREFEITURA.ibge)

    dados.executar = executar
    cruzamento.carregar_receita(estabelecimento(A, **EMAIL), estabelecimento(B, **EMAIL), estabelecimento(C))
    return dados


def indicios(cruzamento):
    linhas = cruzamento.sql.execute(
        "SELECT chave, confianca, valor_centavos, resumo, confianca_json FROM indicio ORDER BY chave"
    ).fetchall()
    return [(chave, nota, valor, resumo, json.loads(conta)) for chave, nota, valor, resumo, conta in linhas]


def test_par_ligado_na_mesma_licitacao(disputa, cruzamento):
    disputa.licitacao("7", A, B, C)
    assert disputa.executar().achados == 1
    ((chave, nota, valor, resumo, _),) = indicios(cruzamento)
    assert (chave, nota, valor) == ("0000000|11111111|22222222|2026-PCE-7", 60, None)
    assert resumo == (
        "EMPRESA 1 e EMPRESA 2 participaram da mesma licitação (Pregão eletrônico 7/2026). No "
        "cadastro da Receita de 12/2026: mesmo e-mail dono@exemplo.invalid. Nenhuma aparece como vencedora."
    )
    assert disputa.executar().novos == 0


def test_ligadas_em_licitacoes_diferentes_nao_e_indicio(disputa):
    disputa.licitacao("7", A, C)
    disputa.licitacao("8", B, C)
    assert disputa.executar().achados == 0


@pytest.mark.parametrize("modalidade", ["CPC", "PRI", "PRD", "XYZ"])
def test_sem_disputa_nao_e_indicio(disputa, modalidade):
    disputa.licitacao("7", A, B, modalidade=modalidade)
    assert disputa.executar().achados == 0


@pytest.mark.parametrize(
    ("de_a", "de_b", "nota", "motivo"),
    [
        ("1", "1", 60, "as duas têm proposta registrada para lote 1"),
        ("1", "2", 30, "lotes diferentes"),
        ("1", None, 40, "não traz as propostas das duas"),
    ],
)
def test_mesmo_lote_vale_mais(disputa, cruzamento, de_a, de_b, nota, motivo):
    chave = disputa.licitacao("7", A, B, nivel="L")
    for documento, lote in ((A, de_a), (B, de_b)):
        if lote:
            disputa.proposta(chave, documento, lote, "100")
    disputa.executar()
    ((_, confianca, _, _, conta),) = indicios(cruzamento)
    assert confianca == nota
    assert motivo in conta[-1][1]


def test_valor_e_o_que_o_par_venceu(disputa, cruzamento):
    chave = disputa.licitacao("7", A, B, C, nivel="L")
    disputa.proposta(chave, B, "1", "120")
    disputa.vencedor(chave, A, "1", "100")
    disputa.vencedor(chave, C, "2", "5000")
    disputa.executar()
    ((_, _, valor, resumo, _),) = indicios(cruzamento)
    assert (valor, resumo.endswith("EMPRESA 1 venceu.")) == (10000, True)


@pytest.mark.parametrize(
    ("socios", "nota", "texto"),
    [
        ([socio(A), socio(B)], 60, "mesmo sócio, MARIA EXEMPLO ZYWIEC (CPF ***456789**), "),
        ([socio(A), socio(B, qualificacao="05")], 40, "mesma pessoa, MARIA EXEMPLO ZYWIEC"),
        (
            [socio(A, nome="EMPRESA 2", documento=B[:8], qualificacao="22")],
            70,
            "EMPRESA 2 faz parte de EMPRESA 1",
        ),
        ([socio(A), socio(B, documento="***111222**")], None, None),  # homônimo
        ([socio(A, documento="***000000**"), socio(B, documento="***000000**")], None, None),
        ([socio(A), socio(C)], None, None),  # C não participou
    ],
)
def test_socio_em_comum_liga_sem_contato_igual(disputa, cruzamento, socios, nota, texto):
    cruzamento.carregar_receita(*map(estabelecimento, (A, B, C)), socios=socios)
    disputa.licitacao("7", A, B, nivel="L")
    disputa.executar()
    linhas = indicios(cruzamento)
    assert [linha[1] for linha in linhas] == ([nota] if nota else [])
    assert not nota or texto in linhas[0][3]


def test_socio_soma_com_contato_e_lote(disputa, cruzamento):
    cruzamento.carregar_receita(
        estabelecimento(A, **FONE), estabelecimento(B, **FONE), socios=[socio(A), socio(B)]
    )
    chave = disputa.licitacao("7", A, B, nivel="L")
    for documento in (A, B):
        disputa.proposta(chave, documento, "1", "100")
    disputa.executar()
    ((_, nota, _, resumo, conta),) = indicios(cruzamento)
    assert nota == 100 and [pontos for pontos, _ in conta[:3]] == [60, 30, 20]
    assert resumo.index("mesmo sócio") < resumo.index("mesmo telefone")


def test_sobrenome_raro_so_reforca(disputa, cruzamento):
    parentes = [socio(A), socio(B, nome="JOSE ZYWIEC", documento="***111222**")]
    disputa.licitacao("7", A, B, nivel="L")
    cruzamento.carregar_receita(estabelecimento(A), estabelecimento(B), socios=parentes)
    assert disputa.executar().achados == 0
    cruzamento.carregar_receita(
        estabelecimento(A, **FONE), estabelecimento(B, **FONE), socios=parentes, mes="2027-01"
    )
    disputa.executar()
    ((_, nota, _, resumo, _),) = indicios(cruzamento)
    assert nota == 40 and "ZYWIEC" not in resumo


def test_matriz_e_filial_sao_a_mesma_empresa(disputa, cruzamento):
    filial = A[:8] + "000202"
    cruzamento.carregar_receita(estabelecimento(A, **EMAIL), estabelecimento(filial, **EMAIL))
    disputa.licitacao("7", A, filial)
    assert disputa.executar().achados == 0


def test_quem_nao_esta_na_receita_nao_e_avaliado(disputa):
    disputa.licitacao("7", A, CPF, "99999999000199")
    assert disputa.executar().nao_avaliados == 2


def test_caso_mostra_as_duas_empresas_a_licitacao_e_o_contrato(disputa, cruzamento):
    cruzamento.carregar_receita(estabelecimento(A, **EMAIL | FONE), estabelecimento(B, **EMAIL | FONE))
    cruzamento.coletar_contratos(contrato("1", documento=A, numero="0012/2026", valor=999))
    chave = disputa.licitacao("7", A, B, nivel="L")
    disputa.vencedor(chave, A, "1", "100")
    disputa.contrato(chave, A, "12")
    disputa.licitacao("8", A, B)
    disputa.executar()
    with Session(cruzamento.motor) as sessao:
        (caso,) = casos.listar(sessao)
        assert [p.documento for p in caso.fornecedores] == [A, B]
        assert [x.numero for x in caso.licitacoes] == ["7/2026", "8/2026"]
        assert [c.numero for c in caso.contratos] == ["0012/2026"]
        assert caso.valor_centavos == 10000  # o que venceu, e não também o contrato
        assert (10, "valor do que venceram: R$ 100,00") in caso.relevancia.parcelas
        fontes = {registro.url_fonte for registro, _ in caso.fontes}
        assert {f"{LINK}7", f"{LINK}8", "https://exemplo.invalid/contrato/1"} < fontes


def test_painel_e_dossie_mostram_a_licitacao(disputa, cruzamento, tmp_path, monkeypatch):
    monkeypatch.setattr(dossie, "sync_playwright", Navegador)
    monkeypatch.setattr(dossie, "fotografar", lambda navegador, urls: {u: {"imagem": None} for u in urls})
    monkeypatch.setattr(dossie, "_pdf", lambda navegador, html: html.encode())
    disputa.licitacao("7", A, B, C)
    disputa.executar()
    cliente = app.criar(cruzamento.motor, tmp_path).test_client()
    cliente.caso = re.search(r'href="(/caso/[^"]+)"', cliente.get("/").text)[1]
    texto = cliente.get(cliente.caso).text
    assert "participaram de 1 licitação" in texto and "<li>EMPRESA 3; 33333333000103; global</li>" in texto
    revisar(cliente, *re.findall(r'name="indicio" value="(\d+)"', texto))
    enviar(cliente, cliente.caso + "/dossie")
    pdf = cliente.get("/dossie/1.pdf").text
    assert "participaram de 1 licitação da prefeitura" in pdf and f'href="{LINK}7"' in pdf
    assert "<h2>Contratos</h2>" not in pdf and "Peço que o tribunal verifique" in pdf
