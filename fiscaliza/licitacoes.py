"""Coleta as licitações da prefeitura, com todos os participantes, no tribunal de contas do estado.

O tribunal publica um arquivo novo por semana. A carga grava o que mudou e liga cada contrato do portal à
licitação de onde ele saiu.
"""

# O texto acima aparece na página da DAG. Há uma função por tribunal, e o arquivo da cidade chama a do seu.

from airflow.sdk import DAG, Asset, task

from fiscaliza.cadastro import Cidade
from fiscaliza.orquestracao import BANCO, DADOS, PADRAO


def licitacoes_tce_rs(
    *, ibge: str, nome: str, uf: str, cnpj: str, orgao: str, desde: int = 2025, agenda: str = "30 3 * * 1"
) -> DAG:
    """LicitaCon, do TCE-RS. `orgao` é o código no tribunal, e `desde`, o primeiro ano que interessa."""
    cidade = Cidade(ibge, nome, uf, cnpj)
    with DAG(
        f"licitacoes_{ibge}",
        dag_display_name=f"Licitações de {nome}/{uf} ({ibge})",
        description="Baixa as licitações e os participantes no LicitaCon, do TCE-RS",
        schedule=agenda,
        tags=["carga", "licitações", "tce-rs"],
        doc_md=__doc__,
        **PADRAO,
    ) as dag:

        @task(task_display_name="Baixar do TCE-RS")
        def baixar() -> int:
            from airflow.sdk.exceptions import AirflowSkipException

            from fiscaliza import banco, carga
            from fiscaliza.coletores import licitacon

            motor = banco.abrir(BANCO)
            publicado = licitacon.data_disponivel(orgao)
            if carga.licitacoes_gravadas(motor, ibge, str(desde), publicado):
                raise AirflowSkipException(f"O arquivo de {publicado} já está no banco")
            return carga.baixar_licitacoes(motor, cidade, orgao, str(desde), publicado, DADOS)

        @task(task_display_name="Gravar no banco", outlets=[Asset(f"licitacoes_{ibge}")])
        def gravar(coleta_id: int) -> dict:
            from dataclasses import asdict

            from fiscaliza import banco, carga

            return asdict(carga.gravar_licitacoes(banco.abrir(BANCO), coleta_id, DADOS))

        gravar(baixar())
    return dag
