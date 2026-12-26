"""O que as DAGs têm em comum. É importado a cada leitura das DAGs, então não carrega nada pesado."""

import os
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.sdk import Asset

RAIZ = Path(os.environ.get("FISCALIZA_RAIZ", Path(__file__).parents[1]))
DADOS = RAIZ / "dados"
BANCO = DADOS / "fiscaliza.db"
RECEITA = DADOS / "receita-federal"

# Avisos de que chegou dado novo. As DAGs de inconsistências esperam por eles.
CEIS = Asset("ceis")
CNEP = Asset("cnep")
CNPJ = Asset("receita")

MES = r"^20\d\d-(0[1-9]|1[0-2])$"

# Vale para todas as DAGs. Uma execução por vez, e só a mais recente quando a máquina ficou desligada.
PADRAO = {
    "start_date": pendulum.datetime(2026, 12, 1, tz="America/Sao_Paulo"),
    "catchup": False,
    "max_active_runs": 1,
    "default_args": {
        "retries": 2,
        "retry_delay": timedelta(minutes=5),
        "retry_exponential_backoff": True,
        "execution_timeout": timedelta(hours=1),
    },
}
