"""DAGs do Airflow. Cada tarefa chama um comando do programa, que também funciona sem o Airflow.

Uma DAG por prefeitura do `prefeituras.toml`, as listas de punidos, a base da Receita e o cruzamento, que roda
sempre que chega dado novo. Este arquivo roda no ambiente do Airflow, que não tem as dependências do programa.
"""

import os
import shlex
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset, AssetAny

RAIZ = Path(__file__).resolve().parents[1]
sys.path.append(str(RAIZ))

from fiscaliza import cadastro  # noqa: E402

PYTHON = os.environ.get("FISCALIZA_PYTHON", str(RAIZ / ".venv/bin/python"))
FALTAM_DADOS = 3  # o mesmo de fiscaliza/__main__.py
PADRAO = {
    "start_date": datetime(2026, 12, 1, tzinfo=ZoneInfo("America/Sao_Paulo")),
    "catchup": False,
    "max_active_runs": 1,
}


def tarefa(nome: str, *argumentos: str, **opcoes) -> BashOperator:
    # O SQLite aceita uma gravação por vez. O pool "banco" tem uma vaga só e vale para todas as DAGs.
    padrao = {
        "pool": "banco",
        "retries": 2,
        "retry_delay": timedelta(minutes=15),
        "execution_timeout": timedelta(hours=2),
    }
    return BashOperator(
        task_id=nome,
        bash_command=shlex.join([PYTHON, "-m", "fiscaliza", *argumentos]),
        cwd=str(RAIZ),
        **(padrao | opcoes),
    )


dados_do_cruzamento = [Asset("sancoes")]

for prefeitura in cadastro.carregar(RAIZ / "prefeituras.toml").values():
    dados = Asset(f"prefeitura_{prefeitura.ibge}")
    dados_do_cruzamento.append(dados)
    with DAG(
        f"prefeitura_{prefeitura.ibge}",
        dag_display_name=f"{prefeitura.nome}/{prefeitura.uf} ({prefeitura.ibge})",
        description="Contratos e folha mais recentes do portal",
        schedule="0 4 * * 1",
        tags=["prefeitura", prefeitura.provedor],
        **PADRAO,
    ):
        for conjunto in prefeitura.paginas:
            tarefa(f"coletar_{conjunto}", "coletar", prefeitura.ibge, "--ultimo", conjunto, outlets=[dados])

with DAG(
    "sancoes",
    dag_display_name="Empresas e pessoas punidas (CEIS e CNEP)",
    schedule="0 3 * * 1",
    tags=["nacional"],
    **PADRAO,
):
    tarefa("baixar", "sancoes", outlets=[Asset("sancoes")])

with DAG(
    "receita",
    dag_display_name="Base de CNPJ da Receita Federal",
    description="Confere toda semana e só baixa quando há um mês novo completo",
    schedule="0 1 * * 0",
    tags=["nacional"],
    **PADRAO,
):
    # Grava num arquivo próprio, então não ocupa a vaga do banco.
    opcoes = {"pool": "default_pool", "execution_timeout": timedelta(hours=12)}
    # Uma nova tentativa retoma o download de onde parou.
    baixar = tarefa("baixar", "receita", "--so-baixar", **opcoes, retry_delay=timedelta(hours=1))
    baixar >> tarefa("gerar_base", "receita", **opcoes)

with DAG(
    "cruzamento",
    dag_display_name="Cruzamento dos dados",
    description="Executa as regras sempre que chega dado novo",
    schedule=AssetAny(*dados_do_cruzamento),
    tags=["regras"],
    **PADRAO,
):
    tarefa("cruzar", "cruzar", skip_on_exit_code=FALTAM_DADOS)
