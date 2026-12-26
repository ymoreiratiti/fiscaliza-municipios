import sqlite3

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from fiscaliza import banco as bd
from fiscaliza.modelos import Base


def test_modelos_e_migrations_descrevem_o_mesmo_banco(tmp_path):
    with bd.abrir(tmp_path / "t.db").connect() as conexao:
        contexto = MigrationContext.configure(conexao, opts={"compare_server_default": True})
        assert compare_metadata(contexto, Base.metadata) == []


def test_migrations_podem_ser_desfeitas_e_refeitas(tmp_path):
    bd.abrir(tmp_path / "t.db")
    with bd.criar_motor(tmp_path / "t.db", chaves_estrangeiras=False).begin() as conexao:
        command.downgrade(bd.configuracao(conexao), "base")
        assert inspect(conexao).get_table_names() == ["alembic_version"]
        command.upgrade(bd.configuracao(conexao), "head")


def test_banco_anterior_as_migrations_nao_e_alterado(tmp_path):
    antigo = sqlite3.connect(tmp_path / "t.db")
    antigo.execute("CREATE TABLE coleta (id INTEGER PRIMARY KEY)")
    with pytest.raises(RuntimeError, match="anterior às migrations"):
        bd.abrir(tmp_path / "t.db")
    assert antigo.execute("SELECT name FROM sqlite_master").fetchall() == [("coleta",)]


def test_banco_de_versao_mais_nova_nao_e_aberto(tmp_path):
    with bd.abrir(tmp_path / "t.db").begin() as conexao:
        conexao.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    with pytest.raises(RuntimeError, match="9999"):
        bd.abrir(tmp_path / "t.db")


def test_fonte_gravada_pelo_nome_passa_a_usar_o_codigo_do_ibge(tmp_path):
    bd.abrir(tmp_path / "t.db")
    with bd.criar_motor(tmp_path / "t.db", chaves_estrangeiras=False).begin() as conexao:
        command.downgrade(bd.configuracao(conexao), "0003")
        conexao.execute(text("INSERT INTO prefeitura (ibge, nome, uf) VALUES ('4304606', 'Canoas', 'RS')"))
        conexao.execute(
            text(
                "INSERT INTO fonte (codigo, prefeitura_ibge, url_base)"
                " VALUES ('portal-canoas', '4304606', 'u')"
            )
        )
    with bd.abrir(tmp_path / "t.db").connect() as conexao:
        assert conexao.scalar(text("SELECT codigo FROM fonte")) == "portal-4304606"


def test_caminhos_dos_originais_seguem_as_pastas_novas(tmp_path):
    antes = ["4304606/contratos-2026-coleta1.zip", "nacional/ceis-2026-12-25-coleta2.zip"]
    depois = ["prefeituras/4304606/contratos-2026-coleta1.zip", "ceis/ceis-2026-12-25-coleta2.zip"]
    consulta = text("SELECT caminho FROM arquivo_origem ORDER BY id")
    bd.abrir(tmp_path / "t.db")
    with bd.criar_motor(tmp_path / "t.db", chaves_estrangeiras=False).begin() as conexao:
        command.downgrade(bd.configuracao(conexao), "0004")
        for caminho in antes:
            conexao.execute(
                text(
                    "INSERT INTO arquivo_origem (coleta_id, url, caminho, sha256, baixado_em)"
                    " VALUES (1, 'u', :caminho, 'x', 'd')"
                ),
                {"caminho": caminho},
            )
        command.upgrade(bd.configuracao(conexao), "0005")
        assert conexao.scalars(consulta).all() == depois
        command.downgrade(bd.configuracao(conexao), "0004")
        assert conexao.scalars(consulta).all() == antes


def test_pronto_so_com_o_banco_na_versao_atual(tmp_path):
    motor = bd.criar_motor(tmp_path / "t.db")
    assert not bd.pronto(motor)
    assert not (tmp_path / "t.db").exists()
    bd.abrir(tmp_path / "t.db")
    assert bd.pronto(motor)
    with bd.criar_motor(tmp_path / "t.db", chaves_estrangeiras=False).begin() as conexao:
        command.downgrade(bd.configuracao(conexao), "0003")
    assert not bd.pronto(motor)
