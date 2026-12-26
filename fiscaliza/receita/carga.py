"""Transforma os zips da Receita num arquivo DuckDB pronto para consulta."""

import fcntl
import zipfile
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from fiscaliza.receita.config import Config
from fiscaliza.receita.fonte import Arquivo, ErroNaFonte, Receita
from fiscaliza.receita.layout import TABELAS, ZIPS, Tabela, nome_para_busca

PONTEIRO = "atual.txt"
# Acima disso o formato provavelmente mudou, e é melhor manter a base antiga.
MAXIMO_DE_REJEITADAS = 0.0001


class ErroNaCarga(RuntimeError):
    pass


def base_atual(pasta: Path) -> Path | None:
    ponteiro = pasta / PONTEIRO
    if not ponteiro.exists():
        return None
    base = pasta / ponteiro.read_text().strip()
    return base if base.is_file() else None


def _trocar_base(pasta: Path, nova: Path) -> None:
    temporario = pasta / (PONTEIRO + ".tmp")
    temporario.write_text(nova.name)
    temporario.replace(pasta / PONTEIRO)


@contextmanager
def _exclusivo(pasta: Path) -> Iterator[None]:
    with (pasta / "atualizar.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ErroNaCarga("Já existe uma atualização em andamento.") from None
        yield


def _extrair(zip_: Path, destino: Path) -> None:
    """Extrai convertendo de ISO-8859-1 para UTF-8 e tirando bytes nulos, que quebram a leitura do CSV."""
    with zipfile.ZipFile(zip_) as z:
        membros = [m for m in z.infolist() if not m.is_dir()]
        if len(membros) != 1:
            raise ErroNaCarga(f"{zip_.name}: esperava um arquivo dentro do zip e há {len(membros)}.")
        # Ler até o fim também confere o CRC do zip.
        with z.open(membros[0]) as origem, destino.open("wb") as saida:
            while bloco := origem.read(8 << 20):
                saida.write(bloco.replace(b"\0", b"").decode("latin-1").encode())


def _criar_tabelas(con: duckdb.DuckDBPyConnection) -> None:
    for t in TABELAS:
        vazia = ", ".join(f"NULL::VARCHAR AS {c}" for c in t.colunas)
        con.execute(f"CREATE TABLE {t.nome} AS SELECT {t.select} FROM (SELECT {vazia}) LIMIT 0")
    con.execute(
        "CREATE TABLE arquivos (nome VARCHAR, tamanho BIGINT, modificado VARCHAR, linhas BIGINT,"
        " rejeitadas BIGINT)"
    )
    con.execute("CREATE TABLE linhas_rejeitadas (arquivo VARCHAR, linha BIGINT, erro VARCHAR)")


def _carregar_csv(con: duckdb.DuckDBPyConnection, t: Tabela, csv: Path, arquivo: Arquivo) -> tuple[int, int]:
    colunas = "{" + ", ".join(f"'{c}': 'VARCHAR'" for c in t.colunas) + "}"
    # Cada parte entra ordenada pelo CNPJ. Assim o DuckDB pula quase todos os blocos numa busca,
    # sem precisar de índice, que não caberia na memória de uma máquina comum.
    linhas = con.execute(
        f"""INSERT INTO {t.nome} SELECT {t.select}
            FROM read_csv(?, auto_detect = false, header = false, delim = ';', quote = '"', escape = '"',
                          columns = {colunas}, store_rejects = true)
            ORDER BY {t.ordem}""",
        [str(csv)],
    ).fetchone()[0]
    con.execute(
        "INSERT INTO linhas_rejeitadas"
        " SELECT ?, line, any_value(error_message) FROM reject_errors GROUP BY line",
        [arquivo.nome],
    )
    rejeitadas = con.execute(
        "SELECT count(*) FROM linhas_rejeitadas WHERE arquivo = ?", [arquivo.nome]
    ).fetchone()[0]
    con.execute("DROP TABLE reject_errors; DROP TABLE reject_scans")
    con.execute(
        "INSERT INTO arquivos VALUES (?, ?, ?, ?, ?)",
        [arquivo.nome, arquivo.tamanho, arquivo.modificado, linhas, rejeitadas],
    )
    return linhas, rejeitadas


def _conferir(con: duckdb.DuckDBPyConnection) -> None:
    carregados = {nome for (nome,) in con.execute("SELECT nome FROM arquivos").fetchall()}
    if faltando := [z for z in ZIPS if z not in carregados]:
        raise ErroNaCarga(f"Não foram carregados: {', '.join(faltando)}.")
    for t in TABELAS:
        if not con.execute(f"SELECT count(*) FROM {t.nome}").fetchone()[0]:
            raise ErroNaCarga(f"A tabela {t.nome} ficou vazia.")
    linhas, rejeitadas = con.execute("SELECT sum(linhas), sum(rejeitadas) FROM arquivos").fetchone()
    if rejeitadas > linhas * MAXIMO_DE_REJEITADAS:
        raise ErroNaCarga(f"{rejeitadas} linhas não puderam ser lidas. O formato pode ter mudado.")


def gerar_base(
    config: Config,
    mes: str,
    arquivos: dict[str, Arquivo],
    zips: Iterable[Path],
    avisar: Callable[[str], None] = print,
) -> Path:
    """Gera a base num arquivo à parte e só troca a que está em uso depois de conferir tudo.

    Os zips podem vir em qualquer ordem, então cada um entra assim que termina de baixar.
    """
    faltando = [z for z in ZIPS if z not in arquivos]
    if faltando:
        raise ErroNaFonte(f"A carga {mes} está incompleta. Faltam: {', '.join(faltando)}.")

    nova = config.pasta / f"cnpj-{mes}-{datetime.now(UTC):%Y%m%d%H%M%S}.duckdb"
    temporaria = config.pasta / "carga.duckdb.tmp"
    csv = config.pasta / "carga.csv"
    trabalho = config.pasta / "carga.duckdb.trabalho"

    def limpar() -> None:
        for p in (temporaria, temporaria.with_name(temporaria.name + ".wal"), csv):
            p.unlink(missing_ok=True)

    limpar()
    try:
        with duckdb.connect(str(temporaria)) as con:
            con.execute(f"SET memory_limit = '{config.memoria}'")
            con.execute(f"SET temp_directory = '{trabalho}'")
            _criar_tabelas(con)
            tabela_do_zip = {z: t for t in TABELAS for z in t.zips}
            for feitos, zip_ in enumerate(zips, 1):
                nome = zip_.name
                try:
                    _extrair(zip_, csv)
                except zipfile.BadZipFile as erro:
                    zip_.unlink()  # para a próxima execução baixar de novo
                    raise ErroNaCarga(f"{nome} veio corrompido. Rode o comando outra vez.") from erro
                linhas, rejeitadas = _carregar_csv(con, tabela_do_zip[nome], csv, arquivos[nome])
                csv.unlink()
                aviso = f", {rejeitadas} ilegíveis" if rejeitadas else ""
                avisar(f"[{feitos}/{len(ZIPS)}] {nome}: {linhas} linhas{aviso}")
            # A carga de 12/2026 repete uma empresa numa linha sem nome, que duplicaria os resultados.
            con.execute("""DELETE FROM empresas WHERE razao_social IS NULL AND cnpj_basico IN
                           (SELECT cnpj_basico FROM empresas GROUP BY 1 HAVING count(*) > 1)""")
            _conferir(con)
            avisar("Preparando a busca por sócio")
            con.execute(
                f"""CREATE TABLE socios_por_nome AS
                    SELECT {nome_para_busca("nome")} AS nome_busca, documento, cnpj_basico, qualificacao,
                           data_entrada
                    FROM socios WHERE nome IS NOT NULL ORDER BY nome_busca, documento"""
            )
            con.execute(
                "CREATE TABLE carga AS SELECT ? AS referencia, ? AS fonte, ?::TIMESTAMP AS gerada_em",
                [mes, config.pagina_da_fonte, datetime.now(UTC).replace(tzinfo=None)],
            )
        temporaria.replace(nova)
    finally:
        limpar()
    _trocar_base(config.pasta, nova)
    return nova


def atualizar(
    config: Config,
    mes: str | None = None,
    forcar: bool = False,
    manter_zips: bool = False,
    so_baixar: bool = False,
    avisar: Callable[[str], None] = print,
) -> Path | None:
    """Carrega o mês completo mais novo. `so_baixar` deixa os zips prontos para a próxima chamada."""
    config.pasta.mkdir(parents=True, exist_ok=True)
    with _exclusivo(config.pasta):
        receita = Receita(config)
        mes = mes or receita.mes_completo_mais_novo()
        anterior = base_atual(config.pasta)
        if anterior and anterior.name.startswith(f"cnpj-{mes}-") and not forcar:
            avisar(f"A base já está na carga {mes}.")
            return anterior

        arquivos = receita.arquivos(mes)
        pasta_zips = config.pasta / "zips" / mes
        pasta_zips.mkdir(parents=True, exist_ok=True)
        total = sum(a.tamanho for a in arquivos.values())
        avisar(f"Carga {mes}: {len(arquivos)} arquivos, {total / 1e9:.1f} GB")

        def baixar(arquivo: Arquivo) -> Path:
            destino = pasta_zips / arquivo.nome
            receita.baixar(mes, arquivo, destino, avisar)
            return destino

        # As tabelas pequenas saem primeiro, para a carga começar logo. Depois vêm os maiores, porque um deles
        # sozinho leva quase o tempo de todos os outros.
        fila = ThreadPoolExecutor(config.downloads)
        try:
            ordem = sorted(arquivos.values(), key=lambda a: (a.tamanho > 10**6, -a.tamanho))
            baixados = as_completed([fila.submit(baixar, a) for a in ordem])
            if so_baixar:
                for feitos, baixado in enumerate(baixados, 1):
                    avisar(f"[{feitos}/{len(ZIPS)}] {baixado.result().name} baixado")
                return None
            nova = gerar_base(config, mes, arquivos, (b.result() for b in baixados), avisar)
        finally:
            receita.cancelar()
            fila.shutdown(cancel_futures=True)
        # Quem estiver com a base antiga aberta continua lendo até fechar.
        for velha in config.pasta.glob("cnpj-*.duckdb"):
            if velha != nova:
                velha.unlink()
        if not manter_zips:
            for z in pasta_zips.iterdir():
                z.unlink()
            pasta_zips.rmdir()
        avisar(f"Base {mes} pronta: {nova.stat().st_size / 1e9:.1f} GB")
        return nova
