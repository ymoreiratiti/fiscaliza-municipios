"""Coleta os contratos e a folha da prefeitura.

As tarefas de baixar guardam o arquivo como veio, em `dados/`. As de gravar leem esse arquivo e
podem ser repetidas sem baixar de novo e sem duplicar dados.
"""

# O texto acima aparece na página de cada DAG. Este módulo é o molde: há uma função por provedor de portal, e
# cada arquivo de dags/prefeituras/ chama a do seu. É lido junto com as DAGs, então os imports pesados ficam
# dentro das tarefas.

import re
from datetime import timedelta
from pathlib import Path

from airflow.sdk import DAG, Asset, AssetAll, AssetAny, Param, task, task_group

from fiscaliza.cadastro import Prefeitura
from fiscaliza.orquestracao import BANCO, CEIS, CNEP, CNPJ, DADOS, MES, PADRAO

# Código de cada regra e se ela usa o cadastro da Receita, como diz a linha "-- precisa" do arquivo.
REGRAS = {
    arquivo.stem: re.search(r"^-- precisa: .*\breceita\b", arquivo.read_text(encoding="utf-8"), re.MULTILINE)
    is not None
    for arquivo in sorted(Path(__file__).with_name("regras").glob("*.sql"))
}
SOBRE_AS_REGRAS = """Executa as regras com os dados de uma prefeitura.

Roda sozinha quando chegam contratos ou licitações da prefeitura, listas novas de punidos ou um mês novo da
Receita. Uma regra sem todos os dados de que precisa é pulada, e roda quando eles chegarem.
"""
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


def coletar(prefeitura: Prefeitura, conjunto: str, opcao: str, saidas: list[Asset]) -> None:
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

    @task(task_display_name="Gravar no banco", outlets=saidas)
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_conjunto(banco.abrir(BANCO), prefeitura, coleta_id, DADOS))

    gravar(baixar(escolher_periodo()))


@task_group(group_id="cadastros")
def consultar_receita(ibge: str) -> None:
    @task(task_display_name="Procurar as empresas na Receita")
    def baixar(ibge: str) -> int:
        from airflow.sdk.exceptions import AirflowSkipException

        from fiscaliza import banco, carga

        try:
            coleta_id = carga.baixar_cadastros(banco.abrir(BANCO), ibge, DADOS)
        except carga.SemBaseDaReceita as erro:
            # Na primeira vez, a carga da Receita ainda está rodando. Ela dispara esta DAG quando termina.
            raise AirflowSkipException(str(erro)) from erro
        if coleta_id is None:
            raise AirflowSkipException("Todas as empresas já estão no banco com a base em uso")
        return coleta_id

    @task(task_display_name="Gravar no banco")
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_cadastros(banco.abrir(BANCO), coleta_id, DADOS))

    gravar(baixar(ibge))


@task_group(group_id="tipos")
def ler_os_pdfs(prefeitura: Prefeitura) -> None:
    """Acha no PDF o tipo de contratação dos contratos que o tribunal de contas não informa."""

    @task(task_display_name="Baixar os PDFs que faltam", execution_timeout=timedelta(hours=3))
    def baixar() -> int:
        from airflow.sdk.exceptions import AirflowSkipException

        from fiscaliza import banco, carga

        coleta_id = carga.baixar_pdfs(banco.abrir(BANCO), prefeitura, DADOS)
        if coleta_id is None:
            raise AirflowSkipException("Nenhum contrato sem tipo tem PDF novo")
        return coleta_id

    @task(task_display_name="Achar o tipo e gravar")
    def gravar(coleta_id: int) -> dict:
        from dataclasses import asdict

        from fiscaliza import banco, carga

        return asdict(carga.gravar_pdfs(banco.abrir(BANCO), coleta_id, DADOS))

    gravar(baixar())


@task(task_display_name="Resumo do banco", trigger_rule="none_failed")
def resumir(ibge: str) -> list[str]:
    from fiscaliza import banco, resumo

    linhas = list(resumo.resumir(banco.abrir(BANCO), ibge))
    print("\n".join(linhas))
    return linhas


# Dado que ainda não chegou pula a consulta à Receita, e isso não pode pular a regra.
@task(trigger_rule="none_failed")
def executar_regra(codigo: str, ibge: str) -> dict[str, int]:
    from airflow.sdk.exceptions import AirflowSkipException

    from fiscaliza import banco, cruzar

    motor = banco.abrir(BANCO)
    regra = next(r for r in cruzar.carregar() if r.codigo == codigo)
    if faltam := cruzar.dados_que_faltam(motor, regra, ibge):
        raise AirflowSkipException(f"Falta coletar: {', '.join(faltam)}. A regra roda quando chegar.")
    resultado = cruzar.cruzar(motor, regra, ibge)
    for linha in cruzar.relatar(motor, resultado):
        print(linha)
    return {"achados": resultado.achados, "novos": resultado.novos, "nao_avaliados": resultado.nao_avaliados}


def criar_dags(prefeitura: Prefeitura, agenda: str) -> tuple[DAG, DAG]:
    """A DAG que coleta e a que procura inconsistências, separadas para cada uma ter o próprio histórico."""
    ibge, nome = prefeitura.ibge, f"{prefeitura.nome}/{prefeitura.uf} ({prefeitura.ibge})"
    contratos_novos = Asset(f"contratos_{ibge}")
    licitacoes_novas = Asset(f"licitacoes_{ibge}")
    with DAG(
        f"prefeitura_{ibge}",
        dag_display_name=nome,
        description="Coleta os contratos e a folha",
        schedule=agenda,
        tags=["carga", "prefeitura", prefeitura.provedor],
        params=OPCOES,
        doc_md=__doc__,
        **PADRAO,
    ) as carga:
        resumo = resumir(ibge)
        for grupo, conjunto, opcao, saidas in (
            ("contratos", "contratos", "ano", [contratos_novos]),
            ("folha", "servidores", "mes", []),
        ):
            if conjunto in prefeitura.paginas:
                task_group(group_id=grupo)(coletar)(prefeitura, conjunto, opcao, saidas) >> resumo

    with DAG(
        f"inconsistencias_{ibge}",
        dag_display_name=f"Inconsistências em {nome}",
        description="Executa as regras quando chega dado novo da prefeitura ou de uma fonte nacional",
        # CEIS e CNEP chegam com minutos de diferença. Esperar as duas evita rodar duas vezes seguidas.
        schedule=AssetAny(contratos_novos, licitacoes_novas, AssetAll(CEIS, CNEP), CNPJ),
        tags=["inconsistências", "prefeitura"],
        doc_md=SOBRE_AS_REGRAS,
        **PADRAO,
    ) as inconsistencias:
        cadastros = consultar_receita(ibge)
        if "contratos" in prefeitura.paginas:
            ler_os_pdfs(prefeitura)
        for codigo, usa_a_receita in REGRAS.items():
            regra = executar_regra.override(task_id=codigo)(codigo, ibge)
            if usa_a_receita:
                cadastros >> regra
    return carga, inconsistencias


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
) -> tuple[DAG, DAG]:
    """Portal da Ábaco. Os nomes das páginas variam entre prefeituras, e uma página vazia não é coletada."""
    paginas = {"contratos": pagina_contratos, "servidores": pagina_servidores}
    paginas = {conjunto: pagina for conjunto, pagina in paginas.items() if pagina}
    return criar_dags(Prefeitura(ibge, nome, uf, cnpj, "abaco", url, paginas), agenda)
