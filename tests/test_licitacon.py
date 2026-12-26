"""Conector do LicitaCon, do TCE-RS, contra um site simulado: do arquivo publicado ao banco."""

import json
import sqlite3

import pytest
from conftest import PREFEITURA, contrato
from portais.licitacon import CPF, LINK, A, B, C, SiteDoTce

from fiscaliza import carga
from fiscaliza.coletores import licitacon
from fiscaliza.coletores.licitacon import MODALIDADES
from fiscaliza.coletores.registro import LayoutInesperado


@pytest.fixture
def site(monkeypatch):
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    with SiteDoTce() as site:
        monkeypatch.setattr(licitacon, "URL_BASE", site.url)
        yield site


@pytest.fixture
def ler(site, tmp_path):
    def ler(desde="2025"):
        licitacon.baixar("99999", tmp_path / "l.zip")
        return list(licitacon.ler(tmp_path / "l.zip", desde))

    return ler


@pytest.fixture
def coletar(site, cruzamento):
    def coletar(desde="2025", publicado="2026-12-21"):
        coleta_id = carga.baixar_licitacoes(
            cruzamento.motor, PREFEITURA, "99999", desde, publicado, cruzamento.pasta
        )
        return carga.gravar_licitacoes(cruzamento.motor, coleta_id, cruzamento.pasta)

    return coletar


def propostas(registro):
    return {
        p["pessoa"]["documento"]: [(x["lote"], x["valor_centavos"], x["venceu"]) for x in p["propostas"]]
        for p in registro.dados["participantes"]
    }


def test_data_do_arquivo_publicado(site):
    assert licitacon.data_disponivel("99999") == "2026-12-21"
    site.cabecalhos = {}
    with pytest.raises(LayoutInesperado, match="data do arquivo"):
        licitacon.data_disponivel("99999")


def test_traz_todos_os_participantes_e_nao_so_quem_venceu(site, ler):
    chave = site.dados.licitacao("7", A, B, C, nivel="L", VL_LICITACAO="1500.5")
    site.dados.proposta(chave, A, "1", "900")
    site.dados.proposta(chave, B, "1", "800.10")
    site.dados.vencedor(chave, B, "1", "790")
    (registro,) = ler()
    assert propostas(registro) == {
        A: [("lote 1", 90000, False)],
        B: [("lote 1", 79000, True)],
        C: [],  # inscrito, sem proposta na fonte
    }
    dados = {campo: valor for campo, valor in registro.dados.items() if campo != "participantes"}
    assert dados == {
        "chave_fonte": "2026-PCE-7",
        "numero": "7/2026",
        "modalidade": "Pregão eletrônico",
        "competitiva": True,
        "amparo": None,
        "objeto": "Compra de cadeiras, com entrega imediata",
        "data": "2026-03-10",
        "valor_centavos": 150050,
    }
    assert registro.url_fonte == f"{LINK}7"


def test_sem_lotes_todos_disputam_a_licitacao_inteira(site, ler):
    vencedor = {"TP_DOCUMENTO_VENCEDOR": "J", "NR_DOCUMENTO_VENCEDOR": A, "VL_HOMOLOGADO": "10"}
    site.dados.licitacao("7", A, B, **vencedor)
    assert propostas(ler()[0]) == {A: [("global", 1000, True)], B: [("global", None, False)]}


def test_julgamento_por_item(site, ler):
    chave = site.dados.licitacao("7", A, B, nivel="I")
    for documento, valor in ((A, "5"), (B, "4")):
        site.dados.linhas["item_prop"].append(
            chave | site.dados.pessoa(documento) | {"NR_LOTE": "1", "NR_ITEM": "2", "VL_TOTAL_ITEM": valor}
        )
    # O vencedor pode vir na segunda coluna de documento.
    site.dados.linhas["item"].append(
        chave
        | {"NR_LOTE": "1", "NR_ITEM": "2", "TP_RESULTADO_ITEM": "A", "TP_DOCUMENTO_2": "J"}
        | {"NR_DOCUMENTO_2": B}
    )
    assert propostas(ler()[0]) == {A: [("item 1.2", 500, False)], B: [("item 1.2", 400, True)]}


