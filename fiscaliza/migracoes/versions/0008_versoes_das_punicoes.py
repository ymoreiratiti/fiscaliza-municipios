"""Guarda cada versão de uma punição, como já acontece com os contratos.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sancao_versao",
        sa.Column("sancao_id", sa.Integer(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.Column("coleta_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["coleta_id"], ["coleta.id"], name=op.f("fk_sancao_versao_coleta_id")),
        sa.ForeignKeyConstraint(["sancao_id"], ["sancao.id"], name=op.f("fk_sancao_versao_sancao_id")),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_sancao_versao_registro_id")
        ),
        sa.PrimaryKeyConstraint("sancao_id", "registro_id", name=op.f("pk_sancao_versao")),
    )
    # O que já está no banco é a primeira versão conhecida de cada punição.
    op.execute("""
        INSERT INTO sancao_versao (sancao_id, registro_id, coleta_id)
        SELECT s.id, s.registro_id, a.coleta_id
        FROM sancao s JOIN registro_bruto r ON r.id = s.registro_id
        JOIN arquivo_origem a ON a.id = r.arquivo_id
    """)


def downgrade() -> None:
    op.drop_table("sancao_versao")
