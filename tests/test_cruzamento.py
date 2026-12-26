import csv
import io
import sqlite3
import zipfile
from pathlib import Path

import pytest

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga, cruzar
from fiscaliza import normalizar as n
from fiscaliza.coletores import abaco, cgu
from fiscaliza.coletores.registro import LayoutInesperado, Registro

PREFEITURA = cadastro.Prefeitura(
    "teste", "0000000", "São Teste", "RS", "0", "abaco", "https://exemplo.invalid/t/", {"contratos": "c"}
)
CNPJ = "12345678000195"
REGRA = next(r for r in cruzar.carregar() if r.codigo == "empresa-punida-contratada")


def sancao(codigo="1", **outros):
    linha = {
        cgu.DOCUMENTO: CNPJ,
        "NOME DO SANCIONADO": "Padaria São José LTDA",
        "CÓDIGO DA SANÇÃO": codigo,
        "CATEGORIA DA SANÇÃO": "Declaração de Inidoneidade com prazo determinado",
        "ABRAGÊNCIA DA SANÇÃO": "Todas as Esferas em todos os Poderes",
        "FUNDAMENTAÇÃO LEGAL": "LEI 14133 - ART. 156, IV",
        "ÓRGÃO SANCIONADOR": "Prefeitura Municipal de Outra Cidade - RS",
        "UF ÓRGÃO SANCIONADOR": "RS",
        "ESFERA ÓRGÃO SANCIONADOR": "MUNICIPAL",
        "DATA INÍCIO SANÇÃO": "01/01/2026",
        "DATA FINAL SANÇÃO": "31/12/2027",
        "OBSERVAÇÕES": "",
    }
    return linha | outros


RESTRITA = {
    "CATEGORIA DA SANÇÃO": "Impedimento/proibição de contratar com prazo determinado",
    "ABRAGÊNCIA DA SANÇÃO": "Em todos os Poderes da Esfera do órgão sancionador",
    "FUNDAMENTAÇÃO LEGAL": "LEI 14133 - ART. 156, III",
}


def contrato(chave="1", inicio="2026-03-01", documento=CNPJ, numero="0001/2026"):
    tipo, doc = n.documento(documento)
    return Registro(
        linha=int(chave),
        original={"chave": chave, "inicio": inicio, "documento": doc},
        dados={
            "chave_fonte": chave, "numero": numero, "inicio": inicio, "fim": None, "valor_centavos": 1000,
            "fornecedor": {"tipo": tipo, "documento": doc, "nome": "PADARIA SAO JOSE LTDA"},
        },
        url_fonte=f"https://exemplo.invalid/contrato/{chave}",
    )  # fmt: skip


class Ambiente:
    def __init__(self, pasta: Path, monkeypatch):
        self.pasta, self.data, self.sancoes, self.contratos = pasta, "2026-12-01", [], []
        self.motor = bd.abrir(pasta / "t.db")
        self.sql = sqlite3.connect(pasta / "t.db")
        monkeypatch.setattr(cgu, "data_disponivel", lambda lista: self.data)
        monkeypatch.setattr(cgu, "baixar", self._baixar)
        monkeypatch.setattr(abaco, "baixar", lambda *a: a[3].write_text(""))
        monkeypatch.setattr(abaco, "ler", lambda *a: self.contratos)

    def _baixar(self, lista, periodo, destino):
        saida = io.StringIO()
        escritor = csv.DictWriter(saida, list(self.sancoes[0]), delimiter=";", quoting=csv.QUOTE_ALL)
        escritor.writeheader()
        escritor.writerows(self.sancoes)
        with zipfile.ZipFile(destino, "w") as pacote:
            pacote.writestr(f"20261201_{lista}.csv", saida.getvalue().encode("cp1252"))

    def coletar_sancoes(self, *sancoes, data="2026-12-01"):
        self.sancoes, self.data = list(sancoes), data
        return carga.coletar_sancoes(self.motor, "CEIS", self.pasta)[1]

    def cruzar(self, *contratos):
        self.contratos = list(contratos)
        carga.coletar(self.motor, PREFEITURA, "contratos", "2026", self.pasta)
        return cruzar.cruzar(self.motor, REGRA)

    def confiancas(self):
        return [x[0] for x in self.sql.execute("SELECT confianca FROM indicio ORDER BY chave")]


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    a = Ambiente(tmp_path, monkeypatch)
    yield a
    a.sql.close()
    a.motor.dispose()