@pytest.mark.parametrize(
    ("modalidade", "competitiva"), [("PDE", True), ("PRD", False), ("PRI", False), ("CPC", False)]
)
def test_dispensa_e_credenciamento_nao_contam_como_disputa(site, ler, modalidade, competitiva):
    site.dados.licitacao("7", A, modalidade=modalidade, CD_TIPO_FUNDAMENTACAO="A75II")
    dados = ler()[0].dados
    assert (dados["modalidade"], dados["competitiva"]) == MODALIDADES[modalidade]
    assert (dados["competitiva"], dados["amparo"]) == (competitiva, "Lei 14.133/2021, art. 75, II")


def test_modalidade_desconhecida_nao_interrompe(site, ler):
    site.dados.licitacao("7", A, modalidade="XYZ", CD_TIPO_FUNDAMENTACAO="LF13019")
    dados = ler()[0].dados
    assert (dados["modalidade"], dados["competitiva"], dados["amparo"]) == ("XYZ", None, "LF13019")


def test_cpf_e_mascarado(site, ler, coletar, cruzamento):
    site.dados.pessoa(CPF, f"FULANO DE TAL {CPF}")
    chave = site.dados.licitacao("7", CPF, DS_OBJETO=f"Contrato com {CPF}", modalidade="CPC")
    site.dados.contrato(chave, CPF, "5")
    (registro,) = ler()
    assert CPF not in json.dumps([registro.original, registro.dados, registro.url_fonte, registro.consulta])
    coletar()
    assert CPF not in "\n".join(cruzamento.sql.iterdump())
    assert cruzamento.sql.execute("SELECT tipo, documento FROM pessoa").fetchall() == [
        ("PF", "***.456.789-**")
    ]


def test_pessoa_fisica_vem_sem_nome(site, ler):
    site.dados.pessoa(CPF, " ")
    site.dados.licitacao("7", CPF)
    (participante,) = ler()[0].dados["participantes"]
    assert participante["pessoa"]["nome"] == "Sem nome na fonte (***.456.789-**)"


def test_valor_que_nao_coube_na_coluna_fica_nulo(site, ler):
    site.dados.licitacao("7", A, VL_LICITACAO="####")
    assert ler()[0].dados["valor_centavos"] is None


def test_so_traz_os_anos_pedidos(site, ler):
    site.dados.licitacao("1", A, ano="2024")
    site.dados.licitacao("2", A, ano="2025")
    # Uma licitação antiga interessa quando ainda gera contrato.
    antiga = site.dados.licitacao("3", A, ano="2023")
    site.dados.contrato(antiga, A, "5", ano="2025")
    assert [r.dados["numero"] for r in ler("2025")] == ["2/2025", "3/2023"]


@pytest.mark.parametrize("tabela", ["licitante", "contrato"])
def test_coluna_que_sumiu_interrompe(site, ler, tabela, monkeypatch):
    site.dados.licitacao("7", A)
    pacotes = site.dados.pacotes()
    monkeypatch.setattr(site.dados, "pacotes", lambda: pacotes)
    colunas = licitacon.COLUNAS | {tabela: [*licitacon.COLUNAS[tabela], "OUTRA"]}
    monkeypatch.setattr(licitacon, "COLUNAS", colunas)
    with pytest.raises(LayoutInesperado, match=f"Colunas ausentes em {tabela}.csv: OUTRA"):
        ler()


def test_arquivo_ou_nome_que_falta_interrompe(site, ler, monkeypatch):
    site.dados.licitacao("7", A)
    site.dados.linhas["pessoas"].clear()
    with pytest.raises(LayoutInesperado, match="sem nome"):
        ler()
    monkeypatch.setattr(
        site.dados, "pacotes", lambda: dict.fromkeys(("licitacao", "contrato"), site.dados.zipar("contrato"))
    )
    with pytest.raises(LayoutInesperado, match="não tem o arquivo pessoas.csv"):
        ler()


