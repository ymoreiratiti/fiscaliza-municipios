"""Do PDF do contrato ao tipo de contratação no banco."""

import io
import json
import zipfile

import pytest
from conftest import PREFEITURA, contrato
from portais.pdf import contrato_em_pdf

from fiscaliza import carga
from fiscaliza.coletores import abaco, licitacon
from fiscaliza.coletores.registro import Registro

PREGAO = contrato_em_pdf("objeto do Processo n.º 1, Edital n.º 7/2026, na modalidade PREGÃO ELETRÔNICO")
SEM_TIPO = contrato_em_pdf("objeto do Processo n.º 2")


def com_anexo(chave, anexo="10", **outros):
    registro = contrato(chave, numero=f"000{chave}/2026", **outros)
    registro.original["detalhe"] = {"anexos": [["1", "TDF"], [anexo, "CONTRATO 1/2026"]] if anexo else []}
    return registro


@pytest.fixture
def pdfs(cruzamento, monkeypatch):
    """Os PDFs no portal, pelo código do anexo. Um que falta aqui está fora do ar."""
    no_portal = {}

    def baixar(url, anexo):
        cruzamento.pedidos.append(anexo)
        if anexo not in no_portal:
            raise ConnectionError("fora do ar")
        return no_portal[anexo]

    cruzamento.pedidos = []
    monkeypatch.setattr(abaco, "PAUSA_S", 0)
    monkeypatch.setattr(abaco, "baixar_anexo", baixar)
    return no_portal


def ler_pdfs(cruzamento):
    coleta_id = carga.baixar_pdfs(cruzamento.motor, PREFEITURA, cruzamento.pasta)
    return coleta_id and carga.gravar_pdfs(cruzamento.motor, coleta_id, cruzamento.pasta)


def tipos(cruzamento):
    return cruzamento.sql.execute(
        """SELECT c.chave_fonte, l.modalidade, l.numero, l.competitiva
        FROM contrato c LEFT JOIN licitacao l ON l.id = c.licitacao_id ORDER BY 1"""
    ).fetchall()


def test_liga_o_contrato_ao_tipo_e_nao_baixa_de_novo(cruzamento, pdfs):
    pdfs |= {"10": PREGAO, "20": SEM_TIPO}
    cruzamento.coletar_contratos(com_anexo("1"), com_anexo("2", "20"), com_anexo("3", None))
    resultado = ler_pdfs(cruzamento)
    assert (resultado.total, resultado.novos) == (2, 2)
    esperado = [("1", "Pregão eletrônico", "7/2026", 1), ("2", None, "", None), ("3", None, None, None)]
    assert tipos(cruzamento) == esperado
    assert ler_pdfs(cruzamento) is None and cruzamento.pedidos == ["10", "20"]

    # Uma coleta nova refaz as ligações e não perde o tipo.
    cruzamento.coletar_contratos(com_anexo("1"), com_anexo("2", "20"), com_anexo("3", None))
    assert tipos(cruzamento) == esperado and ler_pdfs(cruzamento) is None


def test_guarda_a_origem_com_trecho_e_link(cruzamento, pdfs):
    pdfs["10"] = PREGAO
    cruzamento.coletar_contratos(com_anexo("1"))
    ler_pdfs(cruzamento)
    original, url, caminho = cruzamento.sql.execute(
        """SELECT dados_json, url_fonte, caminho FROM registro_bruto r
        JOIN licitacao l ON l.registro_id = r.id JOIN arquivo_origem a ON a.id = r.arquivo_id"""
    ).fetchone()
    assert "Edital n.º 7/2026" in json.loads(original)["trecho"]
    assert url == "https://exemplo.invalid/contrato/1"
    assert caminho.startswith("prefeituras/0000000/contratos-pdf-coleta")
    with zipfile.ZipFile(io.BytesIO((cruzamento.pasta / caminho).read_bytes())) as pacote:
        assert pacote.read("1.pdf") == PREGAO


def test_anexo_trocado_e_lido_de_novo(cruzamento, pdfs):
    pdfs |= {"10": SEM_TIPO, "11": PREGAO}
    cruzamento.coletar_contratos(com_anexo("1"))
    ler_pdfs(cruzamento)
    trocado = com_anexo("1", "11")
    cruzamento.coletar_contratos(trocado)
    assert ler_pdfs(cruzamento).alterados == 1
    assert tipos(cruzamento) == [("1", "Pregão eletrônico", "7/2026", 1)]


def test_repetir_a_gravacao_nao_duplica(cruzamento, pdfs):
    pdfs["10"] = PREGAO
    cruzamento.coletar_contratos(com_anexo("1"))
    coleta_id = carga.baixar_pdfs(cruzamento.motor, PREFEITURA, cruzamento.pasta)
    resultados = [carga.gravar_pdfs(cruzamento.motor, coleta_id, cruzamento.pasta) for _ in range(2)]
    assert [(r.novos, r.alterados) for r in resultados] == [(1, 0), (0, 0)]


def test_pdf_fora_do_ar_nao_impede_os_outros(cruzamento, pdfs):
    pdfs["20"] = PREGAO
    cruzamento.coletar_contratos(com_anexo("1"), com_anexo("2", "20"))
    assert ler_pdfs(cruzamento).total == 1
    pdfs["10"] = PREGAO
    assert ler_pdfs(cruzamento).total == 1
    assert cruzamento.pedidos == ["10", "20", "10"]


def test_todos_fora_do_ar_e_falha(cruzamento, pdfs):
    cruzamento.coletar_contratos(com_anexo("1"))
    with pytest.raises(ConnectionError):
        ler_pdfs(cruzamento)


def test_o_tribunal_vale_mais_que_o_pdf(cruzamento, pdfs, monkeypatch):
    pdfs["10"] = PREGAO
    cruzamento.coletar_contratos(com_anexo("1"))
    ler_pdfs(cruzamento)
    do_tribunal = Registro(
        linha=1,
        original={"contratos": [["1", "2026", "12345678000195", ""]]},
        dados={
            "chave_fonte": "2026-PRE-7", "numero": "7/2026", "modalidade": "Pregão presencial",
            "competitiva": True, "participantes": [],
        },
        url_fonte="https://exemplo.invalid/licitacao/7",
    )  # fmt: skip
    monkeypatch.setattr(licitacon, "baixar", lambda orgao, caminho: caminho.write_text(""))
    monkeypatch.setattr(licitacon, "ler", lambda *_: [do_tribunal])
    motor, pasta = cruzamento.motor, cruzamento.pasta
    carga.gravar_licitacoes(
        motor, carga.baixar_licitacoes(motor, PREFEITURA, "1", "2025", "2026-12-21", pasta), pasta
    )
    assert tipos(cruzamento) == [("1", "Pregão presencial", "7/2026", 1)]
    # O PDF que o tribunal dispensou não é baixado de novo.
    assert ler_pdfs(cruzamento) is None


def test_provedor_sem_pdf_e_pulado(cruzamento, monkeypatch):
    monkeypatch.delattr(abaco, "baixar_anexo")
    cruzamento.coletar_contratos(com_anexo("1"))
    assert ler_pdfs(cruzamento) is None
