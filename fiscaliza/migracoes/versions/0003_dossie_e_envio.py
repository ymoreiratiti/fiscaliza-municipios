"""dossie e envio"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.create_table(
        "dossie",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("regra_codigo", sa.Text(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("criado_em", sa.Text(), nullable=False),
        sa.Column("caminho", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_dossie_pessoa_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_dossie_prefeitura_ibge")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dossie")),
    )
    op.create_table(
        "envio",
        sa.Column("dossie_id", sa.Integer(), nullable=False),
        sa.Column("orgao", sa.Text(), nullable=False),
        sa.Column("enviado_em", sa.Text(), nullable=False),
        sa.Column("protocolo", sa.Text(), nullable=True),
        sa.Column("respondido_em", sa.Text(), nullable=True),
        sa.Column("resposta", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["dossie_id"], ["dossie.id"], name=op.f("fk_envio_dossie_id")),
        sa.PrimaryKeyConstraint("dossie_id", name=op.f("pk_envio")),
    )
    op.create_table(
        "dossie_indicio",
        sa.Column("dossie_id", sa.Integer(), nullable=False),
        sa.Column("indicio_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["dossie_id"], ["dossie.id"], name=op.f("fk_dossie_indicio_dossie_id")),
        sa.ForeignKeyConstraint(["indicio_id"], ["indicio.id"], name=op.f("fk_dossie_indicio_indicio_id")),
        sa.PrimaryKeyConstraint("dossie_id", "indicio_id", name=op.f("pk_dossie_indicio")),
    )


def downgrade() -> None:
    op.drop_table("dossie_indicio")
    op.drop_table("envio")
    op.drop_table("dossie")
