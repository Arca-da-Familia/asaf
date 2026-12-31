"""v9.6u: o ato do encarregado que foi trocado por outro volta a se chamar "Substituído"

Desde a v7.1c, a situação do ato trocado era gravada como "substituido" (o nome usado nos consentimentos), e o histórico da tela Encarregado a mostrava
sem acento e sem etiqueta. Esta migração acerta só as linhas gravadas assim. Nenhum ato, texto, assinatura ou data muda.

Revision ID: d8f0b2c4e6a1
Revises: c7e9a1b3d5f0
Create Date: 2026-12-30 10:00:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = 'd8f0b2c4e6a1'
down_revision: Union[str, Sequence[str], None] = 'c7e9a1b3d5f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE atos_do_encarregado SET situacao = 'Substituído' WHERE situacao = 'substituido'")


def downgrade() -> None:
    """Nada a desfazer: a versão anterior também conhece "Substituído" (era o valor gravado antes da v7.1c)."""
