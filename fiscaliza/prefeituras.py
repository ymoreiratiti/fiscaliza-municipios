"""Coleta os dados da prefeitura, executa as regras e resume o que há no banco.

As tarefas de baixar guardam o arquivo como veio, em `dados/`. As de gravar leem esse arquivo e
podem ser repetidas sem baixar de novo e sem duplicar dados.
"""

# O texto acima aparece na página de cada DAG. Este módulo é o molde: há uma função por provedor de portal, e
# cada arquivo de dags/prefeituras/ chama a do seu. É lido junto com as DAGs, então os imports pesados ficam
# dentro das tarefas.

from datetime import timedelta

from airflow.sdk import (
    DAG,
    Asset,
    AssetOrTimeSchedule,
    CronTriggerTimetable,
    Param,
    get_current_context,
    task,
    task_group,
)

from fiscaliza.cadastro import Prefeitura
from fiscaliza.orquestracao import BANCO, BASE_DA_RECEITA, DADOS, MES, PADRAO

LISTAS_DE_PUNIDOS = ["CEIS", "CNEP"]
OPCOES = {
    "ano": Param(
        None,
        type=["null", "string"],
        pattern=r"^20\d\d$",
        title="Ano dos contratos",
        description="AAAA. Vazio, usa o mais recente com contratos no portal.",
    ),
    "mes": Param(
        None,
        type=["null", "string"],
        pattern=MES,
        title="Mês da folha",
        description="AAAA-MM. Vazio, usa o último mês com folha publicada.",
    ),
    "completo": Param(
        False,
        type="boolean",
        title="Coleta completa",
        description="Abre de novo a página de todos os contratos. Leva cerca de 20 minutos.",
    ),
}


@task_group(group_id="punidos")
def coletar_punidos() -> None:
    @task(task_display_name="Baixar a lista", map_index_template="{{ lista }}")
    def baixar(lista: str) -> int:
        from airflow.sdk.exceptions import AirflowSkipException

        from fiscaliza import banco, carga
        from fiscaliza.coletores import cgu

        get_current_context()["lista"] = lista
        motor = banco.abrir(BANCO)
        periodo = cgu.data_disponivel(lista)
        if carga.sancoes_gravadas(motor, lista, periodo):
            raise AirflowSkipException(f"A lista {lista} de {periodo} já está no banco")
        return carga.baixar_sancoes(motor, lista, periodo, DADOS)

    @task(task_display_name="Gravar no banco")
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_sancoes(banco.abrir(BANCO), coleta_id, DADOS))

    gravar.expand(coleta_id=baixar.expand(lista=LISTAS_DE_PUNIDOS))


def coletar(prefeitura: Prefeitura, conjunto: str, opcao: str) -> None:
    """Tarefas de um conjunto. `opcao` é a escolha da tela que define o período."""

    @task(task_display_name="Escolher o período")
    def escolher_periodo(params: dict, dag_run=None) -> str:
        from fiscaliza.coletores import COLETORES

        # A data da execução, e não a de hoje, faz uma repetição escolher o mesmo período.
        dia = dag_run.run_after.date()
        return params[opcao] or COLETORES[prefeitura.provedor].ultimo_periodo(prefeitura, conjunto, dia)

    @task(task_display_name="Baixar do portal", execution_timeout=timedelta(hours=3))
    def baixar(periodo: str, params: dict) -> int:
        from fiscaliza import banco, carga

        motor = banco.abrir(BANCO)
        return carga.baixar_conjunto(motor, prefeitura, conjunto, periodo, DADOS, params["completo"])

    @task(task_display_name="Gravar no banco")
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_conjunto(banco.abrir(BANCO), prefeitura, coleta_id, DADOS))

    gravar(baixar(escolher_periodo()))