def test_lista_nacional_traz_so_o_que_mudou(ambiente):
    r = ambiente.coletar_sancoes(sancao("1"), sancao("2"), sancao("3"))
    assert (r.total, r.novos) == (3, 3)
    assert ambiente.coletar_sancoes(sancao("1")) is None  # mesma data: nem baixa
    r = ambiente.coletar_sancoes(
        sancao("1"), sancao("2", **{"DATA FINAL SANÇÃO": ""}), sancao("4"), data="2026-12-08"
    )
    assert (r.novos, r.alterados, r.sumidos) == (1, 1, 1)
    assert ambiente.sql.execute("SELECT codigo FROM sancao WHERE sumiu_em IS NOT NULL").fetchall() == [("3",)]
    assert ambiente.sql.execute("SELECT count(*) FROM pessoa").fetchone() == (1,)


def test_cpf_da_lista_nacional_e_mascarado_ate_em_texto_livre(ambiente):
    ambiente.coletar_sancoes(
        sancao(**{cgu.DOCUMENTO: "12345678909", "OBSERVAÇÕES": "CPF 123.456.789-09, processo 12345678900"}),
        sancao("2", **{"NOME DO SANCIONADO": "FULANO DE TAL 12345678909"}),
    )
    tudo = "\n".join(ambiente.sql.iterdump())
    assert "12345678909" not in tudo and "123.456.789-09" not in tudo
    assert "12345678900" in tudo  # não é um CPF válido, então fica como veio


def test_coluna_ausente_interrompe_a_coleta(ambiente):
    ruim = sancao()
    del ruim["ABRAGÊNCIA DA SANÇÃO"]
    with pytest.raises(LayoutInesperado, match="ABRAGÊNCIA"):
        ambiente.coletar_sancoes(ruim)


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
def test_alcance_e_datas_da_punicao(ambiente, alteracoes, confianca):
    ambiente.coletar_sancoes(sancao(**alteracoes))
    ambiente.cruzar(contrato())
    assert ambiente.confiancas() == confianca


def test_contrato_com_dados_faltando(ambiente):
    ambiente.coletar_sancoes(sancao())
    r = ambiente.cruzar(contrato("1", inicio=None), contrato("2", documento=None))
    assert (ambiente.confiancas(), r.nao_avaliados) == (["baixa"], 1)

    ambiente.coletar_sancoes(sancao(**{"DATA INÍCIO SANÇÃO": "01/06/2026"}), data="2026-12-08")
    r = ambiente.cruzar(contrato("1", inicio=None))
    assert (r.achados, r.nao_avaliados) == (0, 2)


def test_indicio_guarda_as_duas_fontes_e_nao_se_repete(ambiente):
    ambiente.coletar_sancoes(sancao("77"))
    assert ambiente.cruzar(contrato()).novos == 1
    r = ambiente.cruzar(contrato())
    assert (r.achados, r.novos) == (1, 0)
    fontes = ambiente.sql.execute("SELECT url_fonte FROM indicio_fonte ORDER BY url_fonte").fetchall()
    assert [f[0] for f in fontes] == [
        "https://exemplo.invalid/contrato/1",
        "https://portaldatransparencia.gov.br/sancoes/consulta/77",
    ]


def test_mudar_a_regra_cria_outra_versao(ambiente):
    ambiente.coletar_sancoes(sancao())
    ambiente.cruzar(contrato())
    mudada = cruzar.ArquivoDeRegra(**{**REGRA.__dict__, "sql": REGRA.sql + "\n-- mudou"})
    cruzar.cruzar(ambiente.motor, mudada)
    assert ambiente.sql.execute("SELECT versao, ativa FROM regra").fetchall() == [(1, 0), (2, 1)]
