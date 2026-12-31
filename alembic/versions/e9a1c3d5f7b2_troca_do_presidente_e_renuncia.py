"""Respostas do Presidente (30/12/2026): a troca do Presidente espera a confirmação de uma segunda pessoa da Diretoria, e quem tem cargo pode renunciar

Só acrescenta: a tabela `trocas_da_presidencia` (o pedido, quem confirmou ou recusou e o mandato que nasceu dele; uma troca à espera por vez); em `mandatos`,
`declaracao_de_renuncia` (o texto de quem renuncia) e `interino` (o Vice que assume a Presidência provisoriamente); em `usuarios`, `acesso_desde` e
`id_usuario_deu_acesso` (desde quando a pessoa tem o acesso e quem o deu). Nas linhas que já existem, ficam vazias, e `interino`, falso. Nenhum dado muda.

Revision ID: e9a1c3d5f7b2
Revises: d8f0b2c4e6a1
Create Date: 2026-12-31 11:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e9a1c3d5f7b2'
down_revision: Union[str, Sequence[str], None] = 'd8f0b2c4e6a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mandatos", sa.Column("declaracao_de_renuncia", sa.Text(), nullable=True))
    op.add_column("mandatos", sa.Column("interino", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("usuarios", sa.Column("acesso_desde", sa.DateTime(), nullable=True))
    op.add_column("usuarios", sa.Column("id_usuario_deu_acesso", sa.Integer(), nullable=True))
    op.create_table(
        "trocas_da_presidencia",
        sa.Column("id_troca", sa.Integer(), primary_key=True),
        sa.Column("id_mandato_que_sai", sa.Integer(), sa.ForeignKey("mandatos.id_mandato"), nullable=True),
        sa.Column("motivo", sa.String(length=50), nullable=False),
        sa.Column("referencia_ato", sa.String(), nullable=True),
        sa.Column("id_associado_que_assume", sa.Integer(), sa.ForeignKey("associados.id_associado"), nullable=False),
        sa.Column("forma", sa.String(length=20), nullable=False),
        sa.Column("data_inicio", sa.DateTime(), nullable=True),
        sa.Column("data_fim_previsto", sa.DateTime(), nullable=True),
        sa.Column("id_usuario_pediu", sa.Integer(), sa.ForeignKey("usuarios.id_usuario"), nullable=False),
        sa.Column("pedida_em", sa.DateTime(), nullable=False),
        sa.Column("situacao", sa.String(length=20), nullable=False),
        sa.Column("id_usuario_decidiu", sa.Integer(), sa.ForeignKey("usuarios.id_usuario"), nullable=True),
        sa.Column("decidida_em", sa.DateTime(), nullable=True),
        sa.Column("motivo_recusa", sa.String(length=500), nullable=True),
        sa.Column("id_mandato_novo", sa.Integer(), sa.ForeignKey("mandatos.id_mandato"), nullable=True),
    )
    op.create_index("ix_trocas_da_presidencia_id_troca", "trocas_da_presidencia", ["id_troca"])
    op.create_index("ix_trocas_da_presidencia_id_associado_que_assume", "trocas_da_presidencia", ["id_associado_que_assume"])
    aguardando = sa.text("situacao = 'AGUARDANDO'")
    op.create_index("uq_troca_da_presidencia_aguardando", "trocas_da_presidencia", ["situacao"], unique=True, postgresql_where=aguardando, sqlite_where=aguardando)


def downgrade() -> None:
    op.drop_table("trocas_da_presidencia")
    op.drop_column("usuarios", "id_usuario_deu_acesso")
    op.drop_column("usuarios", "acesso_desde")
    op.drop_column("mandatos", "interino")
    op.drop_column("mandatos", "declaracao_de_renuncia")
