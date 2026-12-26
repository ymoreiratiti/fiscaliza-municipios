import re

import pytest
from conftest import contrato, estabelecimento, sancao
from sqlalchemy.orm import Session

from fiscaliza import banco as bd
from fiscaliza.formatos import campos, documento, reais
from painel import app, casos, dossie

ORIGEM = {"Origin": "http://localhost"}


class Navegador:
    """Fica no lugar do Chromium. O "PDF" é o HTML do dossiê."""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    @property
    def chromium(self):
        return self

    def launch(self):
        return self

    def close(self):
        pass


@pytest.fixture
def cliente(cruzamento, tmp_path, monkeypatch):
    cruzamento.coletar_sancoes(sancao("77"))
    cruzamento.cruzar(contrato("1"), contrato("2", numero="0002/2026"))
    monkeypatch.setattr(dossie, "sync_playwright", Navegador)
    monkeypatch.setattr(dossie, "fotografar", lambda navegador, urls: {u: {"imagem": None} for u in urls})
    monkeypatch.setattr(dossie, "_pdf", lambda navegador, html: html.encode())
    cliente = app.criar(cruzamento.motor, tmp_path).test_client()
    cliente.caso = re.search(r'href="(/caso/[^"]+)"', cliente.get("/").text)[1]
    cliente.indicios = re.findall(r'name="indicio" value="(\d+)"', cliente.get(cliente.caso).text)
    return cliente


def enviar(cliente, rota, **dados):
    return cliente.post(rota, data=dados, headers=ORIGEM, follow_redirects=True)


def revisar(cliente, *indicios, decisao="aprovado", motivo="Conferi as fontes"):
    return enviar(cliente, cliente.caso + "/revisao", indicio=list(indicios), decisao=decisao, motivo=motivo)


def test_caso_mostra_soma_e_links_das_fontes(cliente):
    texto = cliente.get(cliente.caso).text
    assert "2 contratos, R$ 20,00 somados" in texto
    assert 'href="https://exemplo.invalid/contrato/1"' in texto
    assert 'href="https://portaldatransparencia.gov.br/sancoes/consulta/77"' in texto


def test_caso_e_dossie_mostram_o_tipo_de_contratacao(cliente, cruzamento):
    cruzamento.sql.execute(
        """INSERT INTO licitacao (id, prefeitura_ibge, fonte_id, numero, modalidade, amparo, registro_id)
        SELECT 1, prefeitura_ibge, fonte_id, '7/2026', 'Credenciamento', 'Lei 14.133/2021, art. 79, I',
        registro_id
        FROM contrato WHERE numero = '0001/2026'"""
    )
    cruzamento.sql.execute("UPDATE contrato SET licitacao_id = 1 WHERE numero = '0001/2026'")
    cruzamento.sql.commit()
    revisar(cliente, *cliente.indicios)
    enviar(cliente, cliente.caso + "/dossie")
    for texto in (cliente.get(cliente.caso).text, cliente.get("/dossie/1.pdf").text):
        assert texto.count("Credenciamento 7/2026") == 1 and "Lei 14.133/2021, art. 79, I" in texto
        assert texto.count("<td>não informado</td>") >= 1, "o outro contrato não tem licitação ligada"


def test_dossie_traz_so_o_que_foi_aprovado(cliente, cruzamento):
    rota = cliente.caso + "/dossie"
    assert "Aprove ao menos um" in enviar(cliente, rota).text
    revisar(cliente, cliente.indicios[0])
    revisar(cliente, cliente.indicios[1], decisao="descartado")
    texto = enviar(cliente, rota).text
    assert "Dossiê gerado" in texto and "não abriram: 1." in texto
    pdf = cliente.get("/dossie/1.pdf").text
    assert "0001/2026" in pdf and "0002/2026" not in pdf
    assert "R$ 10,00" in pdf and "https://portaldatransparencia.gov.br/sancoes/consulta/77" in pdf
    assert "não afirma que houve irregularidade" in pdf
    assert cruzamento.sql.execute("SELECT count(*) FROM dossie_indicio").fetchone() == (1,)


