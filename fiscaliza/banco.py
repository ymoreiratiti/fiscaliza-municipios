"""Criação e abertura do banco SQLite."""

import json
import sqlite3
from pathlib import Path

from fiscaliza.cadastro import PROVEDORES, Prefeitura

VERSAO = 1


def abrir(caminho: Path) -> sqlite3.Connection:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    banco = sqlite3.connect(caminho)
    banco.row_factory = sqlite3.Row
    banco.execute("PRAGMA foreign_keys = ON")
    versao = banco.execute("PRAGMA user_version").fetchone()[0]
    if versao == 0:
        esquema = Path(__file__).with_name("esquema.sql").read_text(encoding="utf-8")
        banco.executescript(f"BEGIN;\n{esquema}\nPRAGMA user_version = {VERSAO};\nCOMMIT;")
    elif versao != VERSAO:
        banco.close()
        raise RuntimeError(f"Banco na versão {versao}, mas o programa espera a {VERSAO}")
    return banco


def registrar_fonte(banco: sqlite3.Connection, prefeitura: Prefeitura) -> int:
    """Grava a prefeitura e o portal dela, e devolve o id da fonte."""
    banco.execute(
        "INSERT INTO provedor (codigo, nome) VALUES (?, ?) ON CONFLICT DO NOTHING",
        (prefeitura.provedor, PROVEDORES[prefeitura.provedor]),
    )
    banco.execute(
        "INSERT INTO prefeitura (ibge, nome, uf, cnpj) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (ibge) DO UPDATE SET nome = excluded.nome, uf = excluded.uf, cnpj = excluded.cnpj",
        (prefeitura.ibge, prefeitura.nome, prefeitura.uf, prefeitura.cnpj),
    )
    return banco.execute(
        "INSERT INTO fonte (codigo, prefeitura_ibge, provedor_id, url_base, config_json)"
        " VALUES (?, ?, (SELECT id FROM provedor WHERE codigo = ?), ?, ?)"
        " ON CONFLICT (codigo) DO UPDATE SET provedor_id = excluded.provedor_id,"
        " url_base = excluded.url_base, config_json = excluded.config_json RETURNING id",
        (
            f"portal-{prefeitura.codigo}",
            prefeitura.ibge,
            prefeitura.provedor,
            prefeitura.url_base,
            json.dumps(prefeitura.paginas),
        ),
    ).fetchone()[0]
