"""Abertura do banco SQLite e atualização do esquema."""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from sqlalchemy import Connection, Engine, create_engine, event, inspect, select
from sqlalchemy.orm import Session

from fiscaliza.cadastro import PROVEDORES, Prefeitura
from fiscaliza.modelos import Fonte, Provedor
from fiscaliza.modelos import Prefeitura as PrefeituraNoBanco
from fiscaliza.normalizar import nome_busca


def criar_motor(caminho: Path, chaves_estrangeiras: bool = True) -> Engine:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    motor = create_engine(f"sqlite:///{caminho}")

    # O sqlite3 do Python não abre transação antes de CREATE ou ALTER. Com o BEGIN explícito, uma
    # migration que falha no meio é desfeita por inteiro.
    @event.listens_for(motor, "connect")
    def _ao_conectar(conexao: sqlite3.Connection, _) -> None:
        conexao.isolation_level = None
        conexao.create_function("nome_busca", 1, lambda nome: nome and nome_busca(nome), deterministic=True)
        conexao.execute(f"PRAGMA foreign_keys = {'ON' if chaves_estrangeiras else 'OFF'}")
        if not chaves_estrangeiras:
            # Deixa uma migration recriar uma tabela usada por views sem ter de apagar as views.
            conexao.execute("PRAGMA legacy_alter_table = ON")

    @event.listens_for(motor, "begin")
    def _ao_iniciar(conexao) -> None:
        conexao.exec_driver_sql("BEGIN")

    return motor


def abrir(caminho: Path) -> Engine:
    """Abre o banco, criando ou atualizando as tabelas se for preciso."""
    _atualizar_esquema(caminho)
    return criar_motor(caminho)


def configuracao(conexao: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migracoes")).replace("%", "%%"))
    config.attributes["connection"] = conexao
    return config


def _atualizar_esquema(caminho: Path) -> None:
    # Recriar uma tabela referenciada por outras exige chaves desligadas; a conferência vem no fim.
    motor = criar_motor(caminho, chaves_estrangeiras=False)
    try:
        with motor.begin() as conexao:
            tabelas = inspect(conexao).get_table_names()
            if "coleta" in tabelas and "alembic_version" not in tabelas:
                raise RuntimeError(
                    f"O banco {caminho} é anterior às migrations. "
                    "Guarde ou apague esse arquivo e colete de novo"
                )
            command.upgrade(configuracao(conexao), "head")
            if conexao.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("A atualização deixaria registros sem a origem; nada foi alterado")
    except CommandError as erro:
        raise RuntimeError(f"Não foi possível atualizar o banco {caminho}: {erro}") from erro
    finally:
        motor.dispose()


def registrar_fonte(sessao: Session, prefeitura: Prefeitura) -> Fonte:
    """Grava a prefeitura e o portal dela, e devolve a fonte."""
    provedor = sessao.scalar(select(Provedor).where(Provedor.codigo == prefeitura.provedor))
    if provedor is None:
        provedor = Provedor(codigo=prefeitura.provedor, nome=PROVEDORES[prefeitura.provedor])
        sessao.add(provedor)
    sessao.merge(
        PrefeituraNoBanco(ibge=prefeitura.ibge, nome=prefeitura.nome, uf=prefeitura.uf, cnpj=prefeitura.cnpj)
    )
    codigo = f"portal-{prefeitura.codigo}"
    fonte = sessao.scalar(select(Fonte).where(Fonte.codigo == codigo))
    if fonte is None:
        fonte = Fonte(codigo=codigo, prefeitura_ibge=prefeitura.ibge)
        sessao.add(fonte)
    fonte.provedor = provedor
    fonte.url_base = prefeitura.url_base
    fonte.config_json = dict(prefeitura.paginas)
    sessao.flush()
    return fonte


def registrar_fonte_nacional(sessao: Session, codigo: str, url_base: str) -> Fonte:
    """Grava uma fonte que não é de uma prefeitura, como as listas da CGU."""
    fonte = sessao.scalar(select(Fonte).where(Fonte.codigo == codigo))
    if fonte is None:
        fonte = Fonte(codigo=codigo, url_base=url_base)
        sessao.add(fonte)
        sessao.flush()
    return fonte
