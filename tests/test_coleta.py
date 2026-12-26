import html
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
import xlwt

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga
from fiscaliza import normalizar as n
from fiscaliza.coletores import abaco
from fiscaliza.coletores.registro import LayoutInesperado

SERVIDOR = ["Pessoa Fictícia", "Analista", "Carreira", "Fazenda", 100.1, 200.2, 1.0, 2.0, 150.3, 0.0]
PREFEITURA = cadastro.Prefeitura(
    "teste", "0000000", "Teste", "RS", "0", "abaco", "https://exemplo.invalid/t/",
    {"contratos": "wmcontratos", "servidores": "wmservidores?0"},
)  # fmt: skip


def contrato(id_="6", numero="0001/2026", documento="12345678000195", **outros):
    return {
        "id": id_, "codigo": "001", "numero": numero, "inicio": "03/02/2026", "fim": "31/12/2026",
        "credor": "Padaria São José LTDA", "objeto": "PÃES", "valor": "1.234,56", "situacao": "Ativo",
        "documento": documento, **outros,
    }  # fmt: skip


def planilha(colunas, linhas) -> bytes:
    livro = xlwt.Workbook()
    folha = livro.add_sheet("Sheet0")
    for i, linha in enumerate([colunas, [""] * len(colunas), *linhas]):
        for j, valor in enumerate(linha):
            folha.write(i, j, valor)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def pagina_detalhe(c) -> str:
    campos = {
        "CONTRATONMRANO": c["numero"],
        "CONTRATOFORNECEDORCNPJ": c["documento"],
        "CONTRATOFORNECEDORNOME": c["credor"],
    }
    spans = "".join(f'<span id="span_v{k}">{html.escape(v)}</span>' for k, v in campos.items())
    anexos = html.escape(json.dumps([["9", "CONTRATO", "/PublicTempStorage/1.pdf"]]))
    return f'{spans}<input type="hidden" name="GridanexoContainerDataV" value=\'{anexos}\'/>'


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    """Banco vazio e um portal simulado: `portal[conjunto]` é o conteúdo da próxima coleta."""
    portal = {}

    def baixar(prefeitura, conjunto, periodo, destino, conhecidos):
        if conjunto == "servidores":
            destino.write_bytes(planilha(abaco.COLUNAS[conjunto], portal[conjunto]))
            return
        contratos = portal[conjunto]
        linhas = [
            [c["numero"], c["inicio"], c["fim"], c["credor"], c["objeto"] + " (completo)",
             n.centavos(c["valor"]) / 100, c["situacao"]]
            for c in portal.get("planilha", contratos)
        ]  # fmt: skip
        lista = [{k: v for k, v in c.items() if k != "documento"} for c in contratos]
        rodape = [["", *[""] * 6], [f"Ano: {periodo}", *[""] * 6]]
        arquivo = planilha(portal.get("colunas", abaco.COLUNAS[conjunto]), linhas + rodape)
        portal["abertos"] = []
        with zipfile.ZipFile(destino, "w") as pacote:
            pacote.writestr("lista.json", json.dumps(lista))
            pacote.writestr("planilha.xls", arquivo)
            for item in abaco._novos_ou_alterados(lista, arquivo, conhecidos):
                portal["abertos"].append(item["id"])
                c = next(c for c in contratos if c["id"] == item["id"])
                pacote.writestr(f"{c['id']}.html", pagina_detalhe(c))

    monkeypatch.setattr(abaco, "baixar", baixar)
    motor = bd.abrir(tmp_path / "t.db")
    # Os testes conferem o banco por fora do ORM.
    banco = sqlite3.connect(tmp_path / "t.db")
    banco.row_factory = sqlite3.Row
    yield (
        banco,
        portal,
        lambda conjunto, periodo="2026", completo=False: carga.coletar(
            motor, PREFEITURA, conjunto, periodo, tmp_path, completo
        ),
    )
    banco.close()
    motor.dispose()


