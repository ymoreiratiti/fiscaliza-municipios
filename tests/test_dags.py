"""Confere se as DAGs carregam e na ordem certa. Não executa nada."""

from pathlib import Path

import pendulum
import pytest

from fiscaliza.receita.layout import ZIPS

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


def test_cada_fonte_e_cada_cidade_tem_as_proprias_dags(dags):
    cidade = {"prefeitura_4304606", "licitacoes_4304606", "inconsistencias_4304606"}
    assert set(dags) == {"preparar_banco", "ceis", "cnep", "receita"} | cidade


def test_carga_da_prefeitura(dags):
    assert ordem(dags["prefeitura_4304606"]) == {
        "contratos.escolher_periodo": {"contratos.baixar"},
        "contratos.baixar": {"contratos.gravar"},
        "contratos.gravar": {"resumir"},
        "folha.escolher_periodo": {"folha.baixar"},
        "folha.baixar": {"folha.gravar"},
        "folha.gravar": {"resumir"},
        "resumir": set(),
    }


@pytest.mark.parametrize("carga", ["ceis", "cnep", "licitacoes_4304606"])
def test_carga_que_baixa_um_arquivo_e_grava(dags, carga):
    assert ordem(dags[carga]) == {"baixar": {"gravar"}, "gravar": set()}


def test_cada_regra_e_uma_tarefa_que_nao_depende_das_outras(dags):
    regras = {arquivo.stem: set() for arquivo in (DAGS.parent / "fiscaliza/regras").glob("*.sql")}
    assert ordem(dags["inconsistencias_4304606"]) == regras | {
        "cadastros.baixar": {"cadastros.gravar"},
        # Uma falha na consulta à Receita só segura a regra que usa esses dados.
        "cadastros.gravar": {"fornecedores-ligados", "ligados-na-mesma-licitacao"},
        # O tipo de contratação só entra na nota de relevância, que o painel calcula na hora.
        "tipos.baixar": {"tipos.gravar"},
        "tipos.gravar": set(),
    }


def test_inconsistencias_rodam_quando_chega_dado_novo(dags):
    contratos, licitacoes, punidos, cnpj = dags["inconsistencias_4304606"].timetable.asset_condition.objects
    nomes = (contratos.name, licitacoes.name, cnpj.name)
    assert nomes == ("contratos_4304606", "licitacoes_4304606", "receita")
    assert (type(punidos).__name__, [a.name for a in punidos.objects]) == ("AssetAll", ["ceis", "cnep"])
    avisam = {
        (dag.dag_id, tarefa.task_id): [saida.name for saida in tarefa.outlets]
        for dag in dags.values()
        for tarefa in dag.tasks
        if tarefa.outlets
    }
    assert avisam == {
        ("prefeitura_4304606", "contratos.gravar"): ["contratos_4304606"],
        ("licitacoes_4304606", "gravar"): ["licitacoes_4304606"],
        ("ceis", "gravar"): ["ceis"],
        ("cnep", "gravar"): ["cnep"],
        ("receita", "trocar_base"): ["receita"],
    }


def test_receita_so_troca_a_base_no_fim(dags):
    tarefas = ordem(dags["receita"])
    downloads = {tarefa: tarefas.pop(tarefa) for tarefa in list(tarefas) if tarefa.startswith("baixar.")}
    assert tarefas == {
        "escolher_mes": {"listar_arquivos", "gerar_base", "comparar", "trocar_base", *downloads},
        "listar_arquivos": {"gerar_base", *downloads},
        "gerar_base": {"comparar", "trocar_base"},
        "comparar": {"trocar_base"},
        "trocar_base": set(),
    }
    assert all(depois == {"gerar_base"} for depois in downloads.values())


def test_cada_arquivo_da_receita_tem_a_propria_tarefa(dags):
    dag = dags["receita"]
    downloads = [tarefa for tarefa in dag.tasks if tarefa.task_id.startswith("baixar.")]
    assert sorted(tarefa.task_display_name for tarefa in downloads) == sorted(ZIPS)
    assert dag.max_active_tasks == 3
    fila = [t.task_display_name for t in sorted(downloads, key=lambda t: -t.priority_weight)]
    assert fila[:4] == ["Estabelecimentos0.zip", "Empresas0.zip", "Socios0.zip", "Estabelecimentos1.zip"]


def test_maquina_desligada_por_semanas_roda_uma_vez_so_quando_volta(dags, monkeypatch):
    from airflow.serialization.encoders import coerce_to_core_timetable
    from airflow.timetables import trigger
    from airflow.timetables.base import DataInterval, TimeRestriction

    def dia(ano, mes, dia, hora=4):
        return pendulum.datetime(ano, mes, dia, hora, tz="America/Sao_Paulo")

    def proxima(ultima):
        intervalo = DataInterval.exact(ultima)
        return grade.next_dagrun_info(last_automated_data_interval=intervalo, restriction=restricao).run_after

    grade = coerce_to_core_timetable(dags["prefeitura_4304606"].timetable)
    restricao = TimeRestriction(earliest=None, latest=None, catchup=False)
    monkeypatch.setattr(trigger, "utcnow", lambda: dia(2027, 1, 27, 9))
    assert proxima(dia(2026, 12, 28)) == dia(2027, 1, 25)  # só a segunda-feira mais recente
    assert proxima(dia(2027, 1, 25)) == dia(2027, 2, 1)
