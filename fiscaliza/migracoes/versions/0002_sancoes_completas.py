"""sancoes completas"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    with op.batch_alter_table("execucao", schema=None) as batch_op:
        batch_op.add_column(sa.Column("nao_avaliados", sa.Integer(), nullable=True))

    with op.batch_alter_table("sancao", schema=None) as batch_op:
        batch_op.add_column(sa.Column("codigo", sa.Text(), nullable=False))
        batch_op.add_column(sa.Column("fundamento", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("orgao", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("orgao_uf", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("orgao_esfera", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("ultima_coleta_id", sa.Integer(), nullable=False))
        batch_op.add_column(sa.Column("sumiu_em", sa.Text(), nullable=True))
        batch_op.alter_column("registro_id", existing_type=sa.INTEGER(), nullable=False)
        batch_op.create_index("sancao_pessoa", ["pessoa_id"], unique=False)
        batch_op.create_unique_constraint(batch_op.f("uq_sancao_lista_codigo"), ["lista", "codigo"])
        batch_op.create_foreign_key(
            batch_op.f("fk_sancao_ultima_coleta_id"), "coleta", ["ultima_coleta_id"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("sancao", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_sancao_ultima_coleta_id"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f("uq_sancao_lista_codigo"), type_="unique")
        batch_op.drop_index("sancao_pessoa")
        batch_op.alter_column("registro_id", existing_type=sa.INTEGER(), nullable=True)
        batch_op.drop_column("sumiu_em")
        batch_op.drop_column("ultima_coleta_id")
        batch_op.drop_column("orgao_esfera")
        batch_op.drop_column("orgao_uf")
        batch_op.drop_column("orgao")
        batch_op.drop_column("fundamento")
        batch_op.drop_column("codigo")

    with op.batch_alter_table("execucao", schema=None) as batch_op:
        batch_op.drop_column("nao_avaliados")