def test_contrato_padronizado_com_cnpj_e_link_da_fonte(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato(numero="000001/2026")]
    assert coletar("contratos").total == 1
    c = banco.execute(
        "SELECT c.*, p.tipo, p.documento, r.url_fonte, r.dados_json FROM contrato c"
        " JOIN pessoa p ON p.id = c.fornecedor_id JOIN registro_bruto r ON r.id = c.registro_id"
    ).fetchone()
    assert (c["numero"], c["inicio"], c["fim"]) == ("0001/2026", "2026-02-03", "2026-12-31")
    assert (c["valor_centavos"], c["objeto"]) == (123456, "PÃES (completo)")
    assert (c["tipo"], c["documento"]) == ("PJ", "12345678000195")
    assert c["url_fonte"] == "https://exemplo.invalid/t/wpinfocontrato?001,6"
    assert "PublicTempStorage" not in c["dados_json"]


def test_original_fica_na_pasta_do_codigo_do_ibge(ambiente, tmp_path):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato()]
    coletar("contratos")
    caminho = banco.execute("SELECT caminho FROM arquivo_origem").fetchone()[0]
    assert caminho == f"{PREFEITURA.ibge}/contratos-2026-coleta1.zip"
    assert (tmp_path / caminho).exists()


def test_nova_coleta_traz_so_o_que_mudou_e_guarda_a_versao_anterior(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato("6"), contrato("7", "0002/2026"), contrato("8", "0003/2026")]
    assert coletar("contratos").novos == 3
    assert portal["abertos"] == ["6", "7", "8"]

    portal["contratos"] = [
        contrato("6"),
        contrato("7", "0002/2026", valor="2.000,00"),
        contrato("9", "0004/2026"),
    ]
    r = coletar("contratos")
    assert (r.total, r.novos, r.alterados, r.sumidos) == (3, 1, 1, 1)
    assert portal["abertos"] == ["7", "9"]
    versoes = banco.execute(
        "SELECT json_extract(r.dados_json, '$.lista.valor') FROM contrato_versao v"
        " JOIN contrato c ON c.id = v.contrato_id JOIN registro_bruto r ON r.id = v.registro_id"
        " WHERE c.chave_fonte = '7' ORDER BY v.coleta_id"
    ).fetchall()
    assert [x[0] for x in versoes] == ["1.234,56", "2.000,00"]
    sumidos = "SELECT chave_fonte FROM contrato WHERE sumiu_em IS NOT NULL"
    assert [x[0] for x in banco.execute(sumidos)] == ["8"]

    portal["contratos"].append(contrato("8", "0003/2026"))
    r = coletar("contratos")
    assert (r.novos, r.alterados, r.sumidos, portal["abertos"]) == (0, 0, 0, [])
    assert banco.execute(sumidos).fetchall() == []


def test_coleta_de_um_ano_nao_marca_contratos_de_outro_como_sumidos(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato("5", "0001/2025")]
    coletar("contratos", "2025")
    portal["contratos"] = [contrato("6")]
    assert coletar("contratos", "2026").sumidos == 0


def test_mudanca_so_na_pagina_de_detalhe_exige_coleta_completa(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato()]
    coletar("contratos")
    portal["contratos"] = [contrato(documento="99999999000191")]
    assert coletar("contratos").alterados == 0
    assert coletar("contratos", completo=True).alterados == 1


def test_cpf_nunca_entra_inteiro_no_banco(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato(documento="12345678909", credor="Pessoa Fictícia")]
    coletar("contratos")
    pessoa = banco.execute("SELECT tipo, documento FROM pessoa").fetchone()
    assert tuple(pessoa) == ("PF", "***.456.789-**")
    assert "12345678909" not in "\n".join(banco.iterdump())
    r = coletar("contratos")
    assert (r.novos, r.alterados, portal["abertos"]) == (0, 0, [])


def test_cpf_no_nome_de_mei_e_mascarado(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato(credor="FULANO DE TAL 12345678909")]
    coletar("contratos")
    assert banco.execute("SELECT nome FROM pessoa").fetchone()[0] == "FULANO DE TAL ***.456.789-**"
    assert "12345678909" not in "\n".join(banco.iterdump())
    r = coletar("contratos")
    assert (r.novos, r.alterados, portal["abertos"]) == (0, 0, [])


def test_campos_sem_preenchimento_ficam_nulos(ambiente):
    banco, portal, coletar = ambiente
    vazia = "  /  /    "
    portal["contratos"] = [contrato(documento="", inicio=vazia, fim=vazia, situacao="Selecione")]
    coletar("contratos")
    c = banco.execute(
        "SELECT inicio, fim, situacao, tipo, documento FROM contrato c JOIN pessoa p ON p.id = fornecedor_id"
    ).fetchone()
    assert tuple(c) == (None, None, None, "?", None)


