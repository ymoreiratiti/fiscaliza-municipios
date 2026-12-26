"""Base nacional de CNPJ da Receita Federal, em `dados/receita-federal/`.

Confere toda semana e só baixa quando há um mês novo completo. Cada arquivo é uma tarefa, que retoma o
download de onde parou. A base em uso só é trocada depois que a nova foi gerada e conferida.
Antes da troca, o que mudou no cadastro das empresas vai para `historico.duckdb`.
"""

from datetime import timedelta

from airflow.sdk import DAG, Param, TaskGroup, task

from fiscaliza.orquestracao import CNPJ, MES, PADRAO, RECEITA
from fiscaliza.receita.layout import DOMINIOS, EMPRESAS, ESTABELECIMENTOS, SIMPLES, SOCIOS

GRUPOS = [
    ("estabelecimentos", "Estabelecimentos", ESTABELECIMENTOS.zips),
    ("empresas", "Empresas", EMPRESAS.zips),
    ("simples", "Simples", SIMPLES.zips),
    ("socios", "Sócios", SOCIOS.zips),
    ("codigos", "Tabelas de códigos", [nome for tabela in DOMINIOS for nome in tabela.zips]),
]
# A parte 0 é bem maior que as outras.
FILA = sorted((nome for *_, zips in GRUPOS for nome in zips), key=lambda nome: not nome.endswith("0.zip"))

with DAG(
    "receita",
    dag_display_name="Base de CNPJ da Receita Federal",
    description="Confere toda semana e só baixa quando há um mês novo completo",
    schedule="0 1 * * 0",
    # A Receita limita a velocidade de cada conexão. Três por vez deixam uma vaga para as outras DAGs.
    max_active_tasks=3,
    tags=["carga", "nacional"],
    params={
        "mes": Param(
            None,
            type=["null", "string"],
            pattern=MES,
            title="Mês da base",
            description="AAAA-MM. Vazio, usa o mais recente que esteja completo.",
        ),
        "refazer": Param(
            False,
            type="boolean",
            title="Refazer",
            description="Gera a base de novo, mesmo com o mês já carregado.",
        ),
    },
    doc_md=__doc__,
    **PADRAO,
):

    @task(task_display_name="Escolher o mês", retries=5, retry_delay=timedelta(minutes=1))
    def escolher_mes(params: dict) -> str:
        from airflow.sdk.exceptions import AirflowSkipException

        from fiscaliza.receita.carga import mes_carregado
        from fiscaliza.receita.config import Config
        from fiscaliza.receita.fonte import Receita

        mes = params["mes"] or Receita(Config(RECEITA)).mes_completo_mais_novo()
        if mes == mes_carregado(RECEITA) and not params["refazer"]:
            raise AirflowSkipException(f"A base já está no mês {mes}")
        return mes

    @task(task_display_name="Listar os arquivos", retries=5, retry_delay=timedelta(minutes=1))
    def listar_arquivos(mes: str) -> list[dict]:
        from dataclasses import asdict

        from fiscaliza.receita.config import Config
        from fiscaliza.receita.fonte import Receita

        arquivos = Receita(Config(RECEITA)).arquivos(mes).values()
        print(f"{len(arquivos)} arquivos, {sum(a.tamanho for a in arquivos) / 1e9:.1f} GB")
        return [asdict(a) for a in arquivos]

    @task(
        # A Receita derruba conexões com frequência. Cada tentativa continua de onde a anterior parou.
        retries=20,
        retry_delay=timedelta(seconds=30),
        max_retry_delay=timedelta(minutes=10),
        execution_timeout=timedelta(hours=6),
        # Os maiores começam primeiro, porque um só leva quase o tempo de todos os outros.
        weight_rule="absolute",
    )
    def baixar(nome: str, mes: str, arquivos: list[dict]) -> None:
        from fiscaliza.receita.carga import conferir_zip, pasta_dos_zips
        from fiscaliza.receita.config import Config
        from fiscaliza.receita.fonte import Arquivo, Receita

        pasta = pasta_dos_zips(RECEITA, mes)
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / nome
        arquivo = next(Arquivo(**a) for a in arquivos if a["nome"] == nome)
        Receita(Config(RECEITA)).baixar(mes, arquivo, destino)
        conferir_zip(destino)

    @task(task_display_name="Gerar e conferir a base", execution_timeout=timedelta(hours=6))
    def gerar_base(mes: str, arquivos: list[dict]) -> str:
        from airflow.sdk.exceptions import AirflowFailException

        from fiscaliza.receita import carga
        from fiscaliza.receita.config import Config
        from fiscaliza.receita.fonte import Arquivo

        por_nome = {a["nome"]: Arquivo(**a) for a in arquivos}
        try:
            return carga.gerar_base(Config(RECEITA), mes, por_nome).name
        except carga.FaltamZips as erro:
            # Tentar de novo não traz o arquivo de volta.
            raise AirflowFailException(str(erro)) from erro

    @task(task_display_name="Guardar o que mudou desde o mês anterior", execution_timeout=timedelta(hours=3))
    def comparar(mes: str, nova: str) -> dict[str, int] | None:
        from fiscaliza.receita import historico
        from fiscaliza.receita.config import Config

        totais = historico.comparar(Config(RECEITA), mes, nova)
        print("Não há mês anterior para comparar" if totais is None else totais)
        return totais

    @task(task_display_name="Pôr a base em uso", outlets=[CNPJ])
    def trocar_base(mes: str, nova: str) -> None:
        from fiscaliza.receita import carga
        from fiscaliza.receita.config import Config

        carga.trocar_base(Config(RECEITA), mes, nova)

    mes = escolher_mes()
    arquivos = listar_arquivos(mes)
    base = gerar_base(mes, arquivos)
    with TaskGroup("baixar", group_display_name="Baixar") as downloads:
        for grupo, titulo, zips in GRUPOS:
            with TaskGroup(grupo, group_display_name=titulo):
                for nome in zips:
                    baixar.override(
                        task_id=nome.removesuffix(".zip"),
                        task_display_name=nome,
                        priority_weight=len(FILA) - FILA.index(nome),
                    )(nome, mes, arquivos)
    downloads >> base
    comparar(mes, base) >> trocar_base(mes, base)
