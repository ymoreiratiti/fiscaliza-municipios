"""Ambiente do Alembic. O programa passa a conexão; na linha de comando, usa o banco em `dados/`."""

from pathlib import Path

from alembic import context

from fiscaliza.banco import criar_motor
from fiscaliza.modelos import Base, Json


def _como_texto(tipo, objeto, _):
    """Json é só conversão no Python; a migration não deve depender do código do programa."""
    return "sa.Text()" if tipo == "type" and isinstance(objeto, Json) else False


def migrar(conexao) -> None:
    # render_as_batch: o SQLite não altera restrições, então o Alembic recria a tabela.
    context.configure(
        connection=conexao, target_metadata=Base.metadata, render_as_batch=True, render_item=_como_texto
    )
    with context.begin_transaction():
        context.run_migrations()


conexao = context.config.attributes.get("connection")
if conexao is not None:
    migrar(conexao)
else:
    caminho = Path(context.get_x_argument(as_dictionary=True).get("banco", "dados/fiscaliza.db"))
    with criar_motor(caminho, chaves_estrangeiras=False).begin() as conexao:
        migrar(conexao)
