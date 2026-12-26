import runpy
from pathlib import Path

from fiscaliza.modelos import Base

GERADOR = runpy.run_path(str(Path(__file__).parents[1] / "docs/gerar_diagramas.py"))


def test_diagramas_mostram_o_banco_atual():
    texto = GERADOR["DOCUMENTO"].read_text()
    assert GERADOR["atualizar"](texto) == texto, "rode python docs/gerar_diagramas.py"
    documentadas = [tabela for grupo in GERADOR["GRUPOS"].values() for tabela in grupo]
    assert sorted(documentadas) == sorted(Base.metadata.tables)
