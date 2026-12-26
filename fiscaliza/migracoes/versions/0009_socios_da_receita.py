"""Sócios dos fornecedores, copiados da Receita.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nulo nos cadastros já copiados: a próxima execução busca os sócios deles na base que está em uso.
    op.add_column("empresa", sa.Column("socios", sa.Integer(), nullable=True))
    # Nenhuma versão anterior preenchia esta tabela.
    op.drop_table("socio")
    op.create_table(
        "socio",
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("busca", sa.Text(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column("documento", sa.Text(), nullable=True),
        sa.Column("qualificacao", sa.Text(), nullable=True),
        sa.Column("entrada", sa.Text(), nullable=True),
        sa.Column("empresas", sa.Integer(), nullable=False),
        sa.Column("sobrenome", sa.Text(), nullable=True),
        sa.Column("sobrenome_socios", sa.Integer(), nullable=True),
        sa.CheckConstraint("tipo IN ('PJ','PF')", name=op.f("ck_socio_tipo")),
        sa.ForeignKeyConstraint(["empresa_id"], ["empresa.pessoa_id"], name=op.f("fk_socio_empresa_id")),
        sa.PrimaryKeyConstraint("empresa_id", "busca", name=op.f("pk_socio")),
    )
    op.create_index("socio_busca", "socio", ["busca"])


def downgrade() -> None:
    op.drop_table("socio")
    op.create_table(
        "socio",
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("qualificacao", sa.Text(), nullable=True),
        sa.Column("entrada", sa.Text(), nullable=True),
        sa.Column("referencia", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["empresa_id"], ["empresa.pessoa_id"], name=op.f("fk_socio_empresa_id")),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_socio_pessoa_id")),
        sa.PrimaryKeyConstraint("empresa_id", "pessoa_id", "referencia", name=op.f("pk_socio")),
    )
    op.drop_column("empresa", "socios")
