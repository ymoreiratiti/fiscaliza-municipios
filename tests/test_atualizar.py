from datetime import date

import pytest

from fiscaliza import __main__ as linha_de_comando
from fiscaliza import carga
from fiscaliza.coletores import abaco, cgu
from fiscaliza.coletores.registro import LayoutInesperado

CADASTRO = """
[0000000]
nome = "Teste"
uf = "RS"
cnpj = "0"
provedor = "abaco"
url_base = "https://exemplo.invalid/t/"
paginas = { contratos = "c", servidores = "s" }
"""


@pytest.fixture
def atualizar(tmp_path, monkeypatch):
    """Roda o comando com fontes simuladas. `falha` é o conjunto ou a lista que não responde."""
    (tmp_path / "p.toml").write_text(CADASTRO)
    chamadas = []

    def rodar(*opcoes, falha=None):
        chamadas.clear()

        def coletar(banco, prefeitura, conjunto, periodo, pasta, completo):
            chamadas.append((conjunto, periodo))
            if conjunto == falha:
                raise TimeoutError("fora do ar")
            return carga.Resultado()

        def coletar_sancoes(banco, lista, pasta):
            chamadas.append(lista)
            if lista == falha:
                raise TimeoutError("fora do ar")
            return "2026-12-01", None

        monkeypatch.setattr(carga, "coletar", coletar)
        monkeypatch.setattr(carga, "coletar_sancoes", coletar_sancoes)
        monkeypatch.setattr(linha_de_comando, "_cruzar", lambda banco: chamadas.append("cruzar") or 0)
        base = ["--dados", str(tmp_path), "--cadastro", str(tmp_path / "p.toml")]
        return linha_de_comando.main([*base, "atualizar", "0000000", *opcoes]), list(chamadas)

    ultimos = {"contratos": "2026", "servidores": "2026-11"}
    monkeypatch.setattr(abaco, "ultimo_periodo", lambda prefeitura, conjunto, hoje: ultimos[conjunto])
    return rodar


def test_faz_tudo_em_ordem_com_os_periodos_mais_recentes(atualizar):
    codigo, chamadas = atualizar()
    assert codigo == 0
    assert chamadas == [("contratos", "2026"), ("servidores", "2026-11"), *cgu.LISTAS, "cruzar"]


def test_periodo_informado_vale_mais_que_o_do_portal(atualizar):
    _, chamadas = atualizar("--ano", "2025", "--mes", "2025-03")
    assert chamadas[:2] == [("contratos", "2025"), ("servidores", "2025-03")]


@pytest.mark.parametrize(
    ("falha", "etapa"),
    [("contratos", "coletar contratos"), ("servidores", "coletar servidores"), ("CEIS", "sancoes")],
)
def test_para_na_etapa_que_falhou_e_diz_qual(atualizar, capsys, falha, etapa):
    codigo, chamadas = atualizar(falha=falha)
    assert codigo == 1
    assert "cruzar" not in chamadas
    assert f"de 5: {etapa}." in capsys.readouterr().err


@pytest.fixture
def portal(monkeypatch):
    """Portal que só tem dados nos períodos de `publicados`."""
    publicados, tela = set(), {}

    class Pagina:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(abaco, "_abrir", lambda *_: Pagina())
    monkeypatch.setattr(abaco, "_filtros", lambda conjunto, periodo: periodo)
    monkeypatch.setattr(abaco, "_buscar", lambda pagina, periodo: tela.update(periodo=periodo))
    monkeypatch.setattr(abaco, "_total", lambda *_: 10 if tela["periodo"] in publicados else 0)
    return publicados


@pytest.mark.parametrize(
    ("conjunto", "publicado", "hoje"),
    [
        ("servidores", "2026-11", date(2026, 12, 26)),
        ("servidores", "2026-12", date(2027, 1, 4)),
        ("contratos", "2026", date(2026, 12, 26)),
        ("contratos", "2026", date(2027, 1, 4)),
    ],
)
def test_ultimo_periodo_com_dados(portal, conjunto, publicado, hoje):
    portal.add(publicado)
    assert abaco.ultimo_periodo(None, conjunto, hoje) == publicado


def test_sem_nenhum_periodo_recente_avisa(portal):
    with pytest.raises(LayoutInesperado, match="2026-07 a 2026-12"):
        abaco.ultimo_periodo(None, "servidores", date(2026, 12, 26))


def test_coletar_so_um_conjunto_no_periodo_mais_recente(tmp_path, monkeypatch):
    (tmp_path / "p.toml").write_text(CADASTRO)
    chamadas = []
    monkeypatch.setattr(abaco, "ultimo_periodo", lambda prefeitura, conjunto, hoje: "2026-11")
    monkeypatch.setattr(carga, "coletar", lambda *a: chamadas.append(a[2:4]) or carga.Resultado())
    base = ["--dados", str(tmp_path), "--cadastro", str(tmp_path / "p.toml"), "coletar", "0000000"]
    assert linha_de_comando.main([*base, "--ultimo", "servidores"]) == 0
    assert chamadas == [("servidores", "2026-11")]
    with pytest.raises(SystemExit):
        linha_de_comando.main([*base, "--ultimo", "servidores", "--ano", "2026"])


def test_cruzar_sem_dados_devolve_codigo_proprio(tmp_path):
    assert linha_de_comando.main(["--dados", str(tmp_path), "cruzar"]) == linha_de_comando.FALTAM_DADOS
