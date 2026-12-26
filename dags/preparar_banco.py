"""Cria o banco ou atualiza as tabelas. É disparada por implantacao/airflow.sh sempre que o Airflow liga."""

from airflow.sdk import DAG, task

from fiscaliza.orquestracao import BANCO, PADRAO

with DAG(
    "preparar_banco",
    dag_display_name="Preparar o banco",
    description="Cria o banco ou atualiza as tabelas. Roda sempre que o Airflow liga",
    schedule=None,
    tags=["banco"],
    doc_md=__doc__,
    **PADRAO,
):

    @task(task_display_name="Criar ou atualizar as tabelas")
    def atualizar_tabelas() -> None:
        from fiscaliza import banco

        banco.abrir(BANCO).dispose()
        print(f"{BANCO} está na versão deste programa")

    atualizar_tabelas()
