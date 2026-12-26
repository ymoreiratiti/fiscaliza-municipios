"""fonte pelo código do IBGE

Sem renomear, a próxima coleta criaria outra fonte e repetiria todos os contratos.
"""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute(
        "UPDATE fonte SET codigo = 'portal-' || prefeitura_ibge"
        " WHERE prefeitura_ibge IS NOT NULL AND codigo LIKE 'portal-%'"
    )


def downgrade() -> None:
    op.execute("UPDATE fonte SET codigo = 'portal-canoas' WHERE codigo = 'portal-4304606'")