@task_group(group_id="cadastros")
def consultar_receita(ibge: str) -> None:
    @task(task_display_name="Procurar os fornecedores na Receita")
    def baixar(ibge: str) -> int:
        from airflow.sdk.exceptions import AirflowSkipException

        from fiscaliza import banco, carga

        try:
            coleta_id = carga.baixar_cadastros(banco.abrir(BANCO), ibge, DADOS)
        except carga.SemBaseDaReceita as erro:
            # Na primeira vez, a carga da Receita ainda está rodando. Ela dispara esta DAG quando termina.
            raise AirflowSkipException(str(erro)) from erro
        if coleta_id is None:
            raise AirflowSkipException("Todos os fornecedores já estão no banco com a base em uso")
        return coleta_id

    @task(task_display_name="Gravar no banco")
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_cadastros(banco.abrir(BANCO), coleta_id, DADOS))

    gravar(baixar(ibge))


@task(task_display_name="Listar as regras", trigger_rule="none_failed")
def listar_regras(ibge: str) -> list[str]:
    from fiscaliza import banco, cruzar

    cruzar.conferir_dados(banco.abrir(BANCO), ibge)
    return [regra.codigo for regra in cruzar.carregar()]


@task(task_display_name="Executar a regra", map_index_template="{{ regra }}")
def executar_regra(codigo: str) -> dict[str, int]:
    from fiscaliza import banco, cruzar

    get_current_context()["regra"] = codigo
    motor = banco.abrir(BANCO)
    regra = next(r for r in cruzar.carregar() if r.codigo == codigo)
    resultado = cruzar.cruzar(motor, regra)
    for linha in cruzar.relatar(motor, resultado):
        print(linha)
    return {"achados": resultado.achados, "novos": resultado.novos, "nao_avaliados": resultado.nao_avaliados}


@task(task_display_name="Resumo do banco")
def resumir() -> list[str]:
    from fiscaliza import banco, resumo

    linhas = list(resumo.resumir(banco.abrir(BANCO)))
    print("\n".join(linhas))
    return linhas


def criar_dag(prefeitura: Prefeitura, agenda: str) -> DAG:
    with DAG(
        f"prefeitura_{prefeitura.ibge}",
        dag_display_name=f"{prefeitura.nome}/{prefeitura.uf} ({prefeitura.ibge})",
        description="Coleta os dados, executa as regras e resume o que há no banco",
        schedule=AssetOrTimeSchedule(
            timetable=CronTriggerTimetable(agenda, timezone="America/Sao_Paulo"),
            assets=[Asset(BASE_DA_RECEITA)],
        ),
        tags=["prefeitura", prefeitura.provedor],
        params=OPCOES,
        doc_md=__doc__,
        **PADRAO,
    ) as dag:
        regras = listar_regras(prefeitura.ibge)
        resumo = resumir()
        coletar_punidos() >> regras
        executar_regra.expand(codigo=regras) >> resumo
        if "contratos" in prefeitura.paginas:
            contratos = task_group(group_id="contratos")(coletar)(prefeitura, "contratos", "ano")
            contratos >> consultar_receita(prefeitura.ibge) >> regras
            contratos >> regras
        if "servidores" in prefeitura.paginas:
            # Nenhuma regra usa a folha ainda, então uma falha nela não impede o cruzamento.
            folha = task_group(group_id="folha")(coletar)(prefeitura, "servidores", "mes")
            folha >> resumo
    return dag


def prefeitura_abaco(
    *,
    ibge: str,
    nome: str,
    uf: str,
    cnpj: str,
    url: str,
    agenda: str = "0 4 * * 1",
    pagina_contratos: str = "wmcontratos",
    pagina_servidores: str = "wmservidores?0",
) -> DAG:
    """Portal da Ábaco. Os nomes das páginas variam entre prefeituras, e uma página vazia não é coletada."""
    paginas = {"contratos": pagina_contratos, "servidores": pagina_servidores}
    paginas = {conjunto: pagina for conjunto, pagina in paginas.items() if pagina}
    return criar_dag(Prefeitura(ibge, nome, uf, cnpj, "abaco", url, paginas), agenda)
