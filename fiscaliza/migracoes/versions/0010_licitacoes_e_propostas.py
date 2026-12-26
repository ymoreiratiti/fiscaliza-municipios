"""Licitações com participantes e propostas.

As tabelas `licitacao` e `participante` existiam vazias, sem nenhum coletor, e são refeitas.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _referencia(tabela: str, coluna: str, destino: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([coluna], [destino], name=op.f(f"fk_{tabela}_{coluna}"))


def upgrade() -> None:
    op.drop_table("participante")
    op.drop_table("licitacao")
    op.create_table(
        "licitacao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("chave_fonte", sa.Text(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("competitiva", sa.Integer(), nullable=True),
        sa.Column("amparo", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("ramo", sa.Text(), nullable=True),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("ultima_coleta_id", sa.Integer(), nullable=False),
        sa.Column("sumiu_em", sa.Text(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        _referencia("licitacao", "prefeitura_ibge", "prefeitura.ibge"),
        _referencia("licitacao", "fonte_id", "fonte.id"),
        _referencia("licitacao", "ultima_coleta_id", "coleta.id"),
        _referencia("licitacao", "registro_id", "registro_bruto.id"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_licitacao")),
        sa.UniqueConstraint("fonte_id", "chave_fonte", name=op.f("uq_licitacao_fonte_id_chave_fonte")),
    )
    op.create_table(
        "licitacao_versao",
        sa.Column("licitacao_id", sa.Integer(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.Column("coleta_id", sa.Integer(), nullable=False),
        _referencia("licitacao_versao", "licitacao_id", "licitacao.id"),
        _referencia("licitacao_versao", "registro_id", "registro_bruto.id"),
        _referencia("licitacao_versao", "coleta_id", "coleta.id"),
        sa.PrimaryKeyConstraint("licitacao_id", "registro_id", name=op.f("pk_licitacao_versao")),
    )
    op.create_table(
        "participante",
        sa.Column("licitacao_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("venceu", sa.Integer(), nullable=True),
        sa.Column("habilitacao", sa.Text(), nullable=True),
        _referencia("participante", "licitacao_id", "licitacao.id"),
        _referencia("participante", "pessoa_id", "pessoa.id"),
        sa.PrimaryKeyConstraint("licitacao_id", "pessoa_id", name=op.f("pk_participante")),
    )
    op.create_table(
        "proposta",
        sa.Column("licitacao_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("lote", sa.Text(), nullable=False),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("venceu", sa.Integer(), nullable=False),
        _referencia("proposta", "licitacao_id", "licitacao.id"),
        _referencia("proposta", "pessoa_id", "pessoa.id"),
        sa.PrimaryKeyConstraint("licitacao_id", "pessoa_id", "lote", name=op.f("pk_proposta")),
    )


def downgrade() -> None:
    op.execute("UPDATE contrato SET licitacao_id = NULL")
    op.drop_table("proposta")
    op.drop_table("participante")
    op.drop_table("licitacao_versao")
    op.drop_table("licitacao")
    op.create_table(
        "licitacao",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("fonte_id", sa.Integer(), nullable=False),
        sa.Column("numero", sa.Text(), nullable=False),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("amparo", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("ramo", sa.Text(), nullable=True),
        sa.Column("data", sa.Text(), nullable=True),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("registro_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["fonte_id"], ["fonte.id"], name=op.f("fk_licitacao_fonte_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_licitacao_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(
            ["registro_id"], ["registro_bruto.id"], name=op.f("fk_licitacao_registro_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_licitacao")),
        sa.UniqueConstraint(
            "fonte_id", "prefeitura_ibge", "numero", name=op.f("uq_licitacao_fonte_id_prefeitura_ibge_numero")
        ),
    )
    op.create_table(
        "participante",
        sa.Column("licitacao_id", sa.Integer(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("venceu", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["licitacao_id"], ["licitacao.id"], name=op.f("fk_participante_licitacao_id")
        ),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_participante_pessoa_id")),
        sa.PrimaryKeyConstraint("licitacao_id", "pessoa_id", name=op.f("pk_participante")),
    )