def test_folha_do_mes_e_substituida_e_rodape_ignorado(ambiente):
    banco, portal, coletar = ambiente
    portal["servidores"] = [SERVIDOR, SERVIDOR, ["Total", "1", *[""] * 8]]
    assert coletar("servidores", "2026-09").total == 2
    assert coletar("servidores", "2026-10").total == 2
    portal["servidores"] = [SERVIDOR]
    coletar("servidores", "2026-10")
    linhas = banco.execute("SELECT mes, count(*) FROM servidor_mes GROUP BY mes ORDER BY mes").fetchall()
    assert [tuple(x) for x in linhas] == [("2026-09", 2), ("2026-10", 1)]
    r = coletar("servidores", "2026-10")
    assert (r.total, r.novos, r.sumidos) == (1, 0, 0)
    assert banco.execute("SELECT count(*) FROM registro_bruto").fetchone()[0] == 5
    fonte = banco.execute("SELECT url_fonte, consulta FROM registro_bruto LIMIT 1").fetchone()
    assert tuple(fonte) == (
        "https://exemplo.invalid/t/wmservidores?0",
        "Ano: 2026; Mês: 9; Nome: Pessoa Fictícia",
    )


@pytest.mark.parametrize(
    ("portal_ruim", "erro"),
    [
        ({"contratos": []}, ValueError),
        ({"colunas": ["CNPJ", *abaco.COLUNAS["contratos"][1:]]}, LayoutInesperado),
        ({"planilha": [contrato(numero="0009/2026")]}, LayoutInesperado),
        ({"planilha": []}, LayoutInesperado),
    ],
)
def test_coleta_com_problema_preserva_os_dados_e_registra_o_erro(ambiente, portal_ruim, erro):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato()]
    coletar("contratos")
    portal["contratos"] = [contrato(valor="9,99")]
    portal.update(portal_ruim)
    with pytest.raises(erro):
        coletar("contratos")
    assert [x[0] for x in banco.execute("SELECT valor_centavos FROM contrato")] == [123456]
    assert [x[0] for x in banco.execute("SELECT situacao FROM coleta ORDER BY id")] == ["ok", "erro"]


def test_indicio_so_e_publicavel_aprovado_e_com_fonte(ambiente):
    banco, portal, coletar = ambiente
    portal["contratos"] = [contrato()]
    coletar("contratos")
    banco.executescript("""
        INSERT INTO regra VALUES (1, 'teste', 1, 't', 'f', 'r', 'x', 1);
        INSERT INTO execucao (id, regra_id, inicio, fim) VALUES (1, 1, 'a', 'b');
        INSERT INTO indicio VALUES (1, 1, 'k', '0000000', NULL, 'resumo', NULL, 'alta', 1, 1);
        INSERT INTO revisao VALUES (1, 1, 'd', 'aprovado', 'm');
    """)
    publicaveis = "SELECT count(*) FROM indicio_publicavel"
    assert banco.execute(publicaveis).fetchone()[0] == 0
    banco.execute("INSERT INTO evidencia SELECT 1, id FROM registro_bruto")
    assert banco.execute(publicaveis).fetchone()[0] == 1
    fonte = banco.execute("SELECT fonte, url_fonte FROM indicio_fonte").fetchone()
    assert tuple(fonte) == ("portal-teste", "https://exemplo.invalid/t/wpinfocontrato?001,6")
    banco.execute("INSERT INTO revisao VALUES (2, 1, 'd', 'descartado', 'm')")
    assert banco.execute(publicaveis).fetchone()[0] == 0


def test_valores_da_planilha_e_da_tela():
    assert n.centavos(1.005) == 101
    assert n.centavos(45481.08) == n.centavos("45.481,08") == 4548108
    assert n.centavos("") is None


def test_cadastro_do_projeto_e_valido():
    canoas = cadastro.carregar(Path(__file__).parents[1] / "prefeituras.toml")["canoas"]
    assert canoas.provedor == "abaco"
    assert set(canoas.paginas) == set(abaco.CONJUNTOS)