def test_caso_e_dossie_mostram_onde_a_punicao_vale(cliente, cruzamento):
    campos = {
        "CATEGORIA DA SANÇÃO": "Suspensão",
        "ABRAGÊNCIA DA SANÇÃO": "No órgão sancionador",
        "FUNDAMENTAÇÃO LEGAL": "LEI 8666 - ART. 87, III - PELA INEXECUÇÃO",
        "DATA INÍCIO SANÇÃO": "01/02/2024",
        "OBSERVAÇÕES": "Suspensa por 4 anos. Sócio com CPF 123.456.789-09",
    }
    cruzamento.coletar_sancoes(sancao("77", **campos), data="2026-12-08")
    cruzamento.cruzar(contrato("1"), contrato("2", numero="0002/2026", inicio="2026-01-15"))
    texto = cliente.get(cliente.caso).text
    assert "“No órgão sancionador”: vale só para o órgão que puniu" in texto
    assert "Lei 8.666, art. 87, III" in texto and "REsp 2.211.999" in texto
    assert "Suspensa por 4 anos. Sócio com CPF ***.456.789-**" in texto
    assert "até 2 anos, que acabariam em 01/02/2026" in texto
    assert "Começaram depois dessa data: 0001/2026." in texto

    revisar(cliente, *cliente.indicios)
    enviar(cliente, cliente.caso + "/dossie")
    pdf = cliente.get("/dossie/1.pdf").text
    assert "vale só para o órgão que puniu" in pdf and "passa do máximo da base legal" in pdf


def test_revisao_exige_motivo_e_vale_a_mais_recente(cliente):
    assert "Escreva o que você conferiu" in revisar(cliente, cliente.indicios[0], motivo=" ").text
    revisar(cliente, cliente.indicios[0])
    revisar(cliente, cliente.indicios[0], decisao="descartado")
    assert "Aprove ao menos um indício para gerar" in cliente.get(cliente.caso).text
    assert revisar(cliente, "999").status_code == 400


def test_nova_coleta_e_novo_cruzamento_mantem_a_revisao(cliente, cruzamento):
    revisar(cliente, *cliente.indicios, motivo="Conferi e guardei")
    antes = cliente.get(cliente.caso).text
    assert "Conferi e guardei" in antes
    cruzamento.cruzar(contrato("1"), contrato("2", numero="0002/2026"))
    assert cliente.get(cliente.caso).text.count("Conferi e guardei") == antes.count("Conferi e guardei")


def test_registro_de_envio_e_resposta(cliente, cruzamento):
    revisar(cliente, *cliente.indicios)
    enviar(cliente, cliente.caso + "/dossie")

    def registrar(**outros):
        campos = {"orgao": "TCE", "enviado_em": "2026-12-20", "protocolo": "123"} | outros
        return enviar(cliente, "/dossie/1/envio", **campos).text

    assert "protocolo 123" in registrar()
    assert "não pode ser anterior" in registrar(respondido_em="2026-12-19")
    assert "Respondido em 22/12/2026" in registrar(respondido_em="2026-12-22", resposta="Arquivado")
    assert cruzamento.sql.execute("SELECT resposta FROM envio").fetchall() == [("Arquivado",)]


def test_outro_site_nao_le_nem_altera_o_painel(cliente):
    assert cliente.get("/", headers={"Host": "outro-site.example"}).status_code == 400
    dados = {"indicio": cliente.indicios, "decisao": "aprovado", "motivo": "x"}
    for origem in ({}, {"Origin": "https://outro-site.example"}):
        assert cliente.post(cliente.caso + "/revisao", data=dados, headers=origem).status_code == 403


def test_painel_espera_o_airflow_preparar_o_banco(tmp_path):
    cliente = app.criar(bd.criar_motor(tmp_path / "novo.db"), tmp_path).test_client()
    assert (cliente.get("/").status_code, (tmp_path / "novo.db").exists()) == (503, False)
    bd.abrir(tmp_path / "novo.db")
    assert cliente.get("/").status_code == 200


def test_na_rede_o_painel_pede_o_login_do_airflow(cruzamento, tmp_path):
    senhas = tmp_path / "senha.json"
    cliente = app.criar(cruzamento.motor, tmp_path, senhas).test_client()
    rede = {"Host": "192.0.2.10:8000"}
    propria = rede | {"Origin": "http://192.0.2.10:8000"}
    assert cliente.get("/", headers=rede, auth=("admin", "")).status_code == 503

    senhas.write_text('{"admin": "certa"}')
    for errada in (None, ("admin", ""), ("admin", "outra"), ("outro", "certa"), ("", "")):
        assert cliente.get("/", headers=rede, auth=errada).status_code == 401
        assert cliente.post("/dossie/1/envio", headers=propria, auth=errada).status_code == 401
    assert cliente.get("/static/estilo.css", headers=rede).status_code == 401
    assert cliente.get("/", headers=rede, auth=("admin", "certa")).status_code == 200
    outro = rede | {"Origin": "http://outro-site.example"}
    assert cliente.post("/dossie/1/envio", headers=outro, auth=("admin", "certa")).status_code == 403