def test_grava_so_o_que_mudou_e_guarda_as_versoes(site, coletar, cruzamento):
    sql: sqlite3.Connection = cruzamento.sql
    antiga = site.dados.licitacao("1", A, ano="2025")
    site.dados.licitacao("2", A, B)
    r = coletar()
    assert (r.total, r.novos, r.alterados, r.sumidos) == (2, 2, 0, 0)
    assert carga.licitacoes_gravadas(cruzamento.motor, PREFEITURA.ibge, "2025", "2026-12-21")
    assert not carga.licitacoes_gravadas(cruzamento.motor, PREFEITURA.ibge, "2024", "2026-12-21")

    # Só o código de verificação do link mudou: não é uma versão nova.
    for linha in site.dados.linhas["licitacao"]:
        linha["LINK_LICITACON_CIDADAO"] += "&cs=outro"
    r = coletar(publicado="2026-12-28")
    assert (r.novos, r.alterados, r.sumidos) == (0, 0, 0)

    site.dados.linhas["licitante"] = [x for x in site.dados.linhas["licitante"] if x["NR_DOCUMENTO"] != B]
    site.dados.linhas["licitante"].append(antiga | site.dados.pessoa(C))
    r = coletar(publicado="2027-01-04")
    assert (r.novos, r.alterados, r.sumidos) == (0, 2, 0)
    consulta = """SELECT l.numero, p.documento FROM participante t JOIN licitacao l ON l.id = licitacao_id
                  JOIN pessoa p ON p.id = pessoa_id ORDER BY 1, 2"""
    assert sql.execute(consulta).fetchall() == [("1/2025", A), ("1/2025", C), ("2/2026", A)]
    assert sql.execute("SELECT count(*) FROM licitacao_versao").fetchone() == (4,)

    # Pedir menos anos não faz os outros parecerem apagados.
    r = coletar("2026", "2027-01-11")
    assert r.sumidos == 0
    site.dados.linhas["licitacao"] = [x for x in site.dados.linhas["licitacao"] if x != antiga][:1]
    r = coletar(publicado="2027-01-18")
    assert r.sumidos == 1


def test_liga_o_contrato_do_portal_a_licitacao(site, coletar, cruzamento):
    pregao = site.dados.licitacao("7", A, B)
    credenciamento = site.dados.licitacao("7", CPF, modalidade="CPC")
    site.dados.contrato(pregao, A[:8] + "000202", "12")  # em nome de outra unidade da mesma empresa
    site.dados.contrato(credenciamento, CPF, "13")
    site.dados.contrato(credenciamento, B, "14", instrumento="ARP")  # ata, não contrato
    contratos = [
        contrato("1", documento=A, numero="0012/2026"),
        contrato("2", documento=CPF, numero="0013/2026", nome="FULANO"),
        contrato("3", documento=B, numero="0014/2026"),
        contrato("4", documento=A, numero="0012/2025"),
        contrato("5", documento=B, numero="S/N"),
    ]
    ligados = """SELECT c.chave_fonte, l.modalidade FROM contrato c JOIN licitacao l ON l.id = c.licitacao_id
                 ORDER BY 1"""
    esperado = [("1", "Pregão eletrônico"), ("2", "Credenciamento")]
    cruzamento.coletar_contratos(*contratos[:1])
    coletar()
    assert cruzamento.sql.execute(ligados).fetchall() == esperado[:1]
    # Contrato que chega depois da licitação também é ligado.
    cruzamento.coletar_contratos(*contratos)
    assert cruzamento.sql.execute(ligados).fetchall() == esperado


LIGADOS = """SELECT c.numero, l.modalidade, l.numero
             FROM contrato c LEFT JOIN licitacao l ON l.id = c.licitacao_id ORDER BY 1"""


