"""Lista nacional de empresas e pessoas punidas, publicada pela CGU.

O arquivo da CGU traz só as punições em vigor. As que saem da lista continuam no banco, com a data em que
saíram, e cada arquivo baixado fica guardado.
"""

# O texto acima aparece na página de cada DAG. Este módulo é o molde das DAGs de CEIS e CNEP.

from airflow.sdk import DAG, Asset, task

from fiscaliza.orquestracao import BANCO, DADOS, PADRAO


def lista_de_punidos(lista: str, titulo: str, saida: Asset, agenda: str) -> DAG:
    with DAG(
        lista.lower(),
        dag_display_name=titulo,
        description="Baixa a lista mais recente e grava o que mudou",
        schedule=agenda,
        tags=["carga", "nacional"],
        doc_md=__doc__,
        **PADRAO,
    ) as dag:

        @task(task_display_name="Baixar a lista")
        def baixar() -> int:
            from airflow.sdk.exceptions import AirflowSkipException

            from fiscaliza import banco, carga
            from fiscaliza.coletores import cgu

            motor = banco.abrir(BANCO)
            periodo = cgu.data_disponivel(lista)
            if carga.sancoes_gravadas(motor, lista, periodo):
                raise AirflowSkipException(f"A lista de {periodo} já está no banco")
            return carga.baixar_sancoes(motor, lista, periodo, DADOS)

        @task(task_display_name="Gravar no banco", outlets=[saida])
        def gravar(coleta_id: int) -> dict:
            from dataclasses import asdict

            from fiscaliza import banco, carga

            return asdict(carga.gravar_sancoes(banco.abrir(BANCO), coleta_id, DADOS))

        gravar(baixar())
    return dag
