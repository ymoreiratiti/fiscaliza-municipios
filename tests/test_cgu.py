"""Conector das listas de punidos da CGU, contra um site simulado."""

import csv
import io
import zipfile

import pytest
from conftest import sancao
from portais.servidor import Portal

from fiscaliza.coletores import cgu
from fiscaliza.coletores.registro import LayoutInesperado


def pacote(linhas, nome="20261225_CEIS.csv") -> bytes:
    texto = io.StringIO()
    escritor = csv.DictWriter(texto, list(linhas[0]), delimiter=";", quoting=csv.QUOTE_ALL)
    escritor.writeheader()
    escritor.writerows(linhas)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        z.writestr(nome, texto.getvalue().encode("cp1252"))
    return saida.getvalue()


class SiteDaCgu(Portal):
    pagina = 'arquivos.push({"ano" : "2026", "mes" : "12", "dia" : "25", "origem" : "CEIS"});'
    arquivo = pacote([sancao("77")])

    def responder(self, caminho, corpo):
        paginas = {
            "download-de-dados/ceis": self.pagina.encode(),
            "download-de-dados/ceis/20261225": self.arquivo,
        }
        return (200, "text/html", paginas[caminho]) if caminho in paginas else (404, "text/plain", b"")


@pytest.fixture
def site(monkeypatch):
    with SiteDaCgu() as site:
        monkeypatch.setattr(cgu, "URL_BASE", site.url)
        yield site


def test_baixa_e_le_a_lista_publicada(site, tmp_path):
    assert cgu.data_disponivel("CEIS") == "2026-12-25"
    cgu.baixar("CEIS", "2026-12-25", tmp_path / "ceis.zip")
    (registro,) = cgu.ler("CEIS", tmp_path / "ceis.zip")
    assert registro.dados == {
        "codigo": "77",
        "tipo": "Declaração de Inidoneidade com prazo determinado",
        "abrangencia": "Todas as Esferas em todos os Poderes",
        "fundamento": "LEI 14133 - ART. 156, IV",
        "orgao": "Prefeitura Municipal de Outra Cidade - RS",
        "orgao_uf": "RS",
        "orgao_esfera": "MUNICIPAL",
        "inicio": "2026-01-01",
        "fim": "2027-12-31",
        "lista": "CEIS",
        "pessoa": {"tipo": "PJ", "documento": "12345678000195", "nome": "Padaria São José LTDA"},
    }
    assert (registro.linha, registro.url_fonte) == (2, f"{site.url}sancoes/consulta/77")


def test_pagina_sem_a_data_interrompe(site):
    site.pagina = "<html>Em manutenção</html>"
    with pytest.raises(LayoutInesperado, match="data do arquivo"):
        cgu.data_disponivel("CEIS")


@pytest.mark.parametrize(
    ("arquivo", "erro"),
    [
        (pacote([sancao()], "20261225_CNEP.csv"), "deveria ter um CSV"),
        (pacote([{"OUTRA COLUNA": "x"}]), "Colunas ausentes"),
        (pacote([sancao("")]), "sem código"),
        (pacote([sancao(**{"NOME DO SANCIONADO": ""})]), "sem nome"),
    ],
)
def test_pacote_diferente_do_esperado_interrompe(tmp_path, arquivo, erro):
    (tmp_path / "ceis.zip").write_bytes(arquivo)
    with pytest.raises(LayoutInesperado, match=erro):
        list(cgu.ler("CEIS", tmp_path / "ceis.zip"))
