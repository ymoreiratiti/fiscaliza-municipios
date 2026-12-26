import csv
import io
import sqlite3
import zipfile
from pathlib import Path

import duckdb
import pytest

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga, cruzar
from fiscaliza import normalizar as n
from fiscaliza.coletores import abaco, cgu
from fiscaliza.coletores.registro import Registro
from fiscaliza.receita.carga import PONTEIRO, _criar_tabelas

PREFEITURA = cadastro.Prefeitura(
    "0000000", "São Teste", "RS", "00000000000000", "abaco", "https://exemplo.invalid/t/", {"contratos": "c"}
)
CNPJ = "12345678000195"
QUALIFICACOES = {
    "05": "Administrador",
    "20": "Sociedade Consorciada",
    "22": "Sócio",
    "49": "Sócio-Administrador",
    "63": "Cotas em Tesouraria",
}
REGRAS = {r.codigo: r for r in cruzar.carregar()}
REGRA = REGRAS["empresa-punida-contratada"]
LIGADOS = REGRAS["fornecedores-ligados"]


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


def contrato(
    chave="1",
    inicio="2026-03-01",
    documento=CNPJ,
    numero="0001/2026",
    nome="PADARIA SAO JOSE LTDA",
    valor=1000,
):
    tipo, doc = n.documento(documento)
    return Registro(
        linha=int(chave),
        original={"chave": chave, "inicio": inicio, "documento": doc},
        dados={
            "chave_fonte": chave, "numero": numero, "inicio": inicio, "fim": None, "valor_centavos": valor,
            "fornecedor": {"tipo": tipo, "documento": doc, "nome": nome},
        },
        url_fonte=f"https://exemplo.invalid/contrato/{chave}",
    )  # fmt: skip


def estabelecimento(cnpj, **outros):
    """Uma linha da base da Receita. Sem dizer nada, os contatos são só desta empresa."""
    numero = str(int(cnpj[:8]))
    return {
        "cnpj_basico": cnpj[:8], "cnpj_ordem": cnpj[8:12], "cnpj_dv": cnpj[12:], "situacao": "02",
        "tipo_logradouro": "RUA", "logradouro": "DAS ACÁCIAS", "numero": numero, "cep": "92010000",
        "ddd1": "51", "telefone1": numero[-8:].rjust(8, "3"), "email": f"contato{numero}@exemplo.invalid",
        "data_inicio": "2019-05-20", "cnae_principal": "4721102",
    } | outros  # fmt: skip


def socio(cnpj, nome="MARIA EXEMPLO ZYWIEC", documento="***456789**", **outros):
    """Um sócio de uma empresa. Com 8 números no documento, o sócio é outra empresa."""
    return {
        "cnpj_basico": cnpj[:8], "tipo": "1" if len(documento or "") == 8 else "2", "nome": nome,
        "documento": documento, "qualificacao": "49", "data_entrada": "2020-01-31",
    } | outros  # fmt: skip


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
        if carga.sancoes_gravadas(self.motor, "CEIS", data):
            return None
        coleta_id = carga.baixar_sancoes(self.motor, "CEIS", data, self.pasta)
        return carga.gravar_sancoes(self.motor, coleta_id, self.pasta)

    def carregar_receita(self, *estabelecimentos, socios=(), mes="2026-12"):
        pasta = self.pasta / "receita-federal"
        pasta.mkdir(exist_ok=True)
        base = pasta / f"cnpj-{mes}-1.duckdb"
        base.unlink(missing_ok=True)
        with duckdb.connect(str(base)) as con:
            _criar_tabelas(con)
            con.execute("CREATE TABLE carga AS SELECT ? AS referencia", [mes])
            con.execute("INSERT INTO cnaes VALUES ('4721102', 'Padaria')")
            for linha in estabelecimentos:
                valores = ", ".join("?" * len(linha))
                con.execute(
                    f"INSERT INTO estabelecimentos ({', '.join(linha)}) VALUES ({valores})",
                    list(linha.values()),
                )
                con.execute("INSERT INTO empresas (cnpj_basico, razao_social) VALUES (?, ?)",
                            [linha["cnpj_basico"], f"EMPRESA {linha['cnpj_basico']}"])  # fmt: skip
            for qualificacao in QUALIFICACOES.items():
                con.execute("INSERT INTO qualificacoes VALUES (?, ?)", qualificacao)
            for linha in socios:
                con.execute(
                    f"INSERT INTO socios ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",
                    list(linha.values()),
                )
        (pasta / PONTEIRO).write_text(base.name)

    def consultar_receita(self):
        coleta_id = carga.baixar_cadastros(self.motor, PREFEITURA.ibge, self.pasta)
        return coleta_id and carga.gravar_cadastros(self.motor, coleta_id, self.pasta)

    def coletar_contratos(self, *contratos):
        self.contratos = list(contratos)
        coleta_id = carga.baixar_conjunto(self.motor, PREFEITURA, "contratos", "2026", self.pasta)
        carga.gravar_conjunto(self.motor, PREFEITURA, coleta_id, self.pasta)

    def cruzar(self, *contratos):
        self.coletar_contratos(*contratos)
        return cruzar.cruzar(self.motor, REGRA, PREFEITURA.ibge)

    def ligar(self, *contratos):
        """Coleta os contratos, procura os fornecedores na Receita e executa a regra."""
        self.coletar_contratos(*contratos)
        self.consultar_receita()
        return cruzar.cruzar(self.motor, LIGADOS, PREFEITURA.ibge)

    def confiancas(self):
        return [x[0] for x in self.sql.execute("SELECT confianca FROM indicio ORDER BY chave")]


@pytest.fixture
def cruzamento(tmp_path, monkeypatch):
    a = Ambiente(tmp_path, monkeypatch)
    yield a
    a.sql.close()
    a.motor.dispose()
