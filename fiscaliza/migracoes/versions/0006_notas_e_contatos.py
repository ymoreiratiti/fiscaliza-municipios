"""Notas de confiança com a conta, gravidade da regra e contatos dos fornecedores na Receita.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

COLUNAS = "id, regra_id, chave, prefeitura_ibge, pessoa_id, resumo, valor_centavos"
EXECUCOES = "primeira_execucao_id, ultima_execucao_id"
CONVERTIDA = '"nota convertida da versão anterior do programa"'


def _recriar_indicio(colunas: list, copia: str) -> None:
    """O SQLite não muda o tipo nem o CHECK de uma coluna: cria outra tabela, copia e troca o nome."""
    op.create_table(
        "indicio_nova",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("regra_id", sa.Integer(), nullable=False),
        sa.Column("chave", sa.Text(), nullable=False),
        sa.Column("prefeitura_ibge", sa.Text(), nullable=False),
        sa.Column("pessoa_id", sa.Integer(), nullable=True),
        sa.Column("resumo", sa.Text(), nullable=False),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        *colunas,
        sa.Column("primeira_execucao_id", sa.Integer(), nullable=False),
        sa.Column("ultima_execucao_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_indicio_pessoa_id")),
        sa.ForeignKeyConstraint(
            ["prefeitura_ibge"], ["prefeitura.ibge"], name=op.f("fk_indicio_prefeitura_ibge")
        ),
        sa.ForeignKeyConstraint(
            ["primeira_execucao_id"], ["execucao.id"], name=op.f("fk_indicio_primeira_execucao_id")
        ),
        sa.ForeignKeyConstraint(["regra_id"], ["regra.id"], name=op.f("fk_indicio_regra_id")),
        sa.ForeignKeyConstraint(
            ["ultima_execucao_id"], ["execucao.id"], name=op.f("fk_indicio_ultima_execucao_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indicio")),
        sa.UniqueConstraint("regra_id", "chave", name=op.f("uq_indicio_regra_id_chave")),
    )
    op.execute(copia)
    op.drop_table("indicio")
    op.rename_table("indicio_nova", "indicio")


def upgrade() -> None:
    _recriar_indicio(
        [
            sa.Column("confianca", sa.Integer(), nullable=False),
            sa.Column("confianca_json", sa.Text(), nullable=False),
            sa.CheckConstraint("confianca BETWEEN 0 AND 100", name=op.f("ck_indicio_confianca")),
            sa.CheckConstraint("json_valid(confianca_json)", name=op.f("ck_indicio_confianca_json")),
        ],
        f"""INSERT INTO indicio_nova ({COLUNAS}, confianca, confianca_json, {EXECUCOES})
            SELECT {COLUNAS}, nota, '[[' || nota || ', {CONVERTIDA}]]', {EXECUCOES}
            FROM (SELECT *, CASE confianca WHEN 'alta' THEN 90 WHEN 'media' THEN 60 ELSE 30 END AS nota
                  FROM indicio)""",
    )
    op.add_column("regra", sa.Column("gravidade", sa.Integer(), nullable=False, server_default=sa.text("0")))
    # Nenhuma versão anterior preenchia esta tabela.
    op.drop_table("empresa")
    op.create_table(
        "empresa",
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("abertura", sa.Text(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=True),
        sa.Column("cnae", sa.Text(), nullable=True),
        sa.Column("referencia", sa.Text(), nullable=False),
        sa.Column("registro_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_empresa_pessoa_id")),
        sa.ForeignKeyConstraint(["registro_id"], ["registro_bruto.id"], name=op.f("fk_empresa_registro_id")),
        sa.PrimaryKeyConstraint("pessoa_id", name=op.f("pk_empresa")),
    )
    op.create_table(
        "contato",
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.Text(), nullable=False),
        sa.Column("busca", sa.Text(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("empresas", sa.Integer(), nullable=False),
        sa.CheckConstraint("tipo IN ('email','telefone','endereco','predio')", name=op.f("ck_contato_tipo")),
        sa.ForeignKeyConstraint(["empresa_id"], ["empresa.pessoa_id"], name=op.f("fk_contato_empresa_id")),
        sa.PrimaryKeyConstraint("empresa_id", "tipo", "busca", name=op.f("pk_contato")),
    )
    op.create_index("contato_busca", "contato", ["tipo", "busca"])


def downgrade() -> None:
    op.drop_table("contato")
    op.drop_table("empresa")
    op.create_table(
        "empresa",
        sa.Column("pessoa_id", sa.Integer(), nullable=False),
        sa.Column("abertura", sa.Text(), nullable=True),
        sa.Column("situacao", sa.Text(), nullable=True),
        sa.Column("cnae", sa.Text(), nullable=True),
        sa.Column("endereco_busca", sa.Text(), nullable=True),
        sa.Column("referencia", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["pessoa_id"], ["pessoa.id"], name=op.f("fk_empresa_pessoa_id")),
        sa.PrimaryKeyConstraint("pessoa_id", name=op.f("pk_empresa")),
    )
    op.drop_column("regra", "gravidade")
    _recriar_indicio(
        [
            sa.Column("confianca", sa.Text(), nullable=False),
            sa.CheckConstraint("confianca IN ('alta','media','baixa')", name=op.f("ck_indicio_confianca")),
        ],
        f"""INSERT INTO indicio_nova ({COLUNAS}, confianca, {EXECUCOES})
            SELECT {COLUNAS}, CASE WHEN confianca >= 70 THEN 'alta' WHEN confianca >= 40 THEN 'media'
              ELSE 'baixa' END, {EXECUCOES} FROM indicio""",
    )