def test_pagina_de_pessoa_fisica_nao_e_fotografada(cruzamento):
    pessoa = {"CPF OU CNPJ DO SANCIONADO": "12345678909", "NOME DO SANCIONADO": "PADARIA SAO JOSE LTDA"}
    cruzamento.coletar_sancoes(sancao(**pessoa))
    cruzamento.cruzar(contrato(documento="12345678909"))
    with Session(cruzamento.motor) as sessao:
        (caso,) = casos.listar(sessao)
        assert dossie._paginas(caso) == []


A, B, C = "12345678000195", "22222222000102", "33333333000103"


@pytest.fixture
def ligados(cliente, cruzamento):
    """A padaria punida divide o e-mail com a empresa B, e B divide o telefone com C."""
    cruzamento.carregar_receita(
        estabelecimento(A, email="dono@exemplo.invalid"),
        estabelecimento(B, email="dono@exemplo.invalid", telefone1="34567890"),
        estabelecimento(C, telefone1="34567890"),
    )
    cruzamento.ligar(
        contrato("1"),
        contrato("2", numero="0002/2026"),
        contrato("3", numero="0003/2026", documento=B, nome="EMPRESA B", valor=600_000_00),
        contrato("4", numero="0004/2026", documento=C, nome="EMPRESA C"),
    )
    cliente.casos = re.findall(r'href="(/caso/[^"]+)"', cliente.get("/").text)
    return cliente


def notas(motor):
    with Session(motor) as sessao:
        return [(c.nome, c.confianca.valor, c.relevancia.valor) for c in casos.listar(sessao)]


def test_casos_altos_nas_duas_notas_ficam_no_topo(ligados, cruzamento):
    assert notas(cruzamento.motor) == [
        ("Padaria São José LTDA", 95, 60),  # 35 da regra, 10 do valor e 15 porque a outra regra também aponta
        ("Padaria São José LTDA e EMPRESA B", 40, 65),
        ("EMPRESA B e EMPRESA C", 30, 50),
    ]


def test_descartar_tira_o_peso_nos_outros_casos_e_manda_para_o_fim(ligados, cruzamento):
    revisar(ligados, *ligados.indicios, decisao="descartado")
    assert notas(cruzamento.motor) == [
        ("Padaria São José LTDA e EMPRESA B", 40, 50),
        ("EMPRESA B e EMPRESA C", 30, 50),
        ("Padaria São José LTDA", 95, 60),
    ]


def test_caso_mostra_de_onde_veio_cada_nota(ligados):
    texto = re.sub(r"<[^>]+>|\s+", " ", ligados.get(ligados.casos[1]).text)
    texto = re.sub(" +", " ", texto)
    assert "Confiança 40, média +40 mesmo e-mail dono@exemplo.invalid. Empresas ativas" in texto
    assert "Relevância 65, média +15 gravidade" in texto
    assert "+35 valor dos contratos: R$ 600.020,00 +15 outra regra também aponta" in texto


def test_dossie_de_fornecedores_ligados_traz_os_dois_e_nao_traz_notas(ligados):
    ligados.caso = ligados.casos[1]
    indicios = re.findall(r'name="indicio" value="(\d+)"', ligados.get(ligados.caso).text)
    revisar(ligados, *indicios)
    enviar(ligados, ligados.caso + "/dossie")
    pdf = ligados.get("/dossie/1.pdf").text
    assert "Padaria São José LTDA (CNPJ 12.345.678/0001-95) e EMPRESA B (CNPJ 22.222.222/0001-02) que" in pdf
    assert "0003/2026" in pdf and "0004/2026" not in pdf
    assert f"Cnpjreva_Solicitacao.asp?cnpj={B}" in pdf
    assert "onfiança" not in pdf and "elevância" not in pdf
    assert pdf.count("<h3><a") == 2, "um cadastro da Receita por empresa"


def test_formatos():
    assert reais(1610000) == "R$ 16.100,00"
    assert reais(0) == reais(None) == "não informado"
    assert documento("12345678000195") == "12.345.678/0001-95"
    assert documento("***.456.789-**") == "***.456.789-**"
    assert campos({"a": {"b": "1", "c": ""}, "d": [["x", "y"], "z"]}) == [("a / b", "1"), ("d", "x; y\nz")]
