"""Transforma os zips da Receita num arquivo DuckDB pronto para consulta."""

import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from fiscaliza.receita.config import Config
from fiscaliza.receita.fonte import Arquivo, ErroNaFonte
from fiscaliza.receita.layout import TABELAS, ZIPS, Tabela, nome_para_busca

PONTEIRO = "atual.txt"
# Acima disso o formato provavelmente mudou, e é melhor manter a base antiga.
MAXIMO_DE_REJEITADAS = 0.0001


class ErroNaCarga(RuntimeError):
    pass


class FaltamZips(ErroNaCarga):
    """Os downloads terminaram, mas os arquivos não estão mais na pasta."""


def base_atual(pasta: Path) -> Path | None:
    ponteiro = pasta / PONTEIRO
    if not ponteiro.exists():
        return None
    base = pasta / ponteiro.read_text().strip()
    return base if base.is_file() else None


def mes_carregado(pasta: Path) -> str | None:
    base = base_atual(pasta)
    return base.name.removeprefix("cnpj-")[:7] if base else None


def pasta_dos_zips(pasta: Path, mes: str) -> Path:
    return pasta / "zips" / mes


def conferir_zip(zip_: Path) -> None:
    """Lê o zip inteiro. Se veio corrompido, apaga, para a próxima tentativa baixar de novo."""
    try:
        with zipfile.ZipFile(zip_) as z:
            ruim = z.testzip()
    except zipfile.BadZipFile:
        ruim = zip_.name
    if ruim:
        zip_.unlink()
        raise ErroNaCarga(f"{zip_.name} veio corrompido.")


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
) -> Path:
    """Gera e confere a base num arquivo à parte, sem mexer na que está em uso."""
    faltando = [z for z in ZIPS if z not in arquivos]
    if faltando:
        raise ErroNaFonte(f"A carga {mes} está incompleta. Faltam: {', '.join(faltando)}.")
    zips = pasta_dos_zips(config.pasta, mes)
    if sumiram := [z for z in ZIPS if not (zips / z).is_file()]:
        raise FaltamZips(
            f"Não estão mais em {zips}: {', '.join(sumiram)}. Use Clear na tarefa Baixar o arquivo, com"
            " Downstream marcado. Os que estão na pasta não são baixados de novo."
        )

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
            for feitos, (nome, arquivo) in enumerate(arquivos.items(), 1):
                _extrair(zips / nome, csv)
                linhas, rejeitadas = _carregar_csv(con, tabela_do_zip[nome], csv, arquivo)
                csv.unlink()
                aviso = f", {rejeitadas} ilegíveis" if rejeitadas else ""
                print(f"[{feitos}/{len(ZIPS)}] {nome}: {linhas} linhas{aviso}")
            # A carga de 12/2026 repete uma empresa numa linha sem nome, que duplicaria os resultados.
            con.execute("""DELETE FROM empresas WHERE razao_social IS NULL AND cnpj_basico IN
                           (SELECT cnpj_basico FROM empresas GROUP BY 1 HAVING count(*) > 1)""")
            _conferir(con)
            print("Preparando a busca por sócio")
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
    return nova


def trocar_base(config: Config, mes: str, nova: str) -> None:
    """Põe a base nova em uso e apaga a antiga e os zips. Quem está com a antiga aberta lê até fechar."""
    if not (config.pasta / nova).is_file():
        raise ErroNaCarga(f"A base {nova} não existe.")
    temporario = config.pasta / (PONTEIRO + ".tmp")
    temporario.write_text(nova)
    temporario.replace(config.pasta / PONTEIRO)
    for velha in config.pasta.glob("cnpj-*.duckdb"):
        if velha.name != nova:
            velha.unlink()
    shutil.rmtree(pasta_dos_zips(config.pasta, mes), ignore_errors=True)