def test_licitacao_de_outro_orgao_nao_se_confunde_com_a_da_prefeitura(site, ler, coletar, cruzamento):
    da_prefeitura = site.dados.licitacao("2", A)
    so_no_consorcio = {"NR_LICITACAO": "9", "ANO_LICITACAO": "2024", "CD_TIPO_MODALIDADE": "CPC"}
    site.dados.contrato(da_prefeitura, A, "1", CNPJ_ORGAO_GERENCIADOR=PREFEITURA.cnpj)
    site.dados.contrato(da_prefeitura, B, "2", CNPJ_ORGAO_GERENCIADOR=C, DS_OBJETO="Licenças de programa")
    site.dados.contrato(so_no_consorcio, B, "3", CNPJ_CONSORCIO=C)
    contratos = [
        contrato(str(n), documento=doc, numero=f"000{n}/2026") for n, doc in enumerate((A, B, B), start=1)
    ]
    cruzamento.coletar_contratos(*contratos)
    coletar()
    assert cruzamento.sql.execute(LIGADOS).fetchall() == [
        ("0001/2026", "Pregão eletrônico", "2/2026"),
        ("0002/2026", "Pregão eletrônico", "2/2026, de outro órgão"),
        ("0003/2026", "Credenciamento", "9/2024, de outro órgão"),
    ]
    de_fora = {r.url_fonte: r.dados["participantes"] for r in ler()}
    assert de_fora[f"{LINK}contrato-2"] == []
    assert coletar(publicado="2026-12-28").alterados == 0


def test_consorcio_e_fornecedor_nao_informado_sao_ligados_pelo_objeto(site, coletar, cruzamento):
    pregao = site.dados.licitacao("7", A)
    objeto = "Obra na casa de bombas nº 9,  para atender a Administração Pública Municipal"
    for numero in range(1, 5):
        site.dados.contrato(pregao, A, str(numero), DS_OBJETO=objeto)
    casos = [
        (C, "CONSÓRCIO TESTE", objeto.upper()[:70]),
        ("", "", objeto),
        (B, "EMPRESA B", objeto),  # outra empresa com o mesmo número é divergência entre as fontes
        (C, "CONSÓRCIO TESTE", "Outra obra"),
    ]
    contratos = [
        contrato(str(n), documento=doc, numero=f"000{n}/2026", nome=nome or None)
        for n, (doc, nome, _) in enumerate(casos, start=1)
    ]
    for registro, (_, _, texto) in zip(contratos, casos, strict=True):
        registro.dados["objeto"] = texto
    cruzamento.coletar_contratos(*contratos)
    coletar()
    assert [numero for _, _, numero in cruzamento.sql.execute(LIGADOS)] == ["7/2026", "7/2026", None, None]


def test_versao_nova_do_programa_pode_reler_o_mesmo_arquivo(site, cruzamento, monkeypatch):
    site.dados.licitacao("7", A)
    argumentos = (cruzamento.motor, PREFEITURA, "99999", "2025", "2026-12-21", cruzamento.pasta)
    coleta_id = carga.baixar_licitacoes(*argumentos)
    carga.gravar_licitacoes(cruzamento.motor, coleta_id, cruzamento.pasta)
    monkeypatch.setitem(licitacon.MODALIDADES, "PCE", ("Outro nome", True))
    anterior = licitacon._registro

    def outra_leitura(*partes):
        registro = anterior(*partes)
        registro.original["novo"] = "1"
        return registro

    monkeypatch.setattr(licitacon, "_registro", outra_leitura)
    r = carga.gravar_licitacoes(cruzamento.motor, coleta_id, cruzamento.pasta)
    assert (r.novos, r.alterados) == (0, 1)
    contar = "SELECT modalidade, (SELECT count(*) FROM licitacao_versao) FROM licitacao"
    assert cruzamento.sql.execute(contar).fetchall() == [("Outro nome", 1)]
