"""Arquivos originais em pastas pela origem: prefeituras/, ceis/ e cnep/. O caminho passa a partir de dados/.

As pastas em si são movidas por implantacao/airflow.sh, antes de o Airflow ligar.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""UPDATE arquivo_origem SET caminho = CASE
        WHEN caminho LIKE 'nacional/%' THEN substr(caminho, 10, 4) || '/' || substr(caminho, 10)
        ELSE 'prefeituras/' || caminho END""")


def downgrade() -> None:
    op.execute("""UPDATE arquivo_origem SET caminho = CASE
        WHEN caminho LIKE 'ceis/%' OR caminho LIKE 'cnep/%' THEN 'nacional/' || substr(caminho, 6)
        ELSE substr(caminho, 13) END""")
