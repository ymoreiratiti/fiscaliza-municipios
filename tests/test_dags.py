"""Confere se as DAGs carregam e na ordem certa. Não executa nada."""

from pathlib import Path

import pytest

DAGS = Path(__file__).parents[1] / "dags"


@pytest.fixture(scope="module")
def dags(tmp_path_factory):
    with pytest.MonkeyPatch.context() as ambiente:
        ambiente.setenv("AIRFLOW_HOME", str(tmp_path_factory.mktemp("airflow")))
        ambiente.setenv("AIRFLOW__CORE__LOAD_EXAMPLES", "False")
        # Como no Dockerfile: lê todo arquivo da pasta, e não só os que citam "airflow" e "dag".
        ambiente.setenv("AIRFLOW__CORE__DAG_DISCOVERY_SAFE_MODE", "False")
        from airflow.dag_processing.dagbag import DagBag

        bolsa = DagBag(dag_folder=str(DAGS))
    assert bolsa.import_errors == {}
    return bolsa.dags


def ordem(dag) -> dict[str, set[str]]:
    return {tarefa.task_id: tarefa.downstream_task_ids for tarefa in dag.tasks}


def test_ha_uma_dag_por_prefeitura_e_as_gerais(dags):
    assert set(dags) == {"preparar_banco", "prefeitura_4304606", "receita"}


def test_prefeitura_coleta_antes_de_cruzar(dags):
    assert ordem(dags["prefeitura_4304606"]) == {
        "punidos.baixar": {"punidos.gravar"},
        "punidos.gravar": {"listar_regras"},
        "contratos.escolher_periodo": {"contratos.baixar"},
        "contratos.baixar": {"contratos.gravar"},
        "contratos.gravar": {"cadastros.baixar", "listar_regras"},
        "cadastros.baixar": {"cadastros.gravar"},
        "cadastros.gravar": {"listar_regras"},
        "folha.escolher_periodo": {"folha.baixar"},
        "folha.baixar": {"folha.gravar"},
        "folha.gravar": {"resumir"},
        "listar_regras": {"executar_regra"},
        "executar_regra": {"resumir"},
        "resumir": set(),
    }


def test_receita_so_troca_a_base_no_fim(dags):
    assert ordem(dags["receita"]) == {
        "escolher_mes": {"listar_arquivos", "baixar", "gerar_base", "trocar_base"},
        "listar_arquivos": {"baixar", "gerar_base"},
        "baixar": {"gerar_base"},
        "gerar_base": {"trocar_base"},
        "trocar_base": set(),
    }


def test_base_nova_da_receita_dispara_as_prefeituras(dags):
    (saida,) = dags["receita"].get_task("trocar_base").outlets
    agenda = dags["prefeitura_4304606"].timetable
    assert [a.name for a in agenda.asset_condition.objects] == [saida.name]
    assert agenda.timetable.expression == "0 4 * * 1"
