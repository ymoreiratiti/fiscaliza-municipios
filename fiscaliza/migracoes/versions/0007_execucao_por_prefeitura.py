"""Cada regra passa a ser executada por prefeitura, para uma cidade não interferir na outra.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _criar_view(mesma_prefeitura: str) -> None:
    """Aprovado, ainda válido e com fonte para conferir. "Válido" é ter aparecido na última execução."""
    op.execute(f"""
        CREATE VIEW indicio_publicavel AS
        SELECT i.* FROM indicio i JOIN regra g ON g.id = i.regra_id AND g.ativa = 1
        WHERE (
            SELECT r.decisao FROM revisao r WHERE r.indicio_id = i.id ORDER BY r.id DESC LIMIT 1
          ) = 'aprovado'
          AND i.ultima_execucao_id = (
            SELECT max(e.id) FROM execucao e
            WHERE e.regra_id = i.regra_id {mesma_prefeitura} AND e.fim IS NOT NULL
          )
          AND EXISTS (SELECT 1 FROM indicio_fonte f WHERE f.indicio_id = i.id)
    """)


def upgrade() -> None:
    op.execute("DROP VIEW indicio_publicavel")
    with op.batch_alter_table("execucao") as tabela:
        tabela.add_column(sa.Column("prefeitura_ibge", sa.Text(), nullable=True))
        tabela.create_foreign_key(
            op.f("fk_execucao_prefeitura_ibge"), "prefeitura", ["prefeitura_ibge"], ["ibge"]
        )
    # Até aqui só havia uma prefeitura cadastrada.
    op.execute("UPDATE execucao SET prefeitura_ibge = (SELECT min(ibge) FROM prefeitura)")
    _criar_view("AND e.prefeitura_ibge = i.prefeitura_ibge")


def downgrade() -> None:
    op.execute("DROP VIEW indicio_publicavel")
    with op.batch_alter_table("execucao") as tabela:
        tabela.drop_constraint(op.f("fk_execucao_prefeitura_ibge"), type_="foreignkey")
        tabela.drop_column("prefeitura_ibge")
    _criar_view("")
