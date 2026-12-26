from datetime import date

import pytest

from fiscaliza.coletores import abaco
from fiscaliza.coletores.registro import LayoutInesperado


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
