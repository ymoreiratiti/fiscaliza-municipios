"""O que todo conector de prefeitura precisa garantir, seja qual for o provedor.

Cada teste roda uma vez por provedor, contra um portal simulado com a mesma cidade inventada. Assim, um
conector novo, ou uma mudança num que já existe, só passa se continuar entregando os mesmos dados às regras.
"""

import inspect
import json
from datetime import date

import pytest
from portais import PORTAIS
from portais.cidade import CONTRATOS_DE_2026, CPF, SERVIDORES_DE_NOVEMBRO, Contrato

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga, prefeituras, tipo_no_pdf
from fiscaliza.coletores import COLETORES
from fiscaliza.coletores.registro import LayoutInesperado

ESPERADO = {"contratos": ("2026", CONTRATOS_DE_2026), "servidores": ("2026-11", SERVIDORES_DE_NOVEMBRO)}
CASOS = [(provedor, conjunto) for provedor, c in COLETORES.items() for conjunto in c.CONJUNTOS]


@pytest.fixture
def portal(provedor, monkeypatch):
    monkeypatch.setattr(COLETORES[provedor], "PAUSA_S", 0)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)  # o portal simulado está nesta máquina
    with PORTAIS[provedor]() as portal:
        yield portal


def coletar(portal, conjunto, pasta, periodo=None, conhecidos=None):
    coletor = COLETORES[portal.prefeitura.provedor]
    periodo, conhecidos = periodo or ESPERADO[conjunto][0], conhecidos or {}
    arquivo = pasta / f"coleta{coletor.EXTENSAO[conjunto]}"
    coletor.baixar(portal.prefeitura, conjunto, periodo, arquivo, conhecidos)
    return list(coletor.ler(portal.prefeitura, conjunto, periodo, arquivo, conhecidos))


def test_todo_provedor_tem_portal_simulado_cadastro_e_dag():
    assert set(COLETORES) == set(PORTAIS) == set(cadastro.PROVEDORES)
    assert all(hasattr(prefeituras, f"prefeitura_{provedor}") for provedor in COLETORES)


@pytest.mark.parametrize("provedor", COLETORES)
def test_conector_oferece_as_funcoes_combinadas(provedor):
    coletor = COLETORES[provedor]
    assert set(coletor.CONJUNTOS) == set(coletor.EXTENSAO) <= set(ESPERADO)
    assert {"contratos": "ano", "servidores": "mes"}.items() >= coletor.CONJUNTOS.items()
    funcoes = {
        "ultimo_periodo": ["prefeitura", "conjunto", "hoje"],
        "baixar": ["prefeitura", "conjunto", "periodo", "destino", "conhecidos"],
        "ler": ["prefeitura", "conjunto", "periodo", "caminho", "conhecidos"],
    }
    for nome, parametros in funcoes.items():
        assert list(inspect.signature(getattr(coletor, nome)).parameters) == parametros
    assert hasattr(coletor, "anexo_do_contrato") == hasattr(coletor, "baixar_anexo")


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_acha_o_ultimo_periodo_publicado(portal, conjunto):
    coletor = COLETORES[portal.prefeitura.provedor]
    assert coletor.ultimo_periodo(portal.prefeitura, conjunto, date(2026, 12, 26)) == ESPERADO[conjunto][0]


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_entrega_os_dados_padronizados(portal, conjunto, tmp_path):
    assert [r.dados for r in coletar(portal, conjunto, tmp_path)] == ESPERADO[conjunto][1]


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_todo_registro_tem_fonte_e_nenhum_cpf_inteiro(portal, conjunto, tmp_path):
    registros = coletar(portal, conjunto, tmp_path)
    assert len({r.linha for r in registros}) == len(registros)
    for r in registros:
        assert r.url_fonte.startswith(portal.prefeitura.url_base)
        assert CPF not in json.dumps([r.original, r.dados, r.url_fonte, r.consulta], ensure_ascii=False)


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_periodo_pedido_e_o_que_vem(portal, conjunto, tmp_path):
    periodo = {"contratos": "2025", "servidores": "2026-10"}[conjunto]
    assert len(coletar(portal, conjunto, tmp_path, periodo)) == 1


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_formato_desconhecido_interrompe(portal, conjunto, tmp_path):
    portal.layout_mudou = True
    with pytest.raises(LayoutInesperado):
        coletar(portal, conjunto, tmp_path)


@pytest.mark.parametrize("provedor", COLETORES)
def test_so_abre_a_pagina_do_que_mudou(portal, tmp_path):
    conhecidos = {r.dados["chave_fonte"]: r.original for r in coletar(portal, "contratos", tmp_path)}
    assert portal.paginas_abertas == ["6", "7", "8", "9"]

    portal.paginas_abertas.clear()
    registros = coletar(portal, "contratos", tmp_path, conhecidos=conhecidos)
    assert ([r.dados for r in registros], portal.paginas_abertas) == (CONTRATOS_DE_2026, [])

    portal.dados.contratos[0].centavos += 1
    portal.dados.contratos.append(Contrato("10", 5, 2026))
    coletar(portal, "contratos", tmp_path, conhecidos=conhecidos)
    assert portal.paginas_abertas == ["6", "10"]


@pytest.mark.parametrize("provedor", [p for p, c in COLETORES.items() if hasattr(c, "baixar_anexo")])
def test_baixa_o_pdf_do_contrato(portal, tmp_path):
    coletor = COLETORES[portal.prefeitura.provedor]
    registro = coletar(portal, "contratos", tmp_path)[1]
    anexo = coletor.anexo_do_contrato(registro.original)
    pdf = coletor.baixar_anexo(registro.url_fonte, anexo)
    assert pdf.startswith(b"%PDF") and tipo_no_pdf.ler(pdf).modalidade == "Pregão eletrônico"
    with pytest.raises(LayoutInesperado):
        coletor.baixar_anexo(registro.url_fonte, "código que não existe")


@pytest.mark.parametrize(("provedor", "conjunto"), CASOS)
def test_vai_do_portal_ao_banco_sem_duplicar(portal, conjunto, tmp_path):
    motor = bd.abrir(tmp_path / "t.db")
    periodo, esperado = ESPERADO[conjunto]
    novos = []
    for _ in range(2):
        coleta_id = carga.baixar_conjunto(motor, portal.prefeitura, conjunto, periodo, tmp_path)
        resultado = carga.gravar_conjunto(motor, portal.prefeitura, coleta_id, tmp_path)
        assert (resultado.total, resultado.alterados, resultado.sumidos) == (len(esperado), 0, 0)
        novos.append(resultado.novos)
    assert novos == [len(esperado), 0]
    motor.dispose()
